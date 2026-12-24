import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Button } from "./controls";

export interface Column<T> {
  id: string;
  label: ReactNode;
  numeric?: boolean;
  value?: (row: T) => string | number | null | undefined;
  render?: (row: T) => ReactNode;
}
interface Props<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T, index: number) => string | number;
  pageSize?: number;
  empty?: ReactNode;
  selected?: (row: T) => boolean;
  initialSort?: { id: string; descending: boolean };
}

/** Missing values always sort last, whatever the direction. */
export function sortRows<T>(
  rows: T[],
  value: (row: T) => string | number | null | undefined,
  descending: boolean,
): T[] {
  const sign = descending ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = value(a);
    const y = value(b);
    if (x === null || x === undefined) return y === null || y === undefined ? 0 : 1;
    if (y === null || y === undefined) return -1;
    return (
      sign * (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y)))
    );
  });
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  pageSize = 50,
  empty = "Nothing to show.",
  selected,
  initialSort,
}: Props<T>) {
  const [sort, setSort] = useState(initialSort ?? null);
  const [page, setPage] = useState(0);
  const sorted = useMemo(() => {
    const column = sort && columns.find((c) => c.id === sort.id);
    return column?.value ? sortRows(rows, column.value, sort!.descending) : rows;
  }, [rows, sort, columns]);
  const pages = Math.max(1, Math.ceil(sorted.length / pageSize));
  const current = Math.min(page, pages - 1);
  const visible = sorted.slice(current * pageSize, (current + 1) * pageSize);
  if (!rows.length)
    return (
      <p className="muted" style={{ padding: "8px var(--pad)" }}>
        {empty}
      </p>
    );
  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {columns.map((c) => {
                const active = sort?.id === c.id;
                return (
                  <th
                    key={c.id}
                    scope="col"
                    className={c.numeric ? "num" : ""}
                    aria-sort={active ? (sort.descending ? "descending" : "ascending") : undefined}
                  >
                    {c.value ? (
                      <button
                        type="button"
                        onClick={() =>
                          setSort({ id: c.id, descending: active ? !sort.descending : !!c.numeric })
                        }
                      >
                        {c.label}
                        {active ? sort.descending ? <ArrowDown size={12} /> : <ArrowUp size={12} /> : null}
                      </button>
                    ) : (
                      c.label
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visible.map((r, i) => (
              <tr key={rowKey(r, current * pageSize + i)} className={selected?.(r) ? "selected" : ""}>
                {columns.map((c) => (
                  <td key={c.id} className={c.numeric ? "num" : ""}>
                    {c.render ? c.render(r) : (c.value?.(r) ?? "—")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 ? (
        <div className="table-foot">
          <span>
            {(current * pageSize + 1).toLocaleString("en-US")} to{" "}
            {Math.min((current + 1) * pageSize, sorted.length).toLocaleString("en-US")} of{" "}
            {sorted.length.toLocaleString("en-US")}
          </span>
          <Button variant="quiet" disabled={current === 0} onClick={() => setPage(current - 1)}>
            Previous
          </Button>
          <Button variant="quiet" disabled={current === pages - 1} onClick={() => setPage(current + 1)}>
            Next
          </Button>
        </div>
      ) : null}
    </>
  );
}
