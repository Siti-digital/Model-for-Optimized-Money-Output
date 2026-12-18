"""FRED (St. Louis Fed). Tier T1. Needs FRED_API_KEY; the key is stripped from every stored URL."""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd

from .common import Ctx, read_meta, write_raw

BASE = "https://api.stlouisfed.org/fred"
SERIES = {
    "DGS3MO": "3-month Treasury constant maturity yield",
    "DGS2": "2-year Treasury constant maturity yield",
    "DGS10": "10-year Treasury constant maturity yield",
    "DGS30": "30-year Treasury constant maturity yield",
    "DFII10": "10-year TIPS real yield",
    "T10YIE": "10-year breakeven inflation",
    "CPIAUCSL": "CPI-U all items, SA",
    "BAMLC0A0CM": "ICE BofA US Corporate OAS",
    "BAMLH0A0HYM2": "ICE BofA US High Yield OAS",
    "NASDAQCOM": "NASDAQ Composite index",
    "SP500": "S&P 500 index (about 10 years of daily history only)",
    "VIXCLS": "CBOE VIX close",
}
LICENCE = ("FRED terms of use: public; some third-party series (ICE BofA, S&P, NASDAQ, CBOE) are copyrighted "
           "by their owners and may be redistributed only as permitted by them.")
PRICE_INDEX = {"SP500", "NASDAQCOM"}  # snapshots keep monthly returns of these, not index levels
THIRD_PARTY = {"BAMLC0A0CM": "ICE Data Indices", "BAMLH0A0HYM2": "ICE Data Indices", "SP500": "S&P Dow Jones Indices",
               "NASDAQCOM": "Nasdaq OMX", "VIXCLS": "Cboe"}


def raw_path(ctx: Ctx, sid: str) -> Path:
    return ctx.raw / "fred" / f"{sid}.json"


def fetch(ctx: Ctx) -> None:
    key = ctx.env.get("FRED_API_KEY")
    if not key:
        ctx.log("FRED: FRED_API_KEY missing, skipped")
        return
    for sid in SERIES:
        try:
            info = ctx.session.get(f"{BASE}/series", params={"series_id": sid, "api_key": key, "file_type": "json"},
                                   timeout=30).json()["seriess"][0]
            req = ctx.session.get(f"{BASE}/series/observations",
                                  params={"series_id": sid, "api_key": key, "file_type": "json"}, timeout=60)
            req.raise_for_status()
            obs = [{"date": o["date"], "value": o["value"]} for o in req.json()["observations"]]
        except Exception as e:  # noqa: BLE001
            ctx.log(f"  FRED {sid} FAILED: {type(e).__name__}")
            continue
        payload = {"series_id": sid, "title": info.get("title"), "units": info.get("units"),
                   "frequency": info.get("frequency"), "last_updated": info.get("last_updated"), "observations": obs}
        write_raw(raw_path(ctx, sid), payload, req.url)  # write_raw scrubs api_key
        ctx.log(f"  FRED {sid:13s} {len(obs):6d} obs")
        time.sleep(0.55)  # 120 requests/minute limit


def load(ctx: Ctx, sid: str) -> tuple[pd.Series, dict]:
    import json
    p = raw_path(ctx, sid)
    d = json.loads(p.read_text())
    s = pd.Series({pd.Timestamp(o["date"]): pd.to_numeric(o["value"], errors="coerce") for o in d["observations"]},
                  name=sid).dropna().sort_index()
    meta = {**read_meta(p), "title": d.get("title"), "units": d.get("units")}
    return s, meta
