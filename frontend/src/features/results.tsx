import { useMemo, useState } from "react";
import type { ChartSpec, Role, Series } from "../charts/spec";
import { useReference } from "../lib/api";
import { byUnit, day, moment, num, params, pct, words, pValue } from "../lib/format";
import type {
  BacktestResult,
  HoldoutResult,
  MetricInfo,
  Metrics,
  Num,
  Objective,
  RobustResult,
  SweepResult,
  Trade,
  WalkResult,
} from "../lib/types";
import { Segmented, Tabs } from "../ui/controls";
import { DataTable, type Column } from "../ui/DataTable";
import {
  Callout,
  Evidence,
  Figures,
  Help,
  MetricFigures,
  MetricName,
  Notes,
  type Segment,
} from "../ui/feedback";
import { Board, ChartPanel, Panel } from "../ui/panels";

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const objectiveName: Record<Objective, string> = {
  sharpe: "Sharpe ratio",
  cagr: "CAGR",
  calmar: "Calmar ratio",
  total_return: "Total return",
};
const objectiveUnit = (o: Objective) => (o === "sharpe" || o === "calmar" ? "ratio" : "percent");
const signed = (v: Num, text: string) => (
  <span className={v === null || v === 0 ? "" : v > 0 ? "pos" : "neg"}>
    {v !== null && v > 0 ? "+" : ""}
    {text}
  </span>
);

const HEADLINE = ["total_return", "cagr", "sharpe", "max_drawdown", "volatility", "total_trades"];

export function MetricsTable({ columns }: { columns: { label: string; metrics: Metrics }[] }) {
  const { data } = useReference();
  if (!data) return null;
  const groups: [string, string][] = [
    ["return", "Return"],
    ["risk", "Risk"],
    ["ratio", "Risk-adjusted"],
    ["trades", "Trades"],
    ["costs", "Activity and costs"],
    ["relative", "Against the benchmark"],
  ];
  type Row = { info: MetricInfo; group: string };
  const rows: Row[] = groups.flatMap(([g, label]) =>
    Object.values(data.metrics)
      .filter((m) => m.group === g && columns.some((c) => c.metrics[m.id]))
      .map((info) => ({ info, group: label })),
  );
  return (
    <DataTable
      rowKey={(r) => r.info.id}
      rows={rows}
      columns={[
        {
          id: "name",
          label: "Metric",
          value: (r) => r.info.label,
          render: (r) => <MetricName info={r.info} />,
        },
        {
          id: "group",
          label: "Group",
          value: (r) => r.group,
          render: (r) => <span className="muted">{r.group}</span>,
        },
        ...columns.map((c, i): Column<Row> => ({
          id: `v${i}`,
          label: c.label,
          numeric: true,
          render: (r) => {
            const m = c.metrics[r.info.id];
            if (!m) return "—";
            const text = byUnit(m.value, r.info.unit);
            return m.status === "ok" ? (
              text
            ) : (
              <Help text={m.note || "Not reliable with this sample."}>
                {text} <span className="muted">low confidence</span>
              </Help>
            );
          },
        })),
      ]}
    />
  );
}

export function monthlySpec(r: Pick<BacktestResult, "calendar">): ChartSpec {
  const years = r.calendar.annual.map((a) => a.year);
  return {
    kind: "heatmap",
    unit: "percent",
    diverging: true,
    total: true,
    x: [...MONTHS, "Year"],
    y: years,
    cells: years.map((y) => [
      ...MONTHS.map(
        (_, i) => r.calendar.monthly.find((m) => m.year === y && m.month === i + 1)?.value ?? null,
      ),
      r.calendar.annual.find((a) => a.year === y)!.value,
    ]),
  };
}

export function equitySpec(r: BacktestResult, log: boolean, gross: boolean, split?: string): ChartSpec {
  return {
    kind: "line",
    time: true,
    x: r.series.time,
    unit: "currency",
    log,
    split,
    series: [
      { name: r.strategy, values: r.series.equity, role: "strategy" },
      { name: r.benchmark_label, values: r.series.benchmark, role: "benchmark" },
      ...(gross
        ? [{ name: "Before costs", values: r.series.gross_equity, role: "accent2" as Role, dashed: true }]
        : []),
    ],
  };
}

export function priceSpec(r: BacktestResult, symbol: string): ChartSpec {
  const p = r.prices.find((x) => x.symbol === symbol) ?? r.prices[0]!;
  const roles: Role[] = ["accent2", "accent3", "accent4", "accent5", "accent6"];
  return {
    kind: "line",
    time: true,
    x: r.series.time,
    unit: "price",
    series: [
      { name: p.symbol, values: p.close, role: "price" },
      ...p.overlays.map((o, i): Series => ({
        name: o.name,
        values: o.values,
        role: roles[i % roles.length]!,
      })),
    ],
    markers: r.trades
      .filter((t) => t.symbol === p.symbol)
      .flatMap((t) => [
        { x: t.entry_time, y: t.entry_price, kind: "entry" as const },
        ...(t.exit_time && t.exit_price !== null
          ? [{ x: t.exit_time, y: t.exit_price, kind: "exit" as const }]
          : []),
      ]),
  };
}

export function tradeHistogram(trades: Trade[]): { edges: number[]; counts: number[] } | null {
  const values = trades.flatMap((t) => (t.return === null ? [] : [t.return]));
  if (values.length < 2) return null;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  if (hi === lo) return null;
  const n = Math.min(30, Math.max(5, Math.ceil(Math.sqrt(values.length) * 1.5)));
  const width = (hi - lo) / n;
  const counts = Array.from({ length: n }, () => 0);
  for (const v of values) counts[Math.min(n - 1, Math.floor((v - lo) / width))]! += 1;
  return { edges: Array.from({ length: n + 1 }, (_, i) => lo + i * width), counts };
}

function PricePanel({ r }: { r: BacktestResult }) {
  const [symbol, setSymbol] = useState(r.symbols[0]!);
  const spec = useMemo(() => priceSpec(r, symbol), [r, symbol]);
  return (
    <ChartPanel
      title="Price and signals"
      height={300}
      spec={spec}
      tools={
        r.symbols.length > 1 ? (
          <Segmented
            label="Asset"
            value={symbol}
            onChange={setSymbol}
            items={r.symbols.map((s) => ({ id: s, label: s }))}
          />
        ) : undefined
      }
    />
  );
}
function EquityPanel({ r, split }: { r: BacktestResult; split?: string }) {
  const [log, setLog] = useState(false);
  const [gross, setGross] = useState(false);
  const spec = useMemo(() => equitySpec(r, log, gross, split), [r, log, gross, split]);
  return (
    <ChartPanel
      title="Account value"
      height={300}
      spec={spec}
      tools={
        <>
          <Segmented
            label="Costs"
            value={gross ? "both" : "net"}
            onChange={(v) => setGross(v === "both")}
            items={[
              { id: "net", label: "Net" },
              { id: "both", label: "Net and gross" },
            ]}
          />
          <Segmented
            label="Scale"
            value={log ? "log" : "linear"}
            onChange={(v) => setLog(v === "log")}
            items={[
              { id: "linear", label: "Linear" },
              { id: "log", label: "Log" },
            ]}
          />
        </>
      }
    />
  );
}

const tradeColumns: Column<Trade>[] = [
  { id: "symbol", label: "Asset", value: (t) => t.symbol },
  { id: "side", label: "Side", value: (t) => t.direction, render: (t) => words(t.direction) },
  {
    id: "entry",
    label: "Entry",
    value: (t) => t.entry_time,
    render: (t) => moment(t.entry_time).replace(" 00:00", ""),
  },
  {
    id: "exit",
    label: "Exit",
    value: (t) => t.exit_time,
    render: (t) => (t.exit_time ? moment(t.exit_time).replace(" 00:00", "") : "Open"),
  },
  { id: "bars", label: "Bars", numeric: true, value: (t) => t.bars_held },
  {
    id: "in",
    label: "Entry price",
    numeric: true,
    value: (t) => t.entry_price,
    render: (t) => byUnit(t.entry_price, "price"),
  },
  {
    id: "out",
    label: "Exit price",
    numeric: true,
    value: (t) => t.exit_price,
    render: (t) => byUnit(t.exit_price, "price"),
  },
  {
    id: "return",
    label: "Return",
    numeric: true,
    value: (t) => t.return,
    render: (t) => signed(t.return, pct(t.return)),
  },
  {
    id: "net",
    label: "Net result",
    numeric: true,
    value: (t) => t.net_pnl,
    render: (t) => signed(t.net_pnl, num(t.net_pnl)),
  },
  {
    id: "costs",
    label: "Costs",
    numeric: true,
    value: (t) => t.commission + t.slippage,
    render: (t) => num(t.commission + t.slippage),
  },
  { id: "mfe", label: "Best point", numeric: true, value: (t) => t.mfe, render: (t) => pct(t.mfe) },
  { id: "mae", label: "Worst point", numeric: true, value: (t) => t.mae, render: (t) => pct(t.mae) },
  {
    id: "reason",
    label: "Closed by",
    value: (t) => t.exit_reason,
    render: (t) => words(t.exit_reason || "open"),
  },
];

export function DrawdownTable({ rows }: { rows: BacktestResult["drawdowns"] }) {
  return (
    <DataTable
      rowKey={(d) => d.peak + d.trough}
      rows={rows}
      empty="There were no drawdowns."
      columns={[
        { id: "depth", label: "Depth", numeric: true, value: (d) => d.depth, render: (d) => pct(d.depth) },
        { id: "peak", label: "Peak", value: (d) => d.peak, render: (d) => day(d.peak) },
        { id: "trough", label: "Lowest point", value: (d) => d.trough, render: (d) => day(d.trough) },
        {
          id: "recovery",
          label: "Recovered",
          value: (d) => d.recovery,
          render: (d) => (d.recovery ? day(d.recovery) : "Not yet"),
        },
        { id: "bars", label: "Bars", numeric: true, value: (d) => d.bars, render: (d) => num(d.bars, 0) },
      ]}
    />
  );
}

export function BacktestView({
  r,
  synthetic,
  evidence,
  id = "backtest",
  split,
}: {
  r: BacktestResult;
  synthetic: boolean;
  evidence?: Segment[][];
  id?: string;
  split?: string;
}) {
  const { data } = useReference();
  const [tab, setTab] = useState<"charts" | "metrics" | "trades" | "orders">("charts");
  const s = r.series;
  const charts = useMemo(() => {
    const time = (series: Series[], unit: "percent" | "ratio"): ChartSpec => ({
      kind: "line",
      time: true,
      x: s.time,
      unit,
      series,
    });
    const trades = tradeHistogram(r.trades);
    return {
      drawdown: time(
        [
          { name: r.strategy, values: s.drawdown, role: "strategy", area: true },
          { name: r.benchmark_label, values: s.benchmark_drawdown, role: "benchmark" },
        ],
        "percent",
      ),
      sharpe: time(
        [
          { name: r.strategy, values: s.rolling_sharpe, role: "strategy" },
          { name: r.benchmark_label, values: s.benchmark_rolling_sharpe, role: "benchmark" },
        ],
        "ratio",
      ),
      exposure: time(
        [{ name: "Exposure", values: s.exposure, role: "strategy", area: true, step: true }],
        "percent",
      ),
      monthly: monthlySpec(r),
      returns: { kind: "histogram", unit: "percent", ...r.returns_histogram } satisfies ChartSpec,
      trades: trades
        ? ({
            kind: "histogram",
            unit: "percent",
            ...trades,
            reference: [{ axis: "x", value: 0, label: "" }],
          } satisfies ChartSpec)
        : null,
    };
  }, [r, s]);
  return (
    <div className="stack">
      <Evidence
        title={`${r.strategy} on ${r.symbols.join(", ")}`}
        synthetic={synthetic}
        rows={evidence ?? [[{ from: r.start, to: r.end, use: "none" }]]}
      >
        <span className="muted">{num(r.bars, 0)} bars, net of costs</span>
      </Evidence>
      <MetricFigures
        metrics={r.metrics}
        benchmark={r.benchmark_metrics}
        benchmarkLabel="Benchmark"
        info={data?.metrics}
        ids={HEADLINE}
      />
      <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
      <Tabs
        label="Result detail"
        value={tab}
        onChange={setTab}
        items={[
          { id: "charts", label: "Performance" },
          { id: "metrics", label: "All metrics" },
          { id: "trades", label: `Trades (${num(r.trades.length, 0)})` },
          { id: "orders", label: `Orders (${num(r.orders.length, 0)})` },
        ]}
      />
      {tab === "charts" ? (
        <Board
          id={id}
          items={[
            {
              id: "price",
              title: "Price and signals",
              wide: true,
              node: <PricePanel r={r} key={r.symbols.join()} />,
            },
            { id: "equity", title: "Account value", wide: true, node: <EquityPanel r={r} split={split} /> },
            {
              id: "drawdown",
              title: "Drawdown",
              wide: true,
              node: <ChartPanel title="Drawdown" height={210} spec={charts.drawdown} />,
            },
            {
              id: "monthly",
              title: "Monthly returns",
              wide: true,
              node: (
                <ChartPanel
                  title="Monthly returns"
                  height={Math.max(150, r.calendar.annual.length * 24 + 34)}
                  spec={charts.monthly}
                  note={
                    r.calendar.annual.some((a) => a.partial)
                      ? "The first and last years may be incomplete."
                      : undefined
                  }
                />
              ),
            },
            {
              id: "sharpe",
              title: "Rolling Sharpe",
              node: (
                <ChartPanel
                  title={`Rolling Sharpe ratio, ${num(r.rolling_window, 0)} bars`}
                  height={230}
                  spec={charts.sharpe}
                />
              ),
            },
            {
              id: "exposure",
              title: "Exposure",
              node: <ChartPanel title="Exposure over time" height={230} spec={charts.exposure} />,
            },
            {
              id: "returns",
              title: "Bar returns",
              node: (
                <ChartPanel
                  title="Distribution of bar returns"
                  height={230}
                  spec={charts.returns}
                  note="Bars without a position have a return of zero."
                />
              ),
            },
            ...(charts.trades
              ? [
                  {
                    id: "trades",
                    title: "Trade returns",
                    node: (
                      <ChartPanel
                        title="Distribution of trade returns"
                        height={230}
                        spec={charts.trades}
                        note={
                          r.trades.length < 30
                            ? "Fewer than 30 trades: the shape is not informative."
                            : undefined
                        }
                      />
                    ),
                  },
                ]
              : []),
            {
              id: "drawdowns",
              title: "Deepest drawdowns",
              wide: true,
              node: (
                <Panel title="Deepest drawdowns" flush>
                  <DrawdownTable rows={r.drawdowns} />
                </Panel>
              ),
            },
          ]}
        />
      ) : null}
      {tab === "metrics" ? (
        <Panel flush>
          <MetricsTable
            columns={[
              { label: r.strategy, metrics: r.metrics },
              { label: r.benchmark_label, metrics: r.benchmark_metrics },
            ]}
          />
        </Panel>
      ) : null}
      {tab === "trades" ? (
        <Panel flush>
          <DataTable
            columns={tradeColumns}
            rows={r.trades}
            rowKey={(_, i) => i}
            empty="The strategy did not trade."
          />
        </Panel>
      ) : null}
      {tab === "orders" ? (
        <Panel flush>
          <DataTable
            rows={r.orders}
            rowKey={(o) => o.id}
            empty="No orders were sent."
            columns={[
              { id: "id", label: "Order", numeric: true, value: (o) => o.id },
              { id: "symbol", label: "Asset", value: (o) => o.symbol },
              {
                id: "signal",
                label: "Signal",
                value: (o) => o.signal_time,
                render: (o) => moment(o.signal_time).replace(" 00:00", ""),
              },
              {
                id: "fill",
                label: "Filled",
                value: (o) => o.fill_time,
                render: (o) => (o.fill_time ? moment(o.fill_time).replace(" 00:00", "") : "—"),
              },
              {
                id: "target",
                label: "Target units",
                numeric: true,
                value: (o) => o.target_quantity,
                render: (o) => num(o.target_quantity),
              },
              { id: "reason", label: "Reason", value: (o) => o.reason, render: (o) => words(o.reason) },
              { id: "status", label: "Status", value: (o) => o.status, render: (o) => words(o.status) },
              { id: "note", label: "Note", render: (o) => o.note || "—" },
            ]}
          />
        </Panel>
      ) : null}
    </div>
  );
}

// -- sweep -------------------------------------------------------------------------------------------

function SweepBody({ r }: { r: SweepResult }) {
  const unit = objectiveUnit(r.objective);
  const name = objectiveName[r.objective];
  const q = r.robustness;
  const names = Object.keys(r.best.params);
  const heat = useMemo<ChartSpec | null>(
    () =>
      r.heatmap
        ? {
            kind: "heatmap",
            unit,
            diverging: true,
            x: r.heatmap.x,
            y: r.heatmap.y,
            cells: r.heatmap.values,
            xLabel: r.heatmap.x_name,
            yLabel: r.heatmap.y_name,
          }
        : null,
    [r, unit],
  );
  return (
    <>
      <Figures
        items={[
          { id: "best", label: `Best ${name}`, value: byUnit(q.best, unit), context: params(r.best.params) },
          {
            id: "median",
            label: "Median combination",
            value: byUnit(q.median, unit),
            context: `Middle half ${byUnit(q.iqr[0], unit)} to ${byUnit(q.iqr[1], unit)}`,
          },
          {
            id: "bench",
            label: "Benchmark",
            value: byUnit(r.benchmark[r.objective], unit),
            context:
              q.share_above_benchmark === null
                ? undefined
                : `Beaten by ${pct(q.share_above_benchmark, 0)} of combinations`,
          },
          {
            id: "luck",
            label: (
              <Help text="Best Sharpe ratio expected among this many trials if no combination had any skill.">
                Expected from luck
              </Help>
            ),
            value: num(q.expected_best_by_luck),
            context: `${num(q.combinations, 0)} trials`,
          },
          {
            id: "dsr",
            label: (
              <Help text="Probability that the true Sharpe ratio is above what luck alone would give, after counting every trial. Below 95 % the best result is not convincing.">
                Deflated Sharpe
              </Help>
            ),
            value: pct(q.deflated_sharpe, 0),
            context: "95 % is the usual bar",
          },
          {
            id: "pbo",
            label: (
              <Help text="Share of data splits in which the combination chosen on one half ranked below the median on the other half. Around 50 % means that choosing adds nothing.">
                Overfitting probability
              </Help>
            ),
            value: pct(q.pbo?.pbo, 0),
            context: q.pbo ? `${num(q.pbo.splits, 0)} splits` : "Not enough data",
          },
        ]}
      />
      <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
      <div className="cols">
        {heat ? (
          <div className="wide">
            <ChartPanel
              title={`${name} by parameters`}
              height={Math.max(240, r.heatmap!.y.length * 30 + 60)}
              spec={heat}
              note={
                names.length > 2
                  ? "The map shows two parameters, with the others at their best value."
                  : q.neighbour_mean !== null
                    ? `Average of the combinations next to the best one: ${byUnit(q.neighbour_mean, unit)}. An isolated peak is a sign of chance.`
                    : undefined
              }
            />
          </div>
        ) : (
          <div className="wide">
            <ChartPanel
              title={`${name} by ${names[0]}`}
              height={260}
              spec={{
                kind: "line",
                time: false,
                unit,
                xLabel: names[0],
                x: r.rows.map((x) => x.params[names[0]!]!),
                series: [{ name, values: r.rows.map((x) => x[r.objective]), role: "strategy" }],
              }}
            />
          </div>
        )}
        <div className="wide">
          <Panel title="All combinations" flush>
            <DataTable
              rows={r.rows}
              pageSize={20}
              initialSort={{ id: r.objective, descending: true }}
              rowKey={(_, i) => i}
              selected={(x) => params(x.params) === params(r.best.params)}
              columns={[
                ...names.map((n) => ({
                  id: `p-${n}`,
                  label: n,
                  numeric: true,
                  value: (x: SweepResult["rows"][number]) => x.params[n],
                })),
                {
                  id: "sharpe",
                  label: "Sharpe",
                  numeric: true,
                  value: (x) => x.sharpe,
                  render: (x) => num(x.sharpe),
                },
                {
                  id: "cagr",
                  label: "CAGR",
                  numeric: true,
                  value: (x) => x.cagr,
                  render: (x) => pct(x.cagr),
                },
                {
                  id: "calmar",
                  label: "Calmar",
                  numeric: true,
                  value: (x) => x.calmar,
                  render: (x) => num(x.calmar),
                },
                {
                  id: "total_return",
                  label: "Total return",
                  numeric: true,
                  value: (x) => x.total_return,
                  render: (x) => pct(x.total_return),
                },
                {
                  id: "volatility",
                  label: "Volatility",
                  numeric: true,
                  value: (x) => x.volatility,
                  render: (x) => pct(x.volatility),
                },
                {
                  id: "max_drawdown",
                  label: "Max. drawdown",
                  numeric: true,
                  value: (x) => x.max_drawdown,
                  render: (x) => pct(x.max_drawdown),
                },
                {
                  id: "trades",
                  label: "Trades",
                  numeric: true,
                  value: (x) => x.trades,
                  render: (x) => num(x.trades, 0),
                },
                {
                  id: "exposure",
                  label: "Exposure",
                  numeric: true,
                  value: (x) => x.exposure,
                  render: (x) => pct(x.exposure, 0),
                },
              ]}
            />
          </Panel>
        </div>
      </div>
      {r.invalid.length ? (
        <p className="muted">
          {num(r.invalid.length, 0)} combinations were skipped because their parameters are not valid
          together.
        </p>
      ) : null}
    </>
  );
}

export function SweepView({ r, synthetic }: { r: SweepResult; synthetic: boolean }) {
  return (
    <div className="stack">
      <Evidence
        title="Parameter sensitivity"
        synthetic={synthetic}
        rows={[[{ from: r.start, to: r.end, use: "in" }]]}
      >
        <span className="muted">The best combination was chosen on these same dates.</span>
      </Evidence>
      <SweepBody r={r} />
    </div>
  );
}

export function HoldoutView({ r, synthetic }: { r: HoldoutResult; synthetic: boolean }) {
  const [view, setView] = useState<"summary" | "selected" | "declared" | "sweep">("summary");
  const same = params(r.selected_params) === params(r.declared_params);
  const o = r.in_sample.objective;
  const unit = objectiveUnit(o);
  const inS = r.in_sample.best[o];
  const outS = r.out_of_sample.metrics[o]?.value ?? null;
  const rows: Segment[][] = [
    [
      { from: r.in_sample.start, to: r.in_sample.end, use: "in" },
      { from: r.out_of_sample.start, to: r.out_of_sample.end, use: "out" },
    ],
  ];
  const points = useMemo<ChartSpec>(
    () => ({
      kind: "scatter",
      unit,
      xUnit: unit,
      xLabel: `In-sample ${objectiveName[o]}`,
      yLabel: "Out-of-sample",
      groups: [
        {
          name: "Combinations",
          role: "strategy",
          points: r.rank_persistence.points.flatMap((p) =>
            p.in_sample === null || p.out_of_sample === null
              ? []
              : [{ x: p.in_sample, y: p.out_of_sample, label: params(p.params) }],
          ),
        },
      ],
    }),
    [r, o, unit],
  );
  const q = r.rank_persistence.rank_correlation;
  const evidence = (
    <Evidence title="Out-of-sample test" synthetic={synthetic} rows={rows}>
      <span className="muted">Parameters chosen before {day(r.split)}, evaluated after it.</span>
    </Evidence>
  );
  return (
    <div className="stack">
      {view === "selected" || view === "declared" ? null : evidence}
      <Tabs
        label="Out-of-sample detail"
        value={view}
        onChange={setView}
        items={[
          { id: "summary", label: "Before and after" },
          { id: "selected", label: "Chosen parameters, tested" },
          ...(same ? [] : [{ id: "declared" as const, label: "Original parameters, tested" }]),
          { id: "sweep", label: "In-sample search" },
        ]}
      />
      {view === "summary" ? (
        <>
          <Figures
            items={[
              {
                id: "in",
                label: `${objectiveName[o]} in-sample`,
                value: byUnit(inS, unit),
                context: `Chosen: ${params(r.selected_params)}`,
              },
              {
                id: "out",
                label: `${objectiveName[o]} out-of-sample`,
                value: byUnit(outS, unit),
                context: "Same parameters, unseen dates",
              },
              {
                id: "bench",
                label: "Benchmark out-of-sample",
                value: byUnit(r.out_of_sample.benchmark_metrics[o]?.value, unit),
                context: r.out_of_sample.benchmark_label,
              },
              {
                id: "rank",
                label: (
                  <Help text="Rank correlation between the results before and after the split, over all combinations. Near zero, the ranking found in-sample says nothing about the future.">
                    Ranking persistence
                  </Help>
                ),
                value: num(q),
                context: "1 keeps the order, 0 is chance",
              },
            ]}
          />
          <Notes title="Read before trusting this result" items={r.out_of_sample.warnings} tone="warn" />
          <div className="cols">
            <ChartPanel
              wide
              title="Did good parameters stay good?"
              height={320}
              spec={points}
              note="Each point is one combination."
            />
            <Panel title="Before and after the split" className="wide" flush>
              <MetricsTable
                columns={[
                  { label: "Original, in-sample", metrics: r.declared_in_sample },
                  { label: "Original, out", metrics: r.declared_out_of_sample.metrics },
                  { label: "Chosen, out", metrics: r.out_of_sample.metrics },
                  { label: "Benchmark, out", metrics: r.out_of_sample.benchmark_metrics },
                ]}
              />
            </Panel>
          </div>
        </>
      ) : null}
      {view === "selected" ? (
        <BacktestView r={r.out_of_sample} synthetic={synthetic} evidence={rows} />
      ) : null}
      {view === "declared" ? (
        <BacktestView r={r.declared_out_of_sample} synthetic={synthetic} evidence={rows} />
      ) : null}
      {view === "sweep" ? <SweepBody r={r.in_sample} /> : null}
    </div>
  );
}

export function WalkForwardView({ r, synthetic }: { r: WalkResult; synthetic: boolean }) {
  const [view, setView] = useState<"summary" | "chosen" | "fixed">("summary");
  const unit = objectiveUnit(r.objective);
  const rows = r.folds.map((f): Segment[] => [
    { from: f.train_start, to: f.test_start, use: "in" },
    { from: f.test_start, to: f.test_end, use: "out" },
  ]);
  const spec = useMemo<ChartSpec>(
    () => ({
      kind: "bars",
      unit,
      categories: r.folds.map((f) => day(f.test_start)),
      series: [
        {
          name: "In-sample, chosen",
          values: r.folds.map((f) => f.in_sample[r.objective] ?? null),
          role: "benchmark",
        },
        {
          name: "Out-of-sample",
          values: r.folds.map((f) => f.out_of_sample[r.objective] ?? null),
          role: "strategy",
        },
      ],
    }),
    [r, unit],
  );
  return (
    <div className="stack">
      <Evidence title="Walk-forward test" synthetic={synthetic} rows={rows}>
        <span className="muted">
          {r.folds.length} windows,{" "}
          {r.mode === "anchored" ? "training from the start" : "training on a moving window"}
        </span>
      </Evidence>
      <Tabs
        label="Walk-forward detail"
        value={view}
        onChange={setView}
        items={[
          { id: "summary", label: "Windows" },
          { id: "chosen", label: "Joined out-of-sample result" },
          { id: "fixed", label: "Fixed parameters, same dates" },
        ]}
      />
      {view === "summary" ? (
        <>
          <Figures
            items={[
              {
                id: "in",
                label: `Mean ${objectiveName[r.objective]} in-sample`,
                value: byUnit(r.mean_in_sample, unit),
              },
              { id: "out", label: "Mean out-of-sample", value: byUnit(r.mean_out_of_sample, unit) },
              {
                id: "eff",
                label: (
                  <Help text="Out-of-sample average divided by the in-sample average. A value near 1 means that results survive; near 0, that they came from fitting.">
                    Efficiency
                  </Help>
                ),
                value: num(r.efficiency),
              },
              {
                id: "distinct",
                label: "Different choices",
                value: num(r.distinct_choices, 0),
                context: `Most common: ${params(r.most_common.params)}, ${r.most_common.folds} of ${r.folds.length}`,
              },
            ]}
          />
          <ChartPanel title={`${objectiveName[r.objective]} by window`} height={280} spec={spec} />
          <Panel title="Windows" flush>
            <DataTable
              rows={r.folds}
              rowKey={(f) => f.test_start}
              columns={[
                {
                  id: "train",
                  label: "Training from",
                  value: (f) => f.train_start,
                  render: (f) => day(f.train_start),
                },
                {
                  id: "test",
                  label: "Test from",
                  value: (f) => f.test_start,
                  render: (f) => day(f.test_start),
                },
                { id: "end", label: "Test to", value: (f) => f.test_end, render: (f) => day(f.test_end) },
                { id: "params", label: "Chosen", value: (f) => params(f.params) },
                {
                  id: "in",
                  label: "In-sample",
                  numeric: true,
                  value: (f) => f.in_sample[r.objective],
                  render: (f) => byUnit(f.in_sample[r.objective], unit),
                },
                {
                  id: "out",
                  label: "Out-of-sample",
                  numeric: true,
                  value: (f) => f.out_of_sample[r.objective],
                  render: (f) => byUnit(f.out_of_sample[r.objective], unit),
                },
                {
                  id: "median",
                  label: "Median combination",
                  numeric: true,
                  value: (f) => f.median_out_of_sample,
                  render: (f) => byUnit(f.median_out_of_sample, unit),
                },
              ]}
            />
          </Panel>
        </>
      ) : null}
      {view === "chosen" ? (
        <BacktestView
          r={r.result}
          synthetic={synthetic}
          evidence={[[{ from: r.result.start, to: r.result.end, use: "out" }]]}
        />
      ) : null}
      {view === "fixed" ? <BacktestView r={r.fixed_result} synthetic={synthetic} /> : null}
    </div>
  );
}

const quickColumns: Column<Record<string, Num>>[] = [
  { id: "sharpe", label: "Sharpe", numeric: true, value: (x) => x.sharpe, render: (x) => num(x.sharpe) },
  { id: "cagr", label: "CAGR", numeric: true, value: (x) => x.cagr, render: (x) => pct(x.cagr) },
  {
    id: "total",
    label: "Total return",
    numeric: true,
    value: (x) => x.total_return,
    render: (x) => pct(x.total_return),
  },
  {
    id: "mdd",
    label: "Max. drawdown",
    numeric: true,
    value: (x) => x.max_drawdown,
    render: (x) => pct(x.max_drawdown),
  },
];

export function RobustnessView({ r, synthetic }: { r: RobustResult; synthetic: boolean }) {
  const timing = r.random_timing;
  const diff = r.sharpe_difference;
  const random = useMemo<ChartSpec | null>(() => {
    if (!timing) return null;
    const h = tradeHistogram(timing.values.map((v) => ({ return: v }) as Trade));
    return (
      h && {
        kind: "histogram",
        unit: "ratio",
        role: "benchmark",
        ...h,
        reference: [{ axis: "x", value: timing.strategy, label: "This strategy" }],
      }
    );
  }, [timing]);
  const periods = useMemo<ChartSpec>(
    () => ({
      kind: "bars",
      unit: "ratio",
      categories: r.periods.map((p) => `${p.start.slice(0, 4)} to ${p.end.slice(0, 4)}`),
      series: [
        { name: "Strategy", values: r.periods.map((p) => p.sharpe), role: "strategy" },
        { name: "Benchmark", values: r.periods.map((p) => p.benchmark_sharpe), role: "benchmark" },
      ],
    }),
    [r],
  );
  return (
    <div className="stack">
      <Evidence
        title="Robustness checks"
        synthetic={synthetic}
        rows={
          r.periods.length ? [[{ from: r.periods[0]!.start, to: r.periods.at(-1)!.end, use: "none" }]] : []
        }
      >
        <span className="muted">One change at a time, everything else equal.</span>
      </Evidence>
      <Figures
        items={[
          {
            id: "base",
            label: "Sharpe ratio",
            value: num(r.base.sharpe),
            context: `Benchmark ${num(r.benchmark.sharpe)}`,
          },
          ...(diff
            ? [
                {
                  id: "diff",
                  label: (
                    <Help text="Sharpe ratio of the strategy minus that of the benchmark, with a 95 % interval from a block bootstrap. If the interval contains zero, the data cannot tell them apart.">
                      Difference with benchmark
                    </Help>
                  ),
                  value: num(diff.difference),
                  context: `95 % interval ${num(diff.ci_low)} to ${num(diff.ci_high)}`,
                },
              ]
            : []),
          ...(timing
            ? [
                {
                  id: "p",
                  label: (
                    <Help text="Share of random strategies, with the same exposure and holding time, that did at least as well.">
                      p-value against random timing
                    </Help>
                  ),
                  value: pValue(timing.p_value),
                  context: `${num(timing.draws, 0)} random strategies, median ${num(timing.median)}`,
                },
              ]
            : []),
          ...(r.noise
            ? [
                {
                  id: "noise",
                  label: "Sharpe with noisy prices",
                  value: num(r.noise.median),
                  context: `${num(r.noise.p5)} to ${num(r.noise.p95)} in 90 % of draws`,
                },
              ]
            : []),
        ]}
      />
      <Notes title="Read before trusting this result" items={r.warnings} tone="warn" />
      <div className="cols">
        <Panel title="Higher costs" flush>
          <DataTable
            rows={r.costs as Record<string, Num>[]}
            rowKey={(x) => x.multiplier!}
            columns={[
              {
                id: "m",
                label: "Costs",
                value: (x) => x.multiplier,
                render: (x) => (x.multiplier === 0 ? "None" : `${num(x.multiplier, 0)}×`),
              },
              ...quickColumns,
            ]}
          />
        </Panel>
        <Panel title="Later execution" flush>
          <DataTable
            rows={r.delays as Record<string, Num>[]}
            rowKey={(x) => x.bars!}
            columns={[
              {
                id: "b",
                label: "Extra delay",
                value: (x) => x.bars,
                render: (x) => (x.bars === 0 ? "None" : x.bars === 1 ? "1 bar" : `${num(x.bars, 0)} bars`),
              },
              ...quickColumns,
            ]}
          />
        </Panel>
        {random ? <ChartPanel title="Sharpe ratio of random strategies" height={250} spec={random} /> : null}
        <ChartPanel title="Sharpe ratio by period" height={250} spec={periods} />
        <Panel title="Without the best trades" flush>
          <DataTable
            rows={r.best_trades_removed}
            rowKey={(x) => x.removed}
            columns={[
              { id: "n", label: "Best trades removed", value: (x) => x.removed },
              {
                id: "p",
                label: "Net result",
                numeric: true,
                value: (x) => x.net_profit,
                render: (x) => signed(x.net_profit, num(x.net_profit, 0)),
              },
            ]}
          />
        </Panel>
      </div>
      {!timing ? (
        <Callout>Random timing was not tested because the strategy is always or never invested.</Callout>
      ) : null}
    </div>
  );
}
