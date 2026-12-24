import { useId, useState, type ButtonHTMLAttributes, type ReactNode } from "react";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "default" | "primary" | "quiet" | "danger";
  block?: boolean;
};
export function Button({ variant = "default", block, className = "", ...rest }: ButtonProps) {
  return <button type="button" className={`btn ${variant} ${block ? "block" : ""} ${className}`} {...rest} />;
}
export function IconButton({ label, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return <button type="button" className="icon-btn" aria-label={label} title={label} {...rest} />;
}

export function Field({ name, hint, children }: { name: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span className="name">{name}</span>
      {children}
      {hint ? <span className="hint">{hint}</span> : null}
    </label>
  );
}

interface NumberProps {
  name: string;
  value: number | null;
  onChange: (v: number | null) => void;
  hint?: ReactNode;
  unit?: string;
  /** The box shows value × scale. Percentages are stored as fractions and shown with scale 100. */
  scale?: number;
  optional?: boolean;
  min?: number;
  max?: number;
  step?: number;
}
const shown = (v: number | null, scale: number) =>
  v === null ? "" : String(Number((v * scale).toPrecision(12)));

/** Keeps the typed text while it is not a valid number, and only reports valid values. */
export function NumberField({
  name,
  value,
  onChange,
  hint,
  unit,
  scale = 1,
  optional,
  min,
  max,
  step,
}: NumberProps) {
  const [text, setText] = useState(shown(value, scale));
  const [seen, setSeen] = useState(value);
  if (value !== seen) {
    setSeen(value);
    if (Number(text) / scale !== value || text === "") setText(shown(value, scale));
  }
  const parse = (t: string): number | null | undefined => {
    if (t.trim() === "") return optional ? null : undefined;
    const n = Number(t);
    if (!Number.isFinite(n) || (min !== undefined && n < min) || (max !== undefined && n > max))
      return undefined;
    return n / scale;
  };
  const bad = parse(text) === undefined;
  const limits = [min !== undefined ? `at least ${min}` : "", max !== undefined ? `at most ${max}` : ""]
    .filter(Boolean)
    .join(", ");
  return (
    <Field name={name} hint={bad ? `Enter a number${limits ? ` (${limits})` : ""}.` : hint}>
      <span className="with-unit">
        <input
          className="input"
          type="number"
          inputMode="decimal"
          step={step ?? "any"}
          value={text}
          placeholder={optional ? "Off" : undefined}
          aria-invalid={bad}
          onChange={(e) => {
            setText(e.target.value);
            const v = parse(e.target.value);
            if (v !== undefined) {
              setSeen(v);
              onChange(v);
            }
          }}
        />
        {unit ? <span>{unit}</span> : null}
      </span>
    </Field>
  );
}

export function TextField(p: {
  name: string;
  value: string;
  onChange: (v: string) => void;
  hint?: ReactNode;
  placeholder?: string;
  type?: string;
  invalid?: boolean;
}) {
  return (
    <Field name={p.name} hint={p.hint}>
      <input
        className="input"
        type={p.type ?? "text"}
        value={p.value}
        placeholder={p.placeholder}
        aria-invalid={p.invalid}
        onChange={(e) => p.onChange(e.target.value)}
      />
    </Field>
  );
}

export interface Option {
  value: string;
  label: string;
  disabled?: boolean;
}
export function SelectField(p: {
  name: string;
  value: string;
  options: Option[];
  onChange: (v: string) => void;
  hint?: ReactNode;
}) {
  return (
    <Field name={p.name} hint={p.hint}>
      <select className="input" value={p.value} onChange={(e) => p.onChange(e.target.value)}>
        {p.options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
    </Field>
  );
}
export function Check({
  checked,
  onChange,
  children,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children: ReactNode;
}) {
  return (
    <label className="check">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>{children}</span>
    </label>
  );
}
export function Group({ title, open, children }: { title: string; open?: boolean; children: ReactNode }) {
  return (
    <details className="group" open={open}>
      <summary>{title}</summary>
      <div className="form">{children}</div>
    </details>
  );
}

export function Tabs<T extends string>({
  value,
  onChange,
  items,
  label,
}: {
  value: T;
  onChange: (v: T) => void;
  items: { id: T; label: string }[];
  label: string;
}) {
  const id = useId();
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {items.map((t, i) => (
        <button
          key={t.id}
          id={`${id}-${t.id}`}
          type="button"
          role="tab"
          aria-selected={t.id === value}
          tabIndex={t.id === value ? 0 : -1}
          onClick={() => onChange(t.id)}
          onKeyDown={(e) => {
            const move = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
            if (!move) return;
            const next = items[(i + move + items.length) % items.length]!;
            onChange(next.id);
            document.getElementById(`${id}-${next.id}`)?.focus();
          }}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
export function Segmented<T extends string>({
  value,
  onChange,
  items,
  label,
}: {
  value: T | null;
  onChange: (v: T) => void;
  items: { id: T; label: string }[];
  label: string;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {items.map((t) => (
        <button key={t.id} type="button" aria-pressed={t.id === value} onClick={() => onChange(t.id)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}
