"""GeoJSON map export for an approved release.

Field lesson (PipeRepair cafe #7176): one pipe with a missing start coordinate must not
drop other pipes from a batch map. Every asset that cannot be placed is listed with the
reason instead, and pipes are drawn only from the coordinates of their own end manholes.
"""
import json


def _coord(asset):
    try:
        lat, lon = float(asset.get("lat")), float(asset.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return [lon, lat]


def release_geojson(release, per_pipe=None):
    """Return (FeatureCollection dict). `per_pipe` maps asset_id -> extra properties."""
    assets = release.get("assets", {})
    per_pipe = per_pipe or {}
    features, skipped = [], []
    for asset_id, asset in sorted(assets.items()):
        props = {"asset_id": asset_id, "kind": asset.get("kind"), "material": asset.get("material"),
                 **per_pipe.get(asset_id, {})}
        if asset.get("kind") == "manhole":
            point = _coord(asset)
            if point is None:
                skipped.append({"asset_id": asset_id, "reason": "맨홀 좌표 없음 또는 범위 밖"})
                continue
            features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": point},
                             "properties": props})
            continue
        ends = [asset.get("upstream_node"), asset.get("downstream_node")]
        if not all(ends):
            skipped.append({"asset_id": asset_id, "reason": "상·하류 맨홀 번호 미입력"})
            continue
        points = [_coord(assets.get(n, {})) for n in ends]
        missing = [n for n, p in zip(ends, points) if p is None]
        if missing:
            skipped.append({"asset_id": asset_id, "reason": "끝점 좌표 없음: " + ", ".join(missing)})
            continue
        props.update(upstream_node=ends[0], downstream_node=ends[1], length_m=asset.get("length_m"),
                     diameter_mm=asset.get("diameter_mm"))
        features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": points},
                         "properties": props})
    return {"type": "FeatureCollection", "name": "infraai-release",
            "crs_note": "WGS84 경위도(EPSG:4326)로 입력된 값만 사용합니다.",
            "features": features, "skipped": skipped}


def dumps(collection):
    return (json.dumps(collection, ensure_ascii=False, indent=1) + "\n").encode()
