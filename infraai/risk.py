"""싱크홀(도로함몰) 위험: 관로 대장 속성 + 사람이 확정한 CCTV 결함 → 관로별 점수·등급과 격자 집계.

근거와 한계는 docs/planning/sinkhole-risk.md에 있다. 요약:

* 기본 점수(``sinkhole_index_v0``)는 학습 없이 쓰는 가중 지수다. 요인과 방향은 국내
  선행연구(Kim et al. 2018 Natural Hazards, 이성열 외 2022·2023, Lee et al. 2023 Applied
  Sciences, Park et al. 2022 Scientific Reports)에서 가져왔고, 가중치는 그 연구들의 중요도
  순위를 반영한 **초기값**이다. 사업 자료로 검증되기 전에는 판정 근거가 아니라 조사 우선순위
  참고값이다.
* 함몰 이력이 쌓이면 ``fit_sinkhole_model``이 같은 요인으로 로지스틱 회귀를 학습하고
  층화 교차검증 AUC를 기록한다(이성열 외 2022의 "함몰점 → 최근접 관로" 매칭 방식).
* CCTV 요인은 사람이 저장한 관측(observations)만 쓴다. 검토 전 AI 후보는 넣지 않는다.
  관측 → 주행(run) → 관로(asset_id = 관로대장 번호)와 주행의 조사일(surveyed_on)로 이어지며,
  같은 관로의 조사가 여러 번이면 가장 최근 조사 하나만 쓴다.
* 알 수 없는 요인은 0으로 채우지 않는다. 아는 요인끼리 가중치를 다시 나누고, 채워진 가중치
  비율을 ``coverage``로 함께 돌려준다.

외부 패키지 없이 표준 라이브러리만 쓴다(서버 런타임 의존성을 늘리지 않기 위해).
격자 핫스팟은 PySAL esda(BSD-3)의 Getis-Ord Gi* 정의를 따라 직접 계산한다.
"""
from __future__ import annotations

import copy
import datetime
import math
import random

from .geo import release_geojson

PROFILE_ID = "sinkhole_index_v0"
# Initial expert weights. CCTV-confirmed soil-loss defects and structural score lead, then
# age (strongest pipe attribute in Lee et al. 2023 / Park et al. 2022), then the rest.
WEIGHTS = {
    "cctv_structure": 0.25, "soil_path": 0.20, "age": 0.20,
    "material": 0.10, "diameter": 0.10, "shallow": 0.10, "slope": 0.05,
}
LABELS = {
    "cctv_structure": "CCTV 구조 결함 점수", "soil_path": "토사 유실 경로 결함(파손·이음부·침입수·토사)",
    "age": "경과 연수", "material": "관 재질", "diameter": "관경", "shallow": "얕은 매설", "slope": "완경사",
}
GRADE_CUTS = (0.2, 0.4, 0.6, 0.8)   # score → grade 1(낮음)..5(매우 높음)
GRADE_NAMES = {1: "낮음", 2: "다소 낮음", 3: "보통", 4: "높음", 5: "매우 높음"}

# Defects through which backfill can wash into the pipe: the mechanism behind
# sewer-induced cave-ins. Codes follow DEFAULT_CODE_LABELS / FIELD_ITEMS; a project's
# own code table (state["code_labels"]) is matched by label as well.
SOIL_PATH = {
    "파손": ("BK", "파손"),
    "이음부": ("JD", "이음부이탈", "이음부단차"),
    "침입수": ("침입수",),
    "토사": ("DS", "토사퇴적"),
    "변형·침하": ("변형", "침하"),
}
# Ordered: first match wins. Lower-cased substring match on the register text.
MATERIALS = (
    (("흄", "hume", "콘크리트", "concrete", "철근", "rc"), 0.8),
    (("도관", "vitrified", "vc", "점토"), 0.7),
    (("주철", "덕타일", "dcip", "cast"), 0.4),
    (("pvc", "hdpe", "pe", "frp", "grp", "폴리", "pp", "합성수지"), 0.3),
)
MIN_EVENTS = 8


def _clamp(value):
    return max(0.0, min(1.0, value))


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _year(text):
    if isinstance(text, str) and len(text) >= 4 and text[:4].isdigit():
        return int(text[:4])
    return None


def _as_of(value):
    if value is None:
        return datetime.date.today()
    if isinstance(value, datetime.date):
        return value
    return datetime.date.fromisoformat(str(value))


# --- per-pipe factors -------------------------------------------------------------------

def _material_risk(material):
    text = str(material or "").strip().lower()
    if not text:
        return None
    for words, risk in MATERIALS:
        if any(w in text for w in words):
            return risk
    return None


def _latest_inspection(state, asset_id):
    groups = {}
    for run in state.get("runs", {}).values():
        if run.get("asset_id") == asset_id:
            groups.setdefault(run.get("inspection_id", run["id"]), []).append(run)
    if not groups:
        return None, None, []
    def key(item):
        dates = [r.get("surveyed_on") for r in item[1] if r.get("surveyed_on")]
        return (max(dates) if dates else "", item[0])
    inspection_id, runs = max(groups.items(), key=key)
    dates = [r.get("surveyed_on") for r in runs if r.get("surveyed_on")]
    return inspection_id, max(dates) if dates else None, [r["id"] for r in runs]


def _family(state, code):
    label = ((state.get("code_labels") or {}).get(code) or {}).get("label")
    for family, words in SOIL_PATH.items():
        if code in words or label in words:
            return family
    return None


def _cctv(state, run_ids):
    """Defect totals on one inspection; add-on scores join their parent (score_parent)."""
    runs = set(run_ids)
    rows = [o for o in state.get("observations", {}).values() if o.get("run_id") in runs]
    totals, families = {}, set()
    for obs in rows:
        score = _num(obs.get("structure_score"))
        if score:
            root = obs.get("score_parent") or obs["id"]
            totals[root] = totals.get(root, 0.0) + score
        family = _family(state, obs.get("code"))
        if family:
            families.add(family)
    return {"observations": len(rows), "max_structure_score": max(totals.values(), default=0.0),
            "soil_path_defects": sorted(families)}


def pipe_factors(state, asset, as_of=None):
    """Factor values in [0, 1] (None = unknown) plus the facts they came from."""
    as_of = _as_of(as_of)
    year = _year(asset.get("installed_on"))
    age = as_of.year - year if year else None
    diameter, depth, slope = (_num(asset.get(k)) for k in ("diameter_mm", "depth_m", "slope_pct"))
    inspection_id, surveyed_on, run_ids = _latest_inspection(state, asset["id"])
    cctv = _cctv(state, run_ids) if inspection_id else None
    inspected = bool(cctv and cctv["observations"])
    factors = {
        "age": _clamp((age - 10) / 30) if age is not None and age >= 0 else None,
        "material": _material_risk(asset.get("material")),
        "diameter": _clamp((diameter - 300) / 700) if diameter else None,
        "shallow": _clamp((3.0 - depth) / 2.0) if depth else None,
        "slope": _clamp((2.0 - slope) / 1.8) if slope is not None else None,
        # A run with no saved observation is "not yet read", not "no defect".
        "cctv_structure": _clamp(cctv["max_structure_score"] / 70) if inspected else None,
        "soil_path": (1.0 if cctv["soil_path_defects"] else 0.0) if inspected else None,
    }
    facts = {"age_years": age, "installed_on": asset.get("installed_on"), "material": asset.get("material"),
             "diameter_mm": diameter, "depth_m": depth, "slope_pct": slope,
             "inspection_id": inspection_id, "surveyed_on": surveyed_on, "cctv": cctv}
    return factors, facts


def _grade(score):
    return 1 + sum(score >= cut for cut in GRADE_CUTS)


def _index(factors, weights):
    known = {k: w for k, w in weights.items() if factors.get(k) is not None}
    total = sum(known.values())
    if not total:
        return None, 0.0, []
    contributions = sorted(((k, w / total * factors[k]) for k, w in known.items()), key=lambda kv: -kv[1])
    return sum(c for _, c in contributions), total / sum(weights.values()), contributions


def _vector(factors, fill):
    return [factors[k] if factors.get(k) is not None else fill.get(k, 0.5) for k in WEIGHTS]


def _sigmoid(z):
    return 1 / (1 + math.exp(-max(-35.0, min(35.0, z))))


def score_pipes(state, as_of=None, model_id=None):
    """Return one row per pipe, highest risk first. ``model_id`` uses a fitted model."""
    model = None
    if model_id is not None:
        model = (state.get("risk_models") or {}).get(model_id)
        if model is None:
            raise KeyError(f"risk model {model_id}")
    rows = []
    for asset_id, asset in sorted(state.get("assets", {}).items()):
        if asset.get("kind") != "pipe":
            continue
        factors, facts = pipe_factors(state, asset, as_of)
        score, coverage, contributions = _index(factors, WEIGHTS)
        row = {"asset_id": asset_id, "profile": PROFILE_ID, "score": None, "grade": None, "grade_name": None,
               "coverage": round(coverage, 3), "factors": factors, "facts": facts,
               "drivers": [{"factor": k, "label": LABELS[k], "contribution": round(c, 3)}
                           for k, c in contributions if c > 0][:3]}
        if model is not None:
            x = _vector(factors, model["fill"])
            row["probability"] = round(_sigmoid(model["bias"] + sum(w * v for w, v in zip(model["weights"], x))), 4)
            row["model_id"] = model_id
        if score is not None:
            row.update(score=round(score, 3), grade=_grade(score), grade_name=GRADE_NAMES[_grade(score)])
        if facts["inspection_id"] and not facts["surveyed_on"]:
            row["warning"] = "조사일이 없는 조사입니다. 주행 정보에 조사일을 넣어야 최신 조사를 고를 수 있습니다."
        rows.append(row)
    key = (lambda r: -(r.get("probability") or 0)) if model else (lambda r: -(r["score"] or -1))
    rows.sort(key=lambda r: (key(r), r["asset_id"]))
    return rows


# --- subsidence history ------------------------------------------------------------------

def save_subsidence_events(state, payload):
    """Action: record cave-in / ground-subsidence points (WGS84) with their provenance."""
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list) or not payload["events"]:
        raise ValueError("events 목록이 필요합니다.")
    source = payload.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source(자료 출처)를 입력하세요. 예: 국토부 지하안전정보시스템 2025 내려받기")
    store = state.setdefault("subsidence_events", {})
    saved = []
    for item in payload["events"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            raise ValueError("각 사고에 id가 필요합니다.")
        lon, lat = _num(item.get("lon")), _num(item.get("lat"))
        if lon is None or lat is None or not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError(f"{item['id']}: WGS84 경위도(lon, lat)를 확인하세요.")
        occurred = item.get("occurred_on")
        if occurred is not None:
            datetime.date.fromisoformat(str(occurred)[:10])
        record = {"id": item["id"], "lon": lon, "lat": lat, "occurred_on": occurred,
                  "cause": item.get("cause"), "size_m": _num(item.get("size_m")), "source": source.strip()}
        if store.get(item["id"]) not in (None, record):
            raise ValueError(f"{item['id']}: 같은 번호의 다른 사고가 이미 있습니다. 새 번호를 쓰세요.")
        store[item["id"]] = record
        saved.append(item["id"])
    return {"saved": len(saved), "ids": saved}


def _segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((p[0]-a[0])*dx + (p[1]-a[1])*dy) / (dx*dx + dy*dy)))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _pipe_lines(state):
    collection = release_geojson({"assets": state.get("assets", {})})
    return {f["properties"]["asset_id"]: f["geometry"]["coordinates"]
            for f in collection["features"] if f["geometry"]["type"] == "LineString"}


def match_events(state, max_distance_m=20.0):
    """Nearest placeable pipe for each event within ``max_distance_m`` (else unmatched)."""
    lines = _pipe_lines(state)
    events = list(state.get("subsidence_events", {}).values())
    if not lines or not events:
        return {}, [e["id"] for e in events]
    lat0 = sum(e["lat"] for e in events) / len(events)
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110574
    local = {k: [(x * kx, y * ky) for x, y in pts] for k, pts in lines.items()}
    matched, unmatched = {}, []
    for event in sorted(events, key=lambda e: e["id"]):
        p = (event["lon"] * kx, event["lat"] * ky)
        best, best_d = None, max_distance_m
        for asset_id, pts in local.items():
            d = min(_segment_distance(p, a, b) for a, b in zip(pts, pts[1:]))
            if d <= best_d:
                best, best_d = asset_id, d
        if best is None:
            unmatched.append(event["id"])
        else:
            matched.setdefault(best, []).append({"event_id": event["id"], "distance_m": round(best_d, 2)})
    return matched, unmatched


# --- trainable model ---------------------------------------------------------------------

def _logistic(xs, ys, l2=0.01, epochs=600, lr=0.5):
    """Class-balanced L2 logistic regression by full-batch gradient descent."""
    n, d = len(xs), len(xs[0])
    pos = sum(ys)
    weight = {1: n / (2 * pos), 0: n / (2 * (n - pos))}
    w, b = [0.0] * d, 0.0
    for _ in range(epochs):
        gw, gb = [l2 * wi for wi in w], 0.0
        for x, y in zip(xs, ys):
            err = (_sigmoid(b + sum(wi * xi for wi, xi in zip(w, x))) - y) * weight[y] / n
            gb += err
            for i in range(d):
                gw[i] += err * x[i]
        w = [wi - lr * g for wi, g in zip(w, gw)]
        b -= lr * gb
    return w, b


def _auc(scores, ys):
    pairs = sorted(zip(scores, ys))
    rank, i, rank_sum = 1, 0, 0.0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        avg = (rank + rank + (j - i) - 1) / 2
        rank_sum += avg * sum(y for _, y in pairs[i:j])
        rank += j - i
        i = j
    pos = sum(ys)
    neg = len(ys) - pos
    return (rank_sum - pos * (pos + 1) / 2) / (pos * neg) if pos and neg else None


def fit_sinkhole_model(state, payload):
    """Action: learn weights for the same factors from matched subsidence history.

    Labels: pipe has ≥1 event within ``max_distance_m``. Unknown factors take the training
    mean so the model never reads "unknown" as "safe". Reports stratified k-fold AUC.
    """
    payload = payload or {}
    model_id = payload.get("id") or "sinkhole-logit"
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("id는 비어 있지 않은 문자열입니다.")
    max_d = _num(payload.get("max_distance_m", 20.0)) or 20.0
    folds = payload.get("folds", 5)
    if type(folds) is not int or not 2 <= folds <= 10:
        raise ValueError("folds는 2~10 정수입니다.")
    matched, unmatched = match_events(state, max_d)
    pipes = [a for _, a in sorted(state.get("assets", {}).items()) if a.get("kind") == "pipe"]
    factors = [pipe_factors(state, a, payload.get("as_of"))[0] for a in pipes]
    ys = [1 if a["id"] in matched else 0 for a in pipes]
    if sum(ys) < MIN_EVENTS or len(ys) - sum(ys) < MIN_EVENTS:
        raise ValueError(f"함몰 이력과 맞은 관로가 {sum(ys)}개입니다. 학습에는 발생·미발생 관로가 각각 "
                         f"{MIN_EVENTS}개 이상 필요합니다. 그 전에는 기본 지수({PROFILE_ID})를 쓰세요.")
    fill = {}
    for k in WEIGHTS:
        known = [f[k] for f in factors if f.get(k) is not None]
        fill[k] = sum(known) / len(known) if known else 0.5
    xs = [_vector(f, fill) for f in factors]
    # Stratified folds with a fixed seed so the same data gives the same report.
    rng = random.Random(payload.get("seed", 7))
    order = {0: [i for i, y in enumerate(ys) if y == 0], 1: [i for i, y in enumerate(ys) if y == 1]}
    fold_of = {}
    for label, idx in order.items():
        rng.shuffle(idx)
        for n, i in enumerate(idx):
            fold_of[i] = n % folds
    aucs = []
    for k in range(folds):
        train = [i for i in range(len(xs)) if fold_of[i] != k]
        test = [i for i in range(len(xs)) if fold_of[i] == k]
        w, b = _logistic([xs[i] for i in train], [ys[i] for i in train])
        auc = _auc([b + sum(wi * xi for wi, xi in zip(w, xs[i])) for i in test], [ys[i] for i in test])
        if auc is not None:
            aucs.append(auc)
    w, b = _logistic(xs, ys)
    model = {"id": model_id, "kind": "logistic", "factors": list(WEIGHTS), "weights": [round(v, 6) for v in w],
             "bias": round(b, 6), "fill": {k: round(v, 6) for k, v in fill.items()},
             "trained_on": {"pipes": len(ys), "positive_pipes": sum(ys), "events_matched": sum(len(v) for v in matched.values()),
                            "events_unmatched": len(unmatched), "max_distance_m": max_d},
             "cv_auc": round(sum(aucs) / len(aucs), 4) if aucs else None, "folds": folds,
             "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    state.setdefault("risk_models", {})[model_id] = model
    return copy.deepcopy(model)


# --- grid + hot spots --------------------------------------------------------------------

def _getis_ord(values):
    """Getis-Ord Gi* z per cell, binary queen contiguity including the cell itself."""
    keys = list(values)
    n = len(keys)
    if n < 3:
        return {k: None for k in keys}
    xs = [values[k] for k in keys]
    mean = sum(xs) / n
    s = math.sqrt(max(sum(x * x for x in xs) / n - mean * mean, 0.0))
    result = {}
    for k in keys:
        neigh = [(k[0] + dx, k[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
        ws = [values[c] for c in neigh if c in values]
        w = len(ws)
        denom = s * math.sqrt((n * w - w * w) / (n - 1)) if n > 1 else 0
        result[k] = round((sum(ws) - mean * w) / denom, 3) if denom else None
    return result


def grid(state, cell_m=100.0, as_of=None, model_id=None):
    """Aggregate pipe risk into square cells (GeoJSON polygons, WGS84).

    Cell value = highest pipe score whose midpoint falls in it; events are counted per
    cell. ``gi_z`` ≥ 1.96 marks a hot spot of high-risk cells (95%).
    """
    cell_m = _num(cell_m)
    if cell_m is None or not 10 <= cell_m <= 5000:
        raise ValueError("cell_m은 10~5000 m입니다.")
    rows = {r["asset_id"]: r for r in score_pipes(state, as_of, model_id)}
    lines = _pipe_lines(state)
    mids = {}
    for asset_id, pts in lines.items():
        a, b = pts[(len(pts) - 1) // 2], pts[len(pts) // 2]
        mids[asset_id] = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    events = list(state.get("subsidence_events", {}).values())
    if not mids:
        return {"type": "FeatureCollection", "cell_m": cell_m, "features": []}
    lat0 = sum(p[1] for p in mids.values()) / len(mids)
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110574
    cell = lambda lon, lat: (math.floor(lon * kx / cell_m), math.floor(lat * ky / cell_m))
    cells = {}
    for asset_id, (lon, lat) in mids.items():
        row = rows.get(asset_id) or {}
        value = row.get("probability") if model_id else row.get("score")
        c = cells.setdefault(cell(lon, lat), {"pipes": [], "max": None, "events": 0})
        c["pipes"].append(asset_id)
        if value is not None:
            c["max"] = max(value, c["max"] or 0.0)
    for event in events:
        key = cell(event["lon"], event["lat"])
        if key in cells:
            cells[key]["events"] += 1
    gi = _getis_ord({k: v["max"] for k, v in cells.items() if v["max"] is not None})
    features = []
    for (i, j), c in sorted(cells.items()):
        x0, y0, x1, y1 = i * cell_m / kx, j * cell_m / ky, (i + 1) * cell_m / kx, (j + 1) * cell_m / ky
        value = c["max"]
        props = {"cell": f"{i}:{j}", "max_risk": round(value, 3) if value is not None else None,
                 "grade": _grade(value) if value is not None and not model_id else None,
                 "pipes": sorted(c["pipes"]), "events": c["events"], "gi_z": gi.get((i, j)),
                 "hotspot": (gi.get((i, j)) or 0) >= 1.96}
        features.append({"type": "Feature", "properties": props, "geometry": {
            "type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}})
    return {"type": "FeatureCollection", "name": "infraai-sinkhole-grid", "cell_m": cell_m,
            "profile": model_id or PROFILE_ID, "features": features}


def risk_report(state, as_of=None, model_id=None):
    rows = score_pipes(state, as_of, model_id)
    matched, unmatched = match_events(state)
    for row in rows:
        row["events_nearby"] = matched.get(row["asset_id"], [])
    counts = {g: sum(1 for r in rows if r["grade"] == g) for g in range(1, 6)}
    return {"profile": PROFILE_ID, "model_id": model_id, "weights": WEIGHTS, "labels": LABELS,
            "grade_names": GRADE_NAMES, "grade_counts": counts, "unscored": sum(1 for r in rows if r["grade"] is None),
            "uninspected": sum(1 for r in rows if r["factors"]["cctv_structure"] is None),
            "events_unmatched": unmatched, "pipes": rows,
            "notice": "초기 가중치로 계산한 조사 우선순위 참고값입니다. 사업 지역 함몰 이력으로 검증하기 전에는 판정 근거로 쓰지 마세요."}


ACTIONS = {"save_subsidence_events": save_subsidence_events, "fit_sinkhole_model": fit_sinkhole_model}
