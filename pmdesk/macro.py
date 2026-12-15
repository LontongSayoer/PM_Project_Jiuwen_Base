"""Daily macro board: what changed, how unusual it is, and what it means for our holdings."""

import numpy as np
import pandas as pd

from pmdesk import db, portfolio
from pmdesk.data import market
from pmdesk.settings import DeskError, config, macro_series

STALE_DAYS = {"daily": 6, "weekly": 16, "monthly": 100, "quarterly": 200}
STEP = {"daily": (1, 5, 21), "weekly": (1, 1, 4), "monthly": (1, 1, 1), "quarterly": (1, 1, 1)}

# Market-priced factors, all available the same day. `diff` factors move in points, the rest in returns.
FACTORS = {"equities": "^GSPC", "rates_10y": "^TNX", "dollar": "DX-Y.NYB", "oil": "CL=F", "gold": "GC=F", "vix": "^VIX", "credit": "HYG"}
DIFF = {"rates_10y", "vix"}
SCENARIOS = [
    {"name": "Equity selloff", "shock": {"equities": -0.15, "vix": 18.0}},
    {"name": "Rates up 1 point", "shock": {"rates_10y": 1.0}},
    {"name": "Rates down 1 point", "shock": {"rates_10y": -1.0}},
    {"name": "Dollar up 6%", "shock": {"dollar": 0.06}},
    {"name": "Oil up 30%", "shock": {"oil": 0.30}},
    {"name": "Credit stress", "shock": {"credit": -0.08, "equities": -0.10}},
]


def reading(spec: dict, s: pd.Series, today: pd.Timestamp) -> dict:
    """Latest value, changes and how unusual the latest change is."""
    base = {k: spec[k] for k in ("id", "name", "group", "unit", "freq", "why", "watch", "tv", "embed")}
    if s.empty:
        return base | {"value": None, "date": None, "state": "missing"}
    moves = s.pct_change() * 100 if spec["unit"] == "price" else s.diff()
    moves = moves.replace([np.inf, -np.inf], np.nan).dropna()
    one, week, month = STEP[spec["freq"]]

    def change(n: int) -> float | None:
        if len(s) <= n or (spec["unit"] == "price" and s.iloc[-1 - n] == 0):
            return None
        old, new = s.iloc[-1 - n], s.iloc[-1]
        return round(float((new / old - 1) * 100 if spec["unit"] == "price" else new - old), 4)

    window = moves.iloc[:-1].tail({"daily": 504, "weekly": 156, "monthly": 60, "quarterly": 40}[spec["freq"]])
    sd = float(window.std()) if len(window) > 20 else 0.0
    age = (today - s.index[-1]).days
    return base | {
        "value": round(float(s.iloc[-1]), 4), "date": str(s.index[-1].date()), "age_days": age,
        "state": "stale" if age > STALE_DAYS[spec["freq"]] else "ok", "chg_1d": change(one), "chg_1w": change(week), "chg_1m": change(month),
        "z": round(float((moves.iloc[-1] - window.mean()) / sd), 2) if sd > 1e-9 and len(moves) else None,
        "spark": [round(float(x), 4) for x in s.tail(60)],
    }


def factor_moves(include_today: bool = False) -> pd.DataFrame:
    bars = market.prices([*FACTORS.values(), "IEF"], include_today=include_today)
    level = pd.DataFrame({k: bars[t]["close"] for k, t in FACTORS.items()}).ffill(limit=5)
    ief = bars["IEF"]["close"]
    level, ief = level.loc[ief.index], ief
    moves = pd.DataFrame({k: level[k].diff() if k in DIFF else level[k].pct_change() for k in FACTORS})
    moves["credit"] -= ief.pct_change()  # junk bonds relative to Treasuries
    return moves.dropna()


def sensitivities(returns: pd.DataFrame, moves: pd.DataFrame) -> pd.DataFrame:
    """Ridge regression of daily returns on factor moves over three years. Rows: assets; columns: factors."""
    joined = moves.join(returns, how="inner").tail(756)
    scale = joined[moves.columns].std()
    x = ((joined[moves.columns] - joined[moves.columns].mean()) / scale).to_numpy()
    out = {}
    for asset in returns.columns:
        y = joined[asset].fillna(0.0)
        beta = np.linalg.solve(x.T @ x + 0.02 * len(x) * np.eye(x.shape[1]), x.T @ (y - y.mean()).to_numpy())
        out[asset] = beta / scale.to_numpy()
    return pd.DataFrame(out, index=moves.columns).T


def stress(exposure: pd.Series, moves: pd.DataFrame) -> list[dict]:
    """Scenario losses. Factors not shocked move by their usual co-movement with those that are.

    Adapted from `check` in news_pipeline/risk_analysis.py.
    """
    cov = moves.tail(756).cov()
    out = []
    for sc in SCENARIOS:
        hit = list(sc["shock"])
        other = [f for f in cov.index if f not in hit]
        vec = np.array([sc["shock"][f] for f in hit])
        full = pd.Series(0.0, index=cov.index)
        full[hit] = vec
        full[other] = cov.loc[other, hit].to_numpy() @ np.linalg.solve(cov.loc[hit, hit].to_numpy(), vec)
        out.append({"name": sc["name"], "impact": round(float(exposure @ full), 4)})
    return out


def book_risk(weights: dict[str, float]) -> dict:
    """Sensitivities, the latest day's estimated effect, and scenarios for a set of weights."""
    if not weights:
        return {"exposure": {}, "latest_impact": 0.0, "by_factor": {}, "stress": []}
    from pmdesk.backtest.engine import asset_returns

    moves = factor_moves()
    bars = market.prices(list(weights))
    close = pd.DataFrame({t: bars[t]["close"] for t in weights}).reindex(moves.index).ffill(limit=5)
    exposure = sensitivities(asset_returns(close), moves).T @ pd.Series(weights)
    latest = exposure * moves.iloc[-1]
    return {"exposure": exposure.round(4).to_dict(), "latest_impact": round(float(latest.sum()), 5),
            "latest_date": str(moves.index[-1].date()), "by_factor": latest.round(5).to_dict(), "stress": stress(exposure, moves)}


def check_assumptions(con, readings: dict[str, dict]) -> list[dict]:
    """Update every open strategy's assumptions and return those on WATCH or BROKEN."""
    flagged = []
    sql = ("SELECT a.*, s.title, s.status AS stage FROM assumptions a JOIN strategies s ON s.id=a.strategy_id "
           "WHERE s.status NOT IN ('REJECTED','RETIRED') AND a.trigger IS NOT NULL")
    for a in db.rows(con, sql):
        t = a["trigger"]
        r = readings.get(t["series"], {})
        value = r.get("value" if t["measure"] == "level" else t["measure"])
        if value is None:
            state = "UNKNOWN"
        else:
            sign = 1 if t["op"] == ">" else -1
            near = t["watch"] if t["watch"] is not None else t["value"]
            state = "BROKEN" if sign * (value - t["value"]) <= 0 else "WATCH" if sign * (value - near) <= 0 else "HOLDING"
        con.execute("UPDATE assumptions SET status=?, checked_at=?, last_value=? WHERE id=?", (state, db.now(), value, a["id"]))
        if state != "HOLDING":
            flagged.append({"strategy_id": a["strategy_id"], "title": a["title"], "stage": a["stage"], "assumption": a["text"], "state": state,
                            "rule": f"{t['series']} {t['measure']} {t['op']} {t['value']:g}", "value": value, "was": a["status"]})
    return flagged


def prefetch() -> None:
    """Download everything before the database is locked, so the dashboard stays responsive."""
    specs = macro_series().values()
    spots = [f["spot"] for t, f in config("instruments")["fx"].items() if any(s["code"] == t for s in specs)]
    market.prefetch([s["code"] for s in specs if s["provider"] == "fred"] + spots,
                    [s["code"] for s in specs if s["provider"] == "yahoo"] + [*FACTORS.values(), "IEF"])


def snapshot(con) -> dict:
    """Build and store today's board."""
    manual = db.rows(con, "SELECT * FROM macro_manual")
    today = pd.Timestamp(market.us_today())
    specs = macro_series()
    readings, errors = {}, []
    for sid, spec in specs.items():
        try:
            readings[sid] = reading(spec, market.macro_history(sid, manual, include_today=True), today)
        except DeskError as exc:
            errors.append(str(exc))
            readings[sid] = reading(spec, pd.Series(dtype=float), today)
    sources = {m["series"]: m["source"] for m in sorted(manual, key=lambda m: m["obs_date"])}
    for sid, url in sources.items():
        readings[sid]["source"] = url
    book = portfolio.mark(con)
    risk = book_risk(book["weights"])
    flagged = check_assumptions(con, readings)
    reasons, level = [], "OK"

    def raise_to(new: str, why: str):
        nonlocal level
        reasons.append(f"{new}: {why}")
        level = max(level, new, key=["OK", "WATCH", "ACT"].index)

    for f in flagged:
        if f["state"] == "BROKEN":
            raise_to("ACT" if f["stage"] == "LIVE" else "WATCH", f"strategy {f['strategy_id']} assumption broken: {f['rule']} (now {f['value']})")
        elif f["state"] == "WATCH" and f["stage"] == "LIVE":
            raise_to("WATCH", f"strategy {f['strategy_id']} assumption is close to breaking: {f['rule']} (now {f['value']})")
    moved = portfolio.drift(con, book)
    if moved:
        names = ", ".join(f"{d['ticker']} (hold {d['held']:.0%}, signal says {d['wanted']:.0%})" for d in moved[:5])
        raise_to("WATCH", f"live signals have moved away from holdings: {names}. Say \"portfolio\" in Jiuwen to rebalance")
    limit = config("mandate")["max_stress_loss"]
    for s in risk["stress"]:
        if s["impact"] < -limit:
            raise_to("ACT", f"{s['name']} would cost {-s['impact']:.1%}, above the {limit:.0%} limit")
    last = db.one(con, "SELECT result FROM macro_snapshots WHERE substr(created_at,1,10)<? ORDER BY id DESC LIMIT 1", db.now()[:10])
    seen = {r["id"]: r["date"] for r in last["result"]["readings"]} if last else {}

    def is_news(r: dict) -> bool:
        """Slow series stay on the board for weeks; only count them the day a figure is new."""
        return r["date"] != seen[r["id"]] if r["id"] in seen else r["freq"] == "daily"

    big = [r for r in readings.values() if r["state"] == "ok" and r.get("z") is not None and abs(r["z"]) >= 2 and is_news(r)]
    big.sort(key=lambda r: -abs(r["z"]))
    if big:
        raise_to("WATCH", "unusual moves in " + ", ".join(f"{r['name']} ({r['z']:+.1f} sd)" for r in big[:6]))
    result = {"status": level, "reasons": reasons, "readings": list(readings.values()), "unusual": [r["id"] for r in big],
              "needs_lookup": [r["id"] for r in readings.values() if r["state"] != "ok"], "errors": errors,
              "book": book, "risk": risk, "assumptions": flagged, "drift": moved}
    result["id"] = db.insert(con, "macro_snapshots", status=level, result=result)
    return result


def set_manual(con, series: str, value: float, obs_date: str, source: str) -> None:
    """Record a sourced reading for an indicator with no free feed."""
    if series not in macro_series():
        raise DeskError(f"unknown series {series}")
    if not source.startswith("http"):
        raise DeskError("a manual reading needs the URL it came from")
    if pd.Timestamp(obs_date) > pd.Timestamp(market.us_today()) + pd.Timedelta(days=1):
        raise DeskError("observation date is in the future")
    con.execute("INSERT OR REPLACE INTO macro_manual VALUES(?,?,?,?,?)", (series, obs_date, value, source, db.now()))
