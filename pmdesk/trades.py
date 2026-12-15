"""Where a finished backtest bought and sold, for the dashboard's price chart.

Reads the engine's output; it never logs a trial or changes the desk. Ideas still in research are refused, so this
cannot become an unlogged way to try variations. A replay of a stopped idea sees only the in-sample period.
"""

import json

import numpy as np
import pandas as pd

from pmdesk import db
from pmdesk.backtest import engine, runner, stats
from pmdesk.data import market
from pmdesk.models import Status
from pmdesk.settings import DeskError, sha

VERSION = "2"  # bump when the cached chart format changes
WINDOWS = {"All": None, "10Y": 10, "5Y": 5, "1Y": 1}
MIN_TRADE = 0.001  # 0.1% of capital; smaller changes are drift, not trades
FIXED = ("net", "rf", "turnover")


def trade_points(held: pd.DataFrame, close: pd.DataFrame, net: pd.Series) -> dict[str, dict]:
    """Buys and sells per instrument from the weights the engine held.

    `held` on day d is the weight carried into d, after the trade at the previous close. A trade at the close of d is the
    weight carried into d+1 minus where the day-d weight would have drifted to with no trade.
    """
    ret = engine.asset_returns(close[held.columns]).to_numpy()
    w, growth = held.to_numpy(), (1 + net.to_numpy())[:, None]
    drifted = w[:-1] * (1 + ret[:-1]) / growth[:-1]
    trade = w[1:] - drifted
    out = {}
    for j, t in enumerate(held.columns):
        buys, sells = [], []
        for d in np.flatnonzero(np.abs(trade[:, j]) >= MIN_TRADE):
            point = {"date": str(held.index[d].date()), "price": round(float(close[t].iloc[d]), 4),
                     "size": round(float(trade[d, j]), 4), "after": round(float(w[d + 1, j]), 4)}
            (buys if trade[d, j] > 0 else sells).append(point)
        out[t] = {"buys": buys, "sells": sells}
    return out


def benchmark_returns(ticker: str, index: pd.DatetimeIndex) -> pd.Series:
    """Daily benchmark returns on the backtest's calendar, built as the runner builds them."""
    close = market.prices([ticker])[ticker]["close"].reindex(index).ffill()
    return close.pct_change().fillna(0.0)


def _curve(net: pd.Series, bench: pd.Series, daily: bool) -> dict:
    frame = pd.DataFrame({"s": (1 + net).cumprod(), "b": (1 + bench).cumprod(), "d": stats.drawdown(net)})
    if not daily:
        frame = frame.groupby(frame.index.to_period("W-FRI")).tail(1)  # last real session of each week, not the Friday label
    first = pd.DataFrame({"s": [1.0], "b": [1.0], "d": [0.0]}, index=[net.index[0] - pd.Timedelta(days=1)])
    frame = pd.concat([first, frame])  # every window starts from $1
    return {"dates": [str(d.date()) for d in frame.index], "strategy": frame.s.round(4).tolist(),
            "benchmark": frame.b.round(4).tolist(), "drawdown": frame.d.round(4).tolist()}


def _side(net: pd.Series, rf: pd.Series) -> dict:
    return stats.summary(net, rf) | {"total_return": round(float((1 + net).prod() - 1), 4)}


def windows(net: pd.Series, rf: pd.Series, bench: pd.Series) -> dict:
    """Strategy against benchmark over the whole test and the last 10, 5 and 1 years of it."""
    end, out = net.index[-1], {}
    for name, years in WINDOWS.items():
        start = net.index[0] if years is None else end - pd.DateOffset(years=years) + pd.Timedelta(days=1)
        if start < net.index[0]:
            continue  # the test is shorter than this window
        part = slice(start, end)
        n, f, b = net.loc[part], rf.loc[part], bench.loc[part]
        out[name] = {"start": str(n.index[0].date()), "end": str(end.date()), "strategy": _side(n, f), "benchmark": _side(b, f),
                     "curve": _curve(n, b, daily=years == 1)}
    return out


def _package(source: str, split, held: pd.DataFrame, close: pd.DataFrame, net: pd.Series, warning: str | None,
             rf: pd.Series, bench: str) -> dict:
    points = trade_points(held, close, net)
    tickers = {}
    for t in held.columns:
        price = close[t].reindex(held.index)
        tickers[t] = {"dates": [str(d.date()) for d in held.index], "close": [None if np.isnan(v) else round(float(v), 4) for v in price],
                      **points[t]}
    return {"source": source, "holdout_starts": str(split.date()) if split is not None else None, "start": str(held.index[0].date()),
            "end": str(held.index[-1].date()), "tickers": tickers, "warning": warning, "benchmark": bench,
            "windows": windows(net, rf, benchmark_returns(bench, net.index))}


def _saved(strategy_id: int, test: dict) -> dict:
    """The stored full test, hidden period included, because the desk has already opened it."""
    folder = runner.backtest_dir(strategy_id)
    stem = test["trial_hash"][:12]
    daily = pd.read_parquet(folder / f"{stem}_daily.parquet")
    inputs = pd.read_parquet(folder / f"{stem}_inputs.parquet")
    close = inputs[[c for c in inputs if c.startswith("close|")]].rename(columns=lambda c: c.split("|", 1)[1])
    held = daily.drop(columns=list(FIXED))
    return _package("full test", pd.Timestamp(test["result"]["holdout_starts"]), held, close, daily["net"], None, daily["rf"],
                    test["result"]["spec"].get("benchmark", "SPY"))


def _replay(con, strategy_id: int) -> dict:
    """Re-run the current spec and signal on the in-sample period only. Logs nothing."""
    fixed = db.one(con, "SELECT split FROM holdouts WHERE strategy_id=?", strategy_id)
    if not fixed:
        raise DeskError("this idea never had an in-sample run, so there is nothing to chart")
    split = pd.Timestamp(fixed["split"])
    spec, source, key = runner._load(strategy_id)
    data = runner._inputs(con, spec).until(split - pd.Timedelta(days=1))
    run = runner._run(engine.load_signal(source), data, spec, spec.params, engine.load_rates(spec.instruments, data.close.index))
    logged = db.one(con, "SELECT sharpe FROM trials WHERE strategy_id=? AND kind='base' ORDER BY (trial_hash=?) DESC, id DESC LIMIT 1",
                    strategy_id, key)
    mine = stats.sharpe(run.net - run.rf)
    warning = None
    if logged is None or abs(logged["sharpe"] - mine) > 0.001:
        warning = "The spec or signal changed after the verdict, so this chart may not match the stored result."
    return _package("in-sample replay", split, run.positions, data.close, run.net, warning, run.rf, spec.benchmark)


def chart_data(con, strategy_id: int) -> dict:
    strat = db.strategy(con, strategy_id)
    test = db.one(con, "SELECT * FROM backtests WHERE strategy_id=? ORDER BY id DESC LIMIT 1", strategy_id)
    if not test or strat["status"] in (Status.PROPOSED, Status.RESEARCH_QUEUED):
        raise DeskError("trades are charted once research has a verdict")
    cache = runner.backtest_dir(strategy_id) / "trades.json"
    stamp = sha(VERSION, str(test["id"]), test["trial_hash"], *(runner._load(strategy_id)[2:] if test["kind"] != "holdout" else ()))
    if cache.exists():
        stored = json.loads(cache.read_text())
        if stored.get("stamp") == stamp:
            return stored["chart"]
    chart = _saved(strategy_id, test) if test["kind"] == "holdout" else _replay(con, strategy_id)
    cache.write_text(json.dumps({"stamp": stamp, "chart": chart}))
    return chart
