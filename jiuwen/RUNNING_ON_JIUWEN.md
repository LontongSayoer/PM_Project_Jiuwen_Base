# Running PM Desk on Jiuwen

The desk runs on Jiuwen. A skill (`jiuwen/pmdesk/SKILL.md`) tells Jiuwen how to run the
meeting, start the role agents and ask you before every decision. The Python engine does the
work. This page is the setup and day-to-day reference.

> **Quick start:** for the plain-English daily workflow, read `jiuwen/USER_GUIDE.md` first.

## What the engine does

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
   `~/.jiuwenswarm/config/config.yaml`, then restart/reload the Jiuwen agent. With these,
   `./desk decide` asks the PM, direct DB access is denied, and the dashboard / quantmind
   install are PM-started.
3. **Environment.** Create the Python environment (Python 3.13 or newer), then check it:
   `python3.13 -m venv .venv`, `.venv/bin/pip install -e ".[dev]"`, `./scripts/verify.sh`
   (ruff + offline tests, a few seconds). For news/paper work, `./desk quantmind install`
   creates `.venv-quantmind`.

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

## Where the guardrails live

| Layer | Where | What it does |
|---|---|---|
| Role cards | `jiuwen/pmdesk/roles/*.md` | Each agent's job and what it must never do, run as general-purpose subagents |
| Command procedures | `jiuwen/pmdesk/SKILL.md` | Plain-text commands; `ask_user` before every decision |
| Permission rules | `jiuwen/pmdesk/permissions.yaml` → `config.yaml` | Decisions ask you; direct DB access denied; rule files ask before edits |
| Engine checks | `pmdesk/` (code + tests) | Append-only tables, frozen/hashed specs, one holdout opening, trial counting, look-ahead replays |

## Optional scheduling

The desk is designed for "you type a command", so nothing is scheduled. If you want a daily
prompt, add a cron job in Jiuwen's cron UI that says "morning meeting" (for example weekdays
at 09:00). Even then, the PM still makes every decision.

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

## Known limits

- Prompt rules + permission rules + engine checks stop ordinary shortcuts, but a deliberately
  disguised command could get past the permission rules (the README notes this too).
- Subagents inherit a broad toolset; role boundaries are prompt-based unless you later register
  permanent experts with `agent-creator`.
- Web research uses `paid_search`/`free_search`/`fetch_webpage`. Every figure still needs its
  source and date.
