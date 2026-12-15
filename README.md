# PM Desk

A paper-trading desk where you are the portfolio manager (PM). AI agents propose, test and advise; you make every decision. No real orders are placed.

The desk runs on **Jiuwen**. You talk to it in plain words, such as "morning meeting" or "research 12", and Jiuwen starts the right agents for you.

## Get started

### 1. Clone the repo and set it up (once)

```bash
git clone https://github.com/LontongSayoer/PM_Project_Jiuwen_Base.git
cd PM_Project_Jiuwen_Base

# Python environment (needs Python 3.13 or newer)
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
./scripts/verify.sh                      # quick offline check, a few seconds

# Install the desk skill into Jiuwen
mkdir -p ~/.jiuwenswarm/agent/workspace/skills
cp -r jiuwen/pmdesk ~/.jiuwenswarm/agent/workspace/skills/pmdesk
```

Then add the permission rules: copy the entries under `rules:` in `jiuwen/pmdesk/permissions.yaml` into the `permissions.rules` list in `~/.jiuwenswarm/config/config.yaml` (keep the rules already there), and restart Jiuwen. These rules make Jiuwen ask you before any decision is recorded and stop agents from opening the database directly.

### 2. Open the folder in Jiuwen and say "morning meeting"

The risk manager refreshes 45 macro indicators and checks every stored strategy assumption, then three analysts each propose one new strategy.

### 3. Say "dashboard"

Opens the dashboard at http://127.0.0.1:5050, showing the macro board, open ideas, backtest results and holdings.

## Commands

Type these in Jiuwen. Every command that records a decision asks you to confirm first.

| Say in Jiuwen | What happens |
|---|---|
| `morning meeting` | Macro board refreshed, desk status OK / WATCH / ACT, three new proposals |
| `research 12` | The quant researcher backtests idea 12 under the guardrails and gives a verdict |
| `execution 12` | The execution analyst checks whether idea 12 can be traded at $1M |
| `approve 12` | Approves idea 12 |
| `portfolio` | The PM assistant proposes portfolio weights and explains them |
| `portfolio accept 3` | Accepts proposed portfolio 3 (paper holdings change) |
| `reject 12 too crowded` | Rejects idea 12 at any stage; the reason is shown to future analysts |
| `work queue` | Runs everything you queued on the dashboard |
| `dashboard` | Opens the dashboard |

Dashboard buttons only record or queue your decisions. Agents run only when you type a command in Jiuwen.

For a step-by-step walkthrough, see `jiuwen/USER_GUIDE.md`; for setup details, see `jiuwen/RUNNING_ON_JIUWEN.md`.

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
