import json
import sqlite3

import pytest
from conftest import SIGNAL, write

from pmdesk import db, decisions
from pmdesk.backtest import runner
from pmdesk.research import quantmind_bridge
from pmdesk.settings import DeskError, sha, strategy_dir


def step(fn, *args):
    with db.connect() as con:
        return fn(con, *args)


def test_holdout_is_hidden_then_opens_once(researched):
    sid = researched()
    out = step(runner.in_sample, sid)
    assert out["in_sample"]["end"] < out["holdout_starts"] and out["trials_so_far"] == 5
    result = step(runner.holdout, sid)
    assert result["holdout"]["start"] == out["holdout_starts"]
    with pytest.raises(DeskError):
        step(runner.holdout, sid)
    step(decisions.decide, sid, "reopen_holdout", "Data error in the first run")
    again = step(runner.holdout, sid)
    assert any(g["gate"] == "Holdout reopened" for g in again["gates"]) and again["verdict"] != "PASS"
    step(decisions.decide, sid, "execution", "overrule for the test")
    assert step(db.strategy, sid)["status"] == "EXECUTION_QUEUED"


def test_editing_after_the_run_blocks_the_holdout(researched):
    sid = researched()
    step(runner.in_sample, sid)
    write(sid, SIGNAL, params={"days": 90})
    with pytest.raises(DeskError, match="no in-sample run"):
        step(runner.holdout, sid)


def test_the_holdout_cannot_be_moved(researched):
    sid = researched()
    first = step(runner.in_sample, sid)["holdout_starts"]
    write(sid, SIGNAL, end="2025-01-01")
    with pytest.raises(DeskError, match="fixed to end"):
        step(runner.in_sample, sid)
    write(sid, SIGNAL, start="2012-01-01")
    assert step(runner.in_sample, sid)["holdout_starts"] == first


def test_look_ahead_stops_the_run(researched):
    sid = researched("def signal(data, params):\n    return (data.close.shift(-1) > data.close).astype(float)\n")
    with pytest.raises(DeskError, match="look-ahead"):
        step(runner.in_sample, sid)


def test_random_prices_do_not_pass(researched):
    sid = researched()
    step(runner.in_sample, sid)
    assert step(runner.holdout, sid)["verdict"] != "PASS"


def test_short_history_and_missing_neighbours_are_refused(researched):
    sid = researched(start="2024-01-01")
    with pytest.raises(DeskError, match="insufficient history"):
        step(runner.in_sample, sid)
    write(sid, SIGNAL, neighbours=[])
    with pytest.raises(DeskError, match="neighbours"):
        step(runner.in_sample, sid)


def test_spec_must_match_the_approved_idea(researched):
    sid = researched(instruments=["GLD"])
    with pytest.raises(DeskError, match="new proposal"):
        step(runner.in_sample, sid)


def test_results_and_decisions_are_append_only(researched):
    researched()
    for sql in ("UPDATE decisions SET reason='x'", "DELETE FROM decisions"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"), db.connect() as con:
            con.execute(sql)


def test_news_must_be_dated_untouched_and_long_enough(researched):
    sid = researched(uses_quantmind=True, quantmind_reason="Needs press releases")
    with pytest.raises(DeskError, match="no news was collected"):
        step(runner.in_sample, sid)
    path = strategy_dir(sid) / "events.jsonl"

    def save(rows, end="2026-05-29"):
        path.write_text("\n".join(json.dumps(r) for r in rows))
        manifest = {"hash": sha(path.read_bytes()), "end": end, "incomplete_days": []}
        path.with_name("events_manifest.json").write_text(json.dumps(manifest))

    save([{"available_at": "2026-05-01T12:00:00+00:00", "headline": "a"}])
    with pytest.raises(DeskError, match="insufficient history"):
        step(runner.in_sample, sid)
    save([{"available_at": "2008-01-02T12:00:00+00:00", "headline": "a"}, {"available_at": None, "headline": "b"}])
    with pytest.raises(DeskError, match="available_at"):
        step(runner.in_sample, sid)
    save([{"available_at": "2008-01-02T12:00:00+00:00", "headline": "a"}])
    assert step(runner.in_sample, sid)["trials_so_far"] == 5
    path.write_text(path.read_text() + "\n")
    with pytest.raises(DeskError, match="changed after collection"):
        step(runner.in_sample, sid)


def test_price_only_work_never_needs_quantmind(researched, monkeypatch):
    monkeypatch.setattr(quantmind_bridge, "_worker", lambda *a, **k: pytest.fail("quantmind was called"))
    sid = researched()
    assert step(runner.in_sample, sid)["lookahead"] == "none found"


def test_an_engine_change_needs_a_fresh_run(researched, monkeypatch):
    sid = researched()
    step(runner.in_sample, sid)
    monkeypatch.setattr(runner, "engine_hash", lambda: "changed")
    with pytest.raises(DeskError, match="no in-sample run"):
        step(runner.holdout, sid)


def test_a_stopped_idea_cannot_go_to_execution(researched):
    sid = researched()
    step(runner.conclude_fail, sid, "No edge in the development period at all")
    with pytest.raises(DeskError, match="stopped before"):
        step(decisions.decide, sid, "execution", "I like it anyway")
