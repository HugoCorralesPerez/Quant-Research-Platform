import { CircleAlert, CircleCheck, Info, OctagonX, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { byUnit, day, words } from "../lib/format";
import type { MetricInfo, Metrics, Origin, Quality } from "../lib/types";
import { IconButton } from "./controls";

export function Callout({
  tone = "info",
  children,
}: {
  tone?: "info" | "warn" | "bad" | "ok";
  children: ReactNode;
}) {
  const Icon = { info: Info, warn: TriangleAlert, bad: OctagonX, ok: CircleCheck }[tone];
  return (
    <div className={`callout ${tone}`} role={tone === "bad" ? "alert" : undefined}>
      <Icon size={16} aria-hidden />
      <div>{children}</div>
    </div>
  );
}
export const ErrorBox = ({ error }: { error: Error | null }) =>
  error ? <Callout tone="bad">{error.message}</Callout> : null;

export function Notes({
  title,
  items,
  tone = "info",
}: {
  title: string;
  items: string[] | undefined;
  tone?: "info" | "warn";
}) {
  if (!items?.length) return null;
  return (
    <Callout tone={tone}>
      <strong>{title}</strong>
      <ul>
        {[...new Set(items)].map((t) => (
          <li key={t}>{t}</li>
        ))}
      </ul>
    </Callout>
  );
}

export function QualityBadge({ quality }: { quality: Pick<Quality, "status" | "issues"> }) {
  const n = quality.issues.length;
  const [tone, Icon, text] = {
    pass: ["ok", CircleCheck, "Passed"],
    warn: ["warn", CircleAlert, `${n} ${n === 1 ? "warning" : "warnings"}`],
    fail: ["bad", OctagonX, "Failed"],
  }[quality.status] as [string, typeof Info, string];
  return (
    <span className={`badge ${tone}`}>
      <Icon size={12} aria-hidden />
      {text}
    </span>
  );
}
export const OriginBadge = ({ origin }: { origin: Origin }) => (
  <span className={`badge ${origin}`}>
    {{ real: "Real", synthetic: "Synthetic", user: "Imported" }[origin]}
  </span>
);

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

/** Term with its definition. Opens on click or focus, so it works with a keyboard and on touch screens. */
export function Help({ children, text, formula }: { children: ReactNode; text: string; formula?: string }) {
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const show = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    setAt({
      left: Math.max(8, Math.min(r.left, innerWidth - 296)),
      top: Math.min(r.bottom + 6, innerHeight - 150),
    });
  };
  return (
    <span className="help">
      <button
        type="button"
        onFocus={(e) => show(e.currentTarget)}
        onClick={(e) => show(e.currentTarget)}
        onBlur={() => setAt(null)}
        onMouseEnter={(e) => show(e.currentTarget)}
        onMouseLeave={() => setAt(null)}
      >
        {children}
      </button>
      {at ? (
        <span className="popover" role="tooltip" style={at}>
          {formula ? <code>{formula}</code> : null}
          {text}
        </span>
      ) : null}
    </span>
  );
}

const READING: Record<MetricInfo["better"], string> = {
  higher: "Higher is better.",
  lower: "Lower is better.",
  none: "",
};
export function MetricName({ info }: { info: MetricInfo }) {
  return (
    <Help
      formula={info.formula}
      text={[info.note, READING[info.better]].filter(Boolean).join(" ") || info.label}
    >
      {info.label}
    </Help>
  );
}

export interface Figure {
  label: ReactNode;
  value: string;
  context?: ReactNode;
  id: string;
}
export function Figures({ items }: { items: Figure[] }) {
  return (
    <dl className="figures">
      {items.map((f) => (
        <div key={f.id}>
          <dt>{f.label}</dt>
          <dd className="value">{f.value}</dd>
          {f.context ? <dd className="context">{f.context}</dd> : null}
        </div>
      ))}
    </dl>
  );
}
export function MetricFigures({
  metrics,
  benchmark,
  benchmarkLabel,
  info,
  ids,
}: {
  metrics: Metrics;
  benchmark: Metrics;
  benchmarkLabel: string;
  info: Record<string, MetricInfo> | undefined;
  ids: string[];
}) {
  if (!info) return null;
  return (
    <Figures
      items={ids.flatMap((id) => {
        const m = metrics[id];
        const d = info[id];
        if (!m || !d) return [];
        const ref = benchmark[id];
        const doubt = m.status !== "ok";
        return [
          {
            id,
            label: (
              <>
                <MetricName info={d} />
                {doubt ? (
                  <Help text={m.note || "Not reliable with this sample."}>
                    <TriangleAlert size={12} aria-label="Low confidence" color="var(--warn)" />
                  </Help>
                ) : null}
              </>
            ),
            value: byUnit(m.value, d.unit),
            context:
              ref && d.group !== "trades"
                ? `${benchmarkLabel} ${byUnit(ref.value, d.unit)}`
                : doubt
                  ? "Low confidence"
                  : undefined,
          },
        ];
      })}
    />
  );
}

// -- evidence timeline -------------------------------------------------------------------------------

export interface Segment {
  from: string;
  to: string;
  use: "in" | "estimate" | "valid" | "out" | "none";
}
const USE: Record<Segment["use"], string> = {
  in: "Used to choose",
  estimate: "Used to estimate",
  valid: "Validation",
  out: "Out-of-sample",
  none: "Not validated",
};

/**
 * Shows which dates were used to choose something and which only to test it. It appears above every
 * result, because the same Sharpe ratio means different things on each side.
 */
export function Evidence({
  rows,
  synthetic,
  title,
  children,
}: {
  rows: Segment[][];
  synthetic?: boolean;
  title: string;
  children?: ReactNode;
}) {
  const all = rows.flat();
  if (!all.length) return null;
  const start = Math.min(...all.map((s) => Date.parse(s.from)));
  const end = Math.max(...all.map((s) => Date.parse(s.to)));
  const span = Math.max(end - start, 1);
  const uses = (["in", "estimate", "valid", "out", "none"] as const).filter((u) =>
    all.some((s) => s.use === u),
  );
  return (
    <section className={`evidence ${synthetic ? "synthetic" : ""}`} aria-label="Evidence">
      <div className="head">
        <strong>{title}</strong>
        {synthetic ? <OriginBadge origin="synthetic" /> : null}
        {children}
        <span className="key">
          {uses.map((u) => (
            <span key={u}>
              <i className={u} />
              {USE[u]}
            </span>
          ))}
        </span>
      </div>
      <div className="rows">
        {rows.map((segments, i) => (
          <div className="track" key={i}>
            {segments.map((s) => (
              <span
                key={s.from + s.use}
                className={`seg ${s.use}`}
                title={`${USE[s.use]}: ${day(s.from)} to ${day(s.to)}`}
                style={{
                  left: `${((Date.parse(s.from) - start) / span) * 100}%`,
                  width: `${((Date.parse(s.to) - Date.parse(s.from)) / span) * 100}%`,
                }}
              />
            ))}
          </div>
        ))}
      </div>
      <div className="ends">
        <span>{day(new Date(start).toISOString())}</span>
        <span>{day(new Date(end).toISOString())}</span>
      </div>
    </section>
  );
}

// -- dialog ------------------------------------------------------------------------------------------

export function Dialog({
  title,
  onClose,
  children,
  footer,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <header>
        <h2>{title}</h2>
        <IconButton label="Close" onClick={onClose}>
          <X size={16} />
        </IconButton>
      </header>
      <div className="content">{children}</div>
      {footer ? <footer>{footer}</footer> : null}
    </dialog>
  );
}
export const Facts = ({ items }: { items: [string, ReactNode][] }) => (
  <dl className="facts">{items.map(([k, v]) => [<dt key={`${k}-t`}>{k}</dt>, <dd key={k}>{v}</dd>])}</dl>
);
export const Status = ({ value }: { value: string }) => <span className="badge">{words(value)}</span>;
