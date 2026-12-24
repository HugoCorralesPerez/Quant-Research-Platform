import type { EChartsCoreOption } from "echarts/core";
import { axis as axisText, byUnit, num, type Unit } from "../lib/format";
import type { Num } from "../lib/types";
import type { ChartSpec, Role, Series } from "./spec";

export const COLOR: Record<Role, string> = {
  strategy: "#4f94e8",
  accent2: "#dd7a35",
  accent3: "#22a78f",
  accent4: "#c7950f",
  accent5: "#d85a93",
  accent6: "#45a84a",
  accent7: "#9585ea",
  accent8: "#e0605c",
  benchmark: "#8d9399",
  price: "#d9d7d1",
  gain: "#2ba88f",
  loss: "#e5645f",
  muted: "#626970",
};
const INK = "#ebe9e4";
const INK2 = "#b0b3b5";
const INK3 = "#8d9297";
const LINE = "#22262b";
const PANEL = "#15171a";
const FONT = '"IBM Plex Sans Condensed", sans-serif';
const label = { color: INK3, fontFamily: FONT, fontSize: 12 };

export const escapeHtml = (s: unknown): string =>
  String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const row = (color: string, value: string, name: string) =>
  `<div style="display:flex;align-items:center;gap:8px"><span style="width:12px;height:2px;background:${color}"></span><b style="font-weight:600;color:${INK}">${escapeHtml(value)}</b><span style="color:${INK3}">${escapeHtml(name)}</span></div>`;
const head = (text: string) => `<div style="color:${INK2};margin-bottom:2px">${escapeHtml(text)}</div>`;

const tooltip = {
  backgroundColor: "#1d2024",
  borderColor: "#3b4148",
  borderWidth: 1,
  padding: [7, 10],
  textStyle: { color: INK, fontFamily: FONT, fontSize: 13 },
  extraCssText: "border-radius:2px;box-shadow:0 4px 16px rgba(0,0,0,.4)",
  confine: true,
  transitionDuration: 0,
};
const valueAxis = (unit: Unit, name?: string, log = false) => ({
  type: log ? "log" : "value",
  scale: true,
  name,
  nameLocation: "middle",
  nameGap: 46,
  nameTextStyle: label,
  axisLabel: { ...label, formatter: (v: number) => axisText(v, unit) },
  splitLine: { lineStyle: { color: LINE } },
  axisLine: { show: false },
  axisTick: { show: false },
});
const YEAR = 365 * 24 * 3600 * 1000;
/** Long periods show one label for each year or more, instead of a crowd of months. */
const timeAxis = (x: (string | number)[], show = true) => {
  const long = Date.parse(String(x.at(-1))) - Date.parse(String(x[0])) > 4 * YEAR;
  return {
    type: "time",
    axisLabel: {
      ...label,
      show,
      hideOverlap: true,
      formatter: {
        year: "{yyyy}",
        month: long ? "" : "{MMM} {yyyy}",
        day: "{d} {MMM}",
        hour: "{HH}:{mm}",
        minute: "{HH}:{mm}",
      },
    },
    axisLine: { lineStyle: { color: "#3b4148" } },
    axisTick: { show: false },
    splitLine: { show: false },
  };
};
const categoryAxis = (data: (string | number)[], name?: string) => ({
  type: "category",
  data: data.map(String),
  name,
  nameLocation: "middle",
  nameTextStyle: label,
  axisLabel: { ...label, hideOverlap: true },
  axisLine: { lineStyle: { color: "#3b4148" } },
  axisTick: { show: false },
});
interface LabelPlace {
  dataIndex?: number;
  seriesIndex: number;
  labelRect: { x: number; y: number; width: number; height: number };
}
/** Moves each label down until it no longer covers one that is already placed. */
export function spreadLabels() {
  const placed = new Map<string, LabelPlace["labelRect"]>();
  return ({ seriesIndex, dataIndex, labelRect }: LabelPlace) => {
    const key = `${seriesIndex}-${dataIndex}`;
    if (placed.has(key)) placed.clear(); // the chart is being laid out again
    const box = { ...labelRect };
    const covers = (o: LabelPlace["labelRect"]) =>
      box.x < o.x + o.width && o.x < box.x + box.width && box.y < o.y + o.height && o.y < box.y + box.height;
    for (let i = 0; i < 12; i++) {
      const other = [...placed.values()].find(covers);
      if (!other) break;
      box.y = other.y + other.height + 1;
    }
    placed.set(key, box);
    return { dy: box.y - labelRect.y };
  };
}
const zoom = (axes: number[], bottom = 4) => [
  { type: "inside", xAxisIndex: axes, zoomOnMouseWheel: "ctrl", moveOnMouseWheel: false },
  {
    type: "slider",
    xAxisIndex: axes,
    height: 14,
    bottom,
    borderColor: "transparent",
    backgroundColor: "#101214",
    fillerColor: "rgba(235,233,228,.10)",
    handleStyle: { color: "#8d9297", borderColor: "#8d9297" },
    moveHandleStyle: { color: "#3b4148" },
    showDataShadow: false,
    showDetail: false,
    handleSize: 12,
  },
];

function lineSeries(s: Series, x: (string | number)[], time: boolean, extra: object = {}) {
  const thin = s.role === "muted" || s.role === "price";
  return {
    name: s.name,
    type: "line",
    data: time ? x.map((t, i) => [t, s.values[i] ?? null]) : s.values,
    showSymbol: false,
    sampling: "lttb",
    step: s.step ? "end" : undefined,
    lineStyle: { width: thin ? 1.25 : 2, type: s.dashed ? [5, 4] : "solid", color: COLOR[s.role] },
    itemStyle: { color: COLOR[s.role] },
    areaStyle: s.area ? { color: COLOR[s.role], opacity: 0.1 } : undefined,
    emphasis: { disabled: true },
    z: s.role === "strategy" ? 4 : s.role === "muted" ? 2 : 3,
    ...extra,
  };
}
const DOWN_ICON = "path://M0,0L10,0L5,9Z";
const LINE_ICON = "path://M0,3L14,3L14,5L0,5Z";
const legend = (names: (string | { name: string; icon: string })[]) =>
  names.length > 1
    ? {
        data: names,
        type: "scroll",
        top: 0,
        left: 0,
        itemWidth: 14,
        itemHeight: 8,
        itemGap: 16,
        icon: LINE_ICON,
        textStyle: { ...label, color: INK2 },
        inactiveColor: "#454b52",
        pageIconColor: INK2,
        pageTextStyle: label,
      }
    : undefined;

interface TipItem {
  color: string;
  seriesName: string;
  dataIndex: number;
  value: Num | [string | number, Num];
  axisValueLabel: string;
  axisValue: number | string;
}
const valueOf = (v: TipItem["value"]): Num => (Array.isArray(v) ? v[1] : v);
const when = (v: number | string): string =>
  typeof v === "number"
    ? new Date(v).toISOString().replace("T00:00:00.000Z", "").replace(":00.000Z", "").replace("T", " ")
    : v;

export function buildOption(s: ChartSpec): EChartsCoreOption {
  const unit: Unit = "unit" in s ? (s.unit ?? "ratio") : "price";
  const show = (v: Num) => byUnit(v, unit);
  switch (s.kind) {
    case "line": {
      const marks: object[] = (s.reference ?? []).map((r) => ({
        [r.axis === "x" ? "xAxis" : "yAxis"]: r.value,
        label: { show: r.label !== "", formatter: r.label, position: "insideEndTop", ...label },
        lineStyle: { color: INK3, type: [6, 4], width: 1.5 },
      }));
      if (s.split)
        marks.push({
          xAxis: s.split,
          label: { formatter: "Out-of-sample", position: "insideEndTop", ...label, color: INK2 },
          lineStyle: { color: INK2, type: "solid", width: 1 },
        });
      const names: (string | { name: string; icon: string })[] = s.series.map((x) => x.name);
      const series: object[] = s.series.map((x, i) =>
        lineSeries(
          x,
          s.x,
          s.time,
          i === 0 && marks.length ? { markLine: { silent: true, symbol: "none", data: marks } } : {},
        ),
      );
      for (const [kind, name, rotate, role] of [
        ["entry", "Entry", 0, "gain"],
        ["exit", "Exit", 180, "loss"],
      ] as const) {
        const data = (s.markers ?? []).filter((m) => m.kind === kind).map((m) => [m.x, m.y]);
        if (!data.length) continue;
        names.push({ name, icon: rotate ? DOWN_ICON : "triangle" });
        series.push({
          name,
          type: "scatter",
          symbol: "triangle",
          symbolRotate: rotate,
          symbolSize: 10,
          data,
          itemStyle: { color: COLOR[role], borderColor: PANEL, borderWidth: 1 },
          z: 6,
        });
      }
      return {
        grid: {
          left: 58,
          right: 12,
          top: names.length > 1 ? 32 : 8,
          bottom: s.time ? 46 : s.xLabel ? 44 : 26,
        },
        legend: legend(names),
        tooltip: {
          ...tooltip,
          trigger: "axis",
          axisPointer: { lineStyle: { color: "#626970" } },
          formatter: (p: TipItem[]) =>
            head(s.time ? when(p[0]!.axisValue) : `${s.xLabel ?? ""} ${p[0]!.axisValueLabel}`) +
            p.map((i) => row(i.color, show(valueOf(i.value)), i.seriesName)).join(""),
        },
        xAxis: s.time ? timeAxis(s.x) : { ...categoryAxis(s.x, s.xLabel), nameGap: 28 },
        yAxis: valueAxis(unit, undefined, s.log),
        dataZoom: s.time ? zoom([0]) : undefined,
        series,
      };
    }
    case "histogram": {
      const refs = s.reference ?? [];
      const lo = Math.min(s.edges[0]!, ...refs.map((r) => r.value));
      const hi = Math.max(s.edges.at(-1)!, ...refs.map((r) => r.value));
      return {
        grid: { left: 44, right: 14, top: refs.length ? 24 : 8, bottom: 26 },
        tooltip: {
          ...tooltip,
          trigger: "item",
          formatter: (p: { value: number[] }) =>
            head(`${show(p.value[2]!)} to ${show(p.value[3]!)}`) +
            row(COLOR[s.role ?? "strategy"], byUnit(p.value[1]!, "count"), "observations"),
        },
        xAxis: {
          ...valueAxis(unit),
          min: lo,
          max: hi,
          splitLine: { show: false },
          axisLabel: {
            ...label,
            hideOverlap: true,
            showMinLabel: false,
            showMaxLabel: false,
            formatter: (v: number) => axisText(v, unit),
          },
        },
        yAxis: { ...valueAxis("count"), scale: false },
        series: [
          {
            type: "custom",
            encode: { x: 0, y: 1 },
            data: s.counts.map((c, i) => [
              (s.edges[i]! + s.edges[i + 1]!) / 2,
              c,
              s.edges[i]!,
              s.edges[i + 1]!,
            ]),
            renderItem: (
              _: unknown,
              a: { value: (i: number) => number; coord: (p: number[]) => number[] },
            ) => {
              const from = a.coord([a.value(2), a.value(1)]);
              const to = a.coord([a.value(3), 0]);
              return {
                type: "rect",
                shape: {
                  x: from[0]! + 1,
                  y: from[1]!,
                  width: Math.max(to[0]! - from[0]! - 2, 1),
                  height: to[1]! - from[1]!,
                },
                style: { fill: COLOR[s.role ?? "strategy"] },
                emphasis: { style: { opacity: 0.8 } },
              };
            },
            markLine: refs.length
              ? {
                  silent: true,
                  symbol: "none",
                  data: refs.map((r) => ({
                    xAxis: r.value,
                    label: { formatter: r.label, ...label, color: INK2 },
                    lineStyle: { color: INK, type: [6, 4], width: 1.5 },
                  })),
                }
              : undefined,
          },
        ],
      };
    }
    case "heatmap": {
      const last = s.x.length - 1;
      const data = s.cells.flatMap((r, j) => r.flatMap((v, i) => (v === null ? [] : [[i, j, v]])));
      const scale = data.filter((c) => !(s.total && c[0] === last)).map((c) => c[2]!);
      const low = s.range?.[0] ?? Math.min(...scale);
      const high = s.range?.[1] ?? Math.max(...scale);
      const top = Math.max(Math.abs(low), Math.abs(high), 1e-12);
      const two = s.diverging && low < 0;
      const dense = s.x.length > 16 || s.y.length > 40;
      return {
        grid: { left: s.yLabel ? 62 : 52, right: 8, top: 6, bottom: s.xLabel ? 44 : 24 },
        tooltip: {
          ...tooltip,
          formatter: (p: { value: number[] }) =>
            head(
              `${s.yLabel ?? ""} ${String(s.y[p.value[1]!])}, ${s.xLabel ?? ""} ${String(s.x[p.value[0]!])}`.trim(),
            ) + `<b style="color:${INK}">${escapeHtml(show(p.value[2]!))}</b>`,
        },
        xAxis: { ...categoryAxis(s.x, s.xLabel), nameGap: 28, axisLine: { show: false } },
        yAxis: { ...categoryAxis(s.y, s.yLabel), nameGap: 40, inverse: !s.yLabel, axisLine: { show: false } },
        visualMap: {
          show: false,
          min: two ? -top : low,
          max: two ? top : high,
          inRange: { color: two ? ["#c14e4a", "#2b2f34", "#1f8a75"] : ["#1b2836", "#2c5f9c", "#6fa8ee"] },
        },
        series: [
          {
            type: "heatmap",
            data,
            itemStyle: { borderColor: PANEL, borderWidth: 2 },
            emphasis: { itemStyle: { borderColor: INK } },
            label: {
              show: !dense,
              fontFamily: FONT,
              fontSize: 12,
              color: INK,
              formatter: (p: { value: number[] }) =>
                unit === "percent" ? num(p.value[2]! * 100, 1) : num(p.value[2]!),
            },
          },
        ],
      };
    }
    case "scatter": {
      const layout = spreadLabels();
      return {
        grid: { left: 64, right: s.groups.length > 1 ? 76 : 16, top: 14, bottom: 44 },
        tooltip: {
          ...tooltip,
          formatter: (p: { value: [number, number, string]; color: string }) =>
            head(p.value[2]) +
            row(p.color, byUnit(p.value[1], unit), s.yLabel) +
            row("transparent", byUnit(p.value[0], s.xUnit), s.xLabel),
        },
        xAxis: { ...valueAxis(s.xUnit, s.xLabel), nameGap: 28 },
        yAxis: valueAxis(unit, s.yLabel),
        series: s.groups.map((g) => ({
          name: g.name,
          type: g.line ? "line" : "scatter",
          data: g.points.map((p) => [p.x, p.y, p.label]),
          showSymbol: !g.line,
          symbolSize: 10,
          label: {
            show: !g.line && s.groups.length > 1,
            position: "right",
            formatter: (p: { value: [number, number, string] }) => p.value[2],
            ...label,
            color: INK2,
          },
          labelLayout: layout,
          lineStyle: { width: 2, color: COLOR[g.role] },
          itemStyle: { color: COLOR[g.role], borderColor: PANEL, borderWidth: 1.5 },
        })),
      };
    }
    case "bars": {
      const values = { ...valueAxis(unit), scale: false };
      const names = categoryAxis(s.categories);
      return {
        grid: s.horizontal
          ? { left: 8, right: 16, top: 4, bottom: 24, containLabel: true }
          : { left: 58, right: 12, top: s.series.length > 1 ? 32 : 8, bottom: 26 },
        legend: legend(s.series.map((x) => x.name)),
        tooltip: {
          ...tooltip,
          trigger: "axis",
          axisPointer: { type: "shadow", shadowStyle: { color: "rgba(235,233,228,.05)" } },
          formatter: (p: TipItem[]) =>
            head(p[0]!.axisValueLabel) +
            p.map((i) => row(i.color, show(valueOf(i.value)), i.seriesName)).join(""),
        },
        xAxis: s.horizontal ? values : names,
        yAxis: s.horizontal ? { ...names, inverse: true, axisLabel: { ...label, interval: 0 } } : values,
        series: s.series.map((x) => ({
          name: x.name,
          type: "bar",
          data: x.values,
          barMaxWidth: s.horizontal ? 14 : 24,
          barGap: "10%",
          itemStyle: { color: COLOR[x.role], borderRadius: s.horizontal ? 0 : [3, 3, 0, 0] },
        })),
      };
    }
    case "fan": {
      const get = (k: string) => s.bands[k]!;
      const band = (lo: string, hi: string, opacity: number) => [
        {
          type: "line",
          stack: lo,
          data: get(lo),
          symbol: "none",
          lineStyle: { opacity: 0 },
          silent: true,
          z: 1,
        },
        {
          type: "line",
          stack: lo,
          data: get(hi).map((v, i) => v - get(lo)[i]!),
          symbol: "none",
          lineStyle: { opacity: 0 },
          areaStyle: { color: COLOR.strategy, opacity },
          silent: true,
          z: 1,
        },
      ];
      return {
        grid: { left: 58, right: 14, top: 8, bottom: 42 },
        tooltip: {
          ...tooltip,
          trigger: "axis",
          axisPointer: { lineStyle: { color: "#626970" } },
          formatter: (p: TipItem[]) => {
            const i = p[0]!.dataIndex;
            return (
              head(`${s.x[i]} bars ahead`) +
              ["p95", "p75", "p50", "p25", "p5"]
                .map((k) =>
                  row(
                    k === "p50" ? COLOR.strategy : "transparent",
                    show(get(k)[i]!),
                    `${k.slice(1)}th percentile`,
                  ),
                )
                .join("")
            );
          },
        },
        xAxis: {
          ...categoryAxis(s.x, s.xLabel),
          axisLabel: { ...label, interval: Math.max(Math.floor(s.x.length / 8) - 1, 0) },
          nameGap: 26,
          boundaryGap: false,
        },
        yAxis: valueAxis(unit),
        series: [
          ...band("p5", "p95", 0.14),
          ...band("p25", "p75", 0.22),
          ...(s.paths ?? []).map((data) => ({
            type: "line",
            data,
            symbol: "none",
            silent: true,
            lineStyle: { width: 0.75, color: INK3, opacity: 0.35 },
            z: 2,
          })),
          {
            type: "line",
            data: get("p50"),
            symbol: "none",
            lineStyle: { width: 2, color: COLOR.strategy },
            z: 3,
          },
        ],
      };
    }
    case "price": {
      const extra = [
        ...(s.volume ? [{ title: "Volume", series: null }] : []),
        ...s.panes.map((p) => ({ title: p.title, series: p.series })),
      ];
      const share = extra.length ? Math.min(17, 48 / extra.length) : 0;
      const main = 88 - extra.length * (share + 3);
      const grids = [
        { left: 58, right: 12, top: 28, height: `${main - 5}%` },
        ...extra.map((_, i) => ({
          left: 58,
          right: 12,
          top: `${main + 5 + i * (share + 3)}%`,
          height: `${share}%`,
        })),
      ];
      const axes = grids.map((_, i) => i);
      const on = (i: number) => ({ xAxisIndex: i, yAxisIndex: i });
      return {
        animation: false,
        grid: grids,
        legend: legend([s.name, ...s.overlays.map((o) => o.name)]),
        title: extra.map((e, i) => ({
          text: e.title,
          left: 62,
          top: `${main + 3.4 + i * (share + 3)}%`,
          textStyle: { ...label, fontWeight: 400 },
        })),
        axisPointer: { link: [{ xAxisIndex: "all" }] },
        tooltip: {
          ...tooltip,
          trigger: "axis",
          axisPointer: { lineStyle: { color: "#626970" } },
          formatter: (p: TipItem[]) => {
            const i = p[0]!.dataIndex;
            const ohlc = s.candles
              ? (["open", "high", "low", "close"] as const)
                  .map((k) => row("transparent", byUnit(s[k][i] ?? null, "price"), k))
                  .join("")
              : row(COLOR.price, byUnit(s.close[i] ?? null, "price"), s.name);
            return (
              head(when(s.time[i] ? Date.parse(s.time[i]) : p[0]!.axisValue)) +
              ohlc +
              s.overlays
                .map((o) => row(COLOR[o.role], byUnit(o.values[i] ?? null, "price"), o.name))
                .join("") +
              (s.volume ? row(COLOR.muted, byUnit(s.volume[i] ?? null, "count"), "volume") : "") +
              s.panes
                .flatMap((q) =>
                  q.series.map((o) => row(COLOR[o.role], byUnit(o.values[i] ?? null, "price"), o.name)),
                )
                .join("")
            );
          },
        },
        xAxis: axes.map((i) => ({ ...timeAxis(s.time, i === axes.length - 1), gridIndex: i })),
        yAxis: axes.map((i) => ({
          ...valueAxis(i === 0 ? "price" : "currency", undefined, i === 0 && s.log),
          gridIndex: i,
          splitNumber: i === 0 ? 5 : 2,
          ...(i > 0 && !(s.volume && i === 1)
            ? { axisLabel: { ...label, formatter: (v: number) => axisText(v, "ratio") } }
            : {}),
        })),
        dataZoom: zoom(axes),
        series: [
          s.candles
            ? {
                name: s.name,
                type: "candlestick",
                data: s.time.map((t, i) => [t, s.open[i], s.close[i], s.low[i], s.high[i]]),
                itemStyle: {
                  color: COLOR.gain,
                  borderColor: COLOR.gain,
                  color0: COLOR.loss,
                  borderColor0: COLOR.loss,
                },
                large: true,
                largeThreshold: 1500,
                ...on(0),
              }
            : lineSeries({ name: s.name, values: s.close, role: "price" }, s.time, true, on(0)),
          ...s.overlays.map((o) => lineSeries(o, s.time, true, on(0))),
          ...(s.volume
            ? [
                {
                  name: "Volume",
                  type: "bar",
                  data: s.time.map((t, i) => [t, s.volume![i]]),
                  itemStyle: { color: COLOR.muted },
                  large: true,
                  ...on(1),
                },
              ]
            : []),
          ...s.panes.flatMap((p, i) =>
            p.series.map((o) => lineSeries(o, s.time, true, on(i + (s.volume ? 2 : 1)))),
          ),
        ],
      };
    }
  }
}
