import json
import random
import unittest
from http.client import HTTPConnection
from tempfile import TemporaryDirectory
from threading import Thread

from infraai.risk import (fit_sinkhole_model, grid, match_events, pipe_factors, risk_report,
                          save_subsidence_events, score_pipes)
from infraai.server import make_server
from infraai.store import Store

LON0, LAT0 = 127.0, 37.5
DEG_M = 1 / 111000  # ≈ degrees per metre (good enough for synthetic layouts)


def pipe(pid, x_m, y_m, length_m=40.0, **attrs):
    start = [LON0 + x_m * DEG_M * 1.26, LAT0 + y_m * DEG_M]
    end = [start[0] + length_m * DEG_M * 1.26, start[1]]
    return {"id": pid, "kind": "pipe", "crs": "EPSG:4326", "length_m": length_m,
            "geometry": {"type": "LineString", "coordinates": [start, end]}, **attrs}


def base_state():
    return {"project_id": "p", "assets": {}, "runs": {}, "observations": {}, "sources": {}}


def inspect(state, asset_id, run_id, surveyed_on, *defects):
    state["runs"][run_id] = {"id": run_id, "asset_id": asset_id, "inspection_id": run_id, "surveyed_on": surveyed_on}
    for n, (code, score) in enumerate(defects):
        obs_id = f"{run_id}-{n}"
        state["observations"][obs_id] = {"id": obs_id, "run_id": run_id, "code": code, "structure_score": score}


class PipeScoreTests(unittest.TestCase):
    def setUp(self):
        st = base_state()
        st["assets"]["OLD"] = pipe("OLD", 0, 0, installed_on="1985", material="흄관", diameter_mm=800, depth_m=1.0)
        st["assets"]["NEW"] = pipe("NEW", 0, 50, installed_on="2018-04-01", material="PE", diameter_mm=300, depth_m=2.8)
        st["assets"]["BARE"] = pipe("BARE", 0, 100)
        st["assets"]["MH"] = {"id": "MH", "kind": "manhole", "lon": LON0, "lat": LAT0}
        inspect(st, "OLD", "old-2019", "2019-05-01", ("CL", 5))
        inspect(st, "OLD", "old-2025", "2025-09-10", ("BK", 40), ("JD", 10))
        inspect(st, "NEW", "new-2025", "2025-09-10", ("CL", 5))
        self.state = st

    def test_old_damaged_pipe_ranks_first_with_drivers(self):
        rows = score_pipes(self.state, as_of="2026-12-03")
        self.assertEqual([r["asset_id"] for r in rows], ["OLD", "NEW", "BARE"])
        old = rows[0]
        self.assertEqual(old["grade"], 5)
        self.assertEqual(old["coverage"], 0.95)  # slope unknown
        self.assertEqual(old["facts"]["inspection_id"], "old-2025")  # latest survey only
        self.assertEqual(old["facts"]["cctv"]["soil_path_defects"], ["이음부", "파손"])
        self.assertEqual([d["factor"] for d in old["drivers"]], ["soil_path", "age", "cctv_structure"])
        self.assertLess(rows[1]["score"], 0.2)

    def test_unknown_factors_are_not_read_as_safe(self):
        bare = {r["asset_id"]: r for r in score_pipes(self.state)}["BARE"]
        self.assertIsNone(bare["score"])
        self.assertEqual(bare["coverage"], 0)
        factors, facts = pipe_factors(self.state, self.state["assets"]["OLD"], "2026-01-01")
        self.assertEqual(factors["age"], 1.0)  # 41 years >= 40

    def test_run_without_observations_is_unread_not_clean(self):
        inspect(self.state, "BARE", "bare-2026", "2026-01-01")
        bare = {r["asset_id"]: r for r in score_pipes(self.state)}["BARE"]
        self.assertIsNone(bare["factors"]["cctv_structure"])
        self.assertIsNone(bare["factors"]["soil_path"])

    def test_addon_score_joins_parent_defect(self):
        self.state["observations"]["old-2025-2"] = {"id": "old-2025-2", "run_id": "old-2025", "code": "IF",
                                                    "structure_score": 30, "score_parent": "old-2025-0"}
        old = score_pipes(self.state)[0]
        self.assertEqual(old["facts"]["cctv"]["max_structure_score"], 70)

    def test_project_code_table_counts_as_soil_path(self):
        self.state["code_labels"] = {"XI": {"label": "침입수", "facility": "관로"}}
        inspect(self.state, "NEW", "new-2026", "2026-03-01", ("XI", 0))
        new = {r["asset_id"]: r for r in score_pipes(self.state)}["NEW"]
        self.assertEqual(new["facts"]["cctv"]["soil_path_defects"], ["침입수"])


class EventAndModelTests(unittest.TestCase):
    def test_events_match_nearest_pipe_within_limit(self):
        st = base_state()
        st["assets"]["A"] = pipe("A", 0, 0)
        st["assets"]["B"] = pipe("B", 0, 30)
        save_subsidence_events(st, {"source": "합성", "events": [
            {"id": "e1", "lon": LON0 + 20 * DEG_M * 1.26, "lat": LAT0 + 3 * DEG_M},
            {"id": "e2", "lon": LON0 + 20 * DEG_M * 1.26, "lat": LAT0 + 200 * DEG_M}]})
        matched, unmatched = match_events(st, 20)
        self.assertEqual(list(matched), ["A"])
        self.assertAlmostEqual(matched["A"][0]["distance_m"], 3, delta=0.3)
        self.assertEqual(unmatched, ["e2"])
        with self.assertRaisesRegex(ValueError, "다른 사고"):
            save_subsidence_events(st, {"source": "합성", "events": [{"id": "e1", "lon": LON0, "lat": LAT0}]})
        with self.assertRaisesRegex(ValueError, "source"):
            save_subsidence_events(st, {"events": [{"id": "e3", "lon": LON0, "lat": LAT0}]})

    def synthetic_city(self, n=120, seed=3):
        rng = random.Random(seed)
        st = base_state()
        events = []
        for i in range(n):
            pid = f"P{i:03d}"
            x, y = (i % 12) * 60, (i // 12) * 60
            year = rng.randint(1975, 2020)
            bad = rng.random() < 0.4
            st["assets"][pid] = pipe(pid, x, y, installed_on=str(year), material=rng.choice(["흄관", "PE"]),
                                     diameter_mm=rng.choice([300, 450, 600, 900]))
            inspect(st, pid, f"r{i}", "2025-06-01", *([("BK", 40)] if bad else [("CL", 5)]))
            risk = (0.6 if bad else 0.0) + (2020 - year) / 90
            if rng.random() < risk * 0.8:
                events.append({"id": f"e{i}", "lon": LON0 + (x + 20) * DEG_M * 1.26, "lat": LAT0 + (y + 2) * DEG_M})
        save_subsidence_events(st, {"source": "합성", "events": events})
        return st

    def test_fit_learns_signal_and_reports_cv_auc(self):
        st = self.synthetic_city()
        model = fit_sinkhole_model(st, {"id": "m1", "as_of": "2026-01-01"})
        self.assertGreater(model["cv_auc"], 0.75)
        self.assertGreater(model["weights"][list(model["factors"]).index("cctv_structure")], 0)
        rows = score_pipes(st, model_id="m1")
        self.assertTrue(all("probability" in r for r in rows))
        self.assertGreaterEqual(rows[0]["probability"], rows[-1]["probability"])
        self.assertEqual(fit_sinkhole_model(st, {"id": "m1", "as_of": "2026-01-01"})["weights"], model["weights"])

    def test_fit_refuses_too_few_events(self):
        st = base_state()
        st["assets"]["A"] = pipe("A", 0, 0, installed_on="1990")
        with self.assertRaisesRegex(ValueError, "기본 지수"):
            fit_sinkhole_model(st, {})

    def test_grid_cells_and_hotspot(self):
        st = self.synthetic_city()
        collection = grid(st, 100)
        self.assertTrue(collection["features"])
        cell = collection["features"][0]
        self.assertEqual(cell["geometry"]["type"], "Polygon")
        self.assertEqual(len(cell["geometry"]["coordinates"][0]), 5)
        self.assertEqual(sum(len(f["properties"]["pipes"]) for f in collection["features"]), 120)
        self.assertTrue(any(f["properties"]["gi_z"] is not None for f in collection["features"]))
        with self.assertRaises(ValueError):
            grid(st, 1)

    def test_report_lists_nearby_events(self):
        st = self.synthetic_city()
        report = risk_report(st)
        self.assertEqual(sum(report["grade_counts"].values()), 120)
        self.assertTrue(any(r["events_nearby"] for r in report["pipes"]))


class GisImportTests(unittest.TestCase):
    def test_pipe_depth_and_slope_are_imported(self):
        from infraai.public_data import import_gis_assets
        st = base_state()
        layer = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"시설구분": "관로", "관리번호": "P1", "관경": 600, "관재질": "흄관",
                                               "설치년도": "1988", "심도": 1.1, "구배": 0.3},
             "geometry": {"type": "LineString", "coordinates": [[LON0, LAT0], [LON0 + 0.0005, LAT0]]}}]}
        import_gis_assets(st, {"source_id": "g", "version": "1", "provider": "합성", "license": "agency-agreement",
                               "crs": "EPSG:4326", "geojson": layer})
        self.assertEqual((st["assets"]["P1"]["depth_m"], st["assets"]["P1"]["slope_pct"]), (1.1, 0.3))
        row = score_pipes(st, as_of="2026-12-03")[0]
        self.assertEqual(row["coverage"], 0.55)  # no CCTV yet
        self.assertEqual(row["grade"], 5)


class HttpTests(unittest.TestCase):
    def test_endpoints(self):
        with TemporaryDirectory() as tmp:
            store = Store(f"{tmp}/db.sqlite")
            store.create("p", {"assets": {"A": pipe("A", 0, 0, installed_on="1980", material="흄관")}})
            server = make_server(store, 0)
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                host = f"127.0.0.1:{server.server_port}"
                def call(method, path, body=None):
                    c = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    c.request(method, path, json.dumps(body) if body else None,
                              {"Host": host, "Content-Type": "application/json"})
                    r = c.getresponse()
                    return r.status, json.loads(r.read())
                status, body = call("POST", "/api/projects/p/actions/save_subsidence_events",
                                    {"expected_revision": 0, "payload": {"source": "합성", "events": [
                                        {"id": "e1", "lon": LON0, "lat": LAT0, "occurred_on": "2024-07-01"}]}})
                self.assertEqual(status, 200, body)
                status, body = call("GET", "/api/projects/p/sinkhole-risk?as_of=2026-12-03")
                self.assertEqual(status, 200, body)
                self.assertEqual(body["pipes"][0]["asset_id"], "A")
                self.assertEqual(body["pipes"][0]["events_nearby"][0]["event_id"], "e1")
                status, body = call("GET", "/api/projects/p/sinkhole-grid?cell_m=50")
                self.assertEqual(status, 200, body)
                self.assertEqual(body["cell_m"], 50)
                status, body = call("GET", "/api/projects/p/sinkhole-risk?model=nope")
                self.assertEqual(status, 404)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
