import { useState } from "react";
import { useDatasets, useLibrary } from "../lib/api";
import { useRunner } from "../lib/run";
import { draft } from "../lib/store";
import { strategyLabel } from "../lib/strategy";
import { Check, Group, NumberField } from "../ui/controls";
import { Empty } from "../ui/feedback";
import { BacktestFields } from "../ui/forms";
import { Workbench } from "../ui/Workbench";

const METHODS = [
  { id: "bootstrap", label: "Resample single returns" },
  { id: "block_bootstrap", label: "Resample blocks of returns" },
  { id: "parametric", label: "Draw from a fitted distribution" },
  { id: "historical", label: "Replay historical stretches" },
];

export default function MonteCarlo() {
  const [config, setConfig] = draft.use();
  const [methods, setMethods] = useState(METHODS.map((m) => m.id));
  const [sim, setSim] = useState({ horizon: 252, paths: 5000, block: 21, drawdown_threshold: 0.2, seed: 42 });
  const [scenario, setScenario] = useState({ on: false, drift_shift: -0.05, volatility_multiplier: 1.5 });
  const { data: datasets = [] } = useDatasets();
  const { data: library } = useLibrary();
  const runner = useRunner("monte-carlo");
  const data = datasets.find((d) => d.version_id === config.datasets[0]);
  const set = (key: keyof typeof sim) => (v: number | null) => v !== null && setSim({ ...sim, [key]: v });
  const body = {
    backtest: config,
    simulation: {
      methods,
      ...sim,
      initial_capital: config.initial_capital,
      scenarios: [
        { name: "Base", drift_shift: 0, volatility_multiplier: 1 },
        ...(scenario.on
          ? [
              {
                name: "Adverse",
                drift_shift: scenario.drift_shift,
                volatility_multiplier: scenario.volatility_multiplier,
              },
            ]
          : []),
      ],
    },
  };
  return (
    <Workbench
      title="Monte Carlo"
      runner={runner}
      kind="monte_carlo"
      config={body}
      runLabel="Simulate"
      blocked={
        !data ? "Choose a dataset to start." : !methods.length ? "Choose at least one method." : undefined
      }
      datasetIds={config.datasets}
      saveName={`${strategyLabel(config.strategy, library)} on ${data?.symbol ?? ""}, simulated futures`}
      form={
        <div className="form">
          <div className="pair">
            <NumberField
              name="Horizon"
              unit="bars"
              min={2}
              max={2520}
              step={1}
              value={sim.horizon}
              onChange={set("horizon")}
            />
            <NumberField
              name="Paths"
              min={100}
              max={100000}
              step={1}
              value={sim.paths}
              onChange={set("paths")}
            />
            <NumberField
              name="Block length"
              unit="bars"
              min={2}
              max={252}
              step={1}
              value={sim.block}
              onChange={set("block")}
            />
            <NumberField
              name="Drawdown limit"
              unit="%"
              scale={100}
              min={1}
              max={99}
              value={sim.drawdown_threshold}
              onChange={set("drawdown_threshold")}
            />
            <NumberField
              name="Seed"
              min={0}
              step={1}
              hint="The same seed repeats the same paths."
              value={sim.seed}
              onChange={set("seed")}
            />
          </div>
          <Group title="Methods" open>
            {METHODS.map((m) => (
              <Check
                key={m.id}
                checked={methods.includes(m.id)}
                onChange={(on) => setMethods(on ? [...methods, m.id] : methods.filter((x) => x !== m.id))}
              >
                {m.label}
              </Check>
            ))}
          </Group>
          <Group title="Adverse scenario">
            <Check checked={scenario.on} onChange={(on) => setScenario({ ...scenario, on })}>
              Also simulate an adverse scenario
            </Check>
            <div className="pair">
              <NumberField
                name="Annual return change"
                unit="%"
                scale={100}
                value={scenario.drift_shift}
                onChange={(v) => v !== null && setScenario({ ...scenario, drift_shift: v })}
              />
              <NumberField
                name="Volatility"
                unit="×"
                min={0.1}
                max={5}
                value={scenario.volatility_multiplier}
                onChange={(v) => v !== null && setScenario({ ...scenario, volatility_multiplier: v })}
              />
            </div>
          </Group>
          <Group title="Strategy that is simulated" open>
            <BacktestFields value={config} onChange={setConfig} />
          </Group>
        </div>
      }
      empty={
        <Empty title="Range of possible futures">
          <p>
            Takes the returns of a backtest, reorders or redraws them many times, and shows how different the
            account could have ended. The methods make different assumptions, so compare them.
          </p>
        </Empty>
      }
    />
  );
}
