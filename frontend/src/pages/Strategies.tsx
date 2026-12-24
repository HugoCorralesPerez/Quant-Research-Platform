import { useMutation, useQuery, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import { Plus, ShieldCheck, Trash2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import type { ChartSpec, Role } from "../charts/spec";
import { api, useDatasets, useLibrary, useReference, useSavedStrategies } from "../lib/api";
import { day, num, parameter, pct, words } from "../lib/format";
import { draft } from "../lib/store";
import {
  PYTHON_TEMPLATE,
  ruleReferences,
  RULES_TEMPLATE,
  strategyLabel,
  withDatasets,
} from "../lib/strategy";
import type {
  Condition,
  IndicatorInfo,
  Operand,
  RuleGroup,
  Rules,
  SavedStrategy,
  SignalPreview,
  StrategyRef,
} from "../lib/types";
import { Button, Check, Field, IconButton, NumberField, SelectField, TextField } from "../ui/controls";
import { Callout, Dialog, ErrorBox, Figures, OriginBadge } from "../ui/feedback";
import { DatasetSelect, StrategyParams } from "../ui/forms";
import { ChartPanel, Panel } from "../ui/panels";

const OPS: { value: Condition["op"]; label: string }[] = [
  { value: "gt", label: "is above" },
  { value: "lt", label: "is below" },
  { value: "crosses_above", label: "crosses above" },
  { value: "crosses_below", label: "crosses below" },
];

function OperandField({
  label,
  value,
  refs,
  onChange,
}: {
  label: string;
  value: Operand;
  refs: string[];
  onChange: (o: Operand) => void;
}) {
  const isNumber = value.value !== null && value.value !== undefined;
  return (
    <span style={{ display: "grid", gridTemplateColumns: isNumber ? "1fr 76px" : "1fr", gap: 4 }}>
      <select
        className="input"
        aria-label={label}
        value={isNumber ? "#" : (value.ref ?? "")}
        onChange={(e) =>
          onChange(e.target.value === "#" ? { value: 0 } : { ref: e.target.value, lag: value.lag ?? 0 })
        }
      >
        {!isNumber && !refs.includes(value.ref ?? "") ? (
          <option value={value.ref ?? ""}>{value.ref} (missing)</option>
        ) : null}
        {refs.map((r) => (
          <option key={r}>{r}</option>
        ))}
        <option value="#">Number</option>
      </select>
      {isNumber ? (
        <input
          className="input"
          type="number"
          step="any"
          aria-label={`${label}, number`}
          value={value.value!}
          onChange={(e) => onChange({ value: Number(e.target.value) })}
        />
      ) : null}
    </span>
  );
}

function GroupEditor({
  title,
  group,
  refs,
  onChange,
}: {
  title: string;
  group: RuleGroup;
  refs: string[];
  onChange: (g: RuleGroup) => void;
}) {
  const set = (i: number, c: Condition) =>
    onChange({ ...group, conditions: group.conditions.map((x, k) => (k === i ? c : x)) });
  return (
    <Panel
      title={title}
      tools={
        <select
          className="input"
          style={{ width: 170 }}
          aria-label={`${title}: how conditions combine`}
          value={group.mode}
          onChange={(e) => onChange({ ...group, mode: e.target.value as "all" | "any" })}
        >
          <option value="all">All conditions</option>
          <option value="any">Any condition</option>
        </select>
      }
    >
      <div className="form" style={{ gap: 6 }}>
        {group.conditions.map((c, i) => (
          <div className="rule" key={i}>
            <OperandField
              label={`${title}, condition ${i + 1}, left side`}
              value={c.left}
              refs={refs}
              onChange={(left) => set(i, { ...c, left })}
            />
            <select
              className="input"
              aria-label={`${title}, condition ${i + 1}, comparison`}
              value={c.op}
              onChange={(e) => set(i, { ...c, op: e.target.value as Condition["op"] })}
            >
              {OPS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <OperandField
              label={`${title}, condition ${i + 1}, right side`}
              value={c.right}
              refs={refs}
              onChange={(right) => set(i, { ...c, right })}
            />
            <IconButton
              label="Remove condition"
              disabled={group.conditions.length === 1}
              onClick={() => onChange({ ...group, conditions: group.conditions.filter((_, k) => k !== i) })}
            >
              <X size={14} />
            </IconButton>
          </div>
        ))}
        <div>
          <Button
            variant="quiet"
            onClick={() =>
              onChange({
                ...group,
                conditions: [
                  ...group.conditions,
                  { left: { ref: "close" }, op: "gt", right: { ref: refs.at(-1) } },
                ],
              })
            }
          >
            <Plus size={14} /> Condition
          </Button>
        </div>
      </div>
    </Panel>
  );
}

const one = (op: Condition["op"], refs: string[]): RuleGroup => ({
  mode: "all",
  conditions: [{ left: { ref: "close" }, op, right: { ref: refs.at(-1) } }],
});

export function RuleBuilder({
  rules,
  catalogue,
  onChange,
}: {
  rules: Rules;
  catalogue: IndicatorInfo[];
  onChange: (r: Rules) => void;
}) {
  const refs = ruleReferences(rules, catalogue);
  const setIndicator = (i: number, patch: Partial<Rules["indicators"][number]>) =>
    onChange({ ...rules, indicators: rules.indicators.map((x, k) => (k === i ? { ...x, ...patch } : x)) });
  const side = (name: "long" | "short", on: boolean) =>
    onChange({
      ...rules,
      [`entry_${name}`]: on ? one(name === "long" ? "crosses_above" : "crosses_below", refs) : null,
      [`exit_${name}`]: on ? one(name === "long" ? "crosses_below" : "crosses_above", refs) : null,
    });
  return (
    <div className="stack">
      <Panel title="Indicators">
        <div className="form" style={{ gap: 8 }}>
          {rules.indicators.map((x, i) => {
            const info = catalogue.find((c) => c.id === x.type);
            return (
              <div
                key={i}
                style={{
                  display: "grid",
                  gridTemplateColumns: "120px minmax(140px,1fr) minmax(0,1.4fr) 26px",
                  gap: 6,
                  alignItems: "end",
                }}
              >
                <TextField
                  name="Name"
                  value={x.id}
                  invalid={!/^[a-z][a-z0-9_]{0,31}$/.test(x.id)}
                  onChange={(id) => setIndicator(i, { id })}
                />
                <SelectField
                  name="Indicator"
                  value={x.type}
                  options={catalogue.map((c) => ({ value: c.id, label: c.name }))}
                  onChange={(type) =>
                    setIndicator(i, {
                      type,
                      params: Object.fromEntries(
                        (catalogue.find((c) => c.id === type)?.params ?? []).map((p) => [p.name, p.default]),
                      ),
                    })
                  }
                />
                <div style={{ display: "grid", gridAutoFlow: "column", gridAutoColumns: "1fr", gap: 6 }}>
                  {info?.params.map((p) => (
                    <NumberField
                      key={`${x.type}${p.name}`}
                      name={parameter(p.name)}
                      min={p.minimum}
                      max={p.maximum}
                      step={p.integer ? 1 : undefined}
                      value={x.params[p.name] ?? p.default}
                      onChange={(v) =>
                        v !== null && setIndicator(i, { params: { ...x.params, [p.name]: v } })
                      }
                    />
                  ))}
                </div>
                <IconButton
                  label={`Remove ${x.id}`}
                  style={{ marginBottom: 2 }}
                  onClick={() =>
                    onChange({ ...rules, indicators: rules.indicators.filter((_, k) => k !== i) })
                  }
                >
                  <X size={14} />
                </IconButton>
              </div>
            );
          })}
          <div>
            <Button
              variant="quiet"
              disabled={rules.indicators.length >= 12}
              onClick={() =>
                onChange({
                  ...rules,
                  indicators: [
                    ...rules.indicators,
                    { id: `ind_${rules.indicators.length + 1}`, type: "sma", params: { n: 50 } },
                  ],
                })
              }
            >
              <Plus size={14} /> Indicator
            </Button>
          </div>
        </div>
      </Panel>
      <div className="row">
        <Check checked={!!rules.entry_long} onChange={(on) => side("long", on)}>
          Long positions
        </Check>
        <Check checked={!!rules.entry_short} onChange={(on) => side("short", on)}>
          Short positions
        </Check>
      </div>
      {(["entry_long", "exit_long", "entry_short", "exit_short"] as const).map((key) => {
        const group = rules[key];
        const title = {
          entry_long: "Buy when",
          exit_long: "Close the long position when",
          entry_short: "Sell short when",
          exit_short: "Close the short position when",
        }[key];
        return group ? (
          <GroupEditor
            key={key}
            title={title}
            group={group}
            refs={refs}
            onChange={(g) => onChange({ ...rules, [key]: g })}
          />
        ) : null;
      })}
    </div>
  );
}

function Signals({ strategy }: { strategy: StrategyRef }) {
  const [config, setConfig] = draft.use();
  const { data: datasets = [] } = useDatasets();
  const id = config.datasets[0];
  const dataset = datasets.find((d) => d.version_id === id);
  const body = { dataset: id, strategy };
  const preview = useMutation({ mutationFn: () => api.post<SignalPreview>("/strategies/signals", body) });
  const live = useQuery({
    queryKey: ["signals", body],
    queryFn: () => api.post<SignalPreview>("/strategies/signals", body),
    enabled: !!dataset && strategy.kind === "library",
    placeholderData: keepPreviousData,
    retry: false,
  });
  const audit = useMutation({
    mutationFn: () =>
      api.post<{ passed: boolean; checks: number; violation: Record<string, unknown> | null }>(
        "/strategies/audit",
        body,
      ),
  });
  const s = strategy.kind === "library" ? live.data : preview.data;
  const spec = useMemo<ChartSpec | null>(() => {
    if (!s) return null;
    const roles: Role[] = ["accent2", "accent3", "accent4", "accent5"];
    const at = new Map(s.time.map((t, i) => [t, s.close[i]!]));
    return {
      kind: "line",
      time: true,
      unit: "price",
      x: s.time,
      series: [
        { name: s.symbol, values: s.close, role: "price" },
        ...s.overlays.map((o, i) => ({ name: o.name, values: o.values, role: roles[i % 4]! })),
      ],
      markers: s.changes.map((c) => ({
        x: c.time,
        y: at.get(c.time)!,
        kind: c.target === 0 ? ("exit" as const) : ("entry" as const),
      })),
    };
  }, [s]);
  const target = useMemo<ChartSpec | null>(
    () =>
      s
        ? {
            kind: "line",
            time: true,
            unit: "percent",
            x: s.time,
            series: [{ name: "Position", values: s.target, role: "strategy", step: true, area: true }],
          }
        : null,
    [s],
  );
  return (
    <div className="stack">
      <Panel title="Try it on data">
        <div className="row" style={{ alignItems: "end" }}>
          <div style={{ flex: "1 1 260px" }}>
            <DatasetSelect
              value={dataset ? id! : null}
              onChange={(v) => setConfig(withDatasets(config, [v], datasets))}
            />
          </div>
          {strategy.kind !== "library" ? (
            <Button disabled={!dataset || preview.isPending} onClick={() => preview.mutate()}>
              {preview.isPending ? "Calculating" : "Show signals"}
            </Button>
          ) : null}
          <Button disabled={!dataset || audit.isPending} onClick={() => audit.mutate()}>
            <ShieldCheck size={14} /> {audit.isPending ? "Checking" : "Check for look-ahead"}
          </Button>
        </div>
      </Panel>
      <ErrorBox error={live.error ?? preview.error ?? audit.error} />
      {audit.data ? (
        <Callout tone={audit.data.passed ? "ok" : "bad"}>
          {audit.data.passed ? (
            <>
              <strong>No look-ahead found.</strong> The signals were recalculated {num(audit.data.checks, 0)}{" "}
              times with the future removed or changed, and past signals did not move.
            </>
          ) : (
            <>
              <strong>The strategy uses the future.</strong> Its past signals change when later prices change
              {audit.data.violation?.time ? `, first on ${day(String(audit.data.violation.time))}` : ""}. Any
              backtest of it would be false.
            </>
          )}
        </Callout>
      ) : null}
      {s && spec && target ? (
        <>
          <Figures
            items={[
              { id: "c", label: "Position changes", value: num(s.changes.length, 0) },
              { id: "e", label: "Time in the market", value: pct(s.exposure, 1) },
              { id: "w", label: "Warm-up", value: num(s.warmup, 0), context: "bars before the first signal" },
              {
                id: "l",
                label: "Last position",
                value: pct(s.target.at(-1), 0),
                context: day(s.time.at(-1)),
              },
            ]}
          />
          <ChartPanel
            title={`Signals on ${s.symbol}`}
            height={330}
            spec={spec}
            note="Position wanted at the close of each bar, before orders and costs."
            tools={s.origin === "synthetic" ? <OriginBadge origin="synthetic" /> : undefined}
          />
          <ChartPanel title="Position" height={150} spec={target} />
        </>
      ) : null}
    </div>
  );
}

function SaveDialog({
  strategy,
  current,
  onClose,
}: {
  strategy: StrategyRef;
  current: SavedStrategy | undefined;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const { data: library } = useLibrary();
  const [name, setName] = useState(
    current?.name ?? (strategy.kind === "library" ? strategyLabel(strategy, library) : ""),
  );
  const [description, setDescription] = useState(current?.description ?? "");
  const [hypothesis, setHypothesis] = useState(
    current?.hypothesis ??
      library?.find((s) => strategy.kind === "library" && s.id === strategy.id)?.hypothesis ??
      "",
  );
  const [, setConfig] = draft.use();
  const save = useMutation({
    mutationFn: () => {
      const body = { name, description, hypothesis, definition: { ...strategy, name } };
      return current && current.name === name
        ? api.put<SavedStrategy>(`/strategies/${current.id}`, body)
        : api.post<SavedStrategy>("/strategies", body);
    },
    onSuccess: async (s) => {
      await client.invalidateQueries({ queryKey: ["strategies"] });
      setConfig((c) => ({ ...c, strategy: s.definition }));
      onClose();
    },
  });
  return (
    <Dialog
      title="Save strategy"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
            {current && current.name === name ? "Replace saved strategy" : "Save strategy"}
          </Button>
        </>
      }
    >
      <div className="form">
        <TextField name="Name" value={name} onChange={setName} />
        <Field name="Why should it work?">
          <textarea
            className="input"
            rows={3}
            value={hypothesis}
            onChange={(e) => setHypothesis(e.target.value)}
          />
        </Field>
        <Field name="Description">
          <textarea
            className="input"
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <ErrorBox error={save.error} />
      </div>
    </Dialog>
  );
}

export default function Strategies() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [config, setConfig] = draft.use();
  const strategy = config.strategy;
  const setStrategy = (s: StrategyRef) => setConfig({ ...config, strategy: s });
  const { data: library = [] } = useLibrary();
  const { data: saved = [] } = useSavedStrategies();
  const { data: reference } = useReference();
  const [saving, setSaving] = useState(false);
  const spec = strategy.kind === "library" ? library.find((s) => s.id === strategy.id) : undefined;
  const current = saved.find((s) => s.name === strategy.name);
  const remove = useMutation({
    mutationFn: (id: number) => api.delete(`/strategies/${id}`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["strategies"] }),
  });
  return (
    <>
      <div className="page-head">
        <h1>Strategy Lab</h1>
        <div className="actions">
          <Button onClick={() => setSaving(true)}>Save strategy</Button>
          <Button variant="primary" onClick={() => void navigate("/backtesting")}>
            Backtest it
          </Button>
        </div>
      </div>
      <div className="workbench">
        <aside className="side list panel" aria-label="Strategies">
          <div className="picker">
            <button
              type="button"
              aria-current={strategy.kind === "rules" && !current}
              onClick={() =>
                setStrategy({ kind: "rules", id: "Rule strategy", params: {}, rules: RULES_TEMPLATE })
              }
            >
              <strong>Build with rules</strong>
              <span />
              <span className="sub">Conditions on prices and indicators</span>
            </button>
            <button
              type="button"
              aria-current={strategy.kind === "python" && !current}
              onClick={() =>
                setStrategy({
                  kind: "python",
                  id: "Python strategy",
                  params: { fast: 20, slow: 100 },
                  code: PYTHON_TEMPLATE,
                })
              }
            >
              <strong>Write in Python</strong>
              <span />
              <span className="sub">Runs in an isolated process</span>
            </button>
            {saved.map((s) => (
              <button
                key={s.id}
                type="button"
                aria-current={current?.id === s.id}
                onClick={() => setStrategy(s.definition)}
              >
                <strong>{s.name}</strong>
                <span className="badge">Saved</span>
                <span className="sub">
                  {s.kind === "python"
                    ? "Python"
                    : s.kind === "rules"
                      ? "Rules"
                      : library.find((l) => l.id === s.definition.id)?.name}
                </span>
              </button>
            ))}
            {library.map((s) => (
              <button
                key={s.id}
                type="button"
                aria-current={!current && strategy.kind === "library" && strategy.id === s.id}
                onClick={() => setStrategy({ kind: "library", id: s.id, params: {} })}
              >
                <strong>{s.name}</strong>
                <span />
                <span className="sub">{words(s.category)}</span>
              </button>
            ))}
          </div>
        </aside>
        <div className="stack">
          {spec ? (
            <div className="cols">
              <Panel title={spec.name}>
                <div className="stack">
                  <p className="prose">{spec.description}</p>
                  <p className="prose">{spec.hypothesis}</p>
                  <StrategyParams value={strategy} onChange={setStrategy} />
                </div>
              </Panel>
              <Panel title="Rules, risks and limits">
                <ul className="prose">
                  {[...spec.rules, ...spec.risks, ...spec.limitations].map((t) => (
                    <li key={t}>{t}</li>
                  ))}
                </ul>
              </Panel>
            </div>
          ) : null}
          {strategy.kind === "rules" && strategy.rules && reference ? (
            <RuleBuilder
              rules={strategy.rules}
              catalogue={reference.indicators}
              onChange={(rules) => setStrategy({ ...strategy, rules })}
            />
          ) : null}
          {strategy.kind === "python" ? <PythonEditor value={strategy} onChange={setStrategy} /> : null}
          <Signals key={`${strategy.kind}${strategy.id}${strategy.name ?? ""}`} strategy={strategy} />
          {current ? (
            <div>
              <Button
                variant="danger"
                disabled={remove.isPending}
                onClick={() =>
                  remove.mutate(current.id, {
                    onSuccess: () => setStrategy({ kind: "library", id: "ma_crossover", params: {} }),
                  })
                }
              >
                <Trash2 size={14} /> Delete saved strategy
              </Button>
            </div>
          ) : null}
        </div>
      </div>
      {saving ? <SaveDialog strategy={strategy} current={current} onClose={() => setSaving(false)} /> : null}
    </>
  );
}

/** Tab inserts spaces, except right after Escape, so the keyboard can always leave the editor. */
export function CodeArea({
  value,
  onChange,
  label,
  rows = 16,
}: {
  value: string;
  onChange: (v: string) => void;
  label: string;
  rows?: number;
}) {
  const [leave, setLeave] = useState(false);
  return (
    <textarea
      className="input code"
      aria-label={label}
      spellCheck={false}
      rows={rows}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Escape") return setLeave(true);
        if (e.key === "Tab" && !leave && !e.shiftKey) {
          e.preventDefault();
          const el = e.currentTarget;
          el.setRangeText("    ", el.selectionStart, el.selectionEnd, "end");
          onChange(el.value);
        }
        setLeave(false);
      }}
    />
  );
}

function PythonEditor({ value, onChange }: { value: StrategyRef; onChange: (s: StrategyRef) => void }) {
  const [text, setText] = useState(JSON.stringify(value.params));
  const [bad, setBad] = useState(false);
  return (
    <Panel title="Python code">
      <div className="form">
        <CodeArea
          label="Strategy code"
          rows={18}
          value={value.code ?? ""}
          onChange={(code) => onChange({ ...value, code })}
        />
        <TextField
          name="Parameters"
          value={text}
          invalid={bad}
          hint={
            bad
              ? 'Write them as {"fast": 20, "slow": 100}.'
              : "Numbers the code can read and a sweep can vary."
          }
          onChange={(v) => {
            setText(v);
            try {
              const params = JSON.parse(v) as Record<string, number>;
              const valid =
                !!params &&
                !Array.isArray(params) &&
                Object.values(params).every((x) => typeof x === "number");
              setBad(!valid);
              if (valid) onChange({ ...value, params });
            } catch {
              setBad(true);
            }
          }}
        />
        <p className="muted">
          It can import NumPy, pandas, SciPy, statsmodels and a few standard modules. The code runs in a
          separate process with a time limit; on macOS the system also blocks its network access. There is no
          memory limit. Isolation prevents accidents, not attacks, so do not run code you do not trust.
        </p>
      </div>
    </Panel>
  );
}
