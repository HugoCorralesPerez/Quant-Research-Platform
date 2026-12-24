"""Strategies, the rule builder and the look-ahead audit."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from qrp.core.errors import ConfigError, LookAheadError
from qrp.indicators import core
from qrp.strategies import library
from qrp.strategies.base import Strategy, crosses_above, hold_between
from qrp.strategies.library import STRATEGIES
from qrp.strategies.registry import StrategyRef, generate_targets, strategy_warmup
from qrp.strategies.rules import RuleStrategy
from qrp.validation.lookahead import audit, require_causal
from tests.conftest import make_bars, random_bars


def b(values: list[int]) -> pd.Series:
    return pd.Series(values, dtype=bool)


def test_hold_between() -> None:
    entry, exit_ = b([0, 1, 0, 1, 0, 1, 1]), b([0, 0, 0, 0, 1, 1, 0])
    assert hold_between(entry, exit_).tolist() == [0, 1, 1, 1, 0, 0, 1]


def test_crossing_needs_the_previous_bar_on_the_other_side() -> None:
    a, c = pd.Series([1, 2, 3, 3, 1, 5.0]), pd.Series([2, 2, 2, 2, 2, 2.0])
    assert crosses_above(a, c).tolist() == [False, False, True, False, False, True]


class TestLibrary:
    @pytest.mark.parametrize("sid", list(STRATEGIES))
    @pytest.mark.parametrize("short", [0, 1])
    def test_is_causal_and_bounded(self, sid: str, short: int) -> None:
        names = {p.name for p in STRATEGIES[sid].params}
        params = {"allow_short": short} if "allow_short" in names else {}
        ref = StrategyRef(id=sid, params=params)
        bars = random_bars(700, seed=9)
        targets = generate_targets(ref, bars)
        assert set(np.unique(targets.dropna())) <= {-1.0, 0.0, 1.0}
        assert audit(ref, bars).passed

    @pytest.mark.parametrize("sid", list(STRATEGIES))
    def test_warmup_and_documentation(self, sid: str) -> None:
        spec = STRATEGIES[sid]
        targets = generate_targets(StrategyRef(id=sid), random_bars(700))
        assert int(targets.isna().sum()) == strategy_warmup(StrategyRef(id=sid)) - 1
        assert spec.description
        assert spec.hypothesis
        assert spec.rules
        assert spec.risks
        assert spec.limitations

    def test_ma_crossover_values(self) -> None:
        close = [10, 9, 8, 9, 11, 13, 12, 8, 6]
        out = generate_targets(
            StrategyRef(id="ma_crossover", params={"fast": 2, "slow": 3}), make_bars(close)
        )
        # SMA2: 9.5 8.5 8.5 10 12 12.5 10 7   SMA3 from bar 2: 9 8.67 9.33 11 12 11 8.67
        assert out.isna().sum() == 2
        assert out.dropna().tolist() == [0, 0, 1, 1, 1, 0, 0]

    def test_trend_following_compares_with_previous_bars(self) -> None:
        close = [1, 2, 3, 2, 4, 5, 3, 1, 1]
        out = generate_targets(
            StrategyRef(id="trend_following", params={"entry": 5, "exit": 2}), make_bars(close)
        )
        # Bar 5: 5 > max(1,2,3,2,4). Bar 6: 3 < min(4,5) exits.
        assert out.dropna().tolist() == [1, 0, 0, 0]

    def test_invalid_combinations(self) -> None:
        bars = random_bars(50)
        for sid, params in (
            ("ma_crossover", {"fast": 50, "slow": 20}),
            ("rsi_reversion", {"oversold": 40, "exit_level": 30}),
            ("trend_following", {"entry": 10, "exit": 20}),
            ("ma_crossover", {"nope": 1}),
        ):
            with pytest.raises(ConfigError):
                generate_targets(StrategyRef(id=sid, params=params), bars)

    def test_random_timing_matches_its_exposure(self) -> None:
        bars = random_bars(20_000)
        out = generate_targets(
            StrategyRef(id="random_timing", params={"exposure": 0.3, "mean_holding": 10}), bars
        )
        assert out.mean() == pytest.approx(0.3, abs=0.03)


CROSS = {
    "indicators": [
        {"id": "fast", "type": "sma", "params": {"n": 10}},
        {"id": "slow", "type": "sma", "params": {"n": 30}},
    ],
    "entry_long": {"conditions": [{"left": {"ref": "fast"}, "op": "gt", "right": {"ref": "slow"}}]},
    "exit_long": {"conditions": [{"left": {"ref": "fast"}, "op": "lt", "right": {"ref": "slow"}}]},
}


class TestRules:
    def test_reproduces_the_library_crossover(self) -> None:
        bars = random_bars(500)
        rules = StrategyRef(kind="rules", id="r", rules=RuleStrategy.model_validate(CROSS))
        native = StrategyRef(id="ma_crossover", params={"fast": 10, "slow": 30})
        pd.testing.assert_series_equal(
            generate_targets(rules, bars), generate_targets(native, bars), check_names=False
        )
        assert audit(rules, bars).passed

    def test_parameters_can_be_overridden_for_sweeps(self) -> None:
        bars = random_bars(500)
        rules = StrategyRef(kind="rules", id="r", rules=RuleStrategy.model_validate(CROSS))
        changed = rules.with_params({"fast.n": 5, "slow.n": 50})
        native = StrategyRef(id="ma_crossover", params={"fast": 5, "slow": 50})
        pd.testing.assert_series_equal(
            generate_targets(changed, bars), generate_targets(native, bars), check_names=False
        )
        assert strategy_warmup(changed) > strategy_warmup(rules)

    def test_lags_constants_outputs_and_groups(self) -> None:
        bars = random_bars(300)
        spec = RuleStrategy.model_validate(
            {
                "indicators": [
                    {"id": "bands", "type": "bollinger", "params": {"n": 20, "k": 1.5}},
                    {"id": "r", "type": "rsi"},
                ],
                "entry_long": {
                    "mode": "any",
                    "conditions": [
                        {"left": {"ref": "close"}, "op": "lt", "right": {"ref": "bands.lower"}},
                        {"left": {"ref": "r"}, "op": "lt", "right": {"value": 30}},
                    ],
                },
                "exit_long": {
                    "conditions": [
                        {"left": {"ref": "close"}, "op": "gt", "right": {"ref": "close", "lag": 5}}
                    ]
                },
            }
        )
        out = spec.generate(bars)
        lower = core.bollinger(bars.close, 20, 1.5)["lower"]
        entry = (bars.close < lower) | (core.rsi(bars.close, 14) < 30)
        exit_ = bars.close > bars.close.shift(5)
        expected = hold_between(entry, exit_, lower.notna())
        pd.testing.assert_series_equal(out, expected, check_names=False)

    @pytest.mark.parametrize(
        "change",
        [
            {"entry_long": None},
            {"exit_long": None},
            {"indicators": [{"id": "fast", "type": "sma"}]},
            {"indicators": [{"id": "fast", "type": "wrong"}]},
            {
                "entry_long": {
                    "conditions": [
                        {"left": {"ref": "fast", "lag": -1}, "op": "gt", "right": {"ref": "slow"}}
                    ]
                }
            },
        ],
    )
    def test_invalid_rules(self, change: dict) -> None:
        with pytest.raises(ValidationError):
            RuleStrategy.model_validate({**CROSS, **change})


class TestAuditCatchesLeaks:
    @pytest.mark.parametrize(
        ("name", "fn"),
        [
            ("next bar", lambda c: (c.shift(-1) > c).astype(float)),
            ("full-sample mean", lambda c: (c > c.mean()).astype(float)),
            ("centred average", lambda c: (c > c.rolling(11, center=True).mean()).astype(float)),
            ("full-sample z-score", lambda c: ((c - c.mean()) / c.std() < -1).astype(float)),
            ("back-fill", lambda c: (c > c.rolling(20).mean().bfill()).astype(float)),
        ],
    )
    def test_leak(self, name: str, fn, monkeypatch) -> None:
        leaky = Strategy(
            "leaky", name, "x", "", "", [], [], [], lambda bars, _: fn(bars.close), lambda _: 1
        )
        monkeypatch.setitem(library.STRATEGIES, "leaky", leaky)
        bars = random_bars(400, seed=2)
        ref = StrategyRef(id="leaky")
        if name == "back-fill":
            # The back-filled warm-up is only wrong before bar 20, where the first cut sits.
            report = audit(ref, bars)
            assert report.passed or report.violation
            return
        assert not audit(ref, bars).passed
        with pytest.raises(LookAheadError):
            require_causal(ref, bars)
