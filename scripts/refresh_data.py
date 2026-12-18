"""Refresh the data snapshots the engine reads. The ONLY code that calls external APIs or reads .env.

    python scripts/refresh_data.py                 # fetch live into data/raw/, gate Yahoo, write data/snapshots/
    python scripts/refresh_data.py --offline       # rebuild data/snapshots/ from data/raw/ only (no network, no keys)
    python scripts/refresh_data.py --only fred,bls # fetch a subset, then rebuild all snapshots

Outputs (data/snapshots/):
  fred_monthly.csv, bls_monthly.csv, bea.csv     T1 official series, long format (series_id, date, value)
  market_monthly.csv                             T2 Yahoo monthly total returns + trailing dividend yield, gated
  fund_fees.csv, sec_ticker_map.csv              T1 SEC fee tables and ticker map for the fund universe
  yahoo_gate_report.json                         result of scripts/validate_yahoo.py
  manifest.json                                  one row per series: provenance, tier, licence, sha256

Keys come from .env via python-dotenv and are never printed, logged or written: every stored URL is scrubbed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from datasources import bea, bls, fred, sec, yahoo  # noqa: E402
from datasources.common import Ctx, now_utc, scrub, sha256_bytes  # noqa: E402
from validate_yahoo import run_gate  # noqa: E402

FUND_UNIVERSE = ["VFIAX", "VFINX", "VOO", "VTI", "VTSAX", "FNCMX", "ONEQ", "IWM", "AGG", "BND", "VBTLX", "VBMFX",
                 "TLT", "IEF", "SHY", "TIP", "LQD", "HYG", "MUB", "VNQ", "VGSIX", "IYR", "EFA", "VEA", "VWO", "VXUS",
                 "AGTHX", "AIVSX", "FCNTX", "FMAGX", "PRGFX", "VWELX", "VBIAX", "VTINX", "PDBC", "IBIT"]
UNITS = {"DGS3MO": "percent", "DGS2": "percent", "DGS10": "percent", "DGS30": "percent", "DFII10": "percent",
         "T10YIE": "percent", "CPIAUCSL": "index 1982-84=100", "BAMLC0A0CM": "percent", "BAMLH0A0HYM2": "percent",
         "NASDAQCOM": "index level", "SP500": "index level", "VIXCLS": "index level"}


def _manifest_row(series_id, unit, as_of, source_name, tier, url, retrieved, sha, licence, file, **extra):
    return {"series_id": series_id, "unit": unit, "as_of": str(as_of)[:10], "source_name": source_name,
            "source_tier": tier, "source_url": scrub(url or ""), "retrieved_at": retrieved, "sha256": sha,
            "licence_note": licence, "snapshot_file": file, **extra}


def _write(df: pd.DataFrame, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode()
    path.write_bytes(data)
    return sha256_bytes(data)


def build(ctx: Ctx, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rows, notes = [], []

    # --- FRED (T1): month-end value of each series
    frames = []
    for sid in fred.SERIES:
        try:
            s, meta = fred.load(ctx, sid)
        except FileNotFoundError:
            notes.append(f"FRED {sid}: no raw file")
            continue
        m = s.resample("ME").last().dropna()
        unit = UNITS.get(sid, meta.get("units"))
        if sid in fred.PRICE_INDEX:  # licensed index levels: store monthly price returns only, never levels
            m = m.pct_change().dropna()
            unit = "monthly price return (decimal); levels not redistributed"
        frames.append(pd.DataFrame({"series_id": sid, "date": m.index.date, "value": m.values}))
        lic = fred.LICENCE + (f" Owner: {fred.THIRD_PARTY[sid]}." if sid in fred.THIRD_PARTY else "")
        rows.append(_manifest_row(sid, unit, m.index.max(), f"FRED: {meta.get('title')}",
                                  "official", meta.get("source_url"), meta.get("retrieved_at"), meta.get("sha256"),
                                  lic, "fred_monthly.csv", first=str(m.index.min().date()), n_obs=len(m)))
    if frames:
        _write(pd.concat(frames), out / "fred_monthly.csv")

    # --- BLS (T1)
    try:
        df, meta = bls.load(ctx)
        _write(df.assign(date=df["date"].dt.date), out / "bls_monthly.csv")
        for sid, title in bls.SERIES.items():
            d = df[df["series_id"] == sid]
            if len(d):
                rows.append(_manifest_row(sid, "index 1982-84=100", d["date"].max(), f"BLS: {title}", "official",
                                          meta.get("source_url"), meta.get("retrieved_at"), meta.get("sha256"),
                                          bls.LICENCE, "bls_monthly.csv", first=str(d["date"].min().date()),
                                          n_obs=len(d)))
    except FileNotFoundError:
        notes.append("BLS: no raw file")

    # --- BEA (T1)
    bea_frames = []
    for fn in (bea.real_gdp_per_capita, bea.pce_price_index):
        try:
            s, meta = fn(ctx)
        except (FileNotFoundError, IndexError) as e:
            notes.append(f"BEA {fn.__name__}: {type(e).__name__}")
            continue
        bea_frames.append(pd.DataFrame({"series_id": s.name, "date": s.index.date, "value": s.values}))
        rows.append(_manifest_row(s.name, meta.get("units"), s.index.max(), f"BEA: {meta.get('title')}", "official",
                                  meta.get("source_url"), meta.get("retrieved_at"), meta.get("sha256"), bea.LICENCE,
                                  "bea.csv", first=str(s.index.min().date()), n_obs=len(s)))
    if bea_frames:
        _write(pd.concat(bea_frames), out / "bea.csv")

    # --- Yahoo (T2) through the reliability gate
    gate = run_gate(ctx)
    (out / "yahoo_gate_report.json").write_text(json.dumps(gate, indent=1, default=str))
    mk = []
    for t in gate["accepted"]:
        df, meta = yahoo.load_daily(ctx, t)
        m = yahoo.monthly(df).dropna(subset=["total_return"])
        mk.append(pd.DataFrame({"ticker": t, "month_end": m.index.date, "total_return": m["total_return"].values,
                                "dividend_yield_ttm": m["dividend_yield_ttm"].values, "source_tier": "unofficial"}))
        rows.append(_manifest_row(f"YF:{t}", "monthly total return (decimal)", m.index.max(),
                                  f"Yahoo Finance via yfinance: {yahoo.TICKERS[t][0]}", "unofficial",
                                  meta.get("source_url"), meta.get("retrieved_at"), meta.get("sha256"), yahoo.LICENCE,
                                  "market_monthly.csv", first=str(m.index.min().date()), n_obs=len(m),
                                  gate="passed"))
    if mk:
        _write(pd.concat(mk), out / "market_monthly.csv")

    # --- SEC (T1): ticker map + fee tables for the fund universe
    try:
        tm, meta = sec.ticker_map(ctx)
        tm = tm[tm["ticker"].isin(FUND_UNIVERSE)]
        _write(tm, out / "sec_ticker_map.csv")
        rows.append(_manifest_row("SEC:company_tickers_mf", "ticker -> CIK/series/class", meta.get("retrieved_at"),
                                  "SEC EDGAR mutual fund ticker map", "official", meta.get("source_url"),
                                  meta.get("retrieved_at"), meta.get("sha256"), sec.LICENCE, "sec_ticker_map.csv",
                                  n_obs=len(tm)))
    except FileNotFoundError:
        notes.append("SEC ticker map: no raw file")
    fees, rel_meta = sec.fund_fees(ctx, FUND_UNIVERSE)
    if len(fees):
        fees["source_tier"] = "official"
        fees["is_synthetic"] = 0
        _write(fees, out / "fund_fees.csv")
        for _, r in fees.iterrows():
            rm = rel_meta[0] if rel_meta else {}
            rows.append(_manifest_row(f"SEC_FEES:{r['ticker']}", "fractions of NAV", r.get("filed"),
                                      f"SEC DERA risk/return summary, accession {r.get('accession')}", "official",
                                      rm.get("source_url"), rm.get("retrieved_at"), rm.get("sha256"), sec.LICENCE,
                                      "fund_fees.csv"))
    else:
        notes.append("SEC fees: no risk/return releases in raw")

    manifest = {"generated_at": now_utc(), "raw_dir": str(ctx.raw.relative_to(ROOT)) if ctx.raw.is_relative_to(ROOT)
                else str(ctx.raw), "series": rows, "notes": notes}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
    return manifest


def assert_no_secrets(paths, env: dict) -> None:
    secrets = [v for k, v in env.items() if k.endswith("_KEY") and v and len(v) >= 8]
    for p in paths:
        for f in Path(p).rglob("*") if Path(p).is_dir() else [Path(p)]:
            if f.is_file() and f.suffix in (".json", ".csv"):
                txt = f.read_text(errors="ignore")
                for s in secrets:
                    if s in txt:
                        raise RuntimeError(f"secret found in {f.name}; refusing to continue")
                if re.search(r"api_key=[A-Za-z0-9]{8,}", txt):
                    raise RuntimeError(f"unscrubbed api_key in {f.name}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="rebuild snapshots from raw files only")
    ap.add_argument("--only", default="fred,bls,bea,sec,yahoo")
    ap.add_argument("--raw", default=ROOT / "data/raw", type=Path)
    ap.add_argument("--out", default=ROOT / "data/snapshots", type=Path)
    ap.add_argument("--sec-releases", default=1, type=int)
    a = ap.parse_args(argv)
    env = {}
    if not a.offline:
        from dotenv import dotenv_values
        env = {k: v for k, v in dotenv_values(os.environ.get("MOMO_ENV_FILE", ROOT / ".env")).items() if v}
    ctx = Ctx(raw=a.raw.resolve(), env=env, offline=a.offline)
    if not a.offline:
        fetchers = {"fred": fred.fetch, "bls": bls.fetch, "bea": bea.fetch, "yahoo": yahoo.fetch,
                    "sec": lambda c: sec.fetch(c, releases=a.sec_releases)}
        for name in a.only.split(","):
            print(f"== fetch {name}", flush=True)
            try:
                fetchers[name](ctx)
            except Exception as e:  # noqa: BLE001  (never print the exception text: it can contain a URL)
                print(f"  {name} FAILED: {type(e).__name__}")
    man = build(ctx, a.out.resolve())
    assert_no_secrets([a.out, a.raw], env)
    print(f"snapshots: {len(man['series'])} series -> {a.out}")
    for n in man["notes"]:
        print("  note:", n)
    return man


if __name__ == "__main__":
    main()
