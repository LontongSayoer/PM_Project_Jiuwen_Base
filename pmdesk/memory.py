"""Writes the readable memory folder from the database, so desk history lives in git."""

from pmdesk import db
from pmdesk.settings import config, memory_dir


def _cell(text) -> str:
    return str(text if text is not None else "").replace("|", "/").replace("\n", " ")


def export(con) -> None:
    root = memory_dir()
    lines = ["# Strategy log", "", "Generated from the database after every change. Do not edit by hand.", "",
             "| ID | Date | Strategy | Analyst | Status | Family | Instruments | Reason |", "|---|---|---|---|---|---|---|---|"]
    for s in db.rows(con, "SELECT * FROM strategies ORDER BY id DESC"):
        f = s["proposal"]["fingerprint"]
        last = db.one(con, "SELECT action, reason FROM decisions WHERE strategy_id=? AND reason<>'' ORDER BY id DESC LIMIT 1", s["id"])
        why = f"{last['action']}: {last['reason']}" if last else ""
        lines.append("| " + " | ".join(_cell(x) for x in (
            s["id"], s["created_at"][:10], s["title"], s["analyst"], s["status"], f["signal_family"],
            ", ".join(f["instruments"]), why)) + " |")
        _assumptions(con, root, s)
    (root / "strategy_log.md").write_text("\n".join(lines) + "\n")
    m, c = config("mandate"), config("costs")
    (root / "desk_assumptions.md").write_text(f"""# Desk assumptions

Generated from `config/`. Edit the config files, not this page.

- **Capital:** ${m['notional_usd']:,.0f} paper portfolio. No real orders.
- **Mandate:** long/short, gross exposure up to {m['max_gross']:.0%}, volatility ceiling {m['target_vol']:.0%} a year.
- **Concentration:** at most {m['max_sleeve_risk']:.0%} of that risk in one strategy.
- **Trading cost, one way (bps):** {', '.join(f'{k} {v:g}' for k, v in c['trade_bps'].items())}.
- **Short borrow (bps a year):** {', '.join(f'{k} {v:g}' for k, v in c['short_borrow_bps'].items())}.
- **Cash:** earns the 3-month T-bill rate; borrowing costs T-bills plus {c['financing_spread_bps']:g} bps.
- **Timing:** a signal seen at one close trades at the next close.
- **Data:** free Yahoo and FRED data. Delisted stocks are missing and economic series are revised figures.
""")


def _assumptions(con, root, s: dict) -> None:
    lines = [f"# Assumptions: {s['id']}. {s['title']}", "", f"Strategy status: {s['status']}", "",
             "| Status | Assumption | Evidence | Holds while | Last value | Checked | By |", "|---|---|---|---|---|---|---|"]
    for a in db.rows(con, "SELECT * FROM assumptions WHERE strategy_id=? ORDER BY id", s["id"]):
        t = a["trigger"]
        rule = f"{t['series']} {t['measure']} {t['op']} {t['value']:g}" if t else "judgement"
        lines.append("| " + " | ".join(_cell(x) for x in (
            a["status"], a["text"], a["evidence"], rule, a["last_value"], (a["checked_at"] or "")[:10], a["author"])) + " |")
    (root / "assumptions" / f"{s['id']}.md").write_text("\n".join(lines) + "\n")
