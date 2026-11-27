import copy
import unittest

from infraai.review import (
    decide_candidate, decide_review, mark_reviewed, save_candidate, save_observation, submit_review,
)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.s = {
            "project_id": "p", "assets": {"001": {"id": "001", "length_m": 5, "kind": "pipe"}},
            "runs": {"r": {"id": "r", "asset_id": "001", "inspection_id": "i", "media": [
                {"id": "m", "duration_ms": 1000, "fps": 10}, {"id": "b", "duration_ms": 500, "fps": 10}
            ], "unreadable": [], "distance_m": 5, "direction": "forward", "origin_known": True}},
            "observations": {}, "releases": {}, "candidates": {},
        }
        self.loc = {"media_id": "m", "time_ms": 500, "frame": 5}
        self.obs = {"id": "o", "actor": "reader", "run_id": "r", "code": "CL", "evidence": [self.loc]}
        self.c = {"id": "c", "kind": "defect", "run_id": "r", "model_version": "v1",
                  "proposal": {"code": "CL"}, "evidence": [self.loc]}
        self.sub = {"id": "rev1", "actor": "reader"}
        self.verdict = {"id": "rev1", "actor": "checker", "decision": "approve", "role": "reviewer"}

    def full(self):
        for mid, start, stop in [("m", 0, 450), ("m", 400, 1000), ("b", 0, 500)]:
            payload = {"actor": "reader", "run_id": "r", "media_id": mid,
                       "start_ms": start, "end_ms": stop}
            mark_reviewed(self.s, payload)
            mark_reviewed(self.s, payload)

    def test_manual_recapture_and_snapshot(self):
        first = save_observation(self.s, self.obs)
        self.assertFalse(first["evidence"][0]["export_allowed"])
        save_observation(self.s, {**self.obs, "id": "o2", "code": "JD"})
        self.full()
        self.assertEqual(len(self.s["reviewed_intervals"]), 3)
        submit_review(self.s, self.sub)
        self.assertEqual(decide_review(self.s, self.verdict)["status"], "approved")
        save_observation(self.s, {**self.obs, "evidence": [self.loc, {**self.loc, "media_id": "b", "frame": 4, "time_ms": 400}]})
        self.assertEqual(len(self.s["observations"]["o"]["evidence"]), 2)
        frozen = self.s["releases"]["rev1"]["observations"]
        self.assertEqual(frozen["o"], first)
        self.assertEqual(len(frozen), 2)
        self.assertEqual(self.s["observations"]["o"]["revision"], 2)
        self.assertEqual(self.s["review_history"][-1]["before"], first)

    def test_unclassified_model_box_requires_a_human_code(self):
        candidate = {**self.c, "proposal": {"code": "REVIEW", "score": 0.7,
                     "bbox": [0.1, 0.2, 0.3, 0.4], "mapping_status": "pending"}}
        save_candidate(self.s, candidate)
        for action, changes in [("adopt", {}), ("modify", {"code": "review"})]:
            with self.assertRaises(ValueError):
                decide_candidate(self.s, {"id": "c", "actor": "reader", "decision": action,
                                          "changes": changes})
        self.assertEqual(self.s["observations"], {})
        decide_candidate(self.s, {"id": "c", "actor": "reader", "decision": "modify",
                                  "changes": {"code": "CL"}})
        observation = self.s["observations"]["candidate:c"]
        self.assertEqual(observation["code"], "CL")
        self.assertEqual(observation["mapping_status"], "reviewer_classified")
        self.assertEqual(self.s["candidates"]["c"]["proposal"]["code"], "REVIEW")

    def test_invalid_locators(self):
        for patch in [{"media_id": "foreign"}, {"frame": 25}, {"time_ms": 1000}, {"time_ms": 1001}, {"time_ms": 999, "frame": 10}, {"time_ms": float("nan")},
                      {"export_allowed": 1}, {"photo_data_url": "data:image/png;base64,aW52YWxpZA=="}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                save_observation(self.s, {**self.obs, "evidence": [{**self.loc, **patch}]})
        self.assertEqual(self.s["observations"], {})

    def test_candidate_replay_and_partial_ocr(self):
        for candidate in ("a", "b", "c", "d"):
            save_candidate(self.s, {**self.c, "id": candidate})
        for key, action in zip("abcd", ("adopt", "modify", "reject", "hold")):
            command = {"id": key, "actor": "reader", "decision": action}
            if action == "modify":
                command["changes"] = {"code": "JD"}
            decide_candidate(self.s, command)
            decide_candidate(self.s, command)
            save_candidate(self.s, {**self.c, "id": key})
        self.assertEqual({r["code"] for r in self.s["observations"].values()}, {"CL", "JD"})
        self.assertEqual(len(self.s["observations"]), 2)
        with self.assertRaises(ValueError):
            save_candidate(self.s, {**self.c, "model_version": "v2"})
        ocr = {**self.c, "id": "header", "kind": "ocr", "raw_text": "Ø450 · 001",
               "region": "header", "proposal": {"diameter_mm": 450, "pipe_number": "001"}}
        save_candidate(self.s, ocr)
        command = {"id": "header", "decision": "modify", "actor": "reader",
                   "fields": ["diameter_mm"], "changes": {"diameter_mm": 500}}
        decide_candidate(self.s, command)
        self.assertEqual(self.s["ocr_overlays"]["r"], {"diameter_mm": {"value": 500, "candidate_id": "header"}})
        self.assertEqual(self.s["candidates"]["header"]["proposal"], ocr["proposal"])
        self.assertEqual(len(self.s["observations"]), 2)

    def test_actor_reason_and_refusal(self):
        submit_review(self.s, self.sub)
        for cmd in [self.verdict, {**self.verdict, "decision": "conditional"},
                    {**self.verdict, "decision": "return", "actor": "reader", "reason": "review"},
                    {**self.verdict, "decision": "return", "role": "operator", "reason": "review"}]:
            with self.assertRaises(ValueError):
                decide_review(self.s, cmd)
        cmd = {**self.verdict, "decision": "reshoot", "reason": "missing footage"}
        self.assertEqual(decide_review(self.s, cmd)["status"], "reshoot")
        with self.assertRaises(ValueError):
            decide_review(self.s, {**self.verdict, "decision": "conditional", "reason": "late"})
        submit_review(self.s, {**self.sub, "id": "rev2"})
        decide_review(self.s, {**self.verdict, "id": "rev2", "decision": "conditional", "reason": "explicit gaps"})
        self.assertEqual(self.s["releases"]["rev2"]["revision"], 2)

    def test_stale_review_and_groups(self):
        self.full()
        save_observation(self.s, {**self.obs, "series_role": "start", "group_id": "g"})
        submit_review(self.s, self.sub)
        with self.assertRaises(ValueError):
            decide_review(self.s, {**self.verdict, "confirmed_groups": ["g"]})
        save_observation(self.s, {**self.obs, "id": "end", "series_role": "end", "group_id": "g"})
        with self.assertRaisesRegex(ValueError, "working copy changed"):
            decide_review(self.s, {**self.verdict, "decision": "conditional", "reason": "incomplete"})
        submit_review(self.s, {**self.sub, "id": "rev2"})
        decide_review(self.s, {**self.verdict, "id": "rev2", "confirmed_groups": ["g"]})
        self.assertEqual(self.s["releases"]["rev2"]["confirmed_groups"], ["g"])

    def test_final_frame_and_project_coverage(self):
        medium = self.s["runs"]["r"]["media"][0]
        medium["duration_ms"] = 6000
        for time_ms, frame in [(6000, 60), (5999, 60)]:
            with self.assertRaises(ValueError):
                save_observation(self.s, {**self.obs, "evidence": [{**self.loc, "time_ms": time_ms, "frame": frame}]})
        save_observation(self.s, {**self.obs, "evidence": [{**self.loc, "time_ms": 5900, "frame": 59}]})
        self.s["assets"]["other"] = {"id": "other"}
        save_candidate(self.s, self.c)
        gaps = submit_review(self.s, self.sub)["review_gaps"]
        self.assertIn("asset without a run: other", gaps)
        self.assertIn("unresolved defect candidate: c", gaps)
        with self.assertRaises(ValueError):
            decide_review(self.s, self.verdict)

    def test_mapping_revision_is_frozen_and_changed_mapping_requires_resubmit(self):
        self.full()
        self.s["mappings"] = {"client": {"versions": {"v1": {"columns": {"RDD": "direction"}}}}}
        submit_review(self.s, self.sub)
        self.s["mappings"]["client"]["versions"]["v2"] = {"columns": {"방향": "direction"}}
        with self.assertRaisesRegex(ValueError, "working copy changed"):
            decide_review(self.s, self.verdict)
        self.assertEqual(set(self.s["releases"]["rev1"]["mappings"]["client"]["versions"]), {"v1"})
        submit_review(self.s, {**self.sub, "id": "rev2"})
        self.assertEqual(decide_review(self.s, {**self.verdict, "id": "rev2"})["status"], "approved")

    def test_partial_physical_coverage_even_when_all_video_marked(self):
        self.full()
        self.s["runs"]["r"]["unreadable"] = [[1, 2]]
        receipt = submit_review(self.s, self.sub)
        self.assertEqual(len(receipt["review_gaps"]), 1)
        with self.assertRaises(ValueError):
            decide_review(self.s, self.verdict)
        decide_review(self.s, {**self.verdict, "decision": "conditional", "reason": "unreadable"})
        previous = copy.deepcopy(self.s["releases"]["rev1"])
        decide_review(self.s, {**self.verdict, "decision": "conditional", "reason": "unreadable"})
        self.assertEqual(previous, self.s["releases"]["rev1"])
