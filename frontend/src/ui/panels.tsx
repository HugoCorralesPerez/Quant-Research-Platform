import {
  ArrowDown,
  ArrowUp,
  Columns2,
  Download,
  EyeOff,
  Maximize2,
  Minimize2,
  RectangleHorizontal,
  Table2,
} from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Chart } from "../charts/Chart";
import { chartTable, type ChartSpec } from "../charts/spec";
import { download, num, toCsv } from "../lib/format";
import { persistent } from "../lib/store";
import { Button, IconButton } from "./controls";
import { DataTable } from "./DataTable";

export function Panel({
  title,
  tools,
  children,
  flush,
  className = "",
}: {
  title?: ReactNode;
  tools?: ReactNode;
  children: ReactNode;
  flush?: boolean;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {title || tools ? (
        <header>
          {title ? <h2>{title}</h2> : null}
          {tools ? <div className="tools">{tools}</div> : null}
        </header>
      ) : null}
      <div className={`body ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

/** A chart with its numbers: every plot can be read as a table, downloaded and enlarged. */
export function ChartPanel({
  title,
  spec,
  height = 260,
  note,
  tools,
  wide,
}: {
  title: string;
  wide?: boolean;
  spec: ChartSpec;
  height?: number;
  note?: ReactNode;
  tools?: ReactNode;
}) {
  const [table, setTable] = useState(false);
  const [full, setFull] = useState(false);
  useEffect(() => {
    if (!full) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setFull(false);
    addEventListener("keydown", close);
    return () => removeEventListener("keydown", close);
  }, [full]);
  const data = useMemo(() => (table ? chartTable(spec) : null), [table, spec]);
  const save = () => {
    const t = chartTable(spec);
    download(`${title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.csv`, toCsv(t.columns, t.rows));
  };
  return (
    <Panel
      title={title}
      className={full ? "fullscreen" : wide ? "wide" : ""}
      tools={
        <>
          {tools}
          <IconButton
            label={table ? "Show the chart" : "Show the data as a table"}
            aria-pressed={table}
            onClick={() => setTable(!table)}
          >
            <Table2 size={15} />
          </IconButton>
          <IconButton label="Download the data as CSV" onClick={save}>
            <Download size={15} />
          </IconButton>
          <IconButton label={full ? "Restore size" : "Enlarge"} onClick={() => setFull(!full)}>
            {full ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </IconButton>
        </>
      }
    >
      {data ? (
        <DataTable
          columns={data.columns.map((c, i) => ({
            id: String(i),
            label: c,
            numeric: i > 0,
            value: (r: (string | number | null)[]) => r[i] ?? null,
            render: (r: (string | number | null)[]) => {
              const v = r[i];
              return typeof v === "number"
                ? num(v, Math.abs(v) < 10 ? 4 : 2)
                : String(v ?? "—").replace("T00:00:00+00:00", "");
            },
          }))}
          rows={data.rows}
          rowKey={(_, i) => i}
          pageSize={12}
        />
      ) : (
        <Chart spec={spec} height={full ? "calc(100vh - 130px)" : height} label={title} />
      )}
      {note ? <p className="note">{note}</p> : null}
    </Panel>
  );
}

// -- configurable board ------------------------------------------------------------------------------

export interface BoardItem {
  id: string;
  title: string;
  wide?: boolean;
  node: ReactNode;
}
interface Layout {
  order: string[];
  hidden: string[];
  wide: Record<string, boolean>;
}
const layouts = persistent<Record<string, Layout>>("layouts", {});
export const resetLayouts = () => layouts.set({});

/** Items in the saved order, with new ones at the end. Unknown ids in the layout are ignored. */
export function arrange(items: BoardItem[], layout: Layout | undefined): BoardItem[] {
  const rank = new Map((layout?.order ?? []).map((id, i) => [id, i]));
  return items
    .map((item, i) => ({ item, key: rank.get(item.id) ?? 1000 + i }))
    .sort((a, b) => a.key - b.key)
    .map((x) => x.item);
}

/** Panels that can be moved, widened or hidden. The arrangement is remembered for each page. */
export function Board({ id, items }: { id: string; items: BoardItem[] }) {
  const [all, setAll] = layouts.use();
  const [editing, setEditing] = useState(false);
  const layout = all[id];
  const sorted = arrange(items, layout);
  const isWide = (i: BoardItem) => layout?.wide[i.id] ?? i.wide ?? false;
  const change = (patch: Partial<Layout>) =>
    setAll((old) => ({
      ...old,
      [id]: {
        order: sorted.map((i) => i.id),
        hidden: layout?.hidden ?? [],
        wide: layout?.wide ?? {},
        ...patch,
      },
    }));
  const move = (index: number, by: number) => {
    const order = sorted.map((i) => i.id);
    const [item] = order.splice(index, 1);
    order.splice(index + by, 0, item!);
    change({ order });
  };
  const hidden = sorted.filter((i) => layout?.hidden.includes(i.id));
  return (
    <div className="stack">
      <div className="cols">
        {sorted.map((item, i) =>
          layout?.hidden.includes(item.id) ? null : (
            <div key={item.id} className={isWide(item) ? "wide" : ""}>
              {editing ? (
                <div className="row" style={{ padding: "4px 0" }}>
                  <span className="muted">{item.title}</span>
                  <IconButton
                    label={`Move ${item.title} earlier`}
                    disabled={i === 0}
                    onClick={() => move(i, -1)}
                  >
                    <ArrowUp size={15} />
                  </IconButton>
                  <IconButton
                    label={`Move ${item.title} later`}
                    disabled={i === sorted.length - 1}
                    onClick={() => move(i, 1)}
                  >
                    <ArrowDown size={15} />
                  </IconButton>
                  <IconButton
                    label={isWide(item) ? `Make ${item.title} half width` : `Make ${item.title} full width`}
                    onClick={() => change({ wide: { ...layout?.wide, [item.id]: !isWide(item) } })}
                  >
                    {isWide(item) ? <Columns2 size={15} /> : <RectangleHorizontal size={15} />}
                  </IconButton>
                  <IconButton
                    label={`Hide ${item.title}`}
                    onClick={() => change({ hidden: [...(layout?.hidden ?? []), item.id] })}
                  >
                    <EyeOff size={15} />
                  </IconButton>
                </div>
              ) : null}
              {item.node}
            </div>
          ),
        )}
      </div>
      <div className="row">
        <Button variant="quiet" onClick={() => setEditing(!editing)}>
          {editing ? "Done arranging" : "Arrange panels"}
        </Button>
        {editing && layout ? (
          <Button
            variant="quiet"
            onClick={() =>
              setAll((old) => Object.fromEntries(Object.entries(old).filter(([key]) => key !== id)))
            }
          >
            Restore default arrangement
          </Button>
        ) : null}
        {hidden.map((i) => (
          <Button
            key={i.id}
            variant="quiet"
            onClick={() => change({ hidden: layout!.hidden.filter((h) => h !== i.id) })}
          >
            Show {i.title}
          </Button>
        ))}
      </div>
    </div>
  );
}
