from copy import deepcopy
from io import BytesIO
import json
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from infraai.exports import export_release, summarize_release
from infraai.xlsx import workbook

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def bidirectional_release():
    """Synthetic 30 m pipe surveyed forward 0→18 m and reverse from the far node."""
    medium = {"id": "m1", "filename": "a.mov", "duration_ms": 60000, "fps": 10}
    base = {"asset_id": "P1", "inspection_id": "S1", "report_id": "R1", "origin_known": True,
            "reference_length_m": 30, "unreadable": [], "media": [medium]}
    runs = {"fwd": {**deepcopy(base), "id": "fwd", "direction": "forward", "distance_m": 18},
            "rev": {**deepcopy(base), "id": "rev", "direction": "reverse", "distance_m": 14},
            "nozero": {**deepcopy(base), "id": "nozero", "direction": "forward", "distance_m": 5,
                       "origin_known": False}}

    def obs(oid, run, distance, code, **extra):
        return {"id": oid, "run_id": run, "actor": "reader", "code": code, "category": "structure",
                "distance_m": distance, "evidence": [{"media_id": "m1", "time_ms": 1000, "export_allowed": True}],
                **extra}
    observations = {o["id"]: o for o in (
        obs("a-late", "fwd", 12.5, "CL", grade=2),
        obs("b-early", "fwd", 3.0, "JD", grade=1),
        obs("c-rev-near-end", "rev", 2.0, "CL", grade=3),   # 30 - 2 = 28 m
        obs("d-rev-mid", "rev", 10.0, "BK", grade=2),       # 30 - 10 = 20 m
        obs("e-negative", "rev", -1.5, "CL", raw_distance="-1.5"),
        obs("f-nozero", "nozero", 2.0, "RT"),
        obs("g-nodist", "fwd", None, "=HYPERLINK(\"x\")"),
    )}
    release = {"id": "v1", "project_id": "p", "status": "approved", "approved_by": "checker",
               "approved_at": "2026-12-02T00:00:00Z", "submitted_by": "reader", "reason": None,
               "assets": {"P1": {"id": "P1", "kind": "pipe", "length_m": 31}},
               "runs": runs, "observations": observations}
    return {"project_id": "p", "releases": {"v1": release}}


def sheet_rows(data, index):
    with ZipFile(BytesIO(data)) as z:
        root = ElementTree.fromstring(z.read(f"xl/worksheets/sheet{index}.xml"))
    rows = []
    for row in root.iterfind(".//m:sheetData/m:row", NS):
        values = []
        for cell in row.iterfind("m:c", NS):
            text = cell.find("m:is/m:t", NS)
            value = cell.find("m:v", NS)
            values.append(text.text if text is not None else (value.text if value is not None else None))
        rows.append(values)
    return rows


class OrderingTests(unittest.TestCase):
    def setUp(self):
        self.state = bidirectional_release()

    def records(self):
        with ZipFile(BytesIO(export_release(self.state, "v1"))) as z:
            return json.loads(z.read("records.json"))["observations"], z

    def test_forward_and_reverse_rows_sort_on_one_axis(self):
        rows, _ = self.records()
        order = [r["observation_id"] for r in rows]
        self.assertEqual(order[:4], ["b-early", "a-late", "d-rev-mid", "c-rev-near-end"])
        positions = {r["observation_id"]: r["position_m"] for r in rows}
        self.assertEqual((positions["d-rev-mid"], positions["c-rev-near-end"]), (20, 28))

    def test_run_length_wins_over_current_register_length(self):
        rows, _ = self.records()
        # Asset register now says 31 m; the run was recorded against 30 m.
        self.assertEqual(next(r for r in rows if r["observation_id"] == "c-rev-near-end")["position_m"], 28)

    def test_unprovable_positions_are_kept_last_with_reason(self):
        rows, _ = self.records()
        tail = {r["observation_id"]: r["position_status"] for r in rows[4:]}
        self.assertEqual(tail, {"e-negative": "out_of_range", "f-nozero": "origin_unknown",
                                "g-nodist": "distance_missing"})
        neg = next(r for r in rows if r["observation_id"] == "e-negative")
        self.assertEqual((neg["raw_distance"], neg["distance_m"], neg["position_m"]), ("-1.5", -1.5, None))
        self.assertEqual(summarize_release(self.state, "v1")["unresolved_position_count"], 3)

    def test_unknown_direction_is_not_guessed(self):
        self.state["releases"]["v1"]["runs"]["rev"]["direction"] = "unknown"
        rows, _ = self.records()
        self.assertEqual(next(r for r in rows if r["observation_id"] == "d-rev-mid")["position_status"],
                         "direction_unknown")

    def test_export_is_still_deterministic(self):
        self.assertEqual(export_release(self.state, "v1"), export_release(self.state, "v1"))


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        with ZipFile(BytesIO(export_release(bidirectional_release(), "v1"))) as z:
            self.xlsx = z.read("anomaly-summary.xlsx")
            self.manifest = json.loads(z.read("manifest.json"))
            self.html = z.read("report.html").decode()

    def test_listed_in_manifest_and_sheets_present(self):
        self.assertIn("anomaly-summary.xlsx", self.manifest["files"])
        with ZipFile(BytesIO(self.xlsx)) as z:
            book = ElementTree.fromstring(z.read("xl/workbook.xml"))
        names = [s.get("name") for s in book.iterfind(".//m:sheet", NS)]
        overall = dict((r[0], r[1]) for r in sheet_rows(self.xlsx, 7)[1:])
        self.assertEqual(int(overall["조사 관로 수"]), len(sheet_rows(self.xlsx, 3)) - 1)
        self.assertIn("등급 미산정 관로 수", overall)
        self.assertEqual(names, ["개요", "이상항목집계", "관로별요약", "관측상세", "조사범위", "위치미확정", "사업총괄", "보수검토", "관로별보수"])

    def test_tally_counts_by_code_and_grade(self):
        tally = sheet_rows(self.xlsx, 2)
        self.assertEqual(tally[0][:5], ["보고서", "시설", "조사", "이상항목", "등급"])
        cl = [r for r in tally[1:] if r[3] == "CL"]
        self.assertEqual(sorted((r[4] or "", r[5]) for r in cl), [("", "1"), ("2", "1"), ("3", "1")])

    def test_detail_sheet_follows_pipe_order_and_keeps_formula_text_inert(self):
        detail = sheet_rows(self.xlsx, 4)
        self.assertEqual([r[5] for r in detail[1:5]], ["b-early", "a-late", "d-rev-mid", "c-rev-near-end"])
        self.assertEqual(detail[3][3], "역주행")
        with ZipFile(BytesIO(self.xlsx)) as z:
            sheet = z.read("xl/worksheets/sheet4.xml").decode()
        self.assertNotIn("<f>", sheet)
        self.assertIn("=HYPERLINK(&quot;x&quot;)", sheet.replace('"', "&quot;"))

    def test_per_pipe_summary(self):
        rows = sheet_rows(self.xlsx, 3)
        self.assertEqual(rows[0][:6], ["관로", "조사", "연장(m)", "총주행거리(m)", "미주행거리(m)", "완주여부"])
        self.assertEqual(rows[1][:2], ["P1", "S1"])
        self.assertEqual(rows[1][8:], ["미산정", "미산정"])

    def test_html_report_shows_direction_and_print_layout(self):
        self.assertIn("<th>방향</th>", self.html)
        self.assertIn("@media print", self.html)
        self.assertLess(self.html.index("b-early"), self.html.index("c-rev-near-end"))


class WriterTests(unittest.TestCase):
    def test_rejects_bad_sheet_names_and_ragged_rows(self):
        with self.assertRaises(ValueError):
            workbook([("a/b", ["x"], [])])
        with self.assertRaises(ValueError):
            workbook([("ok", ["x", "y"], [[1]])])
        with self.assertRaises(ValueError):
            workbook([])

    def test_control_characters_are_replaced(self):
        data = workbook([("s", ["x"], [["a\x01b"]])])
        self.assertEqual(sheet_rows(data, 1)[1], ["a�b"])


if __name__ == "__main__":
    unittest.main()
