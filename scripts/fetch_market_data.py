#!/usr/bin/env python3
"""Download market/macro history once and save it under data/market/ so the app needs no login.

Keys are read from .env (FRED_API_KEY, BLS_API_KEY, BEA_API_KEY, SEC_EDGAR_USER_AGENT).
A source whose key is empty is skipped with a message. Key values are never printed or saved.
Standard library + numpy only.

  python scripts/fetch_market_data.py              # fetch every source that is available
  python scripts/fetch_market_data.py --only treasury,fiscal
  python scripts/fetch_market_data.py --check-cma  # compare saved history with data/cma.json
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "market"
TODAY = dt.date.today().isoformat()
UA_DEFAULT = "momo-research-script/1.0"
TIMEOUT, RETRIES = 45, 3

FRED_SERIES = {
    "DGS3MO": "3-month Treasury constant maturity yield, % (daily)",
    "DGS2": "2-year Treasury constant maturity yield, % (daily)",
    "DGS10": "10-year Treasury constant maturity yield, % (daily)",
    "DGS30": "30-year Treasury constant maturity yield, % (daily)",
    "DFII10": "10-year TIPS real yield, % (daily)",
    "T10YIE": "10-year breakeven inflation, % (daily)",
    "CPIAUCSL": "CPI-U all items, seasonally adjusted, index 1982-84=100 (monthly)",
    "BAA10Y": "Moody's Baa corporate yield minus 10-year Treasury, % (daily)",
    "BAMLC0A0CM": "ICE BofA US corporate index option-adjusted spread, % (daily)",
    "SP500": "S&P 500 index level, price only (daily, FRED keeps ~10 years)",
    "NASDAQCOM": "NASDAQ Composite index (daily)",
    "POILWTIUSDM": "Global price of WTI crude, USD/barrel (monthly)",
    "PALLFNFINDEXM": "Global price index of all commodities, 2016=100 (monthly)",
    "GOLDPMGBD228NLBM": "Gold fixing price 3:00 PM London, USD/oz (daily; may be unavailable)",
}
BLS_SERIES = {"CUUR0000SA0": "CPI-U, U.S. city average, all items, not seasonally adjusted (monthly)"}
TREASURY_COLS = ["3 Mo", "2 Yr", "5 Yr", "10 Yr", "30 Yr"]

manifest: List[dict] = []


def load_env(path: Path = ROOT / ".env") -> Dict[str, str]:
    env: Dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if v.startswith(k):  # tolerate a pasted "NAME" prefix in the value
                v = v[len(k):].lstrip("=: ")
            env[k] = v
    return env


def http(url: str, data: Optional[bytes] = None, headers: Optional[dict] = None, secret: str = "") -> bytes:
    """GET/POST with timeout and retries. Errors never include the URL query (may hold a key)."""
    h = {"User-Agent": UA_DEFAULT, **(headers or {})}
    last = None
    for i in range(RETRIES):
        try:
            req = urllib.request.Request(url, data=data, headers=h)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404):
                break
        except Exception as e:  # timeout, DNS, reset
            last = type(e).__name__
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url.split('?')[0]}: {last}")


def save(name: str, rows: List[Tuple[str, float]], source: str, series_id: str, desc: str, terms: str) -> None:
    rows = sorted(set(rows))
    if not rows:
        print(f"  {name}: no rows, not saved")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / name, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "value"])
        w.writerows(rows)
    manifest.append({"file": name, "series_id": series_id, "description": desc, "source_url": source,
                     "retrieved": TODAY, "first_date": rows[0][0], "last_date": rows[-1][0],
                     "rows": len(rows), "terms": terms})
    print(f"  saved {name}: {len(rows)} rows {rows[0][0]}..{rows[-1][0]}")


# ---------------------------------------------------------------- sources
def fetch_treasury_par(_env) -> None:
    base = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv"
    out: Dict[str, List[Tuple[str, float]]] = {c: [] for c in TREASURY_COLS}
    for year in range(1990, dt.date.today().year + 1):
        url = f"{base}/{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv"
        try:
            text = http(url).decode("utf-8-sig")
        except RuntimeError as e:
            print(f"  {year}: skipped ({e})")
            continue
        for row in csv.DictReader(io.StringIO(text)):
            d = dt.datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
            for c in TREASURY_COLS:
                try:
                    out[c].append((d, float(row[c])))
                except (KeyError, ValueError, TypeError):
                    pass
    for c, rows in out.items():
        tag = c.replace(" ", "")
        save(f"treasury_par_{tag}.csv", rows,
             "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve",
             f"Daily Treasury Par Yield Curve Rates: {c}", f"U.S. Treasury par yield, {c}, % (daily)",
             "U.S. government work, public domain; no key.")


def fetch_fiscal(_env) -> None:
    base = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/avg_interest_rates"
    rows: Dict[str, List[Tuple[str, float]]] = {}
    page = 1
    while True:
        q = urllib.parse.urlencode({"page[size]": 10000, "page[number]": page, "sort": "record_date"}, safe="[]")
        js = json.loads(http(f"{base}?{q}"))
        for r in js["data"]:
            try:
                rows.setdefault(f'{r["security_type_desc"]} - {r["security_desc"]}', []).append(
                    (r["record_date"], float(r["avg_interest_rate_amt"])))
            except (ValueError, TypeError):
                pass
        if page >= js["meta"].get("total-pages", 1):
            break
        page += 1
    for key, data in rows.items():
        slug = "".join(ch.lower() if ch.isalnum() else "_" for ch in key).strip("_")
        save(f"fiscal_avg_rate_{slug}.csv", data, base, f"avg_interest_rates / {key}",
             f"Average interest rate on U.S. Treasury debt outstanding: {key}, % (monthly)",
             "U.S. government work, public domain; no key.")


def fetch_fred(env) -> None:
    key = env.get("FRED_API_KEY", "")
    for sid, desc in FRED_SERIES.items():
        q = urllib.parse.urlencode({"series_id": sid, "api_key": key, "file_type": "json"})
        try:
            js = json.loads(http(f"https://api.stlouisfed.org/fred/series/observations?{q}"))
        except Exception as e:
            print(f"  {sid}: skipped ({e})")
            continue
        rows = []
        for o in js.get("observations", []):
            try:
                rows.append((o["date"], float(o["value"])))
            except ValueError:  # "." = missing
                pass
        save(f"fred_{sid}.csv", rows, f"https://fred.stlouisfed.org/series/{sid}", sid, desc,
             "FRED data; some series (e.g. S&P 500, NASDAQ, ICE BofA) are third-party and carry their owners' "
             "copyright/terms: https://fred.stlouisfed.org/legal/ . Check before redistributing.")


def fetch_bls(env) -> None:
    key = env.get("BLS_API_KEY", "")
    url = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
    for sid, desc in BLS_SERIES.items():
        rows = []
        for start in range(1950, dt.date.today().year + 1, 20):
            end = min(start + 19, dt.date.today().year)
            body = json.dumps({"seriesid": [sid], "startyear": str(start), "endyear": str(end),
                               "registrationkey": key}).encode()
            try:
                js = json.loads(http(url, data=body, headers={"Content-Type": "application/json"}))
            except Exception as e:
                print(f"  {sid} {start}-{end}: skipped ({e})")
                continue
            if js.get("status") != "REQUEST_SUCCEEDED":
                print(f"  {sid} {start}-{end}: BLS said {js.get('message')}")
                continue
            for s in js["Results"]["series"]:
                for o in s["data"]:
                    if o["period"].startswith("M") and o["period"] != "M13":
                        try:
                            rows.append((f'{o["year"]}-{o["period"][1:]}-01', float(o["value"])))
                        except ValueError:  # "-" = not available (e.g. Oct 2025 shutdown gap)
                            pass
        save(f"bls_{sid}.csv", rows, f"https://data.bls.gov/timeseries/{sid}", sid, desc,
             "U.S. government work, public domain; BLS API v2 terms: https://www.bls.gov/developers/api_faqs.htm")


def fetch_bea(env) -> None:
    # UNTESTED without a key: NIPA table T20804 line 1 = PCE price index, monthly.
    q = urllib.parse.urlencode({"UserID": env.get("BEA_API_KEY", ""), "method": "GetData", "datasetname": "NIPA",
                                "TableName": "T20804", "Frequency": "M", "Year": "ALL", "ResultFormat": "JSON"})
    try:
        js = json.loads(http(f"https://apps.bea.gov/api/data?{q}"))
        data = js["BEAAPI"]["Results"]["Data"]
    except Exception as e:
        print(f"  BEA: skipped ({e})")
        return
    rows = [(f'{r["TimePeriod"][:4]}-{r["TimePeriod"][5:7]}-01', float(r["DataValue"].replace(",", "")))
            for r in data if r.get("LineNumber") == "1"]
    save("bea_T20804_PCE_price_index.csv", rows, "https://apps.bea.gov/api/data (NIPA T20804 line 1)",
         "NIPA T20804 line 1", "PCE price index, 2017=100 (monthly)",
         "U.S. government work, public domain; BEA API terms: https://apps.bea.gov/API/signup/")


SOURCES = {  # name -> (function, env key needed or None)
    "treasury": (fetch_treasury_par, None),
    "fiscal": (fetch_fiscal, None),
    "fred": (fetch_fred, "FRED_API_KEY"),
    "bls": (fetch_bls, "BLS_API_KEY"),
    "bea": (fetch_bea, "BEA_API_KEY"),
}


def write_docs() -> None:
    old = []
    mp = OUT / "manifest.json"
    if mp.exists():
        old = json.loads(mp.read_text()).get("files", [])
    new = {m["file"] for m in manifest}
    files = [m for m in old if m["file"] not in new] + manifest
    files.sort(key=lambda m: m["file"])
    (OUT / "manifest.json").write_text(json.dumps({"generated_by": "scripts/fetch_market_data.py",
                                                   "updated": TODAY, "files": files}, indent=2) + "\n")
    lines = ["# Market data snapshots", "",
             "Saved once by `scripts/fetch_market_data.py` so the app and its dataset work without any login or key.",
             "Each CSV has the columns `date,value`. Re-run the script to refresh; `manifest.json` holds the same metadata.", "",
             "| File | Series | Source | Rows | Range | Retrieved | Terms |", "|---|---|---|---|---|---|---|"]
    for m in files:
        lines.append(f"| {m['file']} | {m['series_id']}: {m['description']} | {m['source_url']} | {m['rows']} | "
                     f"{m['first_date']} to {m['last_date']} | {m['retrieved']} | {m['terms']} |")
    (OUT / "README.md").write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------- CMA check
def read_series(name: str) -> Dict[str, float]:
    p = OUT / name
    if not p.exists():
        return {}
    with open(p) as f:
        return {r["date"]: float(r["value"]) for r in csv.DictReader(f)}


def month_end(s: Dict[str, float]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for d in sorted(s):
        out[d[:7]] = s[d]
    return out


def check_cma() -> None:
    import numpy as np
    cma = json.loads((ROOT / "data" / "cma.json").read_text())
    ac = cma["asset_classes"]
    rho = next((p[2] for p in cma["correlations"]["pairs"] if set(p[:2]) == {"us_large_cap", "us_aggregate"}), None)
    print("Values in data/cma.json (J.P. Morgan 2027 LTCMA): "
          f"U.S. large cap vol {ac['us_large_cap']['volatility']:.2%}, U.S. Aggregate vol "
          f"{ac['us_aggregate']['volatility']:.2%}, stock/bond correlation {rho}")
    eq = month_end(read_series("fred_SP500.csv"))
    ysrc = "fred_DGS10.csv" if (OUT / "fred_DGS10.csv").exists() else "treasury_par_10Yr.csv"
    y = month_end(read_series(ysrc))
    if len(eq) < 13:
        print("History check: no S&P 500 history saved (needs FRED_API_KEY; run the script with the key set). "
              "Nothing to compare.")
        if y:
            print(f"  (10-year yield history is saved: {ysrc}, {len(y)} months)")
        return
    ms = sorted(eq)
    er = {m: eq[m] / eq[p] - 1 for p, m in zip(ms, ms[1:])}
    print(f"S&P 500 (FRED SP500, price only, no dividends): {len(er)} monthly returns {ms[1]}..{ms[-1]}")
    print(f"  annualised volatility of monthly returns: {np.std(list(er.values()), ddof=1) * 12 ** 0.5:.2%} "
          f"(CMA {ac['us_large_cap']['volatility']:.2%})")
    if not y:
        print("  No 10-year yield history saved: bond volatility and stock/bond correlation not computed.")
        return
    D = 8.0
    ys = sorted(y)
    br = {m: y[p] / 100 / 12 - D * (y[m] - y[p]) / 100 for p, m in zip(ys, ys[1:])}
    common = sorted(set(er) & set(br))
    a = np.array([er[m] for m in common]); b = np.array([br[m] for m in common])
    print(f"Bond proxy (APPROXIMATION: monthly return = yield/12 - {D:g} x change in 10-year yield, from {ysrc}; "
          f"ignores convexity, credit and curve moves; not an index): {len(common)} common months "
          f"{common[0]}..{common[-1]}")
    print(f"  annualised bond-proxy volatility: {b.std(ddof=1) * 12 ** 0.5:.2%} (CMA U.S. Aggregate {ac['us_aggregate']['volatility']:.2%})")
    print(f"  stock/bond monthly correlation: {np.corrcoef(a, b)[0, 1]:.2f} (CMA {rho})")
    print("  Note: the sample window is short and regime dependent (stock/bond correlation was negative in 2000-2020, "
          "positive in 2022-); LTCMA figures are forward-looking 10-15 year assumptions.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="comma list of: " + ",".join(SOURCES))
    ap.add_argument("--check-cma", action="store_true", help="compare saved history with data/cma.json and exit")
    args = ap.parse_args()
    if args.check_cma:
        check_cma()
        return 0
    env = load_env()
    ua = env.get("SEC_EDGAR_USER_AGENT", "")
    print("SEC EDGAR: " + ("User-Agent set; no EDGAR series are fetched by this script yet." if ua else
          "SEC_EDGAR_USER_AGENT empty; skipped (and nothing is fetched from EDGAR yet)."))
    want = args.only.split(",") if args.only else list(SOURCES)
    for name in want:
        fn, key = SOURCES[name]
        if key and not env.get(key):
            print(f"[{name}] skipped: {key} is empty in .env")
            continue
        print(f"[{name}] fetching")
        try:
            fn(env)
        except Exception as e:
            print(f"[{name}] failed: {e}")
    if manifest:
        write_docs()
        print(f"Wrote {OUT / 'README.md'} and manifest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
