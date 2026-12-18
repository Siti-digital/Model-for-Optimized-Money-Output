"""CAPM inputs from price history, for products with no published capital market assumption.

For each ticker: download monthly dividend-adjusted closes (Yahoo Finance chart API, no key), save them to
data/market/etf/<TICKER>.csv, and estimate over a common window against IVV (U.S. large-cap proxy):
  beta, annualised volatility (monthly std x sqrt(12)), correlation with IVV.
Prints the `assumptions` block for data/universe/*.json; expected return = J.P. Morgan cash + beta x
(J.P. Morgan U.S. large cap - cash), filled in by src/cma.py.

Usage: python3 scripts/capm_estimate.py XLK XLF ...   [--start 2016-11 --end 2026-10] [--proxy-for BTC-USD=IBIT]
A ticker with a short history uses whatever months it has inside the window (reported as `window`).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "market" / "etf"
CMA = json.loads((ROOT / "data" / "cma.json").read_text())
URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1={p1}&period2={p2}"
       "&interval=1mo&events=div%2Csplit&includeAdjustedClose=true")
UA = "Mozilla/5.0 (X11; Linux x86_64) momo-research/1.0"


def fetch(ticker: str, start: str, end: str) -> list:
    p1 = int(datetime.strptime(start + "-01", "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    p2 = int(datetime.strptime(end + "-28", "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) + 5 * 86400
    req = urllib.request.Request(URL.format(t=ticker, p1=p1, p2=p2), headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)["chart"]["result"][0]
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                raise RuntimeError(f"{ticker}: download failed ({e})")
            time.sleep(2 + attempt * 3)
    ts, adj = d["timestamp"], d["indicators"]["adjclose"][0]["adjclose"]
    rows = []
    for t, v in zip(ts, adj):
        if v is None:
            continue
        month = datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m")
        if start <= month <= end:
            rows.append((month, float(v)))
    # keep the last price seen for each month
    out = {}
    for m, v in rows:
        out[m] = v
    return sorted(out.items())


def save(ticker: str, rows: list) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{ticker.replace('^', '').replace('=', '_')}.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["month", "adj_close"])
        w.writerows(rows)
    return path


def estimate(ticker: str, base: dict, rows: list, label: str | None = None) -> dict:
    px = dict(rows)
    months = [m for m in sorted(px) if m in base]
    if len(months) < 25:
        raise RuntimeError(f"{ticker}: only {len(months)} overlapping months with IVV")
    a = np.array([px[m] for m in months])
    b = np.array([base[m] for m in months])
    ra, rb = a[1:] / a[:-1] - 1, b[1:] / b[:-1] - 1
    beta = float(np.cov(ra, rb, ddof=1)[0, 1] / np.var(rb, ddof=1))
    vol = float(ra.std(ddof=1) * np.sqrt(12))
    rho = float(np.corrcoef(ra, rb)[0, 1])
    ac = CMA["asset_classes"]
    rf, rm = ac["us_cash"]["arithmetic"], ac["us_large_cap"]["arithmetic"]
    return {
        "method": "capm",
        "proxy_ticker": label or ticker,
        "history_file": f"data/market/etf/{(label or ticker).replace('^', '').replace('=', '_')}.csv",
        "window": f"{months[0]} to {months[-1]}, monthly ({len(ra)} returns), Yahoo Finance adjusted close",
        "beta": round(beta, 3), "volatility": round(vol, 4), "corr_us_large_cap": round(rho, 3),
        "expected_return_preview": round(rf + beta * (rm - rf), 4),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--start", default="2016-11")
    ap.add_argument("--end", default="2026-10")
    a = ap.parse_args()
    base_rows = fetch("IVV", a.start, a.end)
    save("IVV", base_rows)
    base = dict(base_rows)
    out = {}
    for t in a.tickers:
        try:
            rows = fetch(t, a.start, a.end)
            save(t, rows)
            out[t] = estimate(t, base, rows)
        except Exception as e:  # noqa: BLE001
            out[t] = {"error": str(e)}
        time.sleep(1)
    json.dump(out, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
