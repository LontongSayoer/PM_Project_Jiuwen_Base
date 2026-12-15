# PM Desk

A paper-trading desk where you are the portfolio manager. Agents propose, test and advise. You make every decision. No real orders are placed.

The desk runs on **Claude Code** (original) or **Jiuwen** (ported). The engine (`pmdesk/`,
`./desk`, `config/`, dashboard) is the same on both; only the agent/command layer differs.
See `jiuwen/RUNNING_ON_JIUWEN.md` for the Jiuwen path.

## Set up (once)

```bash
python3.13 -m venv .venv   # needs Python 3.13 or newer
.venv/bin/pip install -e ".[dev]"
./scripts/verify.sh
```

- **Claude Code:** open this folder and accept the trust prompt, so the desk's permissions and protection hook apply.
- **Jiuwen:** install the skill in `jiuwen/pmdesk/`, add the permission rules from `jiuwen/pmdesk/permissions.yaml` to `~/.jiuwenswarm/config/config.yaml`, then just talk to the desk ("morning meeting", "research 3", ...).

## Your day

1. **Open the dashboard:** `./desk dashboard`, then go to http://127.0.0.1:5050.
2. **In Claude Code, type `/morning-meeting`.** Risk Management updates the macro board, then three analysts each propose one new strategy.
3. **Decide** on the dashboard or in Claude Code.

| You want to | Claude Code | Jiuwen | Dashboard |
|---|---|---|---|
| Test an idea | `/research 12` | "research 12" | SEND TO QR, then `/work-queue` |
| Check it can be traded | `/execution 12` | "execution 12" | SEND TO EXECUTION, then `/work-queue` |
| Approve it | `/approve 12` | "approve 12" | APPROVE |
| Get portfolio weights | `/portfolio` | "portfolio" | |
| Accept the weights | `/portfolio accept 3` | "portfolio accept 3" | ACCEPT |
| Reject, at any stage | `/reject 12 "too crowded"` | "reject 12 too crowded" | type a reason, REJECT |

Dashboard buttons only record decisions. Agents run only when you type a command (a slash command in Claude Code, plain words in Jiuwen). Decisions typed there ask you to confirm, which is what stops an agent deciding for you.

## The agents

| Agent | Job |
|---|---|
| `analyst-equity`, `analyst-macro`, `analyst-systematic` | One new idea each. They read every past idea and rejection reason first |
| `quant-researcher` | Backtests the idea under fixed guardrails |
| `execution-analyst` | Says whether it can be traded at $1M, and why |
| `pm-assistant` | Proposes weights after you approve, and explains them |
| `risk-manager` | Watches 45 macro indicators, your holdings and each strategy's assumptions |

Their instructions are in `.claude/agents/` (Claude Code) or `jiuwen/pmdesk/roles/` (Jiuwen) and are plain text you can edit.

## Where things are kept

- `data/pmdesk.db`: every idea, decision, test and holding. It is **not in git**, so back it up.
- `memory/strategy_log.md`: readable history of every idea and why it was rejected.
- `memory/assumptions/`: what each strategy depends on and whether it still holds.
- `strategies/<id>/`: the exact rules, code and reports.
- `config/`: your rules. `mandate.yaml` (risk limits), `guardrails.yaml` (backtest gates), `costs.yaml`, `instruments.yaml`, `macro_series.yaml`.

## Backtest guardrails

The method follows [quant-mind](https://github.com/LLMQuant/quant-mind): frozen typed specs, data dated by when it became public, stored hashes, and checks agents can't skip. quant-mind has no backtester, so the engine here is our own.

- Signals trade at the **next** close. The engine replays history to catch any use of future data.
- The last 25% of history is hidden, fixed on the first run, and opened once. Only you can allow a second look.
- Every variation counts as a trial and raises the bar.
- Costs are always charged, and the strategy must survive double costs.
- Code decides PASS, PASS WITH CAVEATS or FAIL. You can overrule it with a recorded reason.

The QR can also use the quantmind library for news and papers: `./desk quantmind install`. When tested in December 2026, its news source returned recent days but nothing from six months earlier, so multi-year news backtests are refused.

## Limits to keep in mind

- Free data leaves out delisted companies, so single-stock tests can't score better than PASS WITH CAVEATS.
- Futures histories contain roll jumps. Results are re-checked against ETFs.
- Economic series are today's revised figures, delayed to their usual release date.
- Credit-spread history on FRED covers only three years.
- USD/CNY stands in for offshore CNH. China's PMI and loan prime rate are looked up by the risk agent with a source.
- Costs and futures margins are estimates. Confirm them with a broker before using real money.
- The duplicate check can be fooled by a thorough rewrite, so every proposal shows its nearest past idea.
- The protection hook stops ordinary shortcuts, not deliberately disguised ones.
- Paper portfolio value uses price and dividend returns. It leaves out interest on cash, FX carry and borrow fees.

This is a research tool, not investment advice.
