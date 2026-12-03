"""Produce deterministic exports of reviewed project revisions for offline inspection."""
import base64
import binascii
import csv
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import hashlib
from html import escape
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .xlsx import workbook


OUTPUT_PROFILE = "infraai-public-review/1"
SCORE_PROFILES = {
    "manual_202601": "2026.1 정부 매뉴얼 표 6.5",
    "hoengseong_kcs2017": "횡성 공고 KCS 61 20 40:2017 표 8.3-2",
}
DEMO_VIDEO = Path(__file__).parent / "static" / "demo-video.webm"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _approved(state, release_id):
    release = state["releases"][release_id]
    if release.get("id") != release_id or release.get("status") not in {"approved", "conditional"}:
        raise ValueError("승인된 납품 판본이 필요합니다.")
    if release.get("project_id", state["project_id"]) != state["project_id"]:
        raise ValueError("현재 사업과 다른 납품 판본입니다.")
    if not release.get("approved_by") or not release.get("approved_at"):
        raise ValueError("승인자와 승인 시각이 누락됐습니다.")
    for field in ("observations", "runs", "assets"):
        if not isinstance(release.get(field), dict):
            raise ValueError(f"승인 당시의 {field} 기록이 누락됐습니다.")
    return release


def _scoring(release):
    profile = release.get("scoring_profile")
    cells = release.get("scored_units", [])
    if profile is not None and (not isinstance(profile, str) or profile not in SCORE_PROFILES):
        raise ValueError("공개 등급 판본을 확인하세요.")
    if not isinstance(cells, list):
        raise ValueError("본별 등급은 행 목록이어야 합니다.")
    if not cells:
        return {"status": "unscored", "profile": profile, "unit_count": 0, "units": [], "sections": []}
    if profile not in SCORE_PROFILES:
        raise ValueError("검수된 본별 등급에 적용한 공개 기준판을 지정해야 합니다.")
    units, sections, seen = [], defaultdict(list), set()
    runs = release["runs"]
    surveys = {(r["asset_id"], r.get("inspection_id") or rid) for rid, r in runs.items()}
    for row in cells:
        if not isinstance(row, dict):
            raise ValueError("본별 등급은 각 본을 나타내는 행이어야 합니다.")
        asset_id, survey, unit = (row.get(k) for k in ("asset_id", "inspection_id", "unit_id"))
        key = (asset_id, survey, unit)
        if not all(isinstance(v, str) and v for v in key) or key in seen or (asset_id, survey) not in surveys:
            raise ValueError("본별 등급의 자산·조사·본 연결이 없거나 중복됩니다.")
        seen.add(key)
        if any(type(row.get(name)) is not int or not 1 <= row[name] <= 5
               for name in ("structure_grade", "operation_grade")):
            raise ValueError("검산에는 검수자가 확인한 구조·운영 등급(각 1~5)이 필요합니다.")
        refs = row.get("observation_ids")
        locator = row.get("source_locator")
        if (not isinstance(refs, list) or not all(isinstance(oid, str) and oid for oid in refs)
                or len(refs) != len(set(refs)) or not isinstance(locator, str) or not locator.strip()):
            raise ValueError("본별 등급의 출처 위치와 관측 참조 목록을 명시하세요.")
        for oid in refs:
            obs = release["observations"].get(oid)
            run = runs.get(obs["run_id"]) if obs else None
            if not run or run["asset_id"] != asset_id or (run.get("inspection_id") or obs["run_id"]) != survey:
                raise ValueError("본별 등급과 관측의 조사 구간이 다릅니다.")
        unit_row = {**dict(zip(("asset_id", "inspection_id", "unit_id"), key)),
                    "structure_grade": row["structure_grade"], "operation_grade": row["operation_grade"],
                    "source_locator": locator, "observation_ids": refs}
        units.append(unit_row)
        sections[(asset_id, survey)].append(unit_row)
    averages = []
    for (asset_id, survey), group in sorted(sections.items()):
        section = {"asset_id": asset_id, "inspection_id": survey,
                   "unit_ids": [r["unit_id"] for r in group], "unit_count": len(group)}
        for name in ("structure_grade", "operation_grade"):
            total = sum(r[name] for r in group)
            average = Decimal(total) / len(group)
            section[name] = str(average.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            section[name + "_sum"] = total
        averages.append(section)
    return {"status": "reviewed_unit_means", "profile": profile, "unit_count": len(units),
            "method": "mean of supplied reviewed unit grades; round half up to 0.01; scope is supplied units",
            "units": units, "sections": averages}


def validate_scoring_input(release):
    """Reject inconsistent manual unit grades before a submission is frozen."""
    _scoring(release)


def _ordered(groups):
    return [groups[k] for k in sorted(groups)]


DIRECTION_LABELS = {"forward": "정주행", "reverse": "역주행"}
POSITION_STATUS_LABELS = {
    "normalized": "확정",
    "direction_unknown": "주행방향 미확인",
    "origin_unknown": "거리계 영점 미확인",
    "length_unknown": "기준 연장 미확인",
    "distance_missing": "거리 없음",
    "out_of_range": "연장 범위 밖·부호 확인 필요",
}


def _position(release, run, obs):
    """Place an observation on the pipe's upstream→downstream axis.

    Field programs sort 정·역주행 rows by entering the run direction and the counter
    distance. We follow the same rule used for coverage: a forward run measures from
    the start node, a reverse run from the far node, using the length recorded with the
    run. Anything not provable from the frozen release stays unresolved rather than
    being guessed, and the raw counter distance is always kept alongside.
    """
    direction = run.get("direction")
    if direction not in DIRECTION_LABELS:
        return None, "direction_unknown"
    if not run.get("origin_known"):
        return None, "origin_unknown"
    asset = release["assets"].get(run["asset_id"], {})
    fallback = asset.get("depth_m") if asset.get("kind") == "manhole" else asset.get("length_m")
    length = run.get("reference_length_m", fallback)
    distance = obs.get("distance_m")
    if type(distance) not in (int, float):
        return None, "distance_missing"
    if type(length) not in (int, float) or length <= 0:
        return None, "length_unknown"
    if not 0 <= distance <= length:
        return None, "out_of_range"
    return (round(length - distance, 3) if direction == "reverse" else distance), "normalized"


def _sort_key(row):
    """Stable report order: pipe, survey, resolved position, then unresolved rows."""
    resolved = row["position_m"] is not None
    return (row["asset_id"], row["inspection_id"], not resolved, row["position_m"] if resolved else 0,
            row["status_record"], row["observation_id"])


def _project(state, release_id):
    from .assets import coverage

    r = _approved(state, release_id)
    confirmed = set(r.get("confirmed_groups", []))
    observations, groups, assets, reports, units = [], {}, {}, {}, {}
    code_counts = defaultdict(list)
    for asset_id, asset in r["assets"].items():
        assets[asset_id] = {"asset_id": asset_id, "kind": asset.get("kind"), "run_ids": [],
                            "observation_ids": [], "physical_group_keys": set()}
        for name in ("material", "shape", "length_m", "diameter_mm", "width_mm", "height_mm", "depth_m",
                     "installed_on", "completed_on"):
            assets[asset_id][name] = asset.get(name)
    for rid, run in sorted(r["runs"].items()):
        aid = run["asset_id"]
        if aid not in assets:
            raise ValueError("승인본 주행의 상위 자산이 누락됐습니다.")
        survey = run.get("inspection_id") or rid
        report = run.get("report_id") or survey
        bucket = reports.setdefault((aid, survey, report), {"asset_id": aid, "inspection_id": survey,
                                    "report_id": report, "run_ids": [], "observation_ids": [], "physical_group_keys": set()})
        bucket["run_ids"].append(rid)
        assets[aid]["run_ids"].append(rid)
    for oid, obs in sorted(r["observations"].items()):
        rid = obs.get("run_id")
        if rid not in r["runs"]:
            raise ValueError("관측이 참조하는 승인 주행이 누락됐습니다.")
        run = r["runs"][rid]
        aid, survey = run["asset_id"], run.get("inspection_id") or rid
        report = run.get("report_id") or survey
        gid = obs.get("group_id")
        is_status = obs.get("category") in ("status", "상태")
        group_key = None
        if not is_status:
            # The group namespace is distinct from standalone observation IDs.
            grouped = bool(gid and gid in confirmed)
            group_key = _json([aid, survey, "confirmed" if grouped else "single", gid if grouped else oid])
            group = groups.setdefault(group_key, {"group_key": group_key, "asset_id": aid,
                                      "inspection_id": survey, "group_id": gid if grouped else None,
                                      "observation_ids": [], "codes": []})
            group["observation_ids"].append(oid)
            if obs.get("code") not in group["codes"]:
                group["codes"].append(obs.get("code"))
        buckets = [assets[aid], reports[(aid, survey, report)]]
        unit_ids = set(obs.get("unit_ids", []))
        if obs.get("unit_id") is not None:
            unit_ids.add(str(obs["unit_id"]))
        for unit_id in sorted(unit_ids):
            buckets.append(units.setdefault((aid, survey, unit_id), {"asset_id": aid, "inspection_id": survey,
                           "unit_id": unit_id, "observation_ids": [], "physical_group_keys": set()}))
        for bucket in buckets:
            bucket["observation_ids"].append(oid)
            if group_key:
                bucket["physical_group_keys"].add(group_key)
        row = {k: obs.get(k) for k in ("revision", "actor", "code", "category", "grade", "distance_m",
                                        "clock_from", "clock_to", "group_id", "series_role", "unit_id", "notes",
                                        "rule_version", "raw_distance", "mapping_status", "candidate_id")}
        position, position_status = _position(r, run, obs)
        row.update(observation_id=oid, run_id=rid, asset_id=aid, inspection_id=survey, report_id=report,
                   physical_group_key=group_key, status_record=is_status, unit_ids=sorted(unit_ids),
                   direction=run.get("direction") or "unknown", position_m=position,
                   position_status=position_status)
        observations.append(row)
        code_counts[(report, aid, survey, str(obs.get("rule_version") or ""), str(obs["code"]),
                     str(obs.get("grade") if obs.get("grade") is not None else ""))].append(oid)
    observations.sort(key=_sort_key)
    for bucket in list(assets.values()) + list(reports.values()) + list(units.values()):
        bucket["observation_count"] = len(bucket["observation_ids"])
        bucket["physical_group_keys"] = sorted(bucket["physical_group_keys"])
        bucket["physical_defect_count"] = len(bucket["physical_group_keys"])
    survey_keys = sorted({(aid, survey) for aid, survey, _ in reports})
    sections = [{"asset_id": aid, **coverage(r, aid, survey)} for aid, survey in survey_keys]
    codes = [{"report_id": keys[0], "asset_id": keys[1], "inspection_id": keys[2], "rule_version": keys[3],
              "code": keys[4], "grade": keys[5], "observation_ids": ids, "observation_count": len(ids)}
             for keys, ids in sorted(code_counts.items())]
    summary = {k: r.get(k) for k in ("status", "submitted_by", "approved_by", "approved_at", "reason")}
    summary.update(sections=sections, by_code=codes, release_revision=r.get("revision"), review_gap_count=len(r.get("review_gaps", [])), project_id=state["project_id"], release_id=release_id, profile_version=OUTPUT_PROFILE,
                   snapshot_sha256=_sha(_json(r).encode()), observation_count=len(observations),
                   physical_defect_count=len(groups), status_observation_count=sum(o["status_record"] for o in observations),
                   unresolved_position_count=sum(o["position_status"] != "normalized" for o in observations),
                   unconfirmed_group_observation_count=sum(bool(o["group_id"] and o["group_id"] not in confirmed)
                                                          for o in observations if not o["status_record"]),
                   assets=_ordered(assets), reports=_ordered(reports), units=_ordered(units), scoring=_scoring(r))
    return r, summary, observations, _ordered(groups)


def summarize_release(state, release_id):
    return _project(state, release_id)[1]


def _add_image(files, data_url):
    header, separator, encoded = data_url.partition(",")
    image_types = {"data:image/jpeg;base64": ("jpg", b"\xff\xd8\xff"),
                   "data:image/png;base64": ("png", b"\x89PNG\r\n\x1a\n")}
    if not separator or header not in image_types or len(encoded) > ((400 * 1024 + 2) // 3) * 4:
        raise ValueError("허가된 캡처 사진의 형식 또는 크기를 확인하세요.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("캡처 이미지의 인코딩이 올바르지 않습니다.") from error
    ext, magic = image_types[header]
    if not raw.startswith(magic) or len(raw) > 400 * 1024:
        raise ValueError("캡처 이미지 바이트와 형식이 일치하지 않습니다.")
    name = "media/" + _sha(raw) + "." + ext
    files[name] = raw
    return name


def _evidence(r, files):
    records = []
    demo_bytes = None
    for oid, obs in sorted(r["observations"].items()):
        rid = obs["run_id"]
        run = r["runs"][rid]
        media_items = run.get("media", [])
        media_by_id = {m["id"]: m for m in media_items}
        if len(media_items) != len(media_by_id):
            raise ValueError("한 주행 안에서 매체 ID가 중복됩니다.")
        for index, ev in enumerate(obs.get("evidence", []), start=1):
            media = media_by_id.get(ev.get("media_id"))
            time_ms = ev.get("time_ms")
            if not media or type(time_ms) is not int or time_ms < 0:
                raise ValueError("근거 매체·시각이 승인 주행에 연결되지 않습니다.")
            if media.get("duration_ms") is not None and time_ms > media["duration_ms"]:
                raise ValueError("근거 시각이 승인 매체의 재생 시간을 초과합니다.")
            record = {"observation_id": oid, "evidence_number": index, "run_id": rid,
                      "media_id": None, "time_ms": None, "frame": None, "photo_path": None,
                      "video_path": None, "availability": "withheld"}
            if ev.get("export_allowed") is True and media.get("export_allowed") is not False:
                record.update(media_id=media["id"], time_ms=time_ms, frame=ev.get("frame"),
                              availability="external_reference")
                if ev.get("photo_data_url"):
                    record["photo_path"] = _add_image(files, ev["photo_data_url"])
                if (media.get("demo") is True and media.get("export_allowed") is True
                        and media.get("rights") == "synthetic-public-demo" and media.get("filename") == "demo-video.webm"):
                    if demo_bytes is None:
                        demo_bytes = DEMO_VIDEO.read_bytes()
                    if media.get("sha256") != _sha(demo_bytes):
                        raise ValueError("승인본의 합성 영상 해시가 배포본과 불일치합니다.")
                    files["media/demo-video.webm"] = demo_bytes
                    record.update(availability="bundled_synthetic", video_path="media/demo-video.webm")
            records.append(record)
    return records


def _csv(rows, fields):
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        values = {}
        for key in fields:
            value = row.get(key)
            if isinstance(value, (dict, list)):
                value = _json(value)
            # Keep raw source values in JSON; prevent spreadsheet formula execution in CSV.
            if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@"))
                                           or value.startswith(("\t", "\r", "\n"))):
                value = "'" + value
            values[key] = value
        writer.writerow(values)
    return out.getvalue().encode("utf-8-sig")


def _display(value):
    return "—" if value is None else escape(str(value))


def _report(summary, rows, evidence):
    """Render local links only to the files produced by this export."""
    by_obs = defaultdict(list)
    for ref in evidence:
        if ref["availability"] == "withheld":
            text = "반출 제한"
        else:
            time = ref["time_ms"] / 1000
            if ref["video_path"]:
                text = f'<a href="{ref["video_path"]}#t={time:.3f}">영상 {time:.3f}초</a>'
            else:
                text = f'외부 원본 {_display(ref["media_id"])} · {time:.3f}초'
            if ref["photo_path"]:
                text += f' · <a href="{ref["photo_path"]}">캡처</a>'
        by_obs[ref["observation_id"]].append(text)
    body = []
    for row in rows:
        values = (row["report_id"], row["asset_id"], DIRECTION_LABELS.get(row["direction"], "미확인"),
                  row["run_id"], row["observation_id"], row["code"], row["grade"], row["distance_m"],
                  row["position_m"] if row["position_m"] is not None
                  else POSITION_STATUS_LABELS[row["position_status"]], row["notes"])
        cells = "".join(f"<td>{_display(v)}</td>" for v in values)
        body.append("<tr>" + cells + "<td>" + "<br>".join(by_obs[row["observation_id"]]) + "</td></tr>")
    title = f'승인 판독 보고서 · {_display(summary["release_id"])}'
    status = "승인" if summary["status"] == "approved" else "조건부 승인"
    head = "".join(f"<th>{label}</th>" for label in
                   ("보고서", "시설", "방향", "주행", "관측", "코드", "등급", "주행거리(m)", "상류기준 위치(m)", "비고", "증거"))
    return (f'<!doctype html><html lang="ko"><meta charset="utf-8"><title>{title}</title>'
            '<style>body{font:16px/1.45 system-ui;margin:3vw;color:#163638}table{border-collapse:collapse}'
            'th,td{border:1px solid #adc6c3;padding:.45em;text-align:left}th{background:#edf5f2}a{color:#145a65}'
            '@media print{body{margin:0;font-size:10pt}table{width:100%}tr{break-inside:avoid}'
            'thead{display:table-header-group}a{color:inherit;text-decoration:none}}</style>'
            f'<h1>{title}</h1><p>{status} · 검수자 {_display(summary["approved_by"])} · '
            f'{_display(summary["approved_at"])}<br>사유 {_display(summary["reason"])}</p>'
            f'<p>관측 {summary["observation_count"]}행 · 물리 결함 {summary["physical_defect_count"]}개소 · '
            f'상태 기록 {summary["status_observation_count"]}행 · 위치 미확정 {summary["unresolved_position_count"]}행</p>'
            '<p>행은 관로·조사별로 상류 기준 위치 순서입니다. 역주행 거리는 주행 당시 기준 연장에서 뺀 값이며, '
            '원래 주행거리는 그대로 함께 표시합니다. 위치를 확정할 수 없는 행은 사유와 함께 끝에 둡니다.</p>'
            f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'
            '<p><a href="summary.json">조사·본별 집계와 산출 근거</a> · '
            '<a href="manifest.json">파일 해시 목록</a></p></html>').encode()


REHAB_MIN_GRADE = 4  # 2026.1 매뉴얼 상태등급 4·5를 보수 검토 후보로 본다. 발주처 기준으로 조정.


def _rehab_rows(summary, observations):
    """보수 대상 선별 초안: reviewed unit grades only, never model scores.

    The method column stays blank on purpose; excavation vs trenchless is an engineer's
    call that depends on depth, traffic and the client's unit-price book.
    """
    codes = {o["observation_id"]: str(o["code"]) for o in observations}
    rows, per = [], defaultdict(lambda: [0, 0, 0])
    for u in summary["scoring"]["units"]:
        worst = max(u["structure_grade"], u["operation_grade"])
        key = (u["asset_id"], u["inspection_id"])
        per[key][0] += 1
        if worst < REHAB_MIN_GRADE:
            continue
        per[key][1] += 1
        per[key][2] += worst >= 5
        rows.append([u["asset_id"], u["inspection_id"], u["unit_id"], u["structure_grade"], u["operation_grade"],
                     "긴급보수 검토" if worst >= 5 else "보수 검토",
                     ", ".join(dict.fromkeys(codes.get(o, o) for o in u["observation_ids"])),
                     ", ".join(u["observation_ids"]), ""])
    pipes = [[a, i, n, t, round(100 * t / n, 1) if n else 0, e] for (a, i), (n, t, e) in sorted(per.items())]
    return rows, pipes


def _overall_rows(summary, per_pipe):
    """사업 총괄: pipe count, lengths and the distribution of each pipe's worst reviewed grade."""
    num = lambda v: v if isinstance(v, (int, float)) else 0
    kinds = {a["asset_id"]: a.get("kind") for a in summary["assets"]}
    manholes = [r for r in per_pipe if kinds.get(r[0]) == "manhole"]
    per_pipe = [r for r in per_pipe if kinds.get(r[0]) != "manhole"]
    rows = [["조사 관로 수", len(per_pipe)], ["조사 맨홀 수", len(manholes)],
            ["관 연장 합계(m)", round(sum(num(r[2]) for r in per_pipe), 2)],
            ["총주행거리 합계(m)", round(sum(num(r[3]) for r in per_pipe), 2)],
            ["미주행거리 합계(m)", round(sum(num(r[4]) for r in per_pipe), 2)],
            ["미완주 관로 수", sum(r[5] != "완주" for r in per_pipe)],
            ["물리 결함 개소", summary["physical_defect_count"]]]
    worst = {}
    for u in summary["scoring"]["units"]:
        if kinds.get(u["asset_id"]) == "manhole":
            continue
        key = (u["asset_id"], u["inspection_id"])
        worst[key] = max(worst.get(key, 0), u["structure_grade"], u["operation_grade"])
    for grade in range(1, 6):
        rows.append([f"최고 본 등급 {grade}등급 관로 수", sum(v == grade for v in worst.values())])
    rows.append(["등급 미산정 관로 수", sum((r[0], r[1]) not in worst for r in per_pipe)])
    return rows


def _pipe_properties(summary, observations):
    worst, defects = {}, defaultdict(set)
    for u in summary["scoring"]["units"]:
        w = worst.setdefault(u["asset_id"], [0, 0])
        w[0], w[1] = max(w[0], u["structure_grade"]), max(w[1], u["operation_grade"])
    for o in observations:
        if not o["status_record"]:
            defects[o["asset_id"]].add(o["physical_group_key"])
    ids = set(worst) | set(defects)
    return {a: {"worst_structure_grade": worst.get(a, [None, None])[0] or None,
                "worst_operation_grade": worst.get(a, [None, None])[1] or None,
                "physical_defect_count": len(defects[a])} for a in ids}


def _anomaly_workbook(summary, observations, evidence):
    """Excel 이상항목 집계표: the spreadsheet half of the usual delivery pair."""
    defects = [o for o in observations if not o["status_record"]]
    by_code = defaultdict(lambda: {"rows": 0, "groups": set(), "assets": set()})
    for o in defects:
        key = (o["report_id"], o["asset_id"], o["inspection_id"], str(o["code"]),
               "" if o["grade"] is None else str(o["grade"]))
        by_code[key]["rows"] += 1
        by_code[key]["groups"].add(o["physical_group_key"])
        by_code[key]["assets"].add(o["asset_id"])
    tally = [[*k[:4], int(k[4]) if k[4].isdigit() else k[4], v["rows"], len(v["groups"])]
             for k, v in sorted(by_code.items())]
    times = defaultdict(list)
    for ref in evidence:
        if ref["availability"] != "withheld":
            times[ref["observation_id"]].append(f'{ref["media_id"]}@{ref["time_ms"] / 1000:.3f}s'
                                                + (f' ({ref["photo_path"]})' if ref["photo_path"] else ""))
    detail = [[o["report_id"], o["asset_id"], o["inspection_id"], DIRECTION_LABELS.get(o["direction"], "미확인"),
               o["run_id"], o["observation_id"], o["code"], o["grade"], o["category"],
               o["raw_distance"], o["distance_m"], o["position_m"], POSITION_STATUS_LABELS[o["position_status"]],
               o["clock_from"], o["clock_to"], o["group_id"], o["notes"], " · ".join(times[o["observation_id"]])]
              for o in observations]
    sections = [[s["asset_id"], s["inspection_id"], s["length_m"], s["travel_m"], s["filmed_m"], s["readable_m"],
                 s["unfilmed_m"], s["unreadable_m"], s["overlap_m"],
                 {True: "완료", False: "미완료"}.get(s["complete"], "확인 필요"), ", ".join(s["uncertain_runs"])]
                for s in summary["sections"]]
    unresolved = [[o["asset_id"], o["inspection_id"], o["run_id"], o["observation_id"], o["code"],
                   o["raw_distance"], o["distance_m"], POSITION_STATUS_LABELS[o["position_status"]]]
                  for o in observations if o["position_status"] != "normalized"]
    grade_by = {(g["asset_id"], g["inspection_id"]): g for g in summary["scoring"]["sections"]}
    counts = defaultdict(lambda: [0, set()])
    for o in defects:
        counts[(o["asset_id"], o["inspection_id"])][0] += 1
        counts[(o["asset_id"], o["inspection_id"])][1].add(o["physical_group_key"])
    per_pipe = []
    for s in summary["sections"]:
        key = (s["asset_id"], s["inspection_id"])
        g = grade_by.get(key, {})
        per_pipe.append([s["asset_id"], s["inspection_id"], s["length_m"], s["travel_m"], s["unfilmed_m"],
                         {True: "완주", False: "미완주"}.get(s["complete"], "확인 필요"),
                         counts[key][0], len(counts[key][1]),
                         float(g["structure_grade"]) if g else "미산정",
                         float(g["operation_grade"]) if g else "미산정"])
    rehab, rehab_pipes = _rehab_rows(summary, observations)
    overall = _overall_rows(summary, per_pipe)
    info = [["사업", summary["project_id"]], ["납품 판본", summary["release_id"]],
            ["상태", "승인" if summary["status"] == "approved" else "조건부 승인"],
            ["검수자", summary["approved_by"]], ["승인 시각", summary["approved_at"]],
            ["조건·사유", summary["reason"]], ["출력 프로필", summary["profile_version"]],
            ["승인본 SHA-256", summary["snapshot_sha256"]], ["관측 행", summary["observation_count"]],
            ["물리 결함 개소", summary["physical_defect_count"]],
            ["위치 미확정 행", summary["unresolved_position_count"]],
            ["주의", "공개 참조 프로필 출력이며 발주처 고유 양식과의 셀 일치는 별도 검증 대상입니다."]]
    return workbook([
        ("개요", ["항목", "값"], info),
        ("이상항목집계", ["보고서", "시설", "조사", "이상항목", "등급", "관측 행", "물리 결함 개소"], tally),
        ("관로별요약", ["관로", "조사", "연장(m)", "총주행거리(m)", "미주행거리(m)", "완주여부", "결함 관측 행",
                    "물리 결함 개소", "구조적 상태등급", "운영적 상태등급"], per_pipe),
        ("관측상세", ["보고서", "시설", "조사", "방향", "주행", "관측", "이상항목", "등급", "분류", "원문 거리",
                   "주행거리(m)", "상류기준 위치(m)", "위치 상태", "시계 시작", "시계 끝", "연속결함", "비고",
                   "근거 영상 시각"], detail),
        ("조사범위", ["시설", "조사", "연장(m)", "주행 합계(m)", "촬영(m)", "판독가능(m)", "미촬영(m)",
                  "판독불가(m)", "중복(m)", "완주", "확인 필요 주행"], sections),
        ("위치미확정", ["시설", "조사", "주행", "관측", "이상항목", "원문 거리", "주행거리(m)", "사유"], unresolved),
        ("사업총괄", ["구분", "값"], overall),
        ("보수검토", ["관로", "조사", "본", "구조등급", "운영등급", "검토구분", "이상항목", "관측", "보수공법(검토자 기입)"],
         rehab),
        ("관로별보수", ["관로", "조사", "등급 산정 본 수", "검토 대상 본 수", "대상 비율(%)", "긴급 검토 본 수"],
         rehab_pipes),
    ])


def export_release(state, release_id):
    r, summary, observations, groups = _project(state, release_id)
    files = {}
    evidence = _evidence(r, files)
    files["report.html"] = _report(summary, observations, evidence)
    tables = {
        "observations": (observations, ["observation_id", "revision", "asset_id", "inspection_id", "report_id", "unit_id",
            "run_id", "unit_ids", "code", "category", "grade", "direction", "raw_distance", "distance_m",
            "position_m", "position_status", "clock_from", "clock_to",
            "series_role", "group_id", "rule_version", "mapping_status", "candidate_id",
            "physical_group_key", "actor", "notes"]),
        "groups": (groups, ["group_key", "asset_id", "inspection_id", "group_id", "observation_ids", "codes"]),
        "sections": (summary["sections"], ["asset_id", "inspection_id", "length_m", "travel_m", "filmed_m",
            "readable_m", "unfilmed_m", "unreadable_m", "overlap_m", "complete", "uncertain_runs"]),
        "by-code": (summary["by_code"], ["asset_id", "inspection_id", "report_id", "rule_version", "code",
                                          "grade", "observation_count", "observation_ids"]),
        "assets": (summary["assets"], ["asset_id", "kind", "material", "shape", "length_m", "diameter_mm",
                                      "width_mm", "height_mm", "depth_m", "installed_on", "completed_on", "run_ids", "observation_ids", "physical_group_keys",
                                       "observation_count", "physical_defect_count"]),
        "reports": (summary["reports"], ["asset_id", "inspection_id", "report_id", "run_ids", "observation_ids",
                                         "physical_group_keys", "observation_count", "physical_defect_count"]),
        "units": (summary["units"], ["asset_id", "inspection_id", "unit_id", "observation_ids",
                                     "physical_group_keys", "observation_count", "physical_defect_count"]),
        "grades": (summary["scoring"]["units"], ["asset_id", "inspection_id", "unit_id", "structure_grade",
                                                   "operation_grade", "source_locator", "observation_ids"]),
        "evidence": (evidence, ["observation_id", "evidence_number", "run_id", "media_id", "time_ms", "frame",
                                "availability", "video_path", "photo_path"]),
    }
    for name, (rows, fields) in tables.items():
        files[name + ".csv"] = _csv(rows, fields)
    files["anomaly-summary.xlsx"] = _anomaly_workbook(summary, observations, evidence)
    from .survey_report import render_release
    try:
        files["survey-report.html"] = render_release(state, release_id)
    except ValueError:
        pass  # manhole-only releases have no pipe report pages
    from .geo import dumps, release_geojson
    collection = release_geojson(r, _pipe_properties(summary, observations))
    files["assets.geojson"] = dumps(collection)
    from .shapefile import release_layers
    files.update(release_layers(collection))
    files["summary.json"] = (_json(summary) + "\n").encode()
    files["records.json"] = (_json({"observations": observations, "groups": groups, "evidence": evidence}) + "\n").encode()
    files["README.txt"] = (
        "infraAI 공개 참조용 판독 결과\n압축을 풀고 report.html을 열면 보고서 행에서 동봉된 영상 시각과 사진으로 이동합니다.\n"
        "summary.json에 승인 판본, 검수자, 조건부 승인 사유, 적용 프로필과 집계 근거를 기록했습니다.\n"
        "reports.csv → observation_ids → observations.csv → evidence.csv 순서로 원행을 찾습니다.\n"
        "external_reference는 승인 환경에서 원본 파일을 연결해야 하며, withheld는 반출하지 않은 근거입니다.\n"
        "bundled_synthetic은 ZIP에 포함된 합성 영상입니다. photo_path가 있으면 동봉된 캡처입니다.\n"
        "anomaly-summary.xlsx는 이상항목 집계·관로별 요약·관측 상세(상류 기준 정렬)·조사범위·위치 미확정 시트입니다.\n"
        "survey-report.html은 관로별 현황 조사 보고서(조사표·관로 도식·사진대장)입니다. 브라우저에서 A4로 인쇄해 PDF로 저장합니다.\n"
        "report.html은 브라우저 인쇄에서 PDF로 저장할 수 있습니다. 발주처 고유 양식은 별도 검증 대상입니다.\n"
        "assets.geojson은 좌표가 입력된 맨홀(점)과 양 끝 맨홀 좌표가 있는 관로(선)입니다. 좌표가 없어 빠진 시설은 skipped에 사유와 함께 남깁니다. 같은 내용을 gis/ 폴더에 SHP(WGS84, UTF-8)로도 넣습니다.\n"
        "anomaly-summary.xlsx의 보수검토 시트는 검수된 본별 등급 4 이상만 나열한 초안이며 공법은 검토자가 기입합니다.\n"
        "grades.csv는 검수자가 출처를 지정한 본별 등급만 담습니다. 미산정은 0등급이 아닙니다.\n"
        "숫자처럼 보이는 식별자와 원문은 records.json에서 확인하세요. CSV는 텍스트 열로 가져오세요.\n"
        "각 파일 바이트의 SHA-256을 manifest.json의 files와 비교해 무결성을 확인할 수 있습니다.\n"
    ).encode()
    manifest = {k: summary[k] for k in ("project_id", "release_id", "profile_version", "snapshot_sha256", "approved_at")}
    manifest["files"] = {name: {"sha256": _sha(data), "bytes": len(data)} for name, data in sorted(files.items())}
    files["manifest.json"] = (_json(manifest) + "\n").encode()
    target = BytesIO()
    with ZipFile(target, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return target.getvalue()
