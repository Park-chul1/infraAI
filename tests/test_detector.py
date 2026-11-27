"""Detector contract checks. Optional integration uses the operator's EMA file."""

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

from infraai.detector import CHECKPOINTS, DEFECT_CODES, _candidates, load_detector


HAS_RUNTIME = all(importlib.util.find_spec(pkg) for pkg in ("torch", "PIL"))


class DetectorProfiles(unittest.TestCase):
    def test_training_class_order_and_review_only_profile(self):
        champion, review = sorted(CHECKPOINTS.values(), key=lambda profile: len(profile.codes), reverse=True)
        self.assertTrue(champion.ema_backup)
        self.assertEqual(champion.codes, ("CL", "CC", "SD", "BK", "LP", "JF", "JD", "DS", "CM", "LS", "JS"))
        self.assertFalse(review.ema_backup)
        self.assertEqual(review.codes, ("REVIEW",))

    def test_unknown_file_rejected_before_deserialization(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint0022.pth"
            path.write_bytes(b"same name, unrecognized bytes")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                load_detector(path)
            with self.assertRaisesRegex(ValueError, "cannot be opened"):
                load_detector(path.with_suffix(".missing"))


@unittest.skipUnless(HAS_RUNTIME, "optional model runtime")
class DetectorPredictions(unittest.TestCase):
    def test_training_topk_multiple_labels_per_query_and_original_bounds(self):
        import torch

        logits = torch.full((1, 300, 11), -20.0)
        logits[0, 17, 10] = 6.0
        logits[0, 17, 1] = 4.0
        boxes = torch.full((1, 300, 4), 0.5)
        boxes[0, 17] = torch.tensor([0.125, 0.875, 0.5, 0.5])
        candidates = _candidates({"pred_logits": logits, "pred_boxes": boxes}, DEFECT_CODES)
        self.assertEqual(len(candidates), 300)
        self.assertEqual([item["code"] for item in candidates[:2]], ["JS", "CC"])
        self.assertEqual(candidates[0]["bbox"], [0, 0.625, 0.375, 1])
        self.assertEqual(candidates[0]["bbox"], candidates[1]["bbox"])
        self.assertLess(candidates[-1]["score"], 1e-6)
        logits[0, 0, 0] = float("nan")
        with self.assertRaisesRegex(RuntimeError, "non-finite"):
            _candidates({"pred_logits": logits, "pred_boxes": boxes}, DEFECT_CODES)

    @unittest.skipUnless(os.environ.get("INFRAAI_TEST_CHECKPOINT"), "optional local sewer checkpoint")
    def test_real_checkpoint_on_deterministic_frame(self):
        from PIL import Image

        detector = load_detector(os.environ["INFRAAI_TEST_CHECKPOINT"], "cpu")
        frame = Image.frombytes("RGB", (320, 240), bytes(range(256)) * 900)
        result = detector(frame)
        self.assertEqual(len(result), 300)
        self.assertTrue(all(item["code"] in detector.codes for item in result))
        scores = [item["score"] for item in result]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for item in result:
            x1, y1, x2, y2 = item["bbox"]
            self.assertTrue(0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1)
        if detector.codes == ("REVIEW",):
            # Independent forward pass from the exact upstream sources,
            # CPU float32, single-class epoch 4, fixed RGB test pattern.
            self.assertAlmostEqual(scores[0], 0.16740385, delta=2e-4)
            for actual, expected in zip(result[0]["bbox"], (0.000109, 0.001008, 1, 0.605323)):
                self.assertAlmostEqual(actual, expected, delta=2e-4)


if __name__ == "__main__":
    unittest.main()
