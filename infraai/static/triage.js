"use strict";
// 판독 작업대 보조: AI 후보 빠른 판정(점수 필터, 키보드 판정 후 자동 다음)과
// 같은 사업의 조사영상 목록·전환. app.js의 전역(state, action, el, grid, gridRow …)을 쓴다.

const QUICK_CODES = ["CL","CC","이음부이탈","이음부단차","침입수","토사퇴적","연결관돌출","파손","표면손상"];
const QUICK_LABELS = {CL:"균열길이",CC:"균열원주",SD:"표면손상",BK:"파손",LP:"연결관돌출",DS:"토사퇴적"};
const FINAL = new Set(["adopt","modify","reject"]);
let triageId = null;

function minScore() {
  const saved = Number(localStorageSafe("get", "infraai.minScore"));
  return localStorageSafe("get", "infraai.minScore") !== null && Number.isFinite(saved) ? saved : 0.5;
}
const scoreOf = c => Number.isFinite(c.proposal?.score) ? c.proposal.score : null;
const isOpen = c => !FINAL.has(c.status) && !FINAL.has(c.decision);
function visibleCandidates(candidates) {
  const min = minScore();
  return candidates.filter(c => scoreOf(c) === null || scoreOf(c) >= min)
    .sort((a,b) => (candidateEvidence(a)?.time_ms ?? 0) - (candidateEvidence(b)?.time_ms ?? 0) || a.id.localeCompare(b.id));
}
function candidateCountText(candidates) {
  const shown = visibleCandidates(candidates);
  return String(shown.filter(isOpen).length) + (shown.length < candidates.length ? " (숨김 "+(candidates.length-shown.length)+")" : "");
}
function codeName(code) {
  const row = state.code_labels?.[code];
  if (row) return code+" "+row.label;
  return QUICK_LABELS[code] ? code+" "+QUICK_LABELS[code] : code;
}
function currentCandidates() {
  return values(state.candidates).filter(c => c.run_id===runId && c.evidence?.some(e => e.media_id===mediaId));
}

function renderCandidateTriage(list, candidates) {
  const shown = visibleCandidates(candidates);
  if (!shown.some(c => c.id === triageId)) triageId = (shown.find(isOpen) || shown[0])?.id ?? null;
  renderTriageBar(candidates, shown);
  if (!shown.length) {
    list.append(empty(candidates.length ? "최소 점수 "+minScore()+" 이상인 후보가 없습니다. 점수를 낮추면 숨긴 "+candidates.length+"건을 볼 수 있습니다."
      : "이 영상에 저장된 후보가 없습니다. 전체 영상을 보며 수동 관측을 기록할 수 있습니다."));
    return;
  }
  const rows = shown.map(c => {
    const ref = candidateEvidence(c), p = c.proposal || {};
    const title = c.kind === "ocr" ? "OCR · "+Object.keys(p).join(", ") : p.code === "REVIEW" ? "검토 영역 · 미분류" : codeName(p.code || "코드 미상");
    const row = gridRow([[ref ? time(ref.time_ms) : "—","mono"], title, [scoreOf(c) === null ? "" : scoreOf(c).toFixed(2),"num"],
      [named(c.decision || c.status || "pending"), isOpen(c) ? "" : "done"]], () => selectCandidate(c.id, true), c.id === triageId);
    row.dataset.candidate = c.id;
    if (!isOpen(c)) row.classList.add("decided");
    row.title = candidateDescription(c);
    row.addEventListener("dblclick", () => openCandidate(c));
    return row;
  });
  list.append(grid([["시각","c-time"],["후보",""],["점수","c-score"],["상태","c-state"]], rows));
}
function renderTriageBar(candidates, shown) {
  const bar = el("triage-bar");
  bar.hidden = false;
  const c = state.candidates?.[triageId];
  const head = node("div", null, "triage-head");
  const open = shown.filter(isOpen).length;
  head.append(node("b", c ? (candidateEvidence(c) ? time(candidateEvidence(c).time_ms)+" · " : "")+
    (c.proposal?.code === "REVIEW" ? "결함 유형 선택" : codeName(c.proposal?.code || (c.kind === "ocr" ? "OCR" : "—")))+
    (scoreOf(c) !== null ? " · "+scoreOf(c).toFixed(2) : "") : "판정할 후보 없음"),
    node("span", "미판정 "+open+" / "+shown.length, "muted"));
  const min = node("label", "최소 점수", "min-score");
  const input = node("input"); input.id = "min-score"; input.type = "number"; input.step = "0.05"; input.min = "0"; input.max = "1";
  input.value = String(minScore());
  input.addEventListener("change", () => {
    const v = Number(input.value);
    localStorageSafe("set", "infraai.minScore", String(Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0.5));
    renderLedger();
  });
  input.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); input.dispatchEvent(new Event("change")); input.blur(); } });
  min.append(input);
  head.append(min);
  const keys = node("div", null, "triage-keys");
  const disabled = !c || !isOpen(c);
  const kb = (k, text, fn, extra) => {
    const b = button("", fn); b.disabled = disabled; if (extra) b.className = extra;
    b.append(node("kbd", k), document.createTextNode(" "+text)); keys.append(b);
  };
  const proposal = c?.proposal?.code;
  kb("Enter", c?.kind === "ocr" ? "OCR 확인" : proposal && proposal !== "REVIEW" ? "채택 "+proposal : "채택", () => triageDecide("adopt"), "adopt");
  QUICK_CODES.forEach((code, i) => kb(String(i+1), codeName(code), () => triageDecide("code", code)));
  kb("X", "기각", () => triageDecide("reject"), "reject");
  kb("H", "보류", () => triageDecide("hold"));
  kb("E", "직접 입력", () => c && openCandidate(c));
  bar.replaceChildren(head, keys);
}
function selectCandidate(id, seek) {
  triageId = id;
  const c = state.candidates[id];
  for (const tr of el("ledger-content").querySelectorAll("tr[data-candidate]")) tr.classList.toggle("current", tr.dataset.candidate === id);
  el("ledger-content").querySelector("tr.current")?.scrollIntoView({block:"nearest"});
  renderTriageBar(currentCandidates(), visibleCandidates(currentCandidates()));
  const ref = c && candidateEvidence(c);
  if (seek && ref) { boxedCandidate = c; jump(ref); }
}
function stepCandidate(delta) {
  const shown = visibleCandidates(currentCandidates());
  if (!shown.length) return;
  const at = shown.findIndex(c => c.id === triageId);
  const next = shown[at < 0 ? 0 : Math.max(0, Math.min(shown.length-1, at+delta))];
  selectCandidate(next.id, true);
}
function advanceTriage(doneId) {
  if (selectedLedger !== "candidates") return;
  const shown = visibleCandidates(currentCandidates());
  const at = shown.findIndex(c => c.id === doneId);
  const next = [...shown.slice(at+1), ...shown.slice(0, Math.max(0, at))].find(isOpen);
  if (next) selectCandidate(next.id, true);
  else { renderLedger(); notice("이 영상의 표시된 후보를 모두 판정했습니다."); }
}
async function triageDecide(kind, code) {
  const c = state.candidates?.[triageId];
  if (!c) return;
  if (!isOpen(c)) throw Error("이미 판정한 후보입니다. 관측 기록에서 수정하세요.");
  const payload = {id:c.id, actor:actor()};
  if (kind === "adopt") {
    if (c.kind === "ocr") return openCandidate(c);
    if (c.proposal?.code === "REVIEW") throw Error("검토 영역입니다. 1~9로 결함 유형을 고르거나 X로 기각하세요.");
    payload.decision = "adopt";
  } else if (kind === "code") {
    if (c.kind === "ocr") return openCandidate(c);
    payload.decision = c.proposal?.code === code ? "adopt" : "modify";
    if (payload.decision === "modify") payload.changes = {code};
  } else payload.decision = kind;
  await action("decide_candidate", payload);
  notice("후보 "+({adopt:"채택",modify:"수정 채택",reject:"기각",hold:"보류"})[payload.decision]+(payload.changes ? " · "+code : ""));
  advanceTriage(c.id);
}
function triageKey(e, key) {
  const run = fn => { e.preventDefault(); safely(fn); return true; };
  if (key === "j" || key === "k") return run(() => stepCandidate(key === "j" ? 1 : -1));
  if (key === "Enter" || key === "y") return run(() => triageDecide("adopt"));
  if (/^[1-9]$/.test(key)) return run(() => triageDecide("code", QUICK_CODES[Number(key)-1]));
  if (key === "x" || key === "Delete" || key === "Backspace") return run(() => triageDecide("reject"));
  if (key === "h") return run(() => triageDecide("hold"));
  if (key === "e" || key === "F2") return run(() => { const c = state.candidates?.[triageId]; if (c) openCandidate(c); });
  return false;
}

// ---- 조사영상 목록 ----
function videoEntries() {
  const order = {forward:0, reverse:1};
  return values(state.runs).sort((a,b) => String(a.asset_id).localeCompare(String(b.asset_id))
      || String(a.inspection_id).localeCompare(String(b.inspection_id)) || (order[a.direction] ?? 2) - (order[b.direction] ?? 2)
      || a.id.localeCompare(b.id))
    .flatMap(run => (run.media || []).map(m => ({run, media:m})));
}
function reviewedShare(run, m) {
  const spans = (state.reviewed_intervals || []).filter(v => v.run_id === run.id && v.media_id === m.id)
    .map(v => [v.start_ms, v.end_ms]).sort((a,b) => a[0]-b[0]);
  let total = 0, last = 0;
  for (const [start,end] of spans) { total += Math.max(0, end-Math.max(start,last)); last = Math.max(last,end); }
  return m.duration_ms ? Math.min(1, total/m.duration_ms) : (spans.length ? null : 0);
}
function renderRunList(list) {
  el("triage-bar").hidden = true;
  const entries = videoEntries();
  if (!entries.length) { list.append(empty("등록된 조사영상이 없습니다. 사업·자료 등록에서 주행과 영상을 등록하세요.")); return; }
  const rows = entries.map(({run, media:m}) => {
    const obs = values(state.observations).filter(o => o.run_id === run.id && (o.evidence?.[0]?.media_id ?? m.id) === m.id).length;
    const open = values(state.candidates).filter(c => c.run_id === run.id && c.evidence?.some(e => e.media_id === m.id) && isOpen(c)
      && (scoreOf(c) === null || scoreOf(c) >= minScore())).length;
    const share = reviewedShare(run, m);
    const status = share === null ? "검토 중" : share >= 0.999 ? "완료" : share > 0 ? Math.round(share*100)+"%" : obs ? "판독 중" : "미착수";
    const row = gridRow([[run.asset_id || "—","mono"], named(run.direction), m.filename, [String(obs),"num"], [open ? String(open) : "","num"],
      [status, share >= 0.999 ? "done-ok" : ""]], () => switchVideo(run.id, m.id), run.id === runId && m.id === mediaId);
    row.title = [run.inspection_id, run.id, m.id].join(" · ");
    return row;
  });
  list.append(grid([["구간","c-dist"],["방향","c-state"],["영상",""],["관측","c-grade"],["미판정","c-grade"],["검토","c-state"]], rows));
}
function switchVideo(nextRun, nextMedia) {
  if (nextRun === runId && nextMedia === mediaId) return;
  video.pause();
  resetEditor();
  runId = nextRun; mediaId = nextMedia; pendingSeek = null; triageId = null; boxedCandidate = null;
  el("run").value = runId;
  populateSelectors(); bindVideo(); renderLedger(); renderInterval();
  const run = state.runs[runId];
  notice("영상 전환 · "+(run?.asset_id || "")+" "+named(run?.direction)+" · "+(media()?.filename || ""));
}
function stepVideo(delta) {
  const entries = videoEntries();
  if (!entries.length) return;
  const at = entries.findIndex(x => x.run.id === runId && x.media.id === mediaId);
  const next = entries[Math.max(0, Math.min(entries.length-1, (at < 0 ? 0 : at+delta)))];
  switchVideo(next.run.id, next.media.id);
  if (selectedLedger === "runs") el("ledger-content").querySelector("tr.current")?.scrollIntoView({block:"nearest"});
}
