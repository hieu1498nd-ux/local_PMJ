/* Pure offline SVG charting engine for local_PMJ */

const Charts = (() => {
  const PALETTE = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#db2777"];

  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function niceRange(minV, maxV) {
    if (minV === maxV) return [minV - 1, maxV + 1];
    const pad = (maxV - minV) * 0.08;
    return [minV - pad, maxV + pad];
  }

  function wrapSvg(width, height, inner, title) {
    const id = "svg_" + Math.random().toString(36).slice(2, 8);
    return `
      <div class="chart-box">
        <div class="chart-toolbar">
          <span style="margin-right:auto;font-weight:600;font-size:12px;color:#334155;">${esc(title || "")}</span>
          <button class="mini-btn" onclick="Charts.downloadSvg('${id}', '${esc(title || "chart")}')">SVG</button>
        </div>
        <svg id="${id}" xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" style="background:#fff;display:block;">
          ${inner}
        </svg>
      </div>`;
  }

  function downloadSvg(svgId, name) {
    const el = document.getElementById(svgId);
    if (!el) return;
    const blob = new Blob([el.outerHTML], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = (name || "chart").replace(/[^a-zA-Z0-9_-]+/g, "_") + ".svg";
    a.click();
    URL.revokeObjectURL(url);
  }

  function axes(w, h, m, xMin, xMax, yMin, yMax, xLabel, yLabel) {
    const pw = w - m.l - m.r;
    const ph = h - m.t - m.b;
    let out = `<line x1="${m.l}" y1="${m.t}" x2="${m.l}" y2="${h - m.b}" stroke="#94a3b8" />`;
    out += `<line x1="${m.l}" y1="${h - m.b}" x2="${w - m.r}" y2="${h - m.b}" stroke="#94a3b8" />`;
    for (let i = 0; i <= 4; i++) {
      const f = i / 4;
      const yv = yMin + f * (yMax - yMin);
      const yp = h - m.b - f * ph;
      out += `<line x1="${m.l}" y1="${yp}" x2="${w - m.r}" y2="${yp}" stroke="#f1f5f9" />`;
      out += `<text x="${m.l - 6}" y="${yp + 3}" text-anchor="end" font-size="10" fill="#64748b">${yv.toPrecision(3)}</text>`;
      const xv = xMin + f * (xMax - xMin);
      const xp = m.l + f * pw;
      out += `<text x="${xp}" y="${h - m.b + 14}" text-anchor="middle" font-size="10" fill="#64748b">${xv.toPrecision(3)}</text>`;
    }
    if (xLabel) {
      out += `<text x="${m.l + pw / 2}" y="${h - 6}" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">${esc(xLabel)}</text>`;
    }
    if (yLabel) {
      out += `<text x="14" y="${m.t + ph / 2}" text-anchor="middle" font-size="11" font-weight="600" fill="#334155" transform="rotate(-90 14 ${m.t + ph / 2})">${esc(yLabel)}</text>`;
    }
    return out;
  }

  function histogramAndBox(report) {
    const bins = report.histogram || [];
    if (!bins.length) return "";
    const w = 420, h = 250, m = { t: 18, r: 18, b: 38, l: 46 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const xMin = bins[0].x0, xMax = bins[bins.length - 1].x1;
    const maxCnt = Math.max(1, ...bins.map(b => b.count));
    const sx = v => m.l + ((v - xMin) / Math.max(1e-12, xMax - xMin)) * pw;
    const sy = c => h - m.b - (c / maxCnt) * (ph - 34);

    let inner = axes(w, h, m, xMin, xMax, 0, maxCnt, report.column, "Count");
    for (const b of bins) {
      const x = sx(b.x0), bw = Math.max(1, sx(b.x1) - x - 1), y = sy(b.count);
      inner += `<rect x="${x}" y="${y}" width="${bw}" height="${h - m.b - y}" fill="#3b82f6" fill-opacity="0.75" stroke="#1d4ed8" stroke-width="0.6" />`;
    }
    // Outlier box plot at top
    const bp = report.boxplot;
    if (bp) {
      const by = m.t + 12;
      inner += `<line x1="${sx(bp.whisker_low)}" y1="${by}" x2="${sx(bp.whisker_high)}" y2="${by}" stroke="#0f172a" stroke-width="1.5" />`;
      inner += `<rect x="${sx(bp.q1)}" y="${by - 7}" width="${Math.max(2, sx(bp.q3) - sx(bp.q1))}" height="14" fill="#bfdbfe" stroke="#1e40af" />`;
      inner += `<line x1="${sx(bp.median)}" y1="${by - 7}" x2="${sx(bp.median)}" y2="${by + 7}" stroke="#dc2626" stroke-width="2" />`;
    }
    // Spec limits
    const cap = report.capability;
    if (cap) {
      if (cap.lsl !== null && cap.lsl !== undefined) {
        inner += `<line x1="${sx(cap.lsl)}" y1="${m.t}" x2="${sx(cap.lsl)}" y2="${h - m.b}" stroke="#dc2626" stroke-dasharray="4 3" stroke-width="1.5" />`;
      }
      if (cap.usl !== null && cap.usl !== undefined) {
        inner += `<line x1="${sx(cap.usl)}" y1="${m.t}" x2="${sx(cap.usl)}" y2="${h - m.b}" stroke="#dc2626" stroke-dasharray="4 3" stroke-width="1.5" />`;
      }
    }
    return wrapSvg(w, h, inner, `Histogram & Box Plot: ${report.column}`);
  }

  function barChart(labels, counts, title, xLabel) {
    const w = 400, h = 230, m = { t: 18, r: 18, b: 48, l: 46 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const maxC = Math.max(1, ...counts);
    let inner = `<line x1="${m.l}" y1="${m.t}" x2="${m.l}" y2="${h - m.b}" stroke="#94a3b8" />`;
    inner += `<line x1="${m.l}" y1="${h - m.b}" x2="${w - m.r}" y2="${h - m.b}" stroke="#94a3b8" />`;
    const slot = pw / Math.max(1, labels.length);
    labels.forEach((lbl, i) => {
      const bw = Math.max(8, slot * 0.65);
      const x = m.l + i * slot + (slot - bw) / 2;
      const bh = (counts[i] / maxC) * ph;
      const y = h - m.b - bh;
      inner += `<rect x="${x}" y="${y}" width="${bw}" height="${bh}" fill="${PALETTE[i % PALETTE.length]}" fill-opacity="0.82" />`;
      inner += `<text x="${x + bw / 2}" y="${y - 3}" text-anchor="middle" font-size="10" fill="#334155">${counts[i]}</text>`;
      inner += `<text x="${x + bw / 2}" y="${h - m.b + 14}" text-anchor="middle" font-size="10" fill="#475569">${esc(String(lbl).slice(0, 10))}</text>`;
    });
    if (xLabel) inner += `<text x="${m.l + pw / 2}" y="${h - 6}" text-anchor="middle" font-size="11" font-weight="600">${esc(xLabel)}</text>`;
    return wrapSvg(w, h, inner, title);
  }

  function bivariatePlot(data) {
    const w = 440, h = 270, m = { t: 18, r: 18, b: 38, l: 50 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const xs = data.points.map(p => p.x);
    const ys = data.points.map(p => p.y);
    const [xMin, xMax] = niceRange(Math.min(...xs), Math.max(...xs));
    const [yMin, yMax] = niceRange(Math.min(...ys), Math.max(...ys));
    const sx = v => m.l + ((v - xMin) / (xMax - xMin)) * pw;
    const sy = v => h - m.b - ((v - yMin) / (yMax - yMin)) * ph;

    let inner = axes(w, h, m, xMin, xMax, yMin, yMax, data.x_col, data.y_col);
    if (data.fit_curve && data.fit_curve.length) {
      const upper = data.fit_curve.map(p => `${sx(p.x)},${sy(p.ci_high)}`);
      const lower = [...data.fit_curve].reverse().map(p => `${sx(p.x)},${sy(p.ci_low)}`);
      inner += `<polygon points="${upper.concat(lower).join(" ")}" fill="#ef4444" fill-opacity="0.14" />`;
      const linePts = data.fit_curve.map(p => `${sx(p.x)},${sy(p.y_hat)}`).join(" ");
      inner += `<polyline fill="none" stroke="#dc2626" stroke-width="2" points="${linePts}" />`;
    }
    for (const p of data.points) {
      inner += `<circle cx="${sx(p.x)}" cy="${sy(p.y)}" r="3.2" fill="#2563eb" fill-opacity="0.72" />`;
    }
    return wrapSvg(w, h, inner, `Bivariate Fit: ${data.y_col} by ${data.x_col}`);
  }

  function onewayPlot(data) {
    const w = 460, h = 270, m = { t: 18, r: 18, b: 44, l: 50 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const groups = data.means_table || [];
    const allV = groups.flatMap(g => g.values);
    const [yMin, yMax] = niceRange(Math.min(...allV), Math.max(...allV));
    const sy = v => h - m.b - ((v - yMin) / (yMax - yMin)) * ph;

    let inner = `<line x1="${m.l}" y1="${m.t}" x2="${m.l}" y2="${h - m.b}" stroke="#94a3b8" />`;
    inner += `<line x1="${m.l}" y1="${h - m.b}" x2="${w - m.r}" y2="${h - m.b}" stroke="#94a3b8" />`;
    inner += `<line x1="${m.l}" y1="${sy(data.grand_mean)}" x2="${w - m.r}" y2="${sy(data.grand_mean)}" stroke="#94a3b8" stroke-dasharray="4 3" />`;

    const slot = pw / Math.max(1, groups.length);
    groups.forEach((g, idx) => {
      const cx = m.l + idx * slot + slot / 2;
      const bw = Math.min(36, slot * 0.45);
      // Points
      g.values.forEach((v, vi) => {
        const jx = cx + ((vi % 5) - 2) * 2.5;
        inner += `<circle cx="${jx}" cy="${sy(v)}" r="2.6" fill="${PALETTE[idx % PALETTE.length]}" fill-opacity="0.65" />`;
      });
      // Means diamond
      const ym = sy(g.mean), ylo = sy(g.ci_low), yhi = sy(g.ci_high);
      inner += `<polygon points="${cx},${yhi} ${cx + bw / 2},${ym} ${cx},${ylo} ${cx - bw / 2},${ym}" fill="none" stroke="#16a34a" stroke-width="1.8" />`;
      inner += `<line x1="${cx - bw / 2}" y1="${ym}" x2="${cx + bw / 2}" y2="${ym}" stroke="#16a34a" stroke-width="1.8" />`;
      inner += `<text x="${cx}" y="${h - m.b + 14}" text-anchor="middle" font-size="10.5" fill="#334155">${esc(g.level)}</text>`;
    });
    return wrapSvg(w, h, inner, `Oneway ANOVA: ${data.y_col} by ${data.x_col}`);
  }

  function mosaicPlot(data) {
    const w = 420, h = 250, m = { t: 18, r: 90, b: 36, l: 42 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    let inner = "";
    let xCursor = m.l;
    data.x_levels.forEach((xl, xi) => {
      const xTot = data.row_totals[xi] || 1;
      const colW = (xTot / data.n) * pw;
      let yCursor = m.t;
      data.y_levels.forEach((yl, yi) => {
        const cell = data.cells.find(c => c.x === xl && c.y === yl);
        const cnt = cell ? cell.count : 0;
        const rectH = (cnt / xTot) * ph;
        inner += `<rect x="${xCursor}" y="${yCursor}" width="${Math.max(1, colW - 2)}" height="${rectH}" fill="${PALETTE[yi % PALETTE.length]}" fill-opacity="0.82" stroke="#fff" />`;
        yCursor += rectH;
      });
      inner += `<text x="${xCursor + colW / 2}" y="${h - m.b + 14}" text-anchor="middle" font-size="10" fill="#334155">${esc(xl)}</text>`;
      xCursor += colW;
    });
    data.y_levels.forEach((yl, yi) => {
      const ly = m.t + yi * 18;
      inner += `<rect x="${w - m.r + 10}" y="${ly}" width="10" height="10" fill="${PALETTE[yi % PALETTE.length]}" />`;
      inner += `<text x="${w - m.r + 24}" y="${ly + 9}" font-size="10.5" fill="#334155">${esc(yl)}</text>`;
    });
    return wrapSvg(w, h, inner, `Mosaic Plot: ${data.y_col} by ${data.x_col}`);
  }

  function logisticPlot(data) {
    const w = 440, h = 250, m = { t: 18, r: 18, b: 38, l: 46 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const xs = data.points.map(p => p.x);
    const [xMin, xMax] = niceRange(Math.min(...xs), Math.max(...xs));
    const sx = v => m.l + ((v - xMin) / (xMax - xMin)) * pw;
    const sy = v => h - m.b - v * ph;
    let inner = axes(w, h, m, xMin, xMax, 0, 1, data.x_col, `P(${data.target_level})`);
    const pts = data.curve.map(p => `${sx(p.x)},${sy(p.prob)}`).join(" ");
    inner += `<polyline fill="none" stroke="#dc2626" stroke-width="2.2" points="${pts}" />`;
    for (const p of data.points) {
      inner += `<circle cx="${sx(p.x)}" cy="${sy(p.y)}" r="3" fill="${p.y ? "#16a34a" : "#2563eb"}" fill-opacity="0.65" />`;
    }
    return wrapSvg(w, h, inner, `Logistic Fit: ${data.y_col} by ${data.x_col}`);
  }

  function controlChart(series, title) {
    const w = 540, h = 220, m = { t: 18, r: 52, b: 32, l: 48 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const vals = series.values;
    const allY = vals.concat([series.ucl, series.lcl, series.cl]);
    const [yMin, yMax] = niceRange(Math.min(...allY), Math.max(...allY));
    const sx = i => m.l + (i / Math.max(1, vals.length - 1)) * pw;
    const sy = v => h - m.b - ((v - yMin) / (yMax - yMin)) * ph;

    let inner = axes(w, h, m, 1, vals.length, yMin, yMax, "Subgroup / Index", "");
    inner += `<line x1="${m.l}" y1="${sy(series.ucl)}" x2="${w - m.r}" y2="${sy(series.ucl)}" stroke="#dc2626" stroke-dasharray="4 3" />`;
    inner += `<line x1="${m.l}" y1="${sy(series.cl)}" x2="${w - m.r}" y2="${sy(series.cl)}" stroke="#16a34a" />`;
    inner += `<line x1="${m.l}" y1="${sy(series.lcl)}" x2="${w - m.r}" y2="${sy(series.lcl)}" stroke="#dc2626" stroke-dasharray="4 3" />`;
    inner += `<text x="${w - m.r + 4}" y="${sy(series.ucl) + 3}" font-size="9.5" fill="#dc2626">UCL</text>`;
    inner += `<text x="${w - m.r + 4}" y="${sy(series.cl) + 3}" font-size="9.5" fill="#16a34a">CL</text>`;
    inner += `<text x="${w - m.r + 4}" y="${sy(series.lcl) + 3}" font-size="9.5" fill="#dc2626">LCL</text>`;

    const linePts = vals.map((v, i) => `${sx(i)},${sy(v)}`).join(" ");
    inner += `<polyline fill="none" stroke="#2563eb" stroke-width="1.5" points="${linePts}" />`;
    const oocIdx = new Set((series.ooc || []).map(o => o.index - 1));
    vals.forEach((v, i) => {
      const isOoc = oocIdx.has(i);
      inner += `<circle cx="${sx(i)}" cy="${sy(v)}" r="${isOoc ? 4.5 : 3}" fill="${isOoc ? "#dc2626" : "#2563eb"}" />`;
    });
    return wrapSvg(w, h, inner, title || series.name);
  }

  function scatterPairs(points, xLabel, yLabel, title, colorByCluster) {
    const w = 420, h = 240, m = { t: 18, r: 18, b: 38, l: 50 };
    const pw = w - m.l - m.r, ph = h - m.t - m.b;
    const xs = points.map(p => p.x), ys = points.map(p => p.y);
    const [xMin, xMax] = niceRange(Math.min(...xs), Math.max(...xs));
    const [yMin, yMax] = niceRange(Math.min(...ys), Math.max(...ys));
    const sx = v => m.l + ((v - xMin) / (xMax - xMin)) * pw;
    const sy = v => h - m.b - ((v - yMin) / (yMax - yMin)) * ph;
    let inner = axes(w, h, m, xMin, xMax, yMin, yMax, xLabel, yLabel);
    const colorMap = {};
    let ci = 0;
    for (const p of points) {
      const key = p.c || "All";
      if (!(key in colorMap)) colorMap[key] = PALETTE[ci++ % PALETTE.length];
      inner += `<circle cx="${sx(p.x)}" cy="${sy(p.y)}" r="3.4" fill="${colorMap[key]}" fill-opacity="0.78" />`;
    }
    return wrapSvg(w, h, inner, title);
  }

  return {
    histogramAndBox,
    barChart,
    bivariatePlot,
    onewayPlot,
    mosaicPlot,
    logisticPlot,
    controlChart,
    scatterPairs,
    downloadSvg,
  };
})();
