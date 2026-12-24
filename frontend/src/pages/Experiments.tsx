import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileText, RotateCcw, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { roles, type ChartSpec } from "../charts/spec";
import { ResultView } from "../features/ResultView";
import { api, useReference } from "../lib/api";
import { byUnit, day, moment, num, params, pct, words } from "../lib/format";
import { draft } from "../lib/store";
import type { BacktestConfig, Comparison, Experiment, ExperimentSummary, Reproduction } from "../lib/types";
import { Button, Field, Tabs, TextField } from "../ui/controls";
import { DataTable } from "../ui/DataTable";
import { Callout, Dialog, Empty, ErrorBox, Facts, OriginBadge } from "../ui/feedback";
import { ChartPanel, Panel } from "../ui/panels";
import { splitTags } from "../ui/SaveExperiment";
import { CreateReport } from "./Reports";

const ids = (text: string | null) =>
  (text ?? "")
    .split(",")
    .map(Number)
    .filter((n) => Number.isInteger(n) && n > 0);

/** Put every curve on a common base of 100 so that different capitals can be compared. */
export function indexed(values: (number | null)[]): (number | null)[] {
  const base = values.find((v) => v !== null && v !== 0);
  return base ? values.map((v) => (v === null ? null : (v / base) * 100)) : values;
}

function Compare({ list }: { list: number[] }) {
  const { data: c, error } = useQuery({
    queryKey: ["compare", list],
    queryFn: () => api.get<Comparison>(`/experiments/compare?${list.map((i) => `ids=${i}`).join("&")}`),
  });
  const { data: reference } = useReference();
  const spec = useMemo<ChartSpec | null>(() => {
    if (!c) return null;
    const curves = c.experiments.filter((e) => c.equity[e.id]);
    if (!curves.length) return null;
    const x = [...new Set(curves.flatMap((e) => c.equity[e.id]!.time))].sort();
    const at = new Map(x.map((t, i) => [t, i]));
    return {
      kind: "line",
      time: true,
      unit: "ratio",
      x,
      series: curves.slice(0, 8).map((e, i) => {
        const line: (number | null)[] = x.map(() => null);
        const curve = c.equity[e.id]!;
        indexed(curve.value).forEach((v, k) => (line[at.get(curve.time[k]!)!] = v));
        return { name: `#${e.id} ${e.name}`, values: line, role: roles[i]! };
      }),
    };
  }, [c]);
  if (error) return <ErrorBox error={error} />;
  if (!c) return <div className="progress" />;
  return (
    <div className="stack">
      {c.issues.length ? (
        <Callout tone={c.comparable ? "warn" : "bad"}>
          <strong>
            {c.comparable ? "Compare with care" : "These experiments cannot be compared directly"}
          </strong>
          <ul>
            {c.issues.map((i) => (
              <li key={i.field}>{i.message}</li>
            ))}
          </ul>
        </Callout>
      ) : (
        <Callout tone="ok">
          Same data, period, costs and capital. The differences come from what was tested.
        </Callout>
      )}
      <Panel title="Metrics" flush>
        <DataTable
          rows={Object.entries(c.metrics)}
          rowKey={([k]) => k}
          columns={[
            { id: "m", label: "Metric", value: ([k]) => reference?.metrics[k]?.label ?? words(k) },
            ...c.experiments.map((e, i) => ({
              id: String(e.id),
              label: <Link to={`/experiments/${e.id}`}>{`#${e.id} ${e.name}`}</Link>,
              numeric: true,
              render: ([k, v]: [string, (number | null)[]]) =>
                byUnit(v[i], reference?.metrics[k]?.unit ?? "ratio"),
            })),
          ]}
        />
      </Panel>
      {spec ? (
        <ChartPanel
          title="Account value, starting at 100"
          height={320}
          spec={spec}
          note="Each curve starts at 100 on its own first date."
        />
      ) : null}
    </div>
  );
}

function Detail({ id }: { id: number }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { data: e, error } = useQuery({
    queryKey: ["experiment", id],
    queryFn: () => api.get<Experiment>(`/experiments/${id}`),
  });
  const [tab, setTab] = useState<"result" | "record">("result");
  const [reporting, setReporting] = useState(false);
  const [removing, setRemoving] = useState(false);
  const reproduce = useMutation({ mutationFn: () => api.post<Reproduction>(`/experiments/${id}/reproduce`) });
  const remove = useMutation({
    mutationFn: () => api.delete(`/experiments/${id}`),
    onSuccess: async () => {
      await navigate("/experiments");
      await client.invalidateQueries();
    },
  });
  if (error) return <ErrorBox error={error} />;
  if (!e) return <div className="progress" />;
  const backtest = (e.kind === "backtest" ? e.config : e.config.backtest) as BacktestConfig | undefined;
  const r = reproduce.data;
  return (
    <>
      {reproduce.isPending ? <div className="progress" role="progressbar" aria-label="Reproducing" /> : null}
      <div className="page-head">
        <h1>{e.name}</h1>
        <span className="badge">{e.kind_label}</span>
        {e.data.some((d) => d.origin === "synthetic") ? <OriginBadge origin="synthetic" /> : null}
        <div className="actions">
          <Link className="btn quiet" to="/experiments">
            All experiments
          </Link>
          {backtest ? (
            <Button
              onClick={() => {
                draft.set(backtest);
                void navigate("/backtesting");
              }}
            >
              Open settings in Backtesting
            </Button>
          ) : null}
          <Button onClick={() => setReporting(true)}>
            <FileText size={14} /> Report
          </Button>
          <Button variant="primary" disabled={reproduce.isPending} onClick={() => reproduce.mutate()}>
            <RotateCcw size={14} /> {reproduce.isPending ? "Reproducing" : "Reproduce"}
          </Button>
        </div>
      </div>
      <div className="stack">
        <ErrorBox error={reproduce.error} />
        {r ? (
          <Callout tone={r.identical ? "ok" : "bad"}>
            {r.identical ? (
              <>
                <strong>Reproduced exactly.</strong> Running it again gave the same result hash,{" "}
                <code>{r.new_hash.slice(0, 16)}</code>.
              </>
            ) : (
              <>
                <strong>The result is different.</strong>{" "}
                {r.differences
                  .map((d) => `${words(d.metric)} was ${num(d.stored, 4)} and is now ${num(d.now, 4)}`)
                  .join("; ") || "The headline metrics match but some detail changed"}
                .
              </>
            )}
            {!r.same_commit ? <p>The code has changed since it was saved.</p> : null}
            {Object.keys(r.environment_changes).length ? (
              <p>Different versions of {Object.keys(r.environment_changes).join(", ")}.</p>
            ) : null}
          </Callout>
        ) : null}
        <Tabs
          label="Experiment"
          value={tab}
          onChange={setTab}
          items={[
            { id: "result", label: "Result" },
            { id: "record", label: "Record" },
          ]}
        />
        {tab === "result" ? (
          <ResultView
            kind={e.kind}
            result={e.result}
            config={e.config}
            synthetic={e.data.some((d) => d.origin === "synthetic")}
          />
        ) : (
          <>
            <RecordEditor key={e.id} e={e} />
            <div className="cols">
              <Panel title="What makes it reproducible">
                <Facts
                  items={[
                    ["Settings hash", <code key="a">{e.config_hash.slice(0, 32)}</code>],
                    ["Result hash", <code key="b">{e.result_hash.slice(0, 32)}</code>],
                    ["Seed", e.seed === null ? "Not used" : String(e.seed)],
                    [
                      "Code",
                      `${e.code_version.commit?.slice(0, 10) ?? "no commit"}${e.code_version.dirty ? ", with uncommitted changes" : ""}`,
                    ],
                    [
                      "Environment",
                      Object.entries(e.environment)
                        .map(([k, v]) => `${k} ${v}`)
                        .join(", "),
                    ],
                    ["Saved", moment(e.created_at)],
                  ]}
                />
              </Panel>
              <Panel title="Data" flush>
                <DataTable
                  rows={e.data}
                  rowKey={(d) => d.version_id}
                  columns={[
                    {
                      id: "s",
                      label: "Dataset",
                      render: (d) => <Link to={`/market/${d.version_id}`}>{d.symbol}</Link>,
                    },
                    { id: "o", label: "Source", render: (d) => d.source },
                    { id: "p", label: "Period", render: (d) => `${day(d.start)} to ${day(d.end)}` },
                    {
                      id: "h",
                      label: "Content hash",
                      render: (d) => <code>{d.content_hash.slice(0, 16)}</code>,
                    },
                  ]}
                />
              </Panel>
              <Panel title="Settings" className="wide">
                <pre className="out">{JSON.stringify(e.config, null, 2)}</pre>
              </Panel>
            </div>
            <div className="row">
              {[
                ["json", "", "Everything, JSON"],
                ["xlsx", "", "Workbook, Excel"],
                ["csv", "metrics", "Metrics, CSV"],
                ["csv", "series", "Series, CSV"],
                ["csv", "trades", "Trades, CSV"],
              ].map(([fmt, table, label]) => (
                <a
                  key={label}
                  className="btn"
                  href={`/api/experiments/${id}/export?fmt=${fmt}${table ? `&table=${table}` : ""}`}
                  download
                >
                  <Download size={14} /> {label}
                </a>
              ))}
              <Button variant="danger" onClick={() => setRemoving(true)}>
                <Trash2 size={14} /> Delete experiment
              </Button>
            </div>
          </>
        )}
      </div>
      {reporting ? <CreateReport experiments={[e]} onClose={() => setReporting(false)} /> : null}
      {removing ? (
        <Dialog
          title={`Delete experiment ${id}?`}
          onClose={() => setRemoving(false)}
          footer={
            <>
              <Button onClick={() => setRemoving(false)}>Keep it</Button>
              <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
                Delete experiment
              </Button>
            </>
          }
        >
          <p>Its settings and results are lost. Reports already written are kept.</p>
          <ErrorBox error={remove.error} />
        </Dialog>
      ) : null}
    </>
  );
}

function RecordEditor({ e }: { e: Experiment }) {
  const client = useQueryClient();
  const [name, setName] = useState(e.name);
  const [notes, setNotes] = useState(e.notes);
  const [tags, setTags] = useState(e.tags.join(", "));
  const save = useMutation({
    mutationFn: () => api.patch(`/experiments/${e.id}`, { name, notes, tags: splitTags(tags) }),
    onSuccess: () => client.invalidateQueries(),
  });
  const dirty = name !== e.name || notes !== e.notes || splitTags(tags).join() !== e.tags.join();
  return (
    <Panel title="Description">
      <div className="form">
        {e.hypothesis ? <p className="prose">{e.hypothesis}</p> : null}
        <div className="pair">
          <TextField name="Name" value={name} onChange={setName} />
          <TextField name="Tags" value={tags} onChange={setTags} />
        </div>
        <Field name="Notes">
          <textarea className="input" rows={3} value={notes} onChange={(ev) => setNotes(ev.target.value)} />
        </Field>
        <div>
          <Button disabled={!dirty || !name.trim() || save.isPending} onClick={() => save.mutate()}>
            {dirty ? "Save changes" : "Saved"}
          </Button>
        </div>
        <ErrorBox error={save.error} />
      </div>
    </Panel>
  );
}

function List() {
  const navigate = useNavigate();
  const [kind, setKind] = useState("");
  const [tag, setTag] = useState("");
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<number[]>([]);
  const [reporting, setReporting] = useState(false);
  const {
    data: all = [],
    error,
    isSuccess,
  } = useQuery({
    queryKey: ["experiments", ""],
    queryFn: () => api.get<ExperimentSummary[]>("/experiments"),
  });
  const { data: kinds = [] } = useQuery({
    queryKey: ["runs"],
    queryFn: () => api.get<{ id: string; label: string }[]>("/runs"),
    staleTime: Infinity,
  });
  const tags = [...new Set(all.flatMap((e) => e.tags))].sort();
  const rows = all.filter(
    (e) =>
      (!kind || e.kind === kind) &&
      (!tag || e.tags.includes(tag)) &&
      `${e.name} ${e.hypothesis} ${e.notes} ${e.data.map((d) => d.symbol).join(" ")}`
        .toLowerCase()
        .includes(text.toLowerCase()),
  );
  return (
    <>
      <div className="page-head">
        <h1>Experiments</h1>
        <div className="actions">
          <a className="btn" href="/api/experiments/export.csv" download>
            <Download size={14} /> Export all
          </a>
          <Button disabled={!chosen.length} onClick={() => setReporting(true)}>
            <FileText size={14} /> Report ({chosen.length})
          </Button>
          <Button
            variant="primary"
            disabled={chosen.length < 2}
            onClick={() => void navigate(`/experiments?compare=${chosen.join(",")}`)}
          >
            Compare ({chosen.length})
          </Button>
        </div>
      </div>
      <ErrorBox error={error} />
      {isSuccess && !all.length ? (
        <Empty title="No experiments yet">
          <p>
            Run anything and choose “Save experiment”. The settings, data, code version and result are kept so
            that you can repeat and compare it.
          </p>
          <Link className="btn primary" to="/backtesting">
            Go to Backtesting
          </Link>
        </Empty>
      ) : (
        <div className="stack">
          <div className="row">
            <input
              className="input"
              style={{ width: 260 }}
              aria-label="Search experiments"
              placeholder="Name, hypothesis or symbol"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <select
              className="input"
              style={{ width: 190 }}
              aria-label="Type"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              <option value="">All types</option>
              {kinds.map((k) => (
                <option key={k.id} value={k.id}>
                  {k.label}
                </option>
              ))}
            </select>
            <select
              className="input"
              style={{ width: 170 }}
              aria-label="Tag"
              value={tag}
              onChange={(e) => setTag(e.target.value)}
            >
              <option value="">All tags</option>
              {tags.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </div>
          <Panel flush>
            <DataTable
              rows={rows}
              rowKey={(e) => e.id}
              pageSize={30}
              selected={(e) => chosen.includes(e.id)}
              empty="No experiment matches these filters."
              columns={[
                {
                  id: "x",
                  label: "",
                  render: (e) => (
                    <input
                      type="checkbox"
                      aria-label={`Select ${e.name}`}
                      style={{ accentColor: "var(--ink)" }}
                      checked={chosen.includes(e.id)}
                      onChange={(ev) =>
                        setChosen(
                          ev.target.checked ? [...chosen, e.id].slice(-8) : chosen.filter((c) => c !== e.id),
                        )
                      }
                    />
                  ),
                },
                { id: "id", label: "No.", numeric: true, value: (e) => e.id },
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
                  value: (e) => e.data.map((d) => d.symbol).join(", "),
                  render: (e) => (
                    <>
                      {e.data.map((d) => d.symbol).join(", ")}{" "}
                      {e.data.some((d) => d.origin === "synthetic") ? (
                        <OriginBadge origin="synthetic" />
                      ) : null}
                    </>
                  ),
                },
                {
                  id: "p",
                  label: "Parameters",
                  render: (e) => (e.summary.params ? params(e.summary.params) : "—"),
                },
                {
                  id: "s",
                  label: "Sharpe",
                  numeric: true,
                  value: (e) => e.metrics.sharpe,
                  render: (e) => num(e.metrics.sharpe),
                },
                {
                  id: "c",
                  label: "CAGR",
                  numeric: true,
                  value: (e) => e.metrics.cagr,
                  render: (e) => pct(e.metrics.cagr),
                },
                {
                  id: "m",
                  label: "Max. drawdown",
                  numeric: true,
                  value: (e) => e.metrics.max_drawdown,
                  render: (e) => pct(e.metrics.max_drawdown),
                },
                { id: "g", label: "Tags", render: (e) => e.tags.join(", ") || "—" },
                { id: "t", label: "Saved", value: (e) => e.created_at, render: (e) => moment(e.created_at) },
              ]}
            />
          </Panel>
        </div>
      )}
      {reporting ? (
        <CreateReport
          experiments={all.filter((e) => chosen.includes(e.id))}
          onClose={() => setReporting(false)}
        />
      ) : null}
    </>
  );
}

export default function Experiments() {
  const { id } = useParams();
  const [search] = useSearchParams();
  const compare = ids(search.get("compare"));
  if (id) return <Detail key={id} id={Number(id)} />;
  if (compare.length > 1)
    return (
      <>
        <div className="page-head">
          <h1>Compare experiments</h1>
          <div className="actions">
            <Link className="btn quiet" to="/experiments">
              All experiments
            </Link>
          </div>
        </div>
        <Compare list={compare} />
      </>
    );
  return <List />;
}
