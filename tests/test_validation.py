from pathlib import Path
import json
import unittest

from infraai.validation import evaluate_case

FIXTURE = Path(__file__).resolve().parents[1] / "docs/planning/fixtures/paired-review.json"


class PairedReviewTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_counts_physically_grouped_observations_and_times(self):
        metrics = evaluate_case(self.case)
        self.assertEqual(metrics["manual"]["missing_groups"], ["G3"])
        assisted = metrics["assisted"]
        self.assertEqual((assisted["physical_groups"], assisted["observation_rows"]), (3, 4))
        self.assertEqual(assisted["recovered_without_candidate"], ["G3"])
        self.assertEqual(assisted["rejected_false_groups"], ["F1"])
        self.assertEqual(assisted["wrong_parent"], 1)
        self.assertEqual(assisted["grade_differences"], 1)
        self.assertEqual(assisted["evidence_success_rate"], .75)
        self.assertEqual(metrics["manual"]["evidence_checked"], 1)
        self.assertEqual(metrics["minutes_saved_per_100_readable_m"], 2.5)

    def test_known_empty_differs_from_unknown(self):
        self.case["reference_groups"] = []
        metrics = evaluate_case(self.case)["manual"]
        self.assertIsNone(metrics["miss_rate"])
        self.assertEqual(metrics["extra_groups"], ["G1", "G2"])
        self.case["reference_groups"] = None
        self.case["readable_m"] = 0
        metrics = evaluate_case(self.case)
        self.assertIsNone(metrics["manual"]["extra_groups"])
        self.assertIsNone(metrics["minutes_saved_per_100_readable_m"])

    def test_observation_duplication_and_invalid_trial(self):
        self.case["assisted"]["findings"].append(self.case["assisted"]["findings"][0])
        with self.assertRaises(ValueError):
            evaluate_case(self.case)

    def test_malformed_coverage_and_field_permissions(self):
        self.case["readable_m"] = float("nan")
        with self.assertRaises(ValueError):
            evaluate_case(self.case)
        self.case["readable_m"] = 10
        self.case["source_kind"] = "authorized_field"
        with self.assertRaises(ValueError):
            evaluate_case(self.case)

    def test_independent_reference_only(self):
        self.case["reference_reviewer_id"] = self.case["manual"]["operator_id"]
        with self.assertRaises(ValueError):
            evaluate_case(self.case)

    def test_unavailable_evidence_and_unmeasured_time(self):
        self.case["assisted"]["elapsed_seconds"] = None
        self.case["assisted"]["findings"] = []
        metrics = evaluate_case(self.case)
        self.assertIsNone(metrics["assisted"]["evidence_success_rate"])
        self.assertIsNone(metrics["minutes_saved_per_100_readable_m"])
