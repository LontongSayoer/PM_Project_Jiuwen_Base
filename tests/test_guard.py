import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def guard(monkeypatch):
    monkeypatch.delenv("PMDESK_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    spec = importlib.util.spec_from_file_location("guard", ROOT / "hooks" / "guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verdict(guard, tool, agent=None, **args):
    out = guard.evaluate({"tool_name": tool, "tool_input": args} | ({"agent_type": agent} if agent else {}))
    return out and out["hookSpecificOutput"]["permissionDecision"]


@pytest.mark.parametrize("command", [
    "./desk decide approve 3", "cd . && ./desk decide research 1", "./desk history; ./desk decide reject 1 --reason bad", "sqlite3 data/pmdesk.db",
    ".venv/bin/python -c 'print(1)'", "./desk show $(whoami)", "echo hi > config/costs.yaml", "cat x >> y", "rm -rf data",
    "./desk qr run 1 'unclosed",
    "PMDESK_HOME=/tmp ./desk qr run 1", "./desk quantmind paper --source x --pm-approved", "ls\n./desk decide approve 1", "cat a | tee b",
])
def test_agents_are_denied(guard, command):
    assert verdict(guard, "Bash", "quant-researcher", command=command) == "deny"


@pytest.mark.parametrize("command", ["./desk history --search gold", "./desk qr run 4 2>&1 | tail -20", "cat strategies/4/spec.yaml",
                                     "./desk macro show | head -50"])
def test_agents_can_work(guard, command):
    assert verdict(guard, "Bash", "quant-researcher", command=command) is None


def test_agent_writes(guard):
    def write(path, agent="quant-researcher"):
        return verdict(guard, "Write", agent, file_path=str(ROOT / path))

    assert write("strategies/4/signal.py") is None and write("data/drafts/idea.yaml", "analyst-macro") is None
    for path in ("config/guardrails.yaml", "config/costs.yaml", "pmdesk/backtest/engine.py", "data/pmdesk.db", "memory/strategy_log.md",
                 "strategies/4/events.jsonl", "data/drafts/../../config/costs.yaml"):
        assert write(path) == "deny", path
    assert write("strategies/4/signal.py", "analyst-macro") == "deny"


def test_pm_confirms_decisions_and_rule_changes(guard):
    assert verdict(guard, "Bash", command='./desk decide reject 3 --reason "too crowded"') == "ask"
    assert verdict(guard, "Edit", file_path=str(ROOT / "config/guardrails.yaml")) == "ask"
    assert verdict(guard, "Bash", command="./desk history") is None
    assert verdict(guard, "Bash", command="git status") is None
