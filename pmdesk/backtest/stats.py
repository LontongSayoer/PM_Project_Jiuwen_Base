"""Performance statistics on daily returns."""

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew

DAYS = 252


def sharpe(excess: pd.Series) -> float:
    sd = excess.std()
    return float(excess.mean() / sd * np.sqrt(DAYS)) if len(excess) > 20 and sd > 1e-12 else 0.0


def drawdown(returns: pd.Series) -> pd.Series:
    equity = (1 + returns).cumprod()
    return equity / equity.cummax().clip(lower=1.0) - 1


def summary(net: pd.Series, rf: pd.Series) -> dict:
    years = len(net) / DAYS
    growth = float((1 + net).prod())
    return {
        "start": str(net.index[0].date()), "end": str(net.index[-1].date()), "years": round(years, 2),
        "annual_return": round(growth ** (1 / years) - 1, 4) if growth > 0 else -1.0,
        "annual_vol": round(float(net.std() * np.sqrt(DAYS)), 4),
        "sharpe": round(sharpe(net - rf), 3),
        "max_drawdown": round(float(-drawdown(net).min()), 4),
    }


def deflated_sharpe(excess: pd.Series, trial_sharpes: list[float]) -> float:
    """Probability that the true Sharpe beats the best expected from luck over all trials.

    Bailey and Lopez de Prado (2014). `trial_sharpes` are annualised.
    """
    n, sr = len(excess), sharpe(excess) / np.sqrt(DAYS)
    trials = len(trial_sharpes)
    hurdle = 0.0
    if trials > 1:
        spread = max(np.std(trial_sharpes, ddof=1) / np.sqrt(DAYS), 1 / np.sqrt(n))
        gamma = 0.5772156649
        hurdle = spread * ((1 - gamma) * norm.ppf(1 - 1 / trials) + gamma * norm.ppf(1 - 1 / (trials * np.e)))
    var = 1 - skew(excess) * sr + (kurtosis(excess, fisher=False) - 1) / 4 * sr**2
    return float(norm.cdf((sr - hurdle) * np.sqrt(n - 1) / np.sqrt(max(var, 1e-9))))
