"""Trim data/raw/ into small tests/fixtures/raw/ so the offline data tests run without network or keys.

Keeps real responses, cut to 2015-01-01 onward (SEC: only rows for a few universe share classes).
Run after a live refresh:  python scripts/make_fixtures.py
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw"
FIX = ROOT / "tests/fixtures/raw"
START = "2015-01-01"
YAHOO = ["^GSPC", "^IXIC", "^TNX", "^SP500TR", "AGG", "GLD", "BTC-USD"]
FRED = ["SP500", "NASDAQCOM", "DGS10", "DGS3MO", "T10YIE", "BAMLC0A0CM", "DGS30"]
SEC_TICKERS = {"VFIAX", "AGTHX", "FNCMX"}


def copy_meta(src: Path, dst: Path):
    m = src.with_name(src.name + ".meta.json")
    if m.exists():
        shutil.copy(m, dst.with_name(dst.name + ".meta.json"))


def synthesize_licensed(fix: Path):
    """Replace index/ETF prices (S&P, Nasdaq, Yahoo) with deterministic SYNTHETIC test series.

    Only public-domain data (Treasury yields, BLS, BEA, SEC) stay real. The synthetic series reproduce the
    gate's cases: ^GSPC identical to FRED SP500 (pass), ^IXIC = NASDAQCOM plus noise (fail), ^TNX = DGS10
    (pass), BTC-USD with a +80% month (fail), others smooth (pass).
    """
    import numpy as np
    rng = np.random.default_rng(7)
    dates = pd.bdate_range(START, "2026-11-20")
    n = len(dates)

    def gbm(mu, sig):
        return 100 * np.exp(np.cumsum(rng.normal(mu / 252, sig / np.sqrt(252), n)))

    sp, nq = gbm(0.08, 0.16), gbm(0.10, 0.20)
    tsy = json.loads((fix / "fred/DGS10.json").read_text())["observations"]
    dgs10 = pd.Series({pd.Timestamp(o["date"]): pd.to_numeric(o["value"], errors="coerce") for o in tsy}).dropna()

    def fred_write(sid, values):
        p = fix / "fred" / f"{sid}.json"
        d = json.loads(p.read_text())
        d["title"] = f"SYNTHETIC test series standing in for {sid}"
        d["observations"] = [{"date": str(t.date()), "value": f"{v:.4f}"} for t, v in zip(dates, values)]
        p.write_text(json.dumps(d))

    fred_write("SP500", sp)
    fred_write("NASDAQCOM", nq)

    def yahoo_write(t, close, div=0.0):
        df = pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "Close": close, "Adj Close": close,
                           "Dividends": 0.0, "Stock Splits": 0.0})
        if div:
            df.loc[df.index % 63 == 0, "Dividends"] = close[df.index % 63 == 0] * div / 4
        df.to_csv(fix / "yahoo" / f"{t.replace('^', 'IDX_')}.csv", index=False, float_format="%.6f")

    yahoo_write("^GSPC", sp)
    yahoo_write("^IXIC", nq * np.exp(rng.normal(0, 0.01, n)))
    yahoo_write("^TNX", dgs10.reindex(dates).ffill().bfill().values)
    yahoo_write("^SP500TR", gbm(0.09, 0.16), div=0.015)
    yahoo_write("AGG", gbm(0.035, 0.05), div=0.03)
    yahoo_write("GLD", gbm(0.05, 0.15))
    btc = gbm(0.2, 0.6)
    btc[n // 2:] *= 1.8  # one +80% jump, no split logged -> must be rejected
    yahoo_write("BTC-USD", btc)
    (fix / "README.md").write_text(
        "Offline test fixtures. Treasury yields (FRED DGS*), T10YIE, BAMLC0A0CM, BLS, BEA and SEC files are real "
        "responses trimmed to 2015+. Index and ETF prices (FRED SP500/NASDAQCOM and every Yahoo file) are "
        "SYNTHETIC deterministic series (scripts/make_fixtures.py) because S&P, Nasdaq and Yahoo data may not "
        "be redistributed. Do not use these files for analysis.\n")


def main():
    if FIX.exists():
        shutil.rmtree(FIX)
    for sid in FRED:
        src = RAW / "fred" / f"{sid}.json"
        d = json.loads(src.read_text())
        d["observations"] = [o for o in d["observations"] if o["date"] >= START]
        dst = FIX / "fred" / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(d))
        copy_meta(src, dst)
    for t in YAHOO:
        src = RAW / "yahoo" / f"{t.replace('^', 'IDX_')}.csv"
        df = pd.read_csv(src)
        df = df[df["date"] >= START][["date", "Close", "Adj Close", "Dividends", "Stock Splits"]]
        dst = FIX / "yahoo" / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(dst, index=False, float_format="%.6f")
        copy_meta(src, dst)
    for name in ("bls/cpi_rent.json", "bea/T70100.json"):
        src = RAW / name
        dst = FIX / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, dst)
        copy_meta(src, dst)
    tm = json.loads((RAW / "sec/company_tickers_mf.json").read_text())
    tm["data"] = [r for r in tm["data"] if r[3] in SEC_TICKERS]
    (FIX / "sec").mkdir(parents=True, exist_ok=True)
    (FIX / "sec/company_tickers_mf.json").write_text(json.dumps(tm))
    copy_meta(RAW / "sec/company_tickers_mf.json", FIX / "sec/company_tickers_mf.json")
    for rel in sorted((RAW / "sec/risk_return").glob("*_rr1")):
        scn = pd.read_csv(rel / "scn.tsv", sep="\t", dtype=str, encoding="latin1")
        scn = scn[scn["ticker"].fillna("").str.upper().isin(SEC_TICKERS)]
        if scn.empty:
            continue
        out = FIX / "sec/risk_return" / rel.name
        out.mkdir(parents=True, exist_ok=True)
        sub = pd.read_csv(rel / "sub.tsv", sep="\t", dtype=str, encoding="latin1")
        num = pd.read_csv(rel / "num.tsv", sep="\t", dtype=str, encoding="latin1")
        num = num[num["class"].isin(set(scn["classid"]))]
        sub = sub[sub["adsh"].isin(set(num["adsh"]) | set(scn["adsh"]))]
        for name, df in (("scn.tsv", scn), ("sub.tsv", sub), ("num.tsv", num)):
            df.to_csv(out / name, sep="\t", index=False)
            copy_meta(rel / name, out / name)
    synthesize_licensed(FIX)
    size = sum(f.stat().st_size for f in FIX.rglob("*") if f.is_file())
    print(f"fixtures: {size / 1e6:.2f} MB in {FIX}")


if __name__ == "__main__":
    sys.exit(main())
