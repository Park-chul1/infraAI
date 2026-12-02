from fractions import Fraction
import hashlib
import importlib.util
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from infraai.model_jobs import MAX_UPLOAD_BYTES, ModelJobs, _frames
from infraai.store import ConflictError, Store


class Detector:
    model_version = "fixture"
    checkpoint_sha256 = "2" * 64
    codes = ("REVIEW",)
    device = "cpu"

    def __init__(self):
        self.calls = 0
        self.fail = False
        self.empty = False

    def __call__(self, image):
        assert image.mode == "RGB"
        self.calls += 1
        if self.fail and self.calls > 1:
            raise ValueError("injected failure")
        if self.empty:
            return []
        return [{"code": "REVIEW", "score": 0.8, "bbox": [0.1, 0.2, 0.3, 0.7]},
                {"code": "REVIEW", "score": 0.1, "bbox": [0, 0, 1, 1]}]


HAS_DECODER = shutil.which("ffmpeg") and importlib.util.find_spec("PIL")


class ModelJobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = Path(__file__).resolve().parents[1] / "infraai/static/demo-video.webm"
        self.raw = self.file.read_bytes()
        self.store = Store(self.root / "test.db")
        self.addCleanup(self.store.close)
        for project in ("a", "b"):
            self.store.create(project)
            self.store.mutate(project, 0, self.seed)
        self.detector = Detector()
        self.loader = self.enterContext(patch("infraai.model_jobs._load", return_value=self.detector))
        self.enterContext(patch("infraai.model_jobs.tempfile.tempdir", str(self.root)))

    def seed(self, state):
        state["runs"]["run"] = {"id": "run", "media": [{"id": "video", "filename": "demo.webm",
            "sha256": hashlib.sha256(self.raw).hexdigest(), "size_bytes": len(self.raw), "duration_ms": 6000}]}
        state["observations"]["manual"] = {"actor": "human", "code": "original"}

    def service(self, **values):
        engine = ModelJobs(self.store, self.file, **values)
        self.addCleanup(engine.close)
        return engine

    def submit(self, engine, project="a"):
        return engine.submit(project, "run", "video", io.BytesIO(self.raw), len(self.raw))

    def finish(self, engine, job):
        for _ in range(400):
            value = engine.get(job["project_id"], job["id"])
            if value["status"] in {"completed", "empty", "failed"}:
                return value
            time.sleep(0.01)
        self.fail("analysis timed out")

    def test_unavailable_stream_limits_and_wrong_files(self):
        disabled = ModelJobs(self.store, None)
        self.addCleanup(disabled.close)
        self.assertFalse(disabled.info()["available"])
        self.loader.assert_not_called()
        service = self.service()
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg unavailable")
        self.assertTrue(service.info()["available"])
        self.assertEqual(service.info()["threshold"], 0.25)
        for data, size in ((b"x", 1), (self.raw[:-1], len(self.raw)),
                           (b"x" * len(self.raw), len(self.raw)), (b"", MAX_UPLOAD_BYTES + 1)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                service.submit("a", "run", "video", io.BytesIO(data), size)
        self.assertEqual(list(self.root.glob("infraai-model-*")), [])
        self.assertEqual(self.store.get("a")["revision"], 1)

    def test_fractional_pts_seeks_inside_the_original_frame(self):
        service = self.service()
        job = {"project_id": "a", "run_id": "run", "media_id": "video", "media_sha256": "a" * 64,
               "checkpoint_sha256": "b" * 64, "model_version": "fixture"}
        detection = {"code": "REVIEW", "bbox": [0, 0, 1, 1], "score": 0.9}
        for pts, base, expected in ((1, Fraction(1, 30), 34), (1001, Fraction(1, 30000), 34),
                                    (2002, Fraction(1, 30000), 67), (3003, Fraction(1, 30000), 101)):
            row = service._candidate(job, pts, base, detection)
            self.assertEqual(row["evidence"][0]["time_ms"], expected)
            self.assertEqual((row["proposal"]["pts"], row["proposal"]["time_base"]), (pts, str(base)))

    def test_per_code_thresholds_override_the_global_minimum(self):
        service = self.service(threshold=0.25, code_thresholds={"LP": 0.7})
        job = {"project_id": "a", "run_id": "run", "media_id": "video", "media_sha256": "a" * 64,
               "checkpoint_sha256": "b" * 64, "model_version": "fixture"}
        base = Fraction(1, 30)
        self.assertIsNone(service._candidate(job, 1, base, {"code": "LP", "bbox": [0, 0, 1, 1], "score": 0.69}))
        lp = service._candidate(job, 1, base, {"code": "LP", "bbox": [0, 0, 1, 1], "score": 0.71})
        self.assertEqual(lp["proposal"]["threshold"], 0.7)
        cl = service._candidate(job, 1, base, {"code": "CL", "bbox": [0, 0, 1, 1], "score": 0.3})
        self.assertEqual(cl["proposal"]["threshold"], 0.25)
        self.assertEqual(service.info()["code_thresholds"], {"LP": 0.7})
        with self.assertRaises(ValueError):
            ModelJobs(self.store, self.file, code_thresholds={"LP": 1.5})

    @unittest.skipUnless(HAS_DECODER, "requires ffmpeg and Pillow")
    def test_vfr_pts_exactly_match_source_and_sampled_frames(self):
        path = self.root / "vfr.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=s=32x16:r=10",
                        "-filter_threads", "1", "-vf", "setpts='if(eq(N,0),0,if(eq(N,1),3,if(eq(N,2),9,20)))'",
                        "-frames:v", "4", "-fps_mode", "vfr", "-threads", "1", "-c:v", "ffv1", str(path)], check=True)
        for fps, expected in ((0, [0, 300, 900, 2000]), (2, [0, 900, 2000])):
            observed = [int(pts * base * 1000) for pts, base, _ in _frames(path, fps, threading.Event())]
            self.assertEqual(observed, expected)

    @unittest.skipUnless(HAS_DECODER, "requires ffmpeg and Pillow")
    def test_verified_video_atomic_retry_and_existing_human_decision(self):
        engine = self.service()
        original = self.store.mutate
        attempts = []

        def collide(project, revision, callback):
            if not attempts:
                attempts.append(True)
                original(project, revision, lambda s: s["observations"]["manual"].update(code="revised"))
                raise ConflictError("concurrent human edit")
            return original(project, revision, callback)

        with patch.object(self.store, "mutate", side_effect=collide):
            result = self.finish(engine, self.submit(engine))
        self.assertEqual((result["status"], result["frames_processed"], result["candidate_count"]), ("completed", 6, 6))
        with self.assertRaises(KeyError):
            engine.get("b", result["id"])
        snapshot = self.store.get("a")
        self.assertEqual(snapshot["revision"], 3)
        self.assertEqual(snapshot["state"]["observations"]["manual"]["code"], "revised")
        rows = snapshot["state"]["candidates"]
        self.assertEqual(sorted(c["evidence"][0]["time_ms"] for c in rows.values()), list(range(0, 6000, 1000)))
        self.assertTrue(all("frame" not in c["evidence"][0] and "미분류" in c["proposal"]["mapping_status"] for c in rows.values()))
        key = next(iter(rows))
        self.store.mutate("a", 3, lambda s: s["candidates"][key].update(status="reject", decided_by="human"))
        self.assertEqual(self.submit(engine)["id"], result["id"])
        self.assertEqual(self.detector.calls, 6)
        alternate = self.service(threshold=0.5)
        second = self.finish(alternate, self.submit(alternate))
        self.assertNotEqual(result["id"], second["id"])
        persisted = self.store.get("a")["state"]
        self.assertEqual(len(persisted["candidates"]), 6)
        self.assertEqual(persisted["candidates"][key]["decided_by"], "human")
        self.assertEqual(set(persisted["model_jobs"]), {result["id"], second["id"]})
        self.assertEqual(self.store.get("b")["state"]["candidates"], {})
        self.assertEqual(list(self.root.glob("infraai-model-*")), [])

    @unittest.skipUnless(HAS_DECODER, "requires ffmpeg and Pillow")
    def test_failure_no_partial_candidates_then_empty_successful_retry(self):
        engine = self.service()
        self.detector.fail = True
        first = self.finish(engine, self.submit(engine))
        self.assertEqual((first["status"], first["frames_processed"], first["candidate_count"]), ("failed", 1, 0))
        self.assertEqual(self.store.get("a")["state"]["candidates"], {})
        self.detector.fail = False
        self.detector.empty = True
        second = self.finish(engine, self.submit(engine))
        self.assertEqual(second["id"], first["id"])
        self.assertEqual((second["status"], second["frames_processed"], second["candidate_count"]), ("empty", 6, 0))
        self.assertEqual(list(self.root.glob("infraai-model-*")), [])
