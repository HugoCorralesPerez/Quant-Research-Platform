import { useSyncExternalStore } from "react";
import type { BacktestConfig } from "./types";

/** A value shared by every component that uses it, lost when the page is reloaded. */
export function shared<T>(initial: T) {
  let value = initial;
  const listeners = new Set<() => void>();
  const set = (next: T | ((old: T) => T)) => {
    value = typeof next === "function" ? (next as (old: T) => T)(value) : next;
    listeners.forEach((l) => l());
  };
  const subscribe = (l: () => void) => {
    listeners.add(l);
    return () => listeners.delete(l);
  };
  const use = (): [T, typeof set] => [useSyncExternalStore(subscribe, () => value), set];
  return { use, get: () => value, set };
}

/** A shared value that is also kept in localStorage. */
export function persistent<T>(key: string, initial: T, repair: (raw: unknown) => T = (raw) => raw as T) {
  const storageKey = `qrp.${key}`;
  const read = (): T => {
    try {
      const raw = localStorage.getItem(storageKey);
      return raw === null ? initial : repair(JSON.parse(raw));
    } catch {
      return initial; // unreadable or blocked storage must never stop the application
    }
  };
  const store = shared<T>(read());
  const set = (next: T | ((old: T) => T)) => {
    store.set(next);
    try {
      localStorage.setItem(storageKey, JSON.stringify(store.get()));
    } catch {
      /* the value still works for this visit */
    }
  };
  const use = (): [T, typeof set] => [store.use()[0], set];
  return { use, get: store.get, set };
}

export interface Defaults {
  initial_capital: number;
  commission_bps: number;
  slippage_bps: number;
  risk_free_rate: number;
}
export const factoryDefaults: Defaults = {
  initial_capital: 100_000,
  commission_bps: 1,
  slippage_bps: 1,
  risk_free_rate: 0,
};
export const defaults = persistent<Defaults>("defaults", factoryDefaults, (raw) => ({
  ...factoryDefaults,
  ...(raw as Partial<Defaults>),
}));

export function newConfig(datasets: number[] = []): BacktestConfig {
  const d = defaults.get();
  return {
    datasets,
    strategy: { kind: "library", id: "ma_crossover", params: {} },
    start: null,
    end: null,
    frequency: null,
    use_adjusted: false,
    initial_capital: d.initial_capital,
    execution: "next_open",
    costs: {
      commission_bps: d.commission_bps,
      commission_fixed: 0,
      commission_min: 0,
      slippage_bps: d.slippage_bps,
      cash_rate: 0,
      margin_rate: 0,
      borrow_rate: 0,
    },
    sizing: {
      method: "percent_equity",
      value: 1,
      vol_window: 20,
      max_leverage: 1,
      integer_units: false,
      rebalance_every: null,
      rebalance_tolerance: 0,
    },
    risk: {
      stop_loss: null,
      take_profit: null,
      trailing_stop: null,
      max_holding_bars: null,
      max_position_weight: null,
      max_drawdown: null,
      intrabar_policy: "pessimistic",
    },
    benchmark: null,
    risk_free_rate: d.risk_free_rate,
    allow_same_close: false,
    allow_failed_quality: false,
    allow_mixed_basis: false,
  };
}

/** The strategy and settings being worked on, shared by the Strategy Lab, Backtesting and Monte Carlo. */
export const draft = persistent<BacktestConfig>("draft", newConfig(), (raw) => {
  const base = newConfig();
  const old = raw as Partial<BacktestConfig>;
  return {
    ...base,
    ...old,
    costs: { ...base.costs, ...old.costs },
    sizing: { ...base.sizing, ...old.sizing },
    risk: { ...base.risk, ...old.risk },
  };
});

export interface RunOutput {
  kind: string;
  config: Record<string, unknown>;
  result: unknown;
  metrics: Record<string, number | null>;
  /** What was sent, to detect settings changed after the run. */
  submitted: string;
}
/** Last result of each page, so that moving between sections does not lose it. */
export const lastRuns = shared<Record<string, RunOutput | undefined>>({});
export const riskWeights = persistent<Record<string, number>>("risk-weights", {});
