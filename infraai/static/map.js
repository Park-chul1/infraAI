"use strict";
// Dependency-free slippy map: Web Mercator tiles served through /tiles/ plus an SVG overlay
// of the project's pipes (from → to manhole) and manholes.
(() => {
  const el = id => document.getElementById(id);
  const projectId = new URLSearchParams(location.search).get("project") || "demo";
  const endpoint = "/api/projects/" + encodeURIComponent(projectId);
  const TILE = 256;
  const view = { z: 7, cx: 0, cy: 0, w: 0, h: 0 };   // cx, cy = world pixel at map centre
  let providers = {}, base = "osm", minZoom = 0, maxZoom = 19;
  let data = { features: [], skipped: [], credits: {} }, revision = null;
  let selected = null;
  let risk = null, riskGrid = null;   // sinkhole layer, loaded on demand
  const GRADE_FILL = { 1: "#2f9e6e", 2: "#a6c94a", 3: "#f2c230", 4: "#f07c22", 5: "#d62828" };
  const failedTiles = new Set();   // do not hammer the upstream with tiles that already failed

  const svgNS = "http://www.w3.org/2000/svg";
  const world = z => TILE * 2 ** z;
  function project(lon, lat, z = view.z) {
    const s = Math.sin(Math.max(-85.0511, Math.min(85.0511, lat)) * Math.PI / 180);
    return [(lon + 180) / 360 * world(z), (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * world(z)];
  }
  function unproject(x, y, z = view.z) {
    const n = Math.PI - 2 * Math.PI * y / world(z);
    return [x / world(z) * 360 - 180, 180 / Math.PI * Math.atan(Math.sinh(n))];
  }
  const screen = ([lon, lat]) => { const [x, y] = project(lon, lat); return [x - view.cx + view.w / 2, y - view.cy + view.h / 2]; };
  function setCenter(lon, lat, z) {
    view.z = Math.max(minZoom, Math.min(maxZoom, Math.round(z)));
    [view.cx, view.cy] = project(lon, lat);
  }
  function zoomAt(delta, sx = view.w / 2, sy = view.h / 2) {
    const z = Math.max(minZoom, Math.min(maxZoom, view.z + delta));
    if (z === view.z) return;
    const [lon, lat] = unproject(view.cx + sx - view.w / 2, view.cy + sy - view.h / 2);
    const [px, py] = project(lon, lat, z);
    view.z = z; view.cx = px - (sx - view.w / 2); view.cy = py - (sy - view.h / 2);
    render();
  }

  function tileLayer(container, provider) {
    const z = view.z, n = 2 ** z;
    const x0 = Math.floor((view.cx - view.w / 2) / TILE), x1 = Math.floor((view.cx + view.w / 2) / TILE);
    const y0 = Math.max(0, Math.floor((view.cy - view.h / 2) / TILE)), y1 = Math.min(n - 1, Math.floor((view.cy + view.h / 2) / TILE));
    for (let ty = y0; ty <= y1; ty++) for (let tx = x0; tx <= x1; tx++) {
      const wx = ((tx % n) + n) % n;
      const src = `/tiles/${provider}/${z}/${wx}/${ty}`;
      if (failedTiles.has(src)) continue;
      const img = new Image();
      img.alt = "";
      img.src = src;
      img.style.left = Math.round(tx * TILE - view.cx + view.w / 2) + "px";
      img.style.top = Math.round(ty * TILE - view.cy + view.h / 2) + "px";
      img.onerror = () => { failedTiles.add(src); img.remove(); };
      container.append(img);
    }
  }
  function renderTiles() {
    const box = el("tiles");
    box.replaceChildren();
    const p = providers[base];
    if (!p || view.z < p.min_zoom) return;
    tileLayer(box, base);
    if (el("hybrid").checked && providers["vworld-hybrid"]?.available && base !== "vworld-base") tileLayer(box, "vworld-hybrid");
  }

  function svg(tag, attrs, parent) {
    const n = document.createElementNS(svgNS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    parent.append(n);
    return n;
  }
  function renderOverlay() {
    const layer = el("overlay");
    layer.replaceChildren();
    const pipes = data.features.filter(f => f.geometry.type === "LineString");
    const holes = data.features.filter(f => f.geometry.type === "Point");
    const ends = new Set(selected ? [selected.properties.upstream_node, selected.properties.downstream_node] : []);
    if (risk && riskGrid) for (const c of riskGrid.features) {
      if (c.properties.grade == null) continue;
      const pts = c.geometry.coordinates[0].map(screen);
      svg("path", { d: "M" + pts.map(p => p.map(v => v.toFixed(1)).join(",")).join("L") + "Z",
        class: "cell" + (c.properties.hotspot ? " hot" : ""), fill: GRADE_FILL[c.properties.grade], "fill-opacity": 0.28 }, layer);
    }
    for (const f of pipes) {
      const pts = f.geometry.coordinates.map(screen);
      const d = "M" + pts.map(p => p.map(v => v.toFixed(1)).join(",")).join("L");
      svg("path", { d, class: "pipe-halo" }, layer);
      const graded = risk ? " r" + (risk[f.properties.asset_id]?.grade || 0) : "";
      const line = svg("path", { d, class: "pipe" + graded + (f === selected ? " selected" : "") }, layer);
      const hit = svg("path", { d, class: "hit" }, layer);
      for (const n of [line, hit]) n.addEventListener("click", e => { e.stopPropagation(); select(f, false); });
      if (view.z >= 15 && f.properties.upstream_node) {
        // Flow-direction arrow at the middle of the longest vertex pair.
        let best = 0, a = pts[0], b = pts[1];
        for (let i = 1; i < pts.length; i++) { const l = Math.hypot(pts[i][0] - pts[i-1][0], pts[i][1] - pts[i-1][1]); if (l > best) { best = l; a = pts[i-1]; b = pts[i]; } }
        if (best > 30) {
          const angle = Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI;
          svg("path", { d: "M-6,-5L6,0L-6,5Z", class: "arrow",
            transform: `translate(${(a[0]+b[0])/2},${(a[1]+b[1])/2}) rotate(${angle})` }, layer);
        }
      }
      if (view.z >= 17) {
        const m = pts[Math.floor(pts.length / 2)];
        svg("text", { x: m[0] + 6, y: m[1] - 6 }, layer).textContent = f.properties.asset_id;
      }
    }
    if (risk) for (const e of riskEvents) {
      const [x, y] = screen([e.lon, e.lat]);
      svg("path", { d: `M${x},${y - 7}L${x + 6},${y + 5}L${x - 6},${y + 5}Z`, class: "event" }, layer);
    }
    for (const f of holes) {
      const [x, y] = screen(f.geometry.coordinates);
      if (x < -20 || y < -20 || x > view.w + 20 || y > view.h + 20) continue;
      const c = svg("circle", { cx: x, cy: y, r: view.z >= 16 ? 6 : 4, class: "manhole" + (ends.has(f.properties.asset_id) ? " end" : "") }, layer);
      c.addEventListener("click", e => { e.stopPropagation(); showManhole(f); });
      if (view.z >= 17 || ends.has(f.properties.asset_id)) svg("text", { x: x + 8, y: y + 4 }, layer).textContent = f.properties.asset_id;
    }
  }
  function renderScale() {
    const lat = unproject(view.cx, view.cy)[1];
    const mpp = 40075016.686 * Math.cos(lat * Math.PI / 180) / world(view.z);
    const target = mpp * 100;
    const step = [1, 2, 5].flatMap(m => [1, 10, 100, 1000, 10000, 100000].map(p => m * p)).sort((a, b) => a - b).filter(s => s <= target).pop() || 1;
    el("scale-bar").style.width = Math.round(step / mpp) + "px";
    el("scale-label").textContent = step >= 1000 ? step / 1000 + " km" : step + " m";
  }
  function renderAttribution() {
    const parts = [providers[base]?.attribution];
    if (el("hybrid").checked && providers["vworld-hybrid"]?.available) parts.push(providers["vworld-hybrid"].attribution);
    for (const c of Object.values(data.credits || {})) parts.push(`시설: ${c.provider} (${c.license})`);
    el("attribution").textContent = parts.filter(Boolean).join(" · ");
  }
  function render() {
    const r = el("map").getBoundingClientRect();
    view.w = r.width; view.h = r.height;
    renderTiles(); renderOverlay(); renderScale(); renderAttribution();
  }

  function fit(features) {
    const coords = features.flatMap(f => f.geometry.type === "Point" ? [f.geometry.coordinates] : f.geometry.coordinates);
    if (!coords.length) { setCenter(127.8, 36.3, 7); return render(); }
    const lons = coords.map(c => c[0]), lats = coords.map(c => c[1]);
    const w = el("map").clientWidth || 800, h = el("map").clientHeight || 600;
    let z = maxZoom;
    for (; z > minZoom; z--) {
      const [x0, y0] = project(Math.min(...lons), Math.max(...lats), z), [x1, y1] = project(Math.max(...lons), Math.min(...lats), z);
      if (x1 - x0 < w * 0.8 && y1 - y0 < h * 0.8) break;
    }
    setCenter((Math.min(...lons) + Math.max(...lons)) / 2, (Math.min(...lats) + Math.max(...lats)) / 2, Math.min(z, 19));
    render();
  }

  function dl(rows) {
    const list = document.createElement("dl");
    for (const [k, v] of rows) {
      if (v == null || v === "") continue;
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = k; dd.textContent = v; list.append(dt, dd);
    }
    return list;
  }
  const byId = id => data.features.find(f => f.properties.asset_id === id);
  const fmt = c => `${c[1].toFixed(6)}, ${c[0].toFixed(6)}`;
  function credit(p) { const c = data.credits?.[p.source_id]; return c ? `${c.provider} · ${c.license} · ${c.crs}에서 변환` : null; }
  function select(f, zoom = true) {
    selected = f;
    const p = f.properties, box = el("detail");
    const up = byId(p.upstream_node), down = byId(p.downstream_node);
    const coords = f.geometry.coordinates;
    const h = document.createElement("h3"); h.textContent = "관로 " + p.asset_id;
    const route = document.createElement("div"); route.className = "route";
    const a = document.createElement("b"), b = document.createElement("b");
    a.textContent = p.upstream_node || "시점 미상"; b.textContent = p.downstream_node || "종점 미상";
    route.append(a, " → ", b);
    box.replaceChildren(h, route, dl([
      ["연장", p.length_m != null ? `${p.length_m} m` : null], ["관경", p.diameter_mm != null ? `${p.diameter_mm} mm` : null],
      ["재질", p.material], ["설치", p.installed_on],
      ["시점 좌표", fmt(up ? up.geometry.coordinates : coords[0])],
      ["종점 좌표", fmt(down ? down.geometry.coordinates : coords[coords.length - 1])],
      ["자료 출처", credit(p)],
    ]));
    const r = risk?.[p.asset_id];
    if (r) {
      const h4 = document.createElement("h3"); h4.textContent = "싱크홀 위험";
      const facts = r.facts;
      const info = dl([
        ["등급", r.grade ? `${r.grade} · ${r.grade_name} (점수 ${r.score})` : "자료 부족으로 계산 안 함"],
        ["반영된 요인", `${Math.round(r.coverage * 100)}%`],
        ["최근 조사", facts.inspection_id ? `${facts.surveyed_on || "조사일 없음"} · 관측 ${facts.cctv?.observations ?? 0}건` : "조사 없음"],
        ["토사 유실 경로", facts.cctv?.soil_path_defects?.join(", ") || null],
        ["주변 함몰 이력", r.events_nearby?.length ? r.events_nearby.map(e => `${e.event_id}(${e.distance_m} m)`).join(", ") : null],
      ]);
      const drivers = document.createElement("ul"); drivers.className = "drivers";
      for (const d of r.drivers) { const li = document.createElement("li"); li.textContent = `${d.label} +${d.contribution}`; drivers.append(li); }
      box.append(h4, info, drivers);
      if (r.warning) { const w = document.createElement("p"); w.className = "warn"; w.textContent = r.warning; box.append(w); }
    }
    if (p.node_source === "snapped_digitized_order") {
      const w = document.createElement("p"); w.className = "warn";
      w.textContent = "시점·종점은 선형 끝에 놓인 맨홀로 자동 연결했고, 방향은 도면 작성 순서입니다. 현장에서 유하 방향을 확인하세요.";
      box.append(w);
    }
    if (zoom) fit([f, up, down].filter(Boolean)); else render();
  }
  function showManhole(f) {
    selected = null;
    const p = f.properties, box = el("detail");
    const h = document.createElement("h3"); h.textContent = "맨홀 " + p.asset_id;
    const linked = data.features.filter(x => x.properties.upstream_node === p.asset_id || x.properties.downstream_node === p.asset_id)
      .map(x => x.properties.asset_id + (x.properties.upstream_node === p.asset_id ? "(시점)" : "(종점)")).join(", ");
    box.replaceChildren(h, dl([["좌표(위도, 경도)", fmt(f.geometry.coordinates)], ["연결 관로", linked || "없음"], ["자료 출처", credit(p)]]));
    render();
  }

  async function request(path, method = "GET", body) {
    const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const json = await r.json();
    if (!r.ok) throw new Error(json.error || r.statusText);
    return json;
  }
  async function loadData(refit) {
    const [map, project] = await Promise.all([request(endpoint + "/map"), request(endpoint)]);
    data = map; revision = project.revision;
    el("asset-ids").replaceChildren(...data.features.map(f => { const o = document.createElement("option"); o.value = f.properties.asset_id; return o; }));
    el("skipped-count").textContent = data.skipped.length;
    el("skipped").replaceChildren(...data.skipped.map(s => { const li = document.createElement("li"); li.textContent = `${s.asset_id}: ${s.reason}`; return li; }));
    const pipes = data.features.filter(f => f.geometry.type === "LineString").length;
    el("status").textContent = `관로 ${pipes}개 · 맨홀 ${data.features.length - pipes}개 표시` + (data.skipped.length ? ` · 위치 미확정 ${data.skipped.length}건` : "");
    if (refit) fit(data.features); else render();
    if (el("risk-toggle").checked) await loadRisk();
  }

  let riskEvents = [];
  async function loadRisk() {
    if (!el("risk-toggle").checked) { risk = riskGrid = null; el("risk-legend").hidden = el("risk-note").hidden = true; return render(); }
    const cell = Number(el("risk-cell").value);
    const [report, cells] = await Promise.all([request(endpoint + "/sinkhole-risk"),
      cell ? request(endpoint + "/sinkhole-grid?cell_m=" + cell) : Promise.resolve({ features: [] })]);
    risk = Object.fromEntries(report.pipes.map(r => [r.asset_id, r]));
    riskGrid = cells;
    const project = await request(endpoint);
    riskEvents = Object.values(project.state.subsidence_events || {});
    const hot = cells.features.filter(c => c.properties.hotspot).length;
    el("risk-legend").hidden = el("risk-note").hidden = false;
    el("risk-note").textContent = `${report.notice} 조사 안 된 관로 ${report.uninspected}개, 함몰 이력 ${riskEvents.length}건` +
      (hot ? `, 핫스팟 격자 ${hot}개(점선)` : "") + ".";
    render();
  }

  async function init() {
    el("project-label").textContent = "사업: " + projectId;
    el("to-work").href = "/?project=" + encodeURIComponent(projectId);
    el("to-intake").href = "/intake?project=" + encodeURIComponent(projectId);
    const [basemap, catalog] = await Promise.all([request("/api/basemap"), request("/api/public-catalog")]);
    for (const p of basemap.providers) providers[p.id] = p;
    el("basemap").replaceChildren(...basemap.providers.filter(p => !p.overlay).map(p => {
      const o = document.createElement("option"); o.value = p.id; o.disabled = !p.available;
      o.textContent = p.label + (p.available ? "" : " — 인증키 필요"); return o;
    }));
    base = basemap.default; el("basemap").value = base;
    const missing = basemap.providers.find(p => !p.available);
    el("basemap-note").textContent = missing ? missing.reason : "";
    el("hybrid").disabled = !providers["vworld-hybrid"]?.available;
    el("hybrid").checked = providers["vworld-hybrid"]?.available || false;
    el("license").replaceChildren(...Object.entries(catalog.licenses).map(([k, v]) => { const o = document.createElement("option"); o.value = k; o.textContent = v; return o; }));
    el("catalog").replaceChildren(...catalog.sources.map(s => {
      const a = document.createElement("article");
      const t = document.createElement("strong"); t.textContent = s.name;
      const p = document.createElement("p"); p.className = "muted"; p.textContent = `${catalog.licenses[s.license]} — ${s.access}. ${s.note}`;
      a.append(t, p); return a;
    }));
    el("risk-toggle").checked = new URLSearchParams(location.search).get("risk") === "1";
    await loadData(true);
  }

  // Interaction
  const map = el("map");
  let drag = null;
  map.addEventListener("pointerdown", e => { if (e.button !== 0 || e.target.closest(".controls")) return; drag = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy, moved: false }; map.setPointerCapture(e.pointerId); });
  map.addEventListener("pointermove", e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    view.cx = drag.cx - dx; view.cy = drag.cy - dy; render();
  });
  map.addEventListener("pointerup", () => { drag = null; });
  map.addEventListener("wheel", e => { e.preventDefault(); const r = map.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 1 : -1, e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  map.addEventListener("dblclick", e => { const r = map.getBoundingClientRect(); zoomAt(1, e.clientX - r.left, e.clientY - r.top); });
  map.addEventListener("keydown", e => {
    const step = 80, keys = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (keys[e.key]) { view.cx += keys[e.key][0]; view.cy += keys[e.key][1]; render(); e.preventDefault(); }
    if (e.key === "+" || e.key === "=") zoomAt(1);
    if (e.key === "-") zoomAt(-1);
  });
  el("zoom-in").addEventListener("click", () => zoomAt(1));
  el("zoom-out").addEventListener("click", () => zoomAt(-1));
  el("fit").addEventListener("click", () => fit(data.features));
  el("basemap").addEventListener("change", e => { base = e.target.value; render(); });
  el("hybrid").addEventListener("change", render);
  const riskError = error => { el("status").className = "error"; el("status").textContent = error.message; };
  el("risk-toggle").addEventListener("change", () => loadRisk().catch(riskError));
  el("risk-cell").addEventListener("change", () => loadRisk().catch(riskError));
  el("search").addEventListener("change", e => {
    const f = byId(e.target.value.trim());
    if (!f) { el("status").textContent = "지도에 표시된 시설 중 해당 번호가 없습니다."; return; }
    if (f.geometry.type === "Point") { showManhole(f); fit([f]); } else select(f);
  });
  addEventListener("resize", render);

  el("import-form").addEventListener("submit", async e => {
    e.preventDefault();
    const form = new FormData(e.target), file = el("gis-file").files[0], status = el("import-status");
    status.className = ""; status.textContent = "반입 중…";
    try {
      const payload = Object.fromEntries([...form.entries()].filter(([, v]) => v !== ""));
      payload.filename = file.name;
      if (/\.csv$/i.test(file.name)) {
        const bytes = new Uint8Array(await file.arrayBuffer());
        let bin = ""; for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        payload.file_base64 = btoa(bin);
      } else {
        payload.geojson = JSON.parse(await file.text());
        delete payload.encoding;
      }
      const res = (await request(endpoint + "/actions/import_gis_assets", "POST", { expected_revision: revision, payload })).result;
      const lines = [`${res.status === "conflict" ? "충돌" : "완료"}: 시설 ${res.imported}건 반입, 자동 연결 관로 ${res.snapped_pipes || 0}건`];
      if (res.skipped?.length) lines.push(`건너뜀 ${res.skipped.length}건: ` + res.skipped.slice(0, 5).map(s => `${s.asset_id || s.row + "행"}(${s.reason})`).join(", "));
      if (res.conflicts?.length) lines.push(`기존 시설과 번호 충돌 ${res.conflicts.length}건: ` + res.conflicts.slice(0, 5).map(c => c.asset_id).join(", "));
      for (const w of res.warnings || []) lines.push("⚠ " + w);
      status.textContent = lines.join("\n");
      await loadData(true);
    } catch (error) {
      status.className = "error"; status.textContent = error.message;
    }
  });

  init().catch(error => { el("status").className = "error"; el("status").textContent = error.message; });
})();
