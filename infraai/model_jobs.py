"""Local, serialized detector jobs over exact, registered video bytes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .review import save_candidate
from .store import ConflictError


MAX_UPLOAD_BYTES = 2 * 1024 ** 3
MAX_CANDIDATES = 5000
MAX_EDGE = 1280
PIPELINE_VERSION = "pts-rgb-v1"
SUCCESSFUL = {"completed", "empty"}
TIME_BASE = re.compile(rb"config in time_base: (\d+/\d+)")
FRAME_PTS = re.compile(rb"\bn:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:")


def _load(checkpoint, device):
    from .detector import load_detector
    return load_detector(checkpoint, device)


def _signature(parts):
    encoded = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _frames(path, sample_fps, stopped):
    """Read one PPM per selected source frame and pair it with that frame's PTS."""
    from PIL import Image

    selection = "select='gte(t,0)'" if sample_fps == 0 else f"select='gte(t,0)*(isnan(prev_selected_t)+gte(t-prev_selected_t,{1 / sample_fps:.17g}))'"
    scale = f"scale=w='min(iw,{MAX_EDGE})':h='min(ih,{MAX_EDGE})':force_original_aspect_ratio=decrease"
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info", "-xerror",
               "-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,matroska,webm,avi,mpegts,mpeg,mpegvideo,asf,flv",
               "-threads", "1", "-max_pixels", "33554432", "-copyts", "-start_at_zero", "-i", str(path),
               "-map", "0:v:0", "-an", "-sn", "-dn", "-filter_threads", "1", "-vf",
               ",".join([selection, scale, "format=rgb24", "showinfo=checksum=0"]),
               "-fps_mode", "passthrough", "-threads", "1", "-f", "image2pipe", "-flush_packets", "1", "-vcodec", "ppm", "pipe:1"]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        stamps = queue.Queue(maxsize=32)
        finished = threading.Event()

        def put_stamp(value):
            while not finished.is_set():
                try:
                    stamps.put(value, timeout=0.1)
                    return
                except queue.Full:
                    pass

        def read_stamps():
            base = None
            try:
                for line in iter(lambda: process.stderr.readline(8192), b""):
                    if b"Parsed_showinfo_" not in line:
                        continue
                    config = TIME_BASE.search(line)
                    if config:
                        base = Fraction(config[1].decode("ascii"))
                    frame = FRAME_PTS.search(line)
                    if frame and base:
                        put_stamp((int(frame[1]), int(frame[2]), base))
            finally:
                put_stamp(None)

        def watch():
            deadline = time.monotonic() + 2 * 60 * 60
            while not finished.wait(0.5):
                if stopped.is_set() or time.monotonic() >= deadline:
                    process.kill()
                    return

        threads = [threading.Thread(target=fn, daemon=True) for fn in (read_stamps, watch)]
        for thread in threads:
            thread.start()
        try:
            index = 0
            while magic := process.stdout.readline(16):
                if magic != b"P6\n":
                    raise ValueError("분석용 RGB 프레임을 읽지 못했습니다.")
                dims = process.stdout.readline(32).split()
                if len(dims) != 2 or process.stdout.readline(8) != b"255\n":
                    raise ValueError("영상 픽셀 형식을 확인하세요.")
                width, height = map(int, dims)
                if not (0 < width <= MAX_EDGE and 0 < height <= MAX_EDGE):
                    raise ValueError("영상 프레임 크기를 읽지 못했습니다.")
                size = width * height * 3
                pixels = process.stdout.read(size)
                if len(pixels) != size:
                    raise ValueError("영상 프레임이 잘렸습니다.")
                stamp = stamps.get(timeout=30)
                if stamp is None or stamp[0] != index:
                    raise ValueError("원본 프레임과 시각을 대조할 수 없습니다.")
                with Image.frombytes("RGB", (width, height), pixels) as image:
                    yield stamp[1], stamp[2], image
                index += 1
            if process.wait() or stopped.is_set():
                raise ValueError("영상 디코딩이 중단됐습니다. 영상 형식과 파일 상태를 확인하세요.")
            if not index:
                raise ValueError("분석 가능한 영상 프레임이 없습니다.")
        finally:
            finished.set()
            if process.poll() is None:
                process.kill()
            process.wait()
            for thread in threads:
                thread.join()


class ModelJobs:
    def __init__(self, store, checkpoint, device="auto", sample_fps=1., threshold=0.25, code_thresholds=None):
        self.store = store
        self.checkpoint = checkpoint
        self.device = device
        self.sample_fps = float(sample_fps)
        self.threshold = float(threshold)
        # Per-code minimum scores, e.g. {"LP": 0.7} where field tests showed equipment
        # hoses being proposed as protruding laterals. Codes not listed use `threshold`.
        self.code_thresholds = {str(k): float(v) for k, v in (code_thresholds or {}).items()}
        if not 0 <= self.sample_fps <= 30 or not 0 <= self.threshold <= 1 or not all(
                0 <= v <= 1 for v in self.code_thresholds.values()):
            raise ValueError("샘플링은 0(전 프레임)~30 fps, 문턱값은 0~1이어야 합니다.")
        self._detector = None
        self._reason = None
        self._lock = threading.RLock()
        self._slots = threading.BoundedSemaphore(2)
        self._stopped = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="infraai-model")
        self._live = {}

    def info(self):
        with self._lock:
            if self._detector is None and self._reason is None:
                try:
                    if not self.checkpoint or not Path(self.checkpoint).is_file():
                        raise ValueError("서버에 분석 모델 체크포인트를 지정하세요.")
                    if not shutil.which("ffmpeg"):
                        raise ValueError("로컬 분석에 필요한 ffmpeg가 없습니다.")
                    self._detector = _load(self.checkpoint, self.device)
                except (ValueError, ImportError, RuntimeError, OSError) as exc:
                    self._reason = str(exc)
            detector = self._detector
            return {"available": detector is not None and not self._stopped.is_set(),
                    "reason": self._reason or "", "model_version": getattr(detector, "model_version", None),
                    "checkpoint_sha256": getattr(detector, "checkpoint_sha256", None),
                    "device": getattr(detector, "device", self.device), "codes": list(getattr(detector, "codes", ())),
                    "sample_fps": self.sample_fps, "threshold": self.threshold,
                    "code_thresholds": dict(sorted(self.code_thresholds.items())),
                    "max_upload_bytes": MAX_UPLOAD_BYTES, "max_candidates": MAX_CANDIDATES}

    def submit(self, project, run, media, stream, size):
        info = self.info()
        if not info["available"]:
            raise ValueError(info["reason"] or "분석 서비스가 종료됐습니다.")
        if type(size) is not int or not 0 < size <= MAX_UPLOAD_BYTES:
            raise ValueError("분석할 영상은 1바이트 이상 2 GiB 이하여야 합니다.")
        state = self.store.get(project)["state"]
        record = state["runs"][run]
        medium = next((m for m in record["media"] if m["id"] == media), None)
        if medium is None:
            raise ValueError("등록한 주행에서 영상 ID를 찾을 수 없습니다.")
        expected = medium.get("sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            raise ValueError("SHA-256을 확인한 원본 영상을 먼저 등록하세요.")
        if medium.get("size_bytes") is not None and size != medium["size_bytes"]:
            raise ValueError("등록한 영상 파일의 크기와 다릅니다.")
        if not self._slots.acquire(blocking=False):
            raise ValueError("분석 작업 2건이 접수 중입니다. 완료 후 다시 시도하세요.")
        path = None
        handed_off = False
        try:
            with tempfile.NamedTemporaryFile(prefix="infraai-model-", delete=False) as upload:
                path = Path(upload.name)
                if shutil.disk_usage(path.parent).free < size + 64 * 1024 * 1024:
                    raise ValueError("분석 임시 저장 공간이 부족합니다.")
                digest = hashlib.sha256()
                remaining = size
                while remaining:
                    chunk = stream.read(min(remaining, 1024 * 1024))
                    if not chunk or len(chunk) > remaining:
                        raise ValueError("영상 전송이 중단됐습니다.")
                    upload.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
            if digest.hexdigest() != expected.lower():
                raise ValueError("등록한 영상의 SHA-256과 일치하지 않습니다.")
            key = _signature([PIPELINE_VERSION, project, run, media, expected.lower(), info["checkpoint_sha256"],
                              info["model_version"], self.threshold, self.sample_fps]
                             + ([sorted(self.code_thresholds.items())] if self.code_thresholds else []))
            job = {"id": key, "project_id": project, "run_id": run, "media_id": media,
                   "media_sha256": expected.lower(), "model_version": info["model_version"],
                   "checkpoint_sha256": info["checkpoint_sha256"], "pipeline_version": PIPELINE_VERSION,
                   "threshold": self.threshold, "sample_fps": self.sample_fps,
                   **({"code_thresholds": dict(sorted(self.code_thresholds.items()))} if self.code_thresholds else {}),
                   "frames_processed": 0, "candidate_count": 0, "status": "queued", "error": None}
            with self._lock:
                if self._stopped.is_set():
                    raise ValueError("분석 서비스가 종료됐습니다.")
                current = self._live.get((project, key)) or self.store.get(project)["state"].get("model_jobs", {}).get(key)
                if current and current["status"] in SUCCESSFUL | {"queued", "running"}:
                    return dict(current)
                self._live[project, key] = job
                self._pool.submit(self._work, job, path)
                handed_off = True
                return dict(job)
        finally:
            if not handed_off:
                if path:
                    path.unlink(missing_ok=True)
                self._slots.release()

    def get(self, project, job_id):
        with self._lock:
            current = self._live.get((project, job_id))
            if current:
                return dict(current)
            return self.store.get(project)["state"].get("model_jobs", {})[job_id]

    def _work(self, job, path):
        key = (job["project_id"], job["id"])
        try:
            with self._lock:
                job["status"] = "running"
            found = {}
            with closing(_frames(path, self.sample_fps, self._stopped)) as frames:
                for pts, base, image in frames:
                    if self._stopped.is_set():
                        raise ValueError("분석 서비스가 종료됐습니다.")
                    for detection in self._detector(image):
                        candidate = self._candidate(job, pts, base, detection)
                        if candidate:
                            found.setdefault(candidate["id"], candidate)
                            if len(found) > MAX_CANDIDATES:
                                raise ValueError(f"분석 후보가 {MAX_CANDIDATES}개를 초과했습니다. 문턱값이나 샘플링 빈도를 조정하세요.")
                    with self._lock:
                        job["frames_processed"] += 1
            result = dict(job, status="completed" if found else "empty", candidate_count=len(found))
            self._publish(result, found.values())
        except Exception as exc:
            result = dict(job, status="failed", candidate_count=0, error=str(exc)[:400] or type(exc).__name__)
            try:
                self._publish(result, ())
            except Exception:
                with self._lock:
                    self._live[key] = result
                return
        finally:
            path.unlink(missing_ok=True)
            self._slots.release()
        with self._lock:
            self._live.pop(key, None)

    def _candidate(self, job, pts, base, detection):
        score = detection["score"]
        if type(score) not in (float, int) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("모델의 후보 점수를 확인할 수 없습니다.")
        code = detection["code"]
        minimum = self.code_thresholds.get(code, self.threshold) if isinstance(code, str) else self.threshold
        if score < minimum:
            return None
        box = detection["bbox"]
        if not isinstance(code, str) or not code.strip() or len(box) != 4 or not all(
                type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1 for v in box):
            raise ValueError("모델의 후보 코드 또는 위치를 확인할 수 없습니다.")
        if not box[0] < box[2] or not box[1] < box[3]:
            raise ValueError("모델의 후보 영역이 비어 있습니다.")
        instant = pts * base
        normalized_box = [round(v, 6) for v in box]
        identity = [PIPELINE_VERSION, job["project_id"], job["run_id"], job["media_id"], job["media_sha256"],
                    job["checkpoint_sha256"], job["model_version"], str(instant), code, normalized_box]
        proposal = {"code": code, "score": score, "bbox": normalized_box, "pts": pts, "time_base": str(base),
                    "threshold": minimum, "sample_fps": self.sample_fps,
                    "checkpoint_sha256": job["checkpoint_sha256"]}
        if code == "REVIEW":
            proposal["mapping_status"] = "미분류 · 판독자 확인 필요"
        return {"id": "model-" + _signature(identity), "kind": "defect", "run_id": job["run_id"],
                "model_version": job["model_version"], "proposal": proposal,
                "evidence": [{"media_id": job["media_id"], "time_ms": math.ceil(instant * 1000)}]}

    def _publish(self, result, candidates):
        project, key = result["project_id"], result["id"]

        def write(state):
            jobs = state.setdefault("model_jobs", {})
            if key in jobs and jobs[key]["status"] in SUCCESSFUL:
                return
            for row in candidates:
                previous = state["candidates"].get(row["id"])
                if previous is None:
                    save_candidate(state, row)
                elif (previous["model_version"] != row["model_version"] or previous["run_id"] != row["run_id"] or
                      previous["proposal"].get("checkpoint_sha256") != row["proposal"]["checkpoint_sha256"] or
                      previous["proposal"].get("code") != row["proposal"]["code"] or
                      previous["proposal"].get("bbox") != row["proposal"]["bbox"] or
                      not all(previous["evidence"][0].get(k) == v for k, v in row["evidence"][0].items())):
                    raise ValueError("기존 후보의 원본과 분석 결과가 다릅니다.")
            jobs[key] = result

        for attempt in range(16):
            revision = self.store.get(project)["revision"]
            try:
                self.store.mutate(project, revision, write)
                return
            except ConflictError:
                if attempt == 15:
                    raise
                time.sleep(min(0.002 * (attempt + 1), 0.03))

    def close(self):
        self._stopped.set()
        self._pool.shutdown(wait=True)
