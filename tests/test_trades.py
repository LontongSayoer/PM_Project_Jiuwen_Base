import pandas as pd
import pytest

from pmdesk import db, trades
from pmdesk.backtest import runner, stats
from pmdesk.dashboard.app import create_app
from pmdesk.settings import DeskError


def step(fn, *args):
    with db.connect() as con:
        return fn(con, *args)


def test_buys_and_sells_follow_the_direction_of_each_trade():
    days = pd.bdate_range("2020-01-01", periods=6)
    close = pd.DataFrame({"A": 100.0}, index=days)  # flat price, so no drift
    held = pd.DataFrame({"A": [0.0, 0.5, 0.5, 0.0, -0.3, 0.0]}, index=days)
    points = trades.trade_points(held, close, pd.Series(0.0, index=days))["A"]
    assert [(p["date"], p["size"]) for p in points["buys"]] == [("2020-01-01", 0.5), ("2020-01-07", 0.3)]  # entry, then covering the short
    assert [(p["date"], p["size"], p["after"]) for p in points["sells"]] == [("2020-01-03", -0.5, 0.0), ("2020-01-06", -0.3, -0.3)]


def test_drift_alone_is_not_a_trade():
    days = pd.bdate_range("2020-01-01", periods=4)
    close = pd.DataFrame({"A": [100.0, 110.0, 99.0, 104.0]}, index=days)
    ret = close["A"].pct_change().fillna(0.0)
    w, held, net = 0.5, [], []
    for r in ret:  # a 50% position left to drift, with the rest in cash earning nothing
        held.append(w)
        net.append(w * r)
        w = w * (1 + r) / (1 + w * r)
    out = trades.trade_points(pd.DataFrame({"A": held}, index=days), close, pd.Series(net, index=days))["A"]
    assert out == {"buys": [], "sells": []}


def test_ideas_still_in_research_are_not_charted(researched):
    sid = researched()
    step(runner.in_sample, sid)
    with pytest.raises(DeskError):
        step(trades.chart_data, sid)


def test_a_stopped_idea_is_replayed_on_in_sample_data_only(researched):
    sid = researched()
    first = step(runner.in_sample, sid)
    step(runner.conclude_fail, sid, "No edge in-sample after costs, so the holdout stays closed.")
    with db.connect(write=False) as con:
        before = db.one(con, "SELECT COUNT(*) n FROM trials")["n"]
        chart = trades.chart_data(con, sid)
        assert db.one(con, "SELECT COUNT(*) n FROM trials")["n"] == before  # nothing logged
    assert chart["source"] == "in-sample replay" and chart["warning"] is None
    assert chart["end"] < first["holdout_starts"] == chart["holdout_starts"]
    tlt = chart["tickers"]["TLT"]
    assert max(tlt["dates"]) < first["holdout_starts"] and tlt["buys"] and tlt["sells"]


def test_an_opened_test_shows_the_full_period_and_dots_fall_on_trade_days(researched):
    sid = researched()
    step(runner.in_sample, sid)
    result = step(runner.holdout, sid)
    with db.connect(write=False) as con:
        chart = trades.chart_data(con, sid)
    assert chart["source"] == "full test" and chart["end"] > chart["holdout_starts"] == result["holdout_starts"]
    daily = pd.read_parquet(runner.backtest_dir(sid) / "latest.parquet")
    traded = {str(d.date()) for d in daily.index[daily["turnover"] > 0]}
    dots = {p["date"] for p in chart["tickers"]["TLT"]["buys"] + chart["tickers"]["TLT"]["sells"]}
    assert dots and dots <= traded


def test_the_dashboard_serves_the_chart(researched):
    sid = researched()
    step(runner.in_sample, sid)
    step(runner.conclude_fail, sid, "No edge in-sample after costs, so the holdout stays closed.")
    client = create_app().test_client()
    assert client.get(f"/api/strategy/{sid}/trades").json["source"] == "in-sample replay"
    assert client.get(f"/api/strategy/{sid + 1}/trades").status_code == 400


def test_windows_count_back_from_the_last_day_and_skip_what_is_too_long():
    days = pd.bdate_range("2019-01-01", "2026-06-30")
    net = pd.Series(0.0004, index=days)
    rf, bench = pd.Series(0.0001, index=days), pd.Series(0.0003, index=days)
    out = trades.windows(net, rf, bench)
    assert list(out) == ["All", "5Y", "1Y"]  # 10 years is longer than the test
    assert out["1Y"]["start"] == "2025-07-01" and out["5Y"]["start"] == "2021-07-01"
    assert all(w["end"] == "2026-06-30" for w in out.values())
    assert out["All"]["strategy"]["sharpe"] == stats.summary(net, rf)["sharpe"]
    assert out["All"]["benchmark"]["annual_return"] == stats.summary(bench, rf)["annual_return"]
    for w in out.values():
        assert w["curve"]["strategy"][0] == w["curve"]["benchmark"][0] == 1.0  # both lines start from $1


def test_windows_of_a_stopped_idea_never_reach_the_hidden_period(researched):
    sid = researched()
    first = step(runner.in_sample, sid)
    step(runner.conclude_fail, sid, "No edge in-sample after costs, so the holdout stays closed.")
    with db.connect(write=False) as con:
        chart = trades.chart_data(con, sid)
    assert set(chart["windows"]) == {"All", "10Y", "5Y", "1Y"}
    for w in chart["windows"].values():
        assert w["end"] < first["holdout_starts"] and max(w["curve"]["dates"]) < first["holdout_starts"]


def test_whole_window_of_an_opened_test_matches_the_stored_result(researched):
    sid = researched()
    step(runner.in_sample, sid)
    result = step(runner.holdout, sid)
    with db.connect(write=False) as con:
        whole = trades.chart_data(con, sid)["windows"]["All"]
    assert whole["strategy"]["sharpe"] == result["whole"]["sharpe"]
    assert whole["benchmark"]["sharpe"] == result["benchmark"]["sharpe"]
