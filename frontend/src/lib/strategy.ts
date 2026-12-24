import { parseList } from "./format";
import type {
  BacktestConfig,
  Dataset,
  IndicatorInfo,
  LibraryStrategy,
  Param,
  Rules,
  StrategyRef,
} from "./types";

export const PRICES = ["open", "high", "low", "close", "volume"];

export const RULES_TEMPLATE: Rules = {
  indicators: [
    { id: "trend", type: "sma", params: { n: 100 } },
    { id: "strength", type: "rsi", params: { n: 14 } },
  ],
  entry_long: {
    mode: "all",
    conditions: [
      { left: { ref: "close" }, op: "gt", right: { ref: "trend" } },
      { left: { ref: "strength" }, op: "crosses_above", right: { value: 50 } },
    ],
  },
  exit_long: {
    mode: "any",
    conditions: [{ left: { ref: "close" }, op: "crosses_below", right: { ref: "trend" } }],
  },
  entry_short: null,
  exit_short: null,
};

export const PYTHON_TEMPLATE = `def generate(bars, params):
    """Return the position wanted after each bar closes: 1 long, 0 flat, -1 short.

    \`bars\` has open, high, low, close and volume. Orders are filled later,
    so using the close of the same bar is correct. Never use shift(-1).
    """
    close = bars["close"]
    fast = close.rolling(int(params.get("fast", 20))).mean()
    slow = close.rolling(int(params.get("slow", 100))).mean()
    target = (fast > slow).astype(float)
    return target.where(slow.notna())
`;

/** References that a rule can use: prices and the outputs of its indicators. */
export function ruleReferences(rules: Rules, catalogue: IndicatorInfo[]): string[] {
  return [
    ...PRICES,
    ...rules.indicators.flatMap((i) => {
      const outputs = catalogue.find((c) => c.id === i.type)?.outputs ?? [];
      return outputs.length > 1 ? outputs.map((o) => `${i.id}.${o}`) : [i.id];
    }),
  ];
}

export interface Tunable {
  name: string;
  value: number;
  minimum: number;
  maximum: number;
  integer: boolean;
}

/** Parameters of a strategy that a sweep can change. */
export function tunables(
  ref: StrategyRef,
  library: LibraryStrategy[],
  indicators: IndicatorInfo[],
): Tunable[] {
  const limits = (p: Param) => ({ minimum: p.minimum, maximum: p.maximum, integer: p.integer });
  if (ref.kind === "library")
    return (library.find((s) => s.id === ref.id)?.params ?? []).map((p) => ({
      name: p.name,
      value: ref.params[p.name] ?? p.default,
      ...limits(p),
    }));
  if (ref.kind === "rules")
    return (ref.rules?.indicators ?? []).flatMap((i) =>
      (indicators.find((c) => c.id === i.type)?.params ?? []).map((p) => ({
        name: `${i.id}.${p.name}`,
        value: ref.params[`${i.id}.${p.name}`] ?? i.params[p.name] ?? p.default,
        ...limits(p),
      })),
    );
  return Object.entries(ref.params).map(([name, value]) => ({
    name,
    value,
    minimum: -Infinity,
    maximum: Infinity,
    integer: Number.isInteger(value),
  }));
}

/** Five values around the current one, a neutral starting point for a sweep. */
export function around(t: Tunable): string {
  const values = [0.5, 0.75, 1, 1.25, 1.5].map((f) => {
    const v = Math.min(t.maximum, Math.max(t.minimum, t.value * f));
    return t.integer ? Math.round(v) : Number(v.toPrecision(3));
  });
  return [...new Set(values)].join(", ");
}

export interface GridState {
  grid: Record<string, number[]>;
  errors: Record<string, string>;
  combinations: number;
}
export function buildGrid(text: Record<string, string>, names: string[]): GridState {
  const grid: Record<string, number[]> = {};
  const errors: Record<string, string> = {};
  for (const name of names) {
    const raw = text[name]?.trim();
    if (!raw) continue;
    try {
      const values = parseList(raw);
      if (values.length > 1) grid[name] = values;
      else errors[name] = "Give at least two values, or leave it empty.";
    } catch (e) {
      errors[name] = (e as Error).message;
    }
  }
  const sizes = Object.values(grid).map((v) => v.length);
  return { grid, errors, combinations: sizes.length ? sizes.reduce((a, b) => a * b, 1) : 0 };
}

/** Choose the data of a run. Close-only series have no open, so their orders are filled at the next close. */
export function withDatasets(config: BacktestConfig, ids: number[], all: Dataset[]): BacktestConfig {
  const closeOnly = all.some((d) => ids.includes(d.version_id) && d.close_only);
  const execution =
    closeOnly && config.execution === "next_open"
      ? "next_close"
      : !closeOnly && config.execution === "next_close"
        ? "next_open"
        : config.execution;
  return { ...config, datasets: ids, execution };
}

export const strategyLabel = (ref: StrategyRef, library: LibraryStrategy[] | undefined): string =>
  ref.name || (ref.kind === "library" ? library?.find((s) => s.id === ref.id)?.name : null) || ref.id;
