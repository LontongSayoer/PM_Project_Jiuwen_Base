"""Price and macro history from free sources, cached once a day."""

import contextlib
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from pmdesk.settings import DeskError, config, data_dir, macro_series

FIELDS = ["open", "high", "low", "close", "volume"]
HKMA = ("https://api.hkma.gov.hk/public/market-data-and-statistics/daily-monetary-statistics/"
        "daily-figures-interbank-liquidity?pagesize=1000")


def us_today() -> date:
    return datetime.now(ZoneInfo("America/New_York")).date()


def _cache(kind: str, key: str):
    folder = data_dir() / "cache" / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (key.replace("^", "_").replace("=", "_") + ".parquet")


def _fresh(path, max_age_hours: float = 4) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < max_age_hours * 3600


def _download_prices(tickers: list[str]) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    raw = yf.download(tickers, period="max", auto_adjust=True, progress=False, group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        if t not in raw.columns.get_level_values(0):
            continue
        frame = raw[t].rename(columns=str.lower)[FIELDS].dropna(subset=["close"])
        if len(frame):
            frame.index = pd.DatetimeIndex(frame.index).tz_localize(None).normalize()
            out[t] = frame[~frame.index.duplicated(keep="last")]
    return out


def _fx_bars(yahoo: pd.DataFrame, official: pd.Series) -> pd.DataFrame:
    """Daily FX from the Fed's noon rates, extended past their last release with Yahoo.

    Yahoo's FX "close" has been the price at the START of the day since about 2022, a day behind other
    markets, which fakes predictability. The next bar's open is the better end-of-day price.
    """
    end_of_day = yahoo["open"].shift(-1).fillna(yahoo["close"])
    close = pd.concat([official, end_of_day[end_of_day.index > official.index[-1]]])
    return pd.DataFrame({**dict.fromkeys(("open", "high", "low", "close"), close), "volume": 0.0})


def prices(tickers: list[str], *, include_today: bool = False) -> dict[str, pd.DataFrame]:
    """Adjusted daily bars per ticker. Today's unfinished bar is dropped unless asked for."""
    tickers = sorted(set(tickers))
    stale = [t for t in tickers if not _fresh(_cache("prices", t))]
    if stale:
        fx = config("instruments")["fx"]
        for t, frame in _download_prices(stale).items():
            (_fx_bars(frame, fred(fx[t]["spot"])) if t in fx else frame).to_parquet(_cache("prices", t))
    out, missing = {}, []
    for t in tickers:
        path = _cache("prices", t)
        if not path.exists():
            missing.append(t)
            continue
        frame = pd.read_parquet(path)
        out[t] = frame if include_today else frame[frame.index.date < us_today()]
    if missing:
        raise DeskError(f"no price data for {', '.join(missing)}; check the Yahoo ticker")
    return out


def _download_fred(code: str) -> pd.Series:
    last = None
    for attempt in range(3):
        try:
            r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": code}, timeout=30)
            r.raise_for_status()
            frame = pd.read_csv(io.StringIO(r.text), index_col=0, parse_dates=True)
            return pd.to_numeric(frame.iloc[:, 0], errors="coerce").dropna().astype(float)
        except (requests.RequestException, ValueError, IndexError) as exc:
            last = exc
            time.sleep(1 + attempt)
    raise DeskError(f"FRED series {code} unavailable: {type(last).__name__}")


def _download_hkma() -> pd.Series:
    r = requests.get(HKMA, timeout=30)
    r.raise_for_status()
    records = r.json()["result"]["records"]
    s = pd.Series({pd.Timestamp(x["end_of_date"]): x["disc_win_base_rate"] for x in records}, dtype=float)
    return s.dropna().sort_index()


def _series(kind: str, key: str, fetch) -> pd.Series:
    path = _cache(kind, key)
    if not _fresh(path):
        try:
            fetch().to_frame("value").to_parquet(path)
        except (DeskError, requests.RequestException):
            if not path.exists():  # an older copy is still usable; its date is always shown
                raise
    return pd.read_parquet(path)["value"]


def fred(code: str) -> pd.Series:
    """Latest revision of a FRED series, indexed by observation date."""
    return _series("fred", code, lambda: _download_fred(code))


def prefetch(fred_codes: list[str], tickers: list[str] = ()) -> None:
    """Warm the cache in parallel. Failures are left for the later, reported read."""
    def quiet(fn, arg):
        with contextlib.suppress(DeskError, requests.RequestException):
            fn(arg)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda c: quiet(fred, c), dict.fromkeys(fred_codes)))
    if tickers:
        quiet(lambda t: prices(t, include_today=True), list(tickers))


def macro_history(series_id: str, manual: list[dict] | None = None, *, include_today: bool = False) -> pd.Series:
    """Observation-dated history for one board indicator, plus any hand-entered readings."""
    spec = macro_series()[series_id]
    if spec["provider"] == "fred":
        s = fred(spec["code"])
    elif spec["provider"] == "yahoo":
        s = prices([spec["code"]], include_today=include_today)[spec["code"]]["close"]
    elif spec["provider"] == "hkma":
        s = _series("hkma", "base_rate", _download_hkma)
    else:
        s = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    extra = [m for m in manual or [] if m["series"] == series_id]
    if extra:
        add = pd.Series({pd.Timestamp(m["obs_date"]): m["value"] for m in extra}, dtype=float)
        s = add if s.empty else pd.concat([s[~s.index.isin(add.index)], add])
    return s.sort_index()


def as_known(series: pd.Series, lag_days: int, calendar: pd.DatetimeIndex) -> pd.Series:
    """The latest value already published on each calendar day."""
    shifted = series.copy()
    shifted.index = shifted.index + pd.Timedelta(days=lag_days)
    shifted = shifted[~shifted.index.duplicated(keep="last")].sort_index()
    return shifted.reindex(calendar.union(shifted.index)).ffill().reindex(calendar)


@lru_cache
def asset_kind(ticker: str) -> str:
    """future, fx, etf or stock."""
    cfg = config("instruments")
    if ticker in cfg["futures"]:
        return "future"
    if ticker in cfg["fx"]:
        return "fx"
    if ticker in cfg["etfs"]:
        return "etf"
    if ticker.endswith(("=F", "=X")):
        raise DeskError(f"{ticker} is not in config/instruments.yaml, so its costs and size are unknown")
    path = data_dir() / "cache" / "kinds.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    if ticker not in known:
        import yfinance as yf

        try:
            known[ticker] = "etf" if yf.Ticker(ticker).get_info().get("quoteType") == "ETF" else "stock"
        except Exception:  # yfinance raises many types; 'stock' is the cautious answer and is not cached
            return "stock"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(known, indent=1))
    return known[ticker]
