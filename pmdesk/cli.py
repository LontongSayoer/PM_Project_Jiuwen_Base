"""Command line for the desk. This is the only route by which agents change the database."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError

from pmdesk import db, decisions, memory, novelty
from pmdesk.models import Assumption, Proposal, Status
from pmdesk.settings import DeskError, strategy_dir

REPORTS = {"morning": "risk-manager", "qr": "quant-researcher", "execution": "execution-analyst", "portfolio": "pm-assistant"}
QUEUE = {Status.RESEARCH_QUEUED: 'say "research {id}" in Jiuwen', Status.EXECUTION_QUEUED: 'say "execution {id}" in Jiuwen',
         Status.APPROVED: 'say "portfolio" in Jiuwen'}


def _read(path: str) -> dict:
    try:
        return yaml.safe_load(Path(path).read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise DeskError(f"cannot read {path}: {exc}") from exc


def cmd_history(con, a):
    out = []
    for s in db.rows(con, "SELECT * FROM strategies ORDER BY id DESC"):
        f = s["proposal"]["fingerprint"]
        item = {"id": s["id"], "date": s["created_at"][:10], "title": s["title"], "status": s["status"], "family": f["signal_family"],
                "asset_class": f["asset_class"], "driver": f["driver"], "instruments": f["instruments"], "horizon": f["horizon"],
                "direction": f["direction"], "rejection_reason": novelty.rejection_reason(con, s["id"])}
        if not a.search or a.search.lower() in json.dumps(item).lower():
            out.append(item)
    return out


def cmd_show(con, a):
    s = db.strategy(con, a.id)
    args = (a.id,)
    tests = db.rows(con, "SELECT * FROM backtests WHERE strategy_id=? ORDER BY id DESC", *args)
    for t in tests:
        t["result"].pop("curve", None)
    return s | {"decisions": db.rows(con, "SELECT * FROM decisions WHERE strategy_id=? ORDER BY id", *args), "backtests": tests,
                "execution": db.rows(con, "SELECT * FROM execution_reviews WHERE strategy_id=? ORDER BY id DESC", *args),
                "assumptions": db.rows(con, "SELECT * FROM assumptions WHERE strategy_id=?", *args),
                "reports": db.rows(con, "SELECT * FROM reports WHERE ref_id=? AND kind IN ('qr','execution') ORDER BY id DESC", *args)}


def cmd_propose(con, a):
    return novelty.submit(con, a.analyst, Proposal.model_validate(_read(a.file)))


def cmd_check(con, a):
    new = Proposal.model_validate(_read(a.file)).model_dump(mode="json")
    matches = novelty.compare(new, db.rows(con, "SELECT * FROM strategies"))
    return {"outcome": novelty.judge(matches), "nearest": [m | {"rejection_reason": novelty.rejection_reason(con, m["id"])} for m in matches[:3]]}


def cmd_assume(con, a):
    db.strategy(con, a.id)
    item = Assumption.model_validate(_read(a.file)).model_dump(mode="json")
    return {"assumption_id": db.insert(con, "assumptions", strategy_id=a.id, author=a.agent, **item)}


def cmd_report(con, a):
    body = Path(a.file).read_text().strip()
    if len(body) < 80:
        raise DeskError("the report is too short to be useful")
    if a.kind in ("qr", "execution"):
        db.strategy(con, a.ref)
        (strategy_dir(a.ref) / ("report.md" if a.kind == "qr" else "execution.md")).write_text(body + "\n")
    return {"report_id": db.insert(con, "reports", kind=a.kind, ref_id=a.ref, agent=REPORTS[a.kind], body=body)}


def cmd_queue(con, a):
    out = []
    for s in db.rows(con, "SELECT id, title, status FROM strategies ORDER BY id"):
        if s["status"] in QUEUE:
            out.append(s | {"next": QUEUE[s["status"]].format(id=s["id"])})
    return out


def cmd_qr(con, a):
    from pmdesk.backtest import runner

    if a.step == "init":
        return {"folder": runner.init(con, a.id)}
    if a.step == "run":
        return runner.in_sample(con, a.id)
    if a.step == "holdout":
        out = runner.holdout(con, a.id)
        return {k: v for k, v in out.items() if k != "curve"}
    return runner.conclude_fail(con, a.id, a.reason)


def cmd_execution(con, a):
    from pmdesk import execution

    return execution.review(con, a.id)


def cmd_macro(con, a):
    from pmdesk import macro

    if a.step == "set":
        macro.set_manual(con, a.series, a.value, a.date, a.source)
        return {"saved": a.series}
    if a.step == "show":
        last = db.one(con, "SELECT * FROM macro_snapshots ORDER BY id DESC LIMIT 1")
        if not last:
            raise DeskError("no macro snapshot yet; run `./desk macro run`")
        out = last["result"] | {"created_at": last["created_at"]}
    else:
        out = macro.snapshot(con)
    for r in out["readings"]:
        for k in ("spark", "why", "tv", "embed"):
            r.pop(k, None)
    return out


def cmd_portfolio(con, a):
    from pmdesk import portfolio

    return portfolio.mark(con) if a.step == "show" else portfolio.propose(con)


def cmd_quantmind(con, a):
    from pmdesk.research import quantmind_bridge as qm

    if a.step == "status":
        return qm.status()
    if a.step == "install":
        return qm.install()
    if a.step == "news":
        return qm.collect(a.id, a.start, a.end, a.keyword)
    return qm.read_paper(a.source, a.pm_approved)


def cmd_decide(con, a):
    if a.portfolio:
        from pmdesk import portfolio

        return portfolio.decide(con, a.id, a.action == "accept", a.reason)
    return decisions.decide(con, a.id, a.action, a.reason)


def cmd_export(con, a):
    return {"exported": True}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="desk", description="PM Desk")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        q = sub.add_parser(name, help=help_)
        q.set_defaults(fn=fn)
        return q

    add("history", cmd_history, "every past idea and why it was rejected").add_argument("--search", default="")
    add("show", cmd_show, "everything about one strategy").add_argument("id", type=int)
    q = add("check", cmd_check, "test a draft proposal for novelty without submitting it")
    q.add_argument("file")
    q = add("propose", cmd_propose, "submit a proposal")
    q.add_argument("file")
    q.add_argument("--analyst", required=True, choices=["analyst-equity", "analyst-macro", "analyst-systematic"])
    q = add("assume", cmd_assume, "add an assumption to a strategy")
    q.add_argument("id", type=int)
    q.add_argument("file")
    q.add_argument("--agent", required=True)
    q = add("report", cmd_report, "attach an agent's written report")
    q.add_argument("kind", choices=list(REPORTS))
    q.add_argument("file")
    q.add_argument("--ref", type=int, default=None, help="strategy or portfolio id")
    add("queue", cmd_queue, "work waiting for agents")
    q = add("qr", cmd_qr, "backtesting")
    q.add_argument("step", choices=["init", "run", "holdout", "stop"])
    q.add_argument("id", type=int)
    q.add_argument("--reason", default="")
    add("execution", cmd_execution, "tradability review").add_argument("id", type=int)
    q = add("macro", cmd_macro, "macro board")
    q.add_argument("step", choices=["run", "show", "set"])
    q.add_argument("series", nargs="?")
    q.add_argument("value", nargs="?", type=float)
    q.add_argument("date", nargs="?")
    q.add_argument("--source", default="")
    add("portfolio", cmd_portfolio, "paper portfolio").add_argument("step", choices=["show", "propose"])
    q = add("quantmind", cmd_quantmind, "optional quantmind inputs")
    q.add_argument("step", choices=["status", "install", "news", "paper"])
    q.add_argument("--id", type=int)
    q.add_argument("--start", type=date.fromisoformat)
    q.add_argument("--end", type=date.fromisoformat)
    q.add_argument("--keyword", action="append", default=[])
    q.add_argument("--source", default="")
    q.add_argument("--pm-approved", action="store_true")
    q = add("decide", cmd_decide, "PM ONLY: record a decision")
    q.add_argument("action", choices=[*decisions.ACTIONS, "accept"])
    q.add_argument("id", type=int)
    q.add_argument("--reason", default="")
    q.add_argument("--portfolio", action="store_true", help="the id is a portfolio proposal (accept or reject)")
    add("export", cmd_export, "rewrite the memory folder")
    q = sub.add_parser("dashboard", help="open the dashboard server")
    q.add_argument("--port", type=int, default=5050)
    return p


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    if a.cmd == "dashboard":
        from pmdesk.dashboard.app import serve

        serve(a.port)
        return 0
    if a.cmd == "decide" and a.portfolio != (a.action == "accept") and a.action != "reject":
        print("error: accept/reject apply to portfolios with --portfolio; other actions apply to strategies", file=sys.stderr)
        return 1
    try:
        reading = a.cmd in ("history", "show", "check", "queue", "quantmind") or (a.cmd in ("portfolio", "macro") and a.step == "show")
        if a.cmd == "macro" and a.step == "run":
            from pmdesk import macro

            macro.prefetch()
        with db.connect(write=not reading) as con:
            out = a.fn(con, a)
            if not reading:
                memory.export(con)
    except (DeskError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    return 0
