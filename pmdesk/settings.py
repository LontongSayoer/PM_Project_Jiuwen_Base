"""Paths and configuration. PMDESK_HOME relocates all state (used for tests and dry runs)."""

import hashlib
import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


class DeskError(Exception):
    """A rule was broken or an input is wrong; the message is shown to the caller."""


def home() -> Path:
    return Path(os.environ.get("PMDESK_HOME") or ROOT)


def data_dir() -> Path:
    path = home() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def memory_dir() -> Path:
    path = home() / "memory"
    (path / "assumptions").mkdir(parents=True, exist_ok=True)
    return path


def strategy_dir(strategy_id: int) -> Path:
    path = home() / "strategies" / str(strategy_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


@lru_cache
def config(name: str) -> dict:
    return yaml.safe_load((ROOT / "config" / f"{name}.yaml").read_text())


def sha(*parts: bytes | str) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part if isinstance(part, bytes) else part.encode())
        digest.update(b"\0")
    return digest.hexdigest()


def config_hash() -> str:
    """Identity of the rules a result was judged by."""
    names = ("guardrails", "costs", "mandate", "instruments")
    return sha(*((ROOT / "config" / f"{n}.yaml").read_bytes() for n in names))


def engine_hash() -> str:
    files = [*sorted((ROOT / "pmdesk" / "backtest").glob("*.py")), ROOT / "pmdesk/data/market.py"]
    return sha(*(f.read_bytes() for f in files))


def macro_series() -> dict[str, dict]:
    return {s["id"]: {**s, "group": g["id"]} for g in config("macro_series")["groups"] for s in g["series"]}
