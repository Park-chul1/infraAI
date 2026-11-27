"""Run the two identified sewer RT-DETRv2 checkpoints on RGB inspection frames."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path


INPUT_SIZE = 640
TOP_QUERIES = 300
# The order is the zero-based training order in gpu-l-20261110/class-policy.json.
DEFECT_CODES = ("CL", "CC", "SD", "BK", "LP", "JF", "JD", "DS", "CM", "LS", "JS")


@dataclass(frozen=True)
class CheckpointProfile:
    version: str
    codes: tuple[str, ...]
    # Full training backups contain both ordinary weights and the selected EMA.
    ema_backup: bool


CHECKPOINTS = {
    "be6beb74be98065a70690c47612a64a5be74f95a425bc45732725128e9e2f9fa":
        CheckpointProfile("rtdetrv2-l-11-best23-ema", DEFECT_CODES, True),
    "4f9523bfb0ee01f24ae236f26636b8d830a20e3292a03183b702f64e468a87f3":
        CheckpointProfile("rtdetrv2-l-review1-epoch4-ema", ("REVIEW",), False),
}


def _build_model(class_count):
    from ._rtdetrv2.hybrid_encoder import HybridEncoder
    from ._rtdetrv2.presnet import PResNet
    from ._rtdetrv2.rtdetr import RTDETR
    from ._rtdetrv2.rtdetrv2_decoder import RTDETRTransformerv2

    spatial_size = (INPUT_SIZE, INPUT_SIZE)
    return RTDETR(
        backbone=PResNet(depth=50, variant="d", return_idx=[1, 2, 3], freeze_at=0),
        encoder=HybridEncoder(eval_spatial_size=spatial_size),
        decoder=RTDETRTransformerv2(
            num_classes=class_count,
            num_queries=TOP_QUERIES,
            feat_channels=[256, 256, 256],
            num_points=[4, 4, 4],
            eval_spatial_size=spatial_size,
        ),
    )


def _frame_tensor(frame, device):
    from PIL import Image
    import torch

    if not isinstance(frame, Image.Image) or frame.mode != "RGB":
        raise ValueError("detector input must be a PIL RGB image")
    # The training validation transform stretches the entire frame to 640² and
    # scales bytes to [0, 1]. Padding or ImageNet normalization changes results.
    image = frame.resize((INPUT_SIZE, INPUT_SIZE), Image.Resampling.BILINEAR)
    pixels = torch.frombuffer(bytearray(image.tobytes()), dtype=torch.uint8)
    batch = pixels.reshape(INPUT_SIZE, INPUT_SIZE, 3).permute(2, 0, 1).unsqueeze(0)
    return batch.to(device=device, dtype=torch.float32).div_(255)


def _candidates(output, codes):
    import torch

    logits, boxes = output["pred_logits"][0], output["pred_boxes"][0]
    if logits.shape != (TOP_QUERIES, len(codes)) or boxes.shape != (TOP_QUERIES, 4):
        raise RuntimeError("detector returned an incompatible prediction shape")
    if not (torch.isfinite(logits).all() and torch.isfinite(boxes).all()):
        raise RuntimeError("detector returned non-finite predictions")
    # The training postprocessor ranks all query/class pairs together. A
    # single query may therefore appear with more than one possible defect.
    scores, indexes = logits.sigmoid().flatten().topk(TOP_QUERIES)
    selected = boxes[indexes // len(codes)]
    center, half_size = selected[:, :2], selected[:, 2:] * 0.5
    bounds = torch.cat((center - half_size, center + half_size), dim=1).clamp_(0, 1)
    labels = (indexes % len(codes)).tolist()
    return [
        {"code": codes[label], "score": score, "bbox": bbox}
        for label, score, bbox in zip(labels, scores.tolist(), bounds.tolist())
        if bbox[0] < bbox[2] and bbox[1] < bbox[3]
    ]


class FrameDetector:
    def __init__(self, model, profile, digest, device):
        self._model = model
        self.model_version = profile.version
        self.checkpoint_sha256 = digest
        self.codes = profile.codes
        self.device = device

    def __call__(self, frame):
        import torch

        with torch.inference_mode():
            prediction = self._model(_frame_tensor(frame, self.device))
            return _candidates(prediction, self.codes)


def load_detector(checkpoint, device="auto"):
    """Load a known full or EMA-only checkpoint and return a per-frame scorer.

    The scorer returns up to 300 raw ranked candidates including low scores.
    Boxes are normalized XYXY in the unpadded source frame. A REVIEW result
    requires manual identification. No network downloads occur.
    """
    if device not in ("auto", "cpu", "cuda"):
        raise ValueError("detector device must be auto, cpu or cuda")
    try:
        stream = Path(checkpoint).open("rb")
    except (TypeError, OSError) as exc:
        raise ValueError("detector checkpoint cannot be opened") from exc
    with stream:
        digest = hashlib.sha256()
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
        checksum = digest.hexdigest()
        profile = CHECKPOINTS.get(checksum)
        if profile is None:
            raise ValueError("unrecognized sewer checkpoint SHA-256")
        try:
            import torch
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError("install requirements-model.txt for detector inference") from exc
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("CUDA is unavailable for detector inference")
        stream.seek(0)
        # Read the same open file that supplied the digest. Only the selected
        # EMA tensors enter the graph, even in full optimizer/training backups.
        payload = torch.load(stream, weights_only=True, map_location="cpu")
        try:
            params = payload["ema"]["module"] if profile.ema_backup else payload["model"]
        except (TypeError, KeyError) as exc:
            raise ValueError("missing expected EMA state in checkpoint") from exc
        del payload
    model = _build_model(len(profile.codes))
    model.load_state_dict(params, strict=True)
    return FrameDetector(model.eval().to(device), profile, checksum, device)
