"""Compare two adjudicated readings of the same inspection and coverage."""
import argparse
from collections import Counter
import json
import math


def _number(value, field, *, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{field} must be a finite, nonnegative number")
    if integer and type(value) is not int:
        raise ValueError(f"{field} must be a count")
    return value


def _key(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty identifier")
    return value


def _ids(values, field):
    if not isinstance(values, list):
        raise ValueError(f"{field} must be an array")
    keys = {_key(value, field) for value in values}
    if len(keys) != len(values):
        raise ValueError(f"{field} contains repeated identifiers")
    return keys


def _read(mode, trial, truth, length):
    operator = _key(trial["operator_id"], "operator_id")
    seconds = trial["elapsed_seconds"]
    if seconds is not None:
        _number(seconds, "elapsed_seconds")
    findings = trial["findings"]
    if not isinstance(findings, list):
        raise ValueError("findings must be an array")
    rows, groups, added = set(), set(), set()
    evidence, grades = Counter(), Counter()
    for row in findings:
        observation = _key(row["observation_id"], "observation_id")
        if observation in rows:
            raise ValueError(f"Repeated observation {observation}")
        rows.add(observation)
        group = _key(row["group_id"], "group_id")
        groups.add(group)
        origin = row["origin"]
        if origin not in ("manual", "candidate") or (mode == "manual" and origin != "manual"):
            raise ValueError("Invalid observation origin")
        if origin == "manual":
            added.add(group)
        trace = row["evidence_check"]
        if trace not in ("ok", "wrong_parent", "missing", "unchecked"):
            raise ValueError("Invalid evidence check")
        evidence[trace] += 1
        grade = row["grade_check"]
        if grade not in ("match", "different", "unchecked"):
            raise ValueError("Invalid grade check")
        grades[grade] += 1

    candidates = trial.get("candidate_groups")
    rejected = trial.get("rejected_groups")
    if candidates is not None:
        candidates = _ids(candidates, "candidate_groups")
    if rejected is not None:
        rejected = _ids(rejected, "rejected_groups")
        if candidates is None or not rejected <= candidates:
            raise ValueError("Rejected groups must be among the evaluated candidates")
    checked = len(rows) - evidence["unchecked"]
    return {
        "operator_id": operator, "elapsed_seconds": seconds,
        "minutes_per_100_readable_m": seconds * 100 / (60 * length) if length and seconds is not None else None,
        "returns": _number(trial["returns"], "returns", integer=True),
        "reworks": _number(trial["reworks"], "reworks", integer=True),
        "observation_rows": len(rows), "physical_groups": len(groups),
        "missing_groups": sorted(truth - groups) if truth is not None else None,
        "extra_groups": sorted(groups - truth) if truth is not None else None,
        "miss_rate": len(truth - groups) / len(truth) if truth else None,
        "recovered_without_candidate": sorted((truth & added) - candidates)
            if truth is not None and candidates is not None else None,
        "rejected_false_groups": sorted(rejected - truth)
            if truth is not None and rejected is not None else None,
        "evidence_ok": evidence["ok"], "evidence_checked": checked,
        "wrong_parent": evidence["wrong_parent"], "missing_evidence": evidence["missing"],
        "evidence_unchecked": evidence["unchecked"],
        "evidence_success_rate": evidence["ok"] / checked if checked else None,
        "grade_differences": grades["different"], "grades_checked": len(rows) - grades["unchecked"],
    }


def evaluate_case(case):
    """Group IDs are reconciled by an independent reviewer before comparison."""
    kind = case["source_kind"]
    if kind not in ("synthetic", "public_example", "authorized_field"):
        raise ValueError("Invalid source kind")
    truth = case["reference_groups"]
    if truth is not None:
        truth = _ids(truth, "reference_groups")
    if kind == "authorized_field":
        _key(case.get("authorization_ref"), "authorization_ref")
    if truth is not None:
        reviewer = _key(case.get("reference_reviewer_id"), "reference_reviewer_id")
        if reviewer in (case["manual"]["operator_id"], case["assisted"]["operator_id"]):
            raise ValueError("Reference adjudication requires an independent reviewer")
    coverage = {}
    for field in ("readable_m", "unreadable_m", "unfilmed_m"):
        value = case[field]
        coverage[field] = None if value is None else _number(value, field)
    modes = {mode: _read(mode, case[mode], truth, coverage["readable_m"]) for mode in ("manual", "assisted")}
    manual, assisted = (modes[key]["minutes_per_100_readable_m"] for key in ("manual", "assisted"))
    return {
        "case_id": _key(case["case_id"], "case_id"),
        "inspection_id": _key(case["inspection_id"], "inspection_id"), "source_kind": kind,
        "reference_group_count": len(truth) if truth is not None else None,
        **coverage, **modes,
        "minutes_saved_per_100_readable_m": manual - assisted
            if manual is not None and assisted is not None else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_file", help="UTF-8 JSON with both readings of one inspection")
    args = parser.parse_args()
    try:
        with open(args.case_file, encoding="utf-8") as handle:
            result = evaluate_case(json.load(handle))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Invalid case: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
