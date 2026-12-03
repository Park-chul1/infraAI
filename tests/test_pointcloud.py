import base64
import io
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

from infraai.assets import save_asset, save_run
from infraai.store import Store

SAMPLES = Path(__file__).resolve().parent.parent / "examples" / "pointcloud"
R = 0.30


def ring(x, a=R, b=R, n=72, noise=0.002, seed=0, drop_below=None):
    rng = np.random.default_rng(seed)
    t = np.linspace(-math.pi, math.pi, n, endpoint=False)
    y, z = a * np.cos(t), b * np.sin(t)
    keep = z >= drop_below if drop_below is not None else np.ones_like(z, bool)
    pts = np.column_stack([np.full(keep.sum(), x), y[keep], z[keep]])
    return pts + rng.normal(0, noise, pts.shape) * [0, 1, 1]


def pipe(length=8.0, defect=None):
    """defect(x) → (a, b) radii; default round 600 mm."""
    rows = [ring(x, *(defect(x) if defect else (R, R)), seed=i)
            for i, x in enumerate(np.arange(0, length, 0.05))]
    return np.vstack(rows)


def ply_binary(points):
    header = (f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\n"
              "property float x\nproperty float y\nproperty float z\nproperty uchar intensity\n"
              "element face 0\nproperty list uchar int vertex_indices\nend_header\n").encode()
    table = np.zeros(len(points), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("i", "u1")])
    table["x"], table["y"], table["z"] = points.T
    return header + table.tobytes()


def xyz(points):
    return ("x y z\n" + "".join(f"{x:.4f} {y:.4f} {z:.4f}\n" for x, y, z in points)).encode()


@unittest.skipIf(np is None, "numpy not installed")
class SectionTests(unittest.TestCase):
    def setUp(self):
        from infraai import pointcloud
        self.pc = pointcloud

    def test_round_pipe_has_no_anomaly(self):
        result = self.pc.analyze("xyz", xyz(pipe()), nominal_diameter_m=0.6)
        self.assertEqual(result["anomalies"], [])
        mid = result["profile"][10]
        self.assertAlmostEqual(mid["diameter_m"], 0.6, delta=0.01)
        self.assertLess(mid["ovality_pct"], 3)

    def test_deformation_located_by_distance(self):
        squashed = pipe(defect=lambda x: (R * 1.07, R * 0.93) if 3.0 <= x < 4.0 else (R, R))
        result = self.pc.analyze("ply", ply_binary(squashed), nominal_diameter_m=0.6)
        [anomaly] = result["anomalies"]
        self.assertEqual((anomaly["code"], anomaly["severity"]), ("변형", "high"))
        self.assertAlmostEqual(anomaly["start_m"], 3.0, delta=0.25)
        self.assertAlmostEqual(anomaly["end_m"], 4.0, delta=0.25)
        self.assertAlmostEqual(anomaly["peak_value"], 14, delta=3)

    def test_diameter_loss_and_ascii_ply(self):
        shrunk = pipe(defect=lambda x: (R * 0.85, R * 0.85) if x >= 5.0 else (R, R))
        text = (f"ply\nformat ascii 1.0\nelement vertex {len(shrunk)}\nproperty double x\n"
                "property double y\nproperty double z\nend_header\n").encode() + xyz(shrunk)[6:]
        result = self.pc.analyze("ply", text, nominal_diameter_m=0.6)
        loss = [a for a in result["anomalies"] if a["metric"] == "diameter_loss_pct"]
        self.assertEqual(len(loss), 1)
        self.assertAlmostEqual(loss[0]["start_m"], 5.0, delta=0.25)
        self.assertAlmostEqual(loss[0]["peak_value"], 15, delta=2)

    def test_lidar_above_water_reports_sediment_unmeasured(self):
        dry = np.vstack([ring(x, drop_below=-0.2, seed=i) for i, x in enumerate(np.arange(0, 6, 0.05))])
        result = self.pc.analyze("xyz", xyz(dry), nominal_diameter_m=0.6)
        self.assertTrue(all(row["sediment_pct"] is None for row in result["profile"]))
        self.assertTrue(all(row["status"] == "measured" for row in result["profile"]))
        self.assertEqual(result["anomalies"], [])

    def test_sonar_sample_sediment(self):
        raw = (SAMPLES / "sample-sonar.csv").read_bytes()
        self.assertEqual(self.pc.detect_format("sample-sonar.csv", raw), "sonar_csv")
        result = self.pc.analyze("sonar_csv", raw, nominal_diameter_m=0.6)
        [sediment] = result["anomalies"]
        self.assertEqual((sediment["code"], sediment["start_m"], sediment["end_m"]), ("DS", 3.0, 5.0))
        self.assertAlmostEqual(sediment["peak_value"], 20, delta=1.5)

    def test_lidar_sample_deformation(self):
        raw = (SAMPLES / "sample-lidar.xyz").read_bytes()
        result = self.pc.analyze(self.pc.detect_format("sample-lidar.xyz", raw), raw, nominal_diameter_m=0.6)
        [deformation] = result["anomalies"]
        self.assertEqual(deformation["code"], "변형")
        self.assertTrue(6.0 <= deformation["peak_m"] <= 7.0)

    def test_cartesian_sonar_and_bad_input(self):
        rows = ["distance_m,y_m,z_m"] + [f"{d},{R*math.cos(t):.4f},{R*math.sin(t):.4f}"
                                         for d in (0, 1) for t in np.linspace(0, 6.2, 40)]
        result = self.pc.analyze("sonar_csv", "\n".join(rows).encode(), nominal_diameter_m=0.6)
        self.assertEqual(len(result["profile"]), 2)
        with self.assertRaises(ValueError):
            self.pc.analyze("sonar_csv", b"distance_m,foo\n1,2\n")
        with self.assertRaises(ValueError):
            self.pc.detect_format("scan.e57", b"\x00")
        with self.assertRaises(ValueError):
            self.pc.analyze("xyz", b"1 2 3\n")

    def test_las_round_trip(self):
        try:
            import laspy
        except ImportError:
            self.skipTest("laspy not installed")
        points = pipe(length=3)
        header = laspy.LasHeader(point_format=3, version="1.2")
        header.scales = [0.001] * 3
        las = laspy.LasData(header)
        las.x, las.y, las.z = points.T
        buffer = io.BytesIO()
        las.write(buffer)
        raw = buffer.getvalue()
        self.assertEqual(self.pc.detect_format("scan.las", raw), "las")
        result = self.pc.analyze("las", raw, nominal_diameter_m=0.6)
        self.assertEqual(result["anomalies"], [])
        self.assertAlmostEqual(result["profile"][5]["diameter_m"], 0.6, delta=0.01)
        try:
            buffer = io.BytesIO()
            las.write(buffer, do_compress=True)
        except Exception:  # no LAZ backend (lazrs/laszip) installed
            return
        compressed = buffer.getvalue()
        self.assertEqual(self.pc.detect_format("scan.laz", compressed), "laz")
        self.assertEqual(len(self.pc.analyze("laz", compressed, 0.6)["profile"]), len(result["profile"]))


@unittest.skipIf(np is None, "numpy not installed")
class ImportScanTests(unittest.TestCase):
    def setUp(self):
        from infraai.pointcloud import import_scan
        self.import_scan = import_scan
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(str(Path(temp.name) / "db.sqlite3"))
        self.addCleanup(self.store.close)
        self.store.create("P")

        def setup(state):
            save_asset(state, {"id": "pipe-1", "kind": "pipe", "length_m": 12, "diameter_mm": 600})
            for rid, direction in (("fwd", "forward"), ("rev", "reverse")):
                save_run(state, {"id": rid, "asset_id": "pipe-1", "direction": direction, "origin_known": True})
        self.store.mutate("P", 0, setup)

    def put(self, **payload):
        project = self.store.get("P")
        return self.store.mutate("P", project["revision"], lambda state: self.import_scan(state, payload))

    def sonar(self, **extra):
        raw = (SAMPLES / "sample-sonar.csv").read_bytes()
        return dict(id="sonar-1", asset_id="pipe-1", sensor="sonar", filename="sample-sonar.csv",
                    file_base64=base64.b64encode(raw).decode(), direction="forward", origin_known=True, **extra)

    def test_import_aligns_with_cctv_runs_and_is_immutable(self):
        first = self.put(**self.sonar(start_offset_m=1.0))
        self.assertEqual(first["result"]["status"], "imported")
        scan = first["state"]["scans"]["sonar-1"]
        self.assertEqual(scan["nominal_diameter_m"], 0.6)  # from the register
        [anomaly] = scan["anomalies"]
        self.assertEqual((anomaly["id"], anomaly["status"]), ("sonar-1:1", "pending"))
        position = anomaly["position_m"]
        self.assertAlmostEqual(position, anomaly["peak_m"] + 1.0)
        counters = {row["run_id"]: row["counter_m"] for row in anomaly["cctv"]}
        self.assertEqual(counters, {"fwd": position, "rev": round(12 - position, 3)})
        again = self.put(**self.sonar(start_offset_m=1.0))
        self.assertEqual((again["revision"], again["result"]["status"]), (first["revision"], "unchanged"))
        with self.assertRaises(ValueError):
            self.put(**self.sonar(start_offset_m=2.0))

    def test_unknown_origin_stays_unresolved(self):
        payload = self.sonar()
        payload.update(origin_known=False, id="sonar-2")
        anomaly = self.put(**payload)["state"]["scans"]["sonar-2"]["anomalies"][0]
        self.assertEqual((anomaly["position_m"], anomaly["position_status"]), (None, "unresolved"))
        self.assertTrue(all(row["counter_m"] is None for row in anomaly["cctv"]))

    def test_rejects_missing_asset_and_bad_thresholds(self):
        with self.assertRaises(ValueError):
            self.put(**dict(self.sonar(), asset_id="nope"))
        with self.assertRaises(ValueError):
            self.put(**self.sonar(thresholds={"cracks": 1}))

    def test_http_action(self):
        from infraai.server import ACTIONS
        self.assertIs(ACTIONS["import_scan"], self.import_scan)


if __name__ == "__main__":
    unittest.main()
