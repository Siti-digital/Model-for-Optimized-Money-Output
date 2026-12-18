"""BLS public API v2. Tier T1. BLS_API_KEY optional (raises limits); stripped from stored metadata."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from .common import Ctx, read_meta, write_raw

URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
SERIES = {
    "CUUR0000SA0": "CPI-U all items, US city average, NSA (1982-84=100)",
    "CUUR0000SEHA": "CPI-U rent of primary residence, NSA (1982-84=100)",
}
LICENCE = "BLS data are US public domain."
FIRST_YEAR = 1990


def raw_path(ctx: Ctx) -> Path:
    return ctx.raw / "bls" / "cpi_rent.json"


def fetch(ctx: Ctx) -> None:
    key = ctx.env.get("BLS_API_KEY")
    rows = []
    year = datetime.now().year
    for start in range(FIRST_YEAR, year + 1, 20):  # at most 20 years per request
        body = {"seriesid": list(SERIES), "startyear": str(start), "endyear": str(min(start + 19, year))}
        if key:
            body["registrationkey"] = key
        r = ctx.session.post(URL, json=body, timeout=60).json()
        if r.get("status") != "REQUEST_SUCCEEDED":
            ctx.log(f"  BLS {start}: {r.get('status')}")
            continue
        for s in r["Results"]["series"]:
            for d in s["data"]:
                if d["period"].startswith("M") and d["period"] != "M13":
                    rows.append({"series_id": s["seriesID"], "year": int(d["year"]), "period": d["period"],
                                 "value": d["value"]})
        time.sleep(0.5)
    write_raw(raw_path(ctx), {"series": SERIES, "rows": rows}, URL)
    ctx.log(f"  BLS {len(rows)} monthly obs")


def load(ctx: Ctx) -> tuple[pd.DataFrame, dict]:
    p = raw_path(ctx)
    d = json.loads(p.read_text())
    df = pd.DataFrame(d["rows"])
    df["date"] = pd.to_datetime(df["year"].astype(str) + "-" + df["period"].str[1:] + "-01") + pd.offsets.MonthEnd(0)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df[["series_id", "date", "value"]].sort_values(["series_id", "date"]), read_meta(p)
