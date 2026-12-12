"""하수관로 현황 조사 보고서 — field-program style per-pipe report.

Layout follows the report a domestic survey company returned as its delivered format
(2026-12-01 reply, original kept outside Git): an A4 page per photo block with

* a header table: 사업명·보고서번호, 발주처·사업기간, 처리/배수구역·배수분구, 조사위치·시공자,
  조사목적·조사일자·조사자, the pipe row (관로번호·구분·관종·규격·배수방식·연장·총주행거리·미주행거리),
  상·하류 맨홀 rows, 맨홀 좌표, 구조적/운영적 상태등급, and the 미주행 table;
* a vertical pipe schematic from 상류맨홀 (0 m) to 하류맨홀 (연장) with a marker, distance
  label and clock-position symbol for every reported item; and
* photos two per row, five rows per page, captioned ``(시설)항목(등급) [hh:mm:ss]``.

Only the approved release snapshot is read, so the report is reproducible from the same
submission. Values that were never recorded print as blank or ``미측정`` rather than 0.
"""
from collections import defaultdict
from html import escape
import math

from .exports import _approved, _position

TITLE = "하수관로 현황 조사 보고서"
PHOTOS_PER_PAGE = 10

# Built-in display names. A project's own code table (save_code_labels) wins.
# Only codes whose meaning is settled in the public manuals are listed; anything else
# prints its original code so nothing is silently renamed.
DEFAULT_CODE_LABELS = {
    "CL": ("관로", "균열길이"), "CC": ("관로", "균열원주"), "SD": ("관로", "표면손상"),
    "BK": ("관로", "파손"), "LP": ("관로", "연결관돌출"), "DS": ("관로", "토사퇴적"),
    "REVIEW": ("관로", "AI검토영역"),
}
# Item names as they appear in a delivered domestic report (field program output).
# Typing one of these as the observation code prints it with the right facility prefix.
FIELD_ITEMS = {
    **{name: "관로" for name in ("이음부이탈", "이음부단차", "균열원주", "균열길이", "변형", "침하", "침입수",
                                "파손", "표면손상", "연결관돌출", "토사퇴적")},
    **{name: "상태" for name in ("조사시작(순주행)", "조사시작(역주행)", "조사시작(맨홀)", "조사완료(맨홀)",
                                "조사중단", "곡관", "이음부(접합부)존재")},
}
SEVERITY = {"S": "소", "M": "중", "L": "대", "소": "소", "중": "중", "대": "대"}
STATUS_CATEGORIES = ("status", "상태")


def _t(value, unit=""):
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        value = f"{value:.2f}"
    return escape(f"{value}{unit}")


def _coord(value):
    """Coordinates keep their entered precision; _t's 2-decimal rounding would move a point ~1 km."""
    if isinstance(value, float):
        return escape(f"{value:.8f}".rstrip("0").rstrip("."))
    return _t(value)


def _grade(value):
    """Grades print with two decimals (1.00), as section means do in the delivered report."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:.2f}"
    return _t(value) or "미산정"


def _m(value, missing=""):
    return f"{value:.2f}m" if isinstance(value, (int, float)) and not isinstance(value, bool) else missing


def _hms(ms):
    if not isinstance(ms, int):
        return ""
    s = ms // 1000
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _label(release, obs, asset):
    table = release.get("code_labels") or {}
    code = str(obs.get("code"))
    if code in table:
        facility, label = table[code]["facility"], table[code]["label"]
    elif code in DEFAULT_CODE_LABELS:
        facility, label = DEFAULT_CODE_LABELS[code]
    elif code in FIELD_ITEMS:
        facility, label = FIELD_ITEMS[code], code
    else:
        facility, label = "관로", code
    if obs.get("category") in STATUS_CATEGORIES:
        facility = "상태"
    elif asset.get("kind") == "manhole" and facility == "관로":
        facility = "맨홀"
    grade = obs.get("grade")
    grade = SEVERITY.get(str(grade), grade) if grade is not None else None
    return f"({facility}){label}" + (f"({grade})" if grade not in (None, "") else "")


def _clock_svg(start, end, size=16):
    """Clock-position symbol: a circle with a cross, the affected arc filled."""
    r = size / 2 - 1
    c = size / 2
    parts = [f'<svg class="clock" width="{size}" height="{size}" viewBox="0 0 {size} {size}">']
    if isinstance(start, (int, float)) and not isinstance(start, bool):
        end = end if isinstance(end, (int, float)) and not isinstance(end, bool) else start
        a0 = (start % 12) / 12 * 2 * math.pi
        a1 = (end % 12) / 12 * 2 * math.pi
        if a1 <= a0:
            a1 += 2 * math.pi
        if a1 - a0 < 0.26:  # point defect: show a 1-hour wedge around it
            a0, a1 = a0 - 0.26, a0 + 0.26
        if a1 - a0 >= 2 * math.pi - 1e-6:
            parts.append(f'<circle cx="{c}" cy="{c}" r="{r}" fill="#1a7f5a"/>')
        else:
            x0, y0 = c + r * math.sin(a0), c - r * math.cos(a0)
            x1, y1 = c + r * math.sin(a1), c - r * math.cos(a1)
            large = 1 if a1 - a0 > math.pi else 0
            parts.append(f'<path d="M{c},{c} L{x0:.2f},{y0:.2f} A{r},{r} 0 {large} 1 {x1:.2f},{y1:.2f} Z" fill="#1a7f5a"/>')
    parts.append(f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="#222" stroke-width="1"/>'
                 f'<line x1="{c}" y1="1" x2="{c}" y2="{size - 1}" stroke="#222" stroke-width=".8"/>'
                 f'<line x1="1" y1="{c}" x2="{size - 1}" y2="{c}" stroke="#222" stroke-width=".8"/></svg>')
    return "".join(parts)


def _photo(release, obs):
    """First exportable evidence: (data URL or None, time_ms)."""
    run = release["runs"][obs["run_id"]]
    media = {m.get("id"): m for m in run.get("media", [])}
    for ev in obs.get("evidence", []):
        medium = media.get(ev.get("media_id"))
        if not medium:
            continue
        allowed = ev.get("export_allowed") is True and medium.get("export_allowed") is not False
        photo = ev.get("photo_data_url") if allowed else None
        if isinstance(photo, str) and photo.startswith(("data:image/jpeg;base64,", "data:image/png;base64,")):
            return photo, ev.get("time_ms")
        return None, ev.get("time_ms")
    return None, None


def _coverage(release, asset_id, inspection_id):
    from .assets import coverage
    return coverage(release, asset_id, inspection_id)


def _address(asset):
    """조사위치 from the address parts of the input form (시도 구군 면동 지번 나머지주소)."""
    parts = [asset.get(k) for k in ("addr_sido", "addr_gugun", "addr_dong", "addr_jibun", "addr_rest")]
    return " ".join(str(p).strip() for p in parts if p not in (None, "")) or None


def _header(release, info, asset, runs, cov, manholes, grades):
    first = runs[0]
    up, down = manholes
    total = sum(abs(r["distance_m"]) for r in runs if isinstance(r.get("distance_m"), (int, float)))
    report_id = first.get("report_id") or first.get("inspection_id")
    period = "~".join(v for v in (info.get("period_start"), info.get("period_end")) if v)
    surveyors = ", ".join(dict.fromkeys(r["surveyor"] for r in runs if r.get("surveyor")))
    dates = ", ".join(sorted({r["surveyed_on"] for r in runs if r.get("surveyed_on")}))
    pick = lambda key: asset.get(key) or (_address(asset) if key == "location" else None) or info.get(key)

    def manhole_row(name, node, mh):
        return (f'<tr><th>{name}</th><td colspan="2">{_t(node)}</td><td>{_t(mh.get("manhole_type"))}</td>'
                f'<td>{_t(mh.get("material"))}</td><td>{_m(mh.get("depth_m"), "미측정")}</td>'
                f'<td>{_t(mh.get("invert"))}</td><td>{_t(mh.get("size"))}</td><td>{_t(mh.get("ladder"))}</td></tr>')

    def coord(mh):
        lat, lon = mh.get("lat"), mh.get("lon")
        return f'위도:{_coord(lat) or "미측정"}/경도:{_coord(lon) or "미측정"}'

    unfilmed = []
    for run in runs:
        if run.get("incomplete_reason") or run.get("stop_reason") or run.get("incomplete_note"):
            label = "상류->하류" if run.get("direction") == "forward" else (
                "하류->상류" if run.get("direction") == "reverse" else "방향 미확인")
            unfilmed.append(f'<tr><td>{label}</td><td>{_m(abs(run["distance_m"]) if isinstance(run.get("distance_m"), (int, float)) else None)}</td>'
                            f'<td colspan="2">{_t(run.get("incomplete_reason") or run.get("stop_reason"))}</td>'
                            f'<td colspan="5">{_t(run.get("incomplete_note"))}</td></tr>')
    if not unfilmed:
        unfilmed.append('<tr><td></td><td></td><td colspan="2"></td><td colspan="5"></td></tr>')
    g = lambda key: _grade(grades.get(key))
    return f'''<table class="hdr">
<colgroup><col style="width:11%"><col style="width:12%"><col style="width:11%"><col style="width:11%"><col style="width:11%"><col style="width:11%"><col style="width:11%"><col style="width:11%"><col style="width:11%"></colgroup>
<tr><th>사업명</th><td colspan="5">{_t(info.get("project_name"))}</td><th>보고서번호</th><td colspan="2" class="big">{_t(report_id)}</td></tr>
<tr><th>발주처</th><td colspan="5">{_t(info.get("client"))}</td><th>사업기간</th><td colspan="2">{_t(period)}</td></tr>
<tr><th>처리구역</th><td colspan="2">{_t(pick("treatment_area"))}</td><th>배수구역</th><td colspan="2">{_t(pick("drainage_area"))}</td><th>배수분구</th><td colspan="2">{_t(pick("drainage_subarea"))}</td></tr>
<tr><th>조사위치</th><td colspan="5">{_t(pick("location"))}</td><th>시공자</th><td colspan="2">{_t(first.get("contractor") or info.get("contractor"))}</td></tr>
<tr><th>조사목적</th><td colspan="2">{_t(first.get("purpose") or info.get("purpose"))}</td><th>조사일자</th><td colspan="2">{_t(dates)}</td><th>조사자</th><td colspan="2">{_t(surveyors)}</td></tr>
<tr class="sub"><th>관로번호</th><th>구분</th><th>관종</th><th>규격</th><th>배수방식</th><th>연장</th><th>총주행거리</th><th colspan="2">미주행거리</th></tr>
<tr class="c"><td class="big">{_t(asset.get("id"))}</td><td>{_t(asset.get("facility_class") or "관로")}</td><td>{_t(asset.get("material"))}</td>
<td>{_t(asset.get("diameter_mm") or asset.get("size_text"))}</td><td>{_t(asset.get("sewer_type"))}</td><td>{_m(cov.get("length_m"))}</td>
<td>{_m(total)}</td><td colspan="2">{_m(cov.get("unfilmed_m"), "확인 필요")}</td></tr>
<tr class="sub"><th>맨홀부</th><th colspan="2">맨홀번호</th><th>맨홀종류</th><th>맨홀재질</th><th>맨홀깊이</th><th>맨홀인버트</th><th>맨홀크기</th><th>사다리모양</th></tr>
{manhole_row("상류맨홀", asset.get("upstream_node"), up)}
{manhole_row("하류맨홀", asset.get("downstream_node"), down)}
<tr><th>상류맨홀좌표</th><td colspan="3">{coord(up)}</td><th colspan="2">하류맨홀좌표</th><td colspan="3">{coord(down)}</td></tr>
<tr><th colspan="3">조사지점맨홀구조적상태등급</th><td>{g("manhole_structure")}</td><th colspan="3">조사지점맨홀운영적상태등급</th><td colspan="2">{g("manhole_operation")}</td></tr>
<tr><th colspan="3">하수관로(암거)구조적상태등급</th><td>{g("pipe_structure")}</td><th colspan="3">하수관로(암거)운영적상태등급</th><td colspan="2">{g("pipe_operation")}</td></tr>
<tr class="sub"><th>미주행방향</th><th>발생지점</th><th colspan="2">미주행사유</th><th colspan="5">미주행사유에 대한 설명 / 비고</th></tr>
{"".join(unfilmed)}
</table>'''


def _schematic(items, length, up_name, down_name, height):
    """Vertical pipe: 상류 at top, 하류 at bottom; one marker per photo slot."""
    w, x = 165, 46
    top, bottom = 22, height - 26
    out = [f'<svg class="pipe" width="{w}" height="{height}" viewBox="0 0 {w} {height}">',
           f'<rect x="{x}" y="{top}" width="12" height="{bottom - top}" fill="#f6f1df" stroke="#555"/>',
           f'<text x="4" y="{top - 8}" class="mh">0.00m 상류맨홀: {escape(str(up_name or ""))}</text>',
           f'<text x="4" y="{bottom + 18}" class="mh">{escape(_m(length, "연장 미확인"))} 하류맨홀: {escape(str(down_name or ""))}</text>',
           f'<text x="2" y="{(top + bottom) / 2}" class="total">전체거리:</text>',
           f'<text x="2" y="{(top + bottom) / 2 + 13}" class="total">{escape(_m(length, "미확인"))}</text>']
    for item in items:
        y = item["y"]
        arrow = "▼" if item["direction"] == "forward" else ("▲" if item["direction"] == "reverse" else "●")
        out.append(f'<text x="{x - 1}" y="{y + 4}" class="arrow">{arrow}</text>'
                   f'<line x1="{x + 12}" y1="{y}" x2="{w}" y2="{y}" stroke="#a33" stroke-width=".8"/>'
                   f'<text x="{x + 18}" y="{y - 3}" class="dist">{escape(item["distance_text"])}</text>'
                   + (f'<text x="{x + 18}" y="{y + 10}" class="dist">깊이:{escape(_m(item["depth"]))}</text>'
                      if isinstance(item.get("depth"), (int, float)) else "") +
                   f'<foreignObject x="{w - 22}" y="{y - 8}" width="18" height="18">{item["clock"]}</foreignObject>')
    out.append("</svg>")
    return "".join(out)


def _ordered_items(release, asset, runs, manhole_runs=()):
    items = []
    for run in manhole_runs:
        # 조사지점맨홀: the delivered report prints the start manhole's survey rows at
        # 0.00 m on the pipe schematic, with the manhole depth as "깊이".
        mh = {"id": run["asset_id"], **release["assets"].get(run["asset_id"], {})}
        for oid, obs in sorted(release["observations"].items()):
            if obs.get("run_id") != run["id"]:
                continue
            photo, time_ms = _photo(release, obs)
            depth = obs.get("defect_depth_m", obs.get("distance_m"))
            items.append({
                "observation_id": oid, "run_id": run["id"], "direction": "manhole", "rank": (0, 1),
                "distance": 0, "signed": 0, "position": 0, "position_status": "normalized",
                "caption": _label(release, obs, mh), "time": _hms(time_ms), "time_ms": time_ms, "photo": photo,
                "clock": _clock_svg(obs.get("clock_from"), obs.get("clock_to")),
                "notes": obs.get("notes"), "depth": depth if isinstance(depth, (int, float)) else None,
            })
    for run in runs:
        for oid, obs in sorted(release["observations"].items()):
            if obs.get("run_id") != run["id"]:
                continue
            position, status = _position(release, run, obs)
            d = obs.get("distance_m")
            signed = (-abs(d) if run.get("direction") == "reverse" and d not in (None, 0) else d) \
                if isinstance(d, (int, float)) and not isinstance(d, bool) else None
            photo, time_ms = _photo(release, obs)
            items.append({
                "observation_id": oid, "run_id": run["id"], "direction": run.get("direction"),
                "distance": d, "signed": signed, "position": position, "position_status": status,
                "caption": _label(release, obs, asset), "time": _hms(time_ms), "time_ms": time_ms, "photo": photo,
                "clock": _clock_svg(obs.get("clock_from"), obs.get("clock_to")),
                "notes": obs.get("notes"), "depth": obs.get("defect_depth_m"),
            })
    # Forward runs read top-down from the upstream node, reverse runs after them; the field
    # program sorts the same way once direction and distance are entered.
    # Same distance: pipe rows before the start-manhole rows, then by video time.
    rank = {"forward": 0, "manhole": 0, "reverse": 1}
    # Reverse rows read on the same top-down axis: farthest from the downstream manhole
    # first, 조사시작(역주행) at 0.00 m last (delivered report, page 3).
    def along(i):
        if not isinstance(i["distance"], (int, float)):
            return math.inf
        return -abs(i["distance"]) if i["direction"] == "reverse" else abs(i["distance"])

    items.sort(key=lambda i: (rank.get(i["direction"], 2), along(i),
                              i["direction"] == "manhole",
                              i["time_ms"] if isinstance(i.get("time_ms"), (int, float)) else math.inf,
                              i["observation_id"]))
    for item in items:
        item["distance_text"] = _m(item["signed"], "거리 미상")
    return items


def _grades(release, asset, up, inspection_id):
    grades = {"pipe_structure": asset.get("structure_grade"), "pipe_operation": asset.get("operation_grade"),
              "manhole_structure": up.get("structure_grade"), "manhole_operation": up.get("operation_grade")}
    from .exports import _scoring
    for section in _scoring(release)["sections"]:
        if section["asset_id"] == asset.get("id") and section["inspection_id"] == inspection_id:
            grades["pipe_structure"] = section["structure_grade"]
            grades["pipe_operation"] = section["operation_grade"]
    return grades


CSS = """
@page{size:A4;margin:10mm}
*{box-sizing:border-box}
body{font-family:"Malgun Gothic","Apple SD Gothic Neo","Noto Sans KR",sans-serif;margin:0;color:#111;background:#ddd}
.page{width:190mm;min-height:277mm;margin:8mm auto;background:#fff;padding:6mm;page-break-after:always;position:relative}
h1{text-align:center;font-size:22pt;letter-spacing:.35em;font-weight:500;margin:2mm 0 4mm}
table.hdr{width:100%;border-collapse:collapse;font-size:7.4pt;table-layout:fixed}
.hdr th,.hdr td{border:1px solid #333;padding:1px 3px;height:4.6mm;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.hdr th{background:#e6e6e6;font-weight:500;text-align:center}
.hdr tr.sub th{background:#f2f2f2}
.hdr tr.c td{text-align:center}
.hdr td.big{font-size:10pt}
.body{display:flex;margin-top:3mm;gap:2mm}
svg.pipe text{font-family:inherit}
svg.pipe .mh{font-size:9px;fill:#1a7f5a}
svg.pipe .total{font-size:8px;fill:#235}
svg.pipe .dist{font-size:9px;fill:#1747b5}
svg.pipe .arrow{font-size:10px;fill:#3b78d8}
.photos{display:grid;grid-template-columns:1fr 1fr;grid-auto-rows:29mm;gap:1.5mm 3mm;flex:1;padding-top:5.3mm}
.ph{display:flex;flex-direction:column;align-items:center}
.ph img,.ph .none{width:100%;height:24.5mm;object-fit:cover;border:1px solid #888;background:#f3f3f3}
.ph .none{display:flex;align-items:center;justify-content:center;color:#777;font-size:8pt;text-align:center}
.ph .cap{font-size:7.6pt;color:#163a8a;margin-top:1mm;white-space:nowrap}
.foot{margin-top:2mm;font-size:6.5pt;color:#666;display:flex;justify-content:space-between}
@media print{body{background:#fff}.page{margin:0;width:auto;min-height:auto;height:277mm}}
"""


MANHOLE_TITLE = "맨홀 현황 조사 보고서"


def _manhole_pages(release, release_id, info, asset, inspection_id, runs, stamp=None):
    """Vertical manhole survey: same sheet family, depth from the cover instead of travel distance."""
    runs.sort(key=lambda r: r["id"])
    dates = ", ".join(sorted({r["surveyed_on"] for r in runs if r.get("surveyed_on")}))
    surveyors = ", ".join(dict.fromkeys(r["surveyor"] for r in runs if r.get("surveyor")))
    depth = asset.get("depth_m")
    deepest = max((abs(r["distance_m"]) for r in runs if isinstance(r.get("distance_m"), (int, float))), default=None)
    g = lambda key: _grade(asset.get(key))
    stop = "; ".join(_t(r.get("incomplete_reason") or r.get("stop_reason")) for r in runs
                     if r.get("incomplete_reason") or r.get("stop_reason"))
    header = f'''<table class="hdr">
<colgroup><col style="width:12%"><col style="width:13%"><col style="width:12%"><col style="width:13%"><col style="width:12%"><col style="width:13%"><col style="width:12%"><col style="width:13%"></colgroup>
<tr><th>사업명</th><td colspan="5">{_t(info.get("project_name"))}</td><th>맨홀번호</th><td class="big">{_t(asset.get("id"))}</td></tr>
<tr><th>발주처</th><td colspan="3">{_t(info.get("client"))}</td><th>조사일자</th><td>{_t(dates)}</td><th>조사자</th><td>{_t(surveyors)}</td></tr>
<tr><th>조사위치</th><td colspan="7">{_t(asset.get("location") or info.get("location"))}</td></tr>
<tr class="sub"><th>맨홀종류</th><th>맨홀재질</th><th>맨홀깊이</th><th>최종조사깊이</th><th>인버트</th><th>크기</th><th>사다리모양</th><th>좌표</th></tr>
<tr class="c"><td>{_t(asset.get("manhole_type"))}</td><td>{_t(asset.get("material"))}</td><td>{_m(depth, "미측정")}</td>
<td>{_m(deepest, "미기록")}</td><td>{_t(asset.get("invert"))}</td><td>{_t(asset.get("size"))}</td><td>{_t(asset.get("ladder"))}</td>
<td>{_coord(asset.get("lat")) or "미측정"}/{_coord(asset.get("lon")) or "미측정"}</td></tr>
<tr><th colspan="2">맨홀 구조적 상태등급</th><td colspan="2">{g("structure_grade")}</td><th colspan="2">맨홀 운영적 상태등급</th><td colspan="2">{g("operation_grade")}</td></tr>
<tr><th colspan="2">조사중단 사유</th><td colspan="6">{stop}</td></tr>
</table>'''
    items = _ordered_items(release, asset, runs)
    for item in items:
        item["distance_text"] = "깊이 " + _m(item["distance"], "미상")
    chunks = [items[i:i + PHOTOS_PER_PAGE] for i in range(0, len(items), PHOTOS_PER_PAGE)] or [[]]
    pages = []
    for number, chunk in enumerate(chunks, start=1):
        row_h, top = 115, 20
        height = top + 5 * row_h + 34
        for index, item in enumerate(chunk):
            item["y"] = top + (index // 2) * row_h + (index % 2) * 34 + 38
        cells = "".join(
            f'<div class="ph" data-observation="{escape(i["observation_id"])}">'
            + (f'<img src="{i["photo"]}" alt="">' if i["photo"] else
               f'<div class="none">사진 미첨부<br>{escape(i["time"] or "영상 시각 없음")}</div>')
            + f'<div class="cap">{escape(i["caption"].replace("(관로)", "(맨홀)"))}'
            + (f' [{i["time"]}]' if i["time"] else "") + "</div></div>" for i in chunk)
        svg = _schematic(chunk, depth, "뚜껑", "바닥", height=height).replace("상류맨홀: ", "지표·").replace("하류맨홀: ", "").replace("전체거리:", "전체깊이:")
        pages.append(
            f'<section class="page"><h1>{MANHOLE_TITLE}</h1>{header}<div class="body">{svg}'
            f'<div class="photos">{cells}</div></div>'
            f'<div class="foot"><span>{stamp or _stamp(release, release_id)}</span><span>{escape(asset["id"])} · {number}/{len(chunks)}</span></div>'
            f'</section>')
    return pages


def _stamp(release, release_id):
    return (f'{escape(release_id)} · 승인 {escape(str(release.get("approved_by")))} '
            f'{escape(str(release.get("approved_at")))}')


def _pages(release, release_id, only=None, stamp=None):
    """Report pages for every pipe/manhole section, or only those of ``only`` = (asset_id, inspection_id)."""
    info = release.get("project_info") or {}
    stamp = stamp or _stamp(release, release_id)
    by_section = defaultdict(list)
    for rid, run in sorted(release["runs"].items()):
        by_section[(run["asset_id"], run.get("inspection_id") or rid)].append(run)
    attached = {}
    for (asset_id, inspection_id), runs in by_section.items():
        asset = release["assets"].get(asset_id, {})
        up = asset.get("upstream_node")
        if asset.get("kind") != "manhole" and up and (up, inspection_id) in by_section \
                and release["assets"].get(up, {}).get("kind") == "manhole":
            attached.setdefault((up, inspection_id), (asset_id, inspection_id))
    pages = []
    for (asset_id, inspection_id), runs in sorted(by_section.items()):
        if only is not None and (asset_id, inspection_id) != only:
            continue
        asset = {"id": asset_id, **release["assets"].get(asset_id, {})}
        if asset.get("kind") == "manhole":
            if (asset_id, inspection_id) not in attached:
                pages.extend(_manhole_pages(release, release_id, info, asset, inspection_id, runs, stamp))
            continue
        runs.sort(key=lambda r: ({"forward": 0, "reverse": 1}.get(r.get("direction"), 2), r["id"]))
        nodes = [asset.get("upstream_node"), asset.get("downstream_node")]
        manholes = [release["assets"].get(n, {}) if n else {} for n in nodes]
        cov = _coverage(release, asset_id, inspection_id)
        header = _header(release, info, asset, runs, cov, manholes, _grades(release, asset, manholes[0], inspection_id))
        mh_runs = by_section.get((nodes[0], inspection_id), []) \
            if attached.get((nodes[0], inspection_id)) == (asset_id, inspection_id) else []
        items = _ordered_items(release, asset, runs, sorted(mh_runs, key=lambda r: r["id"]))
        chunks = [items[i:i + PHOTOS_PER_PAGE] for i in range(0, len(items), PHOTOS_PER_PAGE)] or [[]]
        for number, chunk in enumerate(chunks, start=1):
            row_h, top = 115, 20  # px (96 dpi); five photo rows of ~30.5 mm
            height = top + 5 * row_h + 34
            for index, item in enumerate(chunk):
                item["y"] = top + (index // 2) * row_h + (index % 2) * 34 + 38
            cells = []
            for item in chunk:
                img = (f'<img src="{item["photo"]}" alt="">' if item["photo"] else
                       f'<div class="none">사진 미첨부<br>{escape(item["time"] or "영상 시각 없음")}</div>')
                cap = escape(item["caption"]) + (f' [{item["time"]}]' if item["time"] else "")
                cells.append(f'<div class="ph" data-observation="{escape(item["observation_id"])}">{img}'
                             f'<div class="cap">{cap}</div></div>')
            pages.append(
                f'<section class="page"><h1>{TITLE}</h1>{header}<div class="body">'
                f'{_schematic(chunk, cov.get("length_m"), *nodes, height=height)}'
                f'<div class="photos">{"".join(cells)}</div></div>'
                f'<div class="foot"><span>{stamp}</span><span>{escape(asset_id)} · {number}/{len(chunks)}</span></div>'
                f'</section>')
    return pages


def _document(title, pages):
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            f'<title>{TITLE} · {escape(title)}</title><style>{CSS}</style></head><body>'
            + "".join(pages) + "</body></html>").encode()


def render_release(state, release_id):
    """Return the whole report (all pipes and inspections in the release) as HTML bytes."""
    release = _approved(state, release_id)
    pages = _pages(release, release_id)
    if not pages:
        raise ValueError("보고서로 출력할 관로·맨홀 조사가 없습니다.")
    return _document(release_id, pages)


def render_section_draft(state, asset_id, inspection_id=None, revision=None):
    """One 구간(관로·조사 회차)의 보고서 초안 from the current, not yet reviewed state.

    The footer says it is a draft; delivery still goes through an approved release.
    """
    from .review import _content
    if asset_id not in state.get("assets", {}):
        raise ValueError("등록되지 않은 시설입니다.")
    inspections = sorted({r.get("inspection_id") or rid for rid, r in state.get("runs", {}).items()
                          if r.get("asset_id") == asset_id})
    if inspection_id is None:
        if not inspections:
            raise ValueError("이 구간에 등록된 주행이 없습니다.")
        inspection_id = inspections[-1]
    if inspection_id not in inspections:
        raise ValueError("이 구간의 조사 회차가 아닙니다.")
    release = _content(state)
    stamp = "초안 · 검수 전" + (f" · r{int(revision)}" if isinstance(revision, int) else "")
    pages = _pages(release, "초안", only=(asset_id, inspection_id), stamp=stamp)
    if not pages:
        raise ValueError("보고서로 출력할 조사가 없습니다.")
    return _document(f"{asset_id} · {inspection_id} 초안", pages)


def to_pdf(html_path, pdf_path, browser=None):
    """Print the HTML report to PDF with a local Chrome/Chromium/Edge (headless)."""
    import shutil
    import subprocess
    from pathlib import Path

    candidates = [browser] if browser else ["google-chrome", "chromium", "chromium-browser", "msedge",
                                            "microsoft-edge", "chrome"]
    exe = next((shutil.which(c) for c in candidates if c and shutil.which(c)), None)
    if not exe:
        raise RuntimeError("PDF 변환에 필요한 Chrome/Chromium/Edge를 찾지 못했습니다. HTML을 브라우저에서 인쇄하세요.")
    pdf_path = Path(pdf_path).resolve()
    command = [exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
               f"--print-to-pdf={pdf_path}", Path(html_path).resolve().as_uri()]
    import os
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        command.insert(1, "--no-sandbox")  # Chrome refuses to start sandboxed as root (containers, CI)
    subprocess.run(command, check=True, capture_output=True, timeout=180)
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise RuntimeError("PDF 파일이 생성되지 않았습니다.")
    return pdf_path


def main(argv=None):
    import argparse
    import os
    from pathlib import Path

    parser = argparse.ArgumentParser(description="승인 판본으로 하수관로 현황 조사 보고서를 출력합니다.")
    parser.add_argument("project")
    parser.add_argument("release")
    parser.add_argument("--db", default=os.environ.get("INFRAAI_DATABASE_URL")
                        or str(Path.home() / ".local/share/infraai/review.sqlite3"))
    parser.add_argument("--out", default="survey-report.html")
    parser.add_argument("--pdf", help="PDF 경로. 로컬 Chrome/Edge로 인쇄합니다.")
    args = parser.parse_args(argv)
    from .pgstore import open_store
    store = open_store(args.db)
    try:
        html = render_release(store.get(args.project)["state"], args.release)
    finally:
        store.close()
    out = Path(args.out)
    out.write_bytes(html)
    print(out)
    if args.pdf:
        print(to_pdf(out, args.pdf))


if __name__ == "__main__":
    main()
