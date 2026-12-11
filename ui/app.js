/* Front-end controller for local_PMJ */

const UI = (() => {
  let tables = [];
  let activeTable = null;
  let reports = [];
  let journalEntries = [];

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function esc(s) {
    return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function fmtP(p) {
    if (p === null || p === undefined) return "—";
    const cls = p < 0.05 ? "sig-p" : "";
    const txt = p < 0.0001 ? "<.0001*" : p.toFixed(4);
    return `<span class="${cls}">${txt}</span>`;
  }

  function fmtNum(v) {
    if (v === null || v === undefined) return "—";
    if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(4);
    return esc(v);
  }

  // --- Initialization & Menus ---
  async function init() {
    setupMenus();
    setupFileInput();
    await refreshTablesList();
    await loadSamplesCatalog();
    await refreshJournal();
    if (tables.length > 0) {
      await selectTable(tables[0].id);
    }
  }

  function setupMenus() {
    document.querySelectorAll(".menu-btn[data-menu]").forEach(btn => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const id = "menu-" + btn.dataset.menu;
        const dd = document.getElementById(id);
        const wasOpen = dd.classList.contains("open");
        document.querySelectorAll(".dropdown").forEach(d => d.classList.remove("open"));
        if (!wasOpen) dd.classList.add("open");
      });
    });
    document.addEventListener("click", () => {
      document.querySelectorAll(".dropdown").forEach(d => d.classList.remove("open"));
    });
  }

  function setupFileInput() {
    const inp = document.getElementById("file-input");
    inp.addEventListener("change", async () => {
      const file = inp.files[0];
      if (!file) return;
      const content = await file.text();
      const ext = file.name.split(".").pop().toLowerCase();
      const name = file.name.replace(/\.[^.]+$/, "");
      try {
        const tbl = await api("/api/tables/import", {
          method: "POST",
          body: JSON.stringify({ name, format: ext, content }),
        });
        await refreshTablesList();
        await selectTable(tbl.id);
        switchTab("table");
      } catch (err) {
        alert("Import error: " + err.message);
      }
      inp.value = "";
    });
  }

  function triggerOpenFile() {
    document.getElementById("file-input").click();
  }

  async function loadSamplesCatalog() {
    const data = await api("/api/samples");
    const box = document.getElementById("samples-list");
    box.innerHTML = data.samples.map(s => `
      <div class="sample-item" onclick="UI.loadSample('${esc(s.filename)}')">
        <strong>${esc(s.filename)}</strong>
        <div style="font-size:12px;color:#64748b;margin-top:2px;">${esc(s.description)}</div>
      </div>
    `).join("");
  }

  async function loadSample(filename) {
    closeModal("sample-modal");
    const tbl = await api("/api/samples/load", {
      method: "POST",
      body: JSON.stringify({ filename }),
    });
    await refreshTablesList();
    await selectTable(tbl.id);
    switchTab("table");
  }

  async function refreshTablesList() {
    const data = await api("/api/tables");
    tables = data.tables;
    const ul = document.getElementById("tables-list");
    ul.innerHTML = tables.map(t => `
      <li class="${activeTable && activeTable.id === t.id ? "active" : ""}" onclick="UI.selectTable('${t.id}')">
        <span>${esc(t.name)}</span>
        <span style="margin-left:auto;font-size:11px;color:#64748b;">${t.n_rows}×${t.n_cols}</span>
      </li>
    `).join("");
  }

  async function selectTable(id) {
    activeTable = await api(`/api/tables/${id}`);
    renderSidebarColumns();
    renderTableGrid();
    await refreshTablesList();
  }

  function renderSidebarColumns() {
    if (!activeTable) return;
    const ul = document.getElementById("columns-list");
    const iconMap = { continuous: "Δ", ordinal: "▂", nominal: "▮" };
    ul.innerHTML = activeTable.columns.map(c => `
      <li>
        <span class="model-icon model-${c.modeling_type}" title="Click to cycle modeling type (${c.modeling_type})"
              onclick="UI.cycleModelingType('${esc(c.name)}', '${c.modeling_type}')">
          ${iconMap[c.modeling_type] || "▮"}
        </span>
        <span title="${c.formula ? "Formula: " + esc(c.formula) : ""}">${esc(c.name)}${c.formula ? " 𝑓" : ""}</span>
      </li>
    `).join("");

    const s = activeTable.summary;
    document.getElementById("row-summary").innerHTML =
      `Rows: <b>${s.n_rows}</b> | Cols: <b>${s.n_cols}</b><br/>Selected: <b>${s.n_selected}</b> | Excluded: <b>${s.n_excluded}</b>`;
    document.getElementById("active-table-title").textContent = `${activeTable.name} (${s.n_rows} rows × ${s.n_cols} cols)`;
  }

  async function cycleModelingType(colName, current) {
    const order = ["continuous", "ordinal", "nominal"];
    const next = order[(order.indexOf(current) + 1) % order.length];
    const res = await api(`/api/tables/${activeTable.id}/column_meta`, {
      method: "POST",
      body: JSON.stringify({ col_name: colName, modeling_type: next }),
    });
    activeTable = res.table;
    renderSidebarColumns();
  }

  async function applyRowAction(action, value) {
    if (!activeTable) return;
    const indices = activeTable.row_states
      .map((s, i) => (action === "excluded" && !value ? i : (s.selected ? i : -1)))
      .filter(i => i >= 0);
    if (indices.length === 0) {
      alert("Select one or more rows first using the checkboxes.");
      return;
    }
    activeTable = await api(`/api/tables/${activeTable.id}/row_states`, {
      method: "POST",
      body: JSON.stringify({ row_indices: indices, action, value }),
    });
    renderSidebarColumns();
    renderTableGrid();
  }

  function renderTableGrid() {
    if (!activeTable) return;
    const filter = (document.getElementById("table-filter").value || "").toLowerCase();
    const cols = activeTable.columns;
    let html = `<table class="data-grid"><thead><tr><th>#</th><th>Sel</th>`;
    cols.forEach(c => { html += `<th>${esc(c.name)}</th>`; });
    html += `</tr></thead><tbody>`;

    const maxRender = Math.min(activeTable.rows.length, 500);
    for (let r = 0; r < maxRender; r++) {
      const row = activeTable.rows[r];
      const st = activeTable.row_states[r];
      if (filter && !row.some(cell => String(cell ?? "").toLowerCase().includes(filter))) continue;
      const cls = [st.excluded ? "excluded" : "", st.selected ? "selected" : ""].join(" ").trim();
      html += `<tr class="${cls}"><td>${r + 1}${st.excluded ? " ⊘" : ""}</td>`;
      html += `<td><input type="checkbox" ${st.selected ? "checked" : ""} onchange="UI.toggleSelectRow(${r}, this.checked)" /></td>`;
      cols.forEach((c, ci) => {
        const val = row[ci] === null || row[ci] === undefined ? "" : row[ci];
        html += `<td contenteditable="true" onblur="UI.editCell(${r}, '${esc(c.name)}', this.textContent)">${esc(val)}</td>`;
      });
      html += `</tr>`;
    }
    html += `</tbody></table>`;
    if (activeTable.rows.length > maxRender) {
      html += `<div style="padding:8px;color:#64748b;font-size:12px;">Showing first ${maxRender} of ${activeTable.rows.length} rows (all rows are included in analyses).</div>`;
    }
    document.getElementById("grid-container").innerHTML = html;
  }

  async function toggleSelectRow(rowIdx, checked) {
    activeTable = await api(`/api/tables/${activeTable.id}/row_states`, {
      method: "POST",
      body: JSON.stringify({ row_indices: [rowIdx], action: "selected", value: checked }),
    });
    renderSidebarColumns();
    renderTableGrid();
  }

  async function editCell(rowIdx, colName, value) {
    activeTable = await api(`/api/tables/${activeTable.id}/cell`, {
      method: "POST",
      body: JSON.stringify({ row_idx: rowIdx, col_name: colName, value }),
    });
  }

  async function exportTable(fmt) {
    if (!activeTable) return;
    const res = await api(`/api/tables/${activeTable.id}/export`, {
      method: "POST",
      body: JSON.stringify({ format: fmt }),
    });
    const blob = new Blob([res.content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = res.filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  // --- Tabs & Modals ---
  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tabName));
    document.querySelectorAll(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + tabName));
  }

  function openModal(id) { document.getElementById(id).classList.add("open"); }
  function closeModal(id) { document.getElementById(id).classList.remove("open"); }

  function colOptionsHtml(filterType = null) {
    if (!activeTable) return "";
    return activeTable.columns
      .filter(c => !filterType || c.data_type === filterType)
      .map(c => `<option value="${esc(c.name)}">${esc(c.name)} (${c.modeling_type})</option>`)
      .join("");
  }

  function colChecklistHtml(idPrefix, defaultChecked = false, numericOnly = false) {
    if (!activeTable) return "";
    return `<div class="col-checklist">` + activeTable.columns
      .filter(c => !numericOnly || c.data_type === "numeric")
      .map((c, i) => `<label><input type="checkbox" name="${idPrefix}" value="${esc(c.name)}" ${defaultChecked && i < 3 ? "checked" : ""} /> ${esc(c.name)}</label>`)
      .join("") + `</div>`;
  }

  function getChecked(name) {
    return Array.from(document.querySelectorAll(`input[name="${name}"]:checked`)).map(el => el.value);
  }

  // --- Tables Transforms Dialog ---
  function openTransformModal(op) {
    if (!activeTable) return alert("Open a data table first.");
    const titleEl = document.getElementById("dialog-title");
    const bodyEl = document.getElementById("dialog-body");
    const submitBtn = document.getElementById("dialog-submit");

    const forms = {
      formula: {
        title: "New Formula Column",
        html: `
          <div class="form-field"><label>Column Name</label><input type="text" id="f-col" placeholder="e.g. Z_Score" /></div>
          <div class="form-field"><label>Formula (Python-safe AST: +, -, *, /, **, if_else, log, exp, sqrt, zscore)</label>
            <input type="text" id="f-expr" placeholder="e.g. zscore('Yield') or if_else(Yield >= 88, 'High', 'Low')" /></div>
          <div class="form-field"><label>Modeling Type</label>
            <select id="f-mtype"><option value="continuous">Continuous</option><option value="ordinal">Ordinal</option><option value="nominal">Nominal</option></select></div>`,
        run: async () => {
          const res = await api(`/api/tables/${activeTable.id}/column_meta`, {
            method: "POST",
            body: JSON.stringify({
              col_name: document.getElementById("f-col").value.trim(),
              formula: document.getElementById("f-expr").value.trim(),
              modeling_type: document.getElementById("f-mtype").value,
            }),
          });
          activeTable = res.table;
          renderSidebarColumns();
          renderTableGrid();
        },
      },
      summary: {
        title: "Tables → Summary",
        html: `
          <div class="form-field"><label>Group By Columns</label>${colChecklistHtml("sum-grp", false, false)}</div>
          <div class="form-field"><label>Statistics Columns (Numeric)</label>${colChecklistHtml("sum-stat", true, true)}</div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({ op: "summary", group_cols: getChecked("sum-grp"), stat_cols: getChecked("sum-stat"), stats: ["n", "mean", "std", "min", "max"] }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
      subset: {
        title: "Tables → Subset",
        html: `
          <div class="form-field"><label><input type="checkbox" id="sub-sel" /> Selected Rows Only</label></div>
          <div class="form-field"><label><input type="checkbox" id="sub-excl" checked /> Omit Excluded Rows</label></div>
          <div class="form-field"><label>Columns to Include</label>${colChecklistHtml("sub-cols", true, false)}</div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({
              op: "subset",
              selected_only: document.getElementById("sub-sel").checked,
              exclude_excluded: document.getElementById("sub-excl").checked,
              col_names: getChecked("sub-cols"),
            }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
      sort: {
        title: "Tables → Sort",
        html: `
          <div class="form-field"><label>Sort By</label><select id="sort-col">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>Order</label><select id="sort-asc"><option value="true">Ascending</option><option value="false">Descending</option></select></div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({ op: "sort", by_cols: [document.getElementById("sort-col").value], ascending: document.getElementById("sort-asc").value === "true" }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
      stack: {
        title: "Tables → Stack",
        html: `<div class="form-field"><label>Columns to Stack</label>${colChecklistHtml("stk-cols", true, false)}</div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({ op: "stack", stack_cols: getChecked("stk-cols") }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
      split: {
        title: "Tables → Split",
        html: `
          <div class="form-field"><label>Split By Column</label><select id="spl-by">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>Value Column</label><select id="spl-val">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>Group Columns</label>${colChecklistHtml("spl-grp", false, false)}</div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({
              op: "split",
              split_by_col: document.getElementById("spl-by").value,
              value_col: document.getElementById("spl-val").value,
              group_cols: getChecked("spl-grp"),
            }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
      transpose: {
        title: "Tables → Transpose",
        html: `<div class="form-field"><label>Row Label Column (optional)</label><select id="tr-lbl"><option value="">(None)</option>${colOptionsHtml()}</select></div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({ op: "transpose", label_col: document.getElementById("tr-lbl").value || null }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
      join: {
        title: "Tables → Join",
        html: `
          <div class="form-field"><label>Right Table</label>
            <select id="jn-right">${tables.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("")}</select></div>
          <div class="form-field"><label>Key Column Name</label><select id="jn-key">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>Join Type</label>
            <select id="jn-how"><option value="inner">Inner</option><option value="left">Left</option><option value="outer">Outer</option></select></div>`,
        run: async () => {
          const tbl = await api(`/api/tables/${activeTable.id}/transform`, {
            method: "POST",
            body: JSON.stringify({
              op: "join",
              right_table_id: document.getElementById("jn-right").value,
              key_col: document.getElementById("jn-key").value,
              how: document.getElementById("jn-how").value,
            }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
        },
      },
    };

    const cfg = forms[op];
    titleEl.textContent = cfg.title;
    bodyEl.innerHTML = cfg.html;
    submitBtn.onclick = async () => {
      try {
        await cfg.run();
        closeModal("dialog-modal");
      } catch (err) {
        alert(err.message);
      }
    };
    openModal("dialog-modal");
  }

  // --- Analyze / Graph / DOE Dialogs ---
  function openAnalyzeModal(platform) {
    if (platform !== "doe" && !activeTable) return alert("Open a data table first.");
    const titleEl = document.getElementById("dialog-title");
    const bodyEl = document.getElementById("dialog-body");
    const submitBtn = document.getElementById("dialog-submit");

    const configs = {
      distribution: {
        title: "Analyze → Distribution",
        html: `
          <div class="form-field"><label>Select Y Columns</label>${colChecklistHtml("dist-cols", true, false)}</div>
          <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
            <div class="form-field"><label>LSL (opt.)</label><input type="number" step="any" id="dist-lsl" /></div>
            <div class="form-field"><label>Target (opt.)</label><input type="number" step="any" id="dist-tgt" /></div>
            <div class="form-field"><label>USL (opt.)</label><input type="number" step="any" id="dist-usl" /></div>
          </div>`,
        run: async () => {
          const numOrNull = id => { const v = document.getElementById(id).value; return v === "" ? null : Number(v); };
          const payload = {
            table_id: activeTable.id,
            cols: getChecked("dist-cols"),
            lsl: numOrNull("dist-lsl"),
            target: numOrNull("dist-tgt"),
            usl: numOrNull("dist-usl"),
          };
          const res = await api("/api/analyze/distribution", { method: "POST", body: JSON.stringify(payload) });
          addReport("Distribution", `run_distribution(${JSON.stringify(payload)})`, renderDistribution(res));
        },
      },
      fit_y_by_x: {
        title: "Analyze → Fit Y by X",
        html: `
          <div class="form-field"><label>Y, Response</label><select id="fyx-y">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>X, Factor</label><select id="fyx-x">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>Polynomial Degree (Bivariate only)</label>
            <select id="fyx-deg"><option value="1">1 (Linear)</option><option value="2">2 (Quadratic)</option><option value="3">3 (Cubic)</option></select></div>`,
        run: async () => {
          const payload = {
            table_id: activeTable.id,
            y_col: document.getElementById("fyx-y").value,
            x_col: document.getElementById("fyx-x").value,
            poly_degree: Number(document.getElementById("fyx-deg").value),
          };
          const res = await api("/api/analyze/fit_y_by_x", { method: "POST", body: JSON.stringify(payload) });
          addReport(`Fit Y by X (${res.mode})`, `run_fit_y_by_x(${JSON.stringify(payload)})`, renderFitYbyX(res));
        },
      },
      fit_model: {
        title: "Analyze → Fit Model (Standard Least Squares)",
        html: `
          <div class="form-field"><label>Y, Response (Numeric)</label><select id="fm-y">${colOptionsHtml("numeric")}</select></div>
          <div class="form-field"><label>Model Effects (X)</label>${colChecklistHtml("fm-xs", true, false)}</div>`,
        run: async () => {
          const payload = {
            table_id: activeTable.id,
            y_col: document.getElementById("fm-y").value,
            x_cols: getChecked("fm-xs"),
          };
          const res = await api("/api/analyze/fit_model", { method: "POST", body: JSON.stringify(payload) });
          addReport(`Fit Model: ${payload.y_col}`, `run_fit_model(${JSON.stringify(payload)})`, renderFitModel(res));
        },
      },
      multivariate: {
        title: "Analyze → Multivariate, PCA & Clustering",
        html: `
          <div class="form-field"><label>Y, Columns (Numeric, >=2)</label>${colChecklistHtml("mv-cols", true, true)}</div>
          <div class="form-field"><label>K-Means Clusters</label><input type="number" id="mv-k" value="3" min="2" max="10" /></div>`,
        run: async () => {
          const payload = {
            table_id: activeTable.id,
            cols: getChecked("mv-cols"),
            n_clusters: Number(document.getElementById("mv-k").value),
          };
          const res = await api("/api/analyze/multivariate", { method: "POST", body: JSON.stringify(payload) });
          addReport("Multivariate & PCA", `run_multivariate(${JSON.stringify(payload)})`, renderMultivariate(res));
        },
      },
      control_chart: {
        title: "Analyze → Control Chart (SPC)",
        html: `
          <div class="form-field"><label>Process Variable (Y)</label><select id="cc-y">${colOptionsHtml("numeric")}</select></div>
          <div class="form-field"><label>Chart Type</label>
            <select id="cc-type"><option value="imr">I-MR (Individuals & Moving Range)</option><option value="xbar_r">Xbar-R (Subgrouped)</option></select></div>
          <div class="form-field"><label>Subgroup Column (for Xbar-R)</label><select id="cc-sg"><option value="">(None)</option>${colOptionsHtml()}</select></div>`,
        run: async () => {
          const payload = {
            table_id: activeTable.id,
            y_col: document.getElementById("cc-y").value,
            chart_type: document.getElementById("cc-type").value,
            subgroup_col: document.getElementById("cc-sg").value || null,
          };
          const res = await api("/api/analyze/control_chart", { method: "POST", body: JSON.stringify(payload) });
          addReport(`Control Chart (${res.chart_type || "SPC"})`, `run_control_chart(${JSON.stringify(payload)})`, renderControlChart(res));
        },
      },
      tabulate: {
        title: "Analyze → Tabulate",
        html: `
          <div class="form-field"><label>Grouping Columns</label>${colChecklistHtml("tab-grp", false, false)}</div>
          <div class="form-field"><label>Analysis Columns (Numeric)</label>${colChecklistHtml("tab-val", true, true)}</div>`,
        run: async () => {
          const payload = {
            table_id: activeTable.id,
            group_cols: getChecked("tab-grp"),
            value_cols: getChecked("tab-val"),
            agg_funcs: ["n", "mean", "std", "min", "median", "max"],
          };
          const res = await api("/api/analyze/tabulate", { method: "POST", body: JSON.stringify(payload) });
          addReport("Tabulate", `run_tabulate(${JSON.stringify(payload)})`, renderTabulate(res));
        },
      },
      graph_builder: {
        title: "Graph → Graph Builder",
        html: `
          <div class="form-field"><label>Chart Type</label>
            <select id="gb-type"><option value="scatter">Scatter Plot</option><option value="bar">Bar Chart (Counts)</option></select></div>
          <div class="form-field"><label>X Axis</label><select id="gb-x">${colOptionsHtml()}</select></div>
          <div class="form-field"><label>Y Axis (Numeric, for Scatter)</label><select id="gb-y">${colOptionsHtml("numeric")}</select></div>
          <div class="form-field"><label>Color / Group</label><select id="gb-c"><option value="">(None)</option>${colOptionsHtml()}</select></div>`,
        run: async () => {
          const payload = {
            table_id: activeTable.id,
            chart_type: document.getElementById("gb-type").value,
            x_col: document.getElementById("gb-x").value,
            y_col: document.getElementById("gb-y").value,
            color_col: document.getElementById("gb-c").value || null,
          };
          const res = await api("/api/analyze/graph_builder", { method: "POST", body: JSON.stringify(payload) });
          addReport("Graph Builder", `run_graph_builder(${JSON.stringify(payload)})`, renderGraphBuilder(res));
        },
      },
      doe: {
        title: "DOE → Design of Experiments",
        html: `
          <div class="form-field"><label>Design Type</label>
            <select id="doe-type">
              <option value="full_factorial">Full Factorial (2^k)</option>
              <option value="screening">Screening Design</option>
              <option value="response_surface">Response Surface (CCD)</option>
            </select></div>
          <div class="form-field"><label>Factors (one per line: Name, Low, High)</label>
            <textarea id="doe-factors" rows="4">Temperature, 300, 400\nPressure, 30, 60\nTime, 40, 80</textarea></div>`,
        run: async () => {
          const lines = document.getElementById("doe-factors").value.trim().split(/\n+/);
          const factors = lines.map(l => {
            const parts = l.split(",").map(p => p.trim());
            return { name: parts[0] || "Factor", low: Number(parts[1] ?? -1), high: Number(parts[2] ?? 1) };
          });
          const tbl = await api("/api/analyze/doe", {
            method: "POST",
            body: JSON.stringify({ design_type: document.getElementById("doe-type").value, factors }),
          });
          await refreshTablesList();
          await selectTable(tbl.id);
          switchTab("table");
        },
      },
    };

    const cfg = configs[platform];
    titleEl.textContent = cfg.title;
    bodyEl.innerHTML = cfg.html;
    submitBtn.onclick = async () => {
      try {
        await cfg.run();
        closeModal("dialog-modal");
      } catch (err) {
        alert(err.message);
      }
    };
    openModal("dialog-modal");
  }

  // --- Report Rendering ---
  function addReport(title, command, htmlBody) {
    const id = "rep_" + Date.now();
    reports.unshift({ id, title, command, htmlBody });
    renderReports();
    switchTab("reports");
  }

  function renderReports() {
    const container = document.getElementById("reports-container");
    if (reports.length === 0) return;
    container.innerHTML = reports.map(r => `
      <div class="report-card" id="${r.id}">
        <div class="report-header">
          <h3>${esc(r.title)}</h3>
          <div class="report-actions">
            <button class="small-btn" onclick="UI.pinToJournal('${r.id}')">Pin to Journal</button>
          </div>
        </div>
        <div class="report-body">${r.htmlBody}</div>
      </div>
    `).join("");
  }

  async function pinToJournal(repId) {
    const rep = reports.find(r => r.id === repId);
    if (!rep) return;
    const res = await api("/api/journal/add", {
      method: "POST",
      body: JSON.stringify({ title: rep.title, platform: rep.title, command: rep.command, summary_html: rep.htmlBody }),
    });
    journalEntries = res.entries;
    renderJournal();
  }

  async function refreshJournal() {
    const res = await api("/api/journal");
    journalEntries = res.entries;
    renderJournal();
  }

  function renderJournal() {
    document.getElementById("journal-count").textContent = journalEntries.length;
    const box = document.getElementById("journal-container");
    if (journalEntries.length === 0) {
      box.innerHTML = `<div class="empty-state">No pinned entries yet. Click <strong>Pin to Journal</strong> on any analysis report.</div>`;
      return;
    }
    box.innerHTML = journalEntries.map((e, i) => `
      <div class="report-card">
        <div class="report-header"><h3>${i + 1}. ${esc(e.title)}</h3></div>
        <div class="report-body">
          <pre style="background:#f1f5f9;padding:8px;border-radius:5px;font-size:11.5px;overflow:auto;">${esc(e.command)}</pre>
          ${e.summary_html}
        </div>
      </div>
    `).join("");
  }

  // --- Platform HTML Builders ---
  function section(title, content, open = true) {
    return `<details class="jmp-section" ${open ? "open" : ""}><summary>${esc(title)}</summary><div class="section-content">${content}</div></details>`;
  }

  function renderDistribution(res) {
    return res.reports.map(r => {
      if (r.error) return section(r.column, `<p>${esc(r.error)}</p>`);
      if (r.modeling_type === "continuous") {
        const s = r.summary_stats;
        const statsTbl = `<table class="stat-table">
          <tr><th>Metric</th><th>Value</th></tr>
          <tr><td>N (Missing)</td><td>${r.n} (${r.n_missing})</td></tr>
          <tr><td>Mean</td><td>${fmtNum(s.mean)}</td></tr>
          <tr><td>Std Dev</td><td>${fmtNum(s.std_dev)}</td></tr>
          <tr><td>Std Err Mean</td><td>${fmtNum(s.std_err)}</td></tr>
          <tr><td>95% CI Mean</td><td>[${fmtNum(s.lower_95_mean)}, ${fmtNum(s.upper_95_mean)}]</td></tr>
          <tr><td>Skewness / Kurtosis</td><td>${fmtNum(s.skewness)} / ${fmtNum(s.kurtosis)}</td></tr>
          <tr><td>Jarque-Bera Normality</td><td>Stat=${fmtNum(r.normality_test.statistic)}, p=${fmtP(r.normality_test.p_value)}</td></tr>
        </table>`;
        const qTbl = `<table class="stat-table"><tr><th>Quantile</th><th>Value</th></tr>` +
          r.quantiles.map(q => `<tr><td>${esc(q.label)}</td><td>${fmtNum(q.value)}</td></tr>`).join("") + `</table>`;
        let capHtml = "";
        if (r.capability) {
          const c = r.capability;
          capHtml = section("Process Capability", `<table class="stat-table">
            <tr><th>Index</th><th>Value</th><th>Index</th><th>Value</th></tr>
            <tr><td>Cp</td><td>${fmtNum(c.cp)}</td><td>Cpk</td><td>${fmtNum(c.cpk)}</td></tr>
            <tr><td>Pp</td><td>${fmtNum(c.pp)}</td><td>Ppk</td><td>${fmtNum(c.ppk)}</td></tr>
            <tr><td>% Below LSL</td><td>${fmtNum(c.pct_below_lsl)}%</td><td>% Above USL</td><td>${fmtNum(c.pct_above_usl)}%</td></tr>
          </table>`);
        }
        return section(`Distribution: ${r.column}`, `
          <div class="chart-row">${Charts.histogramAndBox(r)}<div style="flex:1;min-width:260px;">${statsTbl}</div></div>
          ${section("Quantiles", qTbl, false)}
          ${capHtml}
        `);
      }
      const fTbl = `<table class="stat-table"><tr><th>Level</th><th>Count</th><th>Prob</th><th>%</th></tr>` +
        r.frequencies.map(f => `<tr><td>${esc(f.level)}</td><td>${f.count}</td><td>${fmtNum(f.prob)}</td><td>${f.pct}%</td></tr>`).join("") + `</table>`;
      return section(`Distribution: ${r.column} (${r.modeling_type})`, `
        <div class="chart-row">${Charts.barChart(r.frequencies.map(f => f.level), r.frequencies.map(f => f.count), r.column, r.column)}
        <div style="flex:1;min-width:240px;">${fTbl}</div></div>
      `);
    }).join("");
  }

  function renderFitYbyX(res) {
    if (res.error) return `<p>${esc(res.error)}</p>`;
    if (res.mode === "Bivariate") {
      const sf = res.summary_of_fit;
      const sumTbl = `<table class="stat-table">
        <tr><th>RSquare</th><td>${fmtNum(sf.r_square)}</td><th>Pearson r</th><td>${fmtNum(sf.pearson_r)} (p=${fmtP(sf.pearson_p)})</td></tr>
        <tr><th>RSquare Adj</th><td>${fmtNum(sf.adj_r_square)}</td><th>Spearman ρ</th><td>${fmtNum(sf.spearman_rho)} (p=${fmtP(sf.spearman_p)})</td></tr>
        <tr><th>RMSE</th><td>${fmtNum(sf.rmse)}</td><th>Observations</th><td>${res.n}</td></tr>
      </table>`;
      return `
        <div class="chart-row">${Charts.bivariatePlot(res)}</div>
        ${section("Summary of Fit", sumTbl)}
        ${section("Analysis of Variance", renderAnovaTable(res.anova))}
        ${section("Parameter Estimates", renderParamsTable(res.parameter_estimates))}
      `;
    }
    if (res.mode === "Oneway ANOVA") {
      const mTbl = `<table class="stat-table"><tr><th>Level</th><th>N</th><th>Mean</th><th>Std Dev</th><th>Lower 95%</th><th>Upper 95%</th></tr>` +
        res.means_table.map(m => `<tr><td>${esc(m.level)}</td><td>${m.n}</td><td>${fmtNum(m.mean)}</td><td>${fmtNum(m.std_dev)}</td><td>${fmtNum(m.ci_low)}</td><td>${fmtNum(m.ci_high)}</td></tr>`).join("") + `</table>`;
      const pTbl = `<table class="stat-table"><tr><th>Comparison</th><th>Diff</th><th>Std Err</th><th>t Ratio</th><th>Prob > |t|</th></tr>` +
        res.pairwise_comparisons.map(p => `<tr><td>${esc(p.level_a)} - ${esc(p.level_b)}</td><td>${fmtNum(p.diff)}</td><td>${fmtNum(p.std_err)}</td><td>${fmtNum(p.t_ratio)}</td><td>${fmtP(p.p_value)}</td></tr>`).join("") + `</table>`;
      return `
        <div class="chart-row">${Charts.onewayPlot(res)}</div>
        ${section("Analysis of Variance", renderAnovaTable(res.anova))}
        ${section("Means for Oneway Anova", mTbl)}
        ${section("Pairwise Student's t Comparisons", pTbl)}
      `;
    }
    if (res.mode === "Contingency") {
      const tTbl = `<table class="stat-table"><tr><th>Test</th><th>ChiSquare</th><th>DF</th><th>Prob > ChiSq</th></tr>` +
        res.tests.map(t => `<tr><td>${esc(t.test)}</td><td>${fmtNum(t.chi_square)}</td><td>${t.df}</td><td>${fmtP(t.p_value)}</td></tr>`).join("") + `</table>`;
      const cTbl = `<table class="stat-table"><tr><th>X \\ Y</th>${res.y_levels.map(y => `<th>${esc(y)}</th>`).join("")}</tr>` +
        res.x_levels.map(xl => `<tr><td><b>${esc(xl)}</b></td>${res.y_levels.map(yl => {
          const c = res.cells.find(x => x.x === xl && x.y === yl);
          return `<td>${c.count} (${c.row_pct}%)</td>`;
        }).join("")}</tr>`).join("") + `</table>`;
      return `
        <div class="chart-row">${Charts.mosaicPlot(res)}</div>
        ${section("Contingency Table", cTbl)}
        ${section("Tests", tTbl)}
      `;
    }
    // Logistic
    const w = res.whole_model_test;
    const wTbl = `<table class="stat-table">
      <tr><th>Target Level</th><td>${esc(res.target_level)}</td><th>RSquare (U)</th><td>${fmtNum(w.r_square_u)}</td></tr>
      <tr><th>ChiSquare (LR)</th><td>${fmtNum(w.chi_square)}</td><th>Prob > ChiSq</th><td>${fmtP(w.p_value)}</td></tr>
      <tr><th>ROC AUC</th><td>${fmtNum(w.auc)}</td><th>Observations</th><td>${res.n}</td></tr>
    </table>`;
    return `
      <div class="chart-row">${Charts.logisticPlot(res)}</div>
      ${section("Whole Model Test", wTbl)}
      ${section("Parameter Estimates", renderParamsTable(res.parameter_estimates))}
    `;
  }

  function renderFitModel(res) {
    if (res.error) return `<p>${esc(res.error)}</p>`;
    const sf = res.summary_of_fit;
    const sumTbl = `<table class="stat-table">
      <tr><th>RSquare</th><td>${fmtNum(sf.r_square)}</td><th>RSquare Adj</th><td>${fmtNum(sf.adj_r_square)}</td></tr>
      <tr><th>RMSE</th><td>${fmtNum(sf.rmse)}</td><th>Mean of Response</th><td>${fmtNum(sf.mean_of_response)}</td></tr>
    </table>`;
    const actPred = res.diagnostics.map(d => ({ x: d.predicted, y: d.actual }));
    const resPred = res.diagnostics.map(d => ({ x: d.predicted, y: d.residual }));
    return `
      <div class="chart-row">
        ${Charts.scatterPairs(actPred, "Predicted", `Actual ${res.y_col}`, "Actual by Predicted Plot")}
        ${Charts.scatterPairs(resPred, "Predicted", "Residual", "Residual by Predicted Plot")}
      </div>
      ${section("Summary of Fit", sumTbl)}
      ${section("Analysis of Variance", renderAnovaTable(res.anova))}
      ${section("Parameter Estimates", renderParamsTable(res.parameter_estimates))}
    `;
  }

  function renderMultivariate(res) {
    if (res.error) return `<p>${esc(res.error)}</p>`;
    const corrTbl = `<table class="stat-table"><tr><th>Variable</th>${res.cols.map(c => `<th>${esc(c)}</th>`).join("")}</tr>` +
      res.cols.map((c, i) => `<tr><td><b>${esc(c)}</b></td>${res.correlation_matrix[i].map(v => `<td>${fmtNum(v)}</td>`).join("")}</tr>`).join("") + `</table>`;
    const pcaTbl = `<table class="stat-table"><tr><th>Component</th><th>Eigenvalue</th><th>% Variance</th><th>Cumulative %</th></tr>` +
      res.pca.summary.map(p => `<tr><td>${esc(p.component)}</td><td>${fmtNum(p.eigenvalue)}</td><td>${p.pct_variance}%</td><td>${p.cum_pct}%</td></tr>`).join("") + `</table>`;
    const biplotPts = res.pca.scores.map((s, i) => ({ x: s.pc1, y: s.pc2, c: `C${res.clustering.labels[i]}` }));
    const clusTbl = `<table class="stat-table"><tr><th>Cluster</th><th>Count</th>${res.cols.map(c => `<th>Mean(${esc(c)})</th>`).join("")}</tr>` +
      res.clustering.cluster_means.map(cm => `<tr><td>Cluster ${cm.cluster}</td><td>${cm.count}</td>${res.cols.map(c => `<td>${fmtNum(cm.means[c])}</td>`).join("")}</tr>`).join("") + `</table>`;
    return `
      <div class="chart-row">${Charts.scatterPairs(biplotPts, "PC1", "PC2", "PCA Score Plot (Colored by K-Means Cluster)")}</div>
      ${section("Correlations", corrTbl)}
      ${section("Principal Components (SVD)", pcaTbl)}
      ${section(`K-Means Clustering (k=${res.clustering.n_clusters})`, clusTbl)}
    `;
  }

  function renderControlChart(res) {
    if (res.error) return `<p>${esc(res.error)}</p>`;
    const oocAll = (res.primary.ooc || []).concat(res.secondary.ooc || []);
    const oocHtml = oocAll.length
      ? `<ul>${oocAll.map(o => `<li>Point #${o.index} (${fmtNum(o.value)}): <b>${esc(o.reasons.join("; "))}</b></li>`).join("")}</ul>`
      : `<p style="color:#16a34a;">All points are within statistical control limits.</p>`;
    return `
      <div class="chart-row">
        ${Charts.controlChart(res.primary, `${res.chart_type}: ${res.primary.name}`)}
        ${Charts.controlChart(res.secondary, `${res.chart_type}: ${res.secondary.name}`)}
      </div>
      ${section("Out-of-Control Diagnostics", oocHtml)}
    `;
  }

  function renderTabulate(res) {
    const tbl = `<table class="stat-table"><tr>${res.columns.map(c => `<th>${esc(c)}</th>`).join("")}</tr>` +
      res.rows.map(r => `<tr>${r.map(v => `<td>${fmtNum(v)}</td>`).join("")}</tr>`).join("") + `</table>`;
    return section("Tabulate Summary", tbl);
  }

  function renderGraphBuilder(res) {
    if (res.chart_type === "bar") {
      const counts = {};
      for (const r of res.records) {
        const k = r.x ?? "Missing";
        counts[k] = (counts[k] || 0) + 1;
      }
      const labels = Object.keys(counts);
      return Charts.barChart(labels, labels.map(l => counts[l]), `Bar Chart: ${res.x_col}`, res.x_col);
    }
    const pts = res.records.filter(r => r.x !== null && r.y !== null && !isNaN(Number(r.x)))
      .map(r => ({ x: Number(r.x), y: r.y, c: r.color }));
    if (!pts.length) return `<p>No numeric X/Y pairs to plot.</p>`;
    return Charts.scatterPairs(pts, res.x_col, res.y_col, `${res.y_col} vs ${res.x_col}${res.color_col ? " (by " + res.color_col + ")" : ""}`);
  }

  function renderAnovaTable(rows) {
    return `<table class="stat-table"><tr><th>Source</th><th>DF</th><th>Sum of Squares</th><th>Mean Square</th><th>F Ratio</th><th>Prob > F</th></tr>` +
      rows.map(r => `<tr><td>${esc(r.source)}</td><td>${r.df}</td><td>${fmtNum(r.ss)}</td><td>${fmtNum(r.ms)}</td><td>${fmtNum(r.f_ratio)}</td><td>${fmtP(r.p_value)}</td></tr>`).join("") + `</table>`;
  }

  function renderParamsTable(rows) {
    const hasVif = rows.some(r => r.vif !== undefined && r.vif !== null);
    return `<table class="stat-table"><tr><th>Term</th><th>Estimate</th><th>Std Error</th><th>Stat</th><th>Prob</th>${hasVif ? "<th>VIF</th>" : ""}</tr>` +
      rows.map(r => `<tr><td>${esc(r.term)}</td><td>${fmtNum(r.estimate)}</td><td>${fmtNum(r.std_error)}</td><td>${fmtNum(r.t_ratio ?? r.wald_chi2)}</td><td>${fmtP(r.p_value)}</td>${hasVif ? `<td>${fmtNum(r.vif)}</td>` : ""}</tr>`).join("") + `</table>`;
  }

  window.addEventListener("DOMContentLoaded", init);

  return {
    triggerOpenFile,
    loadSample,
    selectTable,
    cycleModelingType,
    applyRowAction,
    toggleSelectRow,
    editCell,
    exportTable,
    switchTab,
    openModal,
    closeModal,
    openTransformModal,
    openAnalyzeModal,
    pinToJournal,
    renderTableGrid,
  };
})();
