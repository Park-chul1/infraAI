"use strict";

const el = id => document.getElementById(id);
const projectId = new URLSearchParams(window.location.search).get("project") || "demo";
const endpoint = "/api/projects/" + encodeURIComponent(projectId);
const video = el("video");
const localFiles = new Map();
const inferenceJobs = new Map();
let model = null;
let modelLoading = false;
let boxedCandidate = null;
const labels = {
  forward: "순주행", reverse: "역주행", unknown: "미상", submitted: "검수 대기",
  approved: "승인", conditional: "조건부 승인", conditionally_approved: "조건부 승인",
  returned: "반려", reshoot: "재촬영 요청", pending: "미검토", adopt: "채택", modify: "수정 채택",
  rejected:"기각",adopted:"채택",modified:"수정 채택",reject: "기각", hold: "보류", structure: "구조", operation: "운영"
};
let revision = null;
let state = {};
let runId = "", mediaId = "", selectedLedger = "observations";
let editing = null, evidence = [], intervalStart = null, candidateId = null;
let videoKey = "", pendingSeek = null, liveFrameTime = null, fileSelection = 0;
let saving = false;
let staleDraft = false;
let assetHistoryRequest = 0;
let scoreFileRequest = 0;
let readingScores = false;

const named = value => labels[value] || value || "—";
const values = collection => Object.values(collection || {});
const has = (object, key) => Object.prototype.hasOwnProperty.call(object || {}, key);
const run = () => has(state.runs, runId) ? state.runs[runId] : null;
const media = () => run()?.media?.find(m => m.id === mediaId);
const bindingKey = () => JSON.stringify([projectId, runId, mediaId]);
const isDemoMedia = () => projectId === "demo" && runId === "run-forward" &&
  media()?.id === "media-demo" && media()?.filename === "demo-video.webm";
const numberOrNull = value => value === "" || value == null ? null :
  (Number.isFinite(Number(value)) ? Number(value) : null);
const trim = id => el(id).value.trim();
function time(ms) {
  if (!Number.isFinite(ms)) return "—";
  const n = Math.max(0, Math.round(ms));
  return String(Math.floor(n / 60000)).padStart(2, "0") + ":" +
    String(Math.floor(n / 1000) % 60).padStart(2, "0") + "." + String(n % 1000).padStart(3,"0");
}
function node(tag, text, className) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = String(text);
  if (className) n.className = className;
  return n;
}
function button(text, handler, label) {
  const b = node("button", text);
  b.type = "button";
  b.addEventListener("click", () => safely(handler));
  if (label) b.setAttribute("aria-label", label);
  return b;
}
function safely(fn) {
  Promise.resolve().then(fn).catch(error => notice(error.message || String(error), true));
}
function notice(message, error = false) {
  const box = el("notice");
  box.textContent = message; box.hidden = !message;
  box.classList.toggle("error", error);
  if (message && error) box.scrollIntoView({block:"nearest"});
}
function options(select, items, current, emptyLabel = "없음") {
  const next = items.map(([id, text]) => new Option(text, id));
  select.replaceChildren(...(next.length ? next : [new Option(emptyLabel, "")]));
  if (next.some(item => item.value === current)) select.value = current;
  select.disabled = next.length === 0;
  return select.value;
}
function record(title, description, controls) {
  const row = node("div", null, "record"), info = node("div");
  info.append(node("b", title), node("small", description));
  row.append(info);
  if (controls.length) {
    const actions = node("div", null, "record-actions");
    actions.append(...controls); row.append(actions);
  }
  return row;
}
function empty(text) { return node("p", text, "empty"); }
function setPage(page) {
  for (const b of document.querySelectorAll("[data-page]")) {
    b.removeAttribute("aria-current");
    if (b.dataset.page === page) b.setAttribute("aria-current","page");
  }
  if (page !== "report" && !el("page-report").hidden && reportDirty) safely(saveReport);
  for (const p of ["work", "report", "assets", "release"]) el("page-"+p).hidden = p !== page;
  if (page === "report") renderReport();
  if (page === "assets") renderAssetHistory();
  else assetHistoryRequest++;
  if (page !== "work") video.pause();
  if (!el("submitter").value) el("submitter").value = trim("operator");
}
async function jsonRequest(url, init) {
  const response = await fetch(url, init);
  let data;
  try { data = await response.json(); } catch { throw Error("서버 응답을 읽을 수 없습니다."); }
  if (!response.ok) {
    const message = typeof data.error === "string" ? data.error :
      (data.error?.message || data.message || "요청에 실패했습니다.");
    const error = new Error(message);
    error.status = response.status; throw error;
  }
  return data;
}
function updateProject(data) {
  if (revision !== null && data.revision < revision) return;
  if (editing && !saving && JSON.stringify(state.observations?.[editing]) !== JSON.stringify(data.state.observations?.[editing])) {
    staleDraft = true;
  }
  revision = data.revision; state = data.state;
  el("connection").textContent = "연결됨 · r" + revision;
  el("project-name").textContent = projectId;
  populateSelectors();
  renderLedger(); renderAssets(); renderReleases(); renderInterval(); renderCodeOptions();
  if (typeof renderReport === "function") renderReport();
}
async function action(name, payload) {
  if (revision == null) throw Error("프로젝트를 먼저 불러오세요.");
  if (saving) throw Error("앞선 변경을 저장하고 있습니다.");
  saving = true;
  try {
    const data = await jsonRequest(endpoint+"/actions/"+encodeURIComponent(name),{
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({expected_revision:revision, payload})
    });
    updateProject(data);
    return data.result;
  } catch (error) {
    if (error.status === 409) {
      staleDraft = true;
      updateProject(await jsonRequest(endpoint));
      throw Error("다른 작업자가 먼저 저장했습니다. 새로 받은 기록을 확인한 후 다시 편집하세요.");
    }
    throw error;
  } finally { saving = false; }
}
function populateSelectors() {
  const order = {forward:0, reverse:1};
  const runs = values(state.runs).sort((a,b) => String(a.asset_id).localeCompare(String(b.asset_id)) ||
    String(a.inspection_id).localeCompare(String(b.inspection_id)) || (order[a.direction] ?? 2)-(order[b.direction] ?? 2) || a.id.localeCompare(b.id));
  runId = options(el("run"), runs.map(r=>[r.id, (r.asset_id || "—")+" · "+named(r.direction)+" · "+r.id]), runId);
  mediaId = options(el("media"), (run()?.media || []).map(m=>[m.id,m.filename+" · "+m.id]),mediaId);
  const key = bindingKey();
  if (videoKey !== key) bindVideo();
}
function bindVideo(force = false) {
  const key = bindingKey(), part = media();
  if (!force && key === videoKey) return;
  videoKey = key;
  intervalStart = null; liveFrameTime = null;
  const local = localFiles.get(key);
  const bundled = isDemoMedia();
  const src = local?.url || (bundled ? "/demo-video.webm" : "");
  video.pause(); video.removeAttribute("src");
  if (src) video.src = src;
  video.load();
  el("video-empty").hidden = Boolean(src);
  el("video-empty").textContent = part ? "이 구간의 원본 파일을 로컬 영상 연결에서 선택하세요." : "이 주행에 등록된 영상이 없습니다.";
  el("media-kind").textContent = local ? "로컬 원본" : bundled ? "합성 예시" : "원본 연결 대기";
  el("video-label").textContent = part?.filename || "영상 없음";
  el("allow-photo").disabled = part?.export_allowed !== true;
  if (el("allow-photo").disabled) el("allow-photo").checked = false;
  el("allow-photo").parentElement.title = el("allow-photo").disabled ? "이 자료에는 사진 반출 허용이 등록되지 않았습니다." : "";
  if (!src && pendingSeek?.key === key) notice("이 장면을 열려면 등록된 원본 파일을 연결하세요.");
  renderTransport(); renderInterval(); renderInference();
  resumeSavedInference(key);
}
async function bindLocalFile(file) {
  if (!file) return;
  const part = media(), key = bindingKey(), selection = ++fileSelection;
  if (!part) throw Error("연결할 주행과 영상 파일을 선택하세요.");
  if (file.name !== part.filename) throw Error("등록한 원본 파일명과 다릅니다. "+part.filename+" 파일을 선택하세요.");
  if (part.size_bytes != null && part.size_bytes !== file.size) throw Error("등록된 원본과 파일 크기가 다릅니다.");
  const last = localStorageSafe("get", "infraai.binding."+key);
  const fingerprint = JSON.stringify([file.name,file.size,file.lastModified]);
  if (part.sha256) {
    if (!window.infraaiDigestFile) throw Error("파일 검증 도구를 불러오지 못했습니다. 페이지를 다시 여세요.");
    notice("원본 파일의 SHA-256을 확인하고 있습니다.");
    const hash = await window.infraaiDigestFile(file);
    if (key !== bindingKey() || selection !== fileSelection) return;
    if (hash.toLowerCase() !== String(part.sha256).toLowerCase()) throw Error("등록된 원본과 SHA-256이 일치하지 않습니다.");
  } else if (last && last !== fingerprint) {
    throw Error("이 브라우저에 연결했던 파일과 크기 또는 수정시각이 다릅니다. 기존 파일을 확인하세요.");
  }
  if (key !== bindingKey() || selection !== fileSelection) return;
  const old = localFiles.get(key);
  localFiles.set(key,{url:URL.createObjectURL(file), file, verified:Boolean(part.sha256)});
  localStorageSafe("set","infraai.binding."+key,fingerprint);
  bindVideo(true);
  if (old) URL.revokeObjectURL(old.url);
  notice(part.sha256 ? "해시가 일치하는 원본을 연결했습니다." : "수동 판독용 파일을 연결했습니다. 모델 분석은 사업·자료 등록에서 SHA-256과 함께 등록한 영상에 사용할 수 있습니다.");
}
function localStorageSafe(actionName,key,value) {
  try { if (actionName === "get") return localStorage.getItem(key); localStorage.setItem(key,value); }
  catch { /* The workbench also operates without persistent browser storage. */ }
  return null;
}
async function loadModel() {
  if (modelLoading) return;
  modelLoading = true;
  renderInference();
  try {
    model = await jsonRequest("/api/model");
  } catch (error) {
    model = {available:false, reason:error.message};
  } finally {
    modelLoading = false;
    renderInference();
    resumeSavedInference(bindingKey());
  }
}
function inferenceSourceIssue() {
  const part = media(), local = localFiles.get(bindingKey());
  if (!part) return "분석할 주행과 영상을 선택하세요.";
  if (!part.sha256) return "등록된 SHA-256이 없습니다. 사업·자료 등록에서 원본 영상을 새 주행에 등록하세요.";
  if (!isDemoMedia() && !local?.verified) return "로컬 영상 연결에서 등록한 원본 파일을 다시 선택하세요.";
  const bytes = local?.file?.size ?? part.size_bytes;
  if (model?.max_upload_bytes && bytes > model.max_upload_bytes) {
    return "영상이 서버의 전송 한도("+Math.floor(model.max_upload_bytes/1048576)+" MiB)를 초과합니다.";
  }
  return "";
}
function renderInference() {
  const key = bindingKey(), job = inferenceJobs.get(key);
  const control = el("analyze"), status = el("inference-status");
  el("model-info").textContent = !model ? "모델 연결 중" : model.available ? [
    model.display_name || model.label, model.model_version, Number.isFinite(model.threshold) && "검출 임계값 "+model.threshold,
    model.sample_fps === 0 ? "모든 프레임 분석" : Number.isFinite(model.sample_fps) && "초당 "+model.sample_fps+"프레임 분석"
  ].filter(Boolean).join(" · ") : "모델 사용 불가";
  control.disabled = false;
  if (job) {
    control.textContent = "분석 중";
    control.disabled = true;
    const frames = job.frames_processed || 0, count = job.candidate_count || 0;
    if (job.connectionError) {
      status.textContent = "작업 상태를 확인할 수 없습니다. "+job.connectionError;
      control.textContent = "상태 다시 확인"; control.disabled = false;
    } else if (job.status === "sending") status.textContent = "선택한 원본 영상을 분석 서버에 전송하고 있습니다.";
    else if (job.status === "queued") status.textContent = "분석 대기 중";
    else if (job.status === "running") status.textContent = "분석 중 · 처리한 프레임 "+frames+"개";
    else if (job.status === "failed") {
      status.textContent = "분석 실패 · "+(job.error || "서버 응답을 확인하세요.");
      control.textContent = "다시 분석"; control.disabled = !model?.available || Boolean(inferenceSourceIssue());
    } else if (["empty","completed"].includes(job.status)) {
      control.textContent = "분석 완료";
      status.textContent = count ? "분석 완료 · "+frames+"프레임 · 후보 "+count+"건. 후보의 원본 장면을 확인해 판단하세요." :
        "분석 완료 · "+frames+"프레임 · 후보 0건. 전체 영상의 판독과 검토 구간 기록이 필요합니다.";
    }
    return;
  }
  if (!model?.available) {
    control.textContent = "모델 다시 확인";
    control.disabled = !model || modelLoading;
    status.textContent = model?.reason || (modelLoading ? "연결 상태 확인 중" : "모델 상태를 확인하세요.");
    return;
  }
  const issue = inferenceSourceIssue();
  control.textContent = "이 영상 분석"; control.disabled = Boolean(issue);
  status.textContent = issue || "분석을 누르면 이 원본 영상을 현재 서버로 전송합니다. 생성된 후보는 미검토 상태로 저장됩니다.";
}
function jobStorageKey(key) {
  return "infraai.inference."+JSON.stringify([key,model?.model_version,model?.threshold,model?.sample_fps]);
}
function resumeSavedInference(key) {
  if (!model?.available || !media() || inferenceJobs.has(key)) return;
  const saved = values(state.model_jobs).find(row =>
    row.run_id === runId && row.media_id === mediaId &&
    row.media_sha256 === media().sha256 && row.checkpoint_sha256 === model.checkpoint_sha256 &&
    row.model_version === model.model_version && row.sample_fps === model.sample_fps &&
    row.threshold === model.threshold && ["completed", "empty", "failed"].includes(row.status));
  if (saved) {
    inferenceJobs.set(key, {...saved});
    renderInference();
    return;
  }
  let id;
  try { id = sessionStorage.getItem(jobStorageKey(key)); } catch { return; }
  if (!id) return;
  const job = {id,status:"queued"};
  inferenceJobs.set(key,job);
  renderInference();
  void pollInference(key,job);
}
async function pollInference(key, job) {
  if (job.polling) return;
  job.polling = true;
  job.connectionError = "";
  try {
    for (;;) {
      const result = await jsonRequest(endpoint+"/inference/"+encodeURIComponent(job.id));
      if (result.id !== job.id || !["queued","running","empty","completed","failed"].includes(result.status)) {
        throw Error("서버의 분석 작업 상태를 읽을 수 없습니다.");
      }
      Object.assign(job,result);
      if (bindingKey() === key) renderInference();
      if (job.status === "failed") break;
      if (job.status === "completed" || job.status === "empty") {
        updateProject(await jsonRequest(endpoint));
        if (bindingKey() === key && job.candidate_count) setLedger("candidates");
        break;
      }
      await new Promise(done => window.setTimeout(done,1200));
    }
  } catch (error) {
    if (error.status === 404) {
      job.status = "failed"; job.error = "서버에서 이전 작업을 찾을 수 없습니다.";
    } else job.connectionError = error.message;
  } finally {
    job.polling = false;
    if (bindingKey() === key) renderInference();
  }
}
async function startInference() {
  const key = bindingKey();
  const previous = inferenceJobs.get(key);
  if (previous?.connectionError) return pollInference(key,previous);
  if (previous && previous.status !== "failed") return;
  if (!model?.available) return loadModel();
  const issue = inferenceSourceIssue();
  if (issue) throw Error(issue);
  const path = endpoint+"/runs/"+encodeURIComponent(runId)+"/media/"+encodeURIComponent(mediaId)+"/inference";
  const local = localFiles.get(key);
  const job = {status:"sending"};
  inferenceJobs.set(key,job); renderInference();
  try {
    let body = local?.file;
    if (!body && isDemoMedia()) {
      const response = await fetch("/demo-video.webm");
      if (!response.ok) throw Error("합성 예시 영상을 열 수 없습니다.");
      body = await response.blob();
    }
    if (!body) throw Error("원본 영상을 다시 연결하세요.");
    const created = await jsonRequest(path,{method:"POST",headers:{"Content-Type":"application/octet-stream"},body});
    if (!created.id) throw Error("서버가 분석 작업 ID를 반환하지 않았습니다.");
    job.id = created.id; job.status = "queued";
    try { sessionStorage.setItem(jobStorageKey(key),job.id); } catch { /* Optional resume after refresh. */ }
    await pollInference(key,job);
  } catch (error) {
    job.status = "failed"; job.error = error.message;
    if (bindingKey() === key) renderInference();
  }
}
function renderTransport() {
  const now = Math.round(video.currentTime * 1000) || 0;
  el("time").textContent = time(now);
  const fps = numberOrNull(media()?.fps);
  el("frame").textContent = fps && video.readyState >= 2 ?
    "F "+frameIndex(fps)+" · "+fps+" fps" : "프레임률 미확인";
  el("prev-frame").disabled = el("next-frame").disabled = !fps || video.readyState < 2;
  renderCandidateBox();
}
function frameIndex(fps) {
  const seconds=liveFrameTime ?? video.currentTime;
  const frame=Math.floor(seconds*fps+1e-6);
  return Math.max(0,Math.min(frame,Math.ceil(video.duration*fps)-1));
}
function stepFrame(delta) {
  const fps=numberOrNull(media()?.fps);
  if (!fps || video.readyState<2) return;
  video.pause();
  const frame = Math.max(0, frameIndex(fps)+delta);
  const last = Math.max(0,Math.ceil(video.duration*fps)-1);
  video.currentTime = Math.min(frame,last)/fps;
  liveFrameTime = null;
}
function jump(ref) {
  if (!run()?.media?.some(m=>m.id===ref.media_id)) throw Error("현재 주행에서 이 증거 영상을 찾을 수 없습니다.");
  video.pause(); mediaId = ref.media_id; el("media").value = mediaId;
  pendingSeek = {key:bindingKey(),ms:ref.time_ms};
  bindVideo();
  applySeek();
  renderCandidateBox();
}
function applySeek() {
  if (!pendingSeek || pendingSeek.key!==bindingKey() || video.readyState<1) return;
  const ms=pendingSeek.ms; pendingSeek=null; liveFrameTime=null;
  video.currentTime = Math.min(video.duration,Math.max(0,ms/1000));
}
function currentTimeMs() {
  if (!media() || video.readyState<2 || video.seeking) throw Error("원본 영상을 연 뒤 장면이 표시될 때 기록하세요.");
  const lastValid = Math.min(Math.ceil(video.duration*1000)-1,(media().duration_ms ?? Infinity)-1);
  return Math.max(0, Math.min(lastValid, Math.round((liveFrameTime ?? video.currentTime)*1000)));
}
function capture() {
  const when=currentTimeMs(), part=media(), fps=numberOrNull(part.fps);
  video.pause();
  const ref = {media_id:mediaId,time_ms:when};
  if (fps) ref.frame = frameIndex(fps);
  if (el("allow-photo").checked && part.export_allowed === true) {
    if (!video.videoWidth || !video.videoHeight) throw Error("프레임을 읽을 수 없습니다.");
    const canvas=document.createElement("canvas");
    const ratio=Math.min(1,720/video.videoWidth);
    canvas.width=Math.round(video.videoWidth*ratio); canvas.height=Math.max(1,Math.round(video.videoHeight*ratio));
    canvas.getContext("2d").drawImage(video,0,0,canvas.width,canvas.height);
    ref.photo_data_url=canvas.toDataURL("image/jpeg",0.72);
    ref.export_allowed=true;
    if(ref.photo_data_url.length>540000) throw Error("캡처가 너무 큽니다. 사진 없이 장면 참조만 저장하세요.");
  }
  const duplicate=evidence.findIndex(e=>e.media_id===mediaId && e.time_ms===when);
  if(duplicate<0) evidence.push(ref);
  else if(ref.photo_data_url) evidence[duplicate]=ref;
  renderEvidence();
}
function renderEvidence() {
  el("capture-info").textContent = editing ? "기록 수정 · "+editing : "수동 관측 · "+(run()?.asset_id || "관로 미선택");
  const chips=el("chips"); chips.replaceChildren();
  for (const [index,e] of evidence.entries()) {
    const group=node("span");
    group.append(button((e.photo_data_url?"사진 ":"장면 ")+time(e.time_ms),()=>jump(e),"근거 장면으로 이동"),
      button("×",()=>{evidence.splice(index,1);renderEvidence();},"근거 연결 제거"));
    chips.append(group);
  }
  el("save-obs").textContent=editing?"수정 저장":"관측 저장";
}
function resetEditor() {
  editing=null; staleDraft=false; evidence=[]; el("observation-form").reset();
  renderEvidence(); renderLedger();
}
function editObservation(o) {
  resetEditor(); editing=o.id;
  evidence=(o.evidence || []).map(e=>({...e}));
  for (const [field,key] of Object.entries({"code":"code","distance":"distance_m","grade":"grade","category":"category","unit":"unit_id","group":"group_id","series":"series_role","clock-from":"clock_from","clock-to":"clock_to","notes":"notes","quadrant":"quadrant","defect-depth":"defect_depth_m"})) {
    el(field).value=o[key] ?? "";
  }
  renderEvidence(); renderLedger();
  if (evidence[0]) jump(evidence[0]);
  el("code").focus({preventScroll:true});
}
function actor() {
  if (!trim("operator")) throw Error("판독자 이름을 입력하세요.");
  return trim("operator");
}
// crypto.randomUUID exists only in secure contexts (https or localhost); on the office
// network the workbench is plain http, so build a v4 UUID from getRandomValues instead.
const uuid = () => crypto.randomUUID ? crypto.randomUUID() :
  ([1e7]+-1e3+-4e3+-8e3+-1e11).replace(/[018]/g, c => (c ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> c / 4).toString(16));
const uniqueId = prefix => prefix + "-" + uuid();
async function saveObservation() {
  if (staleDraft && editing) throw Error("서버의 최신 관측 기록을 다시 열어 수정하세요.");
  if (!run() || !trim("code")) throw Error("주행과 관측 코드를 지정하세요.");
  if (!evidence.length) capture();
  const payload = {id:editing || uniqueId("obs"), run_id:runId, actor:actor(), code:trim("code"), evidence};
  if (editing) {
    const previous=state.observations[editing];
    for (const field of ["unit_ids","rule_version","raw_distance","source_ref","inspection_id","mapping_status","structure_score","operation_score"]) {
      if (has(previous,field)) payload[field]=previous[field];
    }
  }
  if(trim("grade")) {
    const previousGrade=state.observations?.[editing]?.grade;
    payload.grade=(previousGrade!==undefined && String(previousGrade)===trim("grade")) ? previousGrade : trim("grade");
  }
  for (const [field,key] of Object.entries({distance:"distance_m","clock-from":"clock_from","clock-to":"clock_to","defect-depth":"defect_depth_m"})) {
    const n=numberOrNull(el(field).value); if(n!==null) payload[key]=n;
  }
  for (const [field,key] of Object.entries({category:"category",unit:"unit_id",group:"group_id",series:"series_role",notes:"notes",quadrant:"quadrant"})) {
    if(trim(field)) payload[key]=trim(field);
  }
  await action("save_observation",payload);
  resetEditor(); setLedger("observations"); notice("관측 기록을 저장했습니다.");
  if (document.activeElement && el("observation-form").contains(document.activeElement)) document.activeElement.blur();
}

function estimateDistance(nowMs) {
  // Piecewise-linear guess between distances already recorded on this video. The camera
  // stops and reverses, so this is only a starting value for the reader to correct.
  const r=run(); if(!r) throw Error("주행을 먼저 선택하세요.");
  const media=r.media || []; const index=media.findIndex(m=>m.id===mediaId);
  const anchors=[];
  if(index===0) anchors.push([0,0]);
  for (const o of Object.values(state.observations || {})) {
    if (o.run_id!==runId || typeof o.distance_m!=="number" || o.id===editing) continue;
    for (const e of o.evidence || []) if (e.media_id===mediaId) anchors.push([e.time_ms,Math.abs(o.distance_m)]);
  }
  const duration=media[index]?.duration_ms;
  if (index===media.length-1 && typeof r.distance_m==="number" && duration) anchors.push([duration,Math.abs(r.distance_m)]);
  anchors.sort((a,b)=>a[0]-b[0]);
  if (anchors.length<2) throw Error("추정에는 이 영상에 거리 기록 2개 이상(또는 주행 총거리와 영상 길이)이 필요합니다.");
  let lo=anchors[0], hi=anchors[anchors.length-1];
  for (let i=0;i<anchors.length-1;i++) if (anchors[i][0]<=nowMs && nowMs<=anchors[i+1][0]) {lo=anchors[i];hi=anchors[i+1];break;}
  if (nowMs<lo[0]||nowMs>hi[0]) throw Error("현재 시각이 기록된 거리 범위 밖입니다.");
  const value = hi[0]===lo[0] ? lo[1] : lo[1]+(hi[1]-lo[1])*(nowMs-lo[0])/(hi[0]-lo[0]);
  return Math.round(value*100)/100;
}
el("estimate-distance").addEventListener("click",()=>safely(async()=>{
  const value=estimateDistance(Math.round(video.currentTime*1000)||0);
  el("distance").value=value;
  notice("추정 거리 "+value+" m를 넣었습니다. 화면의 거리 표시로 확인하세요.");
}));

function renderInterval() {
  const spans=(state.reviewed_intervals || []).filter(v=>v.run_id===runId && v.media_id===mediaId);
  const sorted=spans.map(v=>[v.start_ms,v.end_ms]).sort((a,b)=>a[0]-b[0]);
  let total=0,last=0;
  for(const [start,end] of sorted){total+=Math.max(0,end-Math.max(start,last));last=Math.max(last,end);}
  el("interval-summary").textContent = intervalStart===null ?
    (spans.length?"확인한 길이 "+time(total):"확인 처리된 구간 없음") :
    time(intervalStart)+"부터 · 종료점으로 이동하세요";
  el("interval-save").disabled=intervalStart===null;
}
function setLedger(name) {
  selectedLedger=name;
  for(const b of document.querySelectorAll("[data-ledger]")) b.setAttribute("aria-pressed",String(b.dataset.ledger===name));
  renderLedger();
}
function proposalBox(candidate) {
  const box = candidate?.proposal?.bbox;
  return Array.isArray(box) && box.length === 4 && box.every(n => Number.isFinite(n) && n >= 0 && n <= 1) &&
    box[2] > box[0] && box[3] > box[1] ? box : null;
}
function candidateEvidence(candidate) {
  return candidate?.evidence?.find(e => e.media_id === mediaId);
}
function renderCandidateBox() {
  const overlay = el("candidate-box");
  overlay.hidden = true;
  const ref = candidateEvidence(boxedCandidate), box = proposalBox(boxedCandidate);
  if (!ref || !box || boxedCandidate.run_id !== runId || ref.media_id !== mediaId ||
      !video.paused || video.seeking || !video.videoWidth || !video.videoHeight || video.readyState < 2 ||
      Math.abs(video.currentTime-ref.time_ms/1000) > 0.01) return;
  const scale = Math.min(video.clientWidth/video.videoWidth, video.clientHeight/video.videoHeight);
  if (!scale) return;
  const width = video.videoWidth*scale, height = video.videoHeight*scale;
  overlay.style.left = ((video.clientWidth-width)/2+box[0]*width)+"px";
  overlay.style.top = ((video.clientHeight-height)/2+box[1]*height)+"px";
  overlay.style.width = ((box[2]-box[0])*width)+"px";
  overlay.style.height = ((box[3]-box[1])*height)+"px";
  overlay.hidden = false;
}
function candidateDescription(c) {
  const p = c.proposal || {}, box = proposalBox(c);
  const ref = candidateEvidence(c);
  const source = c.model_version === "synthetic-fixture-1" ? "미리 입력한 합성 예시" : c.model_version;
  const detail = [source, Number.isFinite(p.score) && "검출 점수 "+p.score.toFixed(3),
    box && "정규화 범위 (좌·상·우·하) "+box.map(n=>n.toFixed(3)).join(", "),
    ref && ref.media_id+" "+time(ref.time_ms),
    named(c.decision || c.status || "pending")];
  return detail.filter(Boolean).join(" · ");
}
function clockText(o) {
  if (o.clock_from == null && o.clock_to == null) return "";
  return [o.clock_from, o.clock_to].filter(v => v != null).join("–");
}
function grid(columns, rows) {
  const table = node("table", null, "grid"), colgroup = node("colgroup"), head = node("tr");
  for (const [label, cls] of columns) {
    const col = node("col"); if (cls) col.className = cls; colgroup.append(col);
    head.append(node("th", label));
  }
  const thead = node("thead"); thead.append(head);
  const tbody = node("tbody"); tbody.append(...rows);
  table.append(colgroup, thead, tbody);
  return table;
}
function gridRow(cells, open, current) {
  const row = node("tr");
  row.tabIndex = 0;
  if (current) row.className = "current";
  for (const cell of cells) {
    if (cell instanceof Node) row.append(cell);
    else { const [text, cls] = Array.isArray(cell) ? cell : [cell]; row.append(node("td", text ?? "", cls)); }
  }
  row.addEventListener("click", event => { if (!event.target.closest("button")) safely(open); });
  row.addEventListener("keydown", event => {
    if (event.key === "Enter" && event.target === row && !event.defaultPrevented) { event.preventDefault(); safely(open); }
  });
  return row;
}
const firstTime = item => item.evidence?.[0]?.time_ms ?? Infinity;
function ledgerObservations() {
  return values(state.observations).filter(o=>o.run_id===runId)
    .sort((a,b)=>firstTime(a)-firstTime(b) || (a.distance_m ?? Infinity)-(b.distance_m ?? Infinity));
}
function renderLedger() {
  const observations=ledgerObservations();
  const candidates=values(state.candidates).filter(c=>c.run_id===runId && c.evidence?.some(e=>e.media_id===mediaId));
  el("obs-count").textContent=String(observations.length); el("cand-count").textContent=candidateCountText(candidates);
  el("run-count").textContent=String(videoEntries().length);
  const list=el("ledger-content"); list.replaceChildren();
  el("triage-bar").hidden = selectedLedger!=="candidates";
  if(selectedLedger==="observations") {
    if(!observations.length) { list.append(empty("아직 이 주행의 관측 기록이 없습니다.")); return; }
    const rows = observations.map(o => {
      const first=o.evidence?.[0];
      const row = gridRow([
        [first ? time(first.time_ms) : "—", "mono"],
        [o.distance_m==null ? "미상" : Number(o.distance_m).toFixed(2), "num"],
        o.code || o.id, o.grade ?? "", [clockText(o), "mono"], o.notes || ""
      ], () => editObservation(o), o.id === editing);
      row.title = [o.id, o.unit_id && "본 "+o.unit_id, o.notes].filter(Boolean).join(" · ");
      row.dataset.observation = o.id;
      return row;
    });
    list.append(grid([["시각","c-time"],["거리 m","c-dist"],["코드","c-code"],["등급","c-grade"],["시계","c-clock"],["메모",""]], rows));
  } else if(selectedLedger==="runs") {
    renderRunList(list);
  } else {
    renderCandidateTriage(list, candidates);
  }
}
function openCandidate(c) {
  candidateId=c.id; el("candidate-form").reset(); el("candidate-fields").replaceChildren();
  const needsCode = c.kind === "defect" && c.proposal?.code === "REVIEW";
  el("candidate-detail").textContent=[needsCode && "검토 영역 · 결함 유형 미분류",c.id,candidateDescription(c),c.raw_text].filter(Boolean).join(" · ");
  const hint = el("candidate-guidance");
  hint.hidden = !needsCode;
  hint.textContent = needsCode ? "원본에서 결함 유형을 확인해 수정 후 채택하고 실제 관측 코드를 입력하세요. 결함이 없으면 기각하고 판단이 어려우면 보류할 수 있습니다." : "";
  el("candidate-adopt").disabled = needsCode;
  el("candidate-decision").value = needsCode ? "modify" : "adopt";
  if(c.kind==="ocr") {
    for(const [key,val] of Object.entries(c.proposal || {})) {
      const group=node("div"), label=node("label",null,"checkbox");
      const chk=node("input"); chk.type="checkbox";chk.dataset.ocrKey=key;
      label.append(chk,document.createTextNode(key+" · "+String(val)));
      const input=node("input");input.type="text";input.dataset.ocrValue=key;input.value=String(val);input.setAttribute("aria-label",key+" 수정값");
      group.append(label,input);el("candidate-fields").append(group);
    }
  } else {
    const label=node("label",needsCode ? "판독자가 확인한 실제 관측 코드" : "제안 코드 / 수정 코드"), input=node("input");
    input.id="candidate-code";input.value=needsCode ? "" : c.proposal?.code || "";
    if (needsCode) input.placeholder="확인한 결함의 관측 코드";
    label.append(input);
    el("candidate-fields").append(label);
  }
  el("candidate-dialog").showModal();
}
async function decideCandidate() {
  const c=state.candidates[candidateId], decision=el("candidate-decision").value;
  if (c.kind === "defect" && c.proposal?.code === "REVIEW" && decision === "adopt") {
    throw Error("결함 유형이 미분류입니다. 수정 후 채택을 선택하고 실제 관측 코드를 입력하세요.");
  }
  const payload={id:c.id,decision,actor:actor()};
  if(c.kind==="ocr" && ["adopt","modify"].includes(decision)) {
    payload.fields=[...el("candidate-fields").querySelectorAll("input[type=checkbox]:checked")].map(i=>i.dataset.ocrKey);
    if(!payload.fields.length) throw Error("채택할 OCR 항목을 선택하세요.");
    if(decision==="modify") {
      payload.changes={};
      for(const i of el("candidate-fields").querySelectorAll("input[data-ocr-value]")) {
        const key=i.dataset.ocrValue;if(!payload.fields.includes(key)) continue;
        if(typeof c.proposal[key]==="number") {
          const value=numberOrNull(i.value); if(value===null) throw Error(key+"에 숫자를 입력하세요.");
          payload.changes[key]=value;
        } else payload.changes[key]=i.value;
      }
    }
  } else if(c.kind!=="ocr" && decision==="modify") {
    const code=trim("candidate-code");if(!code) throw Error("수정 코드를 입력하세요.");
    if (code.toUpperCase() === "REVIEW") throw Error("검토 영역을 채택하려면 실제 관측 코드를 입력하세요.");
    payload.changes={code};
  }
  await action("decide_candidate",payload);el("candidate-dialog").close();notice("후보 판단을 저장했습니다.");
  advanceTriage(c.id);
}
function renderAssets() {
  const table=node("table"), head=node("tr");
  for(const name of ["시설 ID","종류","재질·단면","연장","설치 / 준공"]) head.append(node("th",name));
  const thead=node("thead");thead.append(head);table.append(thead);
  const tbody=node("tbody");
  for(const a of values(state.assets)) {
    const row=node("tr");
    for(const val of [a.id,a.kind==="manhole"?"맨홀":"관로",[a.material,a.shape].filter(Boolean).join(" · "),
      a.length_m==null?"미상":a.length_m+" m",[a.installed_on || "미상",a.completed_on || "미상"].join(" / ")]) row.append(node("td",val || "미상"));
    tbody.append(row);
  }
  table.append(tbody); const wrap=node("div",null,"table-wrap");wrap.append(table);
  el("asset-table").replaceChildren(values(state.assets).length?wrap:empty("등록된 자산이 없습니다."));
  const select = el("history-asset");
  options(select, values(state.assets).map(asset => [asset.id, asset.id]), select.value, "등록된 시설 없음");
  if (!el("page-assets").hidden) renderAssetHistory();
  const src=el("sources");src.replaceChildren();
  for(const [id,s] of Object.entries(state.sources || {})) {
    const versions=Object.keys(s.versions || {});src.append(record(id,"판본 "+(versions.join(", ") || "—"),[]));
  }
  if(!values(state.sources).length) src.append(empty("등록된 원본이 없습니다."));
}
async function renderAssetHistory() {
  const request = ++assetHistoryRequest;
  const id = el("history-asset").value;
  const output = el("asset-history");
  if (!id) {
    output.replaceChildren(empty("조회할 시설이 없습니다."));
    return;
  }
  output.replaceChildren(empty("검사 이력을 불러오는 중입니다."));
  try {
    const summary = await jsonRequest(endpoint+"/assets/"+encodeURIComponent(id)+"/summary");
    if (request !== assetHistoryRequest) return;
    const dates = node("dl", null, "asset-dates");
    for (const [label, value] of [
      ["마지막 검사일", summary.latest_surveyed_on],
      ["마지막 전 구간 조사일", summary.latest_complete_surveyed_on],
      ["승인된 검사의 최근 조사일", summary.latest_approved_surveyed_on],
      ["최근 승인 처리일 (UTC)", summary.latest_approved_on]
    ]) {
      const pair = node("div");
      pair.append(node("dt", label), node("dd", value || "기록 없음"));
      dates.append(pair);
    }
    output.replaceChildren(dates);
  } catch (error) {
    if (request === assetHistoryRequest) output.replaceChildren(empty(error.message), button("다시 조회", renderAssetHistory));
  }
}
const kstDateTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
});
function auditTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : kstDateTime.format(date)+" KST";
}
function renderReleases() {
  const records=values(state.releases);
  const drafts=records.filter(r=>r.status==="submitted");
  options(el("submission"),drafts.map(r=>[r.id,r.id+" · "+(r.submitted_by || r.actor || "")]),el("submission").value,"검수 대기 판본 없음");
  const list=el("releases");list.replaceChildren();
  for(const r of records.slice().reverse()) {
    const actions=[];
    if(["approved","conditional","conditionally_approved"].includes(r.status)){
      const a=node("a","납품 ZIP","button-link");a.href=endpoint+"/releases/"+encodeURIComponent(r.id)+"/export";a.download="";actions.push(a);
      const report=node("a","조사 보고서","button-link");report.href=endpoint+"/releases/"+encodeURIComponent(r.id)+"/survey-report";report.target="_blank";report.rel="noopener";actions.push(report);
    }
    const profile = Array.from(el("scoring-profile").options || []).find(p => p.value === r.scoring_profile);
    const description = [
      named(r.status), r.revision && "판본 "+r.revision,
      [r.submitted_by, r.submitted_at && auditTime(r.submitted_at)].filter(Boolean).join(" / "),
      [r.decided_by || r.approved_by, (r.decided_at || r.approved_at) && auditTime(r.decided_at || r.approved_at)].filter(Boolean).join(" / "),
      r.scoring_profile && (profile?.textContent || r.scoring_profile)+" · 본별 등급 "+(r.scored_units?.length || 0)+"건",
      r.reason, r.review_gaps?.length ? "검토 사항 "+r.review_gaps.join(", ") : ""
    ].filter(Boolean).join(" · ");
    list.append(record(r.id,description,actions));
  }
  if(!records.length) list.append(empty("검수를 제출하면 여기에 판본과 처리 결과가 표시됩니다."));
}
for(const b of document.querySelectorAll("[data-page]")) b.addEventListener("click",()=>setPage(b.dataset.page));
for(const b of document.querySelectorAll("[data-ledger]")) b.addEventListener("click",()=>setLedger(b.dataset.ledger));
el("project-name").textContent=projectId;
el("intake-link").href="/intake?project="+encodeURIComponent(projectId);
el("map-link").href="/map?project="+encodeURIComponent(projectId);
el("history-asset").addEventListener("change",renderAssetHistory);
el("run").addEventListener("change",()=>{
  runId=el("run").value;mediaId="";pendingSeek=null;resetEditor();populateSelectors();renderLedger();renderInterval();
});
el("media").addEventListener("change",()=>{mediaId=el("media").value;pendingSeek=null;bindVideo();renderLedger();});
el("video-file").addEventListener("change",()=>{const file=el("video-file").files[0];el("video-file").value="";safely(()=>bindLocalFile(file));});
el("analyze").addEventListener("click",()=>safely(startInference));
el("prev-frame").addEventListener("click",()=>stepFrame(-1));el("next-frame").addEventListener("click",()=>stepFrame(1));
video.addEventListener("loadedmetadata",applySeek);
video.addEventListener("loadeddata",renderTransport);video.addEventListener("timeupdate",renderTransport);
video.addEventListener("seeking",()=>{liveFrameTime=null;renderCandidateBox();});
for (const event of ["seeked","play","pause","resize"]) video.addEventListener(event,renderCandidateBox);
window.addEventListener("resize",renderCandidateBox);
video.addEventListener("error",()=>{
  if(!video.getAttribute("src"))return;
  el("video-empty").hidden=false;el("video-empty").textContent="이 영상을 재생할 수 없습니다. 등록된 파일과 브라우저의 코덱 지원을 확인하세요.";
});
if ("requestVideoFrameCallback" in video) {
  function presented(_now, frame) { liveFrameTime=frame.mediaTime;renderTransport();video.requestVideoFrameCallback(presented); }
  video.requestVideoFrameCallback(presented);
}
el("capture").addEventListener("click",()=>safely(capture));
el("new-obs").addEventListener("click",resetEditor);
el("interval-start").addEventListener("click",()=>safely(()=>{intervalStart=currentTimeMs();renderInterval();}));
el("interval-save").addEventListener("click",()=>safely(async()=>{
  if(intervalStart===null) throw Error("시작점을 먼저 지정하세요.");
  // At playback end, use the exclusive endpoint instead of the last frame's start time.
  const end=video.ended?Math.round(video.duration*1000):currentTimeMs();
  if(end<=intervalStart) throw Error("시작점 뒤의 종료점을 선택하세요.");
  await action("mark_reviewed",{run_id:runId,media_id:mediaId,start_ms:intervalStart,end_ms:end,actor:actor()});
  intervalStart=null;renderInterval();notice("선택한 구간을 검토 완료로 기록했습니다.");
}));
el("observation-form").addEventListener("submit",e=>{e.preventDefault();safely(saveObservation);});
el("close-dialog").addEventListener("click",()=>el("candidate-dialog").close());
el("candidate-form").addEventListener("submit",e=>{
  e.preventDefault();
  decideCandidate().catch(error=>{
    const hint=el("candidate-guidance");hint.textContent=error.message;hint.hidden=false;
  });
});
function scoringInput(text, selected) {
  if (!text) return selected ? {scoring_profile:selected} : {};
  let data;
  try { data = JSON.parse(text); }
  catch { throw Error("본별 등급 JSON의 괄호와 따옴표를 확인하세요."); }
  const rows = Array.isArray(data) ? data : data?.scored_units;
  const embedded = Array.isArray(data) ? null : data?.scoring_profile;
  if (!Array.isArray(rows)) throw Error("본별 행 배열 또는 scored_units 배열을 포함하는 JSON을 입력하세요.");
  if (selected && embedded && selected !== embedded) throw Error("선택한 기준판과 JSON의 scoring_profile이 다릅니다.");
  const profile = selected || embedded;
  if (profile && !Array.from(el("scoring-profile").options).some(p => p.value === profile)) {
    throw Error("지원하는 공개 기준판을 선택하세요.");
  }
  if (rows.length && !profile) throw Error("본별 등급을 산정한 공개 기준판을 선택하세요.");
  return profile ? {scoring_profile:profile, scored_units:rows} : {scored_units:rows};
}
el("score-file").addEventListener("change",()=>safely(async()=>{
  const file = el("score-file").files[0];
  if (!file) return;
  const request = ++scoreFileRequest;
  readingScores = true;
  el("submit-release").disabled = true;
  try {
    const text = (await file.text()).replace(/^\uFEFF/, "");
    if (request !== scoreFileRequest) return;
    el("scored-units").value = text;
    notice("본별 등급 파일을 불러왔습니다. 제출 전에 내용을 확인하세요.");
  } finally {
    if (request === scoreFileRequest) {
      el("score-file").value = "";
      el("submit-release").disabled = false;
      readingScores = false;
    }
  }
}));
el("run-validation").addEventListener("click",()=>safely(async()=>{
  const response = await fetch(endpoint+"/validation");
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "판독 점검을 실행하지 못했습니다.");
  const list = el("validation-list");
  list.replaceChildren();
  const names = {error:"오류", warning:"경고", info:"참고"};
  for (const issue of data.issues) {
    const item = document.createElement("li");
    item.className = "issue-"+issue.level;
    item.textContent = "["+names[issue.level]+"] "+issue.observation_id+" ("+issue.code+"): "+issue.message;
    list.append(item);
  }
  notice("판독 점검: 오류 "+data.counts.error+"건, 경고 "+data.counts.warning+"건, 참고 "+data.counts.info+"건");
}));
el("propose-grades").addEventListener("click",()=>safely(async()=>{
  const response = await fetch(endpoint+"/grade-proposal");
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "등급 제안을 만들지 못했습니다.");
  if (!data.scored_units.length) throw Error("본 식별자와 구조·운영 점수가 있는 관측이 없습니다.");
  el("scoring-profile").value = data.scoring_profile;
  el("scored-units").value = JSON.stringify(data.scored_units.map(({structure_score,operation_score,...row})=>row), null, 2);
  scoreFileRequest++; readingScores = false;
  notice("본 "+data.scored_units.length+"개의 등급을 제안했습니다. 검수 후 제출하세요."
    + (Object.keys(data.series_filled_units||{}).length ? " 연속결함 "+Object.keys(data.series_filled_units).length+"건의 중간 본에 점수를 채웠습니다." : "")
    + (Object.keys(data.auto_assigned_units||{}).length ? " 위치와 본 길이로 본 번호를 정한 관측 "+Object.keys(data.auto_assigned_units).length+"건이 있습니다(이음부 위 결함은 직접 확인)." : "")
    + (data.unassigned_scored_observations.length ? " 본 식별자가 없는 점수 관측 "+data.unassigned_scored_observations.length+"건은 제외했습니다." : ""));
}));
el("scored-units").addEventListener("input",()=>{
  scoreFileRequest++;
  readingScores = false;
  el("score-file").value = "";
  el("submit-release").disabled = false;
});
el("submission-form").addEventListener("submit",e=>{e.preventDefault();safely(async()=>{
  if (readingScores) throw Error("파일을 불러온 뒤 제출하세요.");
  const id=uniqueId("review");
  const scoring=scoringInput(trim("scored-units"),el("scoring-profile").value);
  await action("submit_review",{id,actor:trim("submitter"),...scoring});el("submission").value=id;
  notice("제출 판본을 생성했습니다.");
});});
el("decision-form").addEventListener("submit",e=>{e.preventDefault();safely(async()=>{
  if(!el("submission").value) throw Error("검수 대기 판본이 없습니다.");
  const decision=el("decision").value, reason=trim("review-reason");
  if(decision!=="approve" && !reason) throw Error("검수 사유를 입력하세요.");
  await action("decide_review",{id:el("submission").value,actor:trim("reviewer"),role:"reviewer",decision,reason,
    confirmed_groups:trim("confirmed-groups").split(",").map(s=>s.trim()).filter(Boolean)});
  notice("검수 결정을 기록했습니다.");
});});
window.addEventListener("pagehide",event=>{
  if(!event.persisted) for(const f of localFiles.values()) URL.revokeObjectURL(f.url);
});
safely(async()=>{
  const data=await jsonRequest(endpoint);
  updateProject(data);renderEvidence();
});
void loadModel();

// 현장 보고서에서 쓰는 이상항목 이름과 사업 코드표를 코드 입력 목록으로 제공한다.
const FIELD_ITEMS = {
  "이음부이탈":"관로","이음부단차":"관로","균열원주":"관로","균열길이":"관로","변형":"관로","침하":"관로",
  "침입수":"관로","파손":"관로","표면손상":"관로","연결관돌출":"관로","토사퇴적":"관로",
  "조사시작(순주행)":"상태","조사시작(역주행)":"상태","조사시작(맨홀)":"상태","조사완료(맨홀)":"상태",
  "조사중단":"상태","곡관":"상태","이음부(접합부)존재":"상태"
};
function renderCodeOptions() {
  const list = el("code-options"); if (!list) return;
  const labels = (typeof state !== "undefined" && state && state.code_labels) || {};
  const rows = [...Object.entries(labels).map(([code,row]) => [code, "("+row.facility+") "+row.label]),
                ...Object.entries(FIELD_ITEMS).map(([name,facility]) => [name, "("+facility+")"])];
  list.replaceChildren(...rows.map(([value,label]) => { const o=document.createElement("option"); o.value=value; o.label=label; return o; }));
}
el("code").addEventListener("change", () => {
  const code = el("code").value.trim();
  const labels = (typeof state !== "undefined" && state && state.code_labels) || {};
  const facility = labels[code]?.facility || FIELD_ITEMS[code];
  if (facility === "상태" && !el("category").value) el("category").value = "status";
});
renderCodeOptions();

// Reading shortcuts (field programs are driven from the keyboard while the video plays).
// Ignored while typing in a field, except Ctrl/Cmd+Enter (save) and Esc (leave the field).
// Enter inside any field of the one-row form submits it through the form's own submit button.
function stepObservation(delta) {
  const list = ledgerObservations();
  if (!list.length) return;
  setLedger("observations");
  const at = list.findIndex(o => o.id === editing);
  const next = list[Math.max(0, Math.min(list.length-1, at < 0 ? (delta > 0 ? 0 : list.length-1) : at+delta))];
  editObservation(next);
  document.activeElement?.blur();
  el("ledger-content").querySelector("tr.current")?.scrollIntoView({block:"nearest"});
}
document.addEventListener("keydown",e=>{
  if (el("page-work").hidden || el("candidate-dialog").open) return;
  if (e.target.closest?.("#triage-bar input")) return;
  const typing=/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
  if ((e.ctrlKey||e.metaKey) && e.key==="Enter") {
    if (el("observation-form").offsetParent!==null) { e.preventDefault(); el("observation-form").requestSubmit(); }
    return;
  }
  if (e.key==="Escape" && typing) { e.preventDefault(); e.target.blur(); return; }
  if (typing || e.altKey || e.ctrlKey || e.metaKey) return;
  const key=e.key.length===1 ? e.key.toLowerCase() : e.key;
  if (key==="n") { e.preventDefault(); resetEditor(); el("code").focus(); return; }
  if (selectedLedger==="candidates" && triageKey(e, key)) return;
  if (selectedLedger==="runs" && (key==="j" || key==="k")) { e.preventDefault(); stepVideo(key==="j" ? 1 : -1); return; }
  if (key==="j" || key==="k") { e.preventDefault(); stepObservation(key==="j" ? 1 : -1); return; }
  if (key==="a") { e.preventDefault(); setLedger("candidates"); return; }
  if (key==="v") { e.preventDefault(); setLedger("runs"); el("ledger-content").querySelector("tr.current")?.focus(); return; }
  if (key==="l") { e.preventDefault(); setLedger("observations"); return; }
  if (e.key==="PageDown" || e.key==="PageUp") { e.preventDefault(); stepVideo(e.key==="PageDown" ? 1 : -1); return; }
  if (key==="m") { e.preventDefault(); const more=document.querySelector(".entry-more"); more.open=!more.open; if (more.open) el("group").focus(); return; }
  if (key==="/") { e.preventDefault(); el("code").focus(); return; }
  if (!video.src) return;
  if (key===" ") { e.preventDefault(); video.paused ? video.play() : video.pause(); }
  else if (key==="ArrowLeft" || key==="ArrowRight") {
    e.preventDefault();
    const sign=key==="ArrowLeft"?-1:1;
    if (e.shiftKey) video.currentTime=Math.max(0,Math.min(video.duration||0,video.currentTime+sign*5));
    else if (!el("prev-frame").disabled) stepFrame(sign);
    else video.currentTime=Math.max(0,video.currentTime+sign*0.1);
  }
  else if (key==="c") { e.preventDefault(); el("capture").click(); }
  else if (key==="d") { e.preventDefault(); el("estimate-distance").click(); }
  else if (key==="i") { e.preventDefault(); el("interval-start").click(); }
  else if (key==="o") { e.preventDefault(); if (!el("interval-save").disabled) el("interval-save").click(); }
}, true);
