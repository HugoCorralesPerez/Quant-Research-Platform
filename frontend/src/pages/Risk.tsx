import { useState } from "react";
import { useDatasets } from "../lib/api";
import { pct } from "../lib/format";
import { useRunner } from "../lib/run";
import { persistent, riskWeights } from "../lib/store";
import { Button, Group, NumberField } from "../ui/controls";
import { Empty } from "../ui/feedback";
import { DatasetChecklist, Period } from "../ui/forms";
import { Workbench } from "../ui/Workbench";

const LIMITS = [
  { id: "max_gross_exposure", name: "Gross exposure", start: 1 },
  { id: "max_position", name: "Largest position", start: 0.4 },
  { id: "max_concentration", name: "Concentration (HHI)", start: 0.35 },
  { id: "max_period_loss", name: "One-period VaR 95 %", start: 0.03 },
  { id: "max_drawdown", name: "Maximum drawdown", start: 0.25 },
  { id: "target_volatility", name: "Annual volatility", start: 0.12 },
];
const limitStore = persistent<Record<string, number | null>>(
  "risk-limits",
  Object.fromEntries(LIMITS.map((l) => [l.id, l.start])),
);

export default function Risk() {
  const [weights, setWeights] = riskWeights.use();
  const [limits, setLimits] = limitStore.use();
  const [shocks, setShocks] = useState<Record<string, number>>({});
  const [period, setPeriod] = useState<{ start: string | null; end: string | null }>({
    start: null,
    end: null,
  });
  const { data: datasets = [] } = useDatasets();
  const runner = useRunner("risk");
  const chosen = datasets.filter((d) => String(d.version_id) in weights);
  const ids = chosen.map((d) => d.version_id);
  const total = chosen.reduce((a, d) => a + Math.abs(weights[d.version_id]!), 0);
  const currencies = new Set(chosen.map((d) => d.currency));
  const body = {
    weights: Object.fromEntries(chosen.map((d) => [d.version_id, weights[d.version_id]!])),
    ...period,
    shocks: Object.fromEntries(chosen.map((d) => [d.version_id, shocks[d.version_id] ?? -0.1])),
    limits,
  };
  return (
    <Workbench
      title="Risk Center"
      runner={runner}
      kind="risk"
      config={body}
      runLabel="Measure risk"
      blocked={
        !chosen.length
          ? "Choose the assets of the portfolio."
          : currencies.size > 1
            ? `Choose datasets in one currency. These are in ${[...currencies].join(" and ")}.`
            : total === 0
              ? "Give a weight to at least one asset."
              : undefined
      }
      datasetIds={ids}
      saveName={`Risk of ${chosen.map((d) => d.symbol).join(", ")}`}
      form={
        <div className="form">
          <DatasetChecklist
            value={ids}
            onChange={(next) =>
              setWeights(
                Object.fromEntries(
                  next.map((id) => [id, weights[id] ?? Number((1 / next.length).toFixed(4))]),
                ),
              )
            }
          />
          {chosen.map((d) => (
            <div className="pair" key={d.version_id}>
              <NumberField
                name={`${d.symbol} weight`}
                unit="%"
                scale={100}
                value={weights[d.version_id]!}
                onChange={(v) => v !== null && setWeights({ ...weights, [d.version_id]: v })}
              />
              <NumberField
                name="Sudden move"
                unit="%"
                scale={100}
                min={-100}
                value={shocks[d.version_id] ?? -0.1}
                onChange={(v) => v !== null && setShocks({ ...shocks, [d.version_id]: v })}
              />
            </div>
          ))}
          {chosen.length ? (
            <div className="row">
              <span className="muted">Gross exposure {pct(total, 1)}</span>
              <Button
                variant="quiet"
                onClick={() => setWeights(Object.fromEntries(ids.map((id) => [id, 1 / ids.length])))}
              >
                Equal weights
              </Button>
            </div>
          ) : null}
          <Period start={period.start} end={period.end} onChange={setPeriod} />
          <Group title="Your limits" open>
            <div className="pair">
              {LIMITS.map((l) => (
                <NumberField
                  key={l.id}
                  name={l.name}
                  optional
                  unit="%"
                  scale={100}
                  min={0.01}
                  value={limits[l.id] ?? null}
                  onChange={(v) => setLimits({ ...limits, [l.id]: v })}
                />
              ))}
            </div>
          </Group>
        </div>
      }
      empty={
        <Empty title="Risk of a portfolio">
          <p>
            Measures volatility, losses and concentration of the weights you enter, finds where the risk comes
            from and compares it with your limits.
          </p>
        </Empty>
      }
    />
  );
}
