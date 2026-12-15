"""SQLite store. Agents reach it only through the CLI; decisions and results are append-only."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

from pmdesk.models import Status
from pmdesk.settings import DeskError, config, data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS strategies(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, analyst TEXT NOT NULL, title TEXT NOT NULL,
  status TEXT NOT NULL, proposal TEXT NOT NULL, nearest TEXT);
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, analyst TEXT NOT NULL, title TEXT NOT NULL,
  proposal TEXT NOT NULL, outcome TEXT NOT NULL, match_id INTEGER, score REAL);
CREATE TABLE IF NOT EXISTS decisions(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, strategy_id INTEGER, portfolio_id INTEGER,
  action TEXT NOT NULL, reason TEXT NOT NULL, stage TEXT NOT NULL, via TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trials(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, strategy_id INTEGER NOT NULL, trial_hash TEXT NOT NULL,
  kind TEXT NOT NULL, sharpe REAL, UNIQUE(strategy_id, trial_hash));
CREATE TABLE IF NOT EXISTS holdouts(
  strategy_id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, split TEXT NOT NULL, end TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS backtests(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, strategy_id INTEGER NOT NULL, kind TEXT NOT NULL,
  trial_hash TEXT NOT NULL, verdict TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL, ref_id INTEGER, agent TEXT NOT NULL,
  body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS execution_reviews(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, strategy_id INTEGER NOT NULL, verdict TEXT NOT NULL,
  result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assumptions(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, strategy_id INTEGER NOT NULL, author TEXT NOT NULL,
  text TEXT NOT NULL, evidence TEXT NOT NULL, trigger TEXT, status TEXT NOT NULL DEFAULT 'HOLDING',
  checked_at TEXT, last_value REAL);
CREATE TABLE IF NOT EXISTS macro_manual(
  series TEXT NOT NULL, obs_date TEXT NOT NULL, value REAL NOT NULL, source TEXT NOT NULL,
  created_at TEXT NOT NULL, PRIMARY KEY(series, obs_date));
CREATE TABLE IF NOT EXISTS macro_snapshots(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS portfolio_proposals(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS holdings(
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, portfolio_id INTEGER, cash REAL NOT NULL, nav REAL NOT NULL,
  positions TEXT NOT NULL);
"""
APPEND_ONLY = ("decisions", "trials", "holdouts", "backtests", "execution_reviews", "holdings", "attempts")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _create(con) -> None:
    con.executescript(SCHEMA)
    for table in APPEND_ONLY:
        for verb in ("UPDATE", "DELETE"):
            con.execute(
                f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )
    con.execute("PRAGMA user_version=1")


@contextmanager
def connect(write: bool = True):
    """One transaction: commits on success, rolls back on any error. Readers never wait for writers."""
    con = sqlite3.connect(data_dir() / "pmdesk.db", timeout=120, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        if not con.execute("PRAGMA user_version").fetchone()[0]:
            _create(con)
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def insert(con, table: str, **cols) -> int:
    cols.setdefault("created_at", now())
    names = ",".join(cols)
    marks = ",".join("?" * len(cols))
    values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in cols.values()]
    return con.execute(f"INSERT INTO {table}({names}) VALUES({marks})", values).lastrowid


JSON_COLS = {"proposal", "nearest", "result", "trigger", "positions"}


def rows(con, sql: str, *args) -> list[dict]:
    out = []
    for row in con.execute(sql, args):
        item = dict(row)
        for key in JSON_COLS & item.keys():
            if isinstance(item[key], str):
                item[key] = json.loads(item[key])
        out.append(item)
    return out


def one(con, sql: str, *args) -> dict | None:
    found = rows(con, sql, *args)
    return found[0] if found else None


def strategy(con, strategy_id: int) -> dict:
    found = one(con, "SELECT * FROM strategies WHERE id=?", strategy_id)
    if not found:
        raise DeskError(f"no strategy {strategy_id}")
    return found


def set_status(con, strategy_id: int, status: Status) -> None:
    con.execute("UPDATE strategies SET status=? WHERE id=?", (status.value, strategy_id))


def require_status(strat: dict, *allowed: Status) -> None:
    if strat["status"] not in {s.value for s in allowed}:
        names = ", ".join(s.value for s in allowed)
        raise DeskError(f"strategy {strat['id']} is {strat['status']}; this step needs {names}")


def current_holdings(con) -> dict:
    found = one(con, "SELECT * FROM holdings ORDER BY id DESC LIMIT 1")
    notional = float(config("mandate")["notional_usd"])
    return found or {"id": None, "created_at": None, "cash": notional, "nav": notional, "positions": {}}
