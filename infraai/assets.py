"""Project-scoped asset register, immutable camera runs and measured coverage."""

import copy
import datetime
import json
import math
import re


def _record(payload):
    if not isinstance(payload, dict):
        raise ValueError("A record must be a JSON object")
    # Reject non-JSON / non-finite values even in additional source metadata.
    json.dumps(payload, allow_nan=False)
    record = copy.deepcopy(payload)
    _key(record.get("id"), "id")
    return record


def _key(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def _date(value, name):
    if value is None:
        return
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
        raise ValueError(f"{name} must retain ISO year, month or day precision")
    if len(value) == 4:
        value += "-01"
    if len(value) == 7:
        value += "-01"
    datetime.date.fromisoformat(value)


def _source(state, record):
    if record.get("source") is not None:
        from .intake import source_row
        source_row(state, record["source"])


def save_asset(state, payload):
    """Create or revise an engineering register entry. Unknown attributes stay null."""
    row = _record(payload)
    asset_id = row["id"]
    assets = state.setdefault("assets", {})
    previous = assets.get(asset_id)
    if previous:
        row = {**previous, **row}
    kind = row.setdefault("kind", "pipe")
    if kind not in ("pipe", "manhole") or previous and previous["kind"] != kind:
        raise ValueError("asset kind must be pipe or manhole and cannot change")
    for name in ("length_m", "depth_m", "diameter_mm", "width_mm", "height_mm", "unit_length_m"):
        value = row.get(name)
        if value is not None and _number(value, name) <= 0:
            raise ValueError(f"{name} must be positive when known")
    if row.get("slope_pct") is not None:
        _number(row["slope_pct"], "slope_pct")
    for name in ("structure_grade", "operation_grade"):
        value = row.get(name)
        if value is not None and (type(value) is not int or not 1 <= value <= 5):
            raise ValueError(f"{name}은 1~5 정수로 입력합니다.")
    for name in ("installed_on", "completed_on"):
        _date(row.get(name), name)
    for name in ("upstream_node", "downstream_node"):
        if row.get(name) is not None:
            _key(row[name], name)
    _source(state, row)
    if row.get("geometry") is not None:
        row["geometry_status"] = "referenced" if row.get("crs") else "unknown_crs"
    if previous != row:
        assets[asset_id] = row
        state.setdefault("asset_history", {}).setdefault(asset_id, []).append(copy.deepcopy(row))
    return row


RUN_REPORT_FIELDS = ("report_id", "surveyor", "purpose", "contractor", "surveyed_on",
                     "stop_reason", "incomplete_note")


def save_run_report(state, payload):
    """Edit a run's report header text (보고서번호·조사자·미주행 사유 등).

    Camera data (media, distances, origin, direction) stays immutable; only these
    descriptive fields change. Blank or null clears a field. Each edit is kept in run_history.
    """
    if not isinstance(payload, dict):
        raise ValueError("보고서 정보는 JSON 객체여야 합니다.")
    run_id = _key(payload.get("id"), "id")
    run = state.get("runs", {}).get(run_id)
    if run is None:
        raise ValueError("등록되지 않은 주행입니다.")
    unknown = set(payload) - set(RUN_REPORT_FIELDS) - {"id", "actor"}
    if unknown:
        raise ValueError("수정할 수 없는 주행 항목: " + ", ".join(sorted(unknown)))
    row = copy.deepcopy(run)
    for name in RUN_REPORT_FIELDS:
        if name not in payload:
            continue
        value = payload[name]
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} 값은 문자열이어야 합니다.")
        value = value.strip() if isinstance(value, str) else None
        if value:
            row[name] = value
        else:
            row.pop(name, None)
    _date(row.get("surveyed_on"), "surveyed_on")
    if row != run:
        state["runs"][run_id] = row
        state.setdefault("run_history", {}).setdefault(run_id, []).append(
            {"actor": payload.get("actor"), "fields": {k: row.get(k) for k in RUN_REPORT_FIELDS if k in payload}})
    return row


def _unreadable(run, traveled):
    intervals = []
    for pair in run["unreadable"]:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("unreadable intervals require two camera distances")
        lo, hi = (_number(n, "unreadable distance") for n in pair)
        if lo < 0 or hi <= lo or traveled is not None and hi > traveled:
            raise ValueError("unreadable intervals must be ordered within the measured run")
        intervals.append((lo, hi))
    return _union(intervals)


def _length(asset):
    return asset.get("depth_m") if asset.get("kind") == "manhole" else asset.get("length_m")


def save_run(state, payload):
    """Attach a run using its own camera origin. A correction gets a new run ID."""
    row = _record(payload)
    asset_id = _key(row.get("asset_id"), "asset_id")
    asset = state.get("assets", {}).get(asset_id)
    if asset is None:
        raise ValueError("run asset does not exist")
    _key(row.setdefault("inspection_id", row["id"]), "inspection_id")
    _date(row.get("surveyed_on"), "surveyed_on")
    if row.setdefault("direction", "unknown") not in ("forward", "reverse", "unknown"):
        raise ValueError("direction must be forward, reverse or unknown")
    if not isinstance(row.setdefault("origin_known", False), bool):
        raise ValueError("origin_known must be true or false")
    distance = row.get("distance_m")
    if distance is not None:
        _number(distance, "distance_m")
    if not isinstance(row.setdefault("unreadable", []), list):
        raise ValueError("unreadable must be an array")
    _unreadable(row, abs(distance) if distance is not None else None)
    if not isinstance(row.setdefault("media", []), list):
        raise ValueError("media must be an array")
    ids = set()
    for medium in row["media"]:
        if not isinstance(medium, dict):
            raise ValueError("media entry must be an object")
        mid = _key(medium.get("id"), "media.id")
        _key(medium.get("filename"), "media.filename")
        if mid in ids:
            raise ValueError("duplicate media id within run")
        ids.add(mid)
        for name in ("fps", "duration_ms"):
            if medium.get(name) is not None and _number(medium[name], name) <= 0:
                raise ValueError(f"media.{name} must be positive")
    _source(state, row)
    runs = state.setdefault("runs", {})
    existing = runs.get(row["id"])
    # Preserve the original length even when the register has since changed.
    row["reference_length_m"] = existing["reference_length_m"] if existing else _length(asset)
    if existing is not None and row != existing:
        raise ValueError("run IDs are immutable; supply a new ID for corrected source data")
    runs[row["id"]] = row
    return row


def _union(intervals):
    merged = []
    for lo, hi in sorted(intervals):
        if hi <= lo:
            continue
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return merged


def _subtract(intervals, removed):
    result = []
    for lo, hi in intervals:
        pos = lo
        for left, right in removed:
            if right <= pos or left >= hi:
                continue
            if pos < left:
                result.append([pos, left])
            pos = max(pos, right)
        if pos < hi:
            result.append([pos, hi])
    return result


def _inspections(state, asset_id):
    groups = {}
    for run in state.get("runs", {}).values():
        if run["asset_id"] == asset_id:
            groups.setdefault(run.get("inspection_id", run["id"]), []).append(run)
    return groups


def _sum(intervals):
    return round(sum(hi - lo for lo, hi in intervals), 9)


def _coverage(asset, runs, inspection_id):
    # Each run carries the asset length known when it was recorded. Never
    # reinterpret historical reverse distances using today's register length.
    lengths = {r.get("reference_length_m", _length(asset)) for r in runs}
    length = next(iter(lengths)) if len(lengths) == 1 else None
    if not runs:
        length = _length(asset)
    filmed, readable, uncertain = [], [], []
    travel = 0.0
    unknown_travel = False
    for run in runs:
        raw = run.get("distance_m")
        if raw is None:
            unknown_travel = True
        else:
            travel += abs(raw)
        if (length is None or raw is None or not run.get("origin_known")
                or run.get("direction") not in ("forward", "reverse") or abs(raw) > length):
            uncertain.append(run["id"])
            continue
        end = abs(raw)
        spans = _subtract([[0, end]], _unreadable(run, end))
        if run["direction"] == "reverse":
            filmed.append([length - end, length])
            readable.extend([length - hi, length - lo] for lo, hi in spans)
        else:
            filmed.append([0, end])
            readable.extend(spans)
    filmed, readable = _union(filmed), _union(readable)
    complete_inputs = length is not None and not uncertain
    missing = _subtract([[0, length]], filmed) if complete_inputs else None
    blind = _subtract(filmed, readable) if complete_inputs else None
    filmed_m = _sum(filmed) if complete_inputs else None
    return {
        "inspection_id": inspection_id, "length_m": length, "travel_m": None if unknown_travel else round(travel, 9),
        "filmed_m": filmed_m, "readable_m": _sum(readable) if complete_inputs else None,
        "unfilmed_m": _sum(missing) if complete_inputs else None,
        "unreadable_m": _sum(blind) if complete_inputs else None,
        "overlap_m": round(travel - filmed_m, 9) if complete_inputs else None,
        "complete": not missing if complete_inputs else None, "uncertain_runs": sorted(uncertain),
        "filmed_intervals": filmed, "readable_intervals": readable,
        "unfilmed_intervals": missing, "unreadable_intervals": blind,
    }


def _last(values):
    return max((v for v in values if v), default=None)


def coverage(state, asset_id, inspection_id=None):
    """Return measured unions for one survey; never combine different surveys."""
    asset = state.get("assets", {})[asset_id]
    groups = _inspections(state, asset_id)
    if inspection_id is None and groups:
        inspection_id = max(groups, key=lambda k: (_last(r.get("surveyed_on") for r in groups[k]) or "", k))
    if inspection_id is not None and inspection_id not in groups:
        raise ValueError("unknown inspection for asset")
    return _coverage(asset, groups.get(inspection_id, []), inspection_id)


def asset_summary(state, asset_id):
    asset = state.get("assets", {})[asset_id]
    groups = _inspections(state, asset_id)
    last_dates = []
    completed_dates = []
    for iid, runs in groups.items():
        date = _last(r.get("surveyed_on") for r in runs)
        last_dates.append(date)
        if _coverage(asset, runs, iid)["complete"] is True:
            completed_dates.append(date)
    approved_dates = []
    approved_at = []
    for release in state.get("releases", {}).values():
        if release.get("status") not in ("approved", "conditional"):
            continue
        included = [r for r in release.get("runs", {}).values() if r.get("asset_id") == asset_id]
        if included:
            approved_dates.extend(r.get("surveyed_on") for r in included)
            approved_at.append(release.get("approved_at"))
    approval = _last(approved_at)
    return {"asset": asset, "coverage": coverage(state, asset_id),
            "latest_surveyed_on": _last(last_dates), "latest_complete_surveyed_on": _last(completed_dates),
            "latest_approved_surveyed_on": _last(approved_dates), "latest_approved_on": approval[:10] if approval else None}


def save_mapping(state, payload):
    """Register an immutable column mapping for this project and source format."""
    profile = _record(payload)
    version = _key(profile.get("version"), "mapping.version")
    columns = profile.get("columns")
    if not isinstance(columns, dict) or not columns:
        raise ValueError("columns must map raw headers to one logical key each")
    for raw, logical in columns.items():
        _key(raw, "source column")
        _key(logical, "logical key")
    if len(set(columns.values())) != len(columns):
        raise ValueError("ambiguous target column in mapping")
    for rule in ("units", "raw_codes"):
        entries = profile.get(rule, {})
        if not isinstance(entries, dict) or entries.keys() - columns.keys():
            raise ValueError(f"{rule} must reference a source column in this profile")
        for raw, value in entries.items():
            if rule == "units":
                _key(value, f"{raw} unit")
            elif not isinstance(value, dict) or any(not isinstance(k, str) or not k.strip() for k in value):
                raise ValueError("raw_codes must map exact nonblank text codes")

    versions = state.setdefault("mappings", {}).setdefault(profile["id"], {"versions": {}})["versions"]
    if version in versions:
        # JSON distinguishes explicit booleans, strings and numbers in code tables.
        if json.dumps(versions[version], sort_keys=True) != json.dumps(profile, sort_keys=True):
            raise ValueError("mapping ID/version already exists with different rules")
        return copy.deepcopy(versions[version])
    versions[version] = profile
    return copy.deepcopy(profile)


def map_source_row(state, payload):
    """Preview a pinned mapping without rewriting its raw row, values or units."""
    if not isinstance(payload, dict) or ("source" in payload) == ("values" in payload):
        raise ValueError("provide exactly one source locator or sample values")
    mapping_id = _key(payload.get("id"), "mapping.id")
    version = _key(payload.get("version"), "mapping.version")
    try:
        profile = state["mappings"][mapping_id]["versions"][version]
    except KeyError as exc:
        raise ValueError("mapping version not found in this project") from exc
    if "source" in payload:
        from .intake import source_row
        if not isinstance(payload["source"], dict):
            raise ValueError("source must be a row locator")
        values = source_row(state, payload["source"])["values"]
    else:
        values = payload["values"]
    if not isinstance(values, dict) or any(not isinstance(k, str) for k in values):
        raise ValueError("values must be keyed by source column name")
    json.dumps(values, allow_nan=False)
    fields = {}
    for raw, logical in profile["columns"].items():
        value = values.get(raw)
        mapped = value
        codebook = profile.get("raw_codes", {}).get(raw)
        if raw not in values:
            status = "missing"
        elif value is None:
            status = "null"
        elif isinstance(value, str) and not value.strip():
            status = "blank"
        elif codebook is None:
            status = "original"
        elif isinstance(value, str) and value in codebook:
            status, mapped = "decoded", codebook[value]
        else:
            status, mapped = "unknown_code", None
        fields[logical] = {"source_column": raw, "present": raw in values, "raw_value": value,
                           "mapped_value": mapped, "unit": profile.get("units", {}).get(raw), "status": status}
    return copy.deepcopy({"id": mapping_id, "version": version, "source": payload.get("source"),
                          "fields": fields, "unmapped_columns": sorted(values.keys() - profile["columns"].keys())})
