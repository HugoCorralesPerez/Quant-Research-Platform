import { useMemo, useState } from "react";
import type { ChartSpec, Role } from "../charts/spec";
import { day, num, pct, words, pValue } from "../lib/format";
import type {
  MLResult,
  MonteCarloPath,
  MonteCarloResult,
  Num,
  PortfolioAnalysis,
  PortfolioSimulation,
  RiskResult,
} from "../lib/types";
import { Segmented, Tabs } from "../ui/controls";
import { DataTable, type Column } from "../ui/DataTable";
import { Callout, Evidence, Figures, Help, Notes, type Segment } from "../ui/feedback";
import { ChartPanel, Panel } from "../ui/panels";
import { BacktestView, DrawdownTable, MetricsTable } from "./results";

/** One colour for each allocation method, wherever it appears. */
const METHOD: Record<string, { label: string; role: Role }> = {
  equal_weight: { label: "Equal weight", role: "strategy" },
  min_variance: { label: "Minimum variance", role: "accent2" },
  max_sharpe: { label: "Maximum Sharpe", role: "accent3" },
  risk_parity: { label: "Risk parity", role: "accent4" },
  mean_variance: { label: "Mean-variance", role: "accent5" },
  custom: { label: "Your weights", role: "accent6" },
  buy_and_hold: { label: "Buy and hold", role: "benchmark" },
};
export const methodLabel = (id: string) => METHOD[id]?.label ?? words(id);
const methodRole = (id: string): Role => METHOD[id]?.role ?? "muted";

const correlation = (symbols: string[], cells: Num[][]): ChartSpec => ({
  kind: "heatmap",
  unit: "ratio",
  diverging: true,
  range: [-1, 1],
  x: symbols,
  y: symbols,
  cells,
});

const VERDICT = {
  better: "predicts better than",
  worse: "predicts worse than",
  unclear: "is not clearly better or worse than",
};

export function AllocationView({ r, synthetic }: { r: PortfolioAnalysis; synthetic: boolean }) {
  const ok = useMemo(() => Object.entries(r.allocations).filter(([, a]) => !a.error), [r]);
  const failed = Object.entries(r.allocations).filter(([, a]) => a.error);
  const estimated = ok.filter(([, a]) => a.sensitivity);
  const [picked, setMethod] = useState("");
  const [method, chosen] = estimated.find(([id]) => id === picked) ?? estimated[0] ?? ["", undefined];
  const frontier = useMemo<ChartSpec>(
    () => ({
      kind: "scatter",
      unit: "percent",
      xUnit: "percent",
      xLabel: "Annual volatility",
      yLabel: "Expected annual return",
      groups: [
        {
          name: "Efficient frontier",
          role: "muted",
          line: true,
          points: r.frontier.map((p) => ({ x: p.volatility, y: p.return, label: "Frontier" })),
        },
        {
          name: "Assets",
          role: "price",
          points: r.symbols.map((s, i) => ({ x: r.volatility[i]!, y: r.expected_returns[i]!, label: s })),
        },
        ...ok.map(([id, a]) => ({
          name: methodLabel(id),
          role: methodRole(id),
          points: [{ x: a.volatility, y: a.expected_return, label: methodLabel(id) }],
        })),
      ],
    }),
    [r, ok],
  );
  type Row = { id: string; a: (typeof ok)[number][1] };
  return (
    <div className="stack">
      <Evidence title="Allocation" synthetic={synthetic} rows={[[{ from: r.start, to: r.end, use: "in" }]]}>
        <span className="muted">
          {num(r.observations, 0)} joint returns. The weights were fitted to these same dates.
        </span>
      </Evidence>
      <Notes title="Read before using these weights" items={r.warnings} tone="warn" />
      <Panel title="Weights" flush>
        <DataTable
          rows={ok.map(([id, a]): Row => ({ id, a }))}
          rowKey={(x) => x.id}
          columns={[
            { id: "m", label: "Method", value: (x) => methodLabel(x.id) },
            ...r.symbols.map((s, i): Column<Row> => ({
              id: s,
              label: s,
              numeric: true,
              value: (x) => x.a.weights[i],
              render: (x) => pct(x.a.weights[i], 1),
            })),
            {
              id: "ret",
              label: "Expected return",
              numeric: true,
              value: (x) => x.a.expected_return,
              render: (x) => pct(x.a.expected_return),
            },
            {
              id: "vol",
              label: "Volatility",
              numeric: true,
              value: (x) => x.a.volatility,
              render: (x) => pct(x.a.volatility),
            },
            {
              id: "sh",
              label: "Sharpe",
              numeric: true,
              value: (x) => x.a.sharpe,
              render: (x) => num(x.a.sharpe),
            },
          ]}
        />
      </Panel>
      {failed.map(([id, a]) => (
        <Callout key={id} tone="bad">
          {methodLabel(id)}: {a.error}
        </Callout>
      ))}
      <div className="cols">
        <ChartPanel
          title="Risk and expected return"
          height={340}
          spec={frontier}
          note="Expected returns are historical averages and carry large errors."
        />
        <ChartPanel
          title="Correlation of returns"
          height={340}
          spec={useMemo(() => correlation(r.symbols, r.correlation), [r])}
        />
        {chosen?.sensitivity ? (
          <Panel
            title="How stable are the weights?"
            className="wide"
            tools={
              <Segmented
                label="Method"
                value={method}
                onChange={setMethod}
                items={estimated.map(([id]) => ({ id, label: methodLabel(id) }))}
              />
            }
          >
            <DataTable
              rows={r.symbols.map((s, i) => ({ s, i }))}
              rowKey={(x) => x.s}
              columns={[
                { id: "s", label: "Asset", value: (x) => x.s },
                {
                  id: "w",
                  label: "Weight",
                  numeric: true,
                  value: (x) => chosen.weights[x.i],
                  render: (x) => pct(chosen.weights[x.i], 1),
                },
                {
                  id: "lo",
                  label: "5th percentile",
                  numeric: true,
                  value: (x) => chosen.sensitivity!.p5[x.i],
                  render: (x) => pct(chosen.sensitivity!.p5[x.i], 1),
                },
                {
                  id: "hi",
                  label: "95th percentile",
                  numeric: true,
                  value: (x) => chosen.sensitivity!.p95[x.i],
                  render: (x) => pct(chosen.sensitivity!.p95[x.i], 1),
                },
                {
                  id: "er",
                  label: "Expected return",
                  numeric: true,
                  value: (x) => r.expected_returns[x.i],
                  render: (x) => `${pct(r.expected_returns[x.i])} ± ${pct(r.expected_return_se[x.i])}`,
                },
              ]}
            />
            <p className="note">
              Weights obtained again from resampled history. A wide range means that the optimiser is reacting
              to noise.
            </p>
          </Panel>
        ) : null}
      </div>
      <Notes title="Assumptions" items={r.assumptions} />
    </div>
  );
}

export function PortfolioView({ r, synthetic }: { r: PortfolioSimulation; synthetic: boolean }) {
  const ok = Object.entries(r.results).filter(([, x]) => !x.error);
  const equity = useMemo<ChartSpec>(
    () => ({
      kind: "line",
      time: true,
      unit: "currency",
      x: r.time,
      series: Object.entries(r.results)
        .filter(([, x]) => !x.error)
        .map(([id, x]) => ({ name: methodLabel(id), values: x.equity, role: methodRole(id) })),
    }),
    [r],
  );
  const drawdown = useMemo<ChartSpec>(
    () => ({
      kind: "line",
      time: true,
      unit: "percent",
      x: r.time,
      series: Object.entries(r.results)
        .filter(([, x]) => !x.error)
        .map(([id, x]) => ({ name: methodLabel(id), values: x.drawdown, role: methodRole(id) })),
    }),
    [r],
  );
  return (
    <div className="stack">
      <Evidence
        title={`Simulated portfolios of ${r.symbols.join(", ")}`}
        synthetic={synthetic}
        rows={[[{ from: r.time[0]!, to: r.time.at(-1)!, use: "out" }]]}
      >
        <span className="muted">{num(r.rebalances, 0)} rebalances. Each one uses only earlier data.</span>
      </Evidence>
      <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
      <ChartPanel title="Account value" height={330} spec={equity} />
      <ChartPanel title="Drawdown" height={220} spec={drawdown} />
      <Panel title="Metrics, net of costs" flush>
        <MetricsTable columns={ok.map(([id, x]) => ({ label: methodLabel(id), metrics: x.metrics }))} />
      </Panel>
      {Object.entries(r.results)
        .filter(([, x]) => x.error)
        .map(([id, x]) => (
          <Callout key={id} tone="bad">
            {methodLabel(id)}: {x.error}
          </Callout>
        ))}
      <Notes title="Assumptions" items={r.assumptions} />
    </div>
  );
}

const LIMIT_STATUS = { ok: "Within limit", warning: "Close to limit", breach: "Over limit" };

export function RiskView({ r, synthetic }: { r: RiskResult; synthetic: boolean }) {
  const v95 = r.var.find((v) => v.level === 0.95);
  const specs = useMemo(() => {
    const line = (values: Num[], name: string, area = false): ChartSpec => ({
      kind: "line",
      time: true,
      unit: "percent",
      x: r.series.time,
      series: [{ name, values, role: "strategy", area }],
    });
    return {
      drawdown: line(r.series.drawdown, "Drawdown", true),
      volatility: line(r.series.rolling_volatility, "Volatility"),
      histogram: {
        kind: "histogram",
        unit: "percent",
        ...r.histogram,
        reference: v95?.historical_var ? [{ axis: "x", value: -v95.historical_var, label: "VaR 95 %" }] : [],
      } satisfies ChartSpec,
      share: {
        kind: "bars",
        unit: "percent",
        categories: r.symbols,
        series: [
          { name: "Weight", values: r.weights, role: "benchmark" },
          { name: "Share of risk", values: r.decomposition.map((d) => d.share), role: "strategy" },
        ],
      } satisfies ChartSpec,
      correlation: correlation(r.symbols, r.correlation),
    };
  }, [r, v95]);
  const back = r.var_backtest;
  return (
    <div className="stack">
      <Evidence
        title={`Risk of ${r.symbols.join(", ")}`}
        synthetic={synthetic}
        rows={[[{ from: r.start, to: r.end, use: "estimate" }]]}
      >
        <span className="muted">
          Historical estimate with constant weights, {num(r.observations, 0)} returns.
        </span>
      </Evidence>
      <Figures
        items={[
          { id: "vol", label: "Annual volatility", value: pct(r.volatility) },
          {
            id: "var",
            label: "One-period VaR 95 %",
            value: pct(v95?.historical_var),
            context: `Expected shortfall ${pct(v95?.historical_cvar)}`,
          },
          { id: "mdd", label: "Maximum drawdown", value: pct(r.max_drawdown) },
          {
            id: "eff",
            label: (
              <Help text="One divided by the sum of squared weights. It says how many equal positions would be as concentrated.">
                Effective positions
              </Help>
            ),
            value: num(r.concentration.effective_assets, 1),
            context: `Largest ${pct(r.concentration.largest_position, 0)}`,
          },
          {
            id: "shock",
            label: "Loss in your scenario",
            value: pct(r.scenarios.shock.pnl),
            context: "Instant price moves you entered",
          },
        ]}
      />
      <Panel title="Limits" flush>
        <DataTable
          rows={r.alerts}
          rowKey={(a) => a.id}
          empty="No limits are set."
          columns={[
            { id: "l", label: "Limit", value: (a) => a.label },
            {
              id: "s",
              label: "Status",
              value: (a) => a.usage,
              render: (a) => <LimitStatus status={a.status} />,
            },
            { id: "v", label: "Measured", numeric: true, value: (a) => a.value, render: (a) => pct(a.value) },
            {
              id: "m",
              label: "Your limit",
              numeric: true,
              value: (a) => a.limit,
              render: (a) => pct(a.limit),
            },
            {
              id: "u",
              label: "Used",
              value: (a) => a.usage,
              render: (a) => (
                <span className="meter" role="img" aria-label={`${pct(a.usage, 0)} of the limit`}>
                  <i className={a.status} style={{ width: `${Math.min(100, a.usage * 100)}%` }} />
                </span>
              ),
            },
          ]}
        />
        <p className="note" style={{ padding: "0 14px 12px" }}>
          Limits are yours. An alert compares a measurement with them and is not advice.
        </p>
      </Panel>
      <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
      <div className="cols">
        <ChartPanel title="Weight and share of risk" height={270} spec={specs.share} />
        <ChartPanel title="Correlation of returns" height={270} spec={specs.correlation} />
        <ChartPanel title="Drawdown" height={230} spec={specs.drawdown} />
        <ChartPanel
          title={`Rolling volatility, ${num(r.rolling_window, 0)} bars`}
          height={230}
          spec={specs.volatility}
        />
        <ChartPanel title="Distribution of returns" height={250} spec={specs.histogram} />
        <Panel title="Value at risk by method" flush>
          <DataTable
            rows={r.var}
            rowKey={(v) => v.level}
            columns={[
              { id: "l", label: "Level", value: (v) => v.level, render: (v) => pct(v.level, 0) },
              {
                id: "h",
                label: "Historical",
                numeric: true,
                value: (v) => v.historical_var,
                render: (v) => pct(v.historical_var),
              },
              {
                id: "n",
                label: "Normal",
                numeric: true,
                value: (v) => v.normal_var,
                render: (v) => pct(v.normal_var),
              },
              {
                id: "c",
                label: "Cornish-Fisher",
                numeric: true,
                value: (v) => v.cornish_fisher_var,
                render: (v) => pct(v.cornish_fisher_var),
              },
              {
                id: "e",
                label: "Expected shortfall",
                numeric: true,
                value: (v) => v.historical_cvar,
                render: (v) => pct(v.historical_cvar),
              },
              {
                id: "r",
                label: "Tail",
                render: (v) => (v.reliable ? `${num(v.tail_observations, 0)} returns` : "Too few returns"),
              },
            ]}
          />
          {back ? (
            <p className="note" style={{ padding: "0 14px 12px" }}>
              Tested on past data, losses exceeded the {pct(back.level, 0)} VaR {num(back.breaches, 0)} times
              against {num(back.expected, 0)} expected (p-value {pValue(back.p_value)}).
            </p>
          ) : null}
        </Panel>
        <Panel title="Contribution to risk" flush>
          <DataTable
            rows={r.decomposition}
            rowKey={(d) => d.symbol}
            columns={[
              { id: "s", label: "Asset", value: (d) => d.symbol },
              {
                id: "w",
                label: "Weight",
                numeric: true,
                value: (d) => d.weight,
                render: (d) => pct(d.weight, 1),
              },
              {
                id: "v",
                label: "Volatility alone",
                numeric: true,
                value: (d) => d.standalone_volatility,
                render: (d) => pct(d.standalone_volatility),
              },
              {
                id: "c",
                label: "Contribution",
                numeric: true,
                value: (d) => d.contribution,
                render: (d) => pct(d.contribution),
              },
              {
                id: "p",
                label: "Share of risk",
                numeric: true,
                value: (d) => d.share,
                render: (d) => pct(d.share, 1),
              },
            ]}
          />
        </Panel>
        <Panel title="Stress scenarios" flush>
          <DataTable
            rows={r.scenarios.stress}
            rowKey={(s) => s.name}
            columns={[
              { id: "n", label: "Scenario", value: (s) => s.name },
              {
                id: "v",
                label: "Volatility",
                numeric: true,
                value: (s) => s.volatility,
                render: (s) => pct(s.volatility),
              },
              { id: "r", label: "VaR 95 %", numeric: true, value: (s) => s.var, render: (s) => pct(s.var) },
            ]}
          />
        </Panel>
        <Panel title="Worst historical periods" flush>
          <DataTable
            rows={r.scenarios.worst_windows}
            rowKey={(w) => w.bars}
            columns={[
              {
                id: "b",
                label: "Length",
                value: (w) => w.bars,
                render: (w) => (w.bars === 1 ? "1 bar" : `${w.bars} bars`),
              },
              {
                id: "l",
                label: "Return",
                numeric: true,
                value: (w) => w.loss,
                render: (w) => pct(w.loss),
              },
              { id: "f", label: "From", value: (w) => w.start, render: (w) => day(w.start) },
              { id: "t", label: "To", value: (w) => w.end, render: (w) => day(w.end) },
            ]}
          />
        </Panel>
        <Panel title="Deepest drawdowns" flush>
          <DrawdownTable rows={r.drawdowns} />
        </Panel>
      </div>
      <Notes title="Assumptions" items={r.assumptions} />
    </div>
  );
}
function LimitStatus({ status }: { status: keyof typeof LIMIT_STATUS }) {
  return (
    <span className={`badge ${{ ok: "ok", warning: "warn", breach: "bad" }[status]}`}>
      <i
        aria-hidden
        style={{
          width: 8,
          height: 8,
          background: `var(--${{ ok: "ok", warning: "warn", breach: "bad" }[status]})`,
        }}
      />
      {LIMIT_STATUS[status]}
    </span>
  );
}

// -- Monte Carlo -------------------------------------------------------------------------------------

export function MonteCarloView({
  r,
  synthetic,
  capital,
}: {
  r: MonteCarloResult;
  synthetic: boolean;
  capital?: number;
}) {
  const ok = r.results.filter((x) => !x.error);
  const key = (x: MonteCarloPath) => `${x.method}|${x.scenario}`;
  const [picked, setPicked] = useState("");
  const x = ok.find((y) => key(y) === picked) ?? ok[0];
  const name = (m: string) => r.descriptions[m]?.name ?? words(m);
  const several = new Set(ok.map((y) => y.scenario)).size > 1;
  const specs = useMemo(() => {
    if (!x) return null;
    return {
      fan: {
        kind: "fan",
        unit: "currency",
        x: r.steps,
        bands: x.fan,
        paths: x.sample_paths.slice(0, 20),
        xLabel: "Bars ahead",
      } satisfies ChartSpec,
      terminal: {
        kind: "histogram",
        unit: "currency",
        ...x.terminal_histogram,
        reference: capital ? [{ axis: "x", value: capital, label: "Initial capital" }] : [],
      } satisfies ChartSpec,
      drawdown: { kind: "histogram", unit: "percent", ...x.drawdown_histogram } satisfies ChartSpec,
    };
  }, [x, r, capital]);
  if (!x || !specs)
    return <Callout tone="bad">No simulation method could be applied to this history.</Callout>;
  const d = r.descriptions[x.method];
  return (
    <div className="stack">
      <Callout>
        <strong>Simulated futures, not a forecast.</strong> Every path is built from {num(r.history, 0)} past
        returns
        {synthetic ? " of synthetic data" : ""}. If those returns came from luck or fitting, so do these
        results.
      </Callout>
      <Panel title="By method" flush>
        <DataTable
          rows={ok}
          rowKey={key}
          selected={(y) => key(y) === key(x)}
          columns={[
            {
              id: "m",
              label: "Method",
              value: (y) => name(y.method),
              render: (y) => (
                <button
                  type="button"
                  className="btn quiet"
                  style={{ height: 22, padding: 0 }}
                  aria-pressed={key(y) === key(x)}
                  onClick={() => setPicked(key(y))}
                >
                  {name(y.method)}
                </button>
              ),
            },
            ...(several ? [{ id: "s", label: "Scenario", value: (y: MonteCarloPath) => y.scenario }] : []),
            {
              id: "p5",
              label: "5th percentile",
              numeric: true,
              value: (y) => y.total_return.p5,
              render: (y) => pct(y.total_return.p5, 1),
            },
            {
              id: "p50",
              label: "Median return",
              numeric: true,
              value: (y) => y.total_return.p50,
              render: (y) => pct(y.total_return.p50, 1),
            },
            {
              id: "p95",
              label: "95th percentile",
              numeric: true,
              value: (y) => y.total_return.p95,
              render: (y) => pct(y.total_return.p95, 1),
            },
            {
              id: "loss",
              label: "Chance of loss",
              numeric: true,
              value: (y) => y.probability_of_loss,
              render: (y) => pct(y.probability_of_loss, 1),
            },
            {
              id: "var",
              label: "VaR 95 %",
              numeric: true,
              value: (y) => y.horizon_var_95,
              render: (y) => pct(y.horizon_var_95, 1),
            },
            {
              id: "dd",
              label: "Median drawdown",
              numeric: true,
              value: (y) => y.max_drawdown.p50,
              render: (y) => pct(y.max_drawdown.p50, 1),
            },
            {
              id: "pdd",
              label: "Chance of drawdown limit",
              numeric: true,
              value: (y) => y.probability_of_drawdown,
              render: (y) => pct(y.probability_of_drawdown, 1),
            },
          ]}
        />
      </Panel>
      <ChartPanel
        title={`${name(x.method)}${several ? `, ${x.scenario}` : ""}: range of account values`}
        height={340}
        spec={specs.fan}
        note={d ? `${d.how} ${d.assumes} Shaded areas hold 50 % and 90 % of the paths.` : undefined}
      />
      <div className="cols">
        <ChartPanel title="Final account value" height={250} spec={specs.terminal} />
        <ChartPanel title="Maximum drawdown" height={250} spec={specs.drawdown} />
      </div>
      {r.results
        .filter((y) => y.error)
        .map((y) => (
          <Callout key={key(y)} tone="bad">
            {name(y.method)}: {y.error}
          </Callout>
        ))}
      <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
      <Notes title="Assumptions" items={r.assumptions} />
    </div>
  );
}

// -- machine learning --------------------------------------------------------------------------------

const MODEL: Record<string, string> = {
  linear: "Linear model",
  random_forest: "Random forest",
  gradient_boosting: "Gradient boosting",
  training_frequency: "Always the training frequency",
  training_mean: "Always the training mean",
  zero: "Always zero",
  persistence: "Same volatility as recently",
  ewma: "Weighted recent volatility",
};
export const modelLabel = (id: string) => MODEL[id] ?? words(id);
const LOWER = new Set(["log_loss", "brier", "rmse", "mae", "mse", "qlike"]);
const metricLabel: Record<string, string> = {
  log_loss: "Log loss",
  brier: "Brier score",
  auc: "AUC",
  rmse: "RMSE",
  mae: "MAE",
  mse: "MSE",
  qlike: "QLIKE",
  r2_oos: "R² out-of-sample",
  rank_ic: "Rank correlation",
};
/** Lower case inside a sentence, except for acronyms. */
const lower = (s: string) =>
  /^[A-Z][a-z]/.test(s) && !s.startsWith("Brier") ? s.charAt(0).toLowerCase() + s.slice(1) : s;
const mlName = (m: string) => metricLabel[m] ?? words(m);

export function MLView({ r, synthetic }: { r: MLResult; synthetic: boolean }) {
  const [view, setView] = useState<"prediction" | "regimes" | "trading">("prediction");
  const metrics = Object.keys(r.test[r.selected] ?? {});
  const rows: Segment[][] = [
    ...r.plan.folds.map((f): Segment[] => [
      { from: f.train_start, to: f.train_end, use: "in" },
      { from: f.valid_start, to: f.valid_end, use: "valid" },
    ]),
    [{ from: r.plan.test_start, to: r.plan.test_end, use: "out" }],
  ];
  const better = LOWER.has(r.primary_metric) ? "lower is better" : "higher is better";
  const p = useMemo(() => {
    // Volatility is modelled in logarithms and shown as an annual percentage.
    const show = (v: number[]) => (r.task === "volatility" ? v.map(Math.exp) : v);
    const q = r.predictions;
    return { time: q.time, actual: show(q.actual), selected: show(q.selected), reference: show(q.reference) };
  }, [r]);
  const specs = useMemo(
    () => ({
      importance: {
        kind: "bars",
        unit: "ratio",
        horizontal: true,
        categories: r.importance.map((i) => i.feature),
        series: [{ name: "Importance", values: r.importance.map((i) => i.mean), role: "strategy" }],
      } satisfies ChartSpec,
      predictions: {
        kind: "line",
        time: true,
        unit: r.task === "classification" ? "ratio" : "percent",
        x: p.time,
        series: [
          ...(r.task === "classification"
            ? []
            : [{ name: "Actual", values: p.actual, role: "muted" as Role }]),
          { name: modelLabel(r.selected), values: p.selected, role: "strategy" as Role },
          { name: modelLabel(r.reference), values: p.reference, role: "benchmark" as Role, dashed: true },
        ],
      } satisfies ChartSpec,
    }),
    [r, p],
  );
  const beats = r.significance.beats_reference;
  return (
    <div className="stack">
      <Evidence
        title={`${words(r.task)} on ${r.symbol}, ${r.horizon} bars ahead`}
        synthetic={synthetic}
        rows={rows}
      >
        <span className="muted">
          {num(r.plan.purged_rows, 0)} rows dropped between windows so that labels never overlap.
        </span>
      </Evidence>
      <Callout tone={beats ? "ok" : "warn"}>
        <strong>
          {modelLabel(r.selected)} {VERDICT[r.significance.verdict]} “{modelLabel(r.reference).toLowerCase()}”
        </strong>{" "}
        on the final test period (Diebold-Mariano p-value {pValue(r.significance.p_value)}). A good prediction
        score would not prove that trading it makes money.
      </Callout>
      <Tabs
        label="Machine learning detail"
        value={view}
        onChange={setView}
        items={[
          { id: "prediction", label: "Prediction quality" },
          ...(r.trading ? [{ id: "trading" as const, label: "Trading the predictions" }] : []),
          { id: "regimes", label: "Market regimes" },
        ]}
      />
      {view === "prediction" ? (
        <>
          <Panel
            title={`Model comparison, chosen by ${mlName(r.primary_metric).toLowerCase()} in validation (${better})`}
            flush
          >
            <DataTable
              rows={Object.entries(r.validation).map(([id, v]) => ({ id, v, t: r.test[id] ?? {} }))}
              rowKey={(x) => x.id}
              selected={(x) => x.id === r.selected}
              columns={[
                {
                  id: "n",
                  label: "Model",
                  value: (x) => modelLabel(x.id),
                  render: (x) => (
                    <>
                      {modelLabel(x.id)}{" "}
                      {x.id === r.selected ? (
                        <span className="badge">Chosen</span>
                      ) : x.v.baseline ? (
                        <span className="muted">baseline</span>
                      ) : null}
                    </>
                  ),
                },
                {
                  id: "val",
                  label: `Validation ${lower(mlName(r.primary_metric))}`,
                  numeric: true,
                  value: (x) => x.v.summary[r.primary_metric]?.mean,
                  render: (x) => {
                    const s = x.v.summary[r.primary_metric];
                    return s ? `${num(s.mean, 4)} ± ${num(s.std, 4)}` : "—";
                  },
                },
                ...metrics.map((m) => ({
                  id: m,
                  label: `Test ${lower(mlName(m))}`,
                  numeric: true,
                  value: (x: { t: Record<string, Num> }) => x.t[m],
                  render: (x: { t: Record<string, Num> }) =>
                    ["accuracy", "balanced_accuracy", "majority_share"].includes(m)
                      ? pct(x.t[m], 1)
                      : num(x.t[m], 4),
                })),
              ]}
            />
          </Panel>
          <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
          <div className="cols">
            <ChartPanel
              title={
                r.task === "classification"
                  ? "Predicted probability of a rise, test period"
                  : "Prediction and outcome, test period"
              }
              height={280}
              spec={specs.predictions}
            />
            <ChartPanel
              title="Loss of quality without each feature"
              height={280}
              spec={specs.importance}
              note="Permutation importance on the test period. Values near zero mean the feature is not used."
            />
          </div>
        </>
      ) : null}
      {view === "trading" && r.trading ? (
        <BacktestView
          r={r.trading}
          synthetic={synthetic}
          evidence={[
            [
              { from: r.plan.folds[0]!.train_start, to: r.plan.folds.at(-1)!.valid_end, use: "in" },
              { from: r.plan.test_start, to: r.plan.test_end, use: "out" },
            ],
          ]}
        />
      ) : null}
      {view === "regimes" ? (
        <Panel title="Clusters of volatility and trend" flush>
          <DataTable
            rows={r.regimes.regimes}
            rowKey={(g) => g.regime}
            columns={[
              { id: "r", label: "Regime", value: (g) => g.regime },
              {
                id: "v",
                label: "Typical volatility",
                numeric: true,
                value: (g) => g.volatility_centre,
                render: (g) => pct(g.volatility_centre),
              },
              {
                id: "t",
                label: "Typical trend",
                numeric: true,
                value: (g) => g.trend_centre,
                render: (g) => pct(g.trend_centre),
              },
              {
                id: "db",
                label: "Bars, development",
                numeric: true,
                value: (g) => g.development.bars,
                render: (g) => num(g.development.bars, 0),
              },
              {
                id: "dv",
                label: "Next volatility, development",
                numeric: true,
                value: (g) => g.development.next_volatility_annual,
                render: (g) => pct(g.development.next_volatility_annual),
              },
              {
                id: "tb",
                label: "Bars, test",
                numeric: true,
                value: (g) => g.test.bars,
                render: (g) => num(g.test.bars, 0),
              },
              {
                id: "tv",
                label: "Next volatility, test",
                numeric: true,
                value: (g) => g.test.next_volatility_annual,
                render: (g) => pct(g.test.next_volatility_annual),
              },
            ]}
          />
          <p className="note" style={{ padding: "0 14px 12px" }}>
            {r.regimes.note} Silhouette {num(r.regimes.silhouette)}.
          </p>
        </Panel>
      ) : null}
      <Notes title="Assumptions" items={r.assumptions} />
    </div>
  );
}
