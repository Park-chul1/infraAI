"""본별 상태등급 제안: reviewer-entered defect scores → unit grade (1–5).

Rule implemented for the 2026.1 government manual profile (`manual_202601`):

* Per accounting unit (본) and per category (구조/운영), each defect contributes its
  score. An add-on score that belongs to another defect (e.g. 침입수 가점 on a crack)
  names that defect in ``score_parent`` and is summed into it.
* The unit score is the largest defect total; the grade is found from the minimum
  scores of grades 1–5 (표 6.3·6.4: 0, 10, 20, 40, 70).
* A unit with observations but no scored defect in a category scores 0 → grade 1,
  as printed for 본 4 운영 in 표 6.5. Units that were never observed get no row: an
  unfilmed unit is not a grade-1 unit.

The output is a *proposal* in the scored_units format. A reviewer checks it and
attaches it to a submission; nothing here writes to the project.
"""
from bisect import bisect_right
import math
from collections import defaultdict

PROFILES = {"manual_202601": (0, 10, 20, 40, 70)}
CATEGORIES = (("structure", "structure_score"), ("operation", "operation_score"))


def _units(obs):
    units = set(obs.get("unit_ids") or [])
    if obs.get("unit_id") is not None:
        units.add(str(obs["unit_id"]))
    return units


def _unit_from_position(state, run, obs):
    """본 번호 from the upstream-based position when the asset records a pipe unit length.

    Unit 1 starts at the upstream node. A point exactly on a joint goes to the
    downstream unit except at the pipe end; the reader should set unit_id by hand
    where a joint defect must count in both units.
    """
    from .exports import _position

    asset = state.get("assets", {}).get(run.get("asset_id"), {})
    unit_length = asset.get("unit_length_m")
    if not isinstance(unit_length, (int, float)) or isinstance(unit_length, bool) or unit_length <= 0:
        return None
    position, status = _position(state, run, obs)
    if status != "normalized":
        return None
    length = run.get("reference_length_m", asset.get("length_m"))
    last = max(1, math.ceil(round(length / unit_length, 9))) if isinstance(length, (int, float)) else None
    index = int(round(position / unit_length, 9) // 1) + 1
    return str(min(index, last) if last else index)


def _fill_series(state, runs, observations, seen, totals):
    """연속결함: units strictly between a series' start and end get the series' score.

    Field programs add intermediate points so a defect running over several 본 counts in
    each of them. When the pipe unit length is known we do the same for units that have
    no point of the series, using the highest score recorded on the series per category.
    """
    from .exports import _position

    series = defaultdict(list)
    for oid, obs in observations.items():
        run = runs.get(obs.get("run_id"))
        if run and obs.get("group_id") and obs.get("series_role"):
            series[(run["asset_id"], run.get("inspection_id") or obs["run_id"], obs["group_id"])].append((oid, obs, run))
    filled = {}
    for (asset_id, survey, group), members in sorted(series.items()):
        roles = {obs["series_role"] for _, obs, _ in members}
        unit_length = state.get("assets", {}).get(asset_id, {}).get("unit_length_m")
        if not {"start", "end"} <= roles or not isinstance(unit_length, (int, float)) or unit_length <= 0:
            continue
        positions = [_position(state, run, obs) for _, obs, run in members]
        if any(status != "normalized" for _, status in positions):
            continue
        low, high = min(p for p, _ in positions), max(p for p, _ in positions)
        first = int(round(low / unit_length, 9) // 1) + 1
        last = int(round(high / unit_length, 9) // 1) + 1
        covered = set().union(*(_units(obs) or {_unit_from_position(state, run, obs)} for _, obs, run in members))
        scores = {category: max((obs.get(field) for _, obs, _ in members
                                 if isinstance(obs.get(field), (int, float)) and not isinstance(obs.get(field), bool)),
                                default=None) for category, field in CATEGORIES}
        ids = sorted(oid for oid, _, _ in members)
        for unit in range(first + 1, last):
            if str(unit) in covered:
                continue
            key = (asset_id, survey, str(unit))
            seen[key].extend(ids)
            for category, score in scores.items():
                if score is not None:
                    totals[(key, category)]["series:" + group] = max(totals[(key, category)]["series:" + group], score)
            filled.setdefault(group, []).append(str(unit))
    return filled


def propose_unit_grades(state, profile="manual_202601"):
    if profile not in PROFILES:
        raise ValueError("자동 산정은 2026.1 정부 매뉴얼 프로필만 지원합니다.")
    bounds = PROFILES[profile]
    runs = state.get("runs", {})
    observations = state.get("observations", {})
    seen = defaultdict(list)
    totals = defaultdict(lambda: defaultdict(float))
    missing_unit = []
    auto = {}
    for oid, obs in sorted(observations.items()):
        run = runs.get(obs.get("run_id"))
        if not run:
            continue
        units = _units(obs)
        has_score = any(isinstance(obs.get(f), (int, float)) for _, f in CATEGORIES)
        if not units and has_score:
            unit = _unit_from_position(state, run, obs)
            if unit is not None:
                units = {unit}
                auto[oid] = unit
        if not units:
            if has_score:
                missing_unit.append(oid)
            continue
        survey = run.get("inspection_id") or obs["run_id"]
        for unit in units:
            key = (run["asset_id"], survey, unit)
            seen[key].append(oid)
            for category, field in CATEGORIES:
                score = obs.get(field)
                if isinstance(score, (int, float)) and not isinstance(score, bool):
                    if score < 0:
                        raise ValueError(f"{oid}: 점수는 0 이상이어야 합니다.")
                    parent = obs.get("score_parent") or oid
                    totals[(key, category)][parent] += score
    filled = _fill_series(state, runs, observations, seen, totals)
    rows = []
    for key in sorted(seen):
        row = dict(zip(("asset_id", "inspection_id", "unit_id"), key))
        for category, _ in CATEGORIES:
            defects = totals.get((key, category), {})
            score = max(defects.values()) if defects else 0
            score = int(score) if float(score).is_integer() else score
            row[category + "_score"] = score
            row[category + "_grade"] = bisect_right(bounds, score)
        row["observation_ids"] = sorted(set(seen[key]))
        row["source_locator"] = f"자동 제안 · {profile} · 결함별 점수 최댓값 → 등급 경계 {list(bounds)}"
        rows.append(row)
    return {"scoring_profile": profile, "scored_units": rows, "unassigned_scored_observations": missing_unit,
            "auto_assigned_units": auto, "series_filled_units": filled}
