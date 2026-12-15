#!/usr/bin/env python3
"""PreToolUse guard, modelled on quant-mind's no-bypass hook.

Desk agents may run only the desk CLI and simple read commands, may write only their own work files, and
may never record a PM decision. In the main session, decisions and rule changes need the PM's click.

It is a mechanical check on commands. Desk agents fail closed: anything it can't parse is denied.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

DESK_AGENTS = {"analyst-equity", "analyst-macro", "analyst-systematic", "quant-researcher", "execution-analyst", "pm-assistant", "risk-manager"}
READ_ONLY = {"ls", "cat", "head", "tail", "grep", "wc", "pwd", "true"}
ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parent.parent).resolve()
HOME = Path(os.environ.get("PMDESK_HOME") or ROOT).resolve()
RULES = [ROOT / "config", ROOT / "hooks", ROOT / ".claude", ROOT / "pmdesk" / "backtest"]
CONTROL = re.compile(r"^[();<>|&]+$")


def simple_commands(command: str) -> list[list[str]]:
    """Split a shell line into argv lists. Raises ValueError on unbalanced quotes."""
    out: list[list[str]] = []
    for line in command.replace("\\\n", " ").splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        current: list[str] = []
        for token in lexer:
            if CONTROL.match(token):
                out.append(current)
                current = []
            else:
                current.append(token)
        out.append(current)
    return [c for c in out if c]


def is_desk(argv: list[str]) -> bool:
    return Path(argv[0]).name == "desk" or "pmdesk" in argv


def check_agent(tool: str, args: dict, agent: str) -> str | None:
    """Reason to deny a desk agent's call, or None."""
    if tool == "Bash":
        command = args.get("command", "")
        if re.search(r"\$\(|`|<\(|\$\{", command) or re.search(r"(?<![0-9&])>(?!&)", re.sub(r"'[^']*'|\"[^\"]*\"", "", command)):
            return "Desk agents can't use command substitution or write files from the shell. Use the Write tool for drafts."
        try:
            commands = simple_commands(command)
        except ValueError:
            return "This command could not be parsed, so it was blocked."
        for argv in commands:
            if argv[0] in ("./desk", str(ROOT / "desk")):
                if "decide" in argv[1:2]:
                    return "Only the PM records decisions. Report your view and let the PM decide."
                if "--pm-approved" in argv:
                    return "Paid model calls need the PM. Ask in your report."
                if "dashboard" in argv[1:2] or argv[1:3] == ["quantmind", "install"]:
                    return "The PM starts that, not an agent."
            elif argv[0] == "cd" and Path(argv[-1]).resolve() == ROOT:
                continue
            elif argv[0] not in READ_ONLY and argv[0] not in ("2", "1"):
                return f"Desk agents work through ./desk, not `{argv[0]}`. Run ./desk --help for what is available."
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = Path(args.get("file_path") or args.get("notebook_path") or "")
        target = (target if target.is_absolute() else ROOT / target).resolve()
        if target.is_relative_to(HOME / "data" / "drafts"):
            return None
        if agent == "quant-researcher" and target.parent.parent == HOME / "strategies" and target.name in ("spec.yaml", "signal.py"):
            return None
        return "Desk agents may write only data/drafts/ (and, for the QR, spec.yaml and signal.py in the strategy's folder)."
    return None


def check_main(tool: str, args: dict) -> str | None:
    """Reason to ask the PM before a main-session call, or None."""
    if tool == "Bash":
        command = args.get("command", "")
        try:
            commands = simple_commands(command)
        except ValueError:
            commands = []
        for argv in commands:
            if is_desk(argv) and "decide" in argv:
                return "This records a decision in your name. Confirm it is yours."
            if is_desk(argv) and "--pm-approved" in argv:
                return "This makes a paid model call. Confirm you want it."
            if argv[0] == "sqlite3" and "pmdesk.db" in command:
                return "This touches the strategy database directly instead of going through the desk."
    elif tool in ("Write", "Edit", "MultiEdit"):
        target = (ROOT / args.get("file_path", "")).resolve()
        if any(target.is_relative_to(r) for r in RULES):
            return f"This changes the desk's rules or engine ({target.name}). Confirm you want that."
    return None


def evaluate(event: dict) -> dict | None:
    tool, args = event.get("tool_name", ""), event.get("tool_input") or {}
    agent = event.get("agent_type") or ""
    if agent in DESK_AGENTS:
        try:
            reason, decision = check_agent(tool, args, agent), "deny"
        except Exception as exc:  # fail closed for desk agents
            reason, decision = f"Guard error ({type(exc).__name__}), so this was blocked.", "deny"
    else:
        reason, decision = check_main(tool, args), "ask"
    if not reason:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}}


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if isinstance(event, dict) and (out := evaluate(event)):
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
