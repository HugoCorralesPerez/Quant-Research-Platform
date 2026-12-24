import { useMutation, useQuery, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import { Download, Plus, Trash2, Upload, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import type { ChartSpec, Role } from "../charts/spec";
import { api, useDatasets, useReference } from "../lib/api";
import { byUnit, day, moment, num, parameter, pct, words } from "../lib/format";
import { draft, persistent } from "../lib/store";
import { withDatasets } from "../lib/strategy";
import type { Dataset, ImportPreview, PriceChart, Source } from "../lib/types";
import {
  Button,
  Field,
  IconButton,
  NumberField,
  SelectField,
  Segmented,
  Tabs,
  TextField,
} from "../ui/controls";
import { DataTable } from "../ui/DataTable";
import { Callout, Dialog, Empty, ErrorBox, Facts, OriginBadge, QualityBadge } from "../ui/feedback";
import { ChartPanel, Panel } from "../ui/panels";

interface Chosen {
  id: string;
  params: Record<string, number>;
}
const indicatorStore = persistent<Chosen[]>("chart-indicators", []);
const PERIODS = [
  { id: "1", label: "1Y" },
  { id: "3", label: "3Y" },
  { id: "5", label: "5Y" },
  { id: "10", label: "10Y" },
  { id: "all", label: "All" },
];
const FREQUENCIES = ["1min", "5min", "15min", "1h", "4h", "1d", "1w", "1mo"];
const ROLES: Role[] = [
  "accent2",
  "accent3",
  "accent4",
  "accent5",
  "accent6",
  "accent7",
  "accent8",
  "strategy",
];

export function yearsBefore(iso: string, years: number): string {
  const d = new Date(iso);
  d.setUTCFullYear(d.getUTCFullYear() - years);
  return d.toISOString().slice(0, 10);
}

/** More candles than this do not fit on the screen, so the chart starts as a line. */
const READABLE_CANDLES = 400;

export function priceChartSpec(c: PriceChart, log: boolean, candles = true): ChartSpec {
  let n = 0;
  const next = (): Role => ROLES[n++ % ROLES.length]!;
  const label = (i: PriceChart["indicators"][number], o: string) =>
    `${o === i.id ? i.name : `${i.name} ${o.replace(/_/g, " ")}`}${Object.keys(i.params).length ? ` ${Object.values(i.params).join(", ")}` : ""}`;
  const shown = (i: PriceChart["indicators"][number]) =>
    i.id === "bollinger" ? i.outputs.filter((o) => ["middle", "upper", "lower"].includes(o.name)) : i.outputs;
  const overlays = c.indicators
    .filter((i) => i.overlay)
    .flatMap((i) => {
      const role = next();
      return shown(i).map((o, k) => ({ name: label(i, o.name), values: o.values, role, dashed: k > 0 }));
    });
  const panes = c.indicators
    .filter((i) => !i.overlay)
    .map((i) => ({
      title: i.name,
      series: i.outputs.map((o) => ({ name: label(i, o.name), values: o.values, role: next() })),
    }));
  const hasVolume = c.volume.some((v) => v !== null && v > 0);
  return {
    kind: "price",
    name: c.symbol,
    time: c.time,
    open: c.open,
    high: c.high,
    low: c.low,
    close: c.close,
    volume: hasVolume ? c.volume : null,
    candles: candles && !c.close_only,
    log,
    overlays,
    panes,
  };
}

function AddIndicator({ dataset, onAdd }: { dataset: Dataset; onAdd: (c: Chosen) => void }) {
  const { data } = useReference();
  const [open, setOpen] = useState(false);
  const [id, setId] = useState("sma");
  const [params, setParams] = useState<Record<string, number>>({});
  const info = data?.indicators.find((i) => i.id === id);
  const blocked = (i: { needs_range: boolean; needs_volume: boolean }) =>
    (i.needs_range && dataset.close_only) || (i.needs_volume && !dataset.has_volume);
  return (
    <>
      <Button variant="quiet" onClick={() => setOpen(true)}>
        <Plus size={14} /> Indicator
      </Button>
      {open && data ? (
        <Dialog
          title="Add indicator"
          onClose={() => setOpen(false)}
          footer={
            <Button
              variant="primary"
              disabled={!info || blocked(info)}
              onClick={() => {
                onAdd({
                  id,
                  params: Object.fromEntries(info!.params.map((p) => [p.name, params[p.name] ?? p.default])),
                });
                setOpen(false);
              }}
            >
              Add indicator
            </Button>
          }
        >
          <div className="form">
            <SelectField
              name="Indicator"
              value={id}
              options={data.indicators.map((i) => ({
                value: i.id,
                label: `${i.name} (${i.category})`,
                disabled: blocked(i),
              }))}
              onChange={(v) => {
                setId(v);
                setParams({});
              }}
            />
            {info ? <pre className="out">{info.formula}</pre> : null}
            {info?.note ? <p className="muted">{info.note}</p> : null}
            <div className="pair">
              {info?.params.map((p) => (
                <NumberField
                  key={`${id}${p.name}`}
                  name={p.description || parameter(p.name)}
                  min={p.minimum}
                  max={p.maximum}
                  step={p.integer ? 1 : undefined}
                  value={params[p.name] ?? p.default}
                  onChange={(v) => v !== null && setParams({ ...params, [p.name]: v })}
                />
              ))}
            </div>
            {data.indicators.some(blocked) ? (
              <p className="muted">
                Indicators that need highs, lows or volume are off because this dataset does not have them.
              </p>
            ) : null}
          </div>
        </Dialog>
      ) : null}
    </>
  );
}

function Explorer({ dataset }: { dataset: Dataset }) {
  const [indicators, setIndicators] = indicatorStore.use();
  const [period, setPeriod] = useState("5");
  const [frequency, setFrequency] = useState(dataset.frequency);
  const [log, setLog] = useState(false);
  const [style, setStyle] = useState<"candles" | "line" | null>(null);
  const { data: reference } = useReference();
  const usable = indicators.filter((c) => {
    const i = reference?.indicators.find((x) => x.id === c.id);
    return i && !(i.needs_range && dataset.close_only) && !(i.needs_volume && !dataset.has_volume);
  });
  const start = period === "all" ? null : yearsBefore(dataset.end, Number(period));
  const body = { start, end: null, frequency, indicators: usable };
  const { data, error, isFetching } = useQuery({
    queryKey: ["chart", dataset.version_id, body],
    queryFn: () => api.post<PriceChart>(`/datasets/${dataset.version_id}/chart`, body),
    placeholderData: keepPreviousData,
    enabled: !!reference,
  });
  const candles = style ? style === "candles" : (data?.time.length ?? 0) <= READABLE_CANDLES;
  const spec = useMemo(() => (data ? priceChartSpec(data, log, candles) : null), [data, log, candles]);
  const panes = data ? data.indicators.filter((i) => !i.overlay).length + (dataset.has_volume ? 1 : 0) : 0;
  const first = data?.close.find((v) => v !== null);
  const last = data?.close.at(-1);
  return (
    <div className="stack">
      <div className="row">
        <Segmented label="Period" value={period} onChange={setPeriod} items={PERIODS} />
        <Segmented
          label="Frequency"
          value={frequency}
          onChange={setFrequency}
          items={FREQUENCIES.slice(FREQUENCIES.indexOf(dataset.frequency)).map((f) => ({ id: f, label: f }))}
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
        {dataset.close_only ? null : (
          <Segmented
            label="Chart type"
            value={candles ? "candles" : "line"}
            onChange={setStyle}
            items={[
              { id: "candles", label: "Candles" },
              { id: "line", label: "Line" },
            ]}
          />
        )}
        <AddIndicator dataset={dataset} onAdd={(c) => setIndicators([...indicators, c].slice(-8))} />
        {usable.map((c) => (
          <span className="badge" key={JSON.stringify(c)}>
            {reference?.indicators.find((i) => i.id === c.id)?.name} {Object.values(c.params).join(", ")}
            <IconButton
              label={`Remove ${c.id}`}
              style={{ width: 16, height: 16 }}
              onClick={() => setIndicators(indicators.filter((x) => x !== c))}
            >
              <X size={11} />
            </IconButton>
          </span>
        ))}
      </div>
      <ErrorBox error={error} />
      {spec && data ? (
        <div className={isFetching ? "busy" : ""}>
          <ChartPanel
            title={`${dataset.symbol}, ${dataset.currency}`}
            height={400 + panes * 95}
            spec={spec}
            note={[
              first && last
                ? `${day(data.time[0])} to ${day(data.time.at(-1))}: ${pct(last / first - 1)} change in price.`
                : "",
              data.merged_bars > 1
                ? `Each point joins ${data.merged_bars} bars to stay readable. Highs and lows are kept.`
                : "",
              data.close_only ? "Only closing prices exist, so there are no candles." : "",
            ].join(" ")}
          />
        </div>
      ) : null}
    </div>
  );
}

function QualityTab({ d }: { d: Dataset }) {
  return (
    <div className="stack">
      <Panel title="Quality checks" tools={<QualityBadge quality={d.quality} />} flush>
        <DataTable
          rows={d.quality.issues}
          rowKey={(i) => i.code}
          empty="No issues were found."
          columns={[
            { id: "s", label: "Severity", value: (i) => i.severity, render: (i) => words(i.severity) },
            { id: "m", label: "What was found", value: (i) => i.message },
            { id: "c", label: "Bars", numeric: true, value: (i) => i.count, render: (i) => num(i.count, 0) },
          ]}
        />
      </Panel>
      <div className="cols">
        <Panel title="Measurements">
          <Facts
            items={Object.entries(d.quality.stats ?? {}).map(([k, v]) => [
              words(k),
              typeof v === "number"
                ? k.includes("ratio")
                  ? pct(v, 3)
                  : num(v, Number.isInteger(v) ? 0 : 4)
                : String(v ?? "—"),
            ])}
          />
        </Panel>
        <Panel title="Checks applied">
          <ul>
            {d.quality.checks_run?.map((c) => (
              <li key={c}>{words(c)}</li>
            ))}
          </ul>
        </Panel>
      </div>
      <p className="muted">Extreme moves are reported and never deleted. They may be real.</p>
    </div>
  );
}

function ImportDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { data: reference } = useReference();
  const [file, setFile] = useState<File | null>(null);
  const [read, setRead] = useState({ date_format: "", timezone: "UTC", decimal: "." });
  const [meta, setMeta] = useState({
    symbol: "",
    name: "",
    frequency: "1d",
    asset_class: "equity",
    currency: "USD",
    price_basis: "unknown",
    source_note: "",
  });
  const form = (extra: Record<string, string>) => {
    const body = new FormData();
    body.append("file", file!);
    Object.entries({ ...read, ...extra }).forEach(([k, v]) => body.append(k, v));
    return body;
  };
  const preview = useQuery({
    queryKey: ["preview", file?.name, file?.lastModified, file?.size, read],
    queryFn: () => api.post<ImportPreview>("/datasets/preview", form({})),
    enabled: !!file,
    retry: false,
  });
  const load = useMutation({
    mutationFn: () => api.post<{ created: boolean; dataset: Dataset }>("/datasets/import", form(meta)),
    onSuccess: async (r) => {
      await client.invalidateQueries();
      onClose();
      void navigate(`/market/${r.dataset.version_id}`);
    },
  });
  const p = preview.data;
  const set = (key: keyof typeof meta) => (v: string) => setMeta({ ...meta, [key]: v });
  const options = (values: string[] | undefined) =>
    (values ?? []).map((v) => ({ value: v, label: words(v) }));
  return (
    <Dialog
      title="Import prices from a file"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!p || !meta.symbol.trim() || load.isPending}
            onClick={() => load.mutate()}
          >
            {load.isPending ? "Importing" : "Import"}
          </Button>
        </>
      }
    >
      <div className="form">
        <Field
          name="CSV or Parquet file"
          hint="It needs a date column and a closing price. Open, high, low, adjusted close and volume are optional."
        >
          <input
            type="file"
            accept=".csv,.txt,.parquet,.pq"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              setFile(f);
              if (f && !meta.symbol)
                setMeta({
                  ...meta,
                  symbol: f.name
                    .replace(/\.[^.]+$/, "")
                    .replace(/[^A-Za-z0-9._-]/g, "")
                    .toUpperCase()
                    .slice(0, 20),
                });
            }}
          />
        </Field>
        <div className="pair">
          <TextField
            name="Date format"
            value={read.date_format}
            placeholder="Detect"
            hint="Example: %d/%m/%Y"
            onChange={(v) => setRead({ ...read, date_format: v })}
          />
          <SelectField
            name="Decimal mark"
            value={read.decimal}
            options={[
              { value: ".", label: "Point (1.25)" },
              { value: ",", label: "Comma (1,25)" },
            ]}
            onChange={(v) => setRead({ ...read, decimal: v })}
          />
        </div>
        <ErrorBox error={preview.error} />
        {p ? (
          <>
            <Callout tone={p.usable_rows === p.rows ? "ok" : "warn"}>
              {num(p.usable_rows, 0)} of {num(p.rows, 0)} rows can be used, from {day(p.start)} to{" "}
              {day(p.end)}.{p.bad_timestamps ? ` ${num(p.bad_timestamps, 0)} dates could not be read.` : ""}
              {p.repairs.conflicting_duplicates
                ? ` ${p.repairs.conflicting_duplicates} repeated dates have different prices.`
                : ""}
              {p.close_only ? " Only closing prices were found." : ""}
            </Callout>
            <DataTable
              rows={p.sample.slice(0, 4)}
              rowKey={(_, i) => i}
              columns={["Date", ...p.columns].map((c, i) => ({
                id: c,
                label: words(c),
                numeric: i > 0,
                render: (r: (string | number | null)[]) =>
                  i === 0 ? moment(String(r[0])) : byUnit(r[i] as number | null, "price"),
              }))}
            />
            <div className="pair">
              <TextField name="Symbol" value={meta.symbol} onChange={set("symbol")} />
              <TextField name="Name" value={meta.name} onChange={set("name")} />
              <SelectField
                name="Frequency"
                value={meta.frequency}
                options={(reference?.frequencies ?? []).map((v) => ({ value: v, label: v }))}
                hint={
                  p.median_gap_hours
                    ? `Typical gap between rows: ${num(p.median_gap_hours, 1)} hours.`
                    : undefined
                }
                onChange={set("frequency")}
              />
              <SelectField
                name="Asset class"
                value={meta.asset_class}
                options={options(reference?.asset_classes)}
                onChange={set("asset_class")}
              />
              <TextField
                name="Currency"
                value={meta.currency}
                onChange={(v) => set("currency")(v.toUpperCase())}
              />
              <SelectField
                name="Prices are"
                value={meta.price_basis}
                options={options(reference?.price_bases)}
                hint="Adjusted or not for dividends and splits."
                onChange={set("price_basis")}
              />
            </div>
            <TextField
              name="Where the data comes from"
              value={meta.source_note}
              hint="Kept with the dataset and shown in reports."
              onChange={set("source_note")}
            />
          </>
        ) : null}
        <ErrorBox error={load.error} />
      </div>
    </Dialog>
  );
}

function SourcesDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { data: sources = [] } = useQuery({
    queryKey: ["sources"],
    queryFn: () => api.get<Source[]>("/sources"),
  });
  const usable = sources.filter((s) => s.symbols.length);
  const [id, setId] = useState("ecb");
  const [symbol, setSymbol] = useState("");
  const [frequency, setFrequency] = useState("1d");
  const [start, setStart] = useState("2015-01-01");
  const source = usable.find((s) => s.id === id);
  const chosen = source?.symbols.includes(symbol) ? symbol : (source?.symbols[0] ?? "");
  const load = useMutation({
    mutationFn: () =>
      api.post<{ created: boolean; dataset: Dataset }>("/sources/fetch", {
        source: id,
        symbol: chosen,
        frequency: id === "bitstamp" ? frequency : "1d",
        start,
      }),
    onSuccess: async (r) => {
      await client.invalidateQueries();
      onClose();
      void navigate(`/market/${r.dataset.version_id}`);
    },
  });
  return (
    <Dialog
      title="Download from a public source"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!source?.network_enabled || load.isPending}
            onClick={() => load.mutate()}
          >
            {load.isPending ? "Downloading" : "Download"}
          </Button>
        </>
      }
    >
      <div className="form">
        <SelectField
          name="Source"
          value={id}
          options={usable.map((s) => ({ value: s.id, label: s.name }))}
          onChange={setId}
        />
        {source ? (
          <>
            <Facts
              items={[
                ["Terms", source.license],
                [
                  "Can be redistributed",
                  source.redistributable ? "Yes, with attribution" : "No. Kept on this computer only",
                ],
                [
                  "Website",
                  <a key="u" href={source.url} target="_blank" rel="noreferrer">
                    {source.url}
                  </a>,
                ],
              ]}
            />
            {source.limitations.map((l) => (
              <p className="muted" key={l}>
                {l}
              </p>
            ))}
            <div className="pair">
              <SelectField
                name="Series"
                value={chosen}
                options={source.symbols.map((s) => ({ value: s, label: s }))}
                onChange={setSymbol}
              />
              {id === "bitstamp" ? (
                <SelectField
                  name="Frequency"
                  value={frequency}
                  options={source.frequencies.map((f) => ({ value: f, label: f }))}
                  onChange={setFrequency}
                />
              ) : null}
              {id === "bitstamp" ? (
                <TextField name="From" type="date" value={start} onChange={setStart} />
              ) : null}
            </div>
            {!source.network_enabled ? (
              <Callout tone="warn">Downloads are turned off in this installation.</Callout>
            ) : null}
          </>
        ) : null}
        <ErrorBox error={load.error} />
      </div>
    </Dialog>
  );
}

export default function Market() {
  const { id } = useParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const { data: datasets = [], isLoading, error } = useDatasets();
  const [filter, setFilter] = useState("");
  const [tab, setTab] = useState<"chart" | "quality" | "source">("chart");
  const [sources, setSources] = useState(false);
  const [removing, setRemoving] = useState(false);
  const chosen =
    datasets.find((d) => d.version_id === Number(id)) ??
    datasets.find((d) => d.symbol === "EURUSD") ??
    datasets[0];
  const detail = useQuery({
    queryKey: ["dataset", Number(id ?? chosen?.version_id)],
    queryFn: () => api.get<Dataset>(`/datasets/${id ?? chosen!.version_id}`),
    enabled: !!chosen || !!id,
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/datasets/${detail.data!.dataset_id}`),
    onSuccess: async () => {
      setRemoving(false);
      await navigate("/market");
      await client.invalidateQueries();
    },
  });
  const d = detail.data;
  const list = datasets.filter((x) =>
    `${x.symbol} ${x.name} ${x.source} ${x.asset_class}`.toLowerCase().includes(filter.toLowerCase()),
  );
  const importing = search.has("import");
  return (
    <>
      <div className="page-head">
        <h1>Market Data</h1>
        <div className="actions">
          <Button onClick={() => setSources(true)}>
            <Download size={14} /> Download from a source
          </Button>
          <Button variant="primary" onClick={() => setSearch({ import: "1" })}>
            <Upload size={14} /> Import a file
          </Button>
        </div>
      </div>
      <ErrorBox error={error ?? detail.error} />
      {!isLoading && !datasets.length ? (
        <Empty title="There is no data yet">
          <p>
            Import a file or run <code>qrp seed</code> to load the datasets included with the project.
          </p>
        </Empty>
      ) : null}
      {datasets.length ? (
        <div className="workbench">
          <aside className="side list panel" aria-label="Datasets">
            <div style={{ padding: 10 }}>
              <input
                className="input"
                aria-label="Filter datasets"
                placeholder="Filter datasets"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
            </div>
            <div className="picker">
              {list.map((x) => (
                <button
                  key={x.version_id}
                  type="button"
                  aria-current={x.version_id === d?.version_id}
                  onClick={() => void navigate(`/market/${x.version_id}`)}
                >
                  <span>
                    <strong>{x.symbol}</strong> <span className="muted">{x.frequency}</span>
                  </span>
                  {x.origin === "synthetic" ? (
                    <OriginBadge origin={x.origin} />
                  ) : x.quality.status !== "pass" ? (
                    <QualityBadge quality={x.quality} />
                  ) : (
                    <span />
                  )}
                  <span className="sub">{x.name}</span>
                </button>
              ))}
            </div>
          </aside>
          {d ? (
            <div className="stack">
              <div className="row">
                <h2 style={{ font: "600 16px/1.3 var(--ui)" }}>{d.name}</h2>
                <OriginBadge origin={d.origin} />
                <QualityBadge quality={d.quality} />
                <span className="muted">
                  {num(d.rows, 0)} bars, {day(d.start)} to {day(d.end)}
                </span>
                <Button
                  variant="quiet"
                  style={{ marginLeft: "auto" }}
                  onClick={() => {
                    draft.set((c) => withDatasets(c, [d.version_id], datasets));
                    void navigate("/backtesting");
                  }}
                >
                  Backtest a strategy on it
                </Button>
              </div>
              <Tabs
                label="Dataset"
                value={tab}
                onChange={setTab}
                items={[
                  { id: "chart", label: "Chart" },
                  { id: "quality", label: "Quality" },
                  { id: "source", label: "Source and versions" },
                ]}
              />
              {tab === "chart" ? <Explorer key={d.version_id} dataset={d} /> : null}
              {tab === "quality" ? <QualityTab d={d} /> : null}
              {tab === "source" ? (
                <div className="stack">
                  <Panel title="Source">
                    <Facts
                      items={[
                        [
                          "Source",
                          d.source_url ? (
                            <a key="s" href={d.source_url} target="_blank" rel="noreferrer">
                              {d.source}
                            </a>
                          ) : (
                            d.source
                          ),
                        ],
                        ["Licence", d.license],
                        ["Attribution", d.attribution || "—"],
                        ["Transformation", d.transformation || "None"],
                        ["Price basis", words(d.price_basis)],
                        ["Asset class", words(d.asset_class)],
                        ["Bars per year", num(d.periods_per_year, 0)],
                        ["Time zone", d.timezone],
                        ["Obtained", moment(d.downloaded_at)],
                        ["Content hash", <code key="h">{d.content_hash}</code>],
                      ]}
                    />
                  </Panel>
                  {d.limitations.length ? (
                    <Panel title="Known limitations">
                      <ul className="prose">
                        {d.limitations.map((l) => (
                          <li key={l}>{l}</li>
                        ))}
                      </ul>
                    </Panel>
                  ) : null}
                  <Panel title="Versions" flush>
                    <DataTable
                      rows={d.history ?? []}
                      rowKey={(h) => h.version_id}
                      selected={(h) => h.version_id === d.version_id}
                      columns={[
                        { id: "v", label: "Version", value: (h) => h.version },
                        {
                          id: "r",
                          label: "Bars",
                          numeric: true,
                          value: (h) => h.rows,
                          render: (h) => num(h.rows, 0),
                        },
                        { id: "e", label: "Ends", value: (h) => h.end, render: (h) => day(h.end) },
                        {
                          id: "h",
                          label: "Content hash",
                          render: (h) => <code>{h.content_hash.slice(0, 16)}</code>,
                        },
                      ]}
                    />
                  </Panel>
                  <div>
                    <Button variant="danger" onClick={() => setRemoving(true)}>
                      <Trash2 size={14} /> Delete dataset
                    </Button>
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
      {importing ? <ImportDialog onClose={() => setSearch({})} /> : null}
      {sources ? <SourcesDialog onClose={() => setSources(false)} /> : null}
      {removing && d ? (
        <Dialog
          title={`Delete ${d.symbol}?`}
          onClose={() => setRemoving(false)}
          footer={
            <>
              <Button onClick={() => setRemoving(false)}>Keep it</Button>
              <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
                Delete dataset
              </Button>
            </>
          }
        >
          <p>
            All its versions are removed from this computer. Experiments that used it keep their results but
            cannot be reproduced.
          </p>
          <ErrorBox error={remove.error} />
        </Dialog>
      ) : null}
    </>
  );
}
