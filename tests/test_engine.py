import numpy as np
import pandas as pd
import pytest

from pmdesk.backtest import engine, stats
from pmdesk.settings import DeskError, config

IDX = pd.bdate_range("2024-01-01", periods=5)


def rates(idx, rf=0.0, **extra):
    return pd.DataFrame({"rf": rf, **extra}, index=idx)


def test_five_days_by_hand():
    """Decide 60% at day 0's close, trade at day 1's close, earn from day 2."""
    close = pd.DataFrame({"SPY": [100.0, 110.0, 121.0, 121.0, 108.9]}, IDX)
    run = engine.simulate(close, pd.DataFrame({"SPY": 0.6}, IDX), rates(IDX))
    fee = 0.6 * 3e-4
    equity = [1.0, 1 - fee, 1 - fee + 0.06, 1 - fee + 0.06, 1 - fee + 0.06 - 0.066]
    assert (1 + run.net).cumprod().to_numpy() == pytest.approx(equity, abs=1e-12)
    assert run.entries == 1


def test_short_pays_borrow_and_leverage_pays_financing():
    flat = pd.DataFrame({"SPY": 100.0, "TLT": 100.0}, IDX)
    short = engine.simulate(flat, pd.DataFrame({"SPY": -1.0, "TLT": 0.0}, IDX), rates(IDX))
    assert (short.net.iloc[2:] < 0).all()
    levered = engine.simulate(flat, pd.DataFrame({"SPY": 0.75, "TLT": 0.75}, IDX), rates(IDX, rf=0.05))
    assert levered.net.iloc[3] == pytest.approx(-0.5 * (0.05 + 0.01) / 252, rel=0.01)


def test_dollar_yen_return_is_in_dollars():
    ret = engine.asset_returns(pd.DataFrame({"USDJPY=X": [100.0, 125.0], "EURUSD=X": [1.0, 1.25]}))
    assert ret.iloc[1].tolist() == pytest.approx([0.2, 0.25])


def test_fx_carry_sign():
    flat = pd.DataFrame({"USDJPY=X": 150.0}, IDX)
    run = engine.simulate(flat, pd.DataFrame({"USDJPY=X": 1.0}, IDX), rates(IDX, rf=0.05, **{"USDJPY=X": 0.0}))
    assert run.net.iloc[3] > 0.05 / 252 * 1.8  # interest on cash plus carry, less markup


def test_costs_cannot_be_switched_off(monkeypatch):
    close, w = pd.DataFrame({"SPY": 100.0}, IDX), pd.DataFrame({"SPY": 1.0}, IDX)
    with pytest.raises(DeskError, match="above zero"):
        engine.simulate(close, w, rates(IDX), cost_multiple=0)
    monkeypatch.setitem(config("costs"), "trade_bps", {"stock": 0, "etf": 0, "future": 0, "fx": 0})
    with pytest.raises(DeskError, match="above zero"):
        engine.simulate(close, w, rates(IDX))


def test_exposure_is_capped_at_the_mandate():
    data = engine.load_data(["TLT", "GLD"], [], "2010-01-01", "2012-01-01")
    w = engine.targets(lambda d, p: pd.DataFrame(2.0, d.close.index, d.close.columns), data, {}, ["TLT", "GLD"])
    assert w.abs().sum(axis=1).max() == pytest.approx(1.5)


PEEKS = {
    "tomorrow's price": lambda d, p: (d.close.shift(-1) > d.close).astype(float),
    "full-sample average": lambda d, p: (d.close > d.close.mean()).astype(float),
    "backfilled data": lambda d, p: d.close.rolling(50).mean().bfill().lt(d.close).astype(float),
    "future volatility": lambda d, p: (d.close.pct_change() / d.close.pct_change().std()).clip(0, 1),
}


@pytest.mark.parametrize("name", PEEKS)
def test_look_ahead_is_caught(name):
    data = engine.load_data(["TLT"], [], "2010-01-01", "2016-01-01")
    assert engine.lookahead_violations(PEEKS[name], data, {}, ["TLT"], 8)


def test_honest_signal_passes_the_look_ahead_check():
    data = engine.load_data(["TLT"], [], "2010-01-01", "2016-01-01")
    assert not engine.lookahead_violations(lambda d, p: (d.close.pct_change(60) > 0).astype(float), data, {}, ["TLT"], 8)


@pytest.mark.parametrize("code", ["import os", "from pathlib import Path", "x = open('f')", "pd.read_parquet('x')", "eval('1')",
                                  "().__class__", "import yfinance"])
def test_signal_code_is_sandboxed(code):
    with pytest.raises(DeskError):
        engine.check_signal_code(f"def signal(data, params):\n    pass\n{code}")


def test_macro_values_wait_for_publication():
    from pmdesk.data.market import as_known

    cpi = pd.Series([1.0, 2.0], pd.to_datetime(["2024-01-01", "2024-02-01"]))
    known = as_known(cpi, 48, pd.bdate_range("2024-01-01", "2024-04-01"))
    assert known["2024-03-15"] == 1.0 and known["2024-03-21"] == 2.0


def test_many_random_trials_lower_confidence():
    rng = np.random.default_rng(3)
    trials = [pd.Series(rng.normal(0, 0.01, 2500)) for _ in range(200)]
    scores = [stats.sharpe(t) for t in trials]
    best = trials[int(np.argmax(scores))]
    assert stats.deflated_sharpe(best, [max(scores)]) > 0.95  # looks real if the search is hidden
    assert stats.deflated_sharpe(best, scores) < 0.90


def test_events_use_the_first_close_after_publication():
    cal = pd.bdate_range("2024-01-01", periods=5)
    ev = pd.DataFrame({"available_at": ["2024-01-02T20:00:00+00:00", "2024-01-02T21:30:00+00:00"]})
    assert [str(d.date()) for d in engine._sessions(ev, cal)["session"]] == ["2024-01-02", "2024-01-03"]
    with pytest.raises(DeskError, match="available_at"):
        engine._sessions(pd.DataFrame({"available_at": ["2024-01-02T20:00:00+00:00", None]}), cal)


def test_future_events_are_hidden():
    data = engine.load_data(["TLT"], [], "2010-01-01", "2012-01-01", events=pd.DataFrame({"available_at": ["2011-06-01T12:00:00+00:00"]}))
    assert len(data.events) == 1 and data.until(pd.Timestamp("2011-05-31")).events.empty


def test_schedule_is_known_ahead_and_skips_holidays():
    data = engine.load_data(["TLT"], [], "2010-01-01", "2024-03-15")
    cut = data.until(pd.Timestamp("2012-03-01"))
    assert cut.schedule.equals(data.schedule) and data.schedule[-1] > pd.Timestamp("2025-03-01")
    holidays = ["2024-03-29", "2023-06-19", "2021-07-05", "2022-12-26", "2023-01-02"]
    assert not data.schedule.isin(pd.to_datetime(holidays)).any()
    assert pd.Timestamp("2021-12-31") in data.schedule  # a Saturday New Year is not moved
