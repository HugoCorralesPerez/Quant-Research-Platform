export type Num = number | null;
export type Origin = "real" | "synthetic" | "user";

export interface Issue {
  code: string;
  severity: "info" | "warning" | "critical";
  message: string;
  count?: number;
}
export interface Quality {
  status: "pass" | "warn" | "fail";
  issues: Issue[];
  stats?: Record<string, unknown>;
  checks_run?: string[];
}
export interface Dataset {
  dataset_id: number;
  version_id: number;
  version: number;
  versions: number;
  symbol: string;
  name: string;
  source_id: string;
  source: string;
  source_url: string;
  license: string;
  attribution: string;
  asset_class: string;
  frequency: string;
  currency: string;
  timezone: string;
  price_basis: string;
  origin: Origin;
  close_only: boolean;
  has_volume: boolean;
  periods_per_year: number;
  transformation: string | null;
  limitations: string[];
  columns: string[];
  rows: number;
  start: string;
  end: string;
  content_hash: string;
  downloaded_at: string;
  quality: Quality;
  history?: { version_id: number; version: number; rows: number; end: string; content_hash: string }[];
}
export interface Source {
  id: string;
  name: string;
  url: string;
  license: string;
  attribution: string;
  redistributable: boolean;
  frequencies: string[];
  limitations: string[];
  symbols: string[];
  network_enabled: boolean;
}
export interface Param {
  name: string;
  default: number;
  minimum: number;
  maximum: number;
  integer: boolean;
  description: string;
}
export interface IndicatorInfo {
  id: string;
  name: string;
  category: string;
  formula: string;
  outputs: string[];
  params: Param[];
  overlay: boolean;
  needs_range: boolean;
  needs_volume: boolean;
  note: string;
}
export interface MetricInfo {
  id: string;
  label: string;
  group: string;
  unit: string;
  formula: string;
  better: "higher" | "lower" | "none";
  note: string;
}
export interface Reference {
  metrics: Record<string, MetricInfo>;
  indicators: IndicatorInfo[];
  features: { id: string; description: string; needs_volume: boolean; needs_range: boolean }[];
  simulation_methods: Record<string, Record<string, string>>;
  frequencies: string[];
  asset_classes: string[];
  price_bases: string[];
}
export interface LibraryStrategy {
  id: string;
  name: string;
  category: string;
  description: string;
  hypothesis: string;
  rules: string[];
  risks: string[];
  limitations: string[];
  params: Param[];
}

export interface Operand {
  ref?: string | null;
  value?: number | null;
  lag?: number;
}
export interface Condition {
  left: Operand;
  op: "gt" | "lt" | "crosses_above" | "crosses_below";
  right: Operand;
}
export interface RuleGroup {
  mode: "all" | "any";
  conditions: Condition[];
}
export interface Rules {
  indicators: { id: string; type: string; params: Record<string, number> }[];
  entry_long: RuleGroup | null;
  exit_long: RuleGroup | null;
  entry_short: RuleGroup | null;
  exit_short: RuleGroup | null;
}
export interface StrategyRef {
  kind: "library" | "rules" | "python";
  id: string;
  name?: string | null;
  params: Record<string, number>;
  rules?: Rules | null;
  code?: string | null;
}
export interface SavedStrategy {
  id: number;
  name: string;
  kind: StrategyRef["kind"];
  description: string;
  hypothesis: string;
  definition: StrategyRef;
  updated_at: string;
}

export interface Costs {
  commission_bps: number;
  commission_fixed: number;
  commission_min: number;
  slippage_bps: number;
  cash_rate: number;
  margin_rate: number;
  borrow_rate: number;
}
export interface BacktestConfig {
  datasets: number[];
  strategy: StrategyRef;
  start: string | null;
  end: string | null;
  frequency: string | null;
  use_adjusted: boolean;
  initial_capital: number;
  execution: "next_open" | "next_close" | "same_close";
  costs: Costs;
  sizing: {
    method: string;
    value: number;
    vol_window: number;
    max_leverage: number;
    integer_units: boolean;
    rebalance_every: number | null;
    rebalance_tolerance: number;
  };
  risk: {
    stop_loss: Num;
    take_profit: Num;
    trailing_stop: Num;
    max_holding_bars: Num;
    max_position_weight: Num;
    max_drawdown: Num;
    intrabar_policy: "pessimistic" | "optimistic";
  };
  benchmark: number | null;
  risk_free_rate: number;
  allow_same_close: boolean;
  allow_failed_quality: boolean;
  allow_mixed_basis: boolean;
}

export interface MetricValue {
  value: Num;
  status: "ok" | "low_confidence" | "undefined";
  note: string;
}
export type Metrics = Record<string, MetricValue>;
export interface Trade {
  symbol: string;
  direction: "long" | "short";
  entry_time: string;
  exit_time: string | null;
  quantity: number;
  entry_price: number;
  exit_price: Num;
  gross_pnl: Num;
  commission: number;
  slippage: number;
  net_pnl: Num;
  return: Num;
  bars_held: number;
  exit_reason: string;
  mfe: number;
  mae: number;
}
export interface Histogram {
  edges: number[];
  counts: number[];
}
export interface BacktestResult {
  symbols: string[];
  strategy: string;
  benchmark_label: string;
  start: string;
  end: string;
  bars: number;
  warnings: string[];
  metrics: Metrics;
  benchmark_metrics: Metrics;
  series: {
    time: string[];
    equity: Num[];
    benchmark: Num[];
    gross_equity: Num[];
    drawdown: Num[];
    benchmark_drawdown: Num[];
    exposure: Num[];
    rolling_sharpe: Num[];
    benchmark_rolling_sharpe: Num[];
  };
  prices: { symbol: string; close: Num[]; overlays: { name: string; values: Num[] }[] }[];
  rolling_window: number;
  returns_histogram: Histogram;
  calendar: {
    monthly: { year: number; month: number; value: number }[];
    annual: { year: number; value: number; partial: boolean }[];
  };
  drawdowns: { peak: string; trough: string; recovery: string | null; depth: number; bars: number }[];
  trades: Trade[];
  orders: {
    id: number;
    symbol: string;
    signal_time: string;
    fill_time: string | null;
    target_quantity: number;
    reason: string;
    status: string;
    note: string;
  }[];
  fills: {
    order_id: number;
    symbol: string;
    time: string;
    side: string;
    quantity: number;
    reference_price: number;
    price: number;
    commission: number;
    slippage: number;
    reason: string;
  }[];
  events: Record<string, unknown>[];
  quality: { symbol: string; status: string; issues: Issue[] }[];
}

export type SweepRow = { params: Record<string, number> } & Record<Objective, Num> & {
    max_drawdown: Num;
    trades: number;
    exposure: number;
    volatility: Num;
  };
export type Objective = "sharpe" | "cagr" | "calmar" | "total_return";
export interface Heat {
  x_name: string;
  y_name: string;
  x: number[];
  y: number[];
  values: Num[][];
}
export interface SweepResult {
  objective: Objective;
  start: string;
  end: string;
  rows: SweepRow[];
  invalid: { params: Record<string, number>; reason: string }[];
  best: SweepRow;
  benchmark: Record<string, Num>;
  heatmap: Heat | null;
  robustness: {
    combinations: number;
    median: number;
    iqr: number[];
    share_positive: number;
    share_above_benchmark: Num;
    best: number;
    neighbour_mean: Num;
    expected_best_by_luck: Num;
    deflated_sharpe: Num;
    pbo: { pbo: number; splits: number } | null;
  };
  warnings: string[];
  assumptions: string[];
}
export interface HoldoutResult {
  split: string;
  in_sample: SweepResult;
  selected_params: Record<string, number>;
  declared_params: Record<string, number>;
  declared_in_sample: Metrics;
  benchmark_in_sample: Metrics;
  out_of_sample: BacktestResult;
  declared_out_of_sample: BacktestResult;
  rank_persistence: {
    rank_correlation: Num;
    points: { params: Record<string, number>; in_sample: Num; out_of_sample: Num }[];
    heatmap: Heat | null;
  };
  assumptions: string[];
}
export interface WalkResult {
  objective: Objective;
  mode: string;
  folds: {
    train_start: string;
    test_start: string;
    test_end: string;
    params: Record<string, number>;
    in_sample: Record<string, Num>;
    out_of_sample: Record<string, Num>;
    median_out_of_sample: Num;
  }[];
  mean_in_sample: Num;
  mean_out_of_sample: Num;
  efficiency: Num;
  distinct_choices: number;
  most_common: { params: Record<string, number>; folds: number };
  result: BacktestResult;
  fixed_result: BacktestResult;
  assumptions: string[];
}
export interface RobustResult {
  base: Record<string, Num>;
  benchmark: Record<string, Num>;
  costs: ({ multiplier: number } & Record<string, Num>)[];
  delays: ({ bars: number } & Record<string, Num>)[];
  noise: { scale: number; draws: number; p5: number; median: number; p95: number } | null;
  periods: {
    start: string;
    end: string;
    return: Num;
    benchmark_return: Num;
    sharpe: Num;
    benchmark_sharpe: Num;
  }[];
  best_trades_removed: { removed: number; net_profit: number }[];
  sharpe_difference: {
    strategy: number;
    benchmark: number;
    difference: number;
    ci_low: number;
    ci_high: number;
    share_above_zero: number;
    draws: number;
  } | null;
  random_timing: {
    exposure: number;
    mean_holding: number;
    draws: number;
    strategy: number;
    median: number;
    p95: number;
    p_value: number;
    values: number[];
  } | null;
  warnings: string[];
}

export interface Allocation {
  weights: number[];
  expected_return: number;
  volatility: number;
  sharpe: Num;
  error?: string;
  sensitivity?: { mean: number[]; std: number[]; p5: number[]; p95: number[] } | null;
  [key: string]: unknown;
}
export interface PortfolioAnalysis {
  symbols: string[];
  observations: number;
  start: string;
  end: string;
  expected_returns: number[];
  expected_return_se: number[];
  volatility: number[];
  correlation: number[][];
  allocations: Record<string, Allocation>;
  frontier: { return: number; volatility: number; weights: number[] }[];
  warnings: string[];
  assumptions: string[];
}
export interface PortfolioSimulation {
  symbols: string[];
  time: string[];
  rebalances: number;
  execution: string;
  results: Record<
    string,
    { equity: number[]; drawdown: number[]; metrics: Metrics; weights: number[][]; error?: string }
  >;
  warnings: string[];
  assumptions: string[];
}
export interface RiskResult {
  symbols: string[];
  weights: number[];
  start: string;
  end: string;
  observations: number;
  volatility: number;
  max_drawdown: number;
  var: {
    level: number;
    historical_var: Num;
    historical_cvar: Num;
    normal_var: Num;
    normal_cvar: Num;
    cornish_fisher_var: Num;
    tail_observations: number;
    reliable: boolean;
  }[];
  var_backtest: {
    level: number;
    window: number;
    observations: number;
    expected: number;
    breaches: number;
    statistic: Num;
    p_value: Num;
  } | null;
  decomposition: {
    symbol: string;
    weight: number;
    standalone_volatility: number;
    marginal: number;
    contribution: number;
    share: number;
    component_var: number;
  }[];
  correlation: number[][];
  concentration: Record<string, number>;
  alerts: {
    id: string;
    label: string;
    value: number;
    limit: number;
    usage: number;
    status: "ok" | "warning" | "breach";
  }[];
  scenarios: {
    shock: { pnl: number; by_asset: number[]; shocks: number[] };
    worst_windows: { bars: number; loss: number; start: string; end: string; by_asset: number[] }[];
    stress: { name: string; volatility: number; var: number }[];
  };
  series: { time: string[]; returns: number[]; drawdown: number[]; rolling_volatility: Num[] };
  rolling_window: number;
  drawdowns: BacktestResult["drawdowns"];
  histogram: Histogram;
  warnings: string[];
  assumptions: string[];
}
export interface MonteCarloPath {
  method: string;
  scenario: string;
  error?: string;
  terminal: Record<string, number>;
  total_return: Record<string, number>;
  mean_return: number;
  max_drawdown: Record<string, number>;
  probability_of_loss: number;
  probability_of_loss_se: number;
  probability_of_drawdown: number;
  horizon_var_95: number;
  horizon_cvar_95: number;
  fan: Record<string, number[]>;
  sample_paths: number[][];
  terminal_histogram: Histogram;
  drawdown_histogram: Histogram;
}
export interface MonteCarloResult {
  steps: number[];
  horizon: number;
  paths: number;
  seed: number;
  history: number;
  history_mean_annual: number;
  history_volatility_annual: number;
  independent_windows: number;
  descriptions: Record<string, Record<string, string>>;
  results: MonteCarloPath[];
  assumptions: string[];
  warnings: string[];
}
export interface MLResult {
  symbol: string;
  task: "regression" | "classification" | "volatility";
  horizon: number;
  seed: number;
  rows: number;
  primary_metric: string;
  plan: {
    folds: {
      train_start: string;
      train_end: string;
      valid_start: string;
      valid_end: string;
      train_rows: number;
      valid_rows: number;
    }[];
    test_start: string;
    test_end: string;
    test_rows: number;
    purged_rows: number;
  };
  validation: Record<
    string,
    { folds: number[]; summary: Record<string, { mean: number; std: number } | null>; baseline: boolean }
  >;
  selected: string;
  reference: string;
  test: Record<string, Record<string, Num>>;
  significance: {
    statistic: Num;
    p_value: Num;
    beats_reference: boolean;
    verdict: "better" | "worse" | "unclear";
  };
  importance: { feature: string; mean: number; std: number }[];
  predictions: { time: string[]; actual: number[]; selected: number[]; reference: number[] };
  regimes: {
    regimes: {
      regime: number;
      volatility_centre: number;
      trend_centre: number;
      development: { bars: number; next_return_annual: Num; next_volatility_annual: Num };
      test: { bars: number; next_return_annual: Num; next_volatility_annual: Num };
    }[];
    silhouette: Num;
    note: string;
  };
  trading: BacktestResult | null;
  warnings: string[];
  assumptions: string[];
}

export interface ExperimentSummary {
  id: number;
  name: string;
  kind: string;
  kind_label: string;
  hypothesis: string;
  notes: string;
  tags: string[];
  metrics: Record<string, Num>;
  data: {
    version_id: number;
    symbol: string;
    source: string;
    origin: Origin;
    content_hash: string;
    frequency: string;
    start: string;
    end: string;
  }[];
  config_hash: string;
  result_hash: string;
  seed: number | null;
  code_version: { package: string; commit: string | null; dirty: boolean | null };
  environment: Record<string, string>;
  created_at: string;
  investigation_id: number | null;
  summary: Record<string, unknown> & {
    strategy?: string;
    params?: Record<string, number>;
    start?: string | null;
    end?: string | null;
  };
}
export interface Experiment extends ExperimentSummary {
  config: Record<string, unknown>;
  result: unknown;
}
export interface Comparison {
  experiments: Pick<ExperimentSummary, "id" | "name" | "kind" | "kind_label" | "created_at" | "summary">[];
  metrics: Record<string, Num[]>;
  comparable: boolean;
  issues: { field: string; severity: "blocking" | "caution"; message: string; values: string[] }[];
  equity: Record<string, { time: string[]; value: Num[] }>;
}
export interface Reproduction {
  identical: boolean;
  stored_hash: string;
  new_hash: string;
  differences: { metric: string; stored: Num; now: Num }[];
  same_commit: boolean;
  environment_changes: Record<string, [string, string]>;
}
export interface NotebookOutput {
  type: "table" | "chart" | "text";
  title: string;
  columns?: string[];
  rows?: (string | Num)[][];
  total_rows?: number;
  text?: string;
  x?: (string | number)[];
  time?: boolean;
  series?: { name: string; values: Num[] }[];
}
export interface InvestigationSummary {
  id: number;
  title: string;
  status: string;
  hypothesis: string;
  dataset_version_ids: number[];
  updated_at: string;
}
export interface Investigation extends InvestigationSummary {
  sections: Record<string, string>;
  cells: { code: string }[];
  last_run: {
    ok: boolean;
    cells: { status: string; stdout: string; outputs: NotebookOutput[]; error?: string }[];
    run_at: string;
    seed: number;
    inputs_hash: string;
    outputs_hash: string;
  } | null;
  experiments: ExperimentSummary[];
  isolation: Record<string, unknown>;
}
export interface Report {
  id: number;
  title: string;
  summary: string;
  investigation_id: number | null;
  experiment_ids: number[];
  files: Record<string, number>;
  created_at: string;
}
export interface StudyResult {
  investigation_id: number;
  experiment_ids: number[];
  report_id: number;
  verdict: "supported" | "not supported";
  criteria: { id: string; label: string; met: boolean; detail: string }[];
  results: string;
  conclusion: string;
}
export interface Overview {
  datasets: {
    total: number;
    bars: number;
    by_origin: Record<string, number>;
    by_quality: Record<string, number>;
    latest: string | null;
  };
  experiments: { total: number; by_kind: Record<string, number>; recent: ExperimentSummary[] };
  strategies: number;
  investigations: InvestigationSummary[];
  reports: Report[];
}
export interface SystemInfo {
  status: string;
  code: { package: string; commit: string | null; dirty: boolean | null };
  environment: Record<string, string>;
  isolation: Record<string, unknown>;
  network_enabled: boolean;
  data_dir: string;
  store_bytes: number;
  database_bytes: number;
  max_upload_mb: number;
  sandbox_timeout_s: number;
}
export interface PriceChart {
  symbol: string;
  currency: string;
  frequency: string;
  origin: Origin;
  close_only: boolean;
  merged_bars: number;
  bars: number;
  time: string[];
  open: Num[];
  high: Num[];
  low: Num[];
  close: Num[];
  volume: Num[];
  indicators: {
    id: string;
    name: string;
    params: Record<string, number>;
    overlay: boolean;
    outputs: { name: string; values: Num[] }[];
  }[];
  quality: Quality;
}
export interface SignalPreview {
  symbol: string;
  currency: string;
  origin: Origin;
  warmup: number;
  time: string[];
  close: Num[];
  target: number[];
  overlays: { name: string; values: Num[] }[];
  changes: { time: string; target: number }[];
  exposure: number;
}

export interface ImportPreview {
  mapping: Record<string, string>;
  rows: number;
  usable_rows: number;
  start: string;
  end: string;
  close_only: boolean;
  has_volume: boolean;
  bad_timestamps: number;
  bad_numbers: Record<string, number>;
  currencies: string[];
  repairs: Record<string, number | boolean>;
  median_gap_hours: Num;
  columns: string[];
  sample: (string | Num)[][];
}
export interface StudyConfig {
  title: string;
  objective: string;
  hypothesis: string;
  variables: string;
  limitations: string;
  backtest: BacktestConfig;
  grid: Record<string, number[]>;
  metric: Objective;
  split: string;
  train_bars: number;
  test_bars: number;
  stress_multiple: number;
  seed: number;
  tags: string[];
}
