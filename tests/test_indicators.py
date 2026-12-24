"""Indicators: values worked out by hand, invariants, warm-up and causality."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from qrp.core.errors import ConfigError, DataError
from qrp.indicators import core
from qrp.indicators.registry import INDICATORS, compute, warmup
from tests.conftest import make_bars, random_bars


def s(values: list[float]) -> pd.Series:
    return pd.Series(values, dtype=float)


class TestHandCalculated:
    def test_sma(self) -> None:
        out = core.sma(s([1, 2, 3, 4, 5]), 3)
        assert out.isna().tolist() == [True, True, False, False, False]
        assert out.dropna().tolist() == [2, 3, 4]

    def test_ema_is_seeded_with_the_sma(self) -> None:
        # n=3 gives alpha 0.5. Seed (1+2+3)/3 = 2, then 0.5*4+0.5*2 = 3, then 0.5*8+0.5*3 = 5.5
        assert core.ema(s([1, 2, 3, 4, 8]), 3).dropna().tolist() == [2, 3, 5.5]

    def test_wma(self) -> None:
        # (1*1 + 2*2 + 3*4) / 6 = 17/6
        assert core.wma(s([1, 2, 4]), 3).iloc[-1] == pytest.approx(17 / 6)

    def test_macd_is_a_difference_of_emas(self) -> None:
        x = s([1, 2, 3, 4, 8, 7, 9])
        out = core.macd(x, 2, 3, 2)
        pd.testing.assert_series_equal(
            out["macd"], core.ema(x, 2) - core.ema(x, 3), check_names=False
        )
        assert out["histogram"].iloc[-1] == pytest.approx(
            out["macd"].iloc[-1] - out["signal"].iloc[-1]
        )

    def test_rsi(self) -> None:
        # Changes +1, -1, +2, +2 with n=2. Seed: G=0.5, L=0.5. Then G=1.25, L=0.25. Then G=1.625, L=0.125.
        out = core.rsi(s([10, 11, 10, 12, 14]), 2)
        assert out.isna().sum() == 2
        assert out.dropna().tolist() == pytest.approx([50.0, 100 * 1.25 / 1.5, 100 * 1.625 / 1.75])

    def test_rsi_extremes(self) -> None:
        assert core.rsi(s([1, 2, 3, 4]), 2).iloc[-1] == 100
        assert core.rsi(s([4, 3, 2, 1]), 2).iloc[-1] == 0
        assert core.rsi(s([5, 5, 5, 5]), 2).iloc[-1] == 50

    def test_rsi_wilder_reference(self) -> None:
        # Closes of the widely published 14-period worksheet; first RSI 70.53, second 66.32.
        x = s(
            [
                44.3389,
                44.0902,
                44.1497,
                43.6124,
                44.3278,
                44.8264,
                45.0955,
                45.4245,
                45.8433,
                46.0826,
                45.8931,
                46.0328,
                45.6140,
                46.2820,
                46.2820,
                46.0028,
            ]
        )
        out = core.rsi(x, 14).dropna()
        assert out.iloc[0] == pytest.approx(70.53, abs=0.01)
        assert out.iloc[1] == pytest.approx(66.32, abs=0.01)

    def test_true_range_and_atr(self) -> None:
        h, lo, c = s([10, 12, 11, 15]), s([8, 9, 10, 12]), s([9, 11, 10.5, 14])
        # TR2 = max(3, |12-9|, |9-9|) = 3;  TR3 = max(1, 0, 1) = 1;  TR4 = max(3, 4.5, 1.5) = 4.5
        assert core.true_range(h, lo, c).dropna().tolist() == [3, 1, 4.5]
        # Seed (3+1)/2 = 2, then (2*1 + 4.5)/2 = 3.25
        assert core.atr(h, lo, c, 2).dropna().tolist() == [2, 3.25]

    def test_stochastic_and_williams(self) -> None:
        h, lo, c = s([10, 12, 14]), s([8, 9, 10]), s([9, 11, 13])
        k = core.stochastic(h, lo, c, 3, 1, 1)["k"].iloc[-1]
        assert k == pytest.approx(100 * (13 - 8) / (14 - 8))
        assert core.williams_r(h, lo, c, 3).iloc[-1] == pytest.approx(k - 100)

    def test_roc(self) -> None:
        assert core.roc(s([100, 105, 110]), 2).iloc[-1] == pytest.approx(10)

    def test_std_and_bollinger(self) -> None:
        x = s([2, 4, 4, 4, 5, 5, 7, 9])  # mean 5, population stdev 2, sample stdev sqrt(32/7)
        assert core.rolling_std(x, 8).iloc[-1] == pytest.approx(np.sqrt(32 / 7))
        last = core.bollinger(x, 8, 2).iloc[-1]
        assert (last["middle"], last["upper"], last["lower"]) == pytest.approx((5, 9, 1))
        assert last["percent_b"] == pytest.approx(1.0)
        assert last["bandwidth"] == pytest.approx(8 / 5)

    def test_historical_volatility(self) -> None:
        x = s([100, 110, 99, 108.9])
        r = np.log([1.1, 0.9, 1.1])
        assert core.historical_volatility(x, 3, 252).iloc[-1] == pytest.approx(
            np.std(r, ddof=1) * np.sqrt(252)
        )

    def test_obv(self) -> None:
        assert core.obv(s([10, 11, 10, 10]), s([5, 7, 3, 9])).tolist() == [0, 7, 4, 4]

    def test_vwap(self) -> None:
        h, lo, c, v = s([12, 15]), s([9, 12]), s([9, 12]), s([100, 300])
        assert core.vwap(h, lo, c, v, 2).iloc[-1] == pytest.approx((10 * 100 + 13 * 300) / 400)

    def test_session_vwap_restarts_each_day(self) -> None:
        idx = pd.to_datetime(["2024-01-01 10:00", "2024-01-01 11:00", "2024-01-02 10:00"], utc=True)
        p, v = pd.Series([10.0, 20.0, 50.0], idx), pd.Series([1.0, 1.0, 1.0], idx)
        assert core.session_vwap(p, p, p, v).tolist() == [10, 15, 50]

    def test_drawdown_and_rolling_return(self) -> None:
        assert core.drawdown(s([100, 120, 90, 150])).tolist() == [0, 0, -0.25, 0]
        assert core.rolling_return(s([100, 120, 90]), 2).iloc[-1] == pytest.approx(-0.1)

    def test_rolling_sharpe(self) -> None:
        x = s([100, 110, 99, 108.9])
        r = np.array([0.1, -0.1, 0.1])
        assert core.rolling_sharpe(x, 3, 252).iloc[-1] == pytest.approx(
            r.mean() / r.std(ddof=1) * np.sqrt(252)
        )

    def test_rolling_correlation(self) -> None:
        x = random_bars(100, 1).close
        assert core.rolling_correlation(x, x, 20).iloc[-1] == pytest.approx(1)
        assert core.rolling_correlation(x, 1e4 / x, 20).iloc[-1] == pytest.approx(-1, abs=1e-3)

    def test_adx_on_a_pure_trend(self) -> None:
        c = pd.Series(np.arange(100, 160, dtype=float))
        out = core.adx(c + 1, c - 1, c, 14).iloc[-1]
        assert out["adx"] == pytest.approx(100)
        assert out["minus_di"] == 0
        assert out["plus_di"] == pytest.approx(50)  # +DM is 1 and the true range is 2 on every bar

    def test_adx_worked_example(self) -> None:
        # n=2.  +DM = 2, 0, 1;  -DM = 0, 2, 0;  TR = 3, 3, 3
        h, lo, c = s([10, 12, 11, 12]), s([8, 9, 7, 9]), s([9, 11, 8, 11])
        tr = core.true_range(h, lo, c).dropna().tolist()
        assert tr == [3, 4, 4]
        out = core.adx(h, lo, c, 2)
        # Seed +DM = 1, -DM = 1, ATR = 3.5 -> both 28.57, DX = 0.  Next: +DM = 1, -DM = 0.5, ATR = 3.75.
        assert out["plus_di"].dropna().tolist() == pytest.approx([100 / 3.5, 100 / 3.75])
        assert out["minus_di"].dropna().tolist() == pytest.approx([100 / 3.5, 50 / 3.75])
        assert out["adx"].iloc[-1] == pytest.approx((0 + 100 / 3) / 2)


@pytest.mark.parametrize("indicator_id", list(INDICATORS))
class TestEveryIndicator:
    def test_shape_and_columns(self, indicator_id: str) -> None:
        b = random_bars(200)
        out = compute(b, indicator_id)
        assert out.index.equals(b.index)
        assert list(out.columns) == INDICATORS[indicator_id].outputs

    def test_no_look_ahead(self, indicator_id: str) -> None:
        """Dropping the future must not change the past."""
        b = random_bars(260, seed=3)
        full = compute(b, indicator_id)
        for cut in (90, 150, 259):
            pd.testing.assert_frame_equal(
                compute(b.head(cut), indicator_id), full.iloc[:cut], rtol=1e-9
            )

    def test_declared_warmup_is_exact(self, indicator_id: str) -> None:
        out = compute(random_bars(300, seed=5), indicator_id).dropna()
        first = 300 - len(out)
        assert first + 1 == warmup(indicator_id)

    def test_short_history_gives_nan_not_an_error(self, indicator_id: str) -> None:
        out = compute(random_bars(2), indicator_id)
        assert len(out) == 2
        if warmup(indicator_id) > 2:
            assert out.iloc[:, 0].isna().all()

    def test_constant_prices_do_not_divide_by_zero(self, indicator_id: str) -> None:
        out = compute(make_bars([100.0] * 120), indicator_id)
        assert not np.isinf(out.to_numpy()).any()


def test_scale_invariance() -> None:
    b = random_bars(300)
    scaled = b.with_frame(
        b.frame.assign(**{c: b.frame[c] * 7.0 for c in ("open", "high", "low", "close")})
    )
    for name in ("rsi", "stochastic", "williams_r", "adx", "roc", "hist_vol", "rolling_sharpe"):
        pd.testing.assert_frame_equal(compute(b, name), compute(scaled, name), rtol=1e-8)


def test_a_hole_in_the_data_is_not_hidden() -> None:
    b = random_bars(60)
    frame = b.frame.copy()
    frame.iloc[30, frame.columns.get_loc("close")] = np.nan
    out = compute(b.with_frame(frame), "sma", {"n": 5})["sma"]
    assert out.iloc[30:35].isna().all()
    assert out.iloc[35:].notna().all()


def test_invalid_parameters() -> None:
    b = random_bars(50)
    for params in ({"n": 0}, {"n": 2.5}, {"n": "x"}, {"window": 3}):
        with pytest.raises(ConfigError):
            compute(b, "sma", params)
    with pytest.raises(ConfigError):
        compute(b, "macd", {"fast": 30, "slow": 10})
    with pytest.raises(ConfigError):
        compute(b, "nope")


def test_range_and_volume_indicators_refuse_close_only_data() -> None:
    b = make_bars(np.linspace(1, 2, 50), close_only=True)
    for name in ("atr", "adx", "stochastic", "williams_r", "vwap", "obv"):
        with pytest.raises(DataError):
            compute(b, name)
