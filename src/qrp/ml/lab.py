"""Machine learning experiments on one asset, with leakage controls built into the procedure.

1. The last part of the sample is set aside as a test set.
2. Models are compared on walk-forward validation folds that precede it.
3. Scaling and feature selection are fitted inside each training window.
4. The model with the best validation score is refitted and scored once on the test set.
5. Predictive skill and trading results are reported separately.
"""

from __future__ import annotations

import warnings
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy import stats
from sklearn.cluster import KMeans
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.feature_selection import SelectKBest, f_classif, f_regression
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    balanced_accuracy_score,
    brier_score_loss,
    log_loss,
    roc_auc_score,
    silhouette_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from qrp.backtest.config import BacktestConfig, Costs, Execution
from qrp.backtest.runner import load_market, result_payload, run_backtest
from qrp.core.errors import ConfigError
from qrp.core.types import Bars
from qrp.data.catalog import Catalog
from qrp.ml import features as ft
from qrp.ml.splits import Plan, make_plan

Task = Literal["regression", "classification", "volatility"]
ModelName = Literal["linear", "random_forest", "gradient_boosting"]
_EPS = 1e-12


class MLConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: int
    start: str | None = None
    end: str | None = None
    task: Task = "classification"
    horizon: int = Field(5, ge=1, le=63)
    features: list[str] = Field(
        default_factory=lambda: [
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
        min_length=1,
    )
    models: list[ModelName] = Field(
        default=["linear", "random_forest", "gradient_boosting"], min_length=1
    )
    select_k: int | None = Field(
        None, ge=1, description="Keep the k best features, chosen inside each training window"
    )
    folds: int = Field(5, ge=2, le=12)
    window: Literal["expanding", "rolling"] = "expanding"
    embargo: int = Field(0, ge=0, le=100)
    test_fraction: float = Field(0.2, ge=0.1, le=0.4)
    clusters: int = Field(3, ge=2, le=6)
    seed: int = 7
    trade: bool = Field(True, description="Also trade the predictions on the test period")
    allow_short: bool = False
    costs: Costs = Field(default_factory=Costs)
    allow_failed_quality: bool = False

    @model_validator(mode="after")
    def _k(self) -> MLConfig:
        if self.select_k is not None and self.select_k > len(self.features):
            raise ValueError("select_k exceeds the number of features")
        if len(set(self.features)) != len(self.features):
            raise ValueError("a feature is repeated")
        return self


# -- models ------------------------------------------------------------------------------------------


def build_model(name: str, task: Task, select_k: int | None, seed: int) -> Pipeline:
    """Scaler, selector and estimator in one pipeline, so that `fit` only sees training rows."""
    classification = task == "classification"
    estimator: Any
    if name == "linear":
        estimator = (
            LogisticRegression(alpha=10.0, max_iter=2000) if classification else Ridge(alpha=10.0)
        )
    elif name == "random_forest":
        cls = RandomForestClassifier if classification else RandomForestRegressor
        estimator = cls(
            n_estimators=200,
            max_depth=5,
            min_samples_leaf=50,
            max_features=0.5,
            n_jobs=4,
            random_state=seed,
        )
    else:
        boost = HistGradientBoostingClassifier if classification else HistGradientBoostingRegressor
        estimator = boost(
            max_iter=120,
            learning_rate=0.04,
            max_depth=3,
            min_samples_leaf=60,
            l2_regularization=1.0,
            early_stopping=False,
            random_state=seed,
        )
    steps: list[tuple[str, Any]] = [("scale", StandardScaler())]
    if select_k is not None:
        steps.append(
            ("select", SelectKBest(f_classif if classification else f_regression, k=select_k))
        )
    return Pipeline([*steps, ("model", estimator)])


def _predict(model: Pipeline, x: pd.DataFrame, task: Task) -> np.ndarray:
    return model.predict_proba(x)[:, 1] if task == "classification" else model.predict(x)


def baseline_predictions(
    task: Task, bars: Bars, y: pd.Series, train: np.ndarray, rows: np.ndarray, horizon: int
) -> dict[str, np.ndarray]:
    """Forecasts that need no learning beyond a training average. A model must beat these."""
    if task == "regression":
        return {
            "zero": np.zeros(len(rows)),
            "training_mean": np.full(len(rows), y.iloc[train].mean()),
        }
    if task == "classification":
        return {"training_frequency": np.full(len(rows), y.iloc[train].mean())}
    index = y.index[rows]
    persistence = ft.trailing_volatility(bars, max(horizon, 5)).loc[index]
    out = {"persistence": persistence, "ewma": ft.ewma_volatility(bars).loc[index]}
    predictions = {k: np.log(v.clip(lower=1e-4)).to_numpy() for k, v in out.items()}
    predictions["training_mean"] = np.full(len(rows), y.iloc[train].mean())
    return predictions


# -- scores ------------------------------------------------------------------------------------------

PRIMARY: dict[
    Task, tuple[str, bool]
] = {  # metric used to choose a model, and whether lower is better
    "regression": ("rmse", True),
    "classification": ("log_loss", True),
    "volatility": ("qlike", True),
}


def score(
    task: Task, y: np.ndarray, p: np.ndarray, reference: np.ndarray
) -> dict[str, float | None]:
    """`reference` is the training-mean forecast used by the out-of-sample R²."""
    if task == "classification":
        clipped = np.clip(p, 1e-6, 1 - 1e-6)
        label = (p > 0.5).astype(int)
        both = len(np.unique(y)) > 1
        varied = np.ptp(p) > _EPS
        return {
            "log_loss": float(log_loss(y, clipped, labels=[0, 1])),
            "brier": float(brier_score_loss(y, clipped)),
            "auc": float(roc_auc_score(y, p)) if both and varied else 0.5 if both else None,
            "accuracy": float(np.mean(label == y)),
            "balanced_accuracy": float(balanced_accuracy_score(y, label)) if both else None,
            "majority_share": float(max(y.mean(), 1 - y.mean())),
        }
    error = y - p
    out: dict[str, float | None] = {
        "rmse": float(np.sqrt(np.mean(error**2))),
        "mae": float(np.mean(np.abs(error))),
        "r2_oos": float(1 - np.sum(error**2) / np.sum((y - reference) ** 2)),
        "rank_ic": float(stats.spearmanr(p, y).statistic) if np.ptp(p) > _EPS else None,
    }
    if task == "volatility":
        ratio = np.exp(2 * (y - p))  # realised over forecast variance
        out["qlike"] = float(np.mean(ratio - np.log(ratio) - 1))
    else:
        out["direction_accuracy"] = float(np.mean((p > 0) == (y > 0)))
    return out


def _losses(task: Task, y: np.ndarray, p: np.ndarray) -> np.ndarray:
    if task == "classification":
        q = np.clip(p, 1e-6, 1 - 1e-6)
        return -(y * np.log(q) + (1 - y) * np.log(1 - q))
    if task == "volatility":
        ratio = np.exp(2 * (y - p))
        return ratio - np.log(ratio) - 1
    return (y - p) ** 2


def diebold_mariano(
    loss_a: np.ndarray, loss_b: np.ndarray, horizon: int
) -> dict[str, float | None]:
    """Test of equal accuracy. A negative statistic favours a.

    The variance uses Newey-West weights with `horizon` lags because overlapping labels make
    consecutive errors dependent; without them, the test would find skill far too often.
    """
    d = loss_a - loss_b
    n = len(d)
    centred = d - d.mean()
    variance = float(centred @ centred) / n
    for lag in range(1, min(horizon, n - 1) + 1):
        weight = 1 - lag / (horizon + 1)
        variance += 2 * weight * float(centred[lag:] @ centred[:-lag]) / n
    if variance <= 1e-20:
        return {"statistic": None, "p_value": None}
    statistic = float(d.mean() / np.sqrt(variance / n))
    return {"statistic": statistic, "p_value": float(2 * stats.t.sf(abs(statistic), df=n - 1))}


# -- experiment --------------------------------------------------------------------------------------


def make_dataset(bars: Bars, cfg: MLConfig) -> tuple[pd.DataFrame, pd.Series]:
    x = ft.build_features(bars, cfg.features)
    if cfg.task == "volatility":
        future = ft.forward_volatility(bars, cfg.horizon)
        y = np.log(future.where(future > 0))
    else:
        y = ft.forward_return(bars, cfg.horizon)
        if cfg.task == "classification":
            y = (y > 0).astype(float).where(y.notna())
    ok = x.notna().all(axis=1) & y.notna()
    return x.loc[ok], y.loc[ok]


def _walk_forward(
    bars: Bars, x: pd.DataFrame, y: pd.Series, plan: Plan, cfg: MLConfig
) -> tuple[dict[str, Any], dict[str, dict[str, int]]]:
    metric, _ = PRIMARY[cfg.task]
    per_model: dict[str, list[dict[str, Any]]] = {}
    chosen: dict[str, dict[str, int]] = {}
    for fold in plan.folds:
        target = y.iloc[fold.valid].to_numpy()
        reference = np.full(len(target), y.iloc[fold.train].mean())
        predictions = baseline_predictions(cfg.task, bars, y, fold.train, fold.valid, cfg.horizon)
        for name in cfg.models:
            model = build_model(name, cfg.task, cfg.select_k, cfg.seed).fit(
                x.iloc[fold.train], y.iloc[fold.train]
            )
            predictions[name] = _predict(model, x.iloc[fold.valid], cfg.task)
            if cfg.select_k is not None:
                counts = chosen.setdefault(name, dict.fromkeys(cfg.features, 0))
                for f, keep in zip(
                    cfg.features, model.named_steps["select"].get_support(), strict=True
                ):
                    counts[f] += int(keep)
        for key, p in predictions.items():
            per_model.setdefault(key, []).append(score(cfg.task, target, p, reference))
    out: dict[str, Any] = {}
    for label, rows in per_model.items():
        keys = rows[0].keys()
        summary: dict[str, Any] = {}
        for k in keys:
            values = [r[k] for r in rows if r[k] is not None]
            summary[k] = (
                {"mean": float(np.mean(values)), "std": float(np.std(values, ddof=1))}
                if len(values) > 1
                else None
            )
        out[label] = {
            "folds": [r[metric] for r in rows],
            "summary": summary,
            "baseline": label not in cfg.models,
        }
    return out, chosen


def _regimes(x: pd.DataFrame, bars: Bars, plan: Plan, cfg: MLConfig) -> dict[str, Any]:
    """K-means on volatility and trend, fitted before the test set and applied to all rows."""
    base = (
        pd.DataFrame(
            {
                "vol_21": ft.FEATURES["vol_21"].compute(bars),
                "ret_63": ft.FEATURES["ret_63"].compute(bars),
            }
        )
        .loc[x.index]
        .ffill()
    )
    base = base.fillna(0.0)
    scaler = StandardScaler().fit(base.iloc[plan.development])
    z = scaler.transform(base)
    model = KMeans(cfg.clusters, n_init=10, random_state=cfg.seed).fit(z[plan.development])
    order = np.argsort(scaler.inverse_transform(model.cluster_centers_)[:, 0])  # calm to turbulent
    label = np.argsort(order)[model.predict(z)]
    following = ft.forward_return(bars, 1).loc[x.index]
    ppy = bars.periods_per_year
    rows = []
    for k in range(cfg.clusters):
        item: dict[str, Any] = {
            "regime": k,
            "volatility_centre": float(
                scaler.inverse_transform(model.cluster_centers_)[order[k], 0]
            ),
            "trend_centre": float(scaler.inverse_transform(model.cluster_centers_)[order[k], 1]),
        }
        for part, idx in (("development", plan.development), ("test", plan.test)):
            r = following.iloc[idx][label[idx] == k].dropna()
            item[part] = {
                "bars": len(r),
                "next_return_annual": float(r.mean() * ppy) if len(r) else None,
                "next_volatility_annual": float(r.std() * np.sqrt(ppy)) if len(r) > 1 else None,
            }
        rows.append(item)
    sample = plan.development[:: max(1, len(plan.development) // 2000)]
    return {
        "regimes": rows,
        "silhouette": float(silhouette_score(z[sample], label[sample]))
        if len(np.unique(label[sample])) > 1
        else None,
        "time": [t.isoformat() for t in x.index],
        "labels": label.tolist(),
        "note": "Fitted on the development period only. Regimes describe conditions; they are not forecasts.",
    }


def run_ml(catalog: Catalog, cfg: MLConfig) -> dict[str, Any]:
    market = load_market(
        catalog,
        BacktestConfig(
            datasets=[cfg.dataset],
            start=cfg.start,
            end=cfg.end,
            execution=Execution.NEXT_CLOSE,
            allow_failed_quality=cfg.allow_failed_quality,
        ),
    )
    bars = market.bars[0].slice(cfg.start, cfg.end)
    x, y = make_dataset(bars, cfg)
    if len(x) < 400:
        raise ConfigError(f"only {len(x)} usable rows; machine learning needs a longer history")
    plan = make_plan(
        len(x),
        cfg.horizon,
        n_folds=cfg.folds,
        test_fraction=cfg.test_fraction,
        embargo=cfg.embargo,
        mode=cfg.window,
    )
    metric, lower = PRIMARY[cfg.task]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=UserWarning)
        validation, selection = _walk_forward(bars, x, y, plan, cfg)

        def ranking(name: str) -> float:
            value = validation[name]["summary"][metric]["mean"]
            return value if lower else -value

        selected = min(cfg.models, key=ranking)
        baselines = [n for n in validation if validation[n]["baseline"]]
        reference_name = min(baselines, key=ranking)

        target = y.iloc[plan.test].to_numpy()
        reference = np.full(len(target), y.iloc[plan.development].mean())
        predictions = baseline_predictions(
            cfg.task, bars, y, plan.development, plan.test, cfg.horizon
        )
        fitted: dict[str, Pipeline] = {}
        for name in cfg.models:
            fitted[name] = build_model(name, cfg.task, cfg.select_k, cfg.seed).fit(
                x.iloc[plan.development], y.iloc[plan.development]
            )
            predictions[name] = _predict(fitted[name], x.iloc[plan.test], cfg.task)
        importance = permutation_importance(
            fitted[selected],
            x.iloc[plan.test],
            y.iloc[plan.test],
            n_repeats=10,
            random_state=cfg.seed,
            n_jobs=4,
            scoring="neg_log_loss" if cfg.task == "classification" else "neg_mean_squared_error",
        )
    test_scores = {n: score(cfg.task, target, p, reference) for n, p in predictions.items()}
    dm = diebold_mariano(
        _losses(cfg.task, target, predictions[selected]),
        _losses(cfg.task, target, predictions[reference_name]),
        cfg.horizon,
    )
    statistic, p_value = dm["statistic"], dm["p_value"]
    verdict = "unclear"
    if statistic is not None and p_value is not None and p_value < 0.05:
        # A negative statistic means a smaller loss than the baseline.
        verdict = "better" if statistic < 0 else "worse"
    test_index = pd.DatetimeIndex(x.index[plan.test])
    result: dict[str, Any] = {
        "symbol": bars.symbol,
        "task": cfg.task,
        "horizon": cfg.horizon,
        "seed": cfg.seed,
        "rows": len(x),
        "primary_metric": metric,
        "plan": {
            "folds": [
                {
                    "train_start": x.index[f.train[0]].isoformat(),
                    "train_end": x.index[f.train[-1]].isoformat(),
                    "valid_start": x.index[f.valid[0]].isoformat(),
                    "valid_end": x.index[f.valid[-1]].isoformat(),
                    "train_rows": len(f.train),
                    "valid_rows": len(f.valid),
                }
                for f in plan.folds
            ],
            "test_start": test_index[0].isoformat(),
            "test_end": test_index[-1].isoformat(),
            "test_rows": len(plan.test),
            "purged_rows": cfg.horizon + cfg.embargo,
        },
        "validation": validation,
        "selected": selected,
        "reference": reference_name,
        "test": test_scores,
        "significance": {**dm, "beats_reference": verdict == "better", "verdict": verdict},
        "importance": sorted(
            (
                {"feature": f, "mean": float(m), "std": float(s)}
                for f, m, s in zip(
                    cfg.features,
                    importance.importances_mean,
                    importance.importances_std,
                    strict=True,
                )
            ),
            key=lambda d: -float(str(d["mean"])),
        ),
        "feature_selection": selection or None,
        "predictions": {
            "time": [t.isoformat() for t in test_index],
            "actual": np.round(target, 8).tolist(),
            "selected": np.round(predictions[selected], 8).tolist(),
            "reference": np.round(predictions[reference_name], 8).tolist(),
        },
        "regimes": _regimes(x, bars, plan, cfg),
        "trading": None,
        "warnings": list(market.warnings),
        "assumptions": [
            f"{selected.replace('_', ' ').capitalize()} was chosen on validation data. Only its test score is an unbiased estimate; the other test scores are shown for context.",
            f"{cfg.horizon + cfg.embargo} rows are dropped before each evaluation window because their labels overlap it.",
            "Accuracy is not profitability: it ignores the size of the moves, costs and risk.",
        ],
    }
    if cfg.trade and cfg.task != "volatility":
        result["trading"] = _trade_predictions(
            catalog, cfg, bars, market, test_index, predictions[selected]
        )
    return result


def _trade_predictions(
    catalog: Catalog,
    cfg: MLConfig,
    bars: Bars,
    market: Any,
    index: pd.DatetimeIndex,
    prediction: np.ndarray,
) -> dict[str, Any]:
    """Run the test-period forecasts through the backtesting engine, with costs."""
    middle = 0.5 if cfg.task == "classification" else 0.0
    signal = np.where(prediction > middle, 1.0, -1.0 if cfg.allow_short else 0.0)
    full = pd.Series(np.nan, index=market.bars[0].index)
    full.loc[index] = signal
    end = index[-1].isoformat()
    config = BacktestConfig(
        datasets=[cfg.dataset],
        start=index[0].isoformat(),
        end=end,
        costs=cfg.costs,
        execution=Execution.NEXT_CLOSE if bars.close_only else Execution.NEXT_OPEN,
        allow_failed_quality=cfg.allow_failed_quality,
    )
    keep = full.loc[full.index <= index[-1]].to_numpy()[:, None]
    payload = result_payload(run_backtest(catalog, config, market=market, targets=keep))
    payload["strategy"] = "Model signal"
    return payload
