"""Import a complete source version, preserving the original rows and identifiers."""

from collections import Counter
from copy import deepcopy
import hashlib
import json
import re


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonblank string")
    return value


def _key(reference):
    if not isinstance(reference, dict):
        raise ValueError("row and parent locators must be objects")
    return (_text(reference.get("table"), "table"), _text(reference.get("row_id"), "row_id"))


def source_row(state, locator):
    """Resolve an exact published source row within the supplied project state."""
    key = _key(locator)
    source_id = _text(locator.get("source_id"), "source_id")
    version = _text(locator.get("version"), "version")
    try:
        rows = state["sources"][source_id]["versions"][version]["rows"]
        return next(row for row in rows if _key(row) == key)
    except (KeyError, StopIteration) as exc:
        raise ValueError("source row not found in this project and version") from exc


def _issues(rows, history):
    keys = Counter(_key(row) for row in rows)
    issues = []
    parents = {}
    for key, count in keys.items():
        if count > 1:
            issues.append({"table": key[0], "row_id": key[1], "reason": "duplicate_key"})
    for row in rows:
        key = _key(row)
        parent = _key(row["parent"]) if row.get("parent") is not None else None
        parents[key] = parent
        reason = None
        if parent and keys[parent] != 1:
            reason = "missing_parent" if keys[parent] == 0 else "ambiguous_parent"
        elif key in history and history[key] != parent:
            reason = "parent_changed"
        if reason:
            issues.append({"table": key[0], "row_id": key[1], "reason": reason})
    # Traverse the parent forest once. A closed loop cannot identify a source root.
    seen = set()
    for start in parents:
        path = set()
        key = start
        while key in parents and key not in seen:
            if key in path:
                issues.append({"table": key[0], "row_id": key[1], "reason": "parent_cycle"})
                break
            path.add(key)
            key = parents[key]
        seen.update(path)
    return issues


def import_packet(state, payload):
    """Publish one version or record its issues without changing published rows.

    A row_id locates the row inside its source table. The external business
    identifier (including NULL or an empty string) belongs in the values map.
    Original binary checksums can be supplied independently of the JSON digest.
    """
    if not isinstance(payload, dict):
        raise ValueError("source packet must be an object")
    source_id = _text(payload.get("source_id"), "source_id")
    version = _text(payload.get("version"), "version")
    if "project_id" in payload and payload["project_id"] != state["project_id"]:
        raise ValueError("source packet belongs to a different project")
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValueError("rows must be a list")
    for row in rows:
        _key(row)
        if not isinstance(row.get("values"), dict):
            raise ValueError("row values must be an object")
        if row.get("parent") is not None:
            _key(row["parent"])
    if "original_sha256" in payload and not re.fullmatch(
        "[a-f0-9]{64}", _text(payload["original_sha256"], "original_sha256")
    ):
        raise ValueError("invalid original file SHA-256")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    report = {"source_id": source_id, "version": version, "sha256": digest,
              "row_count": len(rows), "issues": []}
    source = state["sources"].get(source_id)
    versions = source["versions"] if source else {}
    prior = versions.get(version)
    if prior and prior["packet_sha256"] == digest:
        return dict(report, status="unchanged")
    if prior:
        report["issues"].append({"reason": "version_conflict"})
    else:
        # Reconstruct historical parent identities. Accepted versions never
        # switch a row's parent; removed rows may reappear in a later version.
        history = {}
        for snapshot in versions.values():
            for row in snapshot["rows"]:
                history[_key(row)] = _key(row["parent"]) if row.get("parent") is not None else None
        report["issues"] = _issues(rows, history)
    if report["issues"]:
        state.setdefault("intake_issues", {})[digest] = {
            "packet": deepcopy(payload), "issues": report["issues"]
        }
        return dict(report, status="conflict")
    counts = Counter(_key(row["parent"]) for row in rows if row.get("parent") is not None)
    parent_counts = [{"table": key[0], "row_id": key[1], "child_count": count}
                     for key, count in sorted(counts.items())]
    snapshot = deepcopy(payload)
    snapshot.update(packet_sha256=digest, parent_counts=parent_counts)
    if source is None:
        source = state["sources"][source_id] = {"versions": {}}
    source["versions"][version] = snapshot
    source["latest_version"] = version
    return dict(report, status="imported")


def register_run(state, payload):
    """Import a local media manifest and its run inside the store's single transaction."""
    from .assets import save_run

    manifest = payload.get("manifest")
    run = payload.get("run")
    if not isinstance(manifest, dict) or not isinstance(run, dict) or not run.get("media"):
        raise ValueError("주행 정보와 영상 목록을 함께 입력하세요.")
    result = import_packet(state, manifest)
    if result["status"] == "conflict":
        return result
    linked_rows = set()
    for medium in run["media"]:
        locator = medium.get("source") if isinstance(medium, dict) else None
        if not isinstance(locator, dict) or (locator.get("source_id"), locator.get("version")) != (
            manifest["source_id"], manifest["version"]
        ):
            raise ValueError("영상이 이번 반입 원본과 연결되지 않았습니다.")
        original = source_row(state, locator)["values"]
        linked_rows.add(_key(locator))
        immutable = ("id", "filename", "sha256", "fps", "duration_ms", "size_bytes",
                     "mime_type", "export_allowed", "rights")
        if any(original.get(key) != medium.get(key) for key in immutable):
            raise ValueError("영상 식별자·메타데이터·반출 권한이 원본과 일치해야 합니다.")
    if linked_rows != {_key(row) for row in manifest["rows"]}:
        raise ValueError("영상 목록의 각 행을 주행에 연결하세요.")
    saved = save_run(state, run)
    return {**result, "run_id": saved["id"]}
