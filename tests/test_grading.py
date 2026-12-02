import json
from pathlib import Path
import unittest

from infraai.exports import validate_scoring_input
from infraai.grading import propose_unit_grades

FIXTURE = Path(__file__).parents[1] / "docs/planning/fixtures/public-score-examples.json"


def manual_example_state():
    """표 6.5 (2026.1 manual) score rows turned into observations."""
    case = json.loads(FIXTURE.read_text(encoding="utf-8"))["manual_202601"]
    obs = {}
    for seg in case["segments"]:
        unit = str(seg["number"])
        obs[f"seen-{unit}"] = {"run_id": "r", "unit_id": unit, "code": "x"}
        for category in ("structure", "operation"):
            for gi, group in enumerate(seg[category]["score_groups"]):
                for ii, score in enumerate(group):
                    oid = f"{unit}-{category}-{gi}-{ii}"
                    obs[oid] = {"run_id": "r", "unit_id": unit, "code": "x", f"{category}_score": score}
                    if ii:
                        obs[oid]["score_parent"] = f"{unit}-{category}-{gi}-0"
    return case, {"runs": {"r": {"asset_id": "A", "inspection_id": "S"}}, "observations": obs}


class GradingTests(unittest.TestCase):
    def test_reproduces_printed_unit_scores_and_grades(self):
        case, state = manual_example_state()
        rows = propose_unit_grades(state)["scored_units"]
        for row, seg in zip(rows, case["segments"]):
            for category in ("structure", "operation"):
                self.assertEqual(row[category + "_score"], seg[category]["printed_score"])
                self.assertEqual(row[category + "_grade"], seg[category]["printed_grade"])

    def test_proposal_is_accepted_by_submission_validation(self):
        _, state = manual_example_state()
        proposal = propose_unit_grades(state)
        release = {"runs": state["runs"], "observations": state["observations"],
                   "scoring_profile": proposal["scoring_profile"], "scored_units": proposal["scored_units"]}
        validate_scoring_input(release)

    def test_unobserved_units_get_no_row_and_unassigned_scores_are_reported(self):
        state = {"runs": {"r": {"asset_id": "A"}},
                 "observations": {"o": {"run_id": "r", "code": "x", "structure_score": 30}}}
        proposal = propose_unit_grades(state)
        self.assertEqual(proposal["scored_units"], [])
        self.assertEqual(proposal["unassigned_scored_observations"], ["o"])

    def test_unknown_profile_rejected(self):
        with self.assertRaises(ValueError):
            propose_unit_grades({}, "hoengseong_kcs2017")


if __name__ == "__main__":
    unittest.main()


class AutoUnitTests(unittest.TestCase):
    def test_unit_from_position_when_unit_length_is_known(self):
        state = {"assets": {"P": {"kind": "pipe", "length_m": 10, "unit_length_m": 2.5}},
                 "runs": {"f": {"asset_id": "P", "direction": "forward", "origin_known": True},
                          "r": {"asset_id": "P", "direction": "reverse", "origin_known": True}},
                 "observations": {
                     "a": {"run_id": "f", "distance_m": 1.0, "structure_score": 14},
                     "b": {"run_id": "f", "distance_m": 10.0, "structure_score": 28},
                     "c": {"run_id": "r", "distance_m": 1.0, "structure_score": 40},
                     "d": {"run_id": "f", "distance_m": 5.0, "structure_score": 10, "unit_id": "9"},
                     "e": {"run_id": "f", "structure_score": 5},
                 }}
        result = propose_unit_grades(state)
        self.assertEqual(result["auto_assigned_units"], {"a": "1", "b": "4", "c": "4"})
        self.assertEqual(result["unassigned_scored_observations"], ["e"])
        grades = {r["unit_id"]: r["structure_grade"] for r in result["scored_units"]}
        self.assertEqual(grades, {"1": 2, "4": 4, "9": 2})

    def test_no_unit_length_keeps_manual_assignment(self):
        state = {"assets": {"P": {"kind": "pipe", "length_m": 10}},
                 "runs": {"f": {"asset_id": "P", "direction": "forward", "origin_known": True}},
                 "observations": {"a": {"run_id": "f", "distance_m": 1.0, "structure_score": 14}}}
        self.assertEqual(propose_unit_grades(state)["unassigned_scored_observations"], ["a"])


class SeriesFillTests(unittest.TestCase):
    def test_units_between_series_ends_get_the_series_score(self):
        state = {"assets": {"P": {"kind": "pipe", "length_m": 20, "unit_length_m": 2}},
                 "runs": {"f": {"asset_id": "P", "direction": "forward", "origin_known": True}},
                 "observations": {
                     "s": {"run_id": "f", "distance_m": 1.0, "group_id": "G", "series_role": "start",
                           "operation_score": 25},
                     "e": {"run_id": "f", "distance_m": 9.0, "group_id": "G", "series_role": "end",
                           "operation_score": 10},
                 }}
        result = propose_unit_grades(state)
        self.assertEqual(result["series_filled_units"], {"G": ["2", "3", "4"]})
        grades = {r["unit_id"]: r["operation_grade"] for r in result["scored_units"]}
        self.assertEqual(grades, {"1": 3, "2": 3, "3": 3, "4": 3, "5": 2})

    def test_open_series_is_not_extended(self):
        state = {"assets": {"P": {"kind": "pipe", "length_m": 20, "unit_length_m": 2}},
                 "runs": {"f": {"asset_id": "P", "direction": "forward", "origin_known": True}},
                 "observations": {"s": {"run_id": "f", "distance_m": 1.0, "group_id": "G", "series_role": "start",
                                        "operation_score": 25}}}
        self.assertEqual(propose_unit_grades(state)["series_filled_units"], {})
