"""Paper portfolio: marking to market, and sizing approved strategies."""

import cvxpy as cp
import numpy as np
import pandas as pd

from pmdesk import db, sizing
from pmdesk.backtest import runner, stats
from pmdesk.backtest.engine import asset_returns
from pmdesk.data import market
from pmdesk.models import Status
from pmdesk.settings import DeskError, config


def mark(con) -> dict:
    """Value the holdings at the last completed close, using total returns since each was last marked."""
    h = db.current_holdings(con)
    value, weights, lines = h["nav"], {}, []
    if h["positions"]:
        bars = market.prices(list(h["positions"]))
        for t, p in h["positions"].items():
            close = bars[t]["close"]
            path = asset_returns(close.to_frame(t))[t]
            growth = float((1 + path[path.index > pd.Timestamp(p["marked_on"])]).prod())
            pnl = p["usd"] * (growth - 1)
            value += pnl
            lines.append({"ticker": t, "contract": p["contract"], "units": p["units"], "entry_usd": p["usd"], "usd": round(p["usd"] * growth, 2),
                          "price": round(float(close.iloc[-1]), 4), "pnl": round(pnl, 2), "as_of": str(close.index[-1].date())})
        weights = {x["ticker"]: round(x["usd"] / value, 5) for x in lines}
    start = config("mandate")["notional_usd"]
    return {"nav": round(value, 2), "total_return": round(value / start - 1, 5), "positions": lines, "weights": weights,
            "gross": round(sum(abs(w) for w in weights.values()), 4)}


def drift(con, book: dict) -> list[dict]:
    """Where holdings no longer match what the live strategies' signals ask for today."""
    live = [s["id"] for s in db.rows(con, "SELECT id FROM strategies WHERE status='LIVE'")]
    last = db.one(con, "SELECT result FROM portfolio_proposals WHERE status='ACCEPTED' ORDER BY id DESC LIMIT 1")
    if not last:
        return []
    share = {s["id"]: s["allocation"] for s in last["result"]["strategies"]}
    want: dict[str, float] = {}
    for i in live:
        for t, w in runner.latest_targets(i).items():
            want[t] = want.get(t, 0.0) + share.get(i, 0.0) * float(w)
    out = []
    for t in sorted(set(want) | set(book["weights"])):
        gap = want.get(t, 0.0) - book["weights"].get(t, 0.0)
        if abs(gap) >= 0.02:
            out.append({"ticker": t, "held": round(book["weights"].get(t, 0.0), 4), "wanted": round(want.get(t, 0.0), 4)})
    return out


def shrunk_covariance(x: np.ndarray) -> np.ndarray:
    """Ledoit-Wolf shrinkage toward the identity, from news_pipeline/risk_analysis.py."""
    n, p = x.shape
    s = x.T @ x / n
    mu = np.trace(s) / p
    delta = ((s - mu * np.eye(p)) ** 2).sum() / p
    x2 = x**2
    beta = min(((x2.T @ x2) / n - s**2).sum() / (p * n), delta)
    k = 0.0 if delta == 0 else beta / delta
    return (1 - k) * s + k * mu * np.eye(p)


def optimise(excess: pd.DataFrame, expected: np.ndarray, peak_gross: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Highest expected return within the volatility, exposure and per-strategy risk limits.

    Args:
        excess: daily excess returns, one column per strategy.
        expected: expected annual excess return per strategy.
        peak_gross: the largest exposure each strategy has ever held at 100% allocation. Using the peak, not
            today's, keeps the book inside the limit when a strategy that is flat today switches on.
    """
    m = config("mandate")
    vols = excess.std().to_numpy() * np.sqrt(stats.DAYS)
    scaled = (excess - excess.mean()).to_numpy() / excess.std().to_numpy()
    corr = shrunk_covariance(scaled)  # shrink correlations, keep each strategy's own volatility
    corr = corr / np.sqrt(np.outer(np.diag(corr), np.diag(corr)))
    cov = corr * np.outer(vols, vols)
    w = cp.Variable(len(vols), nonneg=True)
    root = np.linalg.cholesky(cov + 1e-10 * np.eye(len(vols)))
    cons = [cp.norm(root.T @ w, 2) <= m["target_vol"], cp.multiply(vols, w) <= m["max_sleeve_risk"] * m["target_vol"],
            np.maximum(peak_gross, 0.01) @ w <= m["max_gross"], w <= m["max_gross"]]
    problem = cp.Problem(cp.Maximize(expected @ w), cons)
    problem.solve()
    if problem.status not in ("optimal", "optimal_inaccurate"):
        raise DeskError(f"the optimizer found no valid portfolio ({problem.status})")
    return np.maximum(w.value, 0.0), cov


def propose(con) -> dict:
    """Size all approved and live strategies together. Changes nothing until the PM accepts."""
    from pmdesk import macro

    strats = db.rows(con, "SELECT * FROM strategies WHERE status IN ('APPROVED','LIVE') ORDER BY id")
    retired = db.one(con, "SELECT COUNT(*) n FROM strategies WHERE status='RETIRED'")["n"]
    if not strats and not retired:
        raise DeskError("no approved strategies yet")
    book = mark(con)
    ids = [s["id"] for s in strats]
    if strats:
        series, expected, peaks = {}, [], []
        for s in strats:
            r = db.one(con, "SELECT result FROM backtests WHERE strategy_id=? AND kind='holdout' ORDER BY id DESC LIMIT 1", s["id"])["result"]
            daily = pd.read_parquet(runner.backtest_dir(s["id"]) / "latest.parquet")
            series[s["id"]] = daily["net"] - daily["rf"]
            peaks.append(float(daily.drop(columns=["net", "rf", "turnover"]).abs().sum(axis=1).max()))
            # Half of the weaker Sharpe: backtests overstate what comes next.
            cautious = 0.5 * min(r["in_sample"]["sharpe"], r["holdout"]["sharpe"])
            expected.append(max(cautious, 0.0) * series[s["id"]].std() * np.sqrt(stats.DAYS))
        excess = pd.DataFrame(series).dropna()
        if len(excess) < stats.DAYS:
            raise DeskError("the approved strategies share less than a year of history")
        tgt = pd.DataFrame({i: runner.latest_targets(i) for i in ids}).fillna(0.0)
        alloc, cov = optimise(excess, np.array(expected), np.array(peaks))
        weights = tgt @ alloc
        vol = float(np.sqrt(alloc @ cov @ alloc))
        combined = excess @ alloc
        corr = excess.corr().round(2)
    else:
        alloc, expected, weights, vol, combined, corr = np.array([]), [], pd.Series(dtype=float), 0.0, pd.Series(dtype=float), pd.DataFrame()
    names = [t for t, w in weights.items() if abs(w) > 1e-4]
    bars = market.prices(names) if names else {}
    orders = [sizing.units(t, float(weights[t]) * book["nav"], float(bars[t]["close"].iloc[-1])) for t in names]
    held = {p["ticker"]: p["usd"] for p in book["positions"]}
    bps = config("costs")["trade_bps"]
    changes = []
    for t in sorted(set(names) | set(held)):
        now = held.get(t, 0.0)
        new = next((o["actual_usd"] for o in orders if o["ticker"] == t), 0.0)
        changes.append({"ticker": t, "now_usd": round(now, 2), "new_usd": new, "trade_usd": round(new - now, 2),
                        "cost_usd": round(abs(new - now) * bps[market.asset_kind(t)] * 1e-4, 2)})
    after = {o["ticker"]: o["actual_usd"] / book["nav"] for o in orders if o["units"]}
    risk_now, risk_new = macro.book_risk(book["weights"]), macro.book_risk(after)
    result = {
        "strategies": [{"id": s["id"], "title": s["title"], "status": s["status"], "allocation": round(float(a), 4),
                        "expected_excess": round(float(e), 4), "standalone_vol": round(float(a * series[s["id"]].std() * np.sqrt(stats.DAYS)), 4)}
                       for s, a, e in zip(strats, alloc, expected, strict=True)],
        "correlations": {str(k): v for k, v in corr.to_dict().items()}, "orders": orders, "changes": changes,
        "trading_cost_usd": round(sum(c["cost_usd"] for c in changes), 2),
        "before": {"gross": book["gross"], "stress": risk_now["stress"], "exposure": risk_now["exposure"]},
        "after": {"gross": round(sum(abs(v) for v in after.values()), 4), "modelled_vol": round(vol, 4),
                  "peak_gross": round(float(np.dot(alloc, peaks)), 4) if strats else 0.0,
                  "historical_drawdown": round(float(-stats.drawdown(combined).min()), 4) if len(combined) else 0.0,
                  "expected_excess": round(float(np.dot(alloc, expected)), 4), "stress": risk_new["stress"], "exposure": risk_new["exposure"]},
        "nav": book["nav"], "priced_on": str(max((b.index[-1] for b in bars.values()), default=pd.Timestamp(market.us_today())).date()),
    }
    con.execute("UPDATE portfolio_proposals SET status='SUPERSEDED' WHERE status='PENDING'")
    result["id"] = db.insert(con, "portfolio_proposals", status="PENDING", result=result)
    return result


def decide(con, portfolio_id: int, accept: bool, reason: str = "", via: str = "cli") -> dict:
    """The PM accepts (paper positions change) or rejects a proposed portfolio."""
    p = db.one(con, "SELECT * FROM portfolio_proposals WHERE id=?", portfolio_id)
    if not p:
        raise DeskError(f"no portfolio proposal {portfolio_id}")
    if p["status"] != "PENDING":
        raise DeskError(f"portfolio {portfolio_id} is {p['status']}")
    if not accept and len(reason.strip()) < 5:
        raise DeskError("rejecting a portfolio needs a reason")
    r = p["result"]
    if accept:
        for s in r["strategies"]:
            if db.strategy(con, s["id"])["status"] not in (Status.APPROVED, Status.LIVE):
                raise DeskError(f"strategy {s['id']} changed since this proposal; ask for a new one")
        book = mark(con)
        cost = sum(abs(c["trade_usd"]) and c["cost_usd"] for c in r["changes"])
        nav = book["nav"] - cost
        positions = {o["ticker"]: {"contract": o["contract"], "units": o["units"], "usd": o["actual_usd"], "price": o["price"],
                                   "marked_on": r["priced_on"]} for o in r["orders"] if o["units"]}
        funded = sum(o["actual_usd"] for o in r["orders"] if o["kind"] in ("stock", "etf"))
        db.insert(con, "holdings", portfolio_id=portfolio_id, cash=round(nav - funded, 2), nav=round(nav, 2), positions=positions)
        for s in r["strategies"]:
            db.set_status(con, s["id"], Status.LIVE)
    status = "ACCEPTED" if accept else "REJECTED"
    con.execute("UPDATE portfolio_proposals SET status=? WHERE id=?", (status, portfolio_id))
    db.insert(con, "decisions", portfolio_id=portfolio_id, action=f"portfolio_{'accept' if accept else 'reject'}", reason=reason.strip(),
              stage="PORTFOLIO", via=via)
    return {"portfolio_id": portfolio_id, "status": status}
