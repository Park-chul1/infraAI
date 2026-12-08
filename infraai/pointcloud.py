"""LiDAR point clouds and sonar profiles → per-distance pipe cross-section metrics.

This is a deliberately basic pipeline so that 3D/sonar inspection data can live next
to the CCTV runs of the same pipe:

1. Read the file: LAS/LAZ (``laspy``), PLY (ASCII or binary), XYZ/TXT point lists, or a
   sonar profile CSV (``distance_m, angle_deg, range_m`` polar or
   ``distance_m, y_m, z_m`` cartesian cross-section points).
2. Put points in a pipe frame. Point clouds use the principal axis (PCA) as the pipe
   axis; the distance along it is the scan chainage. Sonar rows already carry the
   distance of each profile.
3. Cut the scan into cross-sections and measure each one: fitted diameter, ovality
   (max−min of opposite-angle diameters), diameter loss against the nominal diameter,
   and sediment height on the invert. A sector with no returns (e.g. below the
   waterline for LiDAR, above it for sonar) is reported as not measured, never as 0.
4. Merge consecutive out-of-threshold sections into anomaly candidates that carry the
   scan distance and, when the run geometry allows it, the upstream-based position and
   each CCTV run's counter distance so a reader can jump to the same spot in the video.

Only ``numpy`` is required; ``laspy`` (BSD-2) is needed for LAS and ``lazrs`` for LAZ.
Both are optional and imported lazily, so the review workbench still runs without them.
"""

from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import io
import math

PIPELINE_VERSION = "scan-section-v1"
FORMATS = ("las", "laz", "ply", "xyz", "sonar_csv")
SENSORS = ("lidar", "sonar")
MAX_BYTES = 6 * 1024 * 1024
MAX_POINTS = 2_000_000
ANGLE_BINS = 36
DEFAULT_THRESHOLDS = {"ovality_pct": 5.0, "diameter_loss_pct": 10.0, "sediment_pct": 10.0}
# Proposed codes follow the domestic field item names already used in reports;
# diameter loss without a settled code goes to the reader as REVIEW.
CODES = {"ovality_pct": "변형", "sediment_pct": "DS", "diameter_loss_pct": "REVIEW"}
LABELS = {"ovality_pct": "단면 변형(편평률)", "sediment_pct": "토사퇴적(관경 대비)",
          "diameter_loss_pct": "유효 관경 감소"}


def _np():
    try:
        import numpy
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ValueError("점군 처리를 하려면 numpy가 필요합니다: pip install -r requirements-pointcloud.txt") from exc
    return numpy


# --------------------------------------------------------------------------- readers

def detect_format(filename, raw):
    name = (filename or "").lower()
    if raw[:4] == b"LASF":
        return "laz" if name.endswith(".laz") else "las"
    if raw[:4] == b"ply\n" or raw[:5] == b"ply\r\n":
        return "ply"
    if name.endswith(".csv"):
        head = raw[:512].decode("utf-8-sig", "replace").splitlines()[0].lower() if raw else ""
        if "distance" in head:
            return "sonar_csv"
    if name.endswith((".xyz", ".txt", ".pts", ".csv")):
        return "xyz"
    raise ValueError("점군 형식을 알 수 없습니다. LAS/LAZ/PLY/XYZ 또는 소나 CSV를 선택하세요.")


def read_las(raw):
    np = _np()
    try:
        import laspy
    except ImportError as exc:
        raise ValueError("LAS/LAZ를 읽으려면 laspy가 필요합니다: pip install 'laspy[lazrs]'") from exc
    try:
        data = laspy.read(io.BytesIO(raw))
    except Exception as exc:  # laspy raises its own error types (e.g. missing LAZ backend)
        raise ValueError(f"LAS/LAZ 파일을 읽을 수 없습니다: {exc}") from exc
    return np.column_stack([np.asarray(data.x, float), np.asarray(data.y, float), np.asarray(data.z, float)])


_PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2",
              "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
              "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}


def read_ply(raw):
    np = _np()
    end = raw.find(b"end_header")
    if end < 0:
        raise ValueError("PLY 헤더가 끝나지 않았습니다.")
    body_start = raw.index(b"\n", end) + 1
    header = raw[:end].decode("ascii", "replace").splitlines()
    fmt, count, props, elements = None, None, [], []
    for line in header:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "format":
            fmt = parts[1]
        elif parts[0] == "element":
            elements.append(parts[1])
            if elements[0] != "vertex":
                raise ValueError("PLY의 첫 요소가 vertex여야 합니다.")
            if parts[1] == "vertex":
                count = int(parts[2])
        elif parts[0] == "property" and elements[-1:] == ["vertex"]:
            if parts[1] == "list":
                raise ValueError("vertex에 list 속성이 있는 PLY는 지원하지 않습니다.")
            props.append((parts[2], _PLY_TYPES[parts[1]]))
    names = [name for name, _ in props]
    if count is None or not {"x", "y", "z"} <= set(names):
        raise ValueError("PLY에 x, y, z vertex 속성이 필요합니다.")
    if fmt == "ascii":
        text = raw[body_start:].decode("ascii", "replace").split("\n")[:count]
        table = np.loadtxt(text, ndmin=2, usecols=[names.index(k) for k in "xyz"])
        return table.astype(float)
    order = {"binary_little_endian": "<", "binary_big_endian": ">"}.get(fmt)
    if order is None:
        raise ValueError("PLY 형식은 ascii 또는 binary여야 합니다.")
    dtype = np.dtype([(name, order + code) for name, code in props])
    if len(raw) - body_start < dtype.itemsize * count:
        raise ValueError("PLY vertex 데이터가 잘렸습니다.")
    table = np.frombuffer(raw, dtype=dtype, count=count, offset=body_start)
    return np.column_stack([table[k].astype(float) for k in "xyz"])


def read_xyz(raw):
    np = _np()
    rows = []
    for line in raw.decode("utf-8-sig", "replace").splitlines():
        cells = line.replace(",", " ").replace(";", " ").split()
        if len(cells) < 3 or line.lstrip().startswith(("#", "//")):
            continue
        try:
            rows.append([float(cells[0]), float(cells[1]), float(cells[2])])
        except ValueError:
            continue  # header line
    if not rows:
        raise ValueError("XYZ 파일에 좌표 행이 없습니다.")
    return np.asarray(rows, float)


def read_sonar_csv(raw):
    """Return {distance_m: Nx2 array of (lateral, vertical)} relative to the sonar head.

    Polar columns: ``distance_m, angle_deg, range_m`` with 0° = right, 90° = up
    (counter-clockwise looking downstream). Cartesian: ``distance_m, y_m, z_m``.
    """
    np = _np()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    fields = {name.strip().lower(): name for name in reader.fieldnames or []}
    if "distance_m" not in fields:
        raise ValueError("소나 CSV에 distance_m 열이 필요합니다.")
    polar = {"angle_deg", "range_m"} <= set(fields)
    if not polar and not {"y_m", "z_m"} <= set(fields):
        raise ValueError("소나 CSV는 angle_deg·range_m 또는 y_m·z_m 열이 필요합니다.")
    profiles = {}
    for line, row in enumerate(reader, 2):
        try:
            distance = float(row[fields["distance_m"]])
            if polar:
                rng = float(row[fields["range_m"]])
                if not math.isfinite(rng) or rng <= 0:
                    continue  # no return
                angle = math.radians(float(row[fields["angle_deg"]]))
                point = (rng * math.cos(angle), rng * math.sin(angle))
            else:
                point = (float(row[fields["y_m"]]), float(row[fields["z_m"]]))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"소나 CSV {line}번째 줄의 숫자를 확인하세요.") from exc
        if not all(math.isfinite(v) for v in (distance, *point)):
            raise ValueError(f"소나 CSV {line}번째 줄에 유한하지 않은 값이 있습니다.")
        profiles.setdefault(round(distance, 4), []).append(point)
    if not profiles:
        raise ValueError("소나 CSV에 유효한 측정 행이 없습니다.")
    return {d: np.asarray(pts, float) for d, pts in sorted(profiles.items())}


# ------------------------------------------------------------------------- geometry

def pipe_frame(points):
    """Chainage along the principal axis plus 2D section coordinates (lateral, up)."""
    np = _np()
    finite = points[np.isfinite(points).all(axis=1)]
    if len(finite) < 50:
        raise ValueError("점군의 유효 점이 50개 미만입니다.")
    if len(finite) > MAX_POINTS:
        finite = finite[np.random.default_rng(0).choice(len(finite), MAX_POINTS, replace=False)]
    center = finite.mean(axis=0)
    centered = finite - center
    sample = centered[:: max(1, len(centered) // 200_000)]
    _, _, vt = np.linalg.svd(sample, full_matrices=False)
    axis = vt[0]
    if axis[np.argmax(np.abs(axis))] < 0:
        axis = -axis
    up = np.array([0.0, 0.0, 1.0]) - axis[2] * axis
    if np.linalg.norm(up) < 0.2:  # pipe close to vertical (e.g. a manhole scan)
        up = vt[1]
    up /= np.linalg.norm(up)
    lateral = np.cross(axis, up)
    chainage = centered @ axis
    chainage -= chainage.min()
    return chainage, np.column_stack([centered @ lateral, centered @ up])


def _fit_circle(uv):
    np = _np()
    x, y = uv[:, 0], uv[:, 1]
    a = np.column_stack([x, y, np.ones_like(x)])
    b = x * x + y * y
    sol, *_ = np.linalg.lstsq(a, b, rcond=None)
    cx, cy = sol[0] / 2, sol[1] / 2
    r2 = sol[2] + cx * cx + cy * cy
    if not math.isfinite(r2) or r2 <= 0:
        return None
    return float(cx), float(cy), math.sqrt(r2)


def measure_section(uv, nominal_diameter_m=None):
    """Metrics of one cross-section; unmeasurable values are None with a status."""
    np = _np()
    result = {"points": int(len(uv)), "diameter_m": None, "ovality_pct": None,
              "diameter_loss_pct": None, "sediment_pct": None, "sediment_m": None,
              "coverage_pct": 0.0, "status": "measured"}
    if len(uv) < 12:
        return dict(result, status="too_few_points")
    fit = _fit_circle(uv)
    if fit is None:
        return dict(result, status="fit_failed")
    # A flat sediment bed pulls the circle up; drop the bed and refit a few times.
    wall, floor = uv, None
    for _ in range(3):
        cx, cy, radius = fit
        r_ref = (nominal_diameter_m / 2) if nominal_diameter_m else radius
        near_invert = (np.abs(uv[:, 0] - cx) < 0.2 * r_ref) & (uv[:, 1] < cy)
        if near_invert.sum() < 3:
            floor = None
            break
        floor = float(np.median(uv[near_invert, 1]))
        candidate = uv[uv[:, 1] > floor + 0.05 * r_ref]
        if len(candidate) < 12:
            break
        wall = candidate
        fit = _fit_circle(wall) or fit
    cx, cy, radius = fit
    reference = nominal_diameter_m or 2 * radius
    rel = wall - (cx, cy)
    rho = np.hypot(rel[:, 0], rel[:, 1])
    angles = np.degrees(np.arctan2(rel[:, 1], rel[:, 0]))
    bins = ((angles + 180.0) // (360.0 / ANGLE_BINS)).astype(int) % ANGLE_BINS
    radial = np.full(ANGLE_BINS, np.nan)
    for k in np.unique(bins):
        radial[k] = float(np.median(rho[bins == k]))
    measured = np.isfinite(radial)
    result["coverage_pct"] = round(100.0 * measured.sum() / ANGLE_BINS, 1)
    half = ANGLE_BINS // 2
    pairs = [radial[k] + radial[k + half] for k in range(half) if measured[k] and measured[k + half]]
    if measured.sum() >= ANGLE_BINS // 3:
        values = radial[measured]
        mean_d = float(np.median(pairs)) if len(pairs) >= 6 else 2 * float(np.median(values))
        result["diameter_m"] = round(mean_d, 4)
        # Dmax − Dmin over the visible wall, from the radial extremes about the fitted centre.
        result["ovality_pct"] = round(100.0 * 2 * float(values.max() - values.min()) / reference, 2)
        if nominal_diameter_m:
            result["diameter_loss_pct"] = round(max(0.0, 100.0 * (nominal_diameter_m - mean_d) / nominal_diameter_m), 2)
    else:
        result["status"] = "partial_coverage"
    if floor is not None:
        depth = max(0.0, floor - (cy - reference / 2))
        result["sediment_m"] = round(depth, 4)
        result["sediment_pct"] = round(100.0 * depth / reference, 2)
    return result


# ------------------------------------------------------------------------- pipeline

def sections(fmt, raw, slice_m=0.25):
    """Yield (distance_m, Nx2 section points) for the decoded file."""
    np = _np()
    if fmt == "sonar_csv":
        return list(read_sonar_csv(raw).items())
    reader = {"las": read_las, "laz": read_las, "ply": read_ply, "xyz": read_xyz}[fmt]
    chainage, uv = pipe_frame(reader(raw))
    index = np.floor(chainage / slice_m).astype(int)
    out = []
    for k in np.unique(index):
        mask = index == k
        out.append((round((k + 0.5) * slice_m, 4), uv[mask]))
    return out


def analyze(fmt, raw, nominal_diameter_m=None, slice_m=0.25, thresholds=None):
    """Full profile plus merged anomaly segments, in scan distance."""
    if fmt not in FORMATS:
        raise ValueError(f"format은 {', '.join(FORMATS)} 중 하나여야 합니다.")
    limits = dict(DEFAULT_THRESHOLDS, **(thresholds or {}))
    profile = [dict(distance_m=d, **measure_section(uv, nominal_diameter_m))
               for d, uv in sections(fmt, raw, slice_m)]
    return {"profile": profile, "anomalies": find_anomalies(profile, limits), "thresholds": limits}


def find_anomalies(profile, thresholds):
    """Merge neighbouring out-of-threshold sections (one missing section is bridged)."""
    distances = sorted(row["distance_m"] for row in profile)
    steps = sorted(b - a for a, b in zip(distances, distances[1:]))
    max_gap = 2.5 * steps[len(steps) // 2] if steps else 0.0
    anomalies = []
    for metric, limit in thresholds.items():
        current = None
        for row in profile:
            value = row.get(metric)
            if value is not None and value >= limit:
                gap = current and row["distance_m"] - current["end_m"] > max_gap
                if current is None or gap:
                    if current:
                        anomalies.append(current)
                    current = {"metric": metric, "code": CODES[metric], "label": LABELS[metric],
                               "start_m": row["distance_m"], "end_m": row["distance_m"],
                               "peak_m": row["distance_m"], "peak_value": value, "sections": 0}
                current["end_m"] = row["distance_m"]
                current["sections"] += 1
                if value > current["peak_value"]:
                    current.update(peak_m=row["distance_m"], peak_value=value)
        if current:
            anomalies.append(current)
    for row in anomalies:
        row["severity"] = "high" if row["peak_value"] >= 2 * thresholds[row["metric"]] else "medium"
        row["threshold"] = thresholds[row["metric"]]
    return sorted(anomalies, key=lambda a: (a["start_m"], a["metric"]))


# ------------------------------------------------------------------ project action

def _position(scan, length, distance):
    if scan["direction"] not in ("forward", "reverse") or not scan["origin_known"] or not length:
        return None
    value = scan["start_offset_m"] + distance
    if not 0 <= value <= length:
        return None
    return round(length - value if scan["direction"] == "reverse" else value, 3)


def _run_counters(state, scan, position):
    """CCTV counter distance of the same upstream-based position in each run of the pipe."""
    out = []
    for run_id, run in sorted(state.get("runs", {}).items()):
        if run.get("asset_id") != scan["asset_id"]:
            continue
        row = {"run_id": run_id, "direction": run.get("direction"), "counter_m": None}
        length = run.get("reference_length_m")
        if position is not None and run.get("origin_known") and isinstance(length, (int, float)):
            if run.get("direction") == "forward":
                row["counter_m"] = position
            elif run.get("direction") == "reverse":
                row["counter_m"] = round(length - position, 3)
        out.append(row)
    return out


def _positive(value, name, default=None):
    if value is None:
        return default
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name}은 양수여야 합니다.")
    return float(value)


def import_scan(state, payload):
    """Decode, analyze and store one LiDAR/sonar scan of a pipe asset.

    Scan IDs are immutable: re-sending identical bytes and options is a no-op, anything
    else under the same ID is rejected. Anomalies are stored as pending scan candidates
    for a reader; nothing becomes an observation without a human decision.
    """
    if not isinstance(payload, dict):
        raise ValueError("스캔 반입 정보를 확인하세요.")
    for key in ("id", "asset_id", "filename"):
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            raise ValueError(f"{key} 값을 입력하세요.")
    asset = state.get("assets", {}).get(payload["asset_id"])
    if asset is None:
        raise ValueError("스캔 대상 자산이 없습니다.")
    sensor = payload.get("sensor", "lidar")
    if sensor not in SENSORS:
        raise ValueError("sensor는 lidar 또는 sonar여야 합니다.")
    encoded = payload.get("file_base64")
    if not isinstance(encoded, str) or not 0 < len(encoded) <= 4 * ((MAX_BYTES + 2) // 3):
        raise ValueError("1바이트 이상 6 MiB 이하의 스캔 파일을 선택하세요. 큰 점군은 CLI로 먼저 줄이세요.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("스캔 파일 데이터가 손상됐습니다.") from exc
    fmt = payload.get("format") or detect_format(payload["filename"], raw)
    direction = payload.get("direction", "unknown")
    if direction not in ("forward", "reverse", "unknown"):
        raise ValueError("direction must be forward, reverse or unknown")
    origin_known = payload.get("origin_known", False)
    if not isinstance(origin_known, bool):
        raise ValueError("origin_known must be true or false")
    offset = payload.get("start_offset_m", 0.0)
    if type(offset) not in (int, float) or not math.isfinite(offset):
        raise ValueError("start_offset_m는 숫자여야 합니다.")
    register_mm = asset.get("diameter_mm")
    nominal = _positive(payload.get("nominal_diameter_m"), "nominal_diameter_m",
                        register_mm / 1000 if type(register_mm) in (int, float) and register_mm > 0 else None)
    slice_m = _positive(payload.get("slice_m"), "slice_m", 0.25)
    thresholds = payload.get("thresholds") or {}
    if not isinstance(thresholds, dict) or set(thresholds) - set(DEFAULT_THRESHOLDS):
        raise ValueError(f"thresholds 키는 {', '.join(DEFAULT_THRESHOLDS)} 중에서 고르세요.")
    for key, value in thresholds.items():
        _positive(value, key)
    digest = hashlib.sha256(raw).hexdigest()
    identity = {"id": payload["id"], "asset_id": payload["asset_id"], "sensor": sensor, "format": fmt,
                "filename": payload["filename"], "sha256": digest, "size_bytes": len(raw),
                "direction": direction, "origin_known": origin_known, "start_offset_m": float(offset),
                "nominal_diameter_m": nominal, "slice_m": slice_m,
                "surveyed_on": payload.get("surveyed_on"), "pipeline_version": PIPELINE_VERSION}
    scans = state.setdefault("scans", {})
    existing = scans.get(payload["id"])
    if existing is not None:
        if {k: existing.get(k) for k in identity} != identity or existing["thresholds"] != dict(
                DEFAULT_THRESHOLDS, **thresholds):
            raise ValueError("스캔 ID는 바꿀 수 없습니다. 수정된 자료는 새 ID로 반입하세요.")
        return {"status": "unchanged", "scan_id": payload["id"], "anomalies": len(existing["anomalies"])}
    analysis = analyze(fmt, raw, nominal, slice_m, thresholds)
    length = asset.get("length_m") if isinstance(asset.get("length_m"), (int, float)) else None
    for number, anomaly in enumerate(analysis["anomalies"], 1):
        position = _position(identity, length, anomaly["peak_m"])
        anomaly.update(id=f"{payload['id']}:{number}", status="pending", position_m=position,
                       position_status="normalized" if position is not None else "unresolved",
                       cctv=_run_counters(state, identity, position))
    measured = [row for row in analysis["profile"] if row["status"] == "measured"]
    record = dict(identity, **analysis, summary={
        "sections": len(analysis["profile"]), "measured_sections": len(measured),
        "scan_length_m": analysis["profile"][-1]["distance_m"] if analysis["profile"] else 0,
        "sediment_measured": any(row["sediment_pct"] is not None for row in analysis["profile"]),
        "anomalies": len(analysis["anomalies"]),
    })
    scans[payload["id"]] = record
    return {"status": "imported", "scan_id": payload["id"], "summary": record["summary"],
            "anomalies": analysis["anomalies"]}


def main(argv=None):
    """Analyze a local scan without the workbench: python -m infraai.pointcloud FILE."""
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="LiDAR/sonar cross-section analysis")
    parser.add_argument("file", type=Path)
    parser.add_argument("--format", choices=FORMATS)
    parser.add_argument("--nominal-diameter", type=float, help="nominal internal diameter in metres")
    parser.add_argument("--slice", type=float, default=0.25, help="section length in metres (point clouds)")
    parser.add_argument("--profile", action="store_true", help="print every section, not only anomalies")
    args = parser.parse_args(argv)
    raw = args.file.read_bytes()
    fmt = args.format or detect_format(args.file.name, raw)
    result = analyze(fmt, raw, args.nominal_diameter, args.slice)
    if not args.profile:
        result.pop("profile")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
