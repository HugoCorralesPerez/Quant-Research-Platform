import type { Num } from "../lib/types";
import type { Unit } from "../lib/format";

export type Role =
  | "strategy"
  | "benchmark"
  | "price"
  | "accent2"
  | "accent3"
  | "accent4"
  | "accent5"
  | "accent6"
  | "accent7"
  | "accent8"
  | "gain"
  | "loss"
  | "muted";

/** Fixed order in which series take their colour. */
export const roles: Role[] = [
  "strategy",
  "accent2",
  "accent3",
  "accent4",
  "accent5",
  "accent6",
  "accent7",
  "accent8",
];

export interface Series {
  name: string;
  values: Num[];
  role: Role;
  dashed?: boolean;
  area?: boolean;
  step?: boolean;
}
export interface Marker {
  x: string;
  y: number;
  kind: "entry" | "exit";
}
interface Base {
  unit?: Unit;
  /** Dashed reference lines. */
  reference?: { value: number; label: string; axis: "x" | "y" }[];
}
export type ChartSpec =
  | ({
      kind: "line";
      x: (string | number)[];
      time: boolean;
      series: Series[];
      markers?: Marker[];
      split?: string;
      log?: boolean;
      xLabel?: string;
    } & Base)
  | ({ kind: "histogram"; edges: number[]; counts: number[]; role?: Role } & Base)
  | ({
      kind: "heatmap";
      x: (string | number)[];
      y: (string | number)[];
      cells: Num[][];
      diverging?: boolean;
      xLabel?: string;
      yLabel?: string;
      /** Column left out of the colour scale because it adds up the others. */
      total?: boolean;
      range?: [number, number];
    } & Base)
  | ({
      kind: "scatter";
      groups: {
        name: string;
        role: Role;
        points: { x: number; y: number; label: string }[];
        line?: boolean;
      }[];
      xLabel: string;
      yLabel: string;
      xUnit: Unit;
    } & Base)
  | ({ kind: "bars"; categories: string[]; series: Series[]; horizontal?: boolean } & Base)
  | ({ kind: "fan"; x: number[]; bands: Record<string, number[]>; paths?: number[][]; xLabel: string } & Base)
  | {
      kind: "price";
      time: string[];
      open: Num[];
      high: Num[];
      low: Num[];
      close: Num[];
      volume: Num[] | null;
      candles: boolean;
      log: boolean;
      name: string;
      overlays: Series[];
      panes: { title: string; series: Series[] }[];
    };

/** The numbers behind a chart, for the table view and the CSV download. */
export function chartTable(s: ChartSpec): { columns: string[]; rows: (string | Num)[][] } {
  const at = (series: { name: string; values: Num[] }[], x: (string | number)[], head: string) => ({
    columns: [head, ...series.map((y) => y.name)],
    rows: x.map((v, i) => [v, ...series.map((y) => y.values[i] ?? null)]),
  });
  switch (s.kind) {
    case "line":
      return at(s.series, s.x, s.time ? "Time" : (s.xLabel ?? "x"));
    case "bars":
      return at(s.series, s.categories, "");
    case "fan":
      return at(
        Object.entries(s.bands).map(([name, values]) => ({ name, values })),
        s.x,
        s.xLabel,
      );
    case "price": {
      const own = s.candles
        ? [
            { name: "Open", values: s.open },
            { name: "High", values: s.high },
            { name: "Low", values: s.low },
          ]
        : [];
      return at(
        [
          ...own,
          { name: "Close", values: s.close },
          ...(s.volume ? [{ name: "Volume", values: s.volume }] : []),
          ...s.overlays,
          ...s.panes.flatMap((p) => p.series),
        ],
        s.time,
        "Time",
      );
    }
    case "histogram":
      return {
        columns: ["From", "To", "Count"],
        rows: s.counts.map((c, i) => [s.edges[i]!, s.edges[i + 1]!, c]),
      };
    case "heatmap":
      return { columns: [s.yLabel ?? "", ...s.x.map(String)], rows: s.cells.map((r, j) => [s.y[j]!, ...r]) };
    case "scatter":
      return {
        columns: ["Group", "Label", s.xLabel, s.yLabel],
        rows: s.groups.flatMap((g) => g.points.map((p) => [g.name, p.label, p.x, p.y])),
      };
  }
}
