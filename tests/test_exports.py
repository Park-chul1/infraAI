from base64 import b64encode
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from infraai.exports import export_release, summarize_release, validate_scoring_input


def project():
    medium = {"id": "m1", "filename": "internal-path.mov", "duration_ms": 1000, "fps": 10}
    run = {"id": "run1", "asset_id": "asset", "inspection_id": "scan", "report_id": "0008",
           "media": [medium], "direction": "forward", "origin_known": True, "distance_m": 6, "unreadable": []}
    obs = {"id": "one", "run_id": "run1", "actor": "operator", "code": "CL", "group_id": "series",
           "unit_id": "A", "series_role": "start", "notes": "=danger()", "category": "structure",
           "evidence": [{"media_id": "m1", "time_ms": 100, "frame": 1, "export_allowed": True}]}
    other = {**deepcopy(obs), "id": "two", "unit_ids": ["A", "B"], "series_role": "change"}
    end = {**deepcopy(obs), "id": "three", "run_id": "run2", "unit_id": "B", "series_role": "end"}
    state_row = {**deepcopy(obs), "id": "status", "code": "JE", "group_id": "", "category": "status"}
    end["evidence"][0].update(export_allowed=False, photo_ref="CONFIDENTIAL_FILE")
    obs["raw_distance"] = "-13.9 m"
    release = {"id": "v1", "project_id": "p", "status": "conditional", "approved_by": "reviewer",
               "approved_at": "2026-11-27T10:00:00Z", "submitted_by": "reader", "reason": "clouded footage",
               "confirmed_groups": ["series"], "assets": {"asset": {"id": "asset", "kind": "pipe", "length_m": 10}},
               "runs": {"run1": run, "run2": {**deepcopy(run), "id": "run2", "direction": "reverse"}},
               "observations": {o["id"]: o for o in (obs, other, end, state_row)}, "candidates": {
                   "unreviewed": {"proposal": "ineligible"}, "dismissed": {"status": "rejected"}}}
    return {"project_id": "p", "releases": {"v1": release}, "observations": {"unapproved": {}},
            "runs": {"new": {}}, "assets": {}}


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.state = project()
        self.release = self.state["releases"]["v1"]

    def archive(self):
        return ZipFile(BytesIO(export_release(self.state, "v1")))

    def test_approved_scope_counts_and_shared_unit_membership(self):
        data = summarize_release(self.state, "v1")
        self.assertEqual((data["observation_count"], data["status_observation_count"],
                          data["physical_defect_count"]), (4, 1, 1))
        self.assertEqual([u["physical_defect_count"] for u in data["units"]], [1, 1])
        self.assertEqual(data["sections"][0]["overlap_m"], 2)
        self.assertEqual(data["reports"][0]["report_id"], "0008")
        self.assertEqual(data["scoring"]["status"], "unscored")

    def test_frozen_approval_determinism(self):
        first = export_release(self.state, "v1")
        self.state["assets"]["asset"] = {"id": "asset", "length_m": 9999}
        self.state["observations"]["one"] = {"notes": "new revision"}
        self.assertEqual(first, export_release(self.state, "v1"))
        for status in ("submitted", "returned", "reshoot"):
            self.release["status"] = status
            with self.assertRaises(ValueError):
                export_release(self.state, "v1")
        self.release.update(status="approved", project_id="other")
        with self.assertRaises(ValueError):
            export_release(self.state, "v1")

    def test_export_bundle_checksums_and_redaction(self):
        with self.archive() as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(set(manifest["files"]), set(z.namelist()) - {"manifest.json"})
            for name, info in manifest["files"].items():
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), info["sha256"])
            all_bytes = b"".join(z.read(name) for name in z.namelist())
            self.assertNotIn(b"CONFIDENTIAL_FILE", all_bytes)
            self.assertNotIn(b"internal-path", all_bytes)
            self.assertNotIn(b"unapproved", all_bytes)
            records = json.loads(z.read("records.json"))
            withheld = next(e for e in records["evidence"] if e["observation_id"] == "three")
            self.assertEqual(withheld["availability"], "withheld")
            self.assertIsNone(withheld["media_id"])
            self.assertIsNone(withheld["time_ms"])
            self.assertIn(b"'=danger()", z.read("observations.csv"))
            row = next(o for o in records["observations"] if o["observation_id"] == "one")
            self.assertEqual((row["raw_distance"], row["notes"]), ("-13.9 m", "=danger()"))

    def test_bad_reference_blocked_and_unconfirmed_groups_separate(self):
        self.release["confirmed_groups"] = []
        data = summarize_release(self.state, "v1")
        self.assertEqual((data["physical_defect_count"], data["unconfirmed_group_observation_count"]), (3, 3))
        self.release["observations"]["one"]["evidence"][0]["media_id"] = "orphan"
        with self.assertRaisesRegex(ValueError, "매체"):
            export_release(self.state, "v1")

    def test_offline_media_verification_and_authorized_capture(self):
        payload = b"test bundled demo"
        image = b"\x89PNG\r\n\x1a\nfixture"
        medium = self.release["runs"]["run1"]["media"][0]
        medium.update(filename="demo-video.webm", demo=True, export_allowed=True, rights="synthetic-public-demo",
                      sha256=hashlib.sha256(payload).hexdigest())
        ev = self.release["observations"]["one"]["evidence"][0]
        ev["photo_data_url"] = "data:image/png;base64," + b64encode(image).decode()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "demo-video.webm"
            path.write_bytes(payload)
            with patch("infraai.exports.DEMO_VIDEO", path):
                with self.archive() as z:
                    r = json.loads(z.read("records.json"))
                    ref = next(x for x in r["evidence"] if x["observation_id"] == "one")
                    self.assertEqual(z.read(ref["photo_path"]), image)
                    self.assertEqual(z.read(ref["video_path"]), payload)
                medium["sha256"] = "wrong"
                with self.assertRaisesRegex(ValueError, "해시"):
                    export_release(self.state, "v1")

    def test_explicit_public_unit_grades_match_both_versions(self):
        fixture = Path(__file__).resolve().parents[1] / "docs/planning/fixtures/public-score-examples.json"
        for profile, case in json.loads(fixture.read_text()).items():
            self.release["scoring_profile"] = profile
            self.release["scored_units"] = [
                {"asset_id": "asset", "inspection_id": "scan", "unit_id": str(s["number"]),
                 "source_locator": f"{case['locator']} / {s['number']}",
                 "observation_ids": [], "structure_grade": s["structure"]["printed_grade"],
                 "operation_grade": s["operation"]["printed_grade"]} for s in case["segments"]]
            for key, value in case["printed_section_grades"].items():
                result = summarize_release(self.state, "v1")["scoring"]["sections"][0]
                self.assertEqual(float(result[key + "_grade"]), float(value))
        self.release["scored_units"][0]["operation_grade"] = 0
        with self.assertRaises(ValueError):
            validate_scoring_input(self.release)
        self.release["scored_units"][0].update(operation_grade=1, observation_ids=["unknown"])
        with self.assertRaises(ValueError):
            validate_scoring_input(self.release)
