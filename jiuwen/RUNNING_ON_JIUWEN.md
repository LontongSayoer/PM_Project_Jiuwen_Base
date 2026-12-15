# Running PM Desk on Jiuwen

This desk was originally built for Claude Code (`.claude/agents`, `.claude/commands`, a
PreToolUse hook). It runs on Jiuwen too, with **no changes to the engine**. Only the
orchestration layer is different: a skill (`jiuwen/pmdesk/SKILL.md`) replaces the Claude
glue. This page is the setup and day-to-day guide for the Jiuwen path.

> **Quick start:** for the plain-English daily workflow, read `jiuwen/USER_GUIDE.md` first.

## What stays the same

- The whole `pmdesk/` Python engine: SQLite DB, novelty check, backtest guardrails, execution
  sizing, macro board, portfolio optimizer, Flask dashboard, `./desk` CLI, `scripts/verify.sh`.
- `config/` (PM's rules), `data/` (git-ignored DB + cache), `memory/` (readable history),
  `strategies/<id>/` (frozen specs, signals, reports).
- The state machine and the PM-decides-everything rule.

## One-time setup

1. **Install the skill.** The desk skill lives in `jiuwen/pmdesk/`. Install it into Jiuwen's
   skill directory (e.g. copy `jiuwen/pmdesk/` to `~/.jiuwenswarm/agent/workspace/skills/pmdesk/`)
   or use the platform's skill installer so `SKILL.md` becomes discoverable.
2. **Add permission rules.** Append the `rules:` entries from
   `jiuwen/pmdesk/permissions.yaml` to the `permissions.rules` list in
   `~/.jiuwenswarm/config/config.yaml`, then restart/reload the Jiuwen agent. This gives the
   Claude hook's behaviour: `./desk decide` asks the PM, direct DB access is denied, and the
   dashboard / quantmind install are PM-started.
3. **Environment.** The repo's `.venv` (and `.venv-quantmind` for news/paper work) is already
   set up. Verify with `./scripts/verify.sh` (ruff + offline tests, ~3s).

## Your day on Jiuwen

| You say | What happens |
|---|---|
| "morning meeting" | risk-manager runs the macro board, then the 3 analysts each propose one new strategy |
| "research N" | quant-researcher backtests strategy N under guardrails |
| "execution N" | execution-analyst checks tradability at $1M |
| "approve N" / "portfolio" | pm-assistant proposes weights |
| "reject N reason" | stored; analysts won't propose it again |
| "work queue" | runs everything queued on the dashboard |
| "quantmind paper arXiv:ID" | paid quantmind call, needs your confirmation |
| "dashboard" | opens http://127.0.0.1:5050 |

The main agent is the orchestrator: it runs `./desk` commands, spawns the role subagents
(`jiuwen/pmdesk/roles/*.md`), and — critically — calls `ask_user` before **every**
`./desk decide ...`. Subagents are forbidden from running `./desk decide` at all.

## How the guardrails map

| Claude mechanism | Jiuwen replacement |
|---|---|
| `.claude/agents/*.md` | `jiuwen/pmdesk/roles/*.md` role cards, dispatched to general-purpose subagents |
| `.claude/commands/*.md` | Command procedures in `SKILL.md`; plain-text triggers instead of slashes |
| `.claude/settings.json` permissions | `jiuwen/pmdesk/permissions.yaml` → `config.yaml` rules |
| `hooks/guard.py` PreToolUse hook | No direct equivalent; replaced by (a) engine-side hashes/triggers (unchanged), (b) permission rules, (c) role-card forbiddens |
| `WebSearch` / `WebFetch` | `paid_search` / `free_search` / `fetch_webpage` |

The engine-side protections (append-only tables, frozen/hashed specs, one holdout opening,
trial counting, look-ahead replays) are code and tests — they work identically on Jiuwen.

## Optional scheduling

A disabled cron job `pmdesk-morning-meeting` (weekdays 09:00 Asia/Shanghai) is registered for
the morning meeting. The design is "you type a command", so it ships **off**; enable it in the
Jiuwen cron UI if you want a daily prompt. Even then, the PM still makes every decision.

## End-to-end check (isolated database)

```bash
export PMDESK_HOME=/tmp/pmdesk_e2e
./desk macro run          # risk board
./desk propose <draft.yaml> --analyst analyst-equity
./desk decide research 1
./desk qr init 1 && ./desk qr run 1 && ./desk qr holdout 1
./desk decide execution 1 --reason "..."   # overrules a FAIL, with reason
./desk execution 1
./desk decide approve 1 --reason "..."
./desk portfolio propose && ./desk decide accept 1 --portfolio
./desk macro run          # now shows holdings impact
./desk dashboard          # http://127.0.0.1:5050
```

## Known limits (same as Claude)

- No PreToolUse hook in Jiuwen: prompt rules + permission rules + engine checks are strong, but
  a deliberately disguised command is a caveat (the README already admits this for the hook).
- Subagents inherit a broad toolset; role boundaries are prompt-based unless you later register
  permanent experts with `agent-creator`.
- Web research uses `paid_search`/`fetch_webpage` instead of Claude's `WebSearch` — same
  source-and-date discipline applies.
