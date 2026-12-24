export type Unit = "percent" | "ratio" | "currency" | "price" | "count" | "bars" | "probability";

/** Real minus sign, and no sign on values that round to zero. */
const minus = (s: string) => (/^-0(\.0*)?$/.test(s) ? s.slice(1) : s.replace("-", "−"));

export function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return minus(v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
}

export const pct = (v: number | null | undefined, digits = 2): string =>
  v === null || v === undefined || !Number.isFinite(v) ? "—" : `${num(v * 100, digits)}\u00a0%`;

/** A p-value is never zero, so small ones are shown as a bound. */
export const pValue = (v: number | null | undefined): string =>
  v !== null && v !== undefined && v < 0.001 ? "< 0.001" : num(v, 3);

export function byUnit(v: number | null | undefined, unit: Unit | string): string {
  switch (unit) {
    case "percent":
    case "probability":
      return pct(v);
    case "count":
      return num(v, 0);
    case "bars":
      return num(v, Number.isInteger(v) ? 0 : 1);
    case "price":
      return num(v, v !== null && v !== undefined && Math.abs(v) < 10 ? 4 : 2);
    default:
      return num(v, 2);
  }
}

export function axis(v: number, unit: Unit): string {
  const flex = (x: number, d: number) => minus(x.toLocaleString("en-US", { maximumFractionDigits: d }));
  if (unit === "percent" || unit === "probability") return `${flex(v * 100, 1)} %`;
  if (unit === "currency" && Math.abs(v) >= 1e6) return `${flex(v / 1e6, 1)}M`;
  if (unit === "currency") return Math.abs(v) >= 1000 ? `${flex(v / 1000, 1)}K` : flex(v, 0);
  return flex(v, unit === "count" ? 0 : 4);
}

export const day = (iso: string | null | undefined): string => (iso ? iso.slice(0, 10) : "—");
export const moment = (iso: string): string => iso.slice(0, 16).replace("T", " ");
/** Short parameter names that say little on their own. */
const PARAMETERS: Record<string, string> = {
  n: "Length",
  k: "Width",
  d: "Smoothing",
  smooth: "Smoothing",
  fast: "Fast length",
  slow: "Slow length",
  signal: "Signal length",
};
export const parameter = (id: string): string => PARAMETERS[id] ?? words(id);
export const words = (id: string): string => {
  const s = id.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};
export const params = (p: Record<string, unknown> | undefined): string =>
  p && Object.keys(p).length
    ? Object.entries(p)
        .map(([k, v]) => `${k} ${String(v)}`)
        .join(", ")
    : "defaults";
export const bytes = (n: number): string => (n > 1e6 ? `${num(n / 1e6, 1)} MB` : `${num(n / 1e3, 0)} KB`);

/** Parse "10, 20, 30" or "10:100:10" (from, to, step) into a sorted list of distinct numbers. */
export function parseList(text: string): number[] {
  const out = new Set<number>();
  for (const part of text.split(/[,\s]+/).filter(Boolean)) {
    const range = part.split(":").map(Number);
    if (range.some((n) => !Number.isFinite(n))) throw new Error(`"${part}" is not a number or a range`);
    if (range.length === 1) out.add(range[0]!);
    else if (range.length === 3 && range[2]! > 0 && range[1]! >= range[0]!) {
      const steps = Math.floor((range[1]! - range[0]!) / range[2]! + 1e-9);
      if (steps > 500) throw new Error(`"${part}" has too many values`);
      for (let i = 0; i <= steps; i++) out.add(Number((range[0]! + i * range[2]!).toPrecision(12)));
    } else throw new Error(`"${part}" is not a valid range; use from:to:step`);
  }
  return [...out].sort((a, b) => a - b);
}

export function toCsv(columns: string[], rows: unknown[][]): string {
  const cell = (v: unknown) => {
    let t = v === null || v === undefined ? "" : String(v);
    if (typeof v === "string" && /^[=+\-@\t]/.test(t)) t = `'${t}`; // never a spreadsheet formula
    return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };
  return [columns, ...rows].map((r) => r.map(cell).join(",")).join("\n");
}

export function download(name: string, text: string, type = "text/csv"): void {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
