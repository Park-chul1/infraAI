"""Human reading, candidate decisions and immutable submission snapshots.

The local prototype simulates named operators; authentication is an application
boundary. Invoke actions through Store.mutate for atomic optimistic concurrency.
"""
import base64
import binascii
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math


def _now():
    return datetime.now(timezone.utc).isoformat()


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def _json_value(value):
    # Python's decoder permits nonfinite tokens by default.
    json.dumps(value, allow_nan=False)
    return deepcopy(value)


def _media(state, run_id, media_id):
    run = state["runs"][_text(run_id, "run_id")]
    for medium in run.get("media", []):
        if medium["id"] == _text(media_id, "media_id"):
            return medium
    raise ValueError("media_id is not part of this run")


def _evidence(state, run_id, items):
    if not isinstance(items, list) or not items:
        raise ValueError("at least one evidence locator is required")
    records = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each evidence item must be an object")
        medium = _media(state, run_id, item.get("media_id"))
        ms = _integer(item.get("time_ms"), "time_ms")
        duration = medium.get("duration_ms")
        if duration is not None and ms >= duration:
            raise ValueError("time_ms must reference an instant before the end of the medium")
        record = {"media_id": medium["id"], "time_ms": ms}
        if item.get("frame") is not None:
            frame = _integer(item["frame"], "frame")
            fps = medium.get("fps")
            if fps and duration and frame >= math.ceil(duration * fps / 1000):
                raise ValueError("frame is past the last media frame")
            # time_ms is quantized to a millisecond; allow that rounding only.
            if fps and not (frame - fps / 1000 <= ms * fps / 1000 < frame + 1 + fps / 1000):
                raise ValueError("frame and media timestamp disagree")
            record["frame"] = frame
        if item.get("photo_ref") is not None:
            record["photo_ref"] = _text(item["photo_ref"], "photo_ref")
        if item.get("photo_data_url") is not None:
            url = _text(item["photo_data_url"], "photo_data_url")
            prefix, separator, encoded = url.partition(",")
            if prefix not in ("data:image/png;base64", "data:image/jpeg;base64") or not separator:
                raise ValueError("capture must be a base64 PNG or JPEG")
            if len(encoded) > 4 * ((400 * 1024 + 2) // 3):
                raise ValueError("capture exceeds 400 KiB")
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("invalid capture encoding") from exc
            magic = bytes.fromhex("89504e470d0a1a0a") if "png" in prefix else bytes.fromhex("ffd8ff")
            if len(raw) > 400 * 1024 or not raw.startswith(magic):
                raise ValueError("invalid capture format or size")
            record["photo_data_url"] = url
        allowed = item.get("export_allowed", False)
        if type(allowed) is not bool:
            raise ValueError("export_allowed must be boolean")
        if allowed and medium.get("export_allowed") is False:
            raise ValueError("source media restricts evidence export")
        record["export_allowed"] = allowed
        records.append(record)
    return records


def _event(state, action, actor, record_id, **facts):
    state.setdefault("review_history", []).append({
        "action": action, "actor": actor, "id": record_id, "at": _now(),
        **deepcopy(facts),
    })


_OBSERVATION_FIELDS = {
    "distance_m", "grade", "category", "unit_id", "clock_from", "clock_to",
    "series_role", "group_id", "notes", "mapping_status", "rule_version",
    "inspection_id", "source_ref", "raw_distance", "structure_score", "operation_score", "unit_ids",
    "quadrant", "defect_depth_m", "score_parent",
}


def _save_observation(state, payload, candidate_id=None):
    obs_id = _text(payload.get("id"), "id")
    actor = _text(payload.get("actor"), "actor")
    run_id = _text(payload.get("run_id"), "run_id")
    code = _text(payload.get("code"), "code")
    evidence = _evidence(state, run_id, payload.get("evidence"))
    data = {key: _json_value(payload[key]) for key in _OBSERVATION_FIELDS if payload.get(key) is not None}
    for key in ("distance_m", "structure_score", "operation_score", "defect_depth_m"):
        value = data.get(key)
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(f"{key} must be a finite number")
    for key in ("clock_from", "clock_to"):
        value = data.get(key)
        if value is not None and (type(value) is not int or not 1 <= value <= 12):
            raise ValueError(f"{key} must be a clock hour (1–12)")
    if "group_id" in data:
        _text(data["group_id"], "group_id")
    if "unit_ids" in data:
        units = data["unit_ids"]
        if not isinstance(units, list) or not 1 <= len(units) <= 100:
            raise ValueError("unit_ids must list 1–100 accounting units")
        if not all(isinstance(unit, str) and unit.strip() for unit in units) or len(set(units)) != len(units):
            raise ValueError("unit_ids must be unique nonempty strings")
    for key in ("category", "unit_id", "notes", "rule_version", "mapping_status", "quadrant", "score_parent"):
        if key in data and not isinstance(data[key], str):
            raise ValueError(f"{key} must be text")
    if "grade" in data and type(data["grade"]) not in (str, int, float):
        raise ValueError("grade must be a source string or number")
    if "series_role" in data:
        if data["series_role"] not in ("start", "middle", "change", "end"):
            raise ValueError("invalid series role")
        if not data.get("group_id"):
            raise ValueError("a series point requires group_id")
    rows = state["observations"]
    previous = rows.get(obs_id)
    if previous and run_id != previous["run_id"]:
        raise ValueError("observation cannot be moved to another run")
    if obs_id.startswith("candidate:") and not (candidate_id or previous):
        raise ValueError("reserved candidate observation id")
    if candidate_id is not None and previous and previous.get("candidate_id") != candidate_id:
        raise ValueError("observation identifier collision")
    candidate_id = candidate_id or (previous or {}).get("candidate_id")
    record = {"id": obs_id, "run_id": run_id, "actor": actor, "code": code, "evidence": evidence, **data}
    if candidate_id is not None:
        record["candidate_id"] = candidate_id
    previous_values = {k: v for k, v in (previous or {}).items() if k not in ("revision", "updated_at")}
    if previous_values == record:
        return deepcopy(previous)
    record["revision"] = (previous or {}).get("revision", 0) + 1
    record["updated_at"] = _now()
    rows[obs_id] = record
    _event(state, "save_observation", actor, obs_id, before=previous, after=record)
    return deepcopy(record)


def save_observation(state, payload):
    return _save_observation(state, payload)


def save_candidate(state, payload):
    key = _text(payload.get("id"), "id")
    kind = payload.get("kind")
    if kind not in ("defect", "ocr"):
        raise ValueError("invalid candidate kind")
    proposal = payload.get("proposal")
    if not isinstance(proposal, dict) or not proposal:
        raise ValueError("candidate requires a proposal")
    if kind == "defect":
        _text(proposal.get("code"), "code")
    run_id = _text(payload.get("run_id"), "run_id")
    identity = {
        "id": key, "kind": kind, "model_version": _text(payload.get("model_version"), "model_version"),
        "run_id": run_id, "proposal": _json_value(proposal),
        "evidence": _evidence(state, run_id, payload.get("evidence")),
    }
    for field in ("region", "raw_text"):
        if field in payload:
            identity[field] = _json_value(payload[field])
    if kind == "ocr":
        _text(identity.get("raw_text"), "raw_text")
        _text(identity.get("region"), "region")
    existing = state["candidates"].get(key)
    if existing:
        if any(existing[k] != v for k, v in identity.items()) or any(
            field in existing and field not in identity for field in ("region", "raw_text")
        ):
            raise ValueError("candidate id reused with different proposal")
        return deepcopy(existing)
    record = dict(identity, status="pending")
    state["candidates"][key] = record
    return deepcopy(record)


def decide_candidate(state, payload):
    key = _text(payload.get("id"), "id")
    row = state["candidates"][key]
    actor = _text(payload.get("actor"), "actor")
    action = payload.get("decision")
    if action not in ("adopt", "modify", "reject", "hold"):
        raise ValueError("unknown candidate decision")
    changes = _json_value(payload.get("changes", {}))
    if not isinstance(changes, dict) or (changes and action != "modify"):
        raise ValueError("only modified decisions can include changes")
    if action == "modify" and not changes:
        raise ValueError("modify requires corrected values")
    fields = payload.get("fields")
    if fields is not None:
        if row["kind"] != "ocr" or not isinstance(fields, list) or not fields:
            raise ValueError("fields selects one or more OCR fields")
        if not all(isinstance(f, str) and f in row["proposal"] for f in fields):
            raise ValueError("field missing from OCR proposal")
    decision = {"decision": action, "actor": actor, "changes": changes, "fields": fields}
    if row.get("last_decision") == decision:
        return deepcopy(row)
    if row["status"] in ("adopt", "modify", "reject"):
        raise ValueError("candidate already finalized; revise the observation separately")
    if action in ("adopt", "modify"):
        proposal = row["proposal"]
        if row["kind"] == "defect":
            allowed = _OBSERVATION_FIELDS | {"code"}
            if set(changes) - allowed:
                raise ValueError("invalid observation correction fields")
            attrs = {k: v for k, v in proposal.items() if k in allowed}
            if proposal.get("code") == "REVIEW":
                corrected = changes.get("code")
                if not isinstance(corrected, str) or not corrected.strip() or corrected.strip().upper() == "REVIEW":
                    raise ValueError("검토 영역의 실제 결함 코드를 입력해 수정 채택하세요.")
                attrs["mapping_status"] = "reviewer_classified"
            observation_id = "candidate:" + key
            _save_observation(state, {**attrs, **changes, "evidence": row["evidence"],
                              "id": observation_id, "actor": actor, "run_id": row["run_id"]}, key)
            row["observation_id"] = observation_id
        else:
            selected = fields if fields is not None else list(proposal)
            if set(changes) - set(selected):
                raise ValueError("OCR corrections must belong to selected fields")
            row["accepted_fields"] = {f: deepcopy(changes.get(f, proposal[f])) for f in selected}
            # An overlay records the chosen OCR fields separately from the original asset register.
            overlay = state.setdefault("ocr_overlays", {}).setdefault(row["run_id"], {})
            row["previous_overlay"] = {f: deepcopy(overlay.get(f)) for f in selected}
            for f in selected:
                overlay[f] = {"value": row["accepted_fields"][f], "candidate_id": key}
    previous_status = row["status"]
    row.update(status=action, last_decision=decision)
    _event(state, "decide_candidate", actor, key, before=previous_status, after=decision)
    return deepcopy(row)


def mark_reviewed(state, payload):
    run_id = _text(payload.get("run_id"), "run_id")
    medium = _media(state, run_id, payload.get("media_id"))
    actor = _text(payload.get("actor"), "actor")
    start = _integer(payload.get("start_ms"), "start_ms")
    end = _integer(payload.get("end_ms"), "end_ms")
    if end <= start or (medium.get("duration_ms") is not None and end > medium["duration_ms"]):
        raise ValueError("reviewed interval must be positive and within the medium")
    record = {"run_id": run_id, "media_id": medium["id"], "start_ms": start, "end_ms": end, "actor": actor}
    marks = state.setdefault("reviewed_intervals", [])
    if record not in marks:
        marks.append(record)
        _event(state, "mark_reviewed", actor, run_id, interval=record)
    return deepcopy(record)


_SNAPSHOT_FIELDS = {
    "assets": {}, "runs": {}, "observations": {}, "candidates": {},
    "sources": {}, "mappings": {}, "reviewed_intervals": [], "ocr_overlays": {},
}


# Optional snapshot fields are only frozen once a project has them, so the hash of
# submissions made before the field existed does not change.
_OPTIONAL_SNAPSHOT_FIELDS = ("project_info", "code_labels")


def _content(state):
    content = {key: state.get(key, default) for key, default in _SNAPSHOT_FIELDS.items()}
    content.update({key: state[key] for key in _OPTIONAL_SNAPSHOT_FIELDS if state.get(key)})
    return content


PROJECT_INFO_FIELDS = (
    "project_name", "project_code", "client", "period_start", "period_end", "contractor",
    "treatment_area", "drainage_area", "drainage_subarea", "location", "purpose", "manual_version",
)


def save_project_info(state, payload):
    """사업 정보(사업명·발주처·사업기간 등). Report headers read these; blanks stay blank."""
    if not isinstance(payload, dict):
        raise ValueError("사업 정보는 JSON 객체여야 합니다.")
    unknown = set(payload) - set(PROJECT_INFO_FIELDS) - {"actor"}
    if unknown:
        raise ValueError("알 수 없는 사업 정보 항목: " + ", ".join(sorted(unknown)))
    info = dict(state.get("project_info") or {})
    for key in PROJECT_INFO_FIELDS:
        if key in payload:
            value = payload[key]
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{key} 값은 문자열이어야 합니다.")
            if value in (None, ""):
                info.pop(key, None)
            else:
                info[key] = value
    for key in ("period_start", "period_end"):
        if info.get(key):
            from datetime import date
            try:
                date.fromisoformat(info[key])
            except ValueError as error:
                raise ValueError(f"{key}는 YYYY-MM-DD 형식이어야 합니다.") from error
    state["project_info"] = info
    return deepcopy(info)


def save_code_labels(state, payload):
    """Project code table: code → Korean label, facility prefix. Overrides the built-in defaults."""
    labels = payload.get("labels") if isinstance(payload, dict) else None
    if not isinstance(labels, dict):
        raise ValueError("labels 객체가 필요합니다.")
    table = dict(state.get("code_labels") or {})
    for code, row in labels.items():
        _text(code, "code")
        if row is None:
            table.pop(code, None)
            continue
        if not isinstance(row, dict) or not isinstance(row.get("label"), str) or not row["label"].strip():
            raise ValueError(f"{code}의 label을 입력하세요.")
        facility = row.get("facility", "관로")
        if facility not in ("관로", "맨홀", "암거", "상태"):
            raise ValueError("facility는 관로·맨홀·암거·상태 중 하나입니다.")
        table[code] = {"label": row["label"].strip(), "facility": facility}
    state["code_labels"] = table
    return deepcopy(table)


def _fingerprint(content):
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _full_review(medium, marks):
    duration = medium.get("duration_ms")
    if not duration:
        return False
    cursor = 0
    for start, end in sorted(marks):
        if start > cursor:
            break
        cursor = max(cursor, end)
    return cursor >= duration


def _review_gaps(state):
    from .assets import coverage

    gaps = []
    groups = set()
    marks = {}
    for item in state.get("reviewed_intervals", []):
        marks.setdefault((item["run_id"], item["media_id"]), []).append((item["start_ms"], item["end_ms"]))
    for run in state["runs"].values():
        groups.add((run["asset_id"], run.get("inspection_id") or run["id"]))
        if not run.get("media"):
            gaps.append(f"no media: {run['id']}")
        for medium in run.get("media", []):
            if not _full_review(medium, marks.get((run["id"], medium["id"]), [])):
                gaps.append(f"unreviewed or unknown duration: {run['id']}/{medium['id']}")
    filmed_assets = {asset_id for asset_id, _ in groups}
    for asset_id in sorted(set(state["assets"]) - filmed_assets):
        gaps.append("asset without a run: " + asset_id)
    for candidate in state.get("candidates", {}).values():
        if candidate["status"] in ("pending", "hold"):
            gaps.append(f"unresolved {candidate['kind']} candidate: {candidate['id']}")
    for asset_id, inspection in sorted(groups):
        result = coverage(state, asset_id, inspection)
        if result.get("complete") is not True or result.get("unreadable_m") != 0:
            gaps.append(f"partial, unreadable or uncertain coverage: {asset_id}/{inspection}")
    for obs in state["observations"].values():
        if obs.get("mapping_status") in ("unknown", "pending", "unmapped"):
            gaps.append("unresolved mapping: " + obs["id"])
    return gaps


def _group_issues(state, confirmed):
    groups = {}
    for obs in state["observations"].values():
        if obs.get("group_id"):
            groups.setdefault(obs["group_id"], []).append(obs)
    if not set(confirmed) <= set(groups):
        raise ValueError("unknown group confirmation")
    unresolved = []
    for group_id, rows in groups.items():
        if group_id not in confirmed:
            unresolved.append("unconfirmed group: " + group_id)
            continue
        contexts = set()
        for row in rows:
            run = state["runs"][row["run_id"]]
            contexts.add((run["asset_id"], run.get("inspection_id") or run["id"]))
        if len(contexts) != 1:
            raise ValueError("confirmed group spans different assets or inspection rounds")
        roles = {row["series_role"] for row in rows if row.get("series_role")}
        if roles and not {"start", "end"} <= roles:
            unresolved.append("series without both endpoints: " + group_id)
    return unresolved


def submit_review(state, payload):
    key = _text(payload.get("id"), "id")
    actor = _text(payload.get("actor"), "actor")
    if not state["runs"]:
        raise ValueError("an inspection run is required before submission")
    content = _content(state)
    digest = _fingerprint(content)
    scoring = {k: _json_value(payload[k]) for k in ("scoring_profile", "scored_units") if k in payload}
    existing = state["releases"].get(key)
    if existing:
        if (existing["content_hash"] == digest and existing["submitted_by"] == actor
                and all(existing.get(k) == scoring.get(k) for k in ("scoring_profile", "scored_units"))):
            return {"id": key, "status": existing["status"]}
        raise ValueError("submission id is already bound to a different snapshot")
    release = {**deepcopy(content), **scoring, "id": key, "project_id": state.get("project_id"),
               "status": "submitted", "submitted_by": actor, "submitted_at": _now(),
               "content_hash": digest, "review_gaps": _review_gaps(state),
               "confirmed_groups": [], "revision": len(state["releases"]) + 1}
    if scoring:
        from .exports import validate_scoring_input
        validate_scoring_input(release)
    state["releases"][key] = release
    _event(state, "submit_review", actor, key, revision=release["revision"], content_hash=digest)
    return {"id": key, "status": "submitted", "review_gaps": release["review_gaps"]}


def decide_review(state, payload):
    key = _text(payload.get("id"), "id")
    row = state["releases"][key]
    actor = _text(payload.get("actor"), "actor")
    action = payload.get("decision")
    status = {"approve": "approved", "conditional": "conditional", "return": "returned", "reshoot": "reshoot"}
    if action not in status:
        raise ValueError("invalid review decision")
    if payload.get("role") != "reviewer" or actor == row["submitted_by"]:
        raise ValueError("an independent reviewer is required")
    confirmed = payload.get("confirmed_groups", [])
    if not isinstance(confirmed, list) or not all(isinstance(g, str) for g in confirmed):
        raise ValueError("confirmed_groups must contain group identifiers")
    confirmed = sorted(set(confirmed))
    reason = payload.get("reason", "")
    if action != "approve":
        _text(reason, "reason")
    if row["status"] != "submitted":
        if (row["status"] == status[action] and row["decided_by"] == actor
                and row["reason"] == reason and row["confirmed_groups"] == confirmed):
            return {"id": key, "status": row["status"]}
        raise ValueError("submitted revision already has a final decision")
    if action in ("approve", "conditional") and row["content_hash"] != _fingerprint(_content(state)):
        raise ValueError("working copy changed since submission; submit a new revision")
    group_issues = _group_issues(row, confirmed)
    gaps = row["review_gaps"] + group_issues
    if action == "approve" and gaps:
        raise ValueError("unresolved review conditions: " + "; ".join(gaps))
    now = _now()
    row.update(status=status[action], decided_by=actor, decided_at=now, reason=reason,
               confirmed_groups=confirmed, review_gaps=gaps)
    if action in ("approve", "conditional"):
        row.update(approved_by=actor, approved_at=now)
    _event(state, "decide_review", actor, key, status=row["status"], reason=reason, confirmed_groups=confirmed)
    return {"id": key, "status": row["status"], "review_gaps": gaps}


ACTIONS = {
    "save_observation": save_observation, "save_candidate": save_candidate,
    "decide_candidate": decide_candidate, "mark_reviewed": mark_reviewed,
    "submit_review": submit_review, "decide_review": decide_review,
    "save_project_info": save_project_info, "save_code_labels": save_code_labels,
}
