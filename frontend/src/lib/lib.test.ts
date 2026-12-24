import { describe, expect, it } from "vitest";
import { chartTable } from "../charts/spec";
import { buildOption, escapeHtml } from "../charts/options";
import { indexed } from "../pages/Experiments";
import { defaultSplit } from "../pages/Backtesting";
import { priceChartSpec, yearsBefore } from "../pages/Market";
import { monthlySpec, tradeHistogram } from "../features/results";
import { byUnit, num, parseList, pct, toCsv } from "./format";
import { newConfig } from "./store";
import { around, buildGrid, ruleReferences, RULES_TEMPLATE, tunables, withDatasets } from "./strategy";
import type { Dataset, PriceChart, Rules, Trade } from "./types";

describe("number formats", () => {
  it("shows missing values as a dash and never as zero", () => {
    expect(num(null)).toBe("—");
    expect(pct(undefined)).toBe("—");
    expect(num(Number.NaN)).toBe("—");
    expect(num(0)).toBe("0.00");
  });
  it("uses a real minus sign and scales percentages", () => {
    expect(pct(-0.1234)).toBe("−12.34\u00a0%");
    expect(num(1234.5)).toBe("1,234.50");
    expect(byUnit(1.0834, "price")).toBe("1.0834");
    expect(byUnit(75.5, "price")).toBe("75.50");
  });
});

describe("parameter grids", () => {
  it("reads lists and ranges without floating-point noise", () => {
    expect(parseList("30, 10 20, 10")).toEqual([10, 20, 30]);
    expect(parseList("0.1:0.3:0.1")).toEqual([0.1, 0.2, 0.3]);
    expect(parseList("50:200:50")).toEqual([50, 100, 150, 200]);
  });
  it("rejects text, inverted ranges and huge ranges", () => {
    expect(() => parseList("a")).toThrow();
    expect(() => parseList("10:5:1")).toThrow();
    expect(() => parseList("1:5:0")).toThrow();
    expect(() => parseList("1:1000000:1")).toThrow();
  });
  it("counts combinations and reports each error next to its parameter", () => {
    const g = buildGrid({ fast: "10, 20", slow: "50:200:50", other: "5", bad: "x", gone: "1,2" }, [
      "fast",
      "slow",
      "other",
      "bad",
    ]);
    expect(g.combinations).toBe(8);
    expect(Object.keys(g.errors)).toEqual(["other", "bad"]);
    expect(g.grid).not.toHaveProperty("gone");
  });
  it("suggests values inside the limits of the parameter", () => {
    expect(around({ name: "n", value: 14, minimum: 2, maximum: 18, integer: true })).toBe("7, 11, 14, 18");
  });
});

describe("strategies", () => {
  const catalogue = [
    {
      id: "sma",
      outputs: ["sma"],
      params: [{ name: "n", default: 20, minimum: 2, maximum: 500, integer: true, description: "" }],
    },
    {
      id: "rsi",
      outputs: ["rsi"],
      params: [{ name: "n", default: 14, minimum: 2, maximum: 200, integer: true, description: "" }],
    },
    { id: "macd", outputs: ["macd", "signal"], params: [] },
  ] as never;
  it("offers every output of an indicator that has several", () => {
    const rules: Rules = {
      ...RULES_TEMPLATE,
      indicators: [
        { id: "m", type: "macd", params: {} },
        { id: "t", type: "sma", params: { n: 9 } },
      ],
    };
    expect(ruleReferences(rules, catalogue).slice(5)).toEqual(["m.macd", "m.signal", "t"]);
  });
  it("names rule parameters the way the server expects", () => {
    const t = tunables(
      { kind: "rules", id: "x", params: { "trend.n": 50 }, rules: RULES_TEMPLATE },
      [],
      catalogue,
    );
    expect(t.map((x) => [x.name, x.value])).toEqual([
      ["trend.n", 50],
      ["strength.n", 14],
    ]);
  });
  it("never fills at an open that does not exist", () => {
    const d = (version_id: number, close_only: boolean) => ({ version_id, close_only }) as Dataset;
    const all = [d(1, true), d(2, false)];
    expect(withDatasets(newConfig(), [1], all).execution).toBe("next_close");
    expect(withDatasets(withDatasets(newConfig(), [1], all), [2], all).execution).toBe("next_open");
    expect(withDatasets(newConfig(), [1, 2], all).execution).toBe("next_close");
  });
});

describe("dates", () => {
  it("leaves the last 30 % for the test", () => {
    expect(defaultSplit("2000-01-01T00:00:00Z", "2010-01-01T00:00:00Z")).toBe("2007-01-01");
  });
  it("counts years back from the last bar", () => {
    expect(yearsBefore("2026-12-23T00:00:00+00:00", 5)).toBe("2021-12-23");
  });
});

describe("chart data", () => {
  const trade = (r: number | null) => ({ return: r }) as Trade;
  it("counts every trade once, including the largest", () => {
    const h = tradeHistogram([-0.1, 0, 0.05, 0.2, 0.2].map(trade))!;
    expect(h.counts.reduce((a, b) => a + b, 0)).toBe(5);
    expect(h.edges).toHaveLength(h.counts.length + 1);
    expect(h.counts.at(-1)).toBe(2);
    expect(tradeHistogram([trade(0.1), trade(null)])).toBeNull();
  });
  it("places monthly returns in their month and leaves the others empty", () => {
    const s = monthlySpec({
      calendar: {
        monthly: [{ year: 2020, month: 3, value: -0.05 }],
        annual: [{ year: 2020, value: -0.05, partial: true }],
      },
    });
    if (s.kind !== "heatmap") throw new Error("wrong kind");
    expect(s.cells[0]!.map((v, i) => [i, v]).filter(([, v]) => v !== null)).toEqual([
      [2, -0.05],
      [12, -0.05],
    ]);
  });
  it("starts compared curves at 100 on their first value", () => {
    expect(indexed([null, 50, 75])).toEqual([null, 100, 150]);
  });
  it("draws candles only when there are opens, and volume only when it exists", () => {
    const base = {
      symbol: "X",
      time: ["a"],
      open: [1],
      high: [1],
      low: [1],
      close: [1],
      volume: [null],
      indicators: [],
    };
    const c = priceChartSpec({ ...base, close_only: true } as unknown as PriceChart, false);
    expect(c).toMatchObject({ candles: false, volume: null });
    expect(
      priceChartSpec({ ...base, close_only: false, volume: [5] } as unknown as PriceChart, false),
    ).toMatchObject({ candles: true, volume: [5] });
  });
  it("gives the numbers behind each chart", () => {
    const t = chartTable({
      kind: "line",
      time: true,
      x: ["a", "b"],
      series: [{ name: "s", values: [1, null], role: "strategy" }],
    });
    expect(t).toEqual({
      columns: ["Time", "s"],
      rows: [
        ["a", 1],
        ["b", null],
      ],
    });
    expect(chartTable({ kind: "histogram", edges: [0, 1, 2], counts: [3, 4] }).rows).toEqual([
      [0, 1, 3],
      [1, 2, 4],
    ]);
  });
  it("uses one value axis, and a legend only for two or more series", () => {
    const line = (n: number) =>
      buildOption({
        kind: "line",
        time: true,
        x: ["2020-01-01"],
        series: Array.from({ length: n }, (_, i) => ({
          name: `${i}`,
          values: [1],
          role: "strategy" as const,
        })),
      });
    expect(Array.isArray(line(2).yAxis)).toBe(false);
    expect(line(1).legend).toBeUndefined();
    expect(line(2).legend).toBeDefined();
  });
});

describe("safety", () => {
  it("escapes names shown in tooltips", () => {
    expect(escapeHtml('<img src=x onerror="a">')).not.toMatch(/[<>"]/);
  });
  it("does not write spreadsheet formulas in CSV files", () => {
    expect(toCsv(["a"], [["=1+1"], ["x,y"], [-3]])).toBe('a\n\'=1+1\n"x,y"\n-3');
  });
});
