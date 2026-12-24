import { modelLabel } from "../features/results-other";
import { useDatasets, useReference } from "../lib/api";
import { useRunner } from "../lib/run";
import { newConfig, persistent } from "../lib/store";
import type { Costs } from "../lib/types";
import { Check, Group, NumberField, SelectField } from "../ui/controls";
import { Empty } from "../ui/feedback";
import { CostFields, DatasetSelect, Period } from "../ui/forms";
import { Workbench } from "../ui/Workbench";

interface Draft {
  dataset: number;
  start: string | null;
  end: string | null;
  task: string;
  horizon: number;
  features: string[];
  models: string[];
  select_k: number | null;
  folds: number;
  window: string;
  embargo: number;
  test_fraction: number;
  seed: number;
  trade: boolean;
  allow_short: boolean;
  costs: Costs;
}
const store = persistent<Draft>("ml", {
  dataset: 0,
  start: null,
  end: null,
  task: "classification",
  horizon: 5,
  features: [
    "ret_1",
    "ret_5",
    "ret_21",
    "ret_63",
    "vol_21",
    "vol_ratio",
    "rsi_14",
    "dist_sma_50",
    "dist_sma_200",
    "range_pos_63",
  ],
  models: ["linear", "random_forest", "gradient_boosting"],
  select_k: null,
  folds: 5,
  window: "expanding",
  embargo: 0,
  test_fraction: 0.2,
  seed: 7,
  trade: true,
  allow_short: false,
  costs: newConfig().costs,
});
const TASKS = [
  { value: "classification", label: "Will the price rise?" },
  { value: "regression", label: "How large will the return be?" },
  { value: "volatility", label: "How large will volatility be?" },
];

export default function MachineLearning() {
  const [config, setConfig] = store.use();
  const patch = (p: Partial<Draft>) => setConfig({ ...config, ...p });
  const { data: datasets = [] } = useDatasets();
  const { data: reference } = useReference();
  const runner = useRunner("ml");
  const data = datasets.find((d) => d.version_id === config.dataset);
  const available = (reference?.features ?? []).filter(
    (f) => !(f.needs_volume && !data?.has_volume) && !(f.needs_range && data?.close_only),
  );
  const features = config.features.filter((f) => available.some((a) => a.id === f));
  const body = {
    ...config,
    features,
    select_k: config.select_k === null ? null : Math.min(config.select_k, features.length),
  };
  const toggle = (list: string[], id: string, on: boolean) =>
    on ? [...list, id] : list.filter((x) => x !== id);
  return (
    <Workbench
      title="ML Research"
      runner={runner}
      kind="ml"
      config={body}
      runLabel="Train and compare"
      blocked={
        !data
          ? "Choose a dataset to start."
          : !features.length
            ? "Choose at least one variable."
            : !config.models.length
              ? "Choose at least one model."
              : undefined
      }
      datasetIds={data ? [data.version_id] : []}
      saveName={`${TASKS.find((t) => t.value === config.task)!.label} ${data?.symbol ?? ""}`}
      form={
        <div className="form">
          <DatasetSelect value={config.dataset || null} onChange={(dataset) => patch({ dataset })} />
          <SelectField
            name="Question"
            value={config.task}
            options={TASKS}
            onChange={(task) => patch({ task })}
          />
          <div className="pair">
            <NumberField
              name="Horizon"
              unit="bars"
              min={1}
              max={63}
              step={1}
              value={config.horizon}
              onChange={(v) => v !== null && patch({ horizon: v })}
            />
            <NumberField
              name="Final test"
              unit="%"
              scale={100}
              min={10}
              max={40}
              value={config.test_fraction}
              onChange={(v) => v !== null && patch({ test_fraction: v })}
            />
          </div>
          <Period start={config.start} end={config.end} onChange={patch} />
          <Group title={`Variables (${features.length} of ${available.length})`} open>
            {available.map((f) => (
              <Check
                key={f.id}
                checked={features.includes(f.id)}
                onChange={(on) => patch({ features: toggle(config.features, f.id, on) })}
              >
                <code>{f.id}</code> <span className="muted">{f.description}</span>
              </Check>
            ))}
          </Group>
          <Group title="Models">
            {["linear", "random_forest", "gradient_boosting"].map((m) => (
              <Check
                key={m}
                checked={config.models.includes(m)}
                onChange={(on) => patch({ models: toggle(config.models, m, on) })}
              >
                {modelLabel(m)}
              </Check>
            ))}
            <NumberField
              name="Keep only the best variables"
              optional
              min={1}
              max={features.length || 1}
              step={1}
              hint="Chosen again inside each training window."
              value={config.select_k}
              onChange={(v) => patch({ select_k: v })}
            />
          </Group>
          <Group title="Validation">
            <div className="pair">
              <NumberField
                name="Windows"
                min={2}
                max={12}
                step={1}
                value={config.folds}
                onChange={(v) => v !== null && patch({ folds: v })}
              />
              <SelectField
                name="Training window"
                value={config.window}
                options={[
                  { value: "expanding", label: "Grows" },
                  { value: "rolling", label: "Moves" },
                ]}
                onChange={(window) => patch({ window })}
              />
              <NumberField
                name="Extra gap"
                unit="bars"
                min={0}
                max={100}
                step={1}
                value={config.embargo}
                onChange={(v) => v !== null && patch({ embargo: v })}
              />
              <NumberField
                name="Seed"
                min={0}
                step={1}
                value={config.seed}
                onChange={(v) => v !== null && patch({ seed: v })}
              />
            </div>
          </Group>
          {config.task !== "volatility" ? (
            <Group title="Trading the predictions">
              <Check checked={config.trade} onChange={(trade) => patch({ trade })}>
                Also trade them in the test period
              </Check>
              <Check checked={config.allow_short} onChange={(allow_short) => patch({ allow_short })}>
                Allow short positions
              </Check>
              <CostFields value={config.costs} onChange={(costs) => patch({ costs })} />
            </Group>
          ) : null}
        </div>
      }
      empty={
        <Empty title="Can anything be predicted?">
          <p>
            Trains several models on past windows, chooses one in validation and evaluates it once on the
            final period, against forecasts that need no learning.
          </p>
        </Empty>
      }
    />
  );
}
