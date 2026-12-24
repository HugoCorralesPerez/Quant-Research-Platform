import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link } from "react-router";
import { equitySpec } from "../features/results";
import { api, useDatasets } from "../lib/api";
import { bytes, day, moment, num, pct } from "../lib/format";
import type {
  BacktestResult,
  Experiment,
  HoldoutResult,
  Overview as Data,
  SystemInfo,
  WalkResult,
} from "../lib/types";
import { DataTable } from "../ui/DataTable";
import { Empty, ErrorBox, Evidence, Facts, Figures, OriginBadge, QualityBadge, Status } from "../ui/feedback";
import { Board, ChartPanel, Panel } from "../ui/panels";

const WITH_EQUITY: Record<string, (r: unknown) => { r: BacktestResult; use: "none" | "out" }> = {
  backtest: (r) => ({ r: r as BacktestResult, use: "none" }),
  holdout: (r) => ({ r: (r as HoldoutResult).out_of_sample, use: "out" }),
  walk_forward: (r) => ({ r: (r as WalkResult).result, use: "out" }),
};

function LatestResult({ id }: { id: number }) {
  const { data } = useQuery({
    queryKey: ["experiment", id],
    queryFn: () => api.get<Experiment>(`/experiments/${id}`),
  });
  const view = useMemo(() => {
    if (!data) return null;
    const { r, use } = WITH_EQUITY[data.kind]!(data.result);
    return { r, use, spec: equitySpec(r, false, false) };
  }, [data]);
  if (!data || !view) return <Panel title="Latest result">Loading.</Panel>;
  return (
    <div className="stack">
      <Evidence
        title={data.name}
        synthetic={data.data.some((d) => d.origin === "synthetic")}
        rows={[[{ from: view.r.start, to: view.r.end, use: view.use }]]}
      >
        <Link to={`/experiments/${id}`}>Open experiment {id}</Link>
      </Evidence>
      <ChartPanel title={`Account value, ${data.kind_label.toLowerCase()}`} height={260} spec={view.spec} />
    </div>
  );
}

export default function Overview() {
  const { data, error } = useQuery({ queryKey: ["overview"], queryFn: () => api.get<Data>("/overview") });
  const { data: system } = useQuery({ queryKey: ["system"], queryFn: () => api.get<SystemInfo>("/system") });
  const { data: datasets = [] } = useDatasets();
  if (error) return <ErrorBox error={error} />;
  if (!data) return <div className="progress" />;
  if (!data.datasets.total)
    return (
      <Empty title="There is no data yet">
        <p>
          Run <code>qrp seed</code> to load the datasets included with the project, or import your own file.
        </p>
        <Link className="btn primary" to="/market?import=1">
          Import a file
        </Link>
      </Empty>
    );
  const flagged = datasets.filter((d) => d.quality.status !== "pass");
  const latest = data.experiments.recent.find((e) => e.kind in WITH_EQUITY);
  return (
    <div className="stack">
      <div className="page-head" style={{ marginBottom: 2 }}>
        <h1>Overview</h1>
        <div className="actions">
          <Link className="btn" to="/market?import=1">
            Import a file
          </Link>
          <Link className="btn primary" to="/research?study=1">
            New study
          </Link>
        </div>
      </div>
      <Figures
        items={[
          {
            id: "d",
            label: "Datasets",
            value: num(data.datasets.total, 0),
            context: Object.entries(data.datasets.by_origin)
              .map(([k, v]) => `${v} ${k === "user" ? "imported" : k}`)
              .join(", "),
          },
          {
            id: "b",
            label: "Price bars",
            value: num(data.datasets.bars, 0),
            context: `Latest ${day(data.datasets.latest)}`,
          },
          {
            id: "q",
            label: "Quality",
            value: `${data.datasets.by_quality.pass ?? 0} of ${data.datasets.total}`,
            context: "passed without warnings",
          },
          {
            id: "e",
            label: "Experiments",
            value: num(data.experiments.total, 0),
            context: "recorded and reproducible",
          },
          { id: "s", label: "Saved strategies", value: num(data.strategies, 0) },
          { id: "r", label: "Reports", value: num(data.reports.length, 0) },
        ]}
      />
      <Board
        id="overview"
        items={[
          ...(latest
            ? [{ id: "latest", title: "Latest result", wide: true, node: <LatestResult id={latest.id} /> }]
            : []),
          {
            id: "experiments",
            title: "Recent experiments",
            wide: true,
            node: (
              <Panel
                title="Recent experiments"
                tools={
                  <Link className="btn quiet" to="/experiments">
                    All experiments
                  </Link>
                }
                flush
              >
                <DataTable
                  rows={data.experiments.recent}
                  rowKey={(e) => e.id}
                  empty="Nothing recorded yet. Run a backtest and save it, or start a complete study."
                  columns={[
                    {
                      id: "n",
                      label: "Name",
                      value: (e) => e.name,
                      render: (e) => <Link to={`/experiments/${e.id}`}>{e.name}</Link>,
                    },
                    { id: "k", label: "Type", value: (e) => e.kind_label },
                    {
                      id: "d",
                      label: "Data",
                      value: (e) => e.data.map((x) => x.symbol).join(", "),
                      render: (e) => (
                        <>
                          {e.data.map((x) => x.symbol).join(", ")}{" "}
                          {e.data.some((x) => x.origin === "synthetic") ? (
                            <OriginBadge origin="synthetic" />
                          ) : null}
                        </>
                      ),
                    },
                    {
                      id: "s",
                      label: "Sharpe",
                      numeric: true,
                      value: (e) => e.metrics.sharpe,
                      render: (e) => num(e.metrics.sharpe),
                    },
                    {
                      id: "m",
                      label: "Max. drawdown",
                      numeric: true,
                      value: (e) => e.metrics.max_drawdown,
                      render: (e) => pct(e.metrics.max_drawdown),
                    },
                    {
                      id: "t",
                      label: "Saved",
                      value: (e) => e.created_at,
                      render: (e) => moment(e.created_at),
                    },
                  ]}
                />
              </Panel>
            ),
          },
          {
            id: "quality",
            title: "Data to review",
            node: (
              <Panel title="Data to review" flush>
                <DataTable
                  rows={flagged}
                  rowKey={(d) => d.version_id}
                  empty="Every dataset passed the quality checks."
                  columns={[
                    {
                      id: "s",
                      label: "Dataset",
                      value: (d) => d.symbol,
                      render: (d) => <Link to={`/market/${d.version_id}`}>{d.symbol}</Link>,
                    },
                    {
                      id: "q",
                      label: "Quality",
                      value: (d) => d.quality.status,
                      render: (d) => <QualityBadge quality={d.quality} />,
                    },
                    { id: "i", label: "First issue", render: (d) => d.quality.issues[0]?.message ?? "—" },
                  ]}
                />
              </Panel>
            ),
          },
          {
            id: "investigations",
            title: "Investigations",
            node: (
              <Panel title="Investigations" flush>
                <DataTable
                  rows={data.investigations}
                  rowKey={(i) => i.id}
                  empty="No investigations yet."
                  columns={[
                    {
                      id: "t",
                      label: "Title",
                      value: (i) => i.title,
                      render: (i) => <Link to={`/research/${i.id}`}>{i.title}</Link>,
                    },
                    {
                      id: "s",
                      label: "Status",
                      value: (i) => i.status,
                      render: (i) => <Status value={i.status} />,
                    },
                    {
                      id: "u",
                      label: "Updated",
                      value: (i) => i.updated_at,
                      render: (i) => day(i.updated_at),
                    },
                  ]}
                />
              </Panel>
            ),
          },
          ...(system
            ? [
                {
                  id: "system",
                  title: "System",
                  node: (
                    <Panel title="System">
                      <Facts
                        items={[
                          ["Server", `Running, version ${system.code.package}`],
                          ["Python", system.environment.python ?? "—"],
                          ["Stored prices", bytes(system.store_bytes)],
                          [
                            "Downloads from public sources",
                            system.network_enabled ? "Allowed" : "Turned off",
                          ],
                          [
                            "Python strategies",
                            system.isolation.network_blocked_by_os
                              ? "Isolated process without network or file writing"
                              : "Isolated process; this system cannot block the network",
                          ],
                        ]}
                      />
                    </Panel>
                  ),
                },
              ]
            : []),
        ]}
      />
    </div>
  );
}
