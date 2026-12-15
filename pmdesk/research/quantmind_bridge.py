"""Optional quantmind access for the QR agent.

quantmind lives in its own environment and only supplies inputs (news, papers). It cannot simulate
trades, so every backtest still goes through pmdesk.backtest and its gates.
"""

import json
import os
import subprocess
from datetime import date, timedelta

import pandas as pd

from pmdesk.settings import ROOT, DeskError, sha, strategy_dir

COMMIT = "10e9dbd0c7254edc5a091b852122ebe72e06092a"
ENV = ROOT / ".venv-quantmind"
WORKER = ROOT / "pmdesk" / "research" / "quantmind_worker.py"


def status() -> dict:
    installed = (ENV / "bin" / "python").exists()
    key = bool(os.environ.get("OPENAI_API_KEY"))
    return {
        "installed": installed, "commit": COMMIT,
        "news_collection": "available" if installed else "run `./desk quantmind install`",
        "news_search_and_paper_reading": "available, but each call costs money: ask the PM first" if installed and key
        else "unavailable: needs OPENAI_API_KEY",
    }


def install() -> dict:
    import sys

    subprocess.run([sys.executable, "-m", "venv", str(ENV)], check=True)
    subprocess.run([str(ENV / "bin/pip"), "install", "-q", f"git+https://github.com/LLMQuant/quant-mind@{COMMIT}"], check=True)
    return status()


def _worker(*args: str, timeout: int) -> dict:
    if not (ENV / "bin" / "python").exists():
        raise DeskError("quantmind is not installed; run `./desk quantmind install`")
    done = subprocess.run([str(ENV / "bin/python"), str(WORKER), *args], capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise DeskError(f"quantmind failed: {done.stderr.strip()[-800:]}")
    return json.loads(done.stdout.strip().splitlines()[-1])


def collect(strategy_id: int, start: date, end: date, keywords: list[str]) -> dict:
    """Collect press releases for [start, end) and save them as this strategy's event set."""
    path = strategy_dir(strategy_id) / "events.jsonl"
    got = _worker("news", str(start), str(end), str(path), *keywords, timeout=3600)
    got |= {"commit": COMMIT, "keywords": keywords, "hash": sha(path.read_bytes())}
    path.with_name("events_manifest.json").write_text(json.dumps(got, indent=1))
    return got


def read_paper(source: str, approved: bool) -> dict:
    if not approved:
        raise DeskError("paper reading calls a paid model; ask the PM, then pass --pm-approved")
    if not os.environ.get("OPENAI_API_KEY"):
        raise DeskError("paper reading needs OPENAI_API_KEY")
    return _worker("paper", source, timeout=1800)


def load_events(strategy_id: int, start: date, end: date) -> pd.DataFrame:
    """Events for a backtest, refused if undated, altered or too short for the test period."""
    path = strategy_dir(strategy_id) / "events.jsonl"
    manifest = path.with_name("events_manifest.json")
    if not path.exists() or not manifest.exists():
        raise DeskError("the spec uses quantmind but no news was collected; run `./desk quantmind news`")
    info = json.loads(manifest.read_text())
    if info["hash"] != sha(path.read_bytes()):
        raise DeskError("events.jsonl was changed after collection; collect it again")
    events = pd.read_json(path, lines=True, dtype=False)
    if events.empty or events["available_at"].isna().any():
        raise DeskError("every event needs an available_at time")
    covered = date.fromisoformat(events["available_at"].min()[:10])
    if covered > start + timedelta(days=31) or date.fromisoformat(info["end"]) < end - timedelta(days=7) or info["incomplete_days"]:
        raise DeskError(
            f"insufficient history: news covers {covered} to {info['end']} with {len(info['incomplete_days'])} incomplete "
            f"days, but the test needs {start} to {end}")
    return events
