# PM Desk

A paper-trading desk where you are the portfolio manager. Agents propose, test and advise. You make every decision. No real orders are placed.

The desk runs on **Jiuwen**. You talk to it in plain words ("morning meeting", "research 12"), and Jiuwen runs the agents through the desk skill in `jiuwen/pmdesk/`. For a step-by-step guide, read `jiuwen/USER_GUIDE.md`.

## Set up (once)

```bash
python3.13 -m venv .venv   # needs Python 3.13 or newer
.venv/bin/pip install -e ".[dev]"
./scripts/verify.sh
```

Then connect it to Jiuwen:

1. **Install the desk skill.** Copy `jiuwen/pmdesk/` to `~/.jiuwenswarm/agent/workspace/skills/pmdesk/`, or use Jiuwen's skill installer.
2. **Add the permission rules.** Append the `rules:` entries from `jiuwen/pmdesk/permissions.yaml` to `permissions.rules` in `~/.jiuwenswarm/config/config.yaml`, then restart Jiuwen. These make every decision ask you first and stop agents opening the database directly.
3. **Open this folder in Jiuwen** and talk to the desk.

More detail: `jiuwen/RUNNING_ON_JIUWEN.md`.

## Your day

1. **Open the dashboard:** `./desk dashboard`, then go to http://127.0.0.1:5050.
2. **In Jiuwen, say "morning meeting".** Risk Management updates the macro board, then three analysts each propose one new strategy.
3. **Decide** on the dashboard or in Jiuwen.

| You want to | Say in Jiuwen | Or on the dashboard |
|---|---|---|
| Test an idea | "research 12" | SEND TO QR, then say "work queue" |
| Check it can be traded | "execution 12" | SEND TO EXECUTION, then say "work queue" |
| Approve it | "approve 12" | APPROVE |
| Get portfolio weights | "portfolio" | |
| Accept the weights | "portfolio accept 3" | ACCEPT |
| Reject, at any stage | "reject 12 too crowded" | type a reason, REJECT |
| Run what you queued on the dashboard | "work queue" | |

Dashboard buttons only record decisions. Agents run only when you say a command in Jiuwen. Jiuwen asks you to confirm every decision before it is recorded, which is what stops an agent deciding for you.

## The agents

| Agent | Job |
|---|---|
| `analyst-equity`, `analyst-macro`, `analyst-systematic` | One new idea each. They read every past idea and rejection reason first |
| `quant-researcher` | Backtests the idea under fixed guardrails |
| `execution-analyst` | Says whether it can be traded at $1M, and why |
| `pm-assistant` | Proposes weights after you approve, and explains them |
| `risk-manager` | Watches 45 macro indicators, your holdings and each strategy's assumptions |

Their instructions are role cards in `jiuwen/pmdesk/roles/`, plain text you can edit. The desk rules and command steps are in `jiuwen/pmdesk/SKILL.md`.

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
- Jiuwen's permission rules stop ordinary shortcuts, not deliberately disguised ones. The engine's own checks (frozen specs, one holdout opening, trial counting) hold either way.
- Paper portfolio value uses price and dividend returns. It leaves out interest on cash, FX carry and borrow fees.

This is a research tool, not investment advice.
