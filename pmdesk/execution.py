"""Can the strategy actually be traded at our size? Numbers here; the agent explains them."""

import pandas as pd

from pmdesk import db, sizing
from pmdesk.backtest import runner, stats
from pmdesk.data import market
from pmdesk.models import Spec, Status
from pmdesk.settings import DeskError, config


def sleeve_scale(daily: pd.DataFrame, average_gross: float) -> float:
    """Largest share of capital one strategy could receive under the risk and exposure limits."""
    m = config("mandate")
    vol = float(daily["net"].std() * stats.DAYS**0.5)
    return min(m["max_sleeve_risk"] * m["target_vol"] / max(vol, 1e-6), m["max_gross"] / max(average_gross, 0.01), 1.5)


def review(con, strategy_id: int) -> dict:
    strat = db.strategy(con, strategy_id)
    db.require_status(strat, Status.EXECUTION_QUEUED)
    test = db.one(con, "SELECT * FROM backtests WHERE strategy_id=? AND kind='holdout' ORDER BY id DESC LIMIT 1", strategy_id)
    if not test:
        raise DeskError("there is no completed backtest to review")
    r = test["result"]
    spec = Spec.model_validate(r["spec"])
    daily = pd.read_parquet(runner.backtest_dir(strategy_id) / "latest.parquet")
    capital = config("mandate")["notional_usd"] * sleeve_scale(daily, r["average_gross"])
    bars = market.prices(spec.instruments)
    legs, fails, conditions = [], [], []
    for t in spec.instruments:
        held = daily[t].abs()
        held = held[held > 0.005]
        if held.empty:
            continue
        price = float(bars[t]["close"].iloc[-1])
        leg = sizing.units(t, float(held.median()) * capital, price)
        shorted = bool((daily[t] < -0.005).any())
        turnover = bars[t]["close"] * bars[t]["volume"]
        adv = float(turnover.tail(60).median())
        if leg["kind"] == "future":
            adv *= config("instruments")["futures"][t]["mult"]
        # Yahoo carries no FX volume, and its continuous futures volume covers only the front contract.
        share = abs(leg["target_usd"]) / adv if leg["kind"] != "fx" and adv > 0 else None
        leg |= {"daily_dollar_volume": round(adv) if share is not None else None, "share_of_volume": round(share, 6) if share is not None else None,
                "shorted": shorted, "typical_weight": round(float(held.median()), 4)}
        if leg["units"] == 0:
            fails.append(f"{t}: one {leg['contract']} unit is ${leg['unit_value']:,.0f}, more than the typical ${leg['target_usd']:,.0f} position")
        elif leg["rounding_error"] > 0.25:
            conditions.append(f"{t}: whole units miss the target size by {leg['rounding_error']:.0%}")
        if share is not None and share > 0.05:
            fails.append(f"{t}: a typical trade is {share:.1%} of daily volume")
        elif share is not None and share > 0.01:
            conditions.append(f"{t}: a typical trade is {share:.1%} of daily volume; spread it over several days")
        elif share is None and leg["kind"] != "fx":
            conditions.append(f"{t}: no volume data, so check liquidity with the broker")
        if shorted and leg["kind"] in ("stock", "etf"):
            conditions.append(f"{t}: confirm shares can be borrowed, and at what rate")
        if leg["kind"] == "future":
            conditions.append(f"{t}: roll {config('instruments')['futures'][t]['rolls']} times a year; confirm current margin")
        legs.append(leg)
    if not legs:
        raise DeskError("the backtest never held a meaningful position")
    gross_return = r["whole"]["annual_return"] + r["annual_cost_drag"]
    drag = r["annual_cost_drag"] / gross_return if gross_return > 0 else 1.0
    if drag > 0.5:
        fails.append(f"costs take {drag:.0%} of the return before costs")
    elif drag > 0.25:
        conditions.append(f"costs take {drag:.0%} of the return before costs; trade less often if possible")
    margin = sum(x["margin_usd"] for x in legs)
    if margin > 0.5 * capital:
        conditions.append(f"margin needs about ${margin:,.0f} if every leg is on at once")
    volumes = [x["daily_dollar_volume"] / max(x["typical_weight"], 0.005) for x in legs if x["daily_dollar_volume"]]
    result = {
        "verdict": "NOT_EXECUTABLE" if fails else "CONDITIONAL" if conditions else "EXECUTABLE",
        "sleeve_capital": round(capital), "legs": legs, "failures": fails, "conditions": conditions,
        "annual_turnover": r["annual_turnover"], "annual_cost_drag": r["annual_cost_drag"], "cost_share_of_return": round(drag, 3),
        "estimated_margin": round(margin), "capacity_usd": round(0.01 * min(volumes)) if volumes else None,
        "timing": "Signal after one US close, order at or near the next close.",
    }
    db.insert(con, "execution_reviews", strategy_id=strategy_id, verdict=result["verdict"], result=result)
    db.set_status(con, strategy_id, Status.EXECUTION_REVIEWED)
    return result
