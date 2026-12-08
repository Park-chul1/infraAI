"""보고서 입력 화면의 서버 쪽: 주행 보고서 항목 수정과 구간별 보고서 초안."""

import copy
import unittest

from infraai.assets import save_asset, save_run, save_run_report
from infraai.survey_report import render_section_draft


def project():
    state = {"project_id": "p", "assets": {}, "runs": {}, "observations": {}, "candidates": {},
             "project_info": {"project_name": "합성 사업"}}
    save_asset(state, {"id": "P-1", "kind": "pipe", "length_m": 20, "upstream_node": "MH-1", "downstream_node": "MH-2"})
    save_asset(state, {"id": "MH-1", "kind": "manhole", "manhole_type": "NM"})
    save_run(state, {"id": "r1", "asset_id": "P-1", "inspection_id": "S1", "direction": "forward", "origin_known": True,
                     "distance_m": 12.5, "media": [{"id": "m1", "filename": "a.mp4"}]})
    save_run(state, {"id": "r2", "asset_id": "P-1", "inspection_id": "S2", "direction": "forward", "origin_known": True,
                     "distance_m": 20, "media": [{"id": "m2", "filename": "b.mp4"}]})
    state["observations"]["o1"] = {"id": "o1", "run_id": "r1", "code": "CL", "grade": "중", "distance_m": 3.2,
                                   "evidence": [{"media_id": "m1", "time_ms": 1000}]}
    return state


class RunReportTest(unittest.TestCase):
    def test_edits_only_report_fields_and_keeps_history(self):
        state = project()
        before = copy.deepcopy(state["runs"]["r1"])
        row = save_run_report(state, {"id": "r1", "actor": "판독자", "report_id": "MH1-03", "surveyor": " 조사자A ",
                                      "stop_reason": "곡관로", "surveyed_on": "2026-11-18"})
        self.assertEqual((row["report_id"], row["surveyor"], row["stop_reason"]), ("MH1-03", "조사자A", "곡관로"))
        self.assertEqual({k: v for k, v in row.items() if k in before}, before)
        self.assertEqual(len(state["run_history"]["r1"]), 1)
        cleared = save_run_report(state, {"id": "r1", "stop_reason": ""})
        self.assertNotIn("stop_reason", cleared)

    def test_rejects_camera_fields_and_bad_values(self):
        state = project()
        for payload in ({"id": "r1", "distance_m": 3}, {"id": "r1", "media": []}, {"id": "nope", "surveyor": "x"},
                        {"id": "r1", "surveyed_on": "18/11/2026"}, {"id": "r1", "surveyor": 3}):
            with self.assertRaises(ValueError, msg=payload):
                save_run_report(state, payload)
        self.assertNotIn("run_history", state)


class SectionDraftTest(unittest.TestCase):
    def test_draft_shows_one_section_with_draft_footer(self):
        state = project()
        save_run_report(state, {"id": "r1", "report_id": "MH1-03"})
        html = render_section_draft(state, "P-1", "S1", revision=7).decode()
        self.assertIn("MH1-03", html)
        self.assertIn("초안 · 검수 전 · r7", html)
        self.assertIn("균열길이", html)
        self.assertEqual(html.count('<section class="page">'), 1)

    def test_draft_defaults_to_latest_inspection_and_validates(self):
        state = project()
        self.assertIn("20.00m", render_section_draft(state, "P-1").decode())
        with self.assertRaises(ValueError):
            render_section_draft(state, "P-1", "S9")
        with self.assertRaises(ValueError):
            render_section_draft(state, "missing")


if __name__ == "__main__":
    unittest.main()
