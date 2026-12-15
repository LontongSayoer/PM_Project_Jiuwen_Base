"""Is a proposal new? Compares it with every idea ever recorded, whatever became of it."""

from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from pmdesk import db
from pmdesk.models import Proposal
from pmdesk.settings import DeskError, config

WEIGHTS = {"asset_class": 0.10, "signal_family": 0.30, "instruments": 0.30, "horizon": 0.10, "direction": 0.05}
DRIVER_WEIGHT = 0.15
HORIZONS = ["days", "weeks", "months", "quarters"]


@lru_cache
def _groups() -> dict[str, str]:
    cfg = config("instruments")
    out = {t: g for g, members in cfg["groups"].items() for t in members}
    for section in ("futures", "fx"):
        for ticker, spec in cfg[section].items():
            out[ticker] = spec["group"]
            if spec.get("proxy"):
                out.setdefault(spec["proxy"], spec["group"])
    return out


def exposure(tickers: list[str]) -> set[str]:
    return {_groups().get(t, t) for t in tickers}


def _text(p: dict) -> str:
    return " ".join([p["title"], p["thesis"], p["signal_rules"], p["fingerprint"]["driver"]])


def _cosines(query: str, docs: list[str]) -> list[float]:
    tfidf = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True, use_idf=False)
    matrix = tfidf.fit_transform([query, *docs])
    return cosine_similarity(matrix[0], matrix[1:])[0].tolist()


def compare(new: dict, past: list[dict]) -> list[dict]:
    """Similarity of `new` to each past strategy row, most similar first."""
    if not past:
        return []
    texts = _cosines(_text(new), [_text(p["proposal"]) for p in past])
    drivers = _cosines(new["fingerprint"]["driver"], [p["proposal"]["fingerprint"]["driver"] for p in past])
    a = new["fingerprint"]
    mine = exposure(a["instruments"])
    out = []
    for row, text, driver in zip(past, texts, drivers, strict=True):
        b = row["proposal"]["fingerprint"]
        theirs = exposure(b["instruments"])
        gap = abs(HORIZONS.index(a["horizon"]) - HORIZONS.index(b["horizon"]))
        parts = {
            "asset_class": float(a["asset_class"] == b["asset_class"]),
            "signal_family": float(a["signal_family"] == b["signal_family"]),
            "instruments": len(mine & theirs) / len(mine | theirs),
            "horizon": max(0.0, 1 - gap / 2),
            "direction": float(a["direction"] == b["direction"]),
        }
        # Short driver texts rarely score above ~0.5 even when they mean the same thing.
        finger = sum(WEIGHTS[k] * v for k, v in parts.items()) + DRIVER_WEIGHT * min(1.0, 2 * driver)
        score = 0.65 * finger + 0.35 * min(1.0, 1.5 * text)
        out.append(
            {"id": row["id"], "title": row["title"], "status": row["status"], "score": round(score, 3),
             "fingerprint": round(finger, 3), "text": round(text, 3)}
        )
    return sorted(out, key=lambda m: -m["score"])


def judge(matches: list[dict]) -> str:
    cfg = config("guardrails")["novelty"]
    if any(m["score"] >= cfg["refuse"] or m["fingerprint"] >= cfg["refuse_fingerprint"] for m in matches):
        return "refused"
    return "borderline" if matches and matches[0]["score"] >= cfg["borderline"] else "novel"


def rejection_reason(con, strategy_id: int) -> str | None:
    row = db.one(con, "SELECT reason FROM decisions WHERE strategy_id=? AND action='reject' ORDER BY id DESC", strategy_id)
    return row["reason"] if row else None


def submit(con, analyst: str, proposal: Proposal) -> dict:
    """Record the attempt and, unless it repeats a past idea, the strategy."""
    cfg = config("guardrails")["novelty"]
    today = db.now()[:10]
    used = db.one(
        con, "SELECT COUNT(*) n FROM attempts WHERE analyst=? AND outcome='refused' AND substr(created_at,1,10)=?",
        analyst, today,
    )["n"]
    if used >= cfg["max_attempts"]:
        raise DeskError(f"{analyst} has used all {cfg['max_attempts']} attempts today; report 'no novel idea today'")
    new = proposal.model_dump(mode="json")
    matches = compare(new, db.rows(con, "SELECT * FROM strategies"))
    outcome = judge(matches)
    top = matches[0] if matches else None
    if outcome == "refused":
        top = max(matches, key=lambda m: (max(m["score"], m["fingerprint"])))
    if top:
        top = {**top, "rejection_reason": rejection_reason(con, top["id"])}
    db.insert(con, "attempts", analyst=analyst, title=proposal.title, proposal=new, outcome=outcome,
              match_id=top and top["id"], score=top and top["score"])
    if outcome == "refused":
        return {"outcome": outcome, "nearest": top, "attempts_left": cfg["max_attempts"] - used - 1}
    sid = db.insert(con, "strategies", analyst=analyst, title=proposal.title, status="PROPOSED", proposal=new,
                    nearest=top)
    for a in new["assumptions"]:
        db.insert(con, "assumptions", strategy_id=sid, author=analyst, text=a["text"], evidence=a["evidence"],
                  trigger=a["trigger"])
    return {"outcome": outcome, "strategy_id": sid, "nearest": top}
