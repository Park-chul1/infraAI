import unittest

from infraai.exports import _rehab_rows
from infraai.geo import release_geojson


class GeoJsonTests(unittest.TestCase):
    def test_pipe_with_missing_end_is_listed_not_fatal(self):
        release = {"assets": {
            "MH1": {"kind": "manhole", "lat": "37.5", "lon": "127.0"},
            "MH2": {"kind": "manhole", "lat": 37.501, "lon": 127.001},
            "MH3": {"kind": "manhole"},
            "P1": {"kind": "pipe", "upstream_node": "MH1", "downstream_node": "MH2", "length_m": 30},
            "P2": {"kind": "pipe", "upstream_node": "MH2", "downstream_node": "MH3"},
            "P3": {"kind": "pipe"},
        }}
        fc = release_geojson(release, {"P1": {"physical_defect_count": 2}})
        kinds = {f["properties"]["asset_id"]: f["geometry"]["type"] for f in fc["features"]}
        self.assertEqual(kinds, {"MH1": "Point", "MH2": "Point", "P1": "LineString"})
        p1 = next(f for f in fc["features"] if f["properties"]["asset_id"] == "P1")
        self.assertEqual(p1["geometry"]["coordinates"], [[127.0, 37.5], [127.001, 37.501]])
        self.assertEqual(p1["properties"]["physical_defect_count"], 2)
        skipped = {s["asset_id"]: s["reason"] for s in fc["skipped"]}
        self.assertEqual(set(skipped), {"MH3", "P2", "P3"})
        self.assertIn("MH3", skipped["P2"])

    def test_out_of_range_coordinates_are_rejected(self):
        fc = release_geojson({"assets": {"M": {"kind": "manhole", "lat": 127, "lon": 37}}})
        self.assertEqual(fc["features"], [])


class RehabTests(unittest.TestCase):
    def test_only_reviewed_grade_four_and_above_are_listed(self):
        summary = {"scoring": {"units": [
            {"asset_id": "P", "inspection_id": "I", "unit_id": "1", "structure_grade": 2, "operation_grade": 1,
             "observation_ids": []},
            {"asset_id": "P", "inspection_id": "I", "unit_id": "2", "structure_grade": 4, "operation_grade": 1,
             "observation_ids": ["o1", "o2"]},
            {"asset_id": "P", "inspection_id": "I", "unit_id": "3", "structure_grade": 1, "operation_grade": 5,
             "observation_ids": ["o3"]},
        ]}}
        obs = [{"observation_id": "o1", "code": "CL"}, {"observation_id": "o2", "code": "CL"},
               {"observation_id": "o3", "code": "DS"}]
        rows, pipes = _rehab_rows(summary, obs)
        self.assertEqual([r[2] for r in rows], ["2", "3"])
        self.assertEqual(rows[0][5:8], ["보수 검토", "CL", "o1, o2"])
        self.assertEqual(rows[1][5], "긴급보수 검토")
        self.assertEqual(rows[0][8], "")
        self.assertEqual(pipes, [["P", "I", 3, 2, 66.7, 1]])


if __name__ == "__main__":
    unittest.main()


class OverallTests(unittest.TestCase):
    def test_manholes_are_counted_apart_from_pipes(self):
        from infraai.exports import _overall_rows
        summary = {"assets": [{"asset_id": "P", "kind": "pipe"}, {"asset_id": "M", "kind": "manhole"}],
                   "physical_defect_count": 3, "scoring": {"units": [
                       {"asset_id": "P", "inspection_id": "I", "structure_grade": 4, "operation_grade": 1}]}}
        per_pipe = [["P", "I", 25, 18.5, 6.5, "미완주"], ["M", "I", 2.4, 2.1, 0.3, "미완주"]]
        rows = dict(_overall_rows(summary, per_pipe))
        self.assertEqual((rows["조사 관로 수"], rows["조사 맨홀 수"], rows["관 연장 합계(m)"]), (1, 1, 25))
        self.assertEqual(rows["최고 본 등급 4등급 관로 수"], 1)
        self.assertEqual(rows["미완주 관로 수"], 1)


class ManholeGradeInputTests(unittest.TestCase):
    def test_grades_are_integers_one_to_five(self):
        from infraai.assets import save_asset
        st = {}
        save_asset(st, {"id": "M", "kind": "manhole", "structure_grade": 3, "operation_grade": 1})
        save_asset(st, {"id": "P", "kind": "pipe", "structure_grade": 2})  # register's prior grade
        for bad in ({"id": "M2", "kind": "manhole", "structure_grade": 6},
                    {"id": "M3", "kind": "manhole", "operation_grade": 2.5}):
            with self.assertRaises(ValueError):
                save_asset(st, bad)
