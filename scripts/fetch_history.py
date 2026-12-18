"""Download full monthly total-return price history for back-testing (Yahoo Finance adjusted close, no key).

Saves data/market/history/<TICKER>.csv (month, adj_close) and data/market/history/manifest.json (ticker, first and
last month, source URL, retrieval date). Usage (repo root):
  python3 scripts/fetch_history.py IVV AGG ...      specific tickers
  python3 scripts/fetch_history.py --products EQ BD  tickers (and proxies) behind these product ids
  python3 scripts/fetch_history.py --all             every product in the universe plus every proxy
"""
from __future__ import annotations

import csv
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from capm_estimate import fetch  # noqa: E402

OUT = ROOT / "data" / "market" / "history"
START = "1990-01"


def last_complete_month() -> str:
    t = date.today()
    y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    return f"{y:04d}-{m:02d}"


def tickers_for_products(ids):
    from backtest.data import product_tickers  # noqa: WPS433
    from cma import load_universe
    items, _, _ = load_universe()
    prods = {p["id"]: p for p in items}
    out = set()
    for pid in ids or prods:
        out |= set(product_tickers(prods[pid]))
    return sorted(out)


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "--all":
        tickers = tickers_for_products(None)
    elif args and args[0] == "--products":
        tickers = tickers_for_products(args[1:])
    else:
        tickers = [a.upper() for a in args]
    OUT.mkdir(parents=True, exist_ok=True)
    man_path = OUT / "manifest.json"
    manifest = json.loads(man_path.read_text()) if man_path.exists() else {}
    end = last_complete_month()
    for t in tickers:
        try:
            rows = fetch(t, START, end)
        except Exception as e:  # noqa: BLE001
            print(f"{t}: FAILED {e}")
            continue
        if not rows:
            print(f"{t}: no data")
            continue
        with (OUT / f"{t}.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["month", "adj_close"])
            w.writerows(rows)
        manifest[t] = {"first": rows[0][0], "last": rows[-1][0], "months": len(rows),
                       "source": f"https://query1.finance.yahoo.com/v8/finance/chart/{t} (monthly, adjusted close)",
                       "retrieved": date.today().isoformat()}
        print(f"{t}: {rows[0][0]} .. {rows[-1][0]} ({len(rows)} months)")
        time.sleep(0.8)
    man_path.write_text(json.dumps(dict(sorted(manifest.items())), indent=1) + "\n")


if __name__ == "__main__":
    main()
