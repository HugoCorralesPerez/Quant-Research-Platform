import { Link } from "react-router";
import { useDatasets, useLibrary, useReference, useSavedStrategies } from "../lib/api";
import { day, num, words } from "../lib/format";
import { persistent } from "../lib/store";
import {
  around,
  buildGrid,
  strategyLabel,
  tunables,
  withDatasets,
  type GridState,
  type Tunable,
} from "../lib/strategy";
import type { BacktestConfig, Costs, Dataset, Objective, StrategyRef } from "../lib/types";
import { Check, Field, Group, NumberField, SelectField, TextField } from "./controls";

const ORIGINS = [
  ["real", "Real data"],
  ["user", "Imported by you"],
  ["synthetic", "Synthetic data"],
] as const;

export function DatasetSelect({
  name = "Dataset",
  value,
  onChange,
  hint,
}: {
  name?: string;
  value: number | null;
  onChange: (id: number, d: Dataset) => void;
  hint?: string;
}) {
  const { data = [] } = useDatasets();
  return (
    <Field name={name} hint={hint}>
      <select
        className="input"
        value={value ?? ""}
        onChange={(e) => {
          const id = Number(e.target.value);
          onChange(
            id,
            data.find((d) => d.version_id === id)!,
          );
        }}
      >
        <option value="" disabled>
          Choose a dataset
        </option>
        {ORIGINS.map(([origin, label]) => {
          const items = data.filter((d) => d.origin === origin);
          return items.length ? (
            <optgroup key={origin} label={label}>
              {items.map((d) => (
                <option key={d.version_id} value={d.version_id}>
                  {d.symbol} · {d.name} · {d.frequency}
                </option>
              ))}
            </optgroup>
          ) : null;
        })}
      </select>
    </Field>
  );
}

export function DatasetChecklist({
  value,
  onChange,
}: {
  value: number[];
  onChange: (ids: number[]) => void;
}) {
  const { data = [] } = useDatasets();
  const chosen = data.filter((d) => value.includes(d.version_id));
  return (
    <div className="form" style={{ gap: 6 }}>
      <div
        className="picker"
        style={{ maxHeight: 220, border: "1px solid var(--line)", padding: "6px 10px" }}
      >
        {ORIGINS.map(([origin, label]) => {
          const items = data.filter((d) => d.origin === origin);
          return items.length ? (
            <fieldset key={origin} style={{ border: 0, padding: 0, margin: "0 0 8px" }}>
              <legend className="muted" style={{ padding: 0, fontSize: 13 }}>
                {label}
              </legend>
              {items.map((d) => (
                <Check
                  key={d.version_id}
                  checked={value.includes(d.version_id)}
                  onChange={(on) =>
                    onChange(on ? [...value, d.version_id] : value.filter((v) => v !== d.version_id))
                  }
                >
                  {d.symbol} <span className="muted">{`${d.currency} ${d.frequency}`}</span>
                </Check>
              ))}
            </fieldset>
          ) : null;
        })}
      </div>
      {chosen.length ? (
        <p className="muted" style={{ fontSize: 13 }}>
          {chosen.length} chosen: {chosen.map((d) => d.symbol).join(", ")}
        </p>
      ) : null}
    </div>
  );
}

const isSwitch = (t: Tunable) => t.integer && t.minimum === 0 && t.maximum === 1;

export function StrategyParams({
  value,
  onChange,
}: {
  value: StrategyRef;
  onChange: (v: StrategyRef) => void;
}) {
  const { data: library = [] } = useLibrary();
  const { data: reference } = useReference();
  const spec = value.kind === "library" ? library.find((s) => s.id === value.id) : undefined;
  const items = tunables(value, library, reference?.indicators ?? []);
  if (!items.length) return null;
  const set = (name: string, v: number) => onChange({ ...value, params: { ...value.params, [name]: v } });
  const describe = (name: string) => spec?.params.find((p) => p.name === name)?.description;
  const label = (name: string) => {
    const text = describe(name);
    return text && text.length <= 28 ? text : spec ? words(name) : name;
  };
  return (
    <div className="form">
      <div className="pair">
        {items
          .filter((t) => !isSwitch(t))
          .map((t) => (
            <NumberField
              key={`${value.id}-${t.name}`}
              name={label(t.name)}
              value={t.value}
              min={Number.isFinite(t.minimum) ? t.minimum : undefined}
              max={Number.isFinite(t.maximum) ? t.maximum : undefined}
              step={t.integer ? 1 : undefined}
              hint={describe(t.name) === label(t.name) ? undefined : describe(t.name)}
              onChange={(v) => v !== null && set(t.name, v)}
            />
          ))}
      </div>
      {items.filter(isSwitch).map((t) => (
        <Check key={t.name} checked={t.value === 1} onChange={(on) => set(t.name, on ? 1 : 0)}>
          {describe(t.name) ?? words(t.name)}
        </Check>
      ))}
    </div>
  );
}

export function StrategySelect({
  value,
  onChange,
}: {
  value: StrategyRef;
  onChange: (v: StrategyRef) => void;
}) {
  const { data: library = [] } = useLibrary();
  const { data: saved = [] } = useSavedStrategies();
  const match = saved.find((s) => JSON.stringify(s.definition) === JSON.stringify(value));
  const current = match ? `s:${match.id}` : value.kind === "library" ? `l:${value.id}` : "draft";
  return (
    <SelectField
      name="Strategy"
      value={current}
      options={[
        ...(current === "draft"
          ? [{ value: "draft", label: `${strategyLabel(value, library)} (not saved)` }]
          : []),
        ...library.map((s) => ({ value: `l:${s.id}`, label: s.name })),
        ...saved.map((s) => ({ value: `s:${s.id}`, label: `${s.name} (saved)` })),
      ]}
      onChange={(v) => {
        if (v.startsWith("l:")) onChange({ kind: "library", id: v.slice(2), params: {} });
        const item = saved.find((s) => `s:${s.id}` === v);
        if (item) onChange(item.definition);
      }}
    />
  );
}

export function Period({
  start,
  end,
  onChange,
}: {
  start: string | null;
  end: string | null;
  onChange: (v: { start: string | null; end: string | null }) => void;
}) {
  return (
    <div className="pair">
      <TextField
        name="From"
        type="date"
        value={start ?? ""}
        onChange={(v) => onChange({ start: v || null, end })}
      />
      <TextField
        name="To"
        type="date"
        value={end ?? ""}
        onChange={(v) => onChange({ start, end: v || null })}
      />
    </div>
  );
}

const CASH = "Annual rate.";
export function CostFields({ value, onChange }: { value: Costs; onChange: (c: Costs) => void }) {
  const set = (key: keyof Costs) => (v: number | null) => onChange({ ...value, [key]: v ?? 0 });
  return (
    <>
      <div className="pair">
        <NumberField
          name="Commission"
          unit="bps"
          min={0}
          value={value.commission_bps}
          onChange={set("commission_bps")}
        />
        <NumberField
          name="Slippage"
          unit="bps"
          min={0}
          value={value.slippage_bps}
          onChange={set("slippage_bps")}
        />
      </div>
      <Group title="Fixed fees and financing">
        <div className="pair">
          <NumberField
            name="Fee per order"
            min={0}
            value={value.commission_fixed}
            onChange={set("commission_fixed")}
          />
          <NumberField
            name="Minimum fee"
            min={0}
            value={value.commission_min}
            onChange={set("commission_min")}
          />
        </div>
        <NumberField
          name="Interest on cash"
          unit="%"
          scale={100}
          hint={CASH}
          value={value.cash_rate}
          onChange={set("cash_rate")}
        />
        <div className="pair">
          <NumberField
            name="Margin loan"
            unit="%"
            scale={100}
            min={0}
            hint={CASH}
            value={value.margin_rate}
            onChange={set("margin_rate")}
          />
          <NumberField
            name="Borrow fee"
            unit="%"
            scale={100}
            min={0}
            hint="Annual, short positions."
            value={value.borrow_rate}
            onChange={set("borrow_rate")}
          />
        </div>
      </Group>
    </>
  );
}

const SIZING: Record<string, { label: string; unit: string; scale: number; start: number; hint: string }> = {
  percent_equity: {
    label: "Share of equity",
    unit: "%",
    scale: 100,
    start: 1,
    hint: "Part of the account in the position.",
  },
  fixed_notional: {
    label: "Fixed amount",
    unit: "",
    scale: 1,
    start: 10_000,
    hint: "Amount invested in each trade.",
  },
  fixed_units: { label: "Fixed units", unit: "", scale: 1, start: 100, hint: "Units bought in each trade." },
  risk_per_trade: {
    label: "Risk per trade",
    unit: "%",
    scale: 100,
    start: 0.01,
    hint: "Equity lost if the stop is hit. Needs a stop loss.",
  },
  volatility_target: {
    label: "Volatility target",
    unit: "%",
    scale: 100,
    start: 0.1,
    hint: "Annual volatility the position aims for.",
  },
};

export function BacktestFields({
  value,
  onChange,
}: {
  value: BacktestConfig;
  onChange: (c: BacktestConfig) => void;
}) {
  const { data = [] } = useDatasets();
  const chosen = data.find((d) => d.version_id === value.datasets[0]);
  const patch = (p: Partial<BacktestConfig>) => onChange({ ...value, ...p });
  const sizing = SIZING[value.sizing.method] ?? SIZING.percent_equity!;
  const risk = value.risk;
  const setRisk = (p: Partial<BacktestConfig["risk"]>) => patch({ risk: { ...risk, ...p } });
  return (
    <div className="form">
      <DatasetSelect
        value={value.datasets[0] ?? null}
        hint={
          chosen
            ? `${day(chosen.start)} to ${day(chosen.end)}, ${num(chosen.rows, 0)} bars, ${chosen.source}`
            : undefined
        }
        onChange={(id) => onChange(withDatasets(value, [id], data))}
      />
      <Group
        title={
          value.datasets.length > 1
            ? `${value.datasets.length} datasets traded together`
            : "Trade several datasets"
        }
      >
        <DatasetChecklist
          value={value.datasets}
          onChange={(ids) => onChange(withDatasets(value, ids, data))}
        />
        <p className="muted" style={{ fontSize: 13 }}>
          The capital is shared. All of them need the same currency and frequency.
        </p>
      </Group>
      <StrategySelect value={value.strategy} onChange={(strategy) => patch({ strategy })} />
      <StrategyParams value={value.strategy} onChange={(strategy) => patch({ strategy })} />
      <Link to="/strategies" className="muted">
        Open in the Strategy Lab
      </Link>
      <Period start={value.start} end={value.end} onChange={patch} />
      <NumberField
        name="Initial capital"
        unit={chosen?.currency}
        min={1}
        value={value.initial_capital}
        onChange={(v) => v !== null && patch({ initial_capital: v })}
      />
      <CostFields value={value.costs} onChange={(costs) => patch({ costs })} />
      <Group title="Execution">
        <SelectField
          name="Orders are filled at"
          value={value.execution}
          hint={
            chosen?.close_only
              ? "This dataset has only closing prices, so the next open does not exist."
              : value.execution === "same_close"
                ? "Uses the price that produced the signal. Only for comparison."
                : "Signals use the close of a bar; the order waits for the next one."
          }
          options={[
            { value: "next_open", label: "Next open", disabled: chosen?.close_only },
            { value: "next_close", label: "Next close" },
            { value: "same_close", label: "Same close (optimistic)" },
          ]}
          onChange={(v) =>
            patch({ execution: v as BacktestConfig["execution"], allow_same_close: v === "same_close" })
          }
        />
        <DatasetSelect
          name="Benchmark"
          value={value.benchmark ?? value.datasets[0] ?? null}
          hint="Bought at the start and held, with the same costs."
          onChange={(id) => patch({ benchmark: id === value.datasets[0] ? null : id })}
        />
        <NumberField
          name="Risk-free rate"
          unit="%"
          scale={100}
          hint="Annual. Used by the Sharpe and Sortino ratios."
          value={value.risk_free_rate}
          onChange={(v) => patch({ risk_free_rate: v ?? 0 })}
        />
      </Group>
      <Group title="Position size">
        <SelectField
          name="Method"
          value={value.sizing.method}
          options={Object.entries(SIZING).map(([id, s]) => ({ value: id, label: s.label }))}
          onChange={(method) => patch({ sizing: { ...value.sizing, method, value: SIZING[method]!.start } })}
        />
        <div className="pair">
          <NumberField
            key={value.sizing.method}
            name="Size"
            unit={sizing.unit}
            scale={sizing.scale}
            hint={sizing.hint}
            value={value.sizing.value}
            onChange={(v) => v !== null && patch({ sizing: { ...value.sizing, value: v } })}
          />
          <NumberField
            name="Maximum leverage"
            unit="×"
            min={0.1}
            value={value.sizing.max_leverage}
            onChange={(v) => v !== null && patch({ sizing: { ...value.sizing, max_leverage: v } })}
          />
        </div>
        <Check
          checked={value.sizing.integer_units}
          onChange={(integer_units) => patch({ sizing: { ...value.sizing, integer_units } })}
        >
          Whole units only
        </Check>
      </Group>
      <Group title="Exits and limits">
        <div className="pair">
          <NumberField
            name="Stop loss"
            optional
            unit="%"
            scale={100}
            min={0}
            value={risk.stop_loss}
            onChange={(v) => setRisk({ stop_loss: v })}
          />
          <NumberField
            name="Take profit"
            optional
            unit="%"
            scale={100}
            min={0}
            value={risk.take_profit}
            onChange={(v) => setRisk({ take_profit: v })}
          />
          <NumberField
            name="Trailing stop"
            optional
            unit="%"
            scale={100}
            min={0}
            value={risk.trailing_stop}
            onChange={(v) => setRisk({ trailing_stop: v })}
          />
          <NumberField
            name="Longest holding"
            optional
            unit="bars"
            min={1}
            step={1}
            value={risk.max_holding_bars}
            onChange={(v) => setRisk({ max_holding_bars: v })}
          />
          <NumberField
            name="Largest position"
            optional
            unit="%"
            scale={100}
            min={0}
            value={risk.max_position_weight}
            onChange={(v) => setRisk({ max_position_weight: v })}
          />
          <NumberField
            name="Stop trading at drawdown"
            optional
            unit="%"
            scale={100}
            min={0}
            value={risk.max_drawdown}
            onChange={(v) => setRisk({ max_drawdown: v })}
          />
        </div>
        <SelectField
          name="If stop and target fall in the same bar"
          value={risk.intrabar_policy}
          options={[
            { value: "pessimistic", label: "Assume the stop came first" },
            { value: "optimistic", label: "Assume the target came first" },
          ]}
          onChange={(v) => setRisk({ intrabar_policy: v as "pessimistic" | "optimistic" })}
        />
      </Group>
      {chosen?.quality.status === "fail" ? (
        <Check
          checked={value.allow_failed_quality}
          onChange={(allow_failed_quality) => patch({ allow_failed_quality })}
        >
          Use this dataset although it failed the quality checks
        </Check>
      ) : null}
    </div>
  );
}

// -- parameter grid ----------------------------------------------------------------------------------

const grids = persistent<Record<string, Record<string, string>>>("grids", {});
export const MAX_COMBINATIONS = 900;

/** Values to try for each parameter. Two parameters start filled in and the rest stay fixed. */
export function useGrid(ref: StrategyRef) {
  const { data: library = [] } = useLibrary();
  const { data: reference } = useReference();
  const [all, setAll] = grids.use();
  const items = tunables(ref, library, reference?.indicators ?? []);
  const key = `${ref.kind}:${ref.id}`;
  const text = { ...Object.fromEntries(items.slice(0, 2).map((t) => [t.name, around(t)])), ...all[key] };
  const state: GridState = buildGrid(
    text,
    items.map((t) => t.name),
  );
  return {
    ...state,
    items,
    text,
    set: (name: string, value: string) => setAll((old) => ({ ...old, [key]: { ...text, [name]: value } })),
  };
}

export const OBJECTIVES: { value: Objective; label: string }[] = [
  { value: "sharpe", label: "Sharpe ratio" },
  { value: "cagr", label: "Annual growth (CAGR)" },
  { value: "calmar", label: "Calmar ratio" },
  { value: "total_return", label: "Total return" },
];

export function GridFields({ grid }: { grid: ReturnType<typeof useGrid> }) {
  if (!grid.items.length)
    return (
      <p className="muted">
        This strategy has no parameters to vary. Choose another one or add parameters to it.
      </p>
    );
  return (
    <div className="form">
      {grid.items.map((t) => (
        <TextField
          key={t.name}
          name={`Values of ${t.name.replace(/_/g, " ")}`}
          value={grid.text[t.name] ?? ""}
          placeholder={`Fixed at ${t.value}`}
          invalid={!!grid.errors[t.name]}
          hint={grid.errors[t.name]}
          onChange={(v) => grid.set(t.name, v)}
        />
      ))}
      <p className="muted" style={{ fontSize: 13 }}>
        Separate values with commas, or write a range as from:to:step. {num(grid.combinations, 0)}{" "}
        combinations
        {grid.combinations > MAX_COMBINATIONS ? `; the maximum is ${num(MAX_COMBINATIONS, 0)}` : ""}.
      </p>
    </div>
  );
}
