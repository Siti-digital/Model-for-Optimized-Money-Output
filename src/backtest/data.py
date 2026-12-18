"""Monthly total-return series for back-testing, per product (see data/backtest_proxies.json).

Order of sources for a product:
  1. its own ticker's history (data/market/history/<TICKER>.csv, Yahoo adjusted close = total return);
  2. before the product's inception, its documented proxy (spliced: proxy returns only for months the product
     itself does not have);
  3. products without a ticker: a documented blend of tickers, or a proxy;
  4. contractual products (CDs, MYGAs, savings, income annuities): their stated rate, every month.
Gross returns only; fees and taxes are applied by the back-test.
"""
from __future__ import annotations

import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
HIST = ROOT / "data" / "market" / "history"
PROXIES = json.loads((ROOT / "data" / "backtest_proxies.json").read_text())
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")


def ticker_of(p: Dict[str, Any]) -> Optional[str]:
    rf = (p.get("representative_fund") or "").strip()
    first = rf.split(" - ")[0].split(" ")[0].strip()
    return first if TICKER_RE.match(first or "") else None


def product_tickers(p: Dict[str, Any]) -> List[str]:
    """Every ticker this product's history may need (own, proxy, blend parts)."""
    out = []
    pid = p["id"]
    if pid in PROXIES["no_ticker"]:
        x = PROXIES["no_ticker"][pid]
        out += list(x.get("blend", {})) + ([x["proxy"]] if x.get("proxy") else [])
        return out
    t = ticker_of(p)
    if t:
        out.append(t)
        if t in PROXIES["proxies"]:
            out.append(PROXIES["proxies"][t]["proxy"])
    return out


@lru_cache(maxsize=None)
def _prices(ticker: str) -> Tuple[Tuple[str, float], ...]:
    f = HIST / f"{ticker}.csv"
    if not f.exists():
        return ()
    with f.open() as fh:
        rows = [(r["month"], float(r["adj_close"])) for r in csv.DictReader(fh) if r.get("adj_close")]
    return tuple(rows)


def ticker_returns(ticker: str) -> Dict[str, float]:
    """Month -> total return in that month (from the previous month-end)."""
    px = _prices(ticker)
    return {px[i][0]: px[i][1] / px[i - 1][1] - 1 for i in range(1, len(px)) if px[i - 1][1] > 0}


def _contract_rate(p: Dict[str, Any]) -> float:
    a = p.get("assumptions") or {}
    return float(a.get("rate", p.get("expected_return", 0.0)))


def product_returns(p: Dict[str, Any], months: Optional[List[str]] = None) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """(month -> gross total return, provenance). `months` is only needed for contractual products."""
    pid = p["id"]
    if p.get("vehicle") in PROXIES["contractual"]["vehicles"] or (p.get("assumptions") or {}).get("method") == "contractual":
        r = (1 + _contract_rate(p)) ** (1 / 12) - 1
        return ({m: r for m in (months or [])},
                {"source": "contractual rate", "rate": _contract_rate(p), "first": None, "last": None, "proxy": None})
    if pid in PROXIES["no_ticker"]:
        x = PROXIES["no_ticker"][pid]
        if "blend" in x:
            parts = {t: ticker_returns(t) for t in x["blend"]}
            common = sorted(set.intersection(*[set(v) for v in parts.values()])) if parts else []
            ret = {m: sum(w * parts[t][m] for t, w in x["blend"].items()) for m in common}
            return ret, {"source": "blend " + " / ".join(f"{w:.0%} {t}" for t, w in x["blend"].items()),
                         "reason": x["reason"], "first": common[0] if common else None,
                         "last": common[-1] if common else None, "proxy": None}
        ret = ticker_returns(x["proxy"])
        ks = sorted(ret)
        return ret, {"source": f"proxy {x['proxy']}", "reason": x["reason"], "first": ks[0] if ks else None,
                     "last": ks[-1] if ks else None, "proxy": x["proxy"]}
    t = ticker_of(p)
    if not t:
        return {}, {"source": "no history", "first": None, "last": None, "proxy": None}
    own = ticker_returns(t)
    prov = {"source": t, "first": min(own) if own else None, "last": max(own) if own else None, "proxy": None}
    if t in PROXIES["proxies"]:
        px = PROXIES["proxies"][t]
        pr = ticker_returns(px["proxy"])
        spliced = {m: v for m, v in pr.items() if not own or m < min(own)}
        if spliced:
            prov.update(proxy=px["proxy"], proxy_reason=px["reason"], proxy_months=len(spliced),
                        proxy_until=max(spliced))
            own = {**spliced, **own}
            prov["first"] = min(own)
    return own, prov


def common_months(series: List[Dict[str, float]]) -> List[str]:
    """Months covered by every series (continuous run ending at the latest common month)."""
    sets = [set(s) for s in series if s]
    if not sets:
        return []
    common = sorted(set.intersection(*sets))
    # keep only the final unbroken run of consecutive months
    def nxt(m):
        y, mm = int(m[:4]), int(m[5:])
        return f"{y + (mm == 12):04d}-{(mm % 12) + 1:02d}"
    run = [common[-1]] if common else []
    for m in reversed(common[:-1]):
        if nxt(m) == run[0]:
            run.insert(0, m)
        else:
            break
    return run
