"""Converts dollar targets into tradable units: whole shares, whole contracts, 1,000s of FX."""

import math

from pmdesk.data import market
from pmdesk.settings import config


def units(ticker: str, usd: float, price: float) -> dict:
    """Nearest tradable size for a signed dollar exposure, using micro contracts where they exist."""
    kind = market.asset_kind(ticker)
    contract, step = ticker, price
    if kind == "future":
        spec = config("instruments")["futures"][ticker]
        small = spec.get("micro") or {"name": ticker, "mult": spec["mult"]}
        contract, mult = small["name"], small["mult"]
        step = price * mult
        margin = spec["margin"] * mult / spec["mult"]
    elif kind == "fx":
        step, margin = (1000.0 if ticker.startswith("USD") else 1000.0 * price), 0.0
        margin = step * 0.05
    else:
        margin = step * 0.5
    count = math.copysign(math.floor(abs(usd) / step + 0.5), usd) if step > 0 else 0.0
    count = count or 0.0
    actual = count * step
    return {"ticker": ticker, "kind": kind, "contract": contract, "price": round(price, 4), "unit_value": round(step, 2),
            "units": count, "target_usd": round(usd, 2), "actual_usd": round(actual, 2),
            "rounding_error": round(abs(actual - usd) / abs(usd), 4) if usd else 0.0, "margin_usd": round(abs(count) * margin, 2)}
