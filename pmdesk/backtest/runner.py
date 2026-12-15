"""The QR workflow: frozen spec, logged trials, one look at the holdout, gates decided by code."""

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import yaml
from pydantic import ValidationError

from pmdesk import db
from pmdesk.backtest import engine, stats
from pmdesk.data import market
from pmdesk.models import Spec, Status
from pmdesk.novelty import exposure
from pmdesk.settings import DeskError, config, config_hash, data_dir, engine_hash, sha, strategy_dir

SIGNAL_TEMPLATE = '''"""Signal for strategy {id}: {title}"""

import numpy as np
import pandas as pd


def signal(data, params):
    """Return target weights (dates x tickers) decided at each day's close.

    data.close / .open / .high / .low / .volume: DataFrames, one column per instrument
    data.macro: published macro values by date; data.events: news with a `session` date
    Weights are fractions of capital. The engine trades them at the NEXT close and charges all costs.
    """
    raise NotImplementedError
'''


def init(con, strategy_id: int) -> str:
    """Create the spec and signal templates for an idea the PM sent to research."""
    strat = db.strategy(con, strategy_id)
    db.require_status(strat, Status.RESEARCH_QUEUED)
    folder = strategy_dir(strategy_id)
    if not (folder / "spec.yaml").exists():
        spec = {
            "strategy_id": strategy_id, "hypothesis": strat["proposal"]["thesis"],
            "instruments": strat["proposal"]["fingerprint"]["instruments"], "macro": [], "benchmark": "SPY",
            "start": "2007-01-01", "end": str(market.us_today() - timedelta(days=3)), "params": {}, "neighbours": [],
            "rebalance": "on_change", "uses_quantmind": False,
            "quantmind_reason": "Price-only strategy; no news or paper inputs needed.",
        }
        (folder / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, width=100))
        (folder / "signal.py").write_text(SIGNAL_TEMPLATE.format(id=strategy_id, title=strat["title"]))
    return str(folder)


def _load(strategy_id: int) -> tuple[Spec, str, str]:
    folder = strategy_dir(strategy_id)
    try:
        spec = Spec.model_validate(yaml.safe_load((folder / "spec.yaml").read_text()))
        source = (folder / "signal.py").read_text()
    except FileNotFoundError as exc:
        raise DeskError(f"missing {exc.filename}; run `./desk qr init {strategy_id}` first") from exc
    except ValidationError as exc:
        raise DeskError(f"spec.yaml is invalid:\n{exc}") from exc
    if spec.strategy_id != strategy_id:
        raise DeskError("spec.yaml belongs to a different strategy")
    need = config("guardrails")["min_neighbours"]
    if spec.params and len(spec.neighbours) < need:
        raise DeskError(f"list at least {need} neighbours (nearby parameter sets) so robustness can be tested")
    return spec, source, sha(spec.model_dump_json(), source, config_hash(), engine_hash())


def _inputs(con, spec: Spec) -> engine.Data:
    strat = db.strategy(con, spec.strategy_id)
    if not exposure(spec.instruments) & exposure(strat["proposal"]["fingerprint"]["instruments"]):
        raise DeskError("the spec trades none of the instruments in the approved idea; that would be a new proposal")
    events = None
    if spec.uses_quantmind:
        from pmdesk.research import quantmind_bridge

        events = quantmind_bridge.load_events(spec.strategy_id, spec.start, spec.end)
    data = engine.load_data(spec.instruments, spec.macro, spec.start, spec.end, events=events)
    years = len(data.close) / stats.DAYS
    need = config("guardrails")["min_history_years"]
    if years < need:
        raise DeskError(f"insufficient history: {years:.1f} years, at least {need} needed")
    return data


def _holdout_window(con, spec: Spec, calendar: pd.DatetimeIndex) -> pd.Timestamp:
    """Fix the holdout on the first run. Later edits to the dates can't move it."""
    fixed = db.one(con, "SELECT * FROM holdouts WHERE strategy_id=?", spec.strategy_id)
    if fixed:
        if fixed["end"] != str(spec.end):
            raise DeskError(f"the holdout was fixed to end on {fixed['end']}; restore that end date in spec.yaml")
        split = pd.Timestamp(fixed["split"])
    else:
        split = calendar[int(len(calendar) * (1 - config("guardrails")["holdout_fraction"]))]
        db.insert(con, "holdouts", strategy_id=spec.strategy_id, split=str(split.date()), end=str(spec.end))
    if (calendar < split).sum() < 2 * stats.DAYS:
        raise DeskError("fewer than two years remain before the holdout; use an earlier start")
    return split


def _run(signal, data: engine.Data, spec: Spec, params: dict, rates, multiple: float = 1.0) -> engine.Run:
    weights = engine.targets(signal, data, params, spec.instruments)
    return engine.simulate(data.close, weights, rates, rebalance=spec.rebalance, cost_multiple=multiple)


def _log_trial(con, spec: Spec, key: str, kind: str, sharpe: float) -> None:
    exists = db.one(con, "SELECT id FROM trials WHERE strategy_id=? AND trial_hash=?", spec.strategy_id, key)
    if not exists:
        db.insert(con, "trials", strategy_id=spec.strategy_id, trial_hash=key, kind=kind, sharpe=sharpe)


def _walk_forward(runs: list[engine.Run], before: pd.Timestamp) -> float | None:
    """Each year, trade whichever parameter set looked best on all earlier years."""
    table = pd.concat([(r.net - r.rf).loc[: before - pd.Timedelta(days=1)] for r in runs], axis=1)
    years = sorted(set(table.index.year))
    if len(runs) < 3 or len(years) < 4:
        return None
    picked = []
    for y in years[2:]:
        past = table[table.index.year < y]
        best = int(np.argmax([stats.sharpe(past.iloc[:, i]) for i in range(len(runs))]))
        picked.append(table[table.index.year == y].iloc[:, best])
    return round(stats.sharpe(pd.concat(picked)), 3)


def _gate(name: str, status: str, value, needed: str, note: str = "") -> dict:
    return {"gate": name, "status": status, "value": value, "needed": needed, "note": note}


def _ok(passed: bool, otherwise: str = "fail") -> str:
    return "pass" if passed else otherwise


def in_sample(con, strategy_id: int) -> dict:
    """One logged trial on the development period. The holdout stays unread and unreported."""
    db.require_status(db.strategy(con, strategy_id), Status.RESEARCH_QUEUED)
    spec, source, key = _load(strategy_id)
    everything = _inputs(con, spec)
    split = _holdout_window(con, spec, everything.close.index)
    data = everything.until(split - pd.Timedelta(days=1))
    signal = engine.load_signal(source)
    bad = engine.lookahead_violations(signal, data, spec.params, spec.instruments, config("guardrails")["lookahead_checks"])
    if bad:
        raise DeskError("look-ahead detected, nothing was run:\n  " + "\n  ".join(bad))
    rates = engine.load_rates(spec.instruments, data.close.index)
    base = _run(signal, data, spec, spec.params, rates)
    own = stats.sharpe(base.net - base.rf)
    _log_trial(con, spec, key, "base", own)
    neighbours = []
    for n in spec.neighbours:
        run = _run(signal, data, spec, {**spec.params, **n}, rates)
        value = stats.sharpe(run.net - run.rf)
        _log_trial(con, spec, sha(key, json.dumps(n, sort_keys=True)), "neighbour", value)
        neighbours.append({"params": n, "sharpe": round(value, 3)})
    stressed = _run(signal, data, spec, spec.params, rates, config("guardrails")["cost_stress_multiple"])
    count = db.one(con, "SELECT COUNT(*) n FROM trials WHERE strategy_id=?", strategy_id)["n"]
    return {
        "strategy_id": strategy_id, "trial_hash": key, "trials_so_far": count, "holdout_starts": str(split.date()),
        "in_sample": stats.summary(base.net, base.rf), "sharpe_at_stressed_cost": round(stats.sharpe(stressed.net - stressed.rf), 3),
        "entries": base.entries, "annual_turnover": round(float(base.turnover.sum()) / (len(base.net) / stats.DAYS), 2),
        "neighbours": neighbours, "by_year": _by_year(base.net), "lookahead": "none found",
    }


def _by_year(net: pd.Series) -> dict:
    return {str(y): round(float((1 + r).prod() - 1), 4) for y, r in net.groupby(net.index.year)}


def _proxy_gate(spec: Spec, signal, data: engine.Data, rates, own: float) -> dict | None:
    """Re-price futures legs with ETFs, because free continuous contracts contain roll jumps."""
    futures = config("instruments")["futures"]
    legs = [t for t in spec.instruments if t in futures]
    if not legs:
        return None
    weights = engine.targets(signal, data, spec.params, spec.instruments)
    swap = {t: futures[t].get("proxy") for t in legs}
    proxies = market.prices([p for p in swap.values() if p])
    close = data.close[spec.instruments].copy()
    merged = pd.DataFrame(0.0, index=weights.index, columns=[])
    begin = data.close.index[0]
    for t in spec.instruments:
        name = swap.get(t) or t
        if name in proxies:
            close[name] = proxies[name]["close"].reindex(close.index).ffill(limit=5)
            begin = max(begin, close[name].first_valid_index())
        merged[name] = merged.get(name, 0.0) + weights[t]
    window = close.index[close.index >= begin]
    if len(window) < 2 * stats.DAYS:
        return _gate("Futures vs ETF check", "warn", None, "2+ years of ETF history", "ETF history is too short")
    def score(c, w):
        run = engine.simulate(c.loc[window], w.loc[window], rates, rebalance=spec.rebalance)
        return stats.sharpe(run.net - run.rf)

    alt, same = score(close, merged), score(data.close, weights)
    status = "fail" if same > 0.2 and alt < 0 else _ok(abs(alt - same) <= 0.35, "warn")
    return _gate("Futures vs ETF check", status, f"{same:.2f} vs {alt:.2f}", "Sharpe within 0.35",
                 "Same signal priced with ETFs, over the ETFs' history")


def holdout(con, strategy_id: int) -> dict:
    """Open the holdout once, apply every gate and store the verdict."""
    strat = db.strategy(con, strategy_id)
    db.require_status(strat, Status.RESEARCH_QUEUED)
    spec, source, key = _load(strategy_id)
    if not db.one(con, "SELECT id FROM trials WHERE strategy_id=? AND trial_hash=? AND kind='base'", strategy_id, key):
        raise DeskError("this exact spec and signal has no in-sample run; run `./desk qr run` again "
                        "(any edit to the spec, signal, rules or engine changes the hash)")
    opened = db.one(con, "SELECT COUNT(*) n FROM backtests WHERE strategy_id=? AND kind='holdout'", strategy_id)["n"]
    allowed = 1 + db.one(con, "SELECT COUNT(*) n FROM decisions WHERE strategy_id=? AND action='reopen_holdout'", strategy_id)["n"]
    if opened >= allowed:
        raise DeskError("the holdout has already been opened; only the PM can allow another look")

    g = config("guardrails")
    data = _inputs(con, spec)
    split = _holdout_window(con, spec, data.close.index)
    signal = engine.load_signal(source)
    bad = engine.lookahead_violations(signal, data, spec.params, spec.instruments, g["lookahead_checks"])
    rates = engine.load_rates(spec.instruments, data.close.index)
    run = _run(signal, data, spec, spec.params, rates)
    stressed = _run(signal, data, spec, spec.params, rates, g["cost_stress_multiple"])
    nearby = [_run(signal, data, spec, {**spec.params, **n}, rates) for n in spec.neighbours]

    before, after = slice(None, split - pd.Timedelta(days=1)), slice(split, None)
    ins, out = (stats.summary(run.net.loc[s], run.rf.loc[s]) for s in (before, after))
    whole = stats.summary(run.net, run.rf)
    excess = (run.net - run.rf).loc[before]
    trials = [t["sharpe"] for t in db.rows(con, "SELECT sharpe FROM trials WHERE strategy_id=?", strategy_id)]
    dsr = stats.deflated_sharpe(excess, trials)
    gross_exposure = run.positions.abs().sum(axis=1)
    trips = float(run.turnover.sum() / (2 * max(gross_exposure[gross_exposure > 0.01].mean(), 0.01)))
    trades = int(max(run.entries, trips))
    stressed_sharpe = stats.sharpe(stressed.net - stressed.rf)
    ratio = out["sharpe"] / ins["sharpe"] if ins["sharpe"] > 0 else 0.0

    gates = [
        _gate("No look-ahead", _ok(not bad), "clean" if not bad else bad[0], "past weights unchanged"),
        _gate("Holdout Sharpe", _ok(out["sharpe"] >= g["min_holdout_sharpe"]), out["sharpe"], f">= {g['min_holdout_sharpe']}"),
        _gate("Holdout vs in-sample", _ok(ratio >= g["min_holdout_to_insample"]), round(ratio, 2), f">= {g['min_holdout_to_insample']}"),
        _gate("Profitable at 2x costs", _ok(stressed_sharpe > 0), round(stressed_sharpe, 2), "Sharpe > 0"),
        _gate("Maximum drawdown", _ok(whole["max_drawdown"] <= g["max_drawdown"]), whole["max_drawdown"], f"<= {g['max_drawdown']}"),
        _gate("Enough trades", _ok(trades >= g["min_trades"]), trades, f">= {g['min_trades']}"),
        _gate("Deflated Sharpe", _ok(dsr >= g["min_deflated_sharpe"], "warn"), round(dsr, 3), f">= {g['min_deflated_sharpe']}",
              f"Adjusts for {len(trials)} trials"),
    ]
    if nearby:
        share = float(np.mean([stats.sharpe((r.net - r.rf).loc[before]) > 0 for r in nearby]))
        gates.append(_gate("Nearby parameters", _ok(share >= g["min_neighbours_profitable"]), round(share, 2),
                           f">= {g['min_neighbours_profitable']} profitable"))
    if proxy := _proxy_gate(spec, signal, data, rates, whole["sharpe"]):
        gates.append(proxy)
    stocks = [t for t in spec.instruments if market.asset_kind(t) == "stock"]
    if stocks:
        gates.append(_gate("Survivorship", "warn", f"{len(stocks)} stocks", "ETFs or delisting-aware data",
                           "Delisted companies are missing, which flatters results"))
    late = [m for m in data.macro if data.macro[m].first_valid_index() is None
            or data.macro[m].first_valid_index() > data.close.index[0] + pd.Timedelta(days=90)]
    if late:
        gates.append(_gate("Macro history", "warn", ", ".join(late), "covers the full test", "Series starts after the test does"))
    if any(m.get("provider") == "fred" and m["freq"] != "daily" for m in _specs(spec.macro)):
        gates.append(_gate("Revised data", "warn", "FRED", "original releases", "Uses revised figures, not first releases"))
    if opened:
        gates.append(_gate("Holdout reopened", "warn", opened + 1, "1 look", "Less reliable than a first look"))

    states = {x["status"] for x in gates}
    verdict = "FAIL" if "fail" in states else "PASS_WITH_CAVEATS" if "warn" in states else "PASS"
    bench = market.prices([spec.benchmark])[spec.benchmark]["close"].reindex(run.net.index).ffill().pct_change().fillna(0.0)
    cov = np.cov(run.net, bench)
    result = {
        "verdict": verdict, "gates": gates, "in_sample": ins, "holdout": out, "whole": whole, "holdout_starts": str(split.date()),
        "benchmark": {"ticker": spec.benchmark, **stats.summary(bench, run.rf), "beta": round(float(cov[0, 1] / cov[1, 1]), 2),
                      "correlation": round(float(np.corrcoef(run.net, bench)[0, 1]), 2)},
        "walk_forward_sharpe": _walk_forward([run, *nearby], split), "trials": len(trials), "entries": run.entries,
        "annual_turnover": round(float(run.turnover.sum()) / whole["years"], 2),
        "annual_cost_drag": round(float((run.gross - run.net).mean() * stats.DAYS), 4),
        "average_gross": round(float(gross_exposure.mean()), 2), "by_year": _by_year(run.net),
        "neighbours": [{"params": n, "sharpe": round(stats.sharpe(r.net - r.rf), 3)} for n, r in zip(spec.neighbours, nearby, strict=True)],
        "curve": _curve(run.net, bench), "spec": spec.model_dump(mode="json"),
        "hashes": {"trial": key, "engine": engine_hash(), "config": config_hash(), "data": _save(strategy_id, key, data, run)},
    }
    db.insert(con, "backtests", strategy_id=strategy_id, kind="holdout", trial_hash=key, verdict=verdict, result=result)
    db.set_status(con, strategy_id, Status.RESEARCHED)
    return result


def _specs(ids: list[str]) -> list[dict]:
    from pmdesk.settings import macro_series

    return [macro_series()[i] for i in ids]


def _curve(net: pd.Series, bench: pd.Series) -> dict:
    """Weekly points for the dashboard."""
    frame = pd.DataFrame({"s": (1 + net).cumprod(), "b": (1 + bench).cumprod(), "d": stats.drawdown(net)})
    weekly = frame.resample("W-FRI").last().dropna()
    return {"dates": [str(d.date()) for d in weekly.index], "strategy": weekly.s.round(4).tolist(),
            "benchmark": weekly.b.round(4).tolist(), "drawdown": weekly.d.round(4).tolist()}


def backtest_dir(strategy_id: int):
    path = data_dir() / "backtests" / str(strategy_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save(strategy_id: int, key: str, data: engine.Data, run: engine.Run) -> str:
    """Keep the exact inputs and daily output so the result can be reproduced."""
    folder = backtest_dir(strategy_id)
    wide = pd.concat({f: getattr(data, f) for f in ("close", "open", "high", "low", "volume", "macro")}, axis=1)
    wide.columns = [f"{a}|{b}" for a, b in wide.columns]
    wide.to_parquet(folder / f"{key[:12]}_inputs.parquet")
    daily = pd.DataFrame({"net": run.net, "rf": run.rf, "turnover": run.turnover}).join(run.positions)
    daily.to_parquet(folder / f"{key[:12]}_daily.parquet")
    daily.to_parquet(folder / "latest.parquet")
    return sha(pd.util.hash_pandas_object(wide, index=True).to_numpy().tobytes())


def conclude_fail(con, strategy_id: int, reason: str) -> dict:
    """Stop early when in-sample work shows no edge, leaving the holdout unopened."""
    db.require_status(db.strategy(con, strategy_id), Status.RESEARCH_QUEUED)
    if len(reason.strip()) < 20:
        raise DeskError("explain in a sentence or two why the idea does not work")
    trials = db.rows(con, "SELECT kind, sharpe FROM trials WHERE strategy_id=?", strategy_id)
    result = {"verdict": "FAIL", "gates": [], "stopped_early": reason, "trials": len(trials),
              "trial_sharpes": [t["sharpe"] for t in trials]}
    db.insert(con, "backtests", strategy_id=strategy_id, kind="stopped", trial_hash="", verdict="FAIL", result=result)
    db.set_status(con, strategy_id, Status.RESEARCHED)
    return result


def latest_targets(strategy_id: int) -> pd.Series:
    """Today's target weights from the accepted spec and signal."""
    spec, source, _ = _load(strategy_id)
    if spec.uses_quantmind:
        raise DeskError("refresh the strategy's news first; live targets for news strategies are not automated")
    data = engine.load_data(spec.instruments, spec.macro, spec.start, date.today() - timedelta(days=1))
    return engine.targets(engine.load_signal(source), data, spec.params, spec.instruments).iloc[-1]
