"""Yahoo Finance via yfinance. Tier T2 ("unofficial").

Allowed ONLY for price / total-return / dividend history that T1 cannot supply (pre-2017 equity, ETF, gold,
REIT, commodity and crypto history). Never used for expense ratios, loads, holdings, P/E, fundamentals,
fund capital-gain distributions or mutual fund NAVs. Every series must pass scripts/validate_yahoo.py.

Raw daily files stay in data/raw/ (gitignored). Snapshots keep only derived monthly total returns and a
trailing dividend yield, never raw prices (S&P and other index owners restrict reproduction).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .common import Ctx, read_meta, write_raw

# ticker -> (role, needed history start). Mutual funds are excluded on purpose (NAVs come from no T1 source here).
TICKERS = {
    "^SP500TR": ("S&P 500 total return index", "1990-01-01"),
    "SPY": ("S&P 500 ETF (fallback for ^SP500TR)", "1994-01-01"),
    "^IXIC": ("NASDAQ Composite price index", "1990-01-01"),
    "QQQ": ("Nasdaq-100 ETF", "2000-01-01"),
    "AGG": ("US aggregate bond ETF", "2004-01-01"),
    "TLT": ("20+ year Treasury ETF", "2003-01-01"),
    "GLD": ("Physical gold ETF", "2005-01-01"),
    "VNQ": ("US REIT ETF", "2005-01-01"),
    "DBC": ("Broad commodity futures ETF", "2006-03-01"),
    "EFA": ("Developed ex-US equity ETF", "2002-01-01"),
    "BTC-USD": ("Bitcoin", "2015-01-01"),
    "^VIX": ("CBOE VIX (cross-check for FRED VIXCLS)", "1990-01-01"),
    "^GSPC": ("S&P 500 price index (gate anchor vs FRED SP500)", "2017-01-01"),
    "^TNX": ("10y Treasury yield x10 (gate anchor vs FRED DGS10)", "2000-01-01"),
}
ANCHORS = {"^GSPC", "^TNX"}
LICENCE = ("Unofficial: Yahoo Finance data via yfinance, for research use under Yahoo's terms. Index levels "
           "(S&P, Nasdaq, Cboe) are owned by their publishers; only derived monthly returns are redistributed.")


def raw_path(ctx: Ctx, ticker: str) -> Path:
    return ctx.raw / "yahoo" / f"{ticker.replace('^', 'IDX_')}.csv"


def fetch(ctx: Ctx) -> None:
    import yfinance as yf
    for t in TICKERS:
        try:
            df = yf.Ticker(t).history(period="max", interval="1d", auto_adjust=False, actions=True)
        except Exception as e:  # noqa: BLE001
            ctx.log(f"  Yahoo {t} FAILED: {type(e).__name__}")
            continue
        if df.empty:
            ctx.log(f"  Yahoo {t}: no data")
            continue
        if df.index.tz is not None:
            df.index = df.index.tz_localize(None)
        df.index = df.index.normalize()
        df.index.name = "date"
        write_raw(raw_path(ctx, t), df.to_csv().encode(), f"https://finance.yahoo.com/quote/{t}/history")
        ctx.log(f"  Yahoo {t:9s} {len(df):6d} rows {df.index[0].date()} -> {df.index[-1].date()}")


def load_daily(ctx: Ctx, ticker: str) -> tuple[pd.DataFrame, dict]:
    p = raw_path(ctx, ticker)
    df = pd.read_csv(p, parse_dates=["date"]).set_index("date").sort_index()
    return df, read_meta(p)


def monthly(df: pd.DataFrame) -> pd.DataFrame:
    """Month-end total return (from dividend/split-adjusted close) and trailing-12m dividend yield."""
    px = df["Adj Close"] if "Adj Close" in df else df["Close"]
    me = px.resample("ME").last().dropna()
    out = pd.DataFrame({"total_return": me.pct_change()})
    if "Dividends" in df:
        div = df["Dividends"].fillna(0).resample("ME").sum()
        close = df["Close"].resample("ME").last()
        out["dividend_yield_ttm"] = (div.rolling(12, min_periods=12).sum() / close).reindex(out.index)
    else:
        out["dividend_yield_ttm"] = np.nan
    splits = df["Stock Splits"].fillna(0) if "Stock Splits" in df else pd.Series(0, index=df.index)
    out["split_in_month"] = (splits.resample("ME").apply(lambda s: (s != 0).any())).reindex(out.index).fillna(False)
    return out.iloc[1:]
