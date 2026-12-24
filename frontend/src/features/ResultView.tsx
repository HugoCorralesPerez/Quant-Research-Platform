import type {
  BacktestResult,
  HoldoutResult,
  MLResult,
  MonteCarloResult,
  PortfolioSimulation,
  RiskResult,
  RobustResult,
  SweepResult,
  WalkResult,
} from "../lib/types";
import { Callout } from "../ui/feedback";
import { BacktestView, HoldoutView, RobustnessView, SweepView, WalkForwardView } from "./results";
import { MLView, MonteCarloView, PortfolioView, RiskView } from "./results-other";

/** The same view shows a result just computed and one loaded from a saved experiment. */
export function ResultView({
  kind,
  result,
  config,
  synthetic,
}: {
  kind: string;
  result: unknown;
  config: Record<string, unknown>;
  synthetic: boolean;
}) {
  switch (kind) {
    case "backtest":
      return <BacktestView r={result as BacktestResult} synthetic={synthetic} />;
    case "sweep":
      return <SweepView r={result as SweepResult} synthetic={synthetic} />;
    case "holdout":
      return <HoldoutView r={result as HoldoutResult} synthetic={synthetic} />;
    case "walk_forward":
      return <WalkForwardView r={result as WalkResult} synthetic={synthetic} />;
    case "robustness":
      return <RobustnessView r={result as RobustResult} synthetic={synthetic} />;
    case "portfolio":
      return <PortfolioView r={result as PortfolioSimulation} synthetic={synthetic} />;
    case "risk":
      return <RiskView r={result as RiskResult} synthetic={synthetic} />;
    case "monte_carlo":
      return (
        <MonteCarloView
          r={result as MonteCarloResult}
          synthetic={synthetic}
          capital={(config.simulation as { initial_capital?: number } | undefined)?.initial_capital}
        />
      );
    case "ml":
      return <MLView r={result as MLResult} synthetic={synthetic} />;
    default:
      return <Callout tone="bad">This version cannot show results of type “{kind}”.</Callout>;
  }
}
