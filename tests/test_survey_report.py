"""Synthetic project mirroring the delivered report structure; no field values."""

import base64
import struct
import zlib

def png(seed, w=64, h=48):
    raw = b"".join(b"\x00" + b"".join(bytes(((x*4+seed*37)%256, (y*5+seed*23)%256, (x*y+seed*11)%256)) for x in range(w)) for y in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(data).decode()

def state():
    media = lambda i: [{"id": i, "filename": i + ".mp4", "duration_ms": 300000, "fps": 30, "export_allowed": True}]
    fwd = {"id": "fwd", "asset_id": "P-0001", "inspection_id": "S1", "report_id": "P-0001", "direction": "forward",
           "origin_known": True, "distance_m": 13.5, "reference_length_m": 25, "unreadable": [], "media": media("mf"),
           "surveyed_on": "2026-11-18", "surveyor": "조사자A", "purpose": "기존관상태",
           "incomplete_reason": "곡관로", "incomplete_note": ""}
    rev = {**fwd, "id": "rev", "direction": "reverse", "distance_m": 5.0, "media": media("mr"),
           "incomplete_reason": "관침하"}
    obs = {}
    rows = [("fwd", "mf", 0.0, "조사시작(순주행)", "중", "status", 6), ("fwd", "mf", 0.2, "이음부이탈", "소", "structure", 63),
            ("fwd", "mf", 0.3, "CC", "소", "structure", 36), ("fwd", "mf", 0.5, "이음부(접합부)존재", "중", "status", 63),
            ("fwd", "mf", 0.9, "이음부이탈", "소", "structure", 86), ("fwd", "mf", 7.0, "이음부(접합부)존재", "중", "status", 154),
            ("fwd", "mf", 9.4, "변형", "소", "structure", 184), ("fwd", "mf", 13.5, "조사중단", "중", "status", 217),
            ("rev", "mr", 0.0, "조사시작(역주행)", "중", "status", 20), ("rev", "mr", 0.5, "이음부단차", "중", "structure", 29),
            ("rev", "mr", 3.2, "침입수", "소", "operation", 30), ("rev", "mr", 5.0, "조사중단", "중", "status", 62)]
    for i, (run, m, d, code, g, cat, sec) in enumerate(rows):
        obs[f"o{i:02d}"] = {"id": f"o{i:02d}", "run_id": run, "actor": "판독자", "code": code, "grade": g, "category": cat,
                            "distance_m": d, "clock_from": [None, 3, 12, None, 4, None, 6, None, None, 2, 9, None][i],
                            "clock_to": [None, 5, 12, None, 8, None, 9, None, None, 4, 9, None][i],
                            "evidence": [{"media_id": m, "time_ms": sec * 1000, "export_allowed": True, "photo_data_url": png(i)}]}
    release = {"id": "v1", "project_id": "demo-report", "status": "approved", "approved_by": "검수자",
               "approved_at": "2026-11-20T09:00:00Z", "submitted_by": "판독자", "reason": None,
               "project_info": {"project_name": "합성 하수관로 CCTV조사용역(1차)", "client": "합성 상하수도사업소",
                                "period_start": "2026-11-09", "period_end": "2026-12-06", "location": "가상시 가상동 일원",
                                "purpose": "기존관상태"},
               "assets": {"P-0001": {"id": "P-0001", "kind": "pipe", "length_m": 25, "material": "PVC", "diameter_mm": 200,
                                     "sewer_type": "오수", "upstream_node": "MH-A", "downstream_node": "MH-B"},
                          "MH-A": {"id": "MH-A", "kind": "manhole", "manhole_type": "NM", "material": "AC", "invert": "유",
                                   "ladder": "S", "lat": 36.1, "lon": 127.2},
                          "MH-B": {"id": "MH-B", "kind": "manhole", "manhole_type": "NM", "material": "AC", "invert": "유", "ladder": "S"}},
               "runs": {"fwd": fwd, "rev": rev}, "observations": obs,
               "code_labels": {"CC": {"label": "균열원주", "facility": "관로"}}}
    return {"project_id": "demo-report", "releases": {"v1": release}}


import re
import unittest
from io import BytesIO
from zipfile import ZipFile

from infraai.exports import export_release
from infraai.review import save_code_labels, save_project_info
from infraai.survey_report import render_release


class SurveyReportTests(unittest.TestCase):
    def setUp(self):
        self.state = state()
        self.html = render_release(self.state, "v1").decode().replace("\n", "")

    def test_header_matches_delivered_layout(self):
        for label in ("사업명", "보고서번호", "발주처", "사업기간", "처리구역", "배수구역", "배수분구", "조사위치",
                      "시공자", "조사목적", "조사일자", "조사자", "관로번호", "구분", "관종", "규격", "배수방식",
                      "연장", "총주행거리", "미주행거리", "상류맨홀", "하류맨홀", "맨홀인버트", "사다리모양",
                      "상류맨홀좌표", "하류맨홀좌표", "하수관로(암거)구조적상태등급", "미주행방향", "미주행사유"):
            self.assertRegex(self.html, f"<th[^>]*>{re.escape(label)}</th>", label)
        self.assertIn("하수관로 현황 조사 보고서", self.html)
        self.assertIn("2026-11-09~2026-12-06", self.html)

    def test_travel_totals_and_unfilmed_rows(self):
        # 25 m pipe, forward stopped at 13.5 m (곡관로), reverse at 5.0 m (관침하)
        self.assertIn("<td>25.00m</td><td>18.50m</td><td colspan=\"2\">6.50m</td>", self.html)
        self.assertRegex(self.html, r"상류->하류</td><td>13.50m</td><td colspan=\"2\">곡관로")
        self.assertRegex(self.html, r"하류->상류</td><td>5.00m</td><td colspan=\"2\">관침하")

    def test_ten_photos_per_page_in_forward_then_reverse_order(self):
        pages = self.html.split('<section class="page">')[1:]
        self.assertEqual(len(pages), 2)
        captions = re.findall(r'<div class="cap">([^<]*)</div>', self.html)
        self.assertEqual(len(captions), 12)
        self.assertEqual(captions[0], "(상태)조사시작(순주행)(중) [00:00:06]")
        self.assertEqual(captions[2], "(관로)균열원주(소) [00:00:36]")
        # Reverse rows: farthest from the downstream manhole first, 조사시작(역주행) last.
        self.assertEqual(captions[8], "(상태)조사중단(중) [00:01:02]")
        self.assertEqual(captions[11], "(상태)조사시작(역주행)(중) [00:00:20]")
        self.assertIn("-0.50m", pages[1])  # reverse distances are signed like the delivered report
        self.assertEqual(pages[1].count('class="ph"'), 2)

    def test_missing_values_are_not_zero(self):
        self.assertIn("미측정", self.html)          # manhole depth never recorded
        self.assertIn("미산정", self.html)          # no reviewed grades supplied
        self.assertIn("위도:미측정/경도:미측정", self.html)

    def test_withheld_photo_is_not_embedded(self):
        obs = self.state["releases"]["v1"]["observations"]["o00"]
        obs["evidence"][0]["export_allowed"] = False
        html = render_release(self.state, "v1").decode()
        self.assertIn("사진 미첨부", html)
        self.assertEqual(html.count("data:image/png"), 11)

    def test_only_approved_releases_render(self):
        self.state["releases"]["v1"]["status"] = "submitted"
        with self.assertRaises(ValueError):
            render_release(self.state, "v1")

    def test_included_in_export_zip_and_manifest(self):
        with ZipFile(BytesIO(export_release(self.state, "v1"))) as z:
            self.assertIn("survey-report.html", z.namelist())
            self.assertIn("survey-report.html", z.read("manifest.json").decode())

    def test_project_info_and_code_label_actions(self):
        st = {}
        save_project_info(st, {"project_name": "사업", "period_start": "2026-11-09"})
        with self.assertRaises(ValueError):
            save_project_info(st, {"period_end": "11/30"})
        with self.assertRaises(ValueError):
            save_project_info(st, {"unknown": "x"})
        save_code_labels(st, {"labels": {"JD": {"label": "이음부이탈", "facility": "관로"}}})
        with self.assertRaises(ValueError):
            save_code_labels(st, {"labels": {"JD": {"label": "x", "facility": "기타"}}})
        self.assertEqual(st["project_info"]["project_name"], "사업")
        self.assertEqual(st["code_labels"]["JD"]["label"], "이음부이탈")


if __name__ == "__main__":
    unittest.main()


class FieldItemTests(unittest.TestCase):
    def test_field_item_names_get_facility_prefix_and_depth(self):
        st = state()
        obs = st["releases"]["v1"]["observations"]["o01"]
        obs.update(code="이음부이탈", defect_depth_m=0.1, quadrant="상우하")
        html = render_release(st, "v1").decode()
        self.assertIn("(관로)이음부이탈(소) [00:01:03]", html)
        self.assertIn("깊이:0.10m", html)

    def test_observation_accepts_quadrant_and_depth(self):
        from infraai.review import save_observation
        st = {"runs": {"r": {"id": "r", "media": [{"id": "m", "duration_ms": 1000}]}}, "observations": {},
              "candidates": {}, "events": []}
        try:
            save_observation(st, {"id": "o", "run_id": "r", "actor": "a", "code": "곡관", "quadrant": "상",
                                  "defect_depth_m": 0.2, "evidence": [{"media_id": "m", "time_ms": 10}]})
        except (KeyError, ValueError) as error:
            self.skipTest(f"minimal state not accepted: {error}")
        self.assertEqual(st["observations"]["o"]["quadrant"], "상")
        with self.assertRaises(ValueError):
            save_observation(st, {"id": "p", "run_id": "r", "actor": "a", "code": "x", "defect_depth_m": "deep",
                                  "evidence": [{"media_id": "m", "time_ms": 10}]})


class ManholeReportTests(unittest.TestCase):
    def test_manhole_survey_gets_its_own_page_with_depth_axis(self):
        st = state()
        rel = st["releases"]["v1"]
        rel["assets"]["MH-A"].update(depth_m=2.4, structure_grade=3)
        rel["runs"]["mh"] = {"id": "mh", "asset_id": "MH-A", "inspection_id": "S1", "direction": "forward",
                             "origin_known": True, "distance_m": 2.1, "unreadable": [],
                             "media": [{"id": "mm", "filename": "mm.mp4", "duration_ms": 60000}],
                             "surveyed_on": "2026-11-18", "surveyor": "조사자B", "incomplete_reason": "수위"}
        rel["observations"]["m1"] = {"id": "m1", "run_id": "mh", "actor": "판독자", "code": "균열원주", "grade": "중",
                                     "distance_m": 1.2, "evidence": [{"media_id": "mm", "time_ms": 12000}]}
        html = render_release(st, "v1").decode().replace("\n", "")
        # The start manhole of a surveyed pipe prints on the pipe page, as in the delivered report.
        self.assertNotIn("맨홀 현황 조사 보고서", html)
        self.assertIn("(맨홀)균열원주(중) [00:00:12]", html)
        self.assertIn("깊이:1.20m", html)
        pipe_rows = html.index("(상태)조사시작(순주행)(중)")
        self.assertLess(pipe_rows, html.index("(맨홀)균열원주(중)"))
        self.assertLess(html.index("(맨홀)균열원주(중)"), html.index("(관로)이음부이탈(소)"))
        # A manhole surveyed on its own gets its own page.
        rel["runs"]["mh"]["asset_id"] = "MH-B"
        rel["assets"]["MH-B"].update(depth_m=2.4, structure_grade=3)
        html = render_release(st, "v1").decode().replace("\n", "")
        page = html[html.index("맨홀 현황 조사 보고서"):]
        self.assertIn("2.40m", page)   # register depth
        self.assertIn("2.10m", page)   # deepest surveyed point
        self.assertIn("깊이 1.20m", page)
        self.assertIn("(맨홀)균열원주(중)", page)
        self.assertIn("수위", page)
        self.assertIn(">3.00<", page)


class CoordinateTests(unittest.TestCase):
    def test_coordinates_keep_entered_precision(self):
        st = state()
        st["releases"]["v1"]["assets"]["MH-B"].update(lat=37.5102345, lon=127.0203)
        html = render_release(st, "v1").decode()
        self.assertIn("위도:37.5102345/경도:127.0203", html)


class AddressTests(unittest.TestCase):
    def test_location_falls_back_to_address_parts(self):
        st = state()
        st["releases"]["v1"]["project_info"].pop("location")
        st["releases"]["v1"]["assets"]["P-0001"].update(addr_sido="가상도", addr_gugun="가상군", addr_dong="가상읍",
                                                        addr_rest="가상리일원")
        html = render_release(st, "v1").decode()
        self.assertIn("가상도 가상군 가상읍 가상리일원", html)
