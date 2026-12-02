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
