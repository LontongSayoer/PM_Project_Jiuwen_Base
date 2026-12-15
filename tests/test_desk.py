import numpy as np
import pandas as pd
import pytest
from conftest import proposal
from pydantic import ValidationError

from pmdesk import db, decisions, execution, macro, memory, novelty, portfolio
from pmdesk.backtest import runner
from pmdesk.models import Proposal
from pmdesk.settings import DeskError, memory_dir

REWORDED = proposal(
    title="Riding bond momentum when the Fed changes its stance",
    thesis="Fixed-income markets digest monetary policy shifts gradually. Long-dated government debt therefore continues moving the way it "
           "has over the past quarter after the central bank turns.",
    signal_rules="Buy VGLT whenever its 60-day performance is above zero; move to T-bills when it is not. Rebalance monthly.",
    fingerprint={"instruments": ["VGLT"], "driver": "Gradual adjustment of bond investors to monetary policy shifts"})
DIFFERENT = [
    proposal(title="Short volatility spike reversion in equities", thesis="Implied volatility overshoots after sharp selloffs because hedgers pay "
             "any price for protection, so equity exposure bought into extreme VIX readings earns a premium.",
             signal_rules="Buy SPY when VIX closes above 30 and falls two days running; exit after ten sessions.",
             fingerprint={"asset_class": "etf", "signal_family": "mean_reversion", "driver": "Hedging demand overshoots in a panic",
                          "instruments": ["SPY"], "horizon": "weeks"}),
    proposal(title="Commodity roll-yield carry basket", thesis="Producers hedge forward output, leaving backwardated commodities priced below "
             "expected spot, which pays investors who hold them relative to those in contango.",
             signal_rules="Each month go long the commodities with the steepest backwardation and short the steepest contango.",
             fingerprint={"asset_class": "commodity", "signal_family": "carry", "driver": "Producer hedging pressure pays a premium",
                          "instruments": ["CL=F", "GC=F", "HG=F"], "direction": "long_short"}),
    proposal(title="Pre-FOMC drift in stocks", thesis="Equities have tended to rise in the day before scheduled Federal Reserve announcements as "
             "uncertainty premium is earned by those who hold through the event window.",
             signal_rules="Hold SPY from the close two days before each scheduled FOMC decision until the decision day close.",
             fingerprint={"asset_class": "etf", "signal_family": "event", "driver": "Compensation for announcement uncertainty",
                          "instruments": ["SPY"], "horizon": "days"}),
]


def submit(body, analyst="analyst-macro"):
    with db.connect() as con:
        return novelty.submit(con, analyst, Proposal.model_validate(body))


def decide(sid, action, reason=""):
    with db.connect() as con:
        return decisions.decide(con, sid, action, reason)


def test_reworded_rejected_idea_is_refused_with_the_reason():
    sid = submit(proposal())["strategy_id"]
    decide(sid, "reject", "Too crowded after the pivot")
    out = submit(REWORDED, "analyst-systematic")
    assert out["outcome"] == "refused"
    assert out["nearest"]["id"] == sid and out["nearest"]["rejection_reason"] == "Too crowded after the pivot"


def test_relabelled_idea_is_flagged_to_the_pm():
    submit(proposal())
    out = submit(REWORDED | {"fingerprint": REWORDED["fingerprint"] | {"signal_family": "macro_regime", "horizon": "quarters"}})
    assert out["outcome"] in ("borderline", "refused")


def test_different_ideas_are_accepted():
    submit(proposal())
    assert [submit(d)["outcome"] for d in DIFFERENT] == ["novel"] * 3


def test_attempts_run_out():
    submit(proposal())
    for _ in range(3):
        assert submit(REWORDED)["outcome"] == "refused"
    with pytest.raises(DeskError, match="no novel idea today"):
        submit(DIFFERENT[0])


def test_proposal_needs_a_measurable_assumption():
    with pytest.raises(ValidationError, match="measurable"):
        Proposal.model_validate(proposal(assumptions=[{"text": "It keeps working", "evidence": "belief"}]))
    with pytest.raises(ValidationError):
        Proposal.model_validate(proposal(surprise="extra field"))


def test_rejection_needs_a_reason_and_steps_cannot_be_skipped():
    sid = submit(proposal())["strategy_id"]
    with pytest.raises(DeskError, match="reason"):
        decide(sid, "reject", " ")
    with pytest.raises(DeskError, match="needs"):
        decide(sid, "approve")


def test_memory_folder_records_the_reason():
    sid = submit(proposal())["strategy_id"]
    decide(sid, "reject", "Too crowded")
    with db.connect() as con:
        memory.export(con)
    assert "Too crowded" in (memory_dir() / "strategy_log.md").read_text()
    assert "DGS10 level < 6" in (memory_dir() / "assumptions" / f"{sid}.md").read_text()


@pytest.mark.parametrize("value,state", [(4.0, None), (5.8, "WATCH"), (6.2, "BROKEN")])
def test_assumption_states(value, state):
    submit(proposal())
    with db.connect() as con:
        flagged = macro.check_assumptions(con, {"DGS10": {"value": value}})
    assert (flagged[0]["state"] if flagged else None) == state


def test_optimiser_respects_every_limit():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2015-01-01", periods=2000)
    excess = pd.DataFrame(rng.normal(0.0005, [0.004, 0.01, 0.02, 0.006, 0.006], (2000, 5)), idx)
    peaks = np.array([1.5, 1.0, 1.0, 1.5, 1.0])
    w, cov = portfolio.optimise(excess, np.full(5, 0.05), peaks)
    vols = excess.std().to_numpy() * 252**0.5
    assert np.sqrt(w @ cov @ w) <= 0.1001 and (vols * w <= 0.02501).all() and peaks @ w <= 1.5001


def test_full_path_to_live_portfolio(researched, desk):
    sid = researched()
    with db.connect() as con:
        runner.in_sample(con, sid)
        runner.holdout(con, sid)
        # Random prices rarely pass, so the PM overrules here.
        decisions.decide(con, sid, "execution", "overrule for the test")
        assert execution.review(con, sid)["legs"]
        decisions.decide(con, sid, "approve", "overrule for the test")
        prop = portfolio.propose(con)
        assert portfolio.mark(con)["positions"] == []  # nothing moves before the PM accepts
        portfolio.decide(con, prop["id"], True)
        assert db.strategy(con, sid)["status"] == "LIVE"
        book = portfolio.mark(con)
        held = portfolio.drift(con, book)
        assert all(abs(d["held"] - d["wanted"]) < 0.02 for d in held) and not held  # just rebalanced
        assert portfolio.drift(con, book | {"weights": {"GLD": 0.3}})[0]["ticker"] == "GLD"
        assert book["gross"] <= 1.5 and 0.99e6 < book["nav"] <= 1.0e6
        with pytest.raises(DeskError, match="ACCEPTED"):
            portfolio.decide(con, prop["id"], True)


def test_marking_uses_returns_since_the_trade(desk):
    close = desk["SPY"]["close"]
    day = close.index[-6]
    with db.connect() as con:
        db.insert(con, "holdings", portfolio_id=1, cash=5e5, nav=1e6,
                  positions={"SPY": {"contract": "SPY", "units": 1, "usd": 5e5, "price": 1.0, "marked_on": str(day.date())}})
        assert portfolio.mark(con)["nav"] == pytest.approx(1e6 + 5e5 * (close.iloc[-1] / close[day] - 1), rel=1e-6)
