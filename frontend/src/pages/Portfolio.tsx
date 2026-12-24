import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { AllocationView, methodLabel } from "../features/results-other";
import { api, useDatasets } from "../lib/api";
import { useRunner } from "../lib/run";
import { defaults, persistent, shared } from "../lib/store";
import type { Costs, PortfolioAnalysis } from "../lib/types";
import { Button, Check, Group, NumberField, SelectField, Tabs } from "../ui/controls";
import { Empty, ErrorBox } from "../ui/feedback";
import { CostFields, DatasetChecklist, Period } from "../ui/forms";
import { Workbench } from "../ui/Workbench";

const METHODS = ["equal_weight", "min_variance", "max_sharpe", "risk_parity", "mean_variance"];
interface Draft {
  datasets: number[];
  start: string | null;
  end: string | null;
  methods: string[];
  min_weight: number;
  max_weight: number;
  mean_method: string;
  cov_method: string;
  risk_free_rate: number;
  risk_aversion: number;
  lookback: number;
  schedule: string;
  initial_capital: number;
  costs: Costs;
  allow_mixed_basis: boolean;
}
const d = defaults.get();
const portfolio = persistent<Draft>("portfolio", {
  datasets: [],
  start: null,
  end: null,
  methods: METHODS,
  min_weight: 0,
  max_weight: 1,
  mean_method: "historical",
  cov_method: "ledoit_wolf",
  risk_free_rate: d.risk_free_rate,
  risk_aversion: 5,
  lookback: 252,
  schedule: "monthly",
  initial_capital: d.initial_capital,
  costs: {
    commission_bps: d.commission_bps,
    commission_fixed: 0,
    commission_min: 0,
    slippage_bps: d.slippage_bps,
    cash_rate: 0,
    margin_rate: 0,
    borrow_rate: 0,
  },
  allow_mixed_basis: false,
});
const analysis = shared<{ submitted: string; result: PortfolioAnalysis } | null>(null);
const pick = (...values: string[]) => values.map((value) => ({ value, label: LABEL[value] ?? value }));
const LABEL: Record<string, string> = {
  historical: "Historical average",
  bayes_stein: "Bayes-Stein, shrunk to a common mean",
  equal: "The same for every asset",
  sample: "Sample covariance",
  ledoit_wolf: "Ledoit-Wolf shrinkage",
  ewma: "Exponentially weighted",
  weekly: "Every week",
  monthly: "Every month",
  quarterly: "Every quarter",
  yearly: "Every year",
};

export default function Portfolio() {
  const [config, setConfig] = portfolio.use();
  const [mode, setMode] = useState<"weights" | "simulation">("weights");
  const [saved, setSaved] = analysis.use();
  const { data: datasets = [] } = useDatasets();
  const runner = useRunner("portfolio");
  const patch = (p: Partial<Draft>) => setConfig({ ...config, ...p });
  const chosen = datasets.filter((x) => config.datasets.includes(x.version_id));
  const currencies = new Set(chosen.map((x) => x.currency));
  const body = { ...config, datasets: chosen.map((x) => x.version_id) };
  const submitted = JSON.stringify(body);
  const analyse = useMutation({
    mutationFn: async () => ({
      submitted,
      result: await api.post<PortfolioAnalysis>("/portfolio/analyse", body),
    }),
    onSuccess: setSaved,
  });
  const blocked =
    chosen.length < 2
      ? "Choose at least two datasets."
      : currencies.size > 1
        ? `Choose datasets in one currency. These are in ${[...currencies].join(" and ")}.`
        : !config.methods.length
          ? "Choose at least one method."
          : undefined;
  const synthetic = chosen.some((x) => x.origin === "synthetic");
  const form = (
    <div className="form">
      <DatasetChecklist value={config.datasets} onChange={(ids) => patch({ datasets: ids })} />
      <Period start={config.start} end={config.end} onChange={patch} />
      <div className="pair">
        <NumberField
          name="Minimum weight"
          unit="%"
          scale={100}
          min={-100}
          max={100}
          value={config.min_weight}
          onChange={(v) => v !== null && patch({ min_weight: v })}
        />
        <NumberField
          name="Maximum weight"
          unit="%"
          scale={100}
          min={1}
          max={100}
          value={config.max_weight}
          onChange={(v) => v !== null && patch({ max_weight: v })}
        />
      </div>
      <Group title="Methods">
        {METHODS.map((m) => (
          <Check
            key={m}
            checked={config.methods.includes(m)}
            onChange={(on) =>
              patch({ methods: METHODS.filter((x) => (x === m ? on : config.methods.includes(x))) })
            }
          >
            {methodLabel(m)}
          </Check>
        ))}
      </Group>
      <Group title="Estimates">
        <SelectField
          name="Expected returns"
          value={config.mean_method}
          options={pick("historical", "bayes_stein", "equal")}
          onChange={(v) => patch({ mean_method: v })}
        />
        <SelectField
          name="Covariance"
          value={config.cov_method}
          options={pick("ledoit_wolf", "sample", "ewma")}
          onChange={(v) => patch({ cov_method: v })}
        />
        <div className="pair">
          <NumberField
            name="Risk-free rate"
            unit="%"
            scale={100}
            value={config.risk_free_rate}
            onChange={(v) => patch({ risk_free_rate: v ?? 0 })}
          />
          <NumberField
            name="Risk aversion"
            min={0.1}
            hint="Used by mean-variance."
            value={config.risk_aversion}
            onChange={(v) => v !== null && patch({ risk_aversion: v })}
          />
        </div>
      </Group>
      <Group title="Simulation" open={mode === "simulation"}>
        <div className="pair">
          <NumberField
            name="History used"
            unit="bars"
            min={20}
            step={1}
            value={config.lookback}
            onChange={(v) => v !== null && patch({ lookback: v })}
          />
          <SelectField
            name="Rebalance"
            value={config.schedule}
            options={pick("weekly", "monthly", "quarterly", "yearly")}
            onChange={(v) => patch({ schedule: v })}
          />
        </div>
        <NumberField
          name="Initial capital"
          min={1}
          value={config.initial_capital}
          onChange={(v) => v !== null && patch({ initial_capital: v })}
        />
        <CostFields value={config.costs} onChange={(costs) => patch({ costs })} />
      </Group>
      {new Set(chosen.map((x) => x.price_basis)).size > 1 ? (
        <Check
          checked={config.allow_mixed_basis}
          onChange={(allow_mixed_basis) => patch({ allow_mixed_basis })}
        >
          Combine adjusted and unadjusted prices
        </Check>
      ) : null}
      {mode === "weights" ? (
        <Button
          variant="primary"
          block
          disabled={!!blocked || analyse.isPending}
          onClick={() => analyse.mutate()}
        >
          {analyse.isPending ? "Calculating" : "Calculate weights"}
        </Button>
      ) : null}
    </div>
  );
  return (
    <Workbench
      title="Portfolio Lab"
      runner={runner}
      kind={mode === "simulation" ? "portfolio" : "weights"}
      config={body}
      runLabel="Simulate over time"
      blocked={blocked}
      hideRun={mode === "weights"}
      datasetIds={body.datasets}
      saveName={`Portfolio of ${chosen.map((x) => x.symbol).join(", ")}`}
      above={
        <div style={{ marginBottom: 12 }}>
          <Tabs
            label="Portfolio"
            value={mode}
            onChange={setMode}
            items={[
              { id: "weights", label: "Weights today" },
              { id: "simulation", label: "Simulation over time" },
            ]}
          />
        </div>
      }
      form={form}
      empty={
        mode === "simulation" ? (
          <Empty title="Simulation over time">
            <p>
              Recalculates the weights on each rebalancing date with earlier data only, pays the costs and
              compares every method. This is the honest test of an optimiser.
            </p>
          </Empty>
        ) : saved ? null : (
          <Empty title="Weights today">
            <p>
              Calculates the weights of each method from the chosen history and shows how much they depend on
              it.
            </p>
          </Empty>
        )
      }
    >
      {mode === "weights" ? (
        <>
          <ErrorBox error={analyse.error} />
          {saved ? (
            <div className={analyse.isPending || saved.submitted !== submitted ? "busy" : ""}>
              <AllocationView r={saved.result} synthetic={synthetic} />
            </div>
          ) : null}
        </>
      ) : null}
    </Workbench>
  );
}
