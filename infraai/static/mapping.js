/* Intake page extension. All edits share the page's selected project and revision. */
(() => {
  const host = document.querySelector("main #data-entry");
  const intake = window.infraaiIntake;
  if (!host || !intake) return;

  const panel = document.createElement("details");
  panel.id = "mapping-panel";
  panel.className = "panel";
  panel.innerHTML = `
    <summary>원본 열 매핑</summary>
    <label>저장된 매핑 판본<select id="mapping-saved"></select></label>
    <form id="mapping-definition">
      <div class="fields">
        <label>매핑 ID<input name="mapping_id" required placeholder="예: 관로대장"></label>
        <label>매핑 판본<input name="version" required placeholder="예: 2026-01"></label>
      </div>
      <label>원본 열 → 논리 필드 (JSON)<textarea name="columns" required rows="3"
        placeholder='{"관로번호":"pipe_id","관경_mm":"diameter","관종":"material"}'></textarea></label>
      <div class="fields">
        <label>원본 열 단위 (선택)<textarea name="units" rows="2" placeholder='{"관경_mm":"mm"}'></textarea></label>
        <label>원문 코드 → 해석값 (선택)<textarea name="raw_codes" rows="2"
          placeholder='{"관종":{"01":"콘크리트"}}'></textarea></label>
      </div>
      <button type="submit">매핑 판본 저장</button>
    </form>
    <form id="mapping-preview">
      <fieldset>
        <legend>저장한 판본으로 한 행 미리보기</legend>
        <label>입력 방식<select name="mode"><option value="sample">예시 값</option><option value="source">반입한 원본 행</option></select></label>
        <label id="mapping-values">열별 예시 값 (JSON)<textarea name="values" required rows="3"
          placeholder='{"관로번호":"00017","관경_mm":450,"관종":"01"}'></textarea></label>
        <div id="mapping-locator" class="fields" hidden>
          <label>원본 판본<select name="source_version"></select></label>
          <label>원본 표<input name="source_table" placeholder="예: 관로"></label>
          <label>행 ID<input name="source_row" placeholder="예: 1"></label>
        </div>
        <button type="submit" class="secondary">필드별 결과 보기</button>
      </fieldset>
    </form>
    <div id="mapping-result" aria-live="polite"></div>`;
  host.append(panel);
  const style = document.createElement("style");
  style.textContent = `
    #mapping-panel{margin-top:18px}
    #mapping-panel summary{cursor:pointer;color:#25413b;font-weight:650}
    #mapping-panel form,#mapping-panel label,#mapping-panel form button{margin-top:12px}
    #mapping-panel textarea{width:100%;box-sizing:border-box;font:14px/1.5 monospace;color:inherit;border:1px solid #b6c7c3;border-radius:6px;padding:9px;resize:vertical}
    #mapping-result{overflow:auto} #mapping-result table{border-collapse:collapse;width:100%;font-size:14px}
    #mapping-result th,#mapping-result td{text-align:left;vertical-align:top;border-bottom:1px solid #d5dfdd;padding:7px;overflow-wrap:anywhere}
  `;
  document.head.append(style);

  const saved = panel.querySelector("#mapping-saved");
  const definition = panel.querySelector("#mapping-definition");
  const preview = panel.querySelector("#mapping-preview");
  const output = panel.querySelector("#mapping-result");
  let project = null;

  function populate(select, choices, prompt) {
    const selected = select.value;
    select.replaceChildren(new Option(prompt, ""));
    for (const [id, version] of choices) {
      select.add(new Option(id + " · " + version, JSON.stringify([id, version])));
    }
    if ([...select.options].some(option => option.value === selected)) select.value = selected;
  }

  function refresh() {
    const state = intake.getSnapshot()?.state;
    if (!state) return;
    if (project !== intake.getProject()) {
      project = intake.getProject();
      definition.reset();
      preview.reset();
      saved.value = "";
      output.replaceChildren();
      updateMode();
    }
    const versions = objects => Object.entries(objects || {}).flatMap(([id, entry]) =>
      Object.keys(entry.versions || {}).map(version => [id, version]));
    populate(saved, versions(state.mappings), "새 매핑 작성");
    populate(preview.elements.source_version, versions(state.sources), "원본 판본 선택");
  }

  function updateMode() {
    const source = preview.elements.mode.value === "source";
    panel.querySelector("#mapping-values").hidden = source;
    panel.querySelector("#mapping-locator").hidden = !source;
    preview.elements.values.required = !source;
    for (const field of ["source_version", "source_table", "source_row"]) {
      preview.elements[field].required = source;
    }
    output.replaceChildren();
  }

  function objectInput(field, optional) {
    const text = field.value.trim();
    if (!text && optional) return undefined;
    try {
      const val = JSON.parse(text);
      if (val !== null && typeof val === "object" && !Array.isArray(val)) return val;
    } catch { /* Show the same label for a parse or object-shape error. */ }
    throw new Error(field.labels[0].firstChild.textContent.trim() + " 입력은 JSON 객체여야 합니다.");
  }

  saved.addEventListener("change", () => {
    output.replaceChildren();
    definition.reset();
    if (!saved.value) return;
    const [id, version] = JSON.parse(saved.value);
    const record = intake.getSnapshot().state.mappings[id].versions[version];
    definition.elements.mapping_id.value = id;
    definition.elements.version.value = version;
    for (const name of ["columns", "units", "raw_codes"]) {
      definition.elements[name].value = record[name] ? JSON.stringify(record[name], null, 2) : "";
    }
  });

  definition.addEventListener("submit", event => {
    event.preventDefault();
    intake.task(async () => {
      const id = definition.elements.mapping_id.value.trim();
      const version = definition.elements.version.value.trim();
      if (!id || !version) throw new Error("매핑 ID와 판본을 입력하세요.");
      const payload = {id, version, columns: objectInput(definition.elements.columns)};
      for (const key of ["units", "raw_codes"]) {
        const value = objectInput(definition.elements[key], true);
        if (value) payload[key] = value;
      }
      await intake.action("save_mapping", payload);
      saved.value = JSON.stringify([id, version]);
      output.replaceChildren();
      intake.notice(id + " · " + version + " 매핑 판본을 저장했습니다.");
    });
  });

  function render(result) {
    const table = document.createElement("table");
    const header = table.createTHead().insertRow();
    for (const heading of ["원본 열", "논리 필드", "원본값", "해석값", "단위", "상태"]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = heading;
      header.append(th);
    }
    const caption = table.createCaption();
    caption.textContent = result.id + " · " + result.version;
    const body = table.createTBody();
    const statuses = {missing:"열 없음", null:"NULL", blank:"공란", original:"원문 유지", decoded:"코드 해석", unknown_code:"코드 미확인"};
    for (const [logical, field] of Object.entries(result.fields)) {
      const row = body.insertRow();
      const raw = field.present ? JSON.stringify(field.raw_value) : "—";
      const mapped = field.present && field.status !== "unknown_code" ? JSON.stringify(field.mapped_value) : "—";
      for (const value of [field.source_column, logical, raw, mapped, field.unit || "—", statuses[field.status] || field.status]) {
        row.insertCell().textContent = value;
      }
    }
    output.replaceChildren(table);
    if (result.unmapped_columns.length) {
      const message = document.createElement("p");
      message.textContent = "미연결 원본 열 · " + result.unmapped_columns.join(", ");
      output.append(message);
    }
  }

  preview.addEventListener("submit", event => {
    event.preventDefault();
    output.replaceChildren();
    intake.task(async () => {
      if (!saved.value) throw new Error("미리 볼 매핑 판본을 먼저 저장하거나 선택하세요.");
      const [id, version] = JSON.parse(saved.value);
      const payload = {id, version};
      if (preview.elements.mode.value === "source") {
        const [source_id, sourceVersion] = JSON.parse(preview.elements.source_version.value);
        payload.source = {source_id, version:sourceVersion, table:preview.elements.source_table.value.trim(),
                          row_id:preview.elements.source_row.value.trim()};
      } else {
        payload.values = objectInput(preview.elements.values);
      }
      const result = await intake.action("map_source_row", payload);
      render(result);
      intake.notice("저장된 " + id + " · " + version + " 판본으로 대조했습니다.");
    });
  });
  preview.elements.mode.addEventListener("change", updateMode);
  preview.addEventListener("input", () => output.replaceChildren());
  window.addEventListener("infraai-intake-snapshot", refresh);
  updateMode();
  refresh();
})();
