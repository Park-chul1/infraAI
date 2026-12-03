import struct
import unittest

from infraai.geo import release_geojson
from infraai.shapefile import POINT, POLYLINE, release_layers, write_layer


class ShapefileTests(unittest.TestCase):
    def test_headers_lengths_and_index_agree(self):
        files = write_layer(POLYLINE, [([(127.0, 37.5), (127.002, 37.501)], ["P1"]),
                                       ([(127.1, 37.6), (127.2, 37.7)], ["P2"])], [("ASSET_ID", 10)])
        shp, shx = files["shp"], files["shx"]
        self.assertEqual(struct.unpack(">i", shp[:4])[0], 9994)
        self.assertEqual(struct.unpack(">i", shp[24:28])[0] * 2, len(shp))
        self.assertEqual(struct.unpack(">i", shx[24:28])[0] * 2, len(shx))
        self.assertEqual(struct.unpack("<i", shp[32:36])[0], POLYLINE)
        self.assertEqual(struct.unpack("<4d", shp[36:68]), (127.0, 37.5, 127.2, 37.7))
        offset, length = struct.unpack(">2i", shx[108:116])
        self.assertEqual(struct.unpack(">2i", shp[offset * 2:offset * 2 + 8]), (2, length))
        self.assertEqual(files["cpg"], b"UTF-8")

    def test_dbf_records_and_utf8_cut_on_char_boundary(self):
        files = write_layer(POINT, [((1.0, 2.0), ["가나다라"])], [("NAME", 7)])
        dbf = files["dbf"]
        count, header_len, record_len = struct.unpack("<IHH", dbf[4:12])
        self.assertEqual((count, record_len), (1, 8))
        value = dbf[header_len + 1:header_len + record_len]
        self.assertEqual(value.decode("utf-8").rstrip(), "가나")
        self.assertEqual(dbf[-1:], b"\x1a")

    def test_release_layers_from_geojson(self):
        fc = release_geojson({"assets": {
            "A": {"kind": "manhole", "lat": 37.5, "lon": 127.0}, "B": {"kind": "manhole", "lat": 37.6, "lon": 127.1},
            "P": {"kind": "pipe", "upstream_node": "A", "downstream_node": "B"}}})
        names = set(release_layers(fc))
        self.assertTrue({"gis/manholes.shp", "gis/pipes.shp", "gis/pipes.dbf", "gis/pipes.prj"} <= names)
        self.assertEqual(release_layers({"features": []}), {})


if __name__ == "__main__":
    unittest.main()
