"""Install a small, explicitly synthetic review project on first use."""

from hashlib import sha256
from pathlib import Path

from .assets import save_asset, save_run
from .intake import import_packet
from .review import ACTIONS
from .store import ConflictError


def _seed(state):
    asset_id = "0007"
    source_id = "demo-register"
    result = import_packet(state, {
        "source_id": source_id, "version": "1", "filename": "synthetic-register.json",
        "rows": [{"table": "segments", "row_id": "1", "values": {
            "관로번호": asset_id, "재질": "콘크리트", "연장_m": 100, "단면": "원형"
        }}],
    })
    asset = {"id": asset_id, "kind": "pipe", "material": "콘크리트", "shape": "circular",
             "length_m": 100, "diameter_mm": 450, "installed_on": "1998",
             "upstream_node": "MH-A", "downstream_node": "MH-B",
             "source": {"source_id": source_id, "version": "1", "table": "segments", "row_id": "1"}}
    save_asset(state, asset)
    clip = Path(__file__).with_name("static") / "demo-video.webm"
    media = {"id": "media-demo", "filename": clip.name, "fps": 10, "duration_ms": 6000,
             "sha256": sha256(clip.read_bytes()).hexdigest(), "demo": True,
             "export_allowed": True, "rights": "synthetic-public-demo"}
    save_run(state, {"id": "run-forward", "asset_id": asset_id, "inspection_id": "demo-survey",
                     "surveyed_on": "2026-11-27", "direction": "forward", "origin_known": True,
                     "distance_m": 100, "unreadable": [], "media": [media], "complete": True})
    ACTIONS["save_candidate"](state, {
        "id": "proposal-1", "run_id": "run-forward", "kind": "defect",
        "model_version": "synthetic-fixture-1", "actor": "demo",
        "proposal": {"code": "CL", "distance_m": 42, "notes": "합성 예시 후보"},
        "evidence": [{"media_id": "media-demo", "time_ms": 2500, "frame": 25}],
    })
    return result


def ensure_demo(store):
    try:
        project = store.get("demo")
    except KeyError:
        try:
            project = store.create("demo")
        except ConflictError:
            project = store.get("demo")
    if project["revision"] == 0:
        try:
            store.mutate("demo", 0, _seed)
        except ConflictError:
            if store.get("demo")["revision"] == 0:
                raise
