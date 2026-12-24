"""Portfolio optimisers.

SciPy supplies the solver; the formulation, scaling and verification are here. Every constrained
solution is checked against the optimality conditions of its problem, so a solver that stops early
raises an error instead of returning a plausible-looking portfolio.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.optimize import linprog, minimize

from qrp.core.errors import ConfigError

Method = Literal["equal_weight", "min_variance", "max_sharpe", "risk_parity", "mean_variance"]


@dataclass(frozen=True)
class Bounds:
    """Weights add up to 1. Lower and upper limits apply to each asset."""

    lower: np.ndarray
    upper: np.ndarray

    @classmethod
    def uniform(cls, n: int, lower: float = 0.0, upper: float = 1.0) -> Bounds:
        return cls(np.full(n, lower), np.full(n, upper))

    def check(self) -> None:
        if (self.lower > self.upper).any():
            raise ConfigError("a lower limit is above its upper limit")
        if self.lower.sum() > 1 + 1e-9 or self.upper.sum() < 1 - 1e-9:
            raise ConfigError("the weight limits do not allow the weights to add up to 1")


def _kkt_residual(
    w: np.ndarray, gradient: np.ndarray, bounds: Bounds, extra: np.ndarray | None = None
) -> float:
    """Distance to the first-order conditions of min f(w) s.t. Σw = 1 (and optionally a'w = c).

    At a solution the gradient equals a combination of the constraint normals, except at a limit,
    where it may only push outwards.
    """
    tol = 1e-6
    free = (w > bounds.lower + tol) & (w < bounds.upper - tol)
    normals = np.ones((len(w), 1)) if extra is None else np.column_stack([np.ones(len(w)), extra])
    if free.sum() < normals.shape[1]:
        # Too few interior weights to pin the multipliers; look for any valid ones.
        rows, rhs = [], []
        for i in range(len(w)):
            if w[i] <= bounds.lower[i] + tol:
                rows.append(normals[i])
                rhs.append(gradient[i])
            elif w[i] >= bounds.upper[i] - tol:
                rows.append(-normals[i])
                rhs.append(-gradient[i])
            else:
                rows += [normals[i], -normals[i]]
                rhs += [gradient[i], -gradient[i]]
        k = normals.shape[1]
        a = np.column_stack([np.array(rows), -np.ones(len(rows))])
        cost = np.concatenate([np.zeros(k), [1.0]])
        res = linprog(cost, A_ub=a, b_ub=rhs, bounds=[(None, None)] * k + [(0, None)])
        return float(res.x[-1]) if res.success else float("inf")
    multipliers, *_ = np.linalg.lstsq(normals[free], gradient[free], rcond=None)
    slack = gradient - normals @ multipliers
    at_lower, at_upper = w <= bounds.lower + tol, w >= bounds.upper - tol
    violation = np.where(
        at_lower, np.maximum(-slack, 0), np.where(at_upper, np.maximum(slack, 0), np.abs(slack))
    )
    return float(violation.max())


def _quadratic(
    cov: np.ndarray,
    linear: np.ndarray,
    bounds: Bounds,
    target: tuple[np.ndarray, float] | None = None,
    start: np.ndarray | None = None,
) -> np.ndarray:
    """min ½ w'Σw − linear'w  s.t. Σw = 1, limits, and optionally a'w = c."""
    n = len(cov)
    scale = 1.0 / max(np.trace(cov) / n, 1e-16)  # bring the Hessian close to 1
    q, c = cov * scale, linear * scale
    constraints = [{"type": "eq", "fun": lambda w: w.sum() - 1.0, "jac": lambda w: np.ones(n)}]
    if target is not None:
        a, b = target
        size = max(np.abs(a).max(), 1e-12)
        constraints.append(
            {"type": "eq", "fun": lambda w: (a @ w - b) / size, "jac": lambda w: a / size}
        )
    x0 = np.clip(np.full(n, 1.0 / n) if start is None else start, bounds.lower, bounds.upper)
    best, residual = None, np.inf
    for guess in (
        x0,
        (bounds.lower + bounds.upper) / 2 / max(((bounds.lower + bounds.upper) / 2).sum(), 1e-9),
    ):
        res = minimize(
            lambda w: 0.5 * w @ q @ w - c @ w,
            guess,
            jac=lambda w: q @ w - c,
            bounds=list(zip(bounds.lower, bounds.upper, strict=True)),
            constraints=constraints,
            method="SLSQP",
            options={"maxiter": 1000, "ftol": 1e-15},
        )
        w = np.clip(res.x, bounds.lower, bounds.upper)
        feasible = abs(w.sum() - 1) < 1e-7 and (
            target is None or abs(target[0] @ w - target[1]) < 1e-7
        )
        error = (
            _kkt_residual(w, q @ w - c, bounds, target[0] if target else None)
            if feasible
            else np.inf
        )
        if error < residual:
            best, residual = w, error
        if residual < 1e-5:
            break
    if best is None or residual > 1e-3:
        raise ConfigError("the optimiser did not reach a verified solution with these limits")
    return best


def equal_weight(n: int, bounds: Bounds) -> np.ndarray:
    w = np.full(n, 1.0 / n)
    if (w < bounds.lower - 1e-12).any() or (w > bounds.upper + 1e-12).any():
        raise ConfigError("equal weights do not satisfy the limits")
    return w


def min_variance(cov: np.ndarray, bounds: Bounds) -> np.ndarray:
    return _quadratic(cov, np.zeros(len(cov)), bounds)


def mean_variance(
    mu: np.ndarray, cov: np.ndarray, risk_aversion: float, bounds: Bounds
) -> np.ndarray:
    """max μ'w − (λ/2)·w'Σw"""
    if risk_aversion <= 0:
        raise ConfigError("the risk aversion must be positive")
    return _quadratic(cov, mu / risk_aversion, bounds)


def max_sharpe(mu: np.ndarray, cov: np.ndarray, rf: float, bounds: Bounds) -> np.ndarray:
    """max (μ − r_f)'w / √(w'Σw).

    Solved along the efficient frontier: the ratio is unimodal in the target return, so a bounded
    scalar search over minimum-variance portfolios finds the tangency portfolio.
    """
    excess = mu - rf
    best_return = _extreme_return(excess, bounds, maximise=True)
    if best_return <= 0:
        raise ConfigError(
            "no allowed portfolio has an expected return above the risk-free rate, so the maximum Sharpe ratio is not defined"
        )
    start = min_variance(cov, bounds)
    lo, hi = max(float(excess @ start), 1e-12 * best_return), best_return
    cache: dict[float, np.ndarray] = {}

    def solve(target: float) -> np.ndarray:
        if target not in cache:
            cache[target] = _quadratic(cov, np.zeros(len(cov)), bounds, (excess, target), start)
        return cache[target]

    def ratio(target: float) -> float:
        w = solve(target)
        return float(excess @ w / np.sqrt(w @ cov @ w))

    if hi - lo < 1e-12:
        return start
    golden = (np.sqrt(5) - 1) / 2
    a, b = lo, hi * (1 - 1e-9)
    c, d = b - golden * (b - a), a + golden * (b - a)
    fc, fd = ratio(c), ratio(d)
    for _ in range(60):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - golden * (b - a)
            fc = ratio(c)
        else:
            a, c, fc = c, d, fd
            d = a + golden * (b - a)
            fd = ratio(d)
        if b - a < 1e-8 * max(hi, 1e-6):
            break
    candidates = [lo, (a + b) / 2, hi * (1 - 1e-9)]
    return solve(max(candidates, key=ratio))


def risk_parity(cov: np.ndarray, budget: np.ndarray | None = None) -> np.ndarray:
    """Long-only weights whose risk contributions match the budget (equal by default).

    Cyclical coordinate descent on ½w'Σw − Σ bᵢ ln wᵢ (Griveau-Billion, Richard and Roncalli, 2013),
    a strictly convex problem with a single solution. Weight limits do not apply to this method.
    """
    n = len(cov)
    b = np.full(n, 1.0 / n) if budget is None else np.asarray(budget, dtype=float) / np.sum(budget)
    if (b <= 0).any():
        raise ConfigError("risk budgets must be positive")
    w = 1.0 / np.sqrt(np.diag(cov))
    for _ in range(10_000):
        previous = w.copy()
        for i in range(n):
            c = cov[i] @ w - cov[i, i] * w[i]
            w[i] = (-c + np.sqrt(c * c + 4 * cov[i, i] * b[i])) / (2 * cov[i, i])
        if np.max(np.abs(w / previous - 1)) < 1e-12:
            break
    else:  # pragma: no cover
        raise ConfigError("risk parity did not converge")
    return w / w.sum()


def _extreme_return(mu: np.ndarray, bounds: Bounds, *, maximise: bool) -> float:
    sign = -1.0 if maximise else 1.0
    res = linprog(
        sign * mu,
        A_eq=np.ones((1, len(mu))),
        b_eq=[1.0],
        bounds=list(zip(bounds.lower, bounds.upper, strict=True)),
    )
    if not res.success:
        raise ConfigError("the weight limits are not feasible")
    return float(mu @ res.x)


def efficient_frontier(
    mu: np.ndarray, cov: np.ndarray, bounds: Bounds, points: int = 40
) -> list[np.ndarray]:
    """Minimum-variance weights from the global minimum up to the highest attainable return."""
    first = min_variance(cov, bounds)
    lo, hi = float(mu @ first), _extreme_return(mu, bounds, maximise=True)
    if hi - lo < 1e-10:
        return [first]
    out = [first]
    for target in np.linspace(lo, hi, points)[1:]:
        # The last point is a corner; step back slightly so that the solver has an interior.
        value = min(float(target), hi - 1e-9 * max(abs(hi), 1e-3))
        out.append(_quadratic(cov, np.zeros(len(cov)), bounds, (mu, value), out[-1]))
    return out


def optimise(
    method: Method,
    mu: np.ndarray,
    cov: np.ndarray,
    bounds: Bounds,
    *,
    rf: float = 0.0,
    risk_aversion: float = 5.0,
) -> np.ndarray:
    bounds.check()
    if method == "equal_weight":
        return equal_weight(len(mu), bounds)
    if method == "min_variance":
        return min_variance(cov, bounds)
    if method == "max_sharpe":
        return max_sharpe(mu, cov, rf, bounds)
    if method == "mean_variance":
        return mean_variance(mu, cov, risk_aversion, bounds)
    if method == "risk_parity":
        return risk_parity(cov)
    raise ConfigError(f"unknown method {method!r}")
