import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { rankCommands, SECTIONS } from "../App";
import { RuleBuilder } from "../pages/Strategies";
import { RULES_TEMPLATE } from "../lib/strategy";
import type { Rules } from "../lib/types";
import { NumberField } from "./controls";
import { DataTable, sortRows } from "./DataTable";
import { Evidence } from "./feedback";
import { arrange, Board } from "./panels";

describe("NumberField", () => {
  const setup = (value: number | null, props = {}) => {
    const onChange = vi.fn();
    function Host() {
      const [v, setV] = useState(value);
      return (
        <NumberField
          name="Rate"
          value={v}
          onChange={(x) => {
            onChange(x);
            setV(x);
          }}
          {...props}
        />
      );
    }
    render(<Host />);
    return { onChange, input: screen.getByLabelText(/Rate/) };
  };
  it("shows a stored fraction as a percentage and reports a fraction", async () => {
    const { onChange, input } = setup(0.05, { scale: 100, unit: "%" });
    expect(input).toHaveProperty("value", "5");
    await userEvent.clear(input);
    await userEvent.type(input, "7.5");
    expect(onChange).toHaveBeenLastCalledWith(0.075);
    expect(input).toHaveProperty("value", "7.5");
  });
  it("does not report values outside the limits and says what is allowed", async () => {
    const { onChange, input } = setup(5, { min: 2, max: 9 });
    await userEvent.clear(input);
    await userEvent.type(input, "1");
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText(/at least 2, at most 9/)).toBeTruthy();
  });
  it("turns an empty optional field into no value", async () => {
    const { onChange, input } = setup(0.1, { optional: true });
    await userEvent.clear(input);
    expect(onChange).toHaveBeenLastCalledWith(null);
  });
});

describe("DataTable", () => {
  it("keeps missing values last in both directions", () => {
    const rows = [{ v: 2 }, { v: null }, { v: 10 }];
    expect(sortRows(rows, (r) => r.v, true).map((r) => r.v)).toEqual([10, 2, null]);
    expect(sortRows(rows, (r) => r.v, false).map((r) => r.v)).toEqual([2, 10, null]);
  });
  it("sorts by a column and moves between pages", async () => {
    render(
      <DataTable
        rows={[1, 2, 3].map((v) => ({ v }))}
        rowKey={(r) => r.v}
        pageSize={2}
        columns={[{ id: "v", label: "Value", numeric: true, value: (r) => r.v }]}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Value" }));
    const cells = () => screen.getAllByRole("cell").map((c) => c.textContent);
    expect(cells()).toEqual(["3", "2"]);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(cells()).toEqual(["1"]);
  });
});

describe("Evidence", () => {
  it("names every kind of period and marks synthetic data", () => {
    render(
      <Evidence
        title="Test"
        synthetic
        rows={[
          [
            { from: "2010-01-01", to: "2018-01-01", use: "in" },
            { from: "2018-01-01", to: "2020-01-01", use: "out" },
          ],
        ]}
      />,
    );
    const region = screen.getByRole("region", { name: "Evidence" });
    expect(within(region).getByText("Used to choose")).toBeTruthy();
    expect(within(region).getByText("Out-of-sample")).toBeTruthy();
    expect(within(region).getByText("Synthetic")).toBeTruthy();
  });
});

describe("Board", () => {
  const items = ["a", "b", "c"].map((id) => ({ id, title: id.toUpperCase(), node: <p>{`panel ${id}`}</p> }));
  it("applies the saved order and puts unknown panels at the end", () => {
    expect(arrange(items, { order: ["c", "gone", "a"], hidden: [], wide: {} }).map((i) => i.id)).toEqual([
      "c",
      "a",
      "b",
    ]);
  });
  it("hides a panel and brings it back", async () => {
    render(<Board id="test" items={items} />);
    await userEvent.click(screen.getByRole("button", { name: "Arrange panels" }));
    await userEvent.click(screen.getByRole("button", { name: "Hide B" }));
    expect(screen.queryByText("panel b")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show B" }));
    expect(screen.getByText("panel b")).toBeTruthy();
  });
});

describe("command palette", () => {
  const commands = [
    ...SECTIONS.map((s) => ({ code: s.code, label: s.name, kind: "Section", to: s.path })),
    { code: "EURUSD", label: "US dollar per euro", kind: "Dataset, 1d", to: "/market/1" },
    { code: "#3", label: "Backtesting notes", kind: "Backtest", to: "/experiments/3" },
  ];
  it("puts an exact code first", () => {
    expect(rankCommands(commands, "bt")[0]!.to).toBe("/backtesting");
    expect(rankCommands(commands, "eurusd")[0]!.to).toBe("/market/1");
  });
  it("finds by words in any order and nothing for unknown text", () => {
    expect(rankCommands(commands, "euro dataset")[0]!.to).toBe("/market/1");
    expect(rankCommands(commands, "zzz")).toEqual([]);
  });
});

describe("rule builder", () => {
  it("adds an exit together with a short entry, as the server requires", async () => {
    let last: Rules = RULES_TEMPLATE;
    function Host() {
      const [rules, setRules] = useState(RULES_TEMPLATE);
      return (
        <RuleBuilder
          rules={rules}
          catalogue={[]}
          onChange={(r) => {
            last = r;
            setRules(r);
          }}
        />
      );
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Host />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await userEvent.click(screen.getByLabelText("Short positions"));
    expect(last.entry_short).not.toBeNull();
    expect(last.exit_short).not.toBeNull();
    await userEvent.click(screen.getByLabelText("Long positions"));
    expect(last.entry_long).toBeNull();
    expect(last.exit_long).toBeNull();
  });
});
