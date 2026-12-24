import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { roles } from "../charts/spec";
import { api, useDatasets } from "../lib/api";
import { day, moment, num, params } from "../lib/format";
import { draft } from "../lib/store";
import type {
  Investigation,
  InvestigationSummary,
  NotebookOutput,
  StudyConfig,
  StudyResult,
} from "../lib/types";
import { Button, Check, Field, IconButton, NumberField, Tabs, TextField } from "../ui/controls";
import { DataTable } from "../ui/DataTable";
import { Callout, Dialog, Empty, ErrorBox, Facts, Status } from "../ui/feedback";
import { DatasetChecklist, GridFields, useGrid } from "../ui/forms";
import { ChartPanel, Panel } from "../ui/panels";
import { CodeArea } from "./Strategies";

const SECTIONS: { id: string; label: string; hint: string }[] = [
  { id: "objective", label: "Objective", hint: "The question, in one or two sentences." },
  { id: "hypothesis", label: "Hypothesis", hint: "What you expect and why. Write it before testing." },
  { id: "methodology", label: "Methodology", hint: "How it will be tested and what would prove it wrong." },
  { id: "dataset", label: "Dataset", hint: "Source, period, and what the prices represent." },
  { id: "variables", label: "Variables", hint: "What changes, what is measured, what is held constant." },
  { id: "results", label: "Results", hint: "What was found, including what did not work." },
  { id: "conclusions", label: "Conclusions", hint: "What the evidence supports, and what it does not." },
  { id: "limitations", label: "Limitations", hint: "Reasons to doubt the result." },
];
const STATUSES = ["draft", "running", "concluded", "rejected"].map((value) => ({
  value,
  label: value[0]!.toUpperCase() + value.slice(1),
}));

function Output({ o }: { o: NotebookOutput }) {
  if (o.type === "text") return <pre className="out">{o.text}</pre>;
  if (o.type === "chart")
    return (
      <ChartPanel
        title={o.title || "Chart"}
        height={260}
        spec={{
          kind: "line",
          time: !!o.time,
          x: o.x ?? [],
          xLabel: "",
          unit: "ratio",
          series: (o.series ?? []).map((s, i) => ({ ...s, role: roles[i % roles.length]! })),
        }}
      />
    );
  return (
    <Panel title={o.title || undefined} flush>
      <DataTable
        rows={o.rows ?? []}
        rowKey={(_, i) => i}
        columns={(o.columns ?? []).map((c, i) => ({
          id: String(i),
          label: c,
          numeric: typeof o.rows?.[0]?.[i] === "number",
          value: (r: (string | number | null)[]) => r[i],
          render: (r: (string | number | null)[]) =>
            typeof r[i] === "number" ? num(r[i], Number.isInteger(r[i]) ? 0 : 4) : String(r[i] ?? "—"),
        }))}
      />
      {(o.total_rows ?? 0) > (o.rows?.length ?? 0) ? (
        <p className="table-foot">
          The first {o.rows!.length} of {num(o.total_rows, 0)} rows.
        </p>
      ) : null}
    </Panel>
  );
}

const FIRST_CELL = `r = returns(data["SYMBOL"]["close"])
show(summary(r), "Daily returns")
show(autocorrelation(r, lags=10), "Autocorrelation")
chart({"Growth": (1 + r).cumprod()}, "Growth of one unit")`;

function Notebook({ item, save }: { item: Investigation; save: (patch: object) => Promise<unknown> }) {
  const client = useQueryClient();
  const { data: datasets = [] } = useDatasets();
  const [cells, setCells] = useState(item.cells.map((c) => c.code));
  const run = useMutation({
    mutationFn: async () => {
      await save({ cells: cells.map((code) => ({ code })) });
      return api.post<Investigation>(`/investigations/${item.id}/run`, { seed: 0 });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["investigation", item.id] }),
  });
  const symbols = datasets
    .filter((d) => item.dataset_version_ids.includes(d.version_id))
    .map((d) => d.symbol);
  const last = item.last_run;
  return (
    <div className="stack">
      <Callout>
        {symbols.length ? (
          <>
            <code>data</code> holds {symbols.join(", ")}. Available: <code>returns</code>,{" "}
            <code>summary</code>, <code>stationarity</code>, <code>autocorrelation</code>,{" "}
            <code>arch_effect</code>, <code>regression</code>, <code>forward_returns</code>, <code>show</code>
            , <code>chart</code>, <code>rng</code>, <code>np</code>, <code>pd</code>.
          </>
        ) : (
          "Choose the datasets of this investigation in the document tab before running code."
        )}
      </Callout>
      {cells.map((code, i) => {
        const r = last?.cells[i];
        return (
          <div className="cell-editor" key={i}>
            <span className="n">{i + 1}</span>
            <div className="stack" style={{ gap: 6 }}>
              <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 28px" }}>
                <CodeArea
                  label={`Cell ${i + 1}`}
                  rows={Math.max(3, code.split("\n").length + 1)}
                  value={code}
                  onChange={(v) => setCells(cells.map((c, k) => (k === i ? v : c)))}
                />
                <IconButton
                  label={`Delete cell ${i + 1}`}
                  onClick={() => setCells(cells.filter((_, k) => k !== i))}
                >
                  <X size={14} />
                </IconButton>
              </div>
              {r?.stdout ? <pre className="out">{r.stdout}</pre> : null}
              {r?.error ? (
                <Callout tone="bad">
                  <pre style={{ margin: 0, whiteSpace: "pre-wrap" }}>{r.error}</pre>
                </Callout>
              ) : null}
              {r?.outputs.map((o, k) => (
                <Output key={k} o={o} />
              ))}
            </div>
          </div>
        );
      })}
      <div className="row">
        <Button
          onClick={() =>
            setCells([...cells, cells.length ? "" : FIRST_CELL.replace("SYMBOL", symbols[0] ?? "SYMBOL")])
          }
        >
          <Plus size={14} /> Cell
        </Button>
        <Button
          variant="primary"
          disabled={!cells.length || !symbols.length || run.isPending}
          onClick={() => run.mutate()}
        >
          <Play size={14} /> {run.isPending ? "Running" : "Run all from the start"}
        </Button>
        {last ? (
          <span className="muted">
            Last run {moment(last.run_at)}, output hash <code>{last.outputs_hash.slice(0, 12)}</code>
          </span>
        ) : null}
      </div>
      <ErrorBox error={run.error} />
    </div>
  );
}

function Detail({ item }: { item: Investigation }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [tab, setTab] = useState<"document" | "notebook" | "experiments">("document");
  const [title, setTitle] = useState(item.title);
  const [status, setStatus] = useState(item.status);
  const [sections, setSections] = useState(item.sections);
  const [ids, setIds] = useState(item.dataset_version_ids);
  const [removing, setRemoving] = useState(false);
  const save = useMutation({
    mutationFn: (patch: object) => api.patch<Investigation>(`/investigations/${item.id}`, patch),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["investigation", item.id] });
      await client.invalidateQueries({ queryKey: ["investigations"] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/investigations/${item.id}`),
    onSuccess: async () => {
      await navigate("/research");
      await client.invalidateQueries();
    },
  });
  const dirty =
    title !== item.title ||
    status !== item.status ||
    JSON.stringify(sections) !== JSON.stringify(item.sections) ||
    JSON.stringify(ids) !== JSON.stringify(item.dataset_version_ids);
  return (
    <div className="stack">
      <div className="row">
        <input
          className="input"
          style={{ flex: "1 1 260px", width: "auto", fontSize: 16, fontWeight: 600 }}
          aria-label="Title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <select
          className="input"
          style={{ width: 130 }}
          aria-label="Status"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          {STATUSES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
        <Button
          variant="primary"
          disabled={!dirty || !title.trim() || save.isPending}
          onClick={() => save.mutate({ title, status, sections, dataset_version_ids: ids })}
        >
          {dirty ? "Save changes" : "Saved"}
        </Button>
      </div>
      <ErrorBox error={save.error} />
      <Tabs
        label="Investigation"
        value={tab}
        onChange={setTab}
        items={[
          { id: "document", label: "Document" },
          { id: "notebook", label: `Notebook (${item.cells.length})` },
          { id: "experiments", label: `Experiments (${item.experiments.length})` },
        ]}
      />
      {tab === "document" ? (
        <>
          {SECTIONS.map((s) => (
            <Field key={s.id} name={s.label} hint={s.hint}>
              <textarea
                className="input"
                style={{ font: "400 14px/1.6 var(--prose)" }}
                rows={Math.min(
                  16,
                  Math.max(
                    2,
                    Math.ceil((sections[s.id]?.length ?? 0) / 100) +
                      (sections[s.id]?.split("\n").length ?? 0),
                  ),
                )}
                value={sections[s.id] ?? ""}
                onChange={(e) => setSections({ ...sections, [s.id]: e.target.value })}
              />
            </Field>
          ))}
          <Panel title="Datasets used by the notebook">
            <DatasetChecklist value={ids} onChange={setIds} />
          </Panel>
          <div>
            <Button variant="danger" onClick={() => setRemoving(true)}>
              <Trash2 size={14} /> Delete investigation
            </Button>
          </div>
        </>
      ) : null}
      {tab === "notebook" ? <Notebook item={item} save={(p) => save.mutateAsync(p)} /> : null}
      {tab === "experiments" ? (
        <Panel flush>
          <DataTable
            rows={item.experiments}
            rowKey={(e) => e.id}
            empty="No experiments are linked. Choose this investigation when you save one."
            columns={[
              {
                id: "n",
                label: "Name",
                value: (e) => e.name,
                render: (e) => <Link to={`/experiments/${e.id}`}>{e.name}</Link>,
              },
              { id: "k", label: "Type", value: (e) => e.kind_label },
              { id: "p", label: "Parameters", render: (e) => params(e.summary.params) },
              {
                id: "s",
                label: "Sharpe",
                numeric: true,
                value: (e) => e.metrics.sharpe,
                render: (e) => num(e.metrics.sharpe),
              },
              { id: "t", label: "Saved", value: (e) => e.created_at, render: (e) => moment(e.created_at) },
            ]}
          />
        </Panel>
      ) : null}
      {removing ? (
        <Dialog
          title="Delete this investigation?"
          onClose={() => setRemoving(false)}
          footer={
            <>
              <Button onClick={() => setRemoving(false)}>Keep it</Button>
              <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
                Delete investigation
              </Button>
            </>
          }
        >
          <p>The document and its notebook are lost. Its experiments are kept.</p>
          <ErrorBox error={remove.error} />
        </Dialog>
      ) : null}
    </div>
  );
}

function StudyDialog({ onClose }: { onClose: () => void }) {
  const { data, error } = useQuery({
    queryKey: ["study-demo"],
    queryFn: () => api.get<StudyConfig>("/studies/demo"),
    staleTime: Infinity,
  });
  return data ? (
    <StudyForm example={data} onClose={onClose} />
  ) : (
    <Dialog title="New study" onClose={onClose}>
      <ErrorBox error={error} />
    </Dialog>
  );
}
function StudyForm({ example, onClose }: { example: StudyConfig; onClose: () => void }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [config] = draft.use();
  const { data: datasets = [] } = useDatasets();
  const [own, setOwn] = useState(false);
  const [text, setText] = useState({
    title: "",
    objective: "",
    hypothesis: "",
    variables: "",
    limitations: "",
  });
  const [split, setSplit] = useState(example.split);
  const [stress, setStress] = useState(example.stress_multiple);
  const grid = useGrid(config.strategy);
  const words = own ? text : example;
  const set = (k: keyof typeof text) => (v: string) => setText({ ...text, [k]: v });
  const body: StudyConfig = own
    ? { ...example, ...text, backtest: config, grid: grid.grid, split, stress_multiple: stress, tags: [] }
    : example;
  const run = useMutation({
    mutationFn: () => api.post<StudyResult>("/studies", body),
    onSuccess: async (r) => {
      await client.invalidateQueries();
      onClose();
      void navigate(`/research/${r.investigation_id}`);
    },
  });
  const symbols = datasets
    .filter((d) => body.backtest.datasets.includes(d.version_id))
    .map((d) => d.symbol)
    .join(", ");
  const ready =
    !own ||
    (text.title.trim().length > 2 &&
      text.hypothesis.trim().length > 9 &&
      grid.combinations > 1 &&
      config.datasets.length > 0);
  return (
    <Dialog
      title="New study"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!ready || run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? "Running the study" : "Run study"}
          </Button>
        </>
      }
    >
      <div className="form">
        <p className="muted">
          Checks the data, records the hypothesis, runs the backtest, sensitivity, out-of-sample, walk-forward
          and robustness tests, saves each one and writes a report. The rule that decides the verdict is fixed
          before running.
        </p>
        <Check checked={own} onChange={setOwn}>
          Use my own strategy and hypothesis instead of the example
        </Check>
        {own ? (
          <>
            <TextField name="Title" value={text.title} onChange={set("title")} />
            {(["objective", "hypothesis", "variables", "limitations"] as const).map((k) => (
              <Field
                key={k}
                name={SECTIONS.find((s) => s.id === k)!.label}
                hint={SECTIONS.find((s) => s.id === k)!.hint}
              >
                <textarea
                  className="input"
                  rows={2}
                  value={text[k]}
                  onChange={(e) => set(k)(e.target.value)}
                />
              </Field>
            ))}
            <Callout>
              Uses the dataset and strategy open in <Link to="/backtesting">Backtesting</Link>:{" "}
              {symbols || "no dataset chosen"}, {config.strategy.name ?? config.strategy.id}.
            </Callout>
            <div className="pair">
              <TextField name="First out-of-sample date" type="date" value={split} onChange={setSplit} />
              <NumberField
                name="Costs it must survive"
                unit="×"
                min={1.1}
                max={20}
                value={stress}
                onChange={(v) => v !== null && setStress(v)}
              />
            </div>
            <GridFields grid={grid} />
          </>
        ) : (
          <Facts
            items={[
              ["Title", words.title],
              ["Hypothesis", words.hypothesis],
              ["Data", symbols],
              ["Strategy", `${example.backtest.strategy.id}, ${params(example.backtest.strategy.params)}`],
              ["Out-of-sample from", day(example.split)],
              ["Known limits", words.limitations],
            ]}
          />
        )}
        <ErrorBox error={run.error} />
      </div>
    </Dialog>
  );
}

export default function Research() {
  const { id } = useParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const { data: list = [], isSuccess } = useQuery({
    queryKey: ["investigations"],
    queryFn: () => api.get<InvestigationSummary[]>("/investigations"),
  });
  const chosen = id ? Number(id) : list[0]?.id;
  const { data: item, error } = useQuery({
    queryKey: ["investigation", chosen],
    queryFn: () => api.get<Investigation>(`/investigations/${chosen}`),
    enabled: chosen !== undefined,
  });
  const create = useMutation({
    mutationFn: () => api.post<Investigation>("/investigations", { title: "Untitled investigation" }),
    onSuccess: async (i) => {
      await client.invalidateQueries({ queryKey: ["investigations"] });
      void navigate(`/research/${i.id}`);
    },
  });
  return (
    <>
      <div className="page-head">
        <h1>Research</h1>
        <div className="actions">
          <Button disabled={create.isPending} onClick={() => create.mutate()}>
            <Plus size={14} /> Blank investigation
          </Button>
          <Button variant="primary" onClick={() => setSearch({ study: "1" })}>
            New study
          </Button>
        </div>
      </div>
      <ErrorBox error={error ?? create.error} />
      {isSuccess && !list.length ? (
        <Empty title="No investigations yet">
          <p>
            An investigation keeps the question, the hypothesis, the code and the experiments together. A
            study fills one in by running every test in order.
          </p>
        </Empty>
      ) : (
        <div className="workbench">
          <aside className="side list panel" aria-label="Investigations">
            <div className="picker">
              {list.map((i) => (
                <button
                  key={i.id}
                  type="button"
                  aria-current={i.id === chosen}
                  onClick={() => void navigate(`/research/${i.id}`)}
                >
                  <strong>{i.title}</strong>
                  <Status value={i.status} />
                  <span className="sub">{i.hypothesis || day(i.updated_at)}</span>
                </button>
              ))}
            </div>
          </aside>
          {item ? <Detail key={`${item.id}-${item.updated_at}`} item={item} /> : null}
        </div>
      )}
      {search.has("study") ? <StudyDialog onClose={() => setSearch({})} /> : null}
    </>
  );
}
