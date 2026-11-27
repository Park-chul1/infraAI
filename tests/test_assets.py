import unittest

from infraai.assets import asset_summary, coverage, save_asset, save_run


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        save_asset(self.state, {"id": "00017", "kind": "pipe", "shape": "round", "length_m": 100,
                                "diameter_mm": 450, "material": "unmapped:X90",
                                "completed_on": "1999", "installed_on": "1998-12",
                                "source_values": {"diameter": "45", "unit": "cm"}})

    def run_record(self, rid, distance, direction="forward", **changes):
        data = {"id": rid, "asset_id": "00017", "inspection_id": "2025-I", "surveyed_on": "2025-01-03",
                "origin_known": True, "direction": direction, "distance_m": distance}
        data.update(changes)
        return save_run(self.state, data)

    def test_register_revision_and_geometry(self):
        box = save_asset(self.state, {"id": "00018", "shape": "box", "width_mm": 600, "height_mm": 450,
                                      "geometry": [[15, 32], [25, 37]]})
        self.assertEqual(box["geometry_status"], "unknown_crs")
        self.assertNotIn("upstream_node", box)
        row = save_asset(self.state, {"id": "00017", "material": "concrete"})
        self.assertEqual((row["completed_on"], row["installed_on"]), ("1999", "1998-12"))
        self.assertEqual(row["source_values"]["unit"], "cm")
        history = self.state["asset_history"]["00017"]
        self.assertEqual([r["material"] for r in history], ["unmapped:X90", "concrete"])
        save_asset(self.state, row)
        self.assertEqual(len(history), 2)

    def test_disjoint_then_partial_then_approved(self):
        self.run_record("A", 45)
        self.run_record("B", -30, "reverse")
        self.assertEqual(coverage(self.state, "00017")["unfilmed_intervals"], [[45, 70]])
        self.assertEqual(coverage(self.state, "00017")["travel_m"], 75)
        self.run_record("C", -55, "reverse")
        self.run_record("D", 10, inspection_id="new-partial", surveyed_on="2026-03-12")
        self.state["releases"] = {"001": {"status": "approved", "approved_at": "2026-05-12T03:00:00+00:00",
                                         "runs": {"A": self.state["runs"]["A"]}}}
        summary = asset_summary(self.state, "00017")
        self.assertEqual(summary["coverage"]["filmed_m"], 10)
        self.assertEqual(summary["latest_surveyed_on"], "2026-03-12")
        self.assertEqual(summary["latest_complete_surveyed_on"], "2025-01-03")
        self.assertEqual(summary["latest_approved_surveyed_on"], "2025-01-03")
        self.assertEqual(summary["latest_approved_on"], "2026-05-12")

    def test_bidirectional_blind_interval(self):
        self.run_record("a", 70, unreadable=[[30, 40], [55, 65]])
        self.run_record("b", -50, "reverse", unreadable=[[30, 40]])
        data = coverage(self.state, "00017")
        self.assertEqual(data["travel_m"], 120)
        self.assertEqual(data["overlap_m"], 20)
        self.assertEqual(data["unfilmed_m"], 0)
        # [60,65] blinded in both directions, [30,40] only covered by the forward camera
        self.assertEqual(data["unreadable_intervals"], [[30, 40], [60, 65]])
        self.assertEqual(data["readable_m"], 85)
        self.assertTrue(data["complete"])

    def test_unconfirmed_preserves_raw(self):
        self.run_record("a", 45)
        self.run_record("b", -13.9, "reverse", origin_known=False, distance_raw="−13.90 m", stop_reason="obstruction")
        got = coverage(self.state, "00017")
        self.assertEqual(got["travel_m"], 58.9)
        self.assertEqual(got["uncertain_runs"], ["b"])
        self.assertEqual(got["filmed_intervals"], [[0, 45]])
        self.assertIsNone(got["complete"])
        self.assertIsNone(got["unfilmed_m"])
        self.assertEqual(self.state["runs"]["b"]["distance_raw"], "−13.90 m")
        self.assertEqual(self.state["runs"]["b"]["stop_reason"], "obstruction")

    def test_length_revision_and_immutable_media(self):
        media = [{"id": "clip1", "filename": "demo.mp4", "fps": 25, "duration_ms": 10000}]
        initial = self.run_record("a", -10, "reverse", media=media)
        save_asset(self.state, {"id": "00017", "length_m": 110})
        self.assertEqual(coverage(self.state, "00017")["filmed_intervals"], [[90, 100]])
        self.assertEqual(self.run_record("a", -10, "reverse", media=media), initial)
        with self.assertRaises(ValueError):
            self.run_record("a", -10, "reverse", media=[dict(media[0], fps=30)])
        with self.assertRaises(ValueError):
            self.run_record("b", 10, media=[media[0], media[0]])
        self.run_record("c", 5)
        self.assertEqual(coverage(self.state, "00017")["uncertain_runs"], ["a", "c"])

    def test_manhole_height_and_unknowns(self):
        save_asset(self.state, {"id": "mh", "kind": "manhole", "depth_m": 1.9})
        save_run(self.state, {"id": "r", "asset_id": "mh", "distance_m": 1.45,
                              "direction": "forward", "origin_known": True})
        self.assertEqual(coverage(self.state, "mh")["unfilmed_m"], 0.45)
        save_asset(self.state, {"id": "missing"})
        self.assertIsNone(asset_summary(self.state, "missing")["latest_surveyed_on"])
        self.assertIsNone(coverage(self.state, "missing")["complete"])

    def test_bad_inputs_and_independent_surveys(self):
        for kwargs in [{"surveyed_on": "2026-02-30"}, {"media": [{"id": "v", "filename": "x", "fps": True}]},
                       {"unreadable": [[4, 31]]}, {"origin_known": 1}, {"distance_m": float("nan")}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.run_record("invalid", 30, **kwargs)
        self.run_record("a", 50, inspection_id="s1")
        self.run_record("b", -50, "reverse", inspection_id="s2")
        self.assertEqual(coverage(self.state, "00017")["filmed_m"], 50)
        with self.assertRaises(ValueError):
            coverage(self.state, "00017", "unknown")


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.profile = {
            "id": "register", "version": "2026-01",
            "columns": {"관로": "pipe_id", "규격": "diameter", "재질": "material", "깊이": "depth"},
            "units": {"규격": "mm"}, "raw_codes": {"재질": {"01": "concrete", "0": "unknown"}},
        }
        from infraai.assets import save_mapping
        save_mapping(self.state, self.profile)

    def test_version_and_project_isolation(self):
        from infraai.assets import save_mapping, map_source_row
        values = {"관로": "00017", "규격": 0, "재질": "01", "기타": None}
        preview = {"id": "register", "version": "2026-01", "values": values}
        result = map_source_row(self.state, preview)
        self.assertEqual(result["unmapped_columns"], ["기타"])
        self.assertEqual(result["fields"]["pipe_id"]["mapped_value"], "00017")
        self.assertEqual(result["fields"]["diameter"]["mapped_value"], 0)
        self.assertEqual(result["fields"]["diameter"]["unit"], "mm")
        self.assertEqual(result["fields"]["depth"]["status"], "missing")
        self.assertEqual(result["fields"]["material"]["mapped_value"], "concrete")
        modified = dict(self.profile, raw_codes={"재질": {"01": "clay"}})
        other_project = {}
        save_mapping(other_project, modified)
        self.assertEqual(map_source_row(other_project, preview)["fields"]["material"]["mapped_value"], "clay")
        with self.assertRaises(ValueError):
            save_mapping(self.state, modified)
        save_mapping(self.state, self.profile)
        save_mapping(self.state, dict(modified, version="revision-2"))
        self.assertEqual(map_source_row(self.state, preview)["fields"]["material"]["mapped_value"], "concrete")
        self.assertEqual(map_source_row(self.state, dict(preview, version="revision-2"))["fields"]["material"]["mapped_value"], "clay")
        self.assertEqual(values["재질"], "01")

    def test_raw_types_and_unresolved_codes(self):
        from infraai.assets import map_source_row
        for raw, status, decoded in [(None, "null", None), ("  ", "blank", "  "), (0, "unknown_code", None),
                                     ("0", "decoded", "unknown"), ("missing", "unknown_code", None)]:
            result = map_source_row(self.state, {"id": "register", "version": "2026-01", "values": {"재질": raw}})
            field = result["fields"]["material"]
            self.assertTrue(field["present"])
            self.assertEqual((field["status"], field["raw_value"], field["mapped_value"]), (status, raw, decoded))

    def test_resolve_published_source(self):
        from infraai.assets import map_source_row
        ref = {"source_id": "packet", "version": "v1", "table": "대장", "row_id": "0001"}
        self.state["sources"] = {"packet": {"versions": {"v1": {"rows": [
            {"table": "대장", "row_id": "0001", "values": {"관로": "00017"}}
        ]}}}}
        result = map_source_row(self.state, {"id": "register", "version": "2026-01", "source": ref})
        self.assertEqual(result["source"], ref)
        self.assertEqual(result["fields"]["pipe_id"]["mapped_value"], "00017")
        with self.assertRaises(ValueError):
            map_source_row(self.state, {"id": "register", "version": "2026-01", "source": dict(ref, row_id="other")})
