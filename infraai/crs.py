"""Korean projected coordinates -> WGS84 longitude/latitude, standard library only.

Public and agency sewer GIS in Korea is usually delivered in a Korean Transverse Mercator
system (EPSG:5186 중부원점 GRS80 being the current standard, older registers in EPSG:5174
Bessel). The map view and GeoJSON export work in WGS84 (EPSG:4326), so imports convert
once, keep the original coordinates and CRS beside the result, and refuse CRSs that are
not listed here rather than guessing.
"""
import math

GRS80 = (6378137.0, 1 / 298.257222101)
WGS84 = (6378137.0, 1 / 298.257223563)
BESSEL = (6377397.155, 1 / 299.1528128)
# EPSG:5174 / PROJ +towgs84 (position-vector convention, arc-seconds, ppm).
BESSEL_TO_WGS84 = (-115.80, 474.99, 674.11, 1.16, -2.31, -1.63, 6.43)

# epsg: (label, ellipsoid, lat0, lon0, k0, false easting, false northing)
PROJECTED = {
    5185: ("서부원점(GRS80) EPSG:5185", GRS80, 38.0, 125.0, 1.0, 200000.0, 600000.0),
    5186: ("중부원점(GRS80) EPSG:5186", GRS80, 38.0, 127.0, 1.0, 200000.0, 600000.0),
    5187: ("동부원점(GRS80) EPSG:5187", GRS80, 38.0, 129.0, 1.0, 200000.0, 600000.0),
    5188: ("동해(울릉)원점(GRS80) EPSG:5188", GRS80, 38.0, 131.0, 1.0, 200000.0, 600000.0),
    5179: ("UTM-K(GRS80) EPSG:5179", GRS80, 38.0, 127.5, 0.9996, 1000000.0, 2000000.0),
    5174: ("수정 중부원점(Bessel) EPSG:5174", BESSEL, 38.0, 127.0028902777778, 1.0, 200000.0, 500000.0),
}
SUPPORTED = {4326: "WGS84 경위도 EPSG:4326", **{k: v[0] for k, v in PROJECTED.items()}}


def parse_epsg(value):
    text = str(value).strip().upper().removeprefix("EPSG:")
    try:
        code = int(text)
    except ValueError:
        code = None
    if code not in SUPPORTED:
        raise ValueError("지원하지 않는 좌표계입니다. 지원: " + ", ".join(f"EPSG:{c}" for c in SUPPORTED))
    return code


def _meridian(phi, a, e2):
    e4, e6 = e2 * e2, e2 * e2 * e2
    return a * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
                - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
                + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
                - (35 * e6 / 3072) * math.sin(6 * phi))


def _tm_inverse(x, y, ellipsoid, lat0, lon0, k0, fe, fn):
    """Snyder (1987) eq. 8-12..8-18; sub-millimetre within a Korean zone."""
    a, f = ellipsoid
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    m = _meridian(math.radians(lat0), a, e2) + (y - fn) / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
            + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
            + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    s, c, t = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    c1, t1 = ep2 * c * c, t * t
    n1 = a / math.sqrt(1 - e2 * s * s)
    r1 = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    d = (x - fe) / (n1 * k0)
    lat = phi1 - (n1 * t / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                  + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / c
    return math.degrees(lat), lon0 + math.degrees(lon)


def _to_ecef(lat, lon, ellipsoid):
    a, f = ellipsoid
    e2 = f * (2 - f)
    phi, lam = math.radians(lat), math.radians(lon)
    n = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    return (n * math.cos(phi) * math.cos(lam), n * math.cos(phi) * math.sin(lam), n * (1 - e2) * math.sin(phi))


def _from_ecef(x, y, z, ellipsoid):
    a, f = ellipsoid
    e2 = f * (2 - f)
    p = math.hypot(x, y)
    phi = math.atan2(z, p * (1 - e2))
    for _ in range(8):
        n = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
        phi = math.atan2(z + e2 * n * math.sin(phi), p)
    return math.degrees(phi), math.degrees(math.atan2(y, x))


def _bessel_to_wgs84(lat, lon):
    tx, ty, tz, rx, ry, rz, ds = BESSEL_TO_WGS84
    rx, ry, rz = (math.radians(v / 3600) for v in (rx, ry, rz))
    s = 1 + ds * 1e-6
    x, y, z = _to_ecef(lat, lon, BESSEL)
    x2 = tx + s * (x - rz * y + ry * z)
    y2 = ty + s * (rz * x + y - rx * z)
    z2 = tz + s * (-ry * x + rx * y + z)
    return _from_ecef(x2, y2, z2, WGS84)


def to_wgs84(x, y, epsg):
    """Return (lon, lat) in WGS84 for an easting/northing (or lon/lat for EPSG:4326)."""
    code = parse_epsg(epsg)
    x, y = float(x), float(y)
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("좌표가 숫자가 아닙니다.")
    if code == 4326:
        lon, lat = x, y
    else:
        _, ellipsoid, *params = PROJECTED[code]
        lat, lon = _tm_inverse(x, y, ellipsoid, *params)
        if ellipsoid is BESSEL:
            lat, lon = _bessel_to_wgs84(lat, lon)
    # Korea incl. Dokdo and Marado, with margin. Catches swapped axes and wrong CRS picks.
    if not (32.0 <= lat <= 39.5 and 123.0 <= lon <= 133.0):
        raise ValueError(f"변환 결과({lat:.5f}, {lon:.5f})가 한반도 남측 범위 밖입니다. 좌표계·X/Y 순서를 확인하세요.")
    return round(lon, 8), round(lat, 8)
