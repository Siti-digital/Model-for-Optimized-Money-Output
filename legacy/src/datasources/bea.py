"""BEA NIPA API. Tier T1. Needs BEA_API_KEY (UserID), stripped from stored URLs.

Table T70100 (Selected per capita product and income series), annual: real GDP per capita, used as the
real-earnings-growth proxy in Grinold-Kroner. Table T20804 (PCE price indexes), monthly: PCE inflation.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .common import Ctx, read_meta, write_raw

URL = "https://apps.bea.gov/api/data"
TABLES = {"T70100": "A", "T20804": "M"}
LICENCE = "BEA data are US public domain."


def raw_path(ctx: Ctx, table: str) -> Path:
    return ctx.raw / "bea" / f"{table}.json"


def fetch(ctx: Ctx) -> None:
    key = ctx.env.get("BEA_API_KEY")
    if not key:
        ctx.log("BEA: BEA_API_KEY missing, skipped")
        return
    for table, freq in TABLES.items():
        params = {"UserID": key, "method": "GetData", "datasetname": "NIPA", "TableName": table,
                  "Frequency": freq, "Year": "ALL", "ResultFormat": "JSON"}
        try:
            r = ctx.session.get(URL, params=params, timeout=180)
            r.raise_for_status()
            data = r.json()["BEAAPI"]["Results"]["Data"]
        except Exception as e:  # noqa: BLE001
            ctx.log(f"  BEA {table} FAILED: {type(e).__name__}")
            continue
        keep = [{k: d.get(k) for k in ("LineNumber", "LineDescription", "SeriesCode", "TimePeriod",
                                        "DataValue", "CL_UNIT", "UNIT_MULT")} for d in data]
        write_raw(raw_path(ctx, table), {"table": table, "frequency": freq, "rows": keep}, r.url)
        ctx.log(f"  BEA {table} {len(keep)} rows")


def _frame(ctx: Ctx, table: str) -> tuple[pd.DataFrame, dict]:
    p = raw_path(ctx, table)
    df = pd.DataFrame(json.loads(p.read_text())["rows"])
    df["value"] = pd.to_numeric(df["DataValue"].astype(str).str.replace(",", ""), errors="coerce")
    return df, read_meta(p)


def real_gdp_per_capita(ctx: Ctx) -> tuple[pd.Series, dict]:
    df, meta = _frame(ctx, "T70100")
    # T70100 lists GDP per capita twice: line 1 in current dollars, line 10 in chained (2017) dollars.
    # Both report CL_UNIT "Level", so take the second "Gross domestic product" line and check it is real
    # (its latest value must be below the nominal one).
    gdp_lines = sorted(df.loc[df["LineDescription"] == "Gross domestic product", "LineNumber"].astype(int).unique())
    if len(gdp_lines) < 2:
        raise IndexError("T70100: expected nominal and real GDP per capita lines")
    nominal, line = str(gdp_lines[0]), str(gdp_lines[1])
    m = df[df["LineNumber"].astype(str) == line].sort_values("TimePeriod")
    nom = df[df["LineNumber"].astype(str) == nominal].sort_values("TimePeriod")
    if not m["value"].iloc[-1] < nom["value"].iloc[-1]:
        raise IndexError("T70100: real GDP per capita line not identified")
    s = pd.Series(m["value"].values, index=pd.to_datetime(m["TimePeriod"].astype(str) + "-12-31"),
                  name="BEA_REAL_GDP_PC").sort_index()
    meta = {**meta, "title": f"Real GDP per capita, chained 2017 dollars (T70100 line {line})",
            "units": "chained 2017 dollars per person"}
    return s, meta


def pce_price_index(ctx: Ctx) -> tuple[pd.Series, dict]:
    df, meta = _frame(ctx, "T20804")
    m = df[df["LineNumber"].astype(str) == "1"]
    idx = pd.to_datetime(m["TimePeriod"].str.replace("M", "-") + "-01") + pd.offsets.MonthEnd(0)
    s = pd.Series(m["value"].values, index=idx, name="BEA_PCE_PRICE").sort_index()
    return s, {**meta, "title": "PCE price index (T20804 line 1)", "units": "Index 2017=100"}
