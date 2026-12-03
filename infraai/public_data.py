"""Preload sewer pipes and manholes from public or agency-supplied GIS files.

What can be obtained in Korea (checked 2026-12, see docs/planning/public-sewer-data.md):
pipe-by-pipe sewer GIS (UIS 하수관로·맨홀 레이어) is an underground-facility layer whose
public release is restricted, so the national portals do not offer it for download.
Projects get it from the client agency for the contracted area, usually as SHP exported
to GeoJSON/CSV in EPSG:5186 or EPSG:5174. Some local governments publish point
facilities (맨홀·빗물받이·침투시설) as CSV with TM coordinates under open licences.

This importer accepts both. It keeps every source row through ``import_packet`` (the
original attribute values, coordinates and CRS), records the licence the user declared,
converts coordinates to WGS84 once, and never overwrites an asset that came from a
different source. A pipe without from/to manhole numbers is linked to the manholes that
sit on its two ends, and that link is marked as derived from the digitised line order.
"""
import base64
import binascii
import csv
import io
import math

from .assets import save_asset
from .crs import parse_epsg, to_wgs84
from .intake import import_packet

MAX_FEATURES = 20000
LICENSES = {
    "KOGL-1": "공공누리 제1유형(출처표시)",
    "KOGL-2": "공공누리 제2유형(출처표시·상업적 이용금지)",
    "KOGL-3": "공공누리 제3유형(출처표시·변경금지)",
    "KOGL-4": "공공누리 제4유형(출처표시·상업적 이용금지·변경금지)",
    "unrestricted": "이용허락범위 제한 없음(공공데이터포털 표기)",
    "agency-agreement": "발주처 제공 자료(사업 계약·보안서약 범위 내 사용)",
}
LICENSE_WARNINGS = {
    "KOGL-2": "상업적 이용 금지 자료입니다. 유료 납품물에 포함하지 마세요.",
    "KOGL-3": "변경 금지 자료입니다. 원 속성값을 수정하지 말고 출처를 표시하세요.",
    "KOGL-4": "상업적 이용·변경 금지 자료입니다. 내부 참고용으로만 쓰세요.",
    "agency-agreement": "발주처 보안 자료일 수 있습니다. 사업 범위 밖으로 반출하지 마세요.",
}
# Logical field -> candidate source column names (first present one wins). The FTR_IDN /
# STD_DIP style names follow the 지하시설물 전산화 표준 layer schema used by UIS exports;
# check them against the delivered data dictionary before trusting the match.
FIELD_CANDIDATES = {
    "id": ["관리번호", "관로번호", "맨홀번호", "시설물번호", "FTR_IDN", "id", "ID"],
    "kind": ["시설구분", "종류", "kind"],
    "upstream_node": ["시점맨홀", "상류맨홀", "시점", "BEG_IDN", "upstream_node", "from"],
    "downstream_node": ["종점맨홀", "하류맨홀", "종점", "END_IDN", "downstream_node", "to"],
    "diameter_mm": ["관경", "관경(mm)", "구경", "STD_DIP", "diameter_mm"],
    "material": ["관재질", "재질", "MOP_CDE", "material"],
    "length_m": ["연장", "연장(m)", "BYC_LEN", "length_m"],
    "installed_on": ["설치년도", "설치일자", "IST_YMD", "installed_on"],
    "depth_m": ["심도", "맨홀심도", "관심도", "HSI_DEP", "depth_m"],
    "slope_pct": ["구배", "구배(%)", "경사", "경사(%)", "slope_pct"],
    "x": ["X좌표", "x좌표", "X", "x", "경도", "lon", "TM_X"],
    "y": ["Y좌표", "y좌표", "Y", "y", "위도", "lat", "TM_Y"],
}
KIND_WORDS = {"manhole": ("맨홀", "manhole", "MH", "node"), "pipe": ("관로", "관거", "pipe", "line")}


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 값을 입력하세요.")
    return value.strip()


def _fields(payload, columns):
    chosen = payload.get("fields") or {}
    if not isinstance(chosen, dict):
        raise ValueError("fields는 논리 항목 → 원본 열 이름 대응이어야 합니다.")
    result = {}
    for logical, candidates in FIELD_CANDIDATES.items():
        name = chosen.get(logical)
        if name:
            if name not in columns:
                raise ValueError(f"{logical}에 지정한 열 '{name}'이 원본에 없습니다.")
            result[logical] = name
            continue
        found = next((c for c in candidates if c in columns), None)
        if found:
            result[logical] = found
    return result


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.replace(",", "").strip()
        if not value:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _year(value):
    text = str(value or "").strip().replace(".", "-").replace("/", "-")
    digits = text.replace("-", "")
    if len(digits) >= 8 and digits[:8].isdigit():
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    if len(digits) >= 4 and digits[:4].isdigit() and 1900 <= int(digits[:4]) <= 2100:
        return digits[:4]
    return None


def _kind(value, default):
    text = str(value or "").strip()
    for kind, words in KIND_WORDS.items():
        if any(w.lower() in text.lower() for w in words):
            return kind
    return default


def _features_geojson(collection):
    if not isinstance(collection, dict) or collection.get("type") != "FeatureCollection":
        raise ValueError("GeoJSON FeatureCollection을 입력하세요.")
    features = collection.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("GeoJSON에 지형지물이 없습니다.")
    rows = []
    for feature in features:
        geometry = (feature or {}).get("geometry") or {}
        props = (feature or {}).get("properties") or {}
        coords = geometry.get("coordinates")
        kind = {"Point": "manhole", "LineString": "pipe", "MultiLineString": "pipe"}.get(geometry.get("type"))
        if geometry.get("type") == "MultiLineString":
            coords = coords[0] if isinstance(coords, list) and len(coords) == 1 else None
        rows.append({"props": props, "kind": kind, "coords": coords,
                     "geometry_type": geometry.get("type")})
    return rows


def _features_csv(payload):
    encoding = payload.get("encoding", "utf-8-sig")
    if encoding not in ("utf-8-sig", "cp949"):
        raise ValueError("UTF-8 또는 CP949 인코딩을 선택하세요.")
    try:
        raw = base64.b64decode(_text(payload.get("file_base64"), "file_base64"), validate=True)
        content = raw.decode(encoding)
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise ValueError("CSV 파일을 선택한 인코딩으로 읽을 수 없습니다.") from exc
    reader = csv.DictReader(io.StringIO(content, newline=""))
    return [{"props": dict(row), "kind": None, "coords": None, "geometry_type": None} for row in reader]


def _metres(a, b):
    lat = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * 111320 * math.cos(lat), (a[1] - b[1]) * 110574)


def _line_length(points):
    return round(sum(_metres(p, q) for p, q in zip(points, points[1:])), 2)


def import_gis_assets(state, payload):
    """Action: import one GIS layer version as register assets with WGS84 coordinates."""
    if not isinstance(payload, dict):
        raise ValueError("GIS 반입 정보를 확인하세요.")
    source_id = _text(payload.get("source_id"), "source_id")
    version = _text(payload.get("version"), "version")
    provider = _text(payload.get("provider"), "provider(제공기관)")
    license_code = payload.get("license")
    if license_code not in LICENSES:
        raise ValueError("이용허락 유형을 선택하세요: " + ", ".join(LICENSES))
    epsg = parse_epsg(payload.get("crs", ""))
    default_kind = payload.get("default_kind", "manhole")
    if default_kind not in ("pipe", "manhole"):
        raise ValueError("default_kind는 pipe 또는 manhole입니다.")
    snap_m = _number(payload.get("snap_m", 1.0)) or 1.0
    if "geojson" in payload:
        features = _features_geojson(payload["geojson"])
        fmt = "geojson"
    else:
        features = _features_csv(payload)
        fmt = "csv"
    if not features or len(features) > MAX_FEATURES:
        raise ValueError(f"1~{MAX_FEATURES}개 지형지물만 한 번에 반입할 수 있습니다.")
    columns = set().union(*(f["props"].keys() for f in features))
    fields = _fields(payload, columns)
    if "id" not in fields:
        raise ValueError("시설 번호 열을 찾지 못했습니다. fields.id로 열 이름을 지정하세요.")

    rows, prepared, skipped = [], [], []
    for ordinal, feature in enumerate(features, 1):
        props = feature["props"]
        def get(name, props=props):
            return props.get(fields[name]) if name in fields else None
        raw_id = str(get("id") if get("id") is not None else "").strip()
        kind = feature["kind"] or _kind(get("kind"), default_kind)
        coords = feature["coords"]
        if coords is None and "x" in fields and "y" in fields:
            coords = [get("x"), get("y")]
        values = {k: v for k, v in props.items()}
        values["_geometry"] = {"type": feature["geometry_type"] or "Point", "coordinates": coords,
                               "crs": f"EPSG:{epsg}"}
        row_id = str(ordinal)
        table = "manholes" if kind == "manhole" else "pipes"
        rows.append({"table": table, "row_id": row_id, "values": values})
        if not raw_id:
            skipped.append({"row": ordinal, "reason": "시설 번호 없음"})
            continue
        try:
            if kind == "manhole":
                if not isinstance(coords, (list, tuple)) or len(coords) < 2:
                    raise ValueError("좌표 없음")
                points = [to_wgs84(coords[0], coords[1], epsg)]
            else:
                if feature["geometry_type"] is None:
                    points = []
                else:
                    if not isinstance(coords, list) or len(coords) < 2:
                        raise ValueError("관로 선형 좌표가 2점 미만이거나 다중 선형입니다")
                    points = [to_wgs84(p[0], p[1], epsg) for p in coords]
        except (TypeError, ValueError, IndexError) as error:
            skipped.append({"row": ordinal, "asset_id": raw_id, "reason": str(error)})
            continue
        prepared.append((raw_id, kind, table, row_id, get, points))

    packet = {"source_id": source_id, "version": version, "rows": rows,
              "filename": payload.get("filename") or f"{source_id}.{fmt}",
              "provenance": {"provider": provider, "license": license_code,
                             "license_label": LICENSES[license_code], "url": payload.get("url"),
                             "retrieved_on": payload.get("retrieved_on"), "crs": f"EPSG:{epsg}",
                             "format": fmt, "fields": fields}}
    packet_result = import_packet(state, packet)
    if packet_result["status"] == "conflict":
        return {**packet_result, "imported": 0, "skipped": skipped}

    assets = state.setdefault("assets", {})
    manholes = {k: (a["lon"], a["lat"]) for k, a in assets.items() if a.get("kind") == "manhole"
                and isinstance(a.get("lat"), (int, float)) and isinstance(a.get("lon"), (int, float))}
    saved, conflicts, snapped = [], [], 0
    seen = set()
    for raw_id, kind, table, row_id, get, points in sorted(prepared, key=lambda p: p[1] != "manhole"):
        if (kind, raw_id) in seen:
            skipped.append({"row": int(row_id), "asset_id": raw_id, "reason": "같은 자료 안에서 중복된 번호"})
            continue
        seen.add((kind, raw_id))
        existing = assets.get(raw_id)
        if existing and (existing.get("kind") != kind
                         or (existing.get("source") or {}).get("source_id") != source_id):
            conflicts.append({"asset_id": raw_id, "reason": "다른 출처의 같은 번호 시설이 이미 있어 덮어쓰지 않음"})
            continue
        record = {"id": raw_id, "kind": kind,
                  "source": {"source_id": source_id, "version": version, "table": table, "row_id": row_id},
                  "public_source": {"provider": provider, "license": license_code}}
        material = get("material")
        if material not in (None, ""):
            record["material"] = str(material).strip()
        installed = _year(get("installed_on"))
        if installed:
            record["installed_on"] = installed
        if kind == "manhole":
            record["lon"], record["lat"] = points[0]
            depth = _number(get("depth_m"))
            if depth:
                record["depth_m"] = depth
            manholes[raw_id] = points[0]
        else:
            for name in ("upstream_node", "downstream_node"):
                value = get(name)
                if value not in (None, ""):
                    record[name] = str(value).strip()
            diameter = _number(get("diameter_mm"))
            if diameter:
                record["diameter_mm"] = diameter
            depth = _number(get("depth_m"))
            if depth:
                record["depth_m"] = depth
            slope = _number(get("slope_pct"))
            if slope is not None:
                record["slope_pct"] = slope
            length = _number(get("length_m"))
            if points:
                record.update(geometry={"type": "LineString", "coordinates": [list(p) for p in points]},
                              crs="EPSG:4326")
                if not length:
                    length, record["length_source"] = _line_length(points), "geometry"
            if length:
                record["length_m"] = length
            if points and not (record.get("upstream_node") and record.get("downstream_node")):
                ends = [_nearest(manholes, points[0], snap_m), _nearest(manholes, points[-1], snap_m)]
                if all(ends) and ends[0] != ends[1]:
                    record["upstream_node"], record["downstream_node"] = ends
                    record["node_source"] = "snapped_digitized_order"
                    snapped += 1
        saved.append(save_asset(state, record)["id"])
    warning = LICENSE_WARNINGS.get(license_code)
    return {**packet_result, "imported": len(saved), "asset_ids": saved, "skipped": skipped,
            "conflicts": conflicts, "snapped_pipes": snapped, "fields": fields,
            "license": LICENSES[license_code], "warnings": [warning] if warning else []}


def _nearest(manholes, point, limit):
    best, best_d = None, limit
    for asset_id, other in manholes.items():
        d = _metres(point, other)
        if d <= best_d:
            best, best_d = asset_id, d
    return best


# Sources checked on 2026-12-03. Shown in the map page so users pick a licence knowingly.
CATALOG = [
    {"id": "agency-uis", "name": "발주처 하수도 GIS(UIS 하수관로·맨홀 레이어)",
     "provider": "사업 발주 지자체·공단", "license": "agency-agreement", "pipes": True, "manholes": True,
     "access": "사업 계약 후 발주처에 대상 구역 SHP/GDB를 요청 → QGIS에서 GeoJSON(원 좌표계 유지)으로 저장해 반입",
     "note": "관로 단위 지하시설물 도면은 공개 제한 자료라 공공 포털에서 내려받을 수 없음. 보안서약·반출 조건을 따름."},
    {"id": "local-open-points", "name": "지자체 개방 점 시설(맨홀·빗물받이·침투시설 등) CSV",
     "provider": "예: 서울특별시 빗물관리 시설 공간정보", "license": "unrestricted", "pipes": False, "manholes": True,
     "access": "공공데이터포털 파일데이터 내려받기(CP949, EPSG:5186 TM 좌표) → CSV 반입",
     "url": "https://www.data.go.kr/data/15134240/fileData.do",
     "note": "시설 종류·지역이 제한적. 데이터셋마다 이용허락 표기를 다시 확인."},
    {"id": "molit-drainage-area", "name": "국토교통부 (연속주제) 하수도 배수구역 SHP",
     "provider": "국토교통부 국가공간정보센터", "license": "KOGL-4", "pipes": False, "manholes": False,
     "access": "공공데이터포털 파일데이터(SHP)", "url": "https://www.data.go.kr/data/15129161/fileData.do",
     "note": "면 자료라 관로 반입 대상 아님. 공공누리 4유형: 상업적 이용·변경 금지, 내부 참고용."},
    {"id": "vworld-basemap", "name": "브이월드 배경지도 WMTS(위성·일반·하이브리드)",
     "provider": "국토교통부 공간정보 오픈플랫폼", "license": "KOGL-1", "pipes": False, "manholes": False,
     "access": "브이월드 회원가입 → 오픈API 인증키 발급(무료) → INFRAAI_VWORLD_KEY 또는 ~/.config/infraai/map.json",
     "url": "https://www.data.go.kr/en/data/3046388/openapi.do",
     "note": "지도 화면 배경으로만 사용. 영상 타일을 일괄 저장·재배포하지 않음."},
]
