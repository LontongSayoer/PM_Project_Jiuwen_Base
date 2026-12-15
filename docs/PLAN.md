# PM Desk: a multi-agent portfolio workflow with you as portfolio manager

## Context

You want a daily investment desk where agents do the work and you make every decision. Analysts propose strategies, a Quantitative Researcher (QR) tests the ones you like, Execution judges whether they can be traded, PM_assistant advises on the portfolio, and Risk Management watches macro. A database of every past proposal and rejection reason stops analysts from repeating themselves.

`PM_Project` currently holds only a README and `.gitignore`, so this is a new build.

**Your decisions so far**

| Topic | Choice |
|---|---|
| QR agent | quant-mind's guardrail principles and a new backtest engine here; QR may also use the quantmind library in a backtest when needed |
| Universe | US stocks, ETFs, futures, FX, commodities (daily data) |
| Start | You type a command; no scheduling |
| Portfolio | Empty paper portfolio, $1,000,000 |
| Mandate | Long/short, gross exposure up to 150%, 10% volatility target |
| Analysts | 3 specialists, 1 idea each per day |
| Interface | Local web dashboard, Bloomberg-terminal look |

**What I found in quant-mind:** it has no backtester and no backtest guardrails. It extracts cited, time-stamped knowledge from papers and news. What carries over is its discipline:

| quant-mind rule | Source in quant-mind | Becomes, in our backtests |
|---|---|---|
| `as_of` and `available_at` on every record | `quantmind/knowledge/_base.py` | Data is usable only after its publication date |
| Strict, frozen typed records | same file | Strategy spec is frozen and hashed before testing |
| Provenance and content hashes | `SourceRef`, `ArtifactMeta` | Every result stores its data, code and config hashes |
| One fixed verification script | `scripts/verify.sh` | Pass/fail gates computed by code, not by the agent |
| Hook that blocks bypassing checks | `scripts/hooks/pre_tool_use_no_bypass.py` | Jiuwen permission rules protecting guardrails, holdout and your decisions |

## Daily workflow

```
morning meeting
  ├─ Risk Management: macro changes → effect on holdings and assumptions
  └─ 3 Analysts: read strategy database → novelty check → 1 proposal each
                         │
YOU ── reject + reason ──┤ (stored, never re-proposed)
    └─ interesting ─► research ID ─► QR: spec → backtest → gates → report
YOU ── reject + reason ──┤
    └─ satisfied ──► execution ID ─► EXECUTABLE / CONDITIONAL / NOT, and why
YOU ── reject + reason ──┤
    └─ approve ────► portfolio ─► PM_assistant: proposed weights, and why
YOU ── accept / reject the new portfolio ─► paper holdings updated
```

- Decisions are buttons on the dashboard, with equivalent commands in Jiuwen ("reject 12 too crowded", "approve 12"). A rejection can't be saved without a reason, at any stage.
- The dashboard records decisions and shows what is waiting. Agents run only when you say a command in Jiuwen, so a click never starts usage. "work queue" runs everything you have queued.
- No real orders and no broker connection.

## Agents (`jiuwen/pmdesk/roles/`)

Subagents can't talk to you or to each other directly, so the main Jiuwen session coordinates and the database carries the handoffs.

| Agent | Job | Cannot |
|---|---|---|
| `analyst-equity`, `analyst-macro`, `analyst-systematic` | Search the database, research, then submit a thesis, why now, instruments, signal, horizon, risks, what would prove it wrong, and how it differs from the nearest past idea | Skip the novelty check |
| `quant-researcher` | Turn a proposal into a frozen spec and signal code, use the quantmind library if the idea needs it, run the engine, explain the results | Change gates, costs or the holdout |
| `execution-analyst` | Check liquidity, contract sizing at $1M, margin, shorting, roll and FX carry costs, turnover, capacity; list the conditions | Alter the strategy |
| `pm-assistant` | Explain optimizer weights, before/after risk, and what to trim | Change holdings |
| `risk-manager` | Daily macro changes, estimated impact on holdings, assumption breaches | Trade or rebalance |

## Components

```
PM_Project/
├── jiuwen/pmdesk/             SKILL.md (desk rules, commands), roles/, permissions.yaml
├── config/                    mandate.yaml, guardrails.yaml, costs.yaml, macro_series.yaml
├── pmdesk/
│   ├── models.py  db.py  cli.py       typed records, SQLite, the only write path for agents
│   ├── novelty.py                     duplicate check
│   ├── data/                          Yahoo + FRED loaders, cache, publication lags
│   ├── backtest/                      engine, costs, gates, statistics
│   ├── research/quantmind_bridge.py   optional quantmind access for QR
│   ├── execution.py  portfolio.py  macro.py
│   └── dashboard/                     Flask app, templates, static
├── strategies/<id>/           spec.yaml, signal.py, report.md
├── memory/                    assumptions and desk history (readable, in git)
├── scripts/verify.sh   tests/
└── data/                      database and price cache (git-ignored)
```

### 1. Strategy database and novelty check
- SQLite tables: `strategies`, `decisions` (append-only, with reasons), `backtests`, `execution_reviews`, `assumptions`, `macro_snapshots`, `portfolio_proposals`, `holdings`.
- Each strategy has a fingerprint: asset class, signal family, economic driver, instruments, horizon, direction.
- `pmdesk propose` compares it with **every** past idea, including pending, approved and same-day ones, using fingerprint overlap plus text similarity (scikit-learn, already installed).
  - Too similar: refused, and the analyst is shown the match and your rejection reason. Up to 3 attempts, then it reports "no novel idea today" rather than padding.
  - Borderline: accepted, with the nearest match displayed to you.
- The thresholds are starting guesses. I'll tune them on a small set of known duplicates and non-duplicates.

### 2. Memory folder
- `memory/assumptions/<strategy-id>.md`: each assumption with its evidence, a measurable trigger (for example "2s10s stays above 0"), status (HOLDING / WATCH / BROKEN) and last check date.
- `memory/desk_assumptions.md`: shared assumptions on costs, risk-free rate and mandate.
- `memory/strategy_log.md`: readable export of the database, so history survives in git.
- The analyst drafts assumptions, QR and Execution add theirs, and Risk Management checks them daily.

### 3. Backtest engine and guardrails
A small pandas/NumPy engine. `signal.py` returns target weights; the engine controls data, timing and costs.

| Guardrail | Enforcement |
|---|---|
| No look-ahead | Trades happen the session after the signal. The engine re-runs the signal on truncated history; any changed past weight fails the test |
| Frozen spec | Hypothesis, parameters and periods are hashed before the first run; a change counts as a new trial |
| Locked holdout | The most recent 25% of history is withheld and opened once. Reopening needs your approval |
| Trial counting | Every run is logged, and the Deflated Sharpe Ratio penalises repeated attempts |
| Costs always on | Commission, spread, slippage, borrow, roll and FX carry; repeated at 2x cost |
| Robustness | Walk-forward windows, nearby parameters, sub-periods, benchmark comparison |
| Reproducible | Data, code and config hashes are saved with each result |

Starting gates, editable only by you in `guardrails.yaml`: holdout net Sharpe ≥ 0.5, still profitable at 2x costs, maximum drawdown ≤ 20%, holdout Sharpe at least half of in-sample, ≥ 30 independent trades, Deflated Sharpe ≥ 0.95 (warning only). The verdict is PASS, PASS WITH CAVEATS or FAIL. You can overrule it with a recorded reason.

#### Using the quantmind library when needed
The QR decides per strategy and records the choice and reason in `spec.yaml` (`uses_quantmind: true/false`). Price-only strategies normally won't need it. Since quantmind can't simulate trades, it supplies inputs and our engine always runs the backtest, so every gate above still applies.

| When the strategy needs | quantmind feature | Needs a paid API key? |
|---|---|---|
| News or event signals | `collect_news` (PR Newswire), stored as `News` cards with `available_at` | No |
| News searched as of a past date | `LocalKnowledgeLibrary` with `SemanticQuery(available_at_before=...)` | Yes, for embeddings |
| A method taken from a paper | `PaperFlow`, with page citations | Yes, for an LLM |

- **No look-ahead:** the bridge passes the engine only items whose `available_at` is before the signal time. Items without that date are refused. The truncated-history test covers these signals too.
- **Reproducible:** the quantmind commit, source links and content hashes are saved with the result. Backtests read the saved dataset, never live news.
- **Isolated:** it is installed in its own `.venv-quantmind`, pinned to commit `10e9dbd`, because its dependencies are heavy. The bridge exchanges files with it. Your local quant-mind checkout isn't touched.
- **Without a key:** the key-based features are reported as unavailable, and everything else works. The QR asks you before any paid call.
- **Pattern to follow:** `projects/pit_news_desk/news_desk.py` (`search_as_of`) in your local checkout.

### 4. Risk Management
- `macro_series.yaml` covers all 45 indicators on your Macro Market Board, in its seven groups and with its "why" and "watch" text.
- FRED and Yahoo supply most of them. I tested 3 FRED and 11 Yahoo series today and all returned data. China PMI and some Asian policy rates have no confirmed free feed, so they'll be looked up with a cited source or shown as "stale", never guessed.
- Daily output: 1-day, 1-week and 1-month changes, how unusual each move is, estimated P&L effect from holdings' macro sensitivities, stress scenarios, assumption breaches, and an overall OK / WATCH / ACT.
- While the portfolio is empty, it reports macro changes and their effect on strategies in the pipeline.

### 5. PM_assistant
- Each approved strategy is a sleeve. Weights come from a `cvxpy` optimizer using shrunk covariance, within the mandate limits and a 25% risk cap per sleeve; the remainder stays in T-bills.
- It explains each weight, the correlation with existing sleeves, and volatility, drawdown and gross exposure before and after.
- Adapts `ledoit_wolf_shrinkage` and the stress logic in `check` from `news_pipeline/risk_analysis.py`. That repo isn't changed.

### 6. Dashboard
`python -m pmdesk dashboard` serves http://127.0.0.1:5050, on your Mac only. Black background, amber monospace text, dense panels, a command line and function keys. No Bloomberg name or logo.

| Key | Screen |
|---|---|
| F1 DESK | Waiting decisions, today's risk status, portfolio summary |
| F2 IDEAS | Proposals with nearest past match; Reject / Send to QR |
| F3 QR | Equity curve, drawdown, gates, trial count; Reject / Send to Execution |
| F4 EXEC | Verdict, costs, conditions; Reject / Approve |
| F5 PORT | Holdings, proposed changes; Accept / Reject |
| F6 MACRO | Daily change table, holdings impact, your TradingView charts |
| F7 MEM | Searchable strategy history, rejection reasons, assumptions |

Reuses the bundled Chart.js in `news_pipeline/dashboard/static/vendor/` and the chart embeds from your Macro Market Board.

### 7. Protection rules
`jiuwen/pmdesk/permissions.yaml` follows the idea of quant-mind's hook, using Jiuwen's permission engine. Agents must ask before editing `config/`, the skill or the engine, can't open the database outside the CLI, and every decision asks you first. The engine itself refuses a second holdout opening. As in quant-mind, it is a mechanical check: it catches normal shortcuts, not deliberately disguised commands. Hashes stored with each result make later tampering visible.

## Known limits
- **Single stocks:** free data omits delisted companies, which flatters results. These backtests can score no higher than PASS WITH CAVEATS.
- **Futures:** Yahoo's continuous contracts have roll jumps. QR must confirm the result on an ETF proxy where one exists, otherwise it carries a caveat.
- **Economic data:** FRED's standard download gives revised figures, not what was known at the time. The engine applies publication lags and flags this. A free FRED API key could later add original vintages.
- **News history:** how far back quantmind's PR Newswire collection reaches is untested. If it is too short for a holdout, the QR reports "insufficient history" instead of a verdict.
- **Estimates:** macro impact comes from historical sensitivities, so it is a guide and not a forecast.

## Build order
0. Save this plan in the repo as `docs/PLAN.md`.
1. Project setup, typed records, database, CLI, novelty check, memory export.
2. Data loaders and backtest engine, with guardrail tests written first; then the quantmind bridge.
3. Macro monitor, execution checks, portfolio optimizer.
4. Jiuwen skill: role cards, command procedures, permission rules.
5. Dashboard.
6. Full dry run, then a README covering daily use.

Work goes on a `feat/pm-desk` branch with local commits per stage. I won't push until you say so. Dependencies (Flask, pytest, ruff and the libraries you already have) go in a project `.venv` on Python 3.13.

## Verification
- `scripts/verify.sh`: lint plus offline tests, using fixed sample data.
- **Guardrail tests that must fail the strategy:** a signal that peeks at tomorrow, a second holdout opening, a spec edited after freezing, zero costs, random signals tried many times.
- **Engine accuracy:** SPY buy-and-hold matches an independent calculation; a hand-computed five-day example matches to the cent.
- **quantmind bridge:** an item published after the signal time, or with no `available_at`, is refused; a small live news collection reaches the engine; price-only backtests run with quantmind not installed.
- **Novelty:** a reworded rejected idea is refused and a genuinely different one is accepted.
- **Permission rules:** an agent's attempt to edit guardrails or record your decision is stopped or sent to you.
- **End to end, on a separate test database:** say "morning meeting", reject one idea, take another through QR, Execution and PM_assistant, accept the portfolio, and re-run Risk Management to see holdings impact. Then confirm the next meeting avoids the rejected idea.
- **Dashboard:** open every screen in a browser, exercise each button, and confirm the database matches.
