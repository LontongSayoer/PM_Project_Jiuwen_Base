"""Offline fixtures: synthetic prices and rates, and a throwaway desk home for every test."""

import numpy as np
import pandas as pd
import pytest
import yaml

from pmdesk import db, decisions, novelty
from pmdesk.data import market
from pmdesk.models import Proposal
from pmdesk.settings import strategy_dir

DAYS = pd.bdate_range("2008-01-01", "2026-06-30")


def bars(close: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 5e7})


@pytest.fixture(autouse=True)
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("PMDESK_HOME", str(tmp_path))
    rng = np.random.default_rng(7)
    names = ["SPY", "TLT", "GLD", "HYG", "IEF", "QQQ", "^GSPC", "^TNX", "DX-Y.NYB", "CL=F", "GC=F", "^VIX", "ES=F"]
    table = {t: bars(pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(DAYS)))), DAYS)) for t in names}
    monkeypatch.setattr(market, "prices", lambda tickers, include_today=False: {t: table[t] for t in tickers})
    monkeypatch.setattr(market, "fred", lambda code: pd.Series(2.0, DAYS))
    return table


def proposal(**over) -> dict:
    base = {
        "title": "Treasury trend following after Fed pivots",
        "thesis": "Bond investors adjust slowly to new policy information, so Treasury prices keep drifting in the direction of the last "
                  "three months once the Federal Reserve changes course.",
        "why_now": "The Federal Reserve has just changed direction and positioning data show investors are still catching up.",
        "signal_rules": "Hold TLT when its three-month return is positive, otherwise hold cash. Review every month end.",
        "fingerprint": {"asset_class": "rates", "signal_family": "momentum", "driver": "Slow investor reaction to central bank policy changes",
                        "instruments": ["TLT"], "horizon": "months", "direction": "long"},
        "risks": ["Sharp reversals", "Inflation shock"], "falsifier": "Trend returns vanish after policy turning points",
        "difference_from_nearest": "First idea recorded on the desk",
        "assumptions": [{"text": "Yields keep trending", "evidence": "Past studies",
                         "trigger": {"series": "DGS10", "op": "<", "value": 6, "watch": 5.5}}],
        "sources": [{"title": "Study", "url": "https://example.com", "available_at": "2020-01-01"}],
    }
    finger = base["fingerprint"] | over.pop("fingerprint", {})
    return base | over | {"fingerprint": finger}


SIGNAL = """
import pandas as pd

def signal(data, params):
    mom = data.close.pct_change(params["days"])
    return (mom > 0).astype(float) * 0.5
"""


@pytest.fixture
def researched():
    """Create a strategy queued for research with a spec and signal on disk; returns a factory."""

    def make(signal: str = SIGNAL, **spec) -> int:
        with db.connect() as con:
            sid = novelty.submit(con, "analyst-macro", Proposal.model_validate(proposal()))["strategy_id"]
            decisions.decide(con, sid, "research")
        write(sid, signal, **spec)
        return sid

    return make


def write(sid: int, signal: str = SIGNAL, **spec) -> None:
    body = {"strategy_id": sid, "hypothesis": "Treasury prices trend after policy changes, so follow them.", "instruments": ["TLT"],
            "start": "2008-01-01", "end": "2026-05-29", "params": {"days": 60}, "neighbours": [{"days": d} for d in (40, 50, 70, 80)],
            "quantmind_reason": "Price-only strategy"} | spec
    folder = strategy_dir(sid)
    (folder / "spec.yaml").write_text(yaml.safe_dump(body))
    (folder / "signal.py").write_text(signal)
