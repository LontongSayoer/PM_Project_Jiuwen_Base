"""The PM's decisions. Agents never call this module; Jiuwen's permission rules make `./desk decide` ask the PM."""

from pmdesk import db
from pmdesk.models import Status as S
from pmdesk.settings import DeskError

REJECTABLE = (S.PROPOSED, S.RESEARCH_QUEUED, S.RESEARCHED, S.EXECUTION_QUEUED, S.EXECUTION_REVIEWED, S.APPROVED)
FORWARD = {
    "research": (S.PROPOSED, S.RESEARCH_QUEUED),
    "execution": (S.RESEARCHED, S.EXECUTION_QUEUED),
    "approve": (S.EXECUTION_REVIEWED, S.APPROVED),
    "retire": (S.LIVE, S.RETIRED),
}
ACTIONS = ("reject", *FORWARD, "reopen_holdout")


def decide(con, strategy_id: int, action: str, reason: str = "", via: str = "cli") -> dict:
    strat = db.strategy(con, strategy_id)
    reason = reason.strip()
    if action in ("reject", "retire", "reopen_holdout") and len(reason) < 5:
        raise DeskError(f"{action} needs a reason; it is what stops analysts repeating the idea")
    if action == "reject":
        db.require_status(strat, *REJECTABLE)
        target = S.REJECTED
    elif action == "reopen_holdout":
        db.require_status(strat, S.RESEARCHED)
        target = S.RESEARCH_QUEUED
    elif action in FORWARD:
        needs, target = FORWARD[action]
        db.require_status(strat, needs)
        last = db.one(con, "SELECT verdict, kind FROM backtests WHERE strategy_id=? ORDER BY id DESC LIMIT 1", strategy_id)
        review = db.one(con, "SELECT verdict FROM execution_reviews WHERE strategy_id=? ORDER BY id DESC LIMIT 1", strategy_id)
        if action == "execution" and (not last or last["kind"] != "holdout"):
            raise DeskError("this idea was stopped before its backtest finished, so there is nothing to execute; reject it")
        failed = (action == "execution" and last and last["verdict"] == "FAIL") or (
            action == "approve" and ((last and last["verdict"] == "FAIL") or (review and review["verdict"] == "NOT_EXECUTABLE"))
        )
        if failed and len(reason) < 5:
            raise DeskError("this overrules a failed check, so it needs a reason")
    else:
        raise DeskError(f"unknown action {action}")
    db.insert(con, "decisions", strategy_id=strategy_id, action=action, reason=reason, stage=strat["status"], via=via)
    db.set_status(con, strategy_id, target)
    return {"strategy_id": strategy_id, "from": strat["status"], "to": target.value}
