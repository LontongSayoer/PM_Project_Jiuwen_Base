"""Turns target weights into net returns. The engine, not the strategy, owns timing and costs.

Timing: `signal` sees data up to the close of day t. Its target trades at the close of day t+1 and
first earns the return of day t+2.
"""

import ast
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from pandas.tseries.holiday import (
    GoodFriday,
    Holiday,
    USLaborDay,
    USMartinLutherKingJr,
    USMemorialDay,
    USPresidentsDay,
    USThanksgivingDay,
    nearest_workday,
    sunday_to_monday,
)

from pmdesk.data import market
from pmdesk.settings import DeskError, config, macro_series

ALLOWED_IMPORTS = {"numpy", "pandas", "math"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr",
                "setattr", "input", "breakpoint"}
BANNED_PREFIXES = ("read_", "to_csv", "to_parquet", "to_pickle", "to_sql", "to_excel", "load", "save", "fromfile", "tofile",
                   "memmap", "genfromtxt", "io", "lib")


NYSE_HOLIDAYS = [
    Holiday("New Year", month=1, day=1, observance=sunday_to_monday),  # a Saturday is not moved to 31 December
    USMartinLutherKingJr, USPresidentsDay, GoodFriday, USMemorialDay,
    Holiday("Juneteenth", month=6, day=19, start_date=pd.Timestamp("2022-01-01"), observance=nearest_workday),
    Holiday("Independence Day", month=7, day=4, observance=nearest_workday),
    USLaborDay, USThanksgivingDay,
    Holiday("Christmas", month=12, day=25, observance=nearest_workday),
]


def nyse_schedule(first, last) -> pd.DatetimeIndex:
    """Scheduled NYSE sessions (from 1998). Emergency closures stay in, as they would have at the time."""
    days = pd.bdate_range(first, last)
    closed = [d for rule in NYSE_HOLIDAYS for d in rule.dates(days[0], days[-1])]
    return days[~days.isin(closed)]


@dataclass(frozen=True)
class Data:
    """Everything a signal may look at. Frames share one calendar of US sessions."""

    close: pd.DataFrame
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    volume: pd.DataFrame
    macro: pd.DataFrame = field(default_factory=pd.DataFrame)
    events: pd.DataFrame = field(default_factory=pd.DataFrame)
    schedule: pd.DatetimeIndex = field(default_factory=lambda: pd.DatetimeIndex([]))  # published ahead, so never truncated

    def until(self, day: pd.Timestamp) -> "Data":
        """A copy holding only what was known at the close of `day`."""
        frames = {f: getattr(self, f).loc[:day].copy() for f in ("close", "open", "high", "low", "volume", "macro")}
        events = self.events[self.events["session"] <= day].copy() if len(self.events) else self.events
        return Data(**frames, events=events, schedule=self.schedule)


def check_signal_code(source: str) -> None:
    """Signals must be pure functions of the data handed to them: no files, network or tricks."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        if bad := [n for n in names if n not in ALLOWED_IMPORTS]:
            raise DeskError(f"signal.py may import only numpy, pandas and math, not {', '.join(bad)}")
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            raise DeskError(f"signal.py may not use {node.id}()")
        if isinstance(node, ast.Attribute) and (node.attr.startswith("__") or node.attr.startswith(BANNED_PREFIXES)):
            raise DeskError(f"signal.py may not use .{node.attr}")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "signal" for n in tree.body):
        raise DeskError("signal.py must define signal(data, params)")


def load_signal(source: str):
    check_signal_code(source)
    scope: dict = {"__name__": "strategy_signal"}
    exec(compile(source, "signal.py", "exec"), scope)  # checked above; runs on the PM's own machine
    return scope["signal"]


def targets(signal, data: Data, params: dict, instruments: list[str]) -> pd.DataFrame:
    """Run the signal and normalise its output to a daily target table within the mandate."""
    raw = signal(data, dict(params))
    if not isinstance(raw, pd.DataFrame):
        raise DeskError("signal() must return a DataFrame of target weights (dates x tickers)")
    if extra := set(raw.columns) - set(instruments):
        raise DeskError(f"signal() returned weights for instruments outside the spec: {sorted(extra)}")
    if not raw.index.isin(data.close.index).all():
        raise DeskError("signal() returned dates that are not in the data")
    w = raw.astype(float).replace([np.inf, -np.inf], np.nan)
    w = w.reindex(index=data.close.index).ffill().reindex(columns=instruments).fillna(0.0)
    w = w.where(data.close[instruments].notna(), 0.0)  # cannot hold what did not trade yet
    gross = w.abs().sum(axis=1)
    cap = config("mandate")["max_gross"]
    return w.mul((cap / gross).where(gross > cap, 1.0), axis=0)


def lookahead_violations(signal, data: Data, params: dict, instruments: list[str], checks: int) -> list[str]:
    """Replay the signal on truncated history; a past weight that changes was using the future."""
    full = targets(signal, data, params, instruments)
    active = full.index[full.abs().sum(axis=1) > 0]
    if not len(active):
        raise DeskError("the signal never takes a position")
    begin = data.close.index.get_loc(active[0])
    picks = np.unique(np.linspace(begin, len(data.close) - 2, checks).astype(int))
    bad = []
    for i in picks:
        day = data.close.index[i]
        part = targets(signal, data.until(day), params, instruments)
        gap = (part - full.loc[:day]).abs().to_numpy().max()
        if gap > 1e-6:
            bad.append(f"{day.date()}: weights differ by {gap:.4f} once later data is removed")
    return bad


@dataclass(frozen=True)
class Run:
    net: pd.Series
    gross: pd.Series       # before trading, borrow, roll and financing-spread costs
    rf: pd.Series
    turnover: pd.Series
    positions: pd.DataFrame
    entries: int


def asset_returns(close: pd.DataFrame) -> pd.DataFrame:
    """USD return on one dollar of exposure. USDXXX pairs are quoted the other way round."""
    ret = close.pct_change(fill_method=None)
    for t in close.columns:
        if t.startswith("USD") and t.endswith("=X"):
            ret[t] = 1 - close[t].shift(1) / close[t]
    return ret.fillna(0.0)


def simulate(close: pd.DataFrame, weights: pd.DataFrame, rates: pd.DataFrame, *, rebalance: str = "on_change",
             cost_multiple: float = 1.0) -> Run:
    """Step through the sessions holding drifting positions.

    Args:
        close: adjusted closes, one column per instrument.
        weights: target weights decided at each close.
        rates: annual decimal rates; column `rf` plus one column per FX pair's foreign rate.
        rebalance: trade only when the target changes, or also at each new week or month.
        cost_multiple: scales every cost, for the stress test.
    """
    cfg, inst = config("costs"), config("instruments")
    if min(cfg["trade_bps"].values()) <= 0 or cost_multiple <= 0:
        raise DeskError("trading costs must be above zero")
    names = list(weights.columns)
    kinds = [market.asset_kind(t) for t in names]
    bps = 1e-4 * cost_multiple
    trade = np.array([cfg["trade_bps"][k] for k in kinds]) * bps
    borrow = np.array([cfg["short_borrow_bps"].get(k, 0.0) for k in kinds]) * bps / 252
    roll = np.array([inst["futures"][t]["rolls"] * inst["futures"][t]["roll_bps"] if k == "future" else 0.0
                     for t, k in zip(names, kinds, strict=True)]) * bps / 252
    funded = np.array([k in ("stock", "etf") for k in kinds])
    is_fx = np.array([k == "fx" for k in kinds])
    spread, markup = cfg["financing_spread_bps"] * bps / 252, cfg["fx_carry_markup_bps"] * bps / 252

    idx = close.index
    ret = asset_returns(close[names]).to_numpy()
    rf = rates["rf"].reindex(idx).ffill().fillna(0.0).to_numpy() / 252
    carry = np.zeros_like(ret)
    for j, t in enumerate(names):
        if is_fx[j]:
            diff = rates[t].reindex(idx).ffill().fillna(0.0).to_numpy() / 252 - rf
            carry[:, j] = -diff if t.startswith("USD") else diff
    tgt = weights.reindex(idx).ffill().fillna(0.0).to_numpy()
    period = {"weekly": idx.to_period("W"), "monthly": idx.to_period("M"), "on_change": None}[rebalance]

    n = len(idx)
    pos, equity = np.zeros(len(names)), 1.0
    net, gross, turn = np.zeros(n), np.zeros(n), np.zeros(n)
    held = np.zeros_like(tgt)
    for d in range(n):
        held[d] = pos / equity
        start = equity
        # Returns, carry and interest on the position carried into today.
        cash = equity - pos[funded].sum()
        income = pos @ ret[d] + pos[is_fx] @ carry[d, is_fx] + cash * rf[d]
        drag = (-np.minimum(pos, 0) @ borrow) + np.abs(pos) @ roll + np.abs(pos[is_fx]).sum() * markup
        drag += max(-cash, 0.0) * spread
        pos = pos * (1 + ret[d])
        equity += income - drag
        if equity <= 0:
            raise DeskError(f"the strategy lost all its capital by {idx[d].date()}")
        # Trade at today's close on yesterday's decision.
        if d > 0:
            before = tgt[d - 2] if d > 1 else np.zeros(len(names))
            changed = np.abs(tgt[d - 1] - before).max() > 1e-9
            due = period is not None and period[d] != period[d - 1]
            if changed or due:
                want = tgt[d - 1] * equity
                fee = np.abs(want - pos) @ trade
                turn[d] = np.abs(want - pos).sum() / equity
                pos = want
                drag += fee
                equity -= fee
        net[d] = equity / start - 1
        gross[d] = income / start
    signs = np.sign(np.where(np.abs(held) > 1e-6, held, 0.0))
    entries = int(((signs[1:] != signs[:-1]) & (signs[1:] != 0)).sum())
    return Run(pd.Series(net, idx), pd.Series(gross, idx), pd.Series(rf, idx), pd.Series(turn, idx),
               pd.DataFrame(held, idx, names), entries)


def load_rates(instruments: list[str], calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """T-bill rate and foreign short rates, as decimals, on their publication dates."""
    out = {"rf": market.as_known(market.fred("DTB3"), 1, calendar) / 100}
    fx = config("instruments")["fx"]
    for t in instruments:
        if t in fx:
            code = fx[t]["rate"]
            out[t] = market.as_known(market.fred(code), 1 if code == "ECBDFR" else 50, calendar) / 100
    return pd.DataFrame(out)


def load_data(instruments: list[str], macro: list[str], start, end, *, events: pd.DataFrame | None = None) -> Data:
    """Bars aligned to US sessions, with gaps of up to five days filled, and published macro values."""
    bars = market.prices([*instruments, "SPY"])
    calendar = bars["SPY"].loc[str(start):str(end)].index
    frames = {}
    for name in market.FIELDS:
        wide = pd.DataFrame({t: bars[t][name] for t in instruments})
        wide = wide.reindex(wide.index.union(calendar))
        frames[name] = (wide.fillna(0.0) if name == "volume" else wide.ffill(limit=5)).reindex(calendar)
    specs = macro_series()
    if bad := [m for m in macro if m not in specs or specs[m]["provider"] == "manual"]:
        raise DeskError(f"no history for macro series {bad}")
    table = pd.DataFrame({m: market.as_known(market.macro_history(m), max(specs[m]["lag_days"], 0), calendar)
                          for m in macro}, index=calendar)
    return Data(**frames, macro=table, events=_sessions(events, calendar),
                schedule=nyse_schedule(pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=400)))


def _sessions(events: pd.DataFrame | None, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Stamp each event with the first session whose close comes after its publication."""
    if events is None or events.empty:
        return pd.DataFrame(columns=["available_at", "session"])
    if events["available_at"].isna().any():
        raise DeskError("every event needs an available_at time")
    when = pd.to_datetime(events["available_at"], utc=True)
    closes = (calendar + pd.Timedelta(hours=16)).tz_localize("America/New_York").tz_convert("UTC")
    slot = closes.searchsorted(when, side="right")
    keep = slot < len(calendar)
    out = events[keep].copy()
    out["session"] = calendar[slot[keep]]
    return out.reset_index(drop=True)
