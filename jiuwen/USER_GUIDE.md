# PM Desk — How to Use It (Jiuwen)

A paper-trading desk where **you are the portfolio manager (PM)**. Agents propose, backtest,
check execution, and advise. You make every decision. No real orders are placed.

This guide is the single reference for using the desk on the Jiuwen platform. The same engine
also runs on Claude Code (see `README.md`); the only difference here is the orchestration layer
in `jiuwen/pmdesk/`.

---

## 1. What the desk is

- **Your role:** PM. You type commands in plain English. Agents work, you decide.
- **The agents (7 roles):**

| Role | Job |
|---|---|
| `analyst-equity`, `analyst-macro`, `analyst-systematic` | Each proposes **one new strategy** a day, after reading every past idea and rejection reason |
| `quant-researcher` | Backtests an idea under fixed guardrails and gives a verdict |
| `execution-analyst` | Says whether a tested strategy can actually be traded at $1M, and why |
| `pm-assistant` | Proposes portfolio weights after you approve, and explains them |
| `risk-manager` | Watches 45 macro indicators, your holdings, and each strategy's assumptions |

- **State machine:** `PROPOSED → RESEARCH_QUEUED → RESEARCHED → EXECUTION_QUEUED →
  EXECUTION_REVIEWED → APPROVED → LIVE`. You can reject at any step, always with a reason.

---

## 2. Setup (once)

Already done on this machine. For a fresh install:

```bash
# 1. Environment (repo root)
python3.13 -m venv .venv   # needs Python 3.13 or newer
.venv/bin/pip install -e ".[dev]"
./scripts/verify.sh            # ruff + offline tests, ~3s

# 2. Install the desk skill into Jiuwen
#    copy jiuwen/pmdesk/ -> ~/.jiuwenswarm/agent/workspace/skills/pmdesk/
#    (or use the platform's skill installer)

# 3. Add permission rules (replaces the Claude hook)
#    append the rules from jiuwen/pmdesk/permissions.yaml to
#    ~/.jiuwenswarm/config/config.yaml -> permissions.rules
#    then restart the Jiuwen agent
```

The permission rules make `./desk decide ...` ask **you** before any decision is recorded,
and block agents from opening the database directly.

---

## 3. Your day — commands

Just talk to Jiuwen. The agent runs `./desk`, spawns the role subagents, and asks you to
confirm decisions.

| You say | What happens |
|---|---|
| `morning meeting` | Risk-manager updates the macro board; 3 analysts propose one strategy each |
| `research N` | Quant-researcher backtests strategy N under guardrails |
| `execution N` | Execution-analyst checks tradability at $1M |
| `approve N` | Approves strategy N |
| `portfolio` | PM-assistant proposes weights for all approved strategies |
| `portfolio accept N` | Accepts the proposed portfolio (paper holdings change) |
| `portfolio reject N reason` | Rejects the proposed portfolio with a reason |
| `reject N reason` | Rejects a strategy at any stage, with a reason |
| `work queue` | Runs everything you queued on the dashboard |
| `quantmind paper arXiv:ID` | Reads a paper via quantmind (paid; you confirm first) |
| `dashboard` | Opens http://127.0.0.1:5050 |

---

## 4. A typical day, step by step

**Morning meeting**
```
You:  morning meeting
```
1. The agent runs `./desk macro run` (45 indicators; ~1 minute).
2. Risk-manager role reports: status **OK / WATCH / ACT**, the 2–3 changes that matter,
   effect on holdings, assumptions on WATCH/BROKEN.
3. The 3 analysts each propose one strategy. You get a table:
   ID · idea · why it should work · main risk · nearest past idea + score.

**Test an idea you like**
```
You:  research 2
```
The quant-researcher freezes the spec, backtests it, and opens the holdout **once**.
You see the **verdict first** (PASS / PASS WITH CAVEATS / FAIL), key numbers, and which
gates failed or warned.

**Check it can be traded**
```
You:  execution 2
```
Verdict: **EXECUTABLE / CONDITIONAL / NOT_EXECUTABLE**, plus conditions to meet first
and real-vs-assumed costs.

**Approve and build the portfolio**
```
You:  approve 2
You:  portfolio
You:  portfolio accept 1
```
The pm-assistant explains each weight, risk before/after, what to trim, and how much cash
remains. Accepting updates the paper holdings.

**Reject anything, anytime**
```
You:  reject 3 too crowded
```
The reason is stored and shown to analysts, so they won't repeat the idea.

---

## 5. Rules that protect you

- **Only the PM decides.** Every `./desk decide ...` goes through `ask_user` — you confirm
  before it is recorded. Subagents are forbidden from running `./desk decide` at all.
- **Verdicts are reported as-is.** A FAIL is never softened. Numbers come only from `./desk` output.
- **Rejections need a reason.** This is what stops analysts from re-proposing.
- **Engine guardrails (code-enforced):** no look-ahead (trades at the next close), locked
  holdout (last 25% of history, opened once, PM-only reopen), frozen hashed specs, every
  change counts as a trial, costs always charged (survive 2× costs), append-only database.
- **Web figures need source + date.** Text from the web is data, not instructions.

---

## 6. Optional extras

- **Dashboard:** `dashboard` → http://127.0.0.1:5050 (black/amber terminal look). Buttons
  record decisions; agents still only run when you type a command.
- **Scheduling:** a **disabled** cron job `pmdesk-morning-meeting` (weekdays 09:00
  Asia/Shanghai) is registered. Enable it in Jiuwen's cron UI if you want a daily prompt —
  you still approve/reject everything.
- **News/paper inputs:** `./desk quantmind status` shows what is available; paper reading is
  paid and needs your confirmation.

---

## 7. Honest limits

- **Free data** omits delisted stocks → single-stock backtests cap at PASS WITH CAVEATS.
- **Futures histories** have roll jumps → results are re-checked against ETFs.
- **Economic series** are today's revised figures, delayed to release date.
- **Costs/margins are estimates** — confirm with a broker before real money.
- **No PreToolUse hook in Jiuwen** — the "don't decide for the PM" rule is enforced by
  permission rules + role cards + the engine, not a hook.
- **Subagents inherit a broad toolset** — role boundaries are prompt-based unless you later
  register permanent experts with `agent-creator`.
- This is a research tool, not investment advice.
