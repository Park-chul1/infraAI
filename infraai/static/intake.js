/* Same-origin worker for files too large to hash in a single Web Crypto buffer. */
const HASH_CHUNK = 4 * 1024 * 1024;
const roundConstants = new Uint32Array([
  0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
  0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
  0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
  0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
  0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
  0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
  0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
  0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
]);
const rotateRight = (n, bits) => (n >>> bits) | (n << (32 - bits));
function hashBlocks(bytes, hash, words) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  for (let offset = 0; offset < bytes.length; offset += 64) {
    for (let i = 0; i < 16; i++) words[i] = view.getUint32(offset + 4 * i);
    for (let i = 16; i < 64; i++) {
      const x = words[i - 15], y = words[i - 2];
      const s0 = rotateRight(x, 7) ^ rotateRight(x, 18) ^ (x >>> 3);
      const s1 = rotateRight(y, 17) ^ rotateRight(y, 19) ^ (y >>> 10);
      words[i] = words[i - 16] + s0 + words[i - 7] + s1;
    }
    let [a, b, c, d, e, f, g, h] = hash;
    for (let i = 0; i < 64; i++) {
      const s1 = rotateRight(e, 6) ^ rotateRight(e, 11) ^ rotateRight(e, 25);
      const t1 = (h + s1 + ((e & f) ^ (~e & g)) + roundConstants[i] + words[i]) >>> 0;
      const s0 = rotateRight(a, 2) ^ rotateRight(a, 13) ^ rotateRight(a, 22);
      const t2 = s0 + ((a & b) ^ (a & c) ^ (b & c));
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    hash[0] += a; hash[1] += b; hash[2] += c; hash[3] += d;
    hash[4] += e; hash[5] += f; hash[6] += g; hash[7] += h;
  }
}

async function hashStream(file, progress) {
  const hash = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
  const words = new Uint32Array(64);
  let tail = new Uint8Array(0);
  for (let offset = 0; offset < file.size; offset += HASH_CHUNK) {
    const bytes = new Uint8Array(await file.slice(offset, offset + HASH_CHUNK).arrayBuffer());
    const full = bytes.length - bytes.length % 64;
    hashBlocks(bytes.subarray(0, full), hash, words);
    if (full < bytes.length) tail = bytes.slice(full);
    progress(Math.floor(100 * (offset + bytes.length) / file.size));
  }
  const padding = new Uint8Array(tail.length < 56 ? 64 : 128);
  padding.set(tail);
  padding[tail.length] = 0x80;
  new DataView(padding.buffer).setBigUint64(padding.length - 8, BigInt(file.size) * 8n);
  hashBlocks(padding, hash, words);
  return Array.from(hash, v => v.toString(16).padStart(8, "0")).join("");
}

if (typeof document === "undefined") {
  self.onmessage = async ({data: file}) => {
    try {
      const sha256 = await hashStream(file, progress => self.postMessage({progress}));
      self.postMessage({sha256});
    } catch (error) { self.postMessage({error: error.message}); }
  };
} else {
  window.infraaiDigestFile = async (file, progress = () => {}) => {
    if (file.size <= HASH_CHUNK && globalThis.crypto?.subtle) {
      const buffer = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      progress(100);
      return Array.from(new Uint8Array(buffer), v => v.toString(16).padStart(2, "0")).join("");
    }
    return new Promise((resolve, reject) => {
      const worker = new Worker("/static/intake.js");
      worker.onerror = () => { worker.terminate(); reject(new Error("영상 지문을 계산하지 못했습니다.")); };
      worker.onmessage = ({data}) => {
        if ("progress" in data) { progress(data.progress); return; }
        worker.terminate();
        if (data.error) reject(new Error(data.error));
        else resolve(data.sha256);
      };
      worker.postMessage(file);
    });
  };
  if (document.getElementById("project-form")) startIntake();
}

function startIntake() {
  const byId = id => document.getElementById(id);
  const sourceForm = byId("source"), assetForm = byId("asset"), runForm = byId("run");
  const projectForm = byId("project-form");
  let project = "", snapshot = null, busy = false;

  function notice(message, error = false) {
    byId("status").textContent = message;
    byId("status").classList.toggle("error", error);
  }

  const endpoint = id => "/api/projects/" + encodeURIComponent(id);
  async function request(url, method = "GET", body = null) {
    const response = await fetch(url, {
      method, headers: {"Content-Type":"application/json"},
      body: body === null ? null : JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || data.message || String(response.status));
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function showProject(id, value) {
    project = id;
    snapshot = value;
    byId("current-project").textContent = id;
    const state = snapshot.state;
    const assets = Object.keys(state.assets || {}), runs = Object.keys(state.runs || {});
    const sources = Object.entries(state.sources || {});
    byId("counts").textContent = '원본 ' + sources.length + '종 · 시설 ' + assets.length + '개 · 주행 ' + runs.length + '건';
    const info = state.project_info || {};
    for (const input of byId("info").elements) if (input.name) input.value = info[input.name] || "";
    const selectAsset = runForm.elements.asset_id, selected = selectAsset.value;
    selectAsset.replaceChildren(new Option(assets.length ? "시설 선택" : "시설을 먼저 등록하세요", ""));
    assets.forEach(key => selectAsset.add(new Option(key, key)));
    selectAsset.value = assets.includes(selected) ? selected : "";
    for (const form of [assetForm, runForm]) {
      const select = form.elements.source_version, current = select.value;
      select.replaceChildren(new Option("선택 안 함", ""));
      for (const [sid, source] of sources) for (const v of Object.keys(source.versions || {})) {
        select.add(new Option(sid + " · " + v, JSON.stringify([sid, v])));
      }
      select.value = Array.from(select.options).some(option => option.value === current) ? current : "";
    }
    byId("workspace").href = "/?project=" + encodeURIComponent(id);
    byId("data-entry").hidden = false;
    const url = new URL(location.href);
    url.searchParams.set("project", id);
    history.replaceState(null, "", url);
    window.dispatchEvent(new Event("infraai-intake-snapshot"));
  }

  async function action(name, payload) {
    const data = await request(endpoint(project) + "/actions/" + name, "POST", {
      expected_revision: snapshot.revision, payload
    });
    showProject(project, data);
    return data.result;
  }

  async function task(fn) {
    if (busy) return;
    busy = true;
    const buttons = Array.from(document.querySelectorAll("button"));
    buttons.forEach(button => { button.disabled = true; });
    try { await fn(); }
    catch (error) {
      let description = error.message;
      if (error.status === 409 && project) {
        try { showProject(project, await request(endpoint(project))); } catch { /* Keep original error. */ }
        description += " · 현재 판본을 확인하고 다시 시도하세요.";
      }
      notice(description, true);
    } finally {
      busy = false;
      buttons.forEach(button => { button.disabled = false; });
    }
  }

  function switchTab(name) {
    for (const form of [byId("info"), sourceForm, assetForm, runForm]) form.hidden = form.getAttribute("id") !== name;
    document.querySelectorAll("[data-tab]").forEach(button => {
      button.setAttribute("aria-pressed", String(button.dataset.tab === name));
    });
  }
  document.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => switchTab(b.dataset.tab));

  async function openProject(create) {
    const id = projectForm.elements.project.value.trim();
    if (!id) throw new Error("사업 ID를 입력하세요.");
    if (project !== id) {
      project = "";
      snapshot = null;
      byId("data-entry").hidden = true;
      window.dispatchEvent(new Event("infraai-intake-snapshot"));
      byId("workspace").href = "/";
      [sourceForm, assetForm, runForm].forEach(form => form.reset());
      setSourceFormat();
      byId("selected-media").replaceChildren();
    }
    let body = {id};
    if (create === "derive") {
      const from = projectForm.elements.copy_project.value.trim();
      if (!from || from === id) throw new Error("복사할 원래 사업 ID와 다른 새 사업 ID를 입력하세요.");
      body = {id, copy_from:{project:from, phase:projectForm.elements.copy_phase.value}};
    }
    const value = create ? await request("/api/projects", "POST", body) : await request(endpoint(id));
    showProject(id, value);
    notice(create === "derive" ? "원래 사업의 대장과 사업 정보를 복사해 새 사업을 만들었습니다." :
      create ? "새 사업을 만들었습니다." : "사업을 열었습니다.");
  }
  projectForm.onsubmit = e => { e.preventDefault(); const name = e.submitter?.name;
    task(() => openProject(name === "derive" ? "derive" : name === "create")); };

  function locator(form) {
    const selected = form.elements.source_version.value;
    const table = form.elements.source_table.value.trim(), row_id = form.elements.source_row.value.trim();
    if (!selected && !table && !row_id) return null;
    if (!selected || !table || !row_id) throw new Error("원본 판본·표·행 ID를 함께 입력하세요.");
    const [source_id, version] = JSON.parse(selected);
    return {source_id, version, table, row_id};
  }
  function reportImport(result) {
    if (result.status === "conflict") {
      const detail = result.issues.slice(0, 8).map(i => [i.table, i.row_id, i.reason].filter(Boolean).join(" / ")).join("\n");
      throw new Error("원본 충돌이 격리됐습니다. 판본과 행 연결을 확인하세요.\n" + detail);
    }
    return result.status === "unchanged" ? "동일한 원본 판본이 이미 있습니다." : result.row_count + "개 행을 등록했습니다.";
  }
  function setSourceFormat() {
    const csv = sourceForm.elements.format.value === "csv", fields = byId("csv-fields");
    fields.hidden = fields.disabled = !csv;
    sourceForm.elements.packet.accept = csv ? ".csv,text/csv" : ".json,application/json";
    byId("sample").hidden = csv;
  }
  sourceForm.elements.format.onchange = () => {
    sourceForm.elements.packet.value = "";
    setSourceFormat();
  };
  sourceForm.onsubmit = e => { e.preventDefault(); task(async () => {
    const file = sourceForm.elements.packet.files[0];
    if (sourceForm.elements.format.value === "csv") {
      if (!file || !file.size || file.size > 512 * 1024) throw new Error("1바이트 이상 512 KiB 이하의 CSV 파일을 선택하세요.");
      const data = new Uint8Array(await file.arrayBuffer()), parts = [];
      for (let i = 0; i < data.length; i += 8192) parts.push(String.fromCharCode(...data.subarray(i, i + 8192)));
      const payload = {filename:file.name, file_base64:btoa(parts.join(""))};
      for (const key of ["source_id", "version", "table", "encoding"]) payload[key] = sourceForm.elements[key].value;
      notice(reportImport(await action("import_csv_packet", payload)));
      return;
    }
    let packet;
    try { packet = JSON.parse(await file.text()); } catch { throw new Error("UTF-8 JSON 파일을 확인하세요."); }
    if (!packet || typeof packet !== "object" || Array.isArray(packet)) throw new Error("원본 패킷은 JSON 객체여야 합니다.");
    const sha256 = await window.infraaiDigestFile(file);
    const result = await action("import_packet", {...packet, packet_file:{filename:file.name, sha256, size_bytes:file.size}});
    notice(reportImport(result));
  }); };
  byId("sample").onclick = () => {
    const sample = {source_id:"register-example",version:"1",rows:[{table:"관로",row_id:"1",values:{관로번호:"00017",관종:"흄관",관경_mm:450}}]};
    const url = URL.createObjectURL(new Blob([JSON.stringify(sample, null, 2)], {type:"application/json"}));
    const link = document.createElement("a"); link.href = url; link.download = "source-example.json"; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  function number(form, name) {
    const input = form.elements[name];
    if (input.value === "") return null;
    const n = input.valueAsNumber;
    if (!Number.isFinite(n)) throw new Error("유효한 숫자를 입력하세요.");
    return n;
  }

  assetForm.onsubmit = e => { e.preventDefault(); task(async () => {
    const f = assetForm, id = f.elements.id.value.trim(), kind = f.elements.kind.value;
    if (!id || Object.hasOwn(snapshot.state.assets, id)) throw new Error("새 시설 ID를 입력하세요. 기존 시설과 같은 ID입니다.");
    const payload = {id, kind};
    for (const name of ["material","shape","installed_on","completed_on","upstream_node","downstream_node",
      "facility_class","sewer_type","treatment_area","drainage_area","drainage_subarea","location",
      "manhole_type","invert","size","ladder","addr_sido","addr_gugun","addr_dong","addr_jibun","addr_rest",
      "drainage_system"]) {
      if (f.elements[name].value.trim()) payload[name] = f.elements[name].value.trim();
    }
    for (const name of ["length_m","depth_m","diameter_mm","width_mm","height_mm","unit_length_m"]) {
      const n = number(f, name);
      if (n !== null) {
        if (n <= 0) throw new Error("시설의 측정값은 양수로 입력하고, 미확인 값은 비워 두세요.");
        payload[name] = n;
      }
    }
    for (const name of ["lat","lon","burial_years","manhole_el"]) { const n = number(f, name); if (n !== null) payload[name] = n; }
    for (const name of ["structure_grade","operation_grade"]) {
      const n = number(f, name);
      if (n === null) continue;
      if (kind !== "manhole") throw new Error("관로 등급은 본별 등급으로 산정합니다. 상태등급 칸은 맨홀에만 입력하세요.");
      if (!Number.isInteger(n) || n < 1 || n > 5) throw new Error("맨홀 상태등급은 1~5의 정수입니다.");
      payload[name] = n;
    }
    if (kind === "manhole" && payload.length_m || kind === "pipe" && payload.depth_m) throw new Error("연장은 관로, 깊이는 맨홀에 입력하세요.");
    if (payload.shape === "circular" && (payload.width_mm || payload.height_mm) || payload.shape === "box" && payload.diameter_mm)
      throw new Error("단면 종류와 치수 단위를 확인하세요.");
    const source = locator(f); if (source) payload.source = source;
    await action("save_asset", payload);
    f.reset(); runForm.elements.asset_id.value = id;
    notice("시설 " + id + " 등록 완료. 영상 주행에서 이 시설을 선택할 수 있습니다.");
  }); };

  function getDuration(file) {
    return new Promise(resolve => {
      const video = document.createElement("video"), url = URL.createObjectURL(file);
      function finish() {
        clearTimeout(timer);
        const ms = Math.round(1000 * video.duration);
        video.onloadedmetadata = null; video.onerror = null;
        video.removeAttribute("src"); video.load(); URL.revokeObjectURL(url);
        resolve(Number.isFinite(ms) && ms > 0 ? ms : null);
      }
      const timer = setTimeout(finish, 8000);
      video.onloadedmetadata = finish; video.onerror = finish;
      video.preload = "metadata"; video.src = url;
    });
  }
  function unreadableDistances(text, distance) {
    if (!text.trim()) return [];
    let intervals;
    try { intervals = JSON.parse(text); } catch { throw new Error("판독 불가 구간은 [[2,5]] 형식으로 입력하세요."); }
    if (!Array.isArray(intervals) || intervals.some(pair => !Array.isArray(pair) || pair.length !== 2 ||
      !pair.every(Number.isFinite) || pair[0] < 0 || pair[0] >= pair[1] ||
      (distance !== null && pair[1] > Math.abs(distance)))) {
      throw new Error("각 구간에 이동 거리 범위 안의 [시작, 끝]을 입력하세요. 끝은 시작보다 커야 합니다.");
    }
    return intervals;
  }

  runForm.elements.video.onchange = () => {
    const items = Array.from(runForm.elements.video.files, file => {
      const item = document.createElement("li");
      item.textContent = file.name;
      return item;
    });
    byId("selected-media").replaceChildren(...items);
  };
  runForm.onsubmit = e => { e.preventDefault(); task(async () => {
    const f = runForm, files = Array.from(f.elements.video.files), id = f.elements.id.value.trim();
    const payload = {
      id, asset_id:f.elements.asset_id.value, inspection_id:f.elements.inspection_id.value.trim(),
      surveyed_on:f.elements.surveyed_on.value || null, direction:f.elements.direction.value,
      distance_m:number(f,"distance_m"), origin_known:f.elements.origin_known.checked,
      media:[]
    };
    if (!id || !payload.inspection_id || !payload.asset_id) throw new Error("시설·조사 회차·주행 ID를 입력하세요.");
    if (payload.origin_known && payload.direction === "unknown") throw new Error("방향을 확인한 뒤 거리계 영점을 지정하세요.");
    payload.unreadable = unreadableDistances(f.elements.unreadable.value, payload.distance_m);
    for (const name of ["stop_reason","incomplete_note","surveyor","purpose","report_id","contractor"]) {
      const value = f.elements[name].value.trim();
      if (value) payload[name] = value;
    }
    if (!files.length || files.some(file => !file.size)) throw new Error("비어 있지 않은 영상 파일을 선택하세요.");
    const ref = locator(f), fps = number(f, "fps"), exportAllowed = f.elements.photo_allowed.checked;
    if (fps !== null && fps <= 0) throw new Error("FPS는 양수를 입력하거나 비워 두세요.");
    const manifest = {source_id:"local-media/" + id, version:"1", rows:[]}, digests = new Set();
    for (const [index, file] of files.entries()) {
      const [sha256, duration_ms] = await Promise.all([
        window.infraaiDigestFile(file, n => notice("영상 " + (index + 1) + "/" + files.length + " SHA-256 확인 중 · " + n + "%")),
        getDuration(file)
      ]);
      if (digests.has(sha256)) throw new Error("동일한 영상이 두 번 선택되었습니다. 분할 영상 목록을 확인하세요.");
      digests.add(sha256);
      const medium = {id:"sha256-" + sha256, filename:file.name, size_bytes:file.size, sha256,
        fps, duration_ms, mime_type:file.type || null, export_allowed:exportAllowed,
        rights:exportAllowed ? "local-review-and-photo-export" : "local-review-only"};
      manifest.rows.push({table:"media", row_id:medium.id, values:{...medium, run_id:id, asset_id:payload.asset_id}});
      medium.source = {source_id:manifest.source_id, version:manifest.version, table:"media", row_id:medium.id};
      payload.media.push(medium);
    }
    payload.source = ref || payload.media[0].source;
    const result = await action("register_run", {manifest, run:payload});
    if (result.status === "conflict") throw new Error("이미 등록한 주행과 파일이 다릅니다. 새 주행 ID를 입력하세요.");
    reportImport(result);
    f.reset(); byId("selected-media").replaceChildren();
    const saved = result.status === "unchanged" ? " · 동일한 주행이 이미 등록됐습니다." : " 등록 완료.";
    notice("주행 " + id + saved + " 영상 " + files.length + "개를 판독 작업대에서 연결하세요." +
      (payload.media.some(m => m.duration_ms === null) ? " 읽을 수 없는 재생시간은 미확인으로 보관했습니다." : ""));
  }); };

  const infoForm = byId("info");
  infoForm.onsubmit = e => { e.preventDefault(); task(async () => {
    const payload = {};
    for (const input of infoForm.elements) if (input.name) payload[input.name] = input.value.trim();
    await action("save_project_info", payload);
    notice("사업 정보를 저장했습니다. 다음 제출 판본부터 보고서에 반영됩니다.");
  }); };

  window.infraaiIntake = {action, task, notice, getSnapshot: () => snapshot, getProject: () => project};
  const initial = new URLSearchParams(location.search).get("project");
  if (initial) { projectForm.elements.project.value = initial; task(() => openProject(false)); }
}
