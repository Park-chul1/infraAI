"""Minimal ESRI Shapefile writer (Point and PolyLine) with UTF-8 DBF, stdlib only.

Used to hand a release's map to the GIS tools Korean clients already use (QGIS,
ArcGIS). Coordinates are WGS84 lon/lat as entered; a .prj and .cpg are included so
the layer opens with the right datum and Hangul attributes.
"""
import struct

PRJ_WGS84 = ('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
             'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
POINT, POLYLINE = 1, 3


def _bbox(points):
    xs = [p[0] for p in points] or [0.0]
    ys = [p[1] for p in points] or [0.0]
    return min(xs), min(ys), max(xs), max(ys)


def _header(shape_type, length_words, bbox):
    return (struct.pack(">7i", 9994, 0, 0, 0, 0, 0, length_words)
            + struct.pack("<2i", 1000, shape_type) + struct.pack("<4d", *bbox) + struct.pack("<4d", 0, 0, 0, 0))


def _content(shape_type, geometry):
    if shape_type == POINT:
        return struct.pack("<i2d", POINT, *geometry)
    points = geometry
    return (struct.pack("<i4d", POLYLINE, *_bbox(points)) + struct.pack("<2i", 1, len(points))
            + struct.pack("<i", 0) + b"".join(struct.pack("<2d", *p) for p in points))


def _dbf(fields, records):
    """fields: [(name<=10 ascii, width)] all character type; values encoded UTF-8 and cut on a char boundary."""
    header_len = 32 + 32 * len(fields) + 1
    record_len = 1 + sum(w for _, w in fields)
    out = bytearray(struct.pack("<4BIHH20x", 3, 126, 12, 3, len(records), header_len, record_len))
    for name, width in fields:
        out += struct.pack("<11sc4xBB14x", name.encode("ascii")[:10], b"C", width, 0)
    out += b"\r"
    for row in records:
        out += b" "
        for (name, width), value in zip(fields, row):
            data = b"" if value is None else str(value).encode("utf-8")
            if len(data) > width:
                data = data[:width].decode("utf-8", "ignore").encode("utf-8")
            out += data.ljust(width, b" ")
    out += b"\x1a"
    return bytes(out)


def write_layer(shape_type, features, fields):
    """features: [(geometry, [values])]. Returns {ext: bytes} for .shp .shx .dbf .prj .cpg."""
    records, offsets = [], []
    position = 50  # words after the 100-byte header
    for number, (geometry, _) in enumerate(features, start=1):
        content = _content(shape_type, geometry)
        offsets.append((position, len(content) // 2))
        records.append(struct.pack(">2i", number, len(content) // 2) + content)
        position += 4 + len(content) // 2
    points = [g for g, _ in features] if shape_type == POINT else [p for g, _ in features for p in g]
    bbox = _bbox(points)
    shp = _header(shape_type, position, bbox) + b"".join(records)
    shx = _header(shape_type, 50 + 4 * len(features), bbox) + b"".join(struct.pack(">2i", o, n) for o, n in offsets)
    return {"shp": shp, "shx": shx, "dbf": _dbf(fields, [v for _, v in features]),
            "prj": PRJ_WGS84.encode(), "cpg": b"UTF-8"}


def release_layers(collection):
    """GeoJSON FeatureCollection from geo.release_geojson → files for gis/manholes.* and gis/pipes.*"""
    manholes, pipes = [], []
    for f in collection["features"]:
        p = f["properties"]
        if f["geometry"]["type"] == "Point":
            manholes.append((tuple(f["geometry"]["coordinates"]), [p.get("asset_id"), p.get("material")]))
        else:
            pipes.append(([tuple(c) for c in f["geometry"]["coordinates"]],
                          [p.get("asset_id"), p.get("upstream_node"), p.get("downstream_node"), p.get("material"),
                           p.get("length_m"), p.get("diameter_mm"), p.get("worst_structure_grade"),
                           p.get("worst_operation_grade"), p.get("physical_defect_count")]))
    files = {}
    if manholes:
        for ext, data in write_layer(POINT, manholes, [("ASSET_ID", 40), ("MATERIAL", 30)]).items():
            files[f"gis/manholes.{ext}"] = data
    if pipes:
        fields = [("ASSET_ID", 40), ("UP_NODE", 40), ("DOWN_NODE", 40), ("MATERIAL", 30), ("LENGTH_M", 16),
                  ("DIAM_MM", 16), ("STR_GRADE", 4), ("OPR_GRADE", 4), ("DEFECTS", 8)]
        for ext, data in write_layer(POLYLINE, pipes, fields).items():
            files[f"gis/pipes.{ext}"] = data
    return files
