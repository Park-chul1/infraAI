"""합성 사업 `sinkhole-demo`를 만든다: 관로 96개, CCTV 조사, 함몰 이력. 실제 시설·사고가 아니다.

    python3 examples/sinkhole_risk/seed.py --db /tmp/infraai.sqlite3
    python3 -m infraai --no-model --db /tmp/infraai.sqlite3
    # http://127.0.0.1:8765/map?project=sinkhole-demo&risk=1
"""
import argparse
import random
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infraai.risk import fit_sinkhole_model, save_subsidence_events  # noqa: E402
from infraai.store import Store  # noqa: E402

LON0, LAT0, KX, KY = 127.0250, 37.5000, 1 / 88300, 1 / 110574   # degrees per metre near Seoul


def build(state):
    rng = random.Random(11)
    events = []
    for row in range(8):
        for col in range(12):
            pid = f"SYN-{row:02d}{col:02d}"
            x, y = col * 70, row * 70
            # An older, damaged district in the north-east corner.
            old_zone = col >= 7 and row >= 4
            year = rng.randint(1978, 1992) if old_zone else rng.randint(1990, 2021)
            state["assets"][pid] = {
                "id": pid, "kind": "pipe", "crs": "EPSG:4326", "length_m": 60.0,
                "installed_on": str(year), "material": rng.choice(["흄관", "흄관", "PE"] if old_zone else ["PE", "흄관"]),
                "diameter_mm": rng.choice([450, 600, 800] if old_zone else [300, 450]),
                "depth_m": round(rng.uniform(0.8, 1.6) if old_zone else rng.uniform(1.2, 3.0), 1),
                "geometry": {"type": "LineString", "coordinates": [[LON0 + x * KX, LAT0 + y * KY],
                                                                   [LON0 + (x + 60) * KX, LAT0 + y * KY]]}}
            run = f"RUN-{pid}"
            state["runs"][run] = {"id": run, "asset_id": pid, "inspection_id": run, "surveyed_on": "2025-10-01",
                                  "direction": "forward", "origin_known": True, "distance_m": 60.0, "unreadable": [], "media": []}
            damaged = rng.random() < (0.6 if old_zone else 0.12)
            defects = [("BK", 40), ("JD", 20)] if damaged else [("CL", 5)]
            for n, (code, score) in enumerate(defects):
                oid = f"{run}-{n}"
                state["observations"][oid] = {"id": oid, "run_id": run, "actor": "합성", "code": code,
                                              "structure_score": score, "distance_m": 10.0 + 15 * n, "evidence": []}
            if rng.random() < (0.55 if damaged and year < 1995 else 0.05):
                events.append({"id": f"EV-{pid}", "lon": LON0 + (x + 30) * KX, "lat": LAT0 + (y + 4) * KY,
                               "occurred_on": f"20{rng.randint(15, 25)}-07-01", "cause": "합성"})
    save_subsidence_events(state, {"source": "합성 예시(실제 사고 아님)", "events": events})
    fit_sinkhole_model(state, {"id": "logit-demo"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    with closing(Store(str(args.db))) as store:
        try:
            store.create("sinkhole-demo")
        except ValueError:
            print("sinkhole-demo 사업이 이미 있습니다.")
            return
        result = store.mutate("sinkhole-demo", 0, build)
        model = result["state"]["risk_models"]["logit-demo"]
        print(f"관로 {len(result['state']['assets'])}개, 함몰 {len(result['state']['subsidence_events'])}건, "
              f"학습 모델 교차검증 AUC {model['cv_auc']}")


if __name__ == "__main__":
    main()
