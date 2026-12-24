// Draws the charts described in the embedded JSON. Text always goes through ECharts' own escaping.
(() => {
  const specs = JSON.parse(document.getElementById("charts").textContent);
  const color = { strategy: "#2f74cf", benchmark: "#7d838a", price: "#2a2d31", accent2: "#c2621f", accent3: "#0b8f79", accent4: "#a67c00", positive: "#0b8f79", negative: "#d2453f", muted: "#a3a8ad" };
  const ink = "#1c1e21", ink2 = "#6c7278", line = "#e3e5e7";
  const font = '"Plex Condensed", sans-serif';
  const escape = (s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");

  const format = (v, unit, axis) => {
    if (v === null || v === undefined || Number.isNaN(v)) return "—";
    const n = (x, d) => x.toLocaleString("en-US", { minimumFractionDigits: axis ? 0 : d, maximumFractionDigits: d }).replace("-", "−");
    if (unit === "percent") return n(v * 100, axis ? 1 : 2) + " %";
    if (unit === "currency") return axis && Math.abs(v) >= 1000 ? n(v / 1000, 1) + "K" : n(v, 0);
    if (unit === "count") return n(v, 0);
    if (unit === "price") return n(v, Math.abs(v) < 10 ? 4 : 2);
    return n(v, axis ? 2 : 3);
  };
  const axisText = { color: ink2, fontFamily: font, fontSize: 12 };
  const valueAxis = (unit, name) => ({ type: "value", scale: true, name, nameLocation: "middle", nameGap: 44, nameTextStyle: axisText, axisLabel: { ...axisText, formatter: (v) => format(v, unit, true) }, splitLine: { lineStyle: { color: line } }, axisLine: { show: false }, axisTick: { show: false } });
  const tooltip = { backgroundColor: "#fff", borderColor: "#c8ccd0", borderWidth: 1, textStyle: { color: ink, fontFamily: font, fontSize: 13 }, extraCssText: "box-shadow:0 2px 10px rgba(0,0,0,.08);border-radius:2px", confine: true };
  const row = (c, value, name) => `<div style="display:flex;gap:8px;align-items:center"><span style="width:12px;height:2px;background:${c}"></span><b>${escape(value)}</b><span style="color:${ink2}">${escape(name)}</span></div>`;

  // One label a year on long periods, instead of a crowd of months.
  const timeLabel = (x) => {
    const long = Date.parse(x[x.length - 1]) - Date.parse(x[0]) > 4 * 365 * 864e5;
    return { year: "{yyyy}", month: long ? "" : "{MMM} {yyyy}", day: "{d} {MMM}", hour: "{HH}:{mm}", minute: "{HH}:{mm}" };
  };
  const lines = (s) => {
    const shown = s.series.map((x) => x.name);
    const series = s.series.map((x) => ({
      name: x.name, type: "line", data: s.time ? s.x.map((t, i) => [t, x.values[i]]) : x.values, showSymbol: false, sampling: "lttb", connectNulls: false,
      lineStyle: { width: x.role === "muted" ? 1.25 : x.role === "price" ? 1.25 : 2, type: x.dashed ? [5, 4] : "solid", color: color[x.role] }, itemStyle: { color: color[x.role] },
      areaStyle: x.area ? { color: color[x.role], opacity: 0.1 } : undefined, emphasis: { disabled: true }, z: x.role === "strategy" ? 4 : 3,
    }));
    if (series.length) {
      const marks = s.reference.map((r) => ({ [r.axis === "x" ? "xAxis" : "yAxis"]: r.value, label: { show: false }, lineStyle: { color: ink2, type: [6, 4], width: 1.5 } }));
      if (s.split) marks.push({ xAxis: s.split, label: { formatter: "Out-of-sample", position: "insideEndTop", ...axisText }, lineStyle: { color: ink, type: "solid", width: 1 } });
      if (marks.length) series[0].markLine = { silent: true, symbol: "none", data: marks };
    }
    for (const [kind, name, rotate, c] of [["entry", "Entry", 0, color.positive], ["exit", "Exit", 180, color.negative]]) {
      const data = s.markers.filter((m) => m.kind === kind).map((m) => [m.x, m.y]);
      if (data.length) { shown.push({ name, icon: rotate ? "path://M0,0L10,0L5,9Z" : "triangle" }); series.push({ name, type: "scatter", symbol: "triangle", symbolRotate: rotate, symbolSize: 9, data, itemStyle: { color: c, borderColor: "#fff", borderWidth: 1 }, z: 6 }); }
    }
    return {
      grid: { left: 62, right: 14, top: shown.length > 1 ? 34 : 10, bottom: s.time ? 58 : 34 },
      legend: shown.length > 1 ? { data: shown, top: 0, left: 0, itemWidth: 14, itemHeight: 8, icon: "path://M0,3L14,3L14,5L0,5Z", textStyle: { ...axisText, color: ink } } : undefined,
      tooltip: { ...tooltip, trigger: "axis", axisPointer: { lineStyle: { color: "#9aa0a6" } }, formatter: (p) => {
        const head = s.time ? String(p[0].axisValueLabel).slice(0, 10) : p[0].axisValueLabel;
        return `<div style="color:${ink2}">${escape(head)}</div>` + p.map((i) => row(i.color, format(Array.isArray(i.value) ? i.value[1] : i.value, s.unit), i.seriesName)).join("");
      } },
      xAxis: { type: s.time ? "time" : "category", data: s.time ? undefined : s.x, axisLabel: { ...axisText, hideOverlap: true, ...(s.time ? { formatter: timeLabel(s.x) } : {}) }, axisLine: { lineStyle: { color: "#b9bec3" } }, axisTick: { show: false }, splitLine: { show: false } },
      yAxis: valueAxis(s.unit), series,
      dataZoom: s.time ? [{ type: "inside", zoomOnMouseWheel: "ctrl" }, { type: "slider", height: 16, bottom: 6, borderColor: "transparent", backgroundColor: "#f3f4f5", fillerColor: "rgba(28,30,33,.10)", showDataShadow: false, showDetail: false, handleSize: 14 }] : undefined,
    };
  };
  const histogram = (s) => {
    const mids = s.series[0].values.map((_, i) => (s.x[i] + s.x[i + 1]) / 2);
    const mark = s.reference.map((r) => ({ xAxis: r.value, label: { formatter: r.label, ...axisText, color: ink }, lineStyle: { color: ink, type: [6, 4], width: 1.5 } }));
    const lo = Math.min(s.x[0], ...s.reference.map((r) => r.value)), hi = Math.max(s.x[s.x.length - 1], ...s.reference.map((r) => r.value));
    return {
      grid: { left: 52, right: 20, top: 22, bottom: 30 }, tooltip: { ...tooltip, trigger: "item", formatter: (p) => `<b>${escape(format(p.value[1], "count"))}</b><div style="color:${ink2}">${escape(format(p.value[2], s.unit))} to ${escape(format(p.value[3], s.unit))}</div>` },
      xAxis: { ...valueAxis(s.unit), min: lo, max: hi, splitLine: { show: false }, axisLabel: { ...axisText, hideOverlap: true, showMinLabel: false, showMaxLabel: false, formatter: (v) => format(v, s.unit, true) } }, yAxis: { ...valueAxis("count"), scale: false },
      series: [{ type: "custom", data: mids.map((m, i) => [m, s.series[0].values[i], s.x[i], s.x[i + 1]]), renderItem: (_, api) => {
        const a = api.coord([api.value(2), api.value(1)]), b = api.coord([api.value(3), 0]);
        return { type: "rect", shape: { x: a[0] + 0.75, y: a[1], width: Math.max(b[0] - a[0] - 1.5, 1), height: b[1] - a[1] }, style: { fill: color[s.series[0].role] } };
      }, encode: { x: 0, y: 1 }, markLine: mark.length ? { silent: true, symbol: "none", data: mark } : undefined }],
    };
  };
  const heatmap = (s) => {
    const cells = []; let top = 0, low = Infinity, high = -Infinity;
    s.cells.forEach((r, j) => r.forEach((v, i) => { if (v !== null) { cells.push([i, j, v]); if (!(s.unit === "percent" && i === 12)) { top = Math.max(top, Math.abs(v)); low = Math.min(low, v); high = Math.max(high, v); } } }));
    const oneSided = !s.diverging || low >= 0;
    const label = s.x.length <= 14 && s.y.length <= 40;
    return {
      grid: { left: s.y_label ? 74 : 56, right: 10, top: 8, bottom: s.x_label ? 46 : 26 }, tooltip: { ...tooltip, formatter: (p) => `<b>${escape(format(p.value[2], s.unit))}</b><div style="color:${ink2}">${escape(s.x_label || "")} ${escape(s.x[p.value[0]])}, ${escape(s.y_label || "")} ${escape(s.y[p.value[1]])}</div>` },
      xAxis: { type: "category", data: s.x, name: s.x_label, nameLocation: "middle", nameGap: 28, nameTextStyle: axisText, axisLabel: axisText, axisLine: { show: false }, axisTick: { show: false } },
      yAxis: { type: "category", data: s.y, inverse: !s.y_label, name: s.y_label, nameLocation: "middle", nameGap: 44, nameTextStyle: axisText, axisLabel: axisText, axisLine: { show: false }, axisTick: { show: false } },
      visualMap: { show: false, min: oneSided ? low : -top, max: oneSided ? high : top, inRange: { color: oneSided ? ["#e8f0fa", "#8db5e6", "#2f74cf"] : ["#d2453f", "#f0f1f2", "#0b8f79"] } },
      series: [{ type: "heatmap", data: cells, itemStyle: { borderColor: "#fff", borderWidth: 2 }, emphasis: { itemStyle: { borderColor: ink } },
        label: { show: label, fontFamily: font, fontSize: 11.5, color: ink, formatter: (p) => s.unit === "percent" ? (p.value[2] * 100).toFixed(1).replace("-", "−") : p.value[2].toFixed(2).replace("-", "−") } }],
    };
  };
  const scatter = (s) => ({
    grid: { left: 66, right: 16, top: 12, bottom: 46 }, tooltip: { ...tooltip, formatter: (p) => `<b>${escape(format(p.value[1], s.unit))}</b> <span style="color:${ink2}">${escape(s.y_label)}</span><br><b>${escape(format(p.value[0], s.unit))}</b> <span style="color:${ink2}">${escape(s.x_label)}</span>` },
    xAxis: { ...valueAxis(s.unit, s.x_label), nameGap: 28 }, yAxis: valueAxis(s.unit, s.y_label),
    series: [{ type: "scatter", symbolSize: 9, data: s.x.map((x, i) => [x, s.series[0].values[i]]), itemStyle: { color: color.strategy, borderColor: "#fff", borderWidth: 1.5 } }],
  });
  const fan = (s) => {
    const get = (k) => s.series.find((x) => x.name === k).values;
    const band = (lo, hi, opacity) => [
      { type: "line", stack: lo, data: get(lo), symbol: "none", lineStyle: { opacity: 0 }, silent: true },
      { type: "line", stack: lo, data: get(hi).map((v, i) => v - get(lo)[i]), symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: color.strategy, opacity }, silent: true }];
    return {
      grid: { left: 62, right: 14, top: 10, bottom: 40 }, xAxis: { type: "category", data: s.x, name: s.x_label, nameLocation: "middle", nameGap: 26, nameTextStyle: axisText, axisLabel: axisText, axisTick: { show: false } }, yAxis: valueAxis(s.unit),
      tooltip: { ...tooltip, trigger: "axis", formatter: (p) => { const i = p[0].dataIndex; return `<div style="color:${ink2}">${escape(s.x[i])} bars ahead</div>` + ["p95", "p75", "p50", "p25", "p5"].map((k) => `<div><b>${escape(format(get(k)[i], s.unit))}</b> <span style="color:${ink2}">${k.slice(1)}th percentile</span></div>`).join(""); } },
      series: [...band("p5", "p95", 0.12), ...band("p25", "p75", 0.2), { type: "line", data: get("p50"), symbol: "none", lineStyle: { width: 2, color: color.strategy } }],
    };
  };
  const make = { line: lines, bar: lines, histogram, heatmap, scatter, fan };
  const charts = [];
  const draw = (el) => { const s = specs[el.dataset.chart]; const c = echarts.init(el, null, { renderer: "canvas" }); c.setOption({ animation: false, ...make[s.kind](s) }); charts.push(c); };
  const seen = new IntersectionObserver((items) => items.forEach((i) => { if (i.isIntersecting) { seen.unobserve(i.target); draw(i.target); } }), { rootMargin: "600px" });
  document.querySelectorAll(".plot").forEach((el) => seen.observe(el));
  addEventListener("resize", () => charts.forEach((c) => c.resize()));
  addEventListener("beforeprint", () => { document.querySelectorAll(".plot").forEach((el) => { if (!echarts.getInstanceByDom(el)) { seen.unobserve(el); draw(el); } }); charts.forEach((c) => c.resize()); });

  const table = (s) => {
    if (s.kind === "heatmap") return [[s.y_label || "", ...s.x], ...s.cells.map((r, j) => [s.y[j], ...r])];
    if (s.kind === "histogram") return [["from", "to", "count"], ...s.series[0].values.map((v, i) => [s.x[i], s.x[i + 1], v])];
    return [[s.time ? "time" : s.x_label || "x", ...s.series.map((x) => x.name)], ...s.x.map((x, i) => [x, ...s.series.map((y) => y.values[i])])];
  };
  const cell = (v) => { let t = v === null || v === undefined ? "" : String(v); if (typeof v === "string" && /^[=+\-@\t]/.test(t)) t = "'" + t; return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
  document.querySelectorAll("button.data").forEach((b) => b.addEventListener("click", () => {
    const text = table(specs[b.dataset.for]).map((r) => r.map(cell).join(",")).join("\n");
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" })); a.download = b.dataset.for + ".csv"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }));
})();
