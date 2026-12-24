import { useState } from "react";
import { useDatasets, useLibrary } from "../lib/api";
import { useRunner } from "../lib/run";
import { draft } from "../lib/store";
import { strategyLabel } from "../lib/strategy";
import type { Objective } from "../lib/types";
import { NumberField, SelectField, Tabs, TextField } from "../ui/controls";
import { Empty } from "../ui/feedback";
import { BacktestFields, GridFields, MAX_COMBINATIONS, OBJECTIVES, useGrid } from "../ui/forms";
import { Workbench } from "../ui/Workbench";

type Kind = "backtest" | "sweep" | "holdout" | "walk_forward" | "robustness";
const KINDS: { id: Kind; label: string; run: string; about: string }[] = [
  {
    id: "backtest",
    label: "Backtest",
    run: "Run backtest",
    about:
      "Trades the strategy bar by bar over the whole period, with costs, and compares it with buying and holding.",
  },
  {
    id: "sweep",
    label: "Sensitivity",
    run: "Run all combinations",
    about:
      "Repeats the backtest for every combination of parameters. It shows whether the result depends on one lucky choice.",
  },
  {
    id: "holdout",
    label: "Out-of-sample",
    run: "Run test",
    about:
      "Chooses the parameters before a date and evaluates them after it, on data that played no part in the choice.",
  },
  {
    id: "walk_forward",
    label: "Walk-forward",
    run: "Run windows",
    about: "Chooses the parameters again in each training window and trades the next stretch with them.",
  },
  {
    id: "robustness",
    label: "Robustness",
    run: "Run checks",
    about:
      "Repeats the backtest with higher costs, later orders and noisy prices, and compares it with random timing.",
  },
];

/** Date that leaves the last 30 % of the period for the test. */
export function defaultSplit(start: string, end: string): string {
  const a = Date.parse(start);
  return new Date(a + (Date.parse(end) - a) * 0.7).toISOString().slice(0, 10);
}

export default function Backtesting() {
  const [config, setConfig] = draft.use();
  const [kind, setKind] = useState<Kind>("backtest");
  const [objective, setObjective] = useState<Objective>("sharpe");
  const [split, setSplit] = useState("");
  const [windows, setWindows] = useState({ train_bars: 1280, test_bars: 256, mode: "rolling" });
  const { data: datasets = [] } = useDatasets();
  const { data: library } = useLibrary();
  const grid = useGrid(config.strategy);
  const runner = useRunner(`backtesting:${kind}`);
  const info = KINDS.find((k) => k.id === kind)!;
  const data = datasets.find((d) => d.version_id === config.datasets[0]);
  const cut = split || (data ? defaultSplit(config.start ?? data.start, config.end ?? data.end) : "");
  const searches = kind === "sweep" || kind === "holdout" || kind === "walk_forward";
  const body = {
    backtest: config,
    sweep: { backtest: config, grid: grid.grid, objective },
    holdout: { backtest: config, grid: grid.grid, objective, split: cut },
    walk_forward: { backtest: config, grid: grid.grid, objective, ...windows },
    robustness: { backtest: config },
  }[kind];
  const blocked = !data
    ? "Choose a dataset to start."
    : searches && !grid.combinations
      ? "Give at least two values to one parameter."
      : searches && grid.combinations > MAX_COMBINATIONS
        ? `Reduce the values to ${MAX_COMBINATIONS} combinations or fewer.`
        : undefined;
  return (
    <Workbench
      title="Backtesting"
      runner={runner}
      kind={kind}
      config={body}
      runLabel={info.run}
      blocked={blocked}
      datasetIds={config.datasets}
      saveName={`${strategyLabel(config.strategy, library)} on ${data?.symbol ?? ""}, ${info.label.toLowerCase()}`}
      above={
        <div style={{ marginBottom: 12 }}>
          <Tabs label="Type of test" value={kind} onChange={setKind} items={KINDS} />
        </div>
      }
      form={
        <div className="form">
          {kind === "holdout" ? (
            <TextField
              name="First out-of-sample date"
              type="date"
              value={cut}
              onChange={setSplit}
              hint="Decide it before looking at the results."
            />
          ) : null}
          {kind === "walk_forward" ? (
            <>
              <div className="pair">
                <NumberField
                  name="Training"
                  unit="bars"
                  min={60}
                  step={1}
                  value={windows.train_bars}
                  onChange={(v) => v !== null && setWindows({ ...windows, train_bars: v })}
                />
                <NumberField
                  name="Test"
                  unit="bars"
                  min={10}
                  step={1}
                  value={windows.test_bars}
                  onChange={(v) => v !== null && setWindows({ ...windows, test_bars: v })}
                />
              </div>
              <SelectField
                name="Training window"
                value={windows.mode}
                options={[
                  { value: "rolling", label: "Moves forward" },
                  { value: "anchored", label: "Always from the start" },
                ]}
                onChange={(mode) => setWindows({ ...windows, mode })}
              />
            </>
          ) : null}
          {searches ? (
            <>
              <GridFields grid={grid} />
              <SelectField
                name="Choose the best by"
                value={objective}
                options={OBJECTIVES}
                onChange={(v) => setObjective(v as Objective)}
              />
              <hr style={{ width: "100%", border: 0, borderTop: "1px solid var(--line)" }} />
            </>
          ) : null}
          <BacktestFields value={config} onChange={setConfig} />
        </div>
      }
      empty={
        <Empty title={info.label}>
          <p>{info.about}</p>
        </Empty>
      }
    />
  );
}
