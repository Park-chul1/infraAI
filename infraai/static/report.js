"use strict";
// 보고서 입력: 한 구간(관로 = 상류맨홀→하류맨홀, 조사 회차)의 보고서 머리표 값과
// 이상항목·사진을 한 화면에서 보고 키보드로 입력한다. app.js의 전역(state, action, el …)을 쓴다.

const REPORT_INFO = [
  ["project_code","사업코드"],["project_name","사업명"],["client","발주처"],
  ["period_start","사업시작일","date"],["period_end","사업완료일","date"],
  ["contractor","시공자"],["manual_version","적용매뉴얼"]
];
// [scope, field, label, type, list] — 3쌍씩 한 줄
const REPORT_HEAD = [
  [["inspection","report_id","보고서번호"],["pipe","id","관로번호","readonly"],["inspection","surveyed_on","조사일자","date"]],
  [["pipe","burial_years","매설년수","num"],["inspection","purpose","조사목적",null,"기존관상태,보수전,보수후,재조사"],["inspection","surveyor","조사자"]],
  [["inspection","contractor","시공자"],["pipe","treatment_area","처리구역"],["pipe","drainage_area","배수구역"]],
  [["pipe","drainage_subarea","배수분구"],["pipe","sewer_type","배수방식",null,"오수,우수,합류"],["pipe","drainage_system","배수체계",null,"분류식,합류식"]],
  [["pipe","addr_sido","시도"],["pipe","addr_gugun","구군"],["pipe","addr_dong","면동"]],
  [["pipe","addr_jibun","지번"],["pipe","addr_rest","나머지주소"],["pipe","facility_class","구분",null,"관로,암거"]],
  [["pipe","material","관종",null,"PVC,PE,흄관,콘크리트,주철,VR"],["pipe","diameter_mm","규격 mm","num"],["pipe","installed_on","설치년도"]]
];
const REPORT_MANHOLE = [
  ["manhole_type","맨홀종류",null,"NM,SM,PM"],["material","맨홀재질",null,"AC,RC,PC"],["manhole_el","E.L","num"],
  ["size","맨홀크기"],["depth_m","깊이 m","num"],["invert","인버트",null,"유,무"],["ladder","사다리",null,"S,R,무"],
  ["lat","위도","num"],["lon","경도","num"]
];
const STOP_REASONS = "곡관로,관침하,토사퇴적,장애물,침입수,관경변화,기타";
const DEFAULT_LABELS = {CL:["관로","균열길이"],CC:["관로","균열원주"],SD:["관로","표면손상"],BK:["관로","파손"],
  LP:["관로","연결관돌출"],DS:["관로","토사퇴적"],REVIEW:["관로","AI검토영역"]};
const SEVERITY = {S:"소",M:"중",L:"대"};

let reportKey = "";        // 선택한 구간 "assetId\u0000inspectionId"
let reportDirty = false;
let reportSelected = null; // 선택한 관측 ID

function reportSections() {
  const pipes = values(state.assets).filter(a => a.kind !== "manhole").sort((a,b) => a.id.localeCompare(b.id));
  const list = [];
  for (const pipe of pipes) {
    const inspections = [...new Set(values(state.runs).filter(r => r.asset_id === pipe.id).map(r => r.inspection_id || r.id))].sort();
    if (!inspections.length) list.push({pipe, inspection:null});
    for (const inspection of inspections) list.push({pipe, inspection});
  }
  return list;
}
const sectionKey = s => s.pipe.id + "\u0000" + (s.inspection ?? "");
function currentSection() {
  const list = reportSections();
  return list.find(s => sectionKey(s) === reportKey) || list[0] || null;
}
function sectionRuns(section) {
  if (!section?.inspection) return [];
  const order = {forward:0, reverse:1};
  return values(state.runs).filter(r => r.asset_id === section.pipe.id && (r.inspection_id || r.id) === section.inspection)
    .sort((a,b) => (order[a.direction] ?? 2) - (order[b.direction] ?? 2) || a.id.localeCompare(b.id));
}
function directionName(dir) {
  return dir === "forward" ? "순주행(상류→하류)" : dir === "reverse" ? "역주행(하류→상류)" : "방향 미확인";
}
function itemLabel(o) {
  const table = state.code_labels || {};
  const code = String(o.code ?? "");
  let [facility, label] = table[code] ? [table[code].facility, table[code].label] :
    DEFAULT_LABELS[code] || (FIELD_ITEMS[code] ? [FIELD_ITEMS[code], code] : ["관로", code]);
  if (o.category === "status" || o.category === "상태") facility = "상태";
  return "("+facility+")"+label;
}
const fmtM = v => typeof v === "number" ? v.toFixed(2) : "";

// ---- 입력 칸 ----
function reportInput(scope, field, value, type, list, coords) {
  const input = node("input");
  input.dataset.scope = scope; input.dataset.field = field;
  input.dataset.r = coords[0]; input.dataset.c = coords[1];
  if (type === "num") { input.inputMode = "decimal"; input.dataset.type = "num"; input.className = "num"; }
  if (type === "date") { input.dataset.type = "date"; input.placeholder = "YYYY-MM-DD"; }
  if (type === "readonly") { input.readOnly = true; input.tabIndex = -1; input.className = "readonly"; }
  if (list) {
    const id = "rl-"+scope.replace(/\W/g,"")+"-"+field;
    input.setAttribute("list", id);
    const dl = node("datalist"); dl.id = id;
    dl.append(...list.split(",").map(v => new Option(v)));
    input._datalist = dl;
  }
  input.value = value ?? "";
  input.dataset.initial = input.value;
  input.setAttribute("aria-label", coords[2] || field);
  input.addEventListener("input", markReportDirty);
  return input;
}
function cell(input) {
  const td = node("td", null, "v");
  td.append(input);
  if (input._datalist) td.append(input._datalist);
  return td;
}
function markReportDirty() {
  const changed = [...document.querySelectorAll("#page-report input[data-field]")].some(i => i.value !== i.dataset.initial);
  reportDirty = changed;
  for (const i of document.querySelectorAll("#page-report input[data-field]")) i.classList.toggle("changed", i.value !== i.dataset.initial);
  el("report-state").textContent = changed ? "저장 안 됨 · Ctrl+S" : "저장됨";
  el("report-state").classList.toggle("dirty", changed);
}

// ---- 그리기 ----
function renderReport() {
  if (!el("page-report") || el("page-report").hidden) return;
  const list = reportSections();
  const select = el("report-section");
  const section = currentSection();
  reportKey = section ? sectionKey(section) : "";
  select.replaceChildren(...list.map(s => new Option(
    s.pipe.id+"  "+(s.pipe.upstream_node || "?")+" → "+(s.pipe.downstream_node || "?")+"  · "+(s.inspection || "주행 없음"), sectionKey(s))));
  select.value = reportKey;
  el("report-position").textContent = list.length ? (list.findIndex(s => sectionKey(s) === reportKey)+1)+" / "+list.length : "0 / 0";
  if (!section) {
    el("report-body").replaceChildren(empty("등록된 관로가 없습니다. 사업·자료 등록에서 관로와 주행을 등록하세요."));
    return;
  }
  if (!reportDirty) renderReportFields(section);
  renderReportItems(section);
}
function renderReportFields(section) {
  const pipe = section.pipe, runs = sectionRuns(section), first = runs[0] || {};
  const info = state.project_info || {};
  const nodes = {up: pipe.upstream_node, down: pipe.downstream_node};
  const mh = key => (nodes[key] && state.assets?.[nodes[key]]) || {};
  const noRun = !runs.length;

  // 사업 정보
  const infoTable = node("table", null, "kv");
  REPORT_INFO.forEach(([field,label,type],r) => {
    const tr = node("tr"); tr.append(node("th", label));
    tr.append(cell(reportInput("info", field, info[field], type, null, [r,0,label]))); infoTable.append(tr);
  });
  // 보고서 정보
  const headTable = node("table", null, "kv kv3");
  REPORT_HEAD.forEach((row,r) => {
    const tr = node("tr");
    row.forEach(([scope,field,label,type,list],c) => {
      const source = scope === "pipe" ? pipe : first;
      const input = reportInput(scope, field, source[field], type, list, [r,c,label]);
      if (scope === "inspection" && noRun) { input.disabled = true; input.placeholder = "주행 없음"; }
      tr.append(node("th", label), cell(input));
    });
    headTable.append(tr);
  });
  // 관로 정보: 상·하류 맨홀
  const pipeTable = node("table", null, "grid-input");
  const head = node("tr"); head.append(node("th",""), node("th","맨홀번호"));
  for (const [,label] of REPORT_MANHOLE) head.append(node("th", label));
  pipeTable.append(head);
  [["up","상류맨홀","upstream_node"],["down","하류맨홀","downstream_node"]].forEach(([key,label,nodeField],r) => {
    const tr = node("tr"); tr.append(node("th", label, "rowhead"));
    tr.append(cell(reportInput("pipe", nodeField, pipe[nodeField], null, null, [r,0,label+" 번호"])));
    REPORT_MANHOLE.forEach(([field,flabel,type,list],c) => {
      const input = reportInput(key, field, mh(key)[field], type, list, [r,c+1,label+" "+flabel]);
      if (!nodes[key]) { input.disabled = true; input.placeholder = "번호 먼저"; }
      tr.append(cell(input));
    });
    pipeTable.append(tr);
  });
  const total = runs.reduce((sum,r) => sum + (typeof r.distance_m === "number" ? Math.abs(r.distance_m) : 0), 0);
  const length = pipe.length_m;
  // 순주행은 상류에서 [0, d], 역주행은 하류에서 [L-d, L]을 덮는다(서버 coverage와 같은 방식).
  const reach = dir => Math.max(0, ...runs.filter(r => r.direction === dir && typeof r.distance_m === "number").map(r => Math.abs(r.distance_m)));
  const unfilmed = typeof length === "number" && runs.length ? Math.max(0, length - reach("forward") - reach("reverse")) : null;
  const summary = node("tr", null, "summary");
  const lengthInput = reportInput("pipe", "length_m", length, "num", null, [2,1,"연장"]);
  summary.append(node("th","연장 m","rowhead"), cell(lengthInput),
    node("th","총주행거리"), node("td", runs.length ? fmtM(total) : "", "num calc"),
    node("th","미주행거리"), node("td", unfilmed == null ? "" : fmtM(unfilmed), "num calc"),
    node("th","완주여부"), node("td", unfilmed == null ? "" : unfilmed <= 0.005 ? "완주" : "미완주", "calc"),
    node("td","",""), node("td","",""), node("td","",""));
  pipeTable.append(summary);

  // 미주행 정보
  const stopTable = node("table", null, "grid-input");
  const sh = node("tr");
  for (const label of ["미주행방향","맨홀","발생지점 m","미주행사유","미주행사유 설명"]) sh.append(node("th", label));
  stopTable.append(sh);
  runs.forEach((run,r) => {
    const tr = node("tr");
    const route = run.direction === "reverse" ? "#"+(pipe.downstream_node||"?")+" → #"+(pipe.upstream_node||"?") : "#"+(pipe.upstream_node||"?")+" → #"+(pipe.downstream_node||"?");
    tr.append(node("th", directionName(run.direction), "rowhead"), node("td", route, "calc"),
      node("td", typeof run.distance_m === "number" ? fmtM(Math.abs(run.distance_m)) : "", "num calc"),
      cell(reportInput("run:"+run.id, "stop_reason", run.stop_reason, null, STOP_REASONS, [r,0,"미주행사유"])),
      cell(reportInput("run:"+run.id, "incomplete_note", run.incomplete_note, null, null, [r,1,"설명"])));
    stopTable.append(tr);
  });
  if (!runs.length) { const tr = node("tr"); const td = node("td","이 구간에 등록된 주행이 없습니다.","calc"); td.colSpan = 5; tr.append(td); stopTable.append(tr); }

  const block = (title, content, cls) => { const s = node("section", null, "rblock "+(cls||"")); s.append(node("h3", title), content); return s; };
  el("report-top").replaceChildren(block("사업 정보", infoTable, "b-info"), block("보고서 정보", headTable, "b-head"));
  el("report-pipe").replaceChildren(block("관로 정보", pipeTable), block("미주행 정보", stopTable));
  el("report-state").textContent = "저장됨"; el("report-state").classList.remove("dirty");
}
function reportObservations(section) {
  const runs = sectionRuns(section), byRun = new Map(runs.map(r => [r.id, r]));
  const rank = {forward:0, reverse:1};
  return values(state.observations).filter(o => byRun.has(o.run_id)).map(o => ({o, run:byRun.get(o.run_id)}))
    .sort((a,b) => (rank[a.run.direction] ?? 2) - (rank[b.run.direction] ?? 2)
      || (a.run.direction === "reverse" ? -1 : 1) * ((a.o.distance_m ?? Infinity) - (b.o.distance_m ?? Infinity))
      || (a.o.evidence?.[0]?.time_ms ?? 0) - (b.o.evidence?.[0]?.time_ms ?? 0));
}
function renderReportItems(section) {
  const rows = reportObservations(section);
  if (!rows.some(r => r.o.id === reportSelected)) reportSelected = rows[0]?.o.id ?? null;
  el("report-count").textContent = String(rows.length);
  const body = el("report-items");
  if (!rows.length) { body.replaceChildren(empty("이 구간의 관측 기록이 없습니다. 판독 작업대에서 기록하세요.")); renderReportPhoto(null); return; }
  const table = node("table", null, "grid");
  const colgroup = node("colgroup");
  for (const w of [90,128,60,42,0,60,48,60]) { const c = node("col"); if (w) c.style.width = w+"px"; colgroup.append(c); }
  const head = node("tr");
  for (const label of ["보고서번호","주행방향","거리 m","등급","이상항목","사분면","시계","깊이 m"]) head.append(node("th", label));
  const thead = node("thead"); thead.append(head);
  const tbody = node("tbody");
  for (const {o, run} of rows) {
    const tr = node("tr"); tr.tabIndex = 0; tr.dataset.observation = o.id;
    if (o.id === reportSelected) tr.className = "current";
    const grade = o.grade == null ? "" : (SEVERITY[o.grade] || String(o.grade));
    const clock = o.clock_from == null && o.clock_to == null ? "" : [o.clock_from, o.clock_to].filter(v => v != null).join("–");
    for (const [text, cls] of [[run.report_id || run.inspection_id || "", "mono"],[directionName(run.direction)],
      [o.distance_m == null ? "미상" : fmtM(o.distance_m), "num"],[grade],[itemLabel(o)],[o.quadrant || ""],[clock,"mono"],
      [o.defect_depth_m == null ? "" : fmtM(o.defect_depth_m), "num"]]) tr.append(node("td", text, cls));
    tr.title = [o.id, o.notes].filter(Boolean).join(" · ");
    tr.addEventListener("click", () => selectReportItem(o.id));
    tr.addEventListener("dblclick", () => safely(() => openReportItem(o.id)));
    tbody.append(tr);
  }
  table.append(colgroup, thead, tbody);
  body.replaceChildren(table);
  renderReportPhoto(state.observations[reportSelected]);
}
function selectReportItem(id, focus = true) {
  reportSelected = id;
  for (const tr of el("report-items").querySelectorAll("tr[data-observation]")) {
    const on = tr.dataset.observation === id;
    tr.classList.toggle("current", on);
    if (on && focus) { tr.focus({preventScroll:true}); tr.scrollIntoView({block:"nearest"}); }
  }
  renderReportPhoto(state.observations[id]);
}
function renderReportPhoto(o) {
  const box = el("report-photo");
  const ev = o?.evidence?.find(e => typeof e.photo_data_url === "string") || o?.evidence?.[0];
  const caption = o ? itemLabel(o)+(o.grade ? "("+(SEVERITY[o.grade] || o.grade)+")" : "")+(ev ? " ["+time(ev.time_ms)+"]" : "") : "";
  const figure = [];
  if (ev?.photo_data_url && /^data:image\/(jpeg|png);base64,/.test(ev.photo_data_url)) {
    const img = node("img"); img.src = ev.photo_data_url; img.alt = caption; figure.push(img);
  } else {
    figure.push(node("div", o ? "사진 미첨부 · 판독 작업대에서 '반출 가능한 사진으로 저장'을 켜고 프레임을 연결하세요" : "관측을 선택하세요", "nophoto"));
  }
  const cap = node("div", caption, "caption");
  if (o?.notes) cap.append(node("small", o.notes));
  box.replaceChildren(...figure, cap);
}
function openReportItem(id) {
  const o = state.observations[id];
  if (!o) return;
  setPage("work");
  if (runId !== o.run_id) { runId = o.run_id; mediaId = ""; populateSelectors(); renderLedger(); renderInterval(); }
  editObservation(o);
}

// ---- 저장 ----
function inputValue(input) {
  const raw = input.value.trim();
  if (input.dataset.type === "num") {
    if (raw === "") return null;
    const n = Number(raw.replace(",", "."));
    if (!Number.isFinite(n)) throw Error((input.getAttribute("aria-label") || input.dataset.field)+"에 숫자를 입력하세요.");
    return n;
  }
  return raw === "" ? null : raw;
}
async function saveReport() {
  const section = currentSection();
  if (!section || !reportDirty) return false;
  const changes = {};
  for (const input of document.querySelectorAll("#page-report input[data-field]")) {
    if (input.value === input.dataset.initial || input.readOnly) continue;
    (changes[input.dataset.scope] ||= {})[input.dataset.field] = inputValue(input);
  }
  const who = actor();
  if (changes.info) {
    const payload = {};
    for (const [k,v] of Object.entries(changes.info)) payload[k] = v ?? "";
    await action("save_project_info", payload);
  }
  const pipe = section.pipe;
  if (changes.pipe) await action("save_asset", {id:pipe.id, ...changes.pipe});
  const fresh = state.assets[pipe.id] || pipe;
  for (const [key, nodeField] of [["up","upstream_node"],["down","downstream_node"]]) {
    if (!changes[key]) continue;
    const id = fresh[nodeField];
    if (!id) throw Error("맨홀번호를 먼저 입력하세요.");
    const existing = state.assets[id];
    if (existing && existing.kind !== "manhole") throw Error(id+"는 맨홀이 아닌 시설로 등록되어 있습니다.");
    await action("save_asset", {id, ...(existing ? {} : {kind:"manhole"}), ...changes[key]});
  }
  const runs = sectionRuns(section);
  if (changes.inspection) for (const run of runs) await action("save_run_report", {id:run.id, actor:who, ...changes.inspection});
  for (const [scope, fields] of Object.entries(changes)) {
    if (scope.startsWith("run:")) await action("save_run_report", {id:scope.slice(4), actor:who, ...fields});
  }
  reportDirty = false;
  renderReport();
  notice("구간 "+pipe.id+" 보고서 정보를 저장했습니다.");
  return true;
}
async function moveSection(delta) {
  const list = reportSections();
  if (!list.length) return;
  if (reportDirty) await saveReport();
  const at = Math.max(0, list.findIndex(s => sectionKey(s) === reportKey));
  reportKey = sectionKey(list[Math.max(0, Math.min(list.length-1, at+delta))]);
  reportSelected = null;
  renderReport();
}
function previewReport() {
  const section = currentSection();
  if (!section?.inspection) throw Error("주행이 등록된 구간만 보고서를 만들 수 있습니다.");
  const url = endpoint+"/assets/"+encodeURIComponent(section.pipe.id)+"/survey-report?inspection="+encodeURIComponent(section.inspection);
  window.open(url, "_blank", "noopener");
}

// ---- 키보드 ----
function moveInGrid(input, dr, dc) {
  const table = input.closest("table");
  const inputs = [...table.querySelectorAll("input[data-field]:not([disabled]):not([readonly])")];
  const r = Number(input.dataset.r), c = Number(input.dataset.c);
  const target = dr ? inputs.filter(i => Number(i.dataset.r) === r+dr).sort((a,b) => Math.abs(a.dataset.c-c) - Math.abs(b.dataset.c-c))[0] : null;
  if (target) { target.focus(); target.select(); return true; }
  return false;
}
function focusStep(from, delta) {
  const inputs = [...document.querySelectorAll("#page-report input[data-field]:not([disabled]):not([readonly])")];
  const next = inputs[inputs.indexOf(from)+delta];
  if (next) { next.focus(); next.select(); }
  else if (delta > 0) el("report-items").querySelector("tr.current, tr[data-observation]")?.focus();
}
document.addEventListener("keydown", e => {
  if (!el("page-report") || el("page-report").hidden) return;
  const t = e.target;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); safely(saveReport); return; }
  if (e.altKey && e.key.toLowerCase() === "p") { e.preventDefault(); safely(previewReport); return; }
  if (e.key === "PageDown" || e.key === "PageUp") { e.preventDefault(); safely(() => moveSection(e.key === "PageDown" ? 1 : -1)); return; }
  if (t.matches?.("#page-report input[data-field]")) {
    if (e.key === "Enter") { e.preventDefault(); focusStep(t, e.shiftKey ? -1 : 1); }
    else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !t.list?.options.length) {
      if (moveInGrid(t, e.key === "ArrowDown" ? 1 : -1, 0)) e.preventDefault();
    } else if (e.key === "Escape") { t.value = t.dataset.initial; markReportDirty(); t.select(); }
    return;
  }
  const row = t.closest?.("#report-items tr[data-observation]");
  if (row && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    e.preventDefault();
    const sibling = e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
    if (sibling) selectReportItem(sibling.dataset.observation);
  } else if (row && e.key === "Enter") { e.preventDefault(); safely(() => openReportItem(row.dataset.observation)); }
});
el("report-section").addEventListener("change", () => safely(async () => {
  const next = el("report-section").value;
  if (reportDirty) { el("report-section").value = reportKey; await saveReport(); }
  reportKey = next; reportSelected = null; renderReport();
}));
el("report-prev").addEventListener("click", () => safely(() => moveSection(-1)));
el("report-next").addEventListener("click", () => safely(() => moveSection(1)));
el("report-save").addEventListener("click", () => safely(saveReport));
el("report-preview").addEventListener("click", () => safely(previewReport));
el("report-open").addEventListener("click", () => safely(() => reportSelected && openReportItem(reportSelected)));
window.addEventListener("beforeunload", e => { if (reportDirty) e.preventDefault(); });
