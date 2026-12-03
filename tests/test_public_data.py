import base64
import json
import os
from unittest import mock
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from http.client import HTTPConnection

from infraai.basemap import TileProxy, load_config
from infraai.crs import parse_epsg, to_wgs84
from infraai.demo import ensure_demo
from infraai.geo import release_geojson
from infraai.public_data import import_gis_assets
from infraai.server import make_server, project_map
from infraai.store import Store

SAMPLE = Path(__file__).parents[1] / "examples/public_gis/synthetic-sewer-epsg5186.geojson"
# Reference values from PROJ 9 (pyproj) for Seoul City Hall and Busan City Hall.
REFERENCE = {
    5186: [(198047.52682016182, 551862.8350036372), (389076.8035813294, 288993.75599273696)],
    5185: [(374750.92410966975, 553701.9817819666), (571345.3345019056, 294636.99848479935)],
    5187: [(21343.5132972626, 553785.1332882579), (206886.27284094488, 287022.72275203175)],
    5188: [(-155416.78782982082, 559475.4235928745), (24698.586208263732, 288716.6035726504)],
    5179: [(953892.2107770012, 1952009.9410217644), (1143467.3796645734, 1688281.9820715075)],
    5174: [(197977.90515902848, 451557.6553309477), (389004.19066283514, 188683.78154512763)],
}
LONLAT = [(126.9779, 37.5663), (129.0756, 35.1796)]


def state():
    return {"project_id": "p", "assets": {}, "runs": {}, "observations": {}, "sources": {}}


def sample_payload(**extra):
    return {"source_id": "client-gis", "version": "1", "provider": "합성 발주처", "license": "agency-agreement",
            "crs": "EPSG:5186", "geojson": json.loads(SAMPLE.read_text(encoding="utf-8")), **extra}


class CrsTests(unittest.TestCase):
    def test_korean_tm_matches_proj(self):
        for epsg, points in REFERENCE.items():
            tolerance_m = 0.15 if epsg == 5174 else 0.01  # Bessel 7-parameter shift vs PROJ
            for (x, y), (lon, lat) in zip(points, LONLAT):
                with self.subTest(epsg=epsg, x=x):
                    got_lon, got_lat = to_wgs84(x, y, epsg)
                    self.assertLess(abs(got_lon - lon) * 88000, tolerance_m)
                    self.assertLess(abs(got_lat - lat) * 111000, tolerance_m)

    def test_rejects_unknown_crs_and_swapped_axes(self):
        with self.assertRaisesRegex(ValueError, "지원하지 않는"):
            parse_epsg("EPSG:2097")
        with self.assertRaisesRegex(ValueError, "범위 밖"):
            to_wgs84(37.5, 127.0, 4326)  # lat/lon given in x/y order
        self.assertEqual(to_wgs84(127.0, 37.5, "4326"), (127.0, 37.5))


class ImportTests(unittest.TestCase):
    def test_geojson_import_preserves_source_and_links_pipes(self):
        st = state()
        result = import_gis_assets(st, sample_payload())
        self.assertEqual(result["status"], "imported")
        self.assertEqual(result["imported"], 5)
        self.assertEqual(result["snapped_pipes"], 1)
        self.assertTrue(result["warnings"])  # agency data carries a handling warning
        mh = st["assets"]["SYN-MH-001"]
        self.assertAlmostEqual(mh["lat"], 36.64845, places=4)
        self.assertAlmostEqual(mh["lon"], 127.0, places=6)
        self.assertEqual(mh["depth_m"], 2.1)
        snapped = st["assets"]["SYN-P-002"]
        self.assertEqual((snapped["upstream_node"], snapped["downstream_node"]), ("SYN-MH-002", "SYN-MH-003"))
        self.assertEqual(snapped["node_source"], "snapped_digitized_order")
        self.assertEqual(snapped["length_source"], "geometry")
        self.assertAlmostEqual(snapped["length_m"], 55.77, delta=0.1)
        given = st["assets"]["SYN-P-001"]
        self.assertNotIn("node_source", given)
        self.assertEqual((given["diameter_mm"], given["material"], given["installed_on"]), (450, "흄관", "1998"))
        version = st["sources"]["client-gis"]["versions"]["1"]
        self.assertEqual(version["provenance"]["crs"], "EPSG:5186")
        row = next(r for r in version["rows"] if r["values"]["관리번호"] == "SYN-P-002")
        self.assertEqual(row["values"]["_geometry"]["coordinates"][0], [200045.3, 450029.8])
        self.assertEqual(import_gis_assets(st, sample_payload())["status"], "unchanged")

    def test_other_source_asset_is_not_overwritten(self):
        st = state()
        st["assets"]["SYN-MH-001"] = {"id": "SYN-MH-001", "kind": "manhole", "lat": 1.0, "lon": 2.0}
        result = import_gis_assets(st, sample_payload())
        self.assertEqual([c["asset_id"] for c in result["conflicts"]], ["SYN-MH-001"])
        self.assertEqual(st["assets"]["SYN-MH-001"]["lat"], 1.0)

    def test_cp949_point_csv_and_licence_warning(self):
        text = "관리번호,X좌표,Y좌표,시설구분\nRW-1,198047.5268,551862.8350,맨홀\nRW-2,,,맨홀\n"
        payload = {"source_id": "seoul-open", "version": "20240803", "provider": "서울특별시",
                   "license": "KOGL-4", "crs": "5186", "encoding": "cp949",
                   "file_base64": base64.b64encode(text.encode("cp949")).decode()}
        st = state()
        result = import_gis_assets(st, payload)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["skipped"][0]["asset_id"], "RW-2")
        self.assertIn("상업적", result["warnings"][0])
        self.assertAlmostEqual(st["assets"]["RW-1"]["lat"], 37.5663, places=6)

    def test_requires_licence_and_id_column(self):
        with self.assertRaisesRegex(ValueError, "이용허락"):
            import_gis_assets(state(), sample_payload(license="free"))
        with self.assertRaisesRegex(ValueError, "fields.id"):
            import_gis_assets(state(), sample_payload(fields={}, geojson={"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": {"name": "x"}, "geometry": {"type": "Point", "coordinates": [200000, 450000]}}]}))

    def test_map_uses_drawn_line_and_credits_source(self):
        st = state()
        import_gis_assets(st, sample_payload())
        collection = project_map(st)
        pipe = next(f for f in collection["features"] if f["properties"]["asset_id"] == "SYN-P-001")
        self.assertEqual(len(pipe["geometry"]["coordinates"]), 3)
        self.assertEqual(pipe["properties"]["upstream_node"], "SYN-MH-001")
        self.assertEqual(collection["credits"]["client-gis"]["crs"], "EPSG:5186")
        # Release export without drawn geometry still uses the manhole chord.
        chord = release_geojson({"assets": {
            "A": {"kind": "manhole", "lat": 37.5, "lon": 127.0}, "B": {"kind": "manhole", "lat": 37.6, "lon": 127.1},
            "P": {"kind": "pipe", "upstream_node": "A", "downstream_node": "B"}}})
        self.assertEqual(chord["features"][2]["geometry"]["coordinates"], [[127.0, 37.5], [127.1, 37.6]])


class TileTests(unittest.TestCase):
    def test_vworld_needs_key_and_key_stays_server_side(self):
        proxy = TileProxy({"vworld_key": None})
        self.assertEqual(proxy.tile("vworld-satellite", 15, 27942, 12693)[0], 503)
        self.assertEqual(proxy.providers()["default"], "osm")
        calls = []

        def fetch(url, headers):
            calls.append((url, headers))
            raise OSError("boom " + url)
        proxy = TileProxy({"vworld_key": "SECRET", "vworld_referer": "http://localhost"}, fetch=fetch)
        status, _, body = proxy.tile("vworld-satellite", 15, 27942, 12693)
        self.assertEqual(status, 502)
        self.assertNotIn(b"SECRET", body)
        self.assertEqual(calls[0][0], "https://api.vworld.kr/req/wmts/1.0.0/SECRET/Satellite/15/12693/27942.jpeg")
        self.assertEqual(calls[0][1]["Referer"], "http://localhost")
        self.assertNotIn("SECRET", json.dumps(proxy.providers()))

    def test_range_cache_and_non_image(self):
        calls = []

        def fetch(url, headers):
            calls.append(url)
            return 200, "image/png", b"PNG"
        proxy = TileProxy({}, fetch=fetch)
        self.assertEqual(proxy.tile("osm", 3, 8, 0)[0], 404)
        self.assertEqual(proxy.tile("osm", 3, 1, 2), (200, "image/png", b"PNG"))
        proxy.tile("osm", 3, 1, 2)
        self.assertEqual(calls, ["https://tile.openstreetmap.org/3/1/2.png"])
        html = TileProxy({}, fetch=lambda u, h: (200, "text/html", b"<html>"))
        self.assertEqual(html.tile("osm", 3, 1, 2)[0], 502)

    def test_config_file_and_env(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.json"
            path.write_text('{"vworld_key": " K1 "}', encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("INFRAAI_VWORLD_KEY", None)
                self.assertEqual(load_config(path)["vworld_key"], "K1")
                self.assertIsNone(load_config(Path(tmp) / "missing.json")["vworld_key"])
                os.environ["INFRAAI_VWORLD_KEY"] = "K2"
                self.assertEqual(load_config(path)["vworld_key"], "K2")


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "s.sqlite3")
        self.addCleanup(self.store.close)
        ensure_demo(self.store)
        tiles = TileProxy({}, fetch=lambda url, headers: (200, "image/png", b"\x89PNG"))
        self.server = make_server(self.store, 0, tiles=tiles)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, data=None):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            client.request(method, path, json.dumps(data) if data is not None else None,
                           headers={"Content-Type": "application/json"})
            response = client.getresponse()
            return response.status, response.getheader("Content-Type"), response.read(), response.getheader("Content-Security-Policy")
        finally:
            client.close()

    def test_map_page_tiles_and_import(self):
        status, ctype, body, csp = self.request("GET", "/map")
        self.assertEqual(status, 200)
        self.assertIn("관로 위치 지도", body.decode())
        self.assertIn("default-src 'self'", csp)
        for asset in ("/static/map.js", "/static/map.css"):
            self.assertEqual(self.request("GET", asset)[0], 200)
        status, ctype, body, _ = self.request("GET", "/tiles/osm/3/1/2")
        self.assertEqual((status, ctype, body), (200, "image/png", b"\x89PNG"))
        self.assertEqual(self.request("GET", "/tiles/vworld-satellite/15/1/1")[0], 503)
        self.assertEqual(self.request("GET", "/tiles/nope/3/1/2")[0], 404)
        self.assertEqual(json.loads(self.request("GET", "/api/basemap")[2])["default"], "osm")
        self.assertTrue(json.loads(self.request("GET", "/api/public-catalog")[2])["sources"])
        revision = json.loads(self.request("GET", "/api/projects/demo")[2])["revision"]
        status, _, body, _ = self.request("POST", "/api/projects/demo/actions/import_gis_assets",
                                          {"expected_revision": revision, "payload": sample_payload()})
        self.assertEqual(status, 200, body[:500])
        collection = json.loads(self.request("GET", "/api/projects/demo/map")[2])
        ids = {f["properties"]["asset_id"] for f in collection["features"]}
        self.assertTrue({"SYN-P-001", "SYN-P-002", "SYN-MH-003"} <= ids)
        self.assertIn("0007", {s["asset_id"] for s in collection["skipped"]})


if __name__ == "__main__":
    unittest.main()
