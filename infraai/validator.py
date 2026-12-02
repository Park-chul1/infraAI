"""Coding check before submission (WinCan Validator / Info360 validation-engine analogue).

Every issue points at one observation so the reviewer can fix the row, and nothing here
blocks submission: the reader decides, the check only makes omissions visible.
"""
from collections import defaultdict

from .survey_report import DEFAULT_CODE_LABELS, FIELD_ITEMS, SEVERITY, STATUS_CATEGORIES

GRADE_TOKENS = set(SEVERITY) | {"1", "2", "3", "4", "5"}
DUPLICATE_WINDOW_M = 0.3


def _issue(level, obs, message):
    return {"level": level, "observation_id": obs["id"], "run_id": obs.get("run_id"),
            "code": obs.get("code"), "message": message}


def validate_coding(state):
    labels = set(state.get("code_labels") or {}) | set(DEFAULT_CODE_LABELS) | set(FIELD_ITEMS)
    runs, assets = state.get("runs", {}), state.get("assets", {})
    issues, seen = [], defaultdict(list)
    for obs in sorted(state.get("observations", {}).values(), key=lambda o: o["id"]):
        code = obs.get("code")
        status = obs.get("category") in STATUS_CATEGORIES or FIELD_ITEMS.get(code) == "상태"
        run = runs.get(obs.get("run_id"), {})
        asset = assets.get(run.get("asset_id"), {})
        if code not in labels:
            issues.append(_issue("warning", obs, "코드표에 없는 이상항목입니다. 사업 코드표에 등록하거나 코드를 확인하세요."))
        distance = obs.get("distance_m")
        if distance is None:
            issues.append(_issue("error", obs, "주행거리가 없습니다. 보고서 도식과 위치 정렬에서 빠집니다."))
        else:
            length = run.get("reference_length_m", asset.get("length_m"))
            if isinstance(length, (int, float)) and abs(distance) > length + 0.5:
                issues.append(_issue("error", obs, f"주행거리 {distance} m가 관 연장 {length} m를 넘습니다."))
            seen[(obs.get("run_id"), code)].append((distance, obs))
        if not obs.get("evidence"):
            issues.append(_issue("error", obs, "근거 영상 시각이 없습니다."))
        if status:
            continue
        grade = obs.get("grade")
        if grade in (None, ""):
            issues.append(_issue("error", obs, "결함 등급이 없습니다."))
        elif str(grade) not in GRADE_TOKENS:
            issues.append(_issue("warning", obs, f"등급 표기 '{grade}'가 소/중/대 또는 1~5가 아닙니다."))
        if obs.get("clock_from") is None and not obs.get("quadrant"):
            issues.append(_issue("warning", obs, "시계방향 또는 사분면이 없습니다."))
        if (obs.get("series_role") is None and obs.get("unit_id") is None and not obs.get("unit_ids")
                and not asset.get("unit_length_m")):
            issues.append(_issue("info", obs, "본 번호가 없어 본별 등급 제안에서 제외됩니다."))
    for (run_id, code), rows in seen.items():
        rows.sort(key=lambda r: r[0])
        for (d1, a), (d2, b) in zip(rows, rows[1:]):
            if d2 - d1 <= DUPLICATE_WINDOW_M and not (a.get("group_id") and a.get("group_id") == b.get("group_id")):
                issues.append(_issue("warning", b, f"같은 주행에서 {a['id']}와 {DUPLICATE_WINDOW_M} m 이내 같은 코드입니다. 중복 입력인지 확인하세요."))
    order = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: (order[i["level"]], i["run_id"] or "", i["observation_id"]))
    counts = {level: sum(i["level"] == level for i in issues) for level in order}
    return {"counts": counts, "issues": issues}
