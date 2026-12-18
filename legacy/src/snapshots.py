"""Read-only access to data/snapshots/ and data/assumptions.json, with provenance tracking.

The engine never touches the network. Every value it pulls is recorded on a Provenance object, which is
attached to every result so each number traces to a manifest row (data) or an assumption (is_synthetic).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SNAP = Path(os.environ.get("MOMO_SNAPSHOT_DIR", ROOT / "data" / "snapshots"))
ASSUMPTIONS = ROOT / "data" / "assumptions.json"


@lru_cache(maxsize=None)
def manifest(snap: Path = SNAP) -> Dict[str, dict]:
    p = Path(snap) / "manifest.json"
    if not p.exists():
        return {}
    return {r["series_id"]: r for r in json.loads(p.read_text())["series"]}


@lru_cache(maxsize=None)
def assumptions() -> Dict[str, dict]:
    return {a["id"]: a for a in json.loads(ASSUMPTIONS.read_text())["assumptions"]}


@lru_cache(maxsize=None)
def _csv(name: str, snap: Path = SNAP) -> pd.DataFrame:
    return pd.read_csv(Path(snap) / name)


def available(snap: Path = SNAP) -> bool:
    return (Path(snap) / "manifest.json").exists()


class Provenance:
    """Collects which manifest series and which assumptions a computation consumed."""

    def __init__(self, snap: Path = SNAP):
        self.snap = Path(snap)
        self.series: Dict[str, dict] = {}
        self.assumed: Dict[str, dict] = {}

    def assumption(self, key: str):
        a = assumptions()[key]
        self.assumed[key] = a
        return a["value"]

    def use(self, series_id: str) -> dict:
        row = manifest(self.snap).get(series_id)
        if row is None:
            raise KeyError(f"{series_id} is not in data/snapshots/manifest.json")
        self.series[series_id] = row
        return row

    def merge(self, other: "Provenance") -> "Provenance":
        self.series.update(other.series)
        self.assumed.update(other.assumed)
        return self

    def to_dict(self) -> Dict[str, Any]:
        keep = ("series_id", "unit", "as_of", "source_name", "source_tier", "source_url", "licence_note")
        return {"series": [{k: r.get(k) for k in keep} for r in self.series.values()],
                "assumptions": [{"id": a["id"], "value": a["value"], "is_synthetic": True,
                                 "rationale": a["rationale"]} for a in self.assumed.values()]}


def fred_monthly(series_id: str, prov: Optional[Provenance] = None) -> pd.Series:
    if prov:
        prov.use(series_id)
    df = _csv("fred_monthly.csv")
    d = df[df["series_id"] == series_id]
    return pd.Series(d["value"].values, index=pd.to_datetime(d["date"]), name=series_id).sort_index()


def bls_monthly(series_id: str, prov: Optional[Provenance] = None) -> pd.Series:
    if prov:
        prov.use(series_id)
    df = _csv("bls_monthly.csv")
    d = df[df["series_id"] == series_id]
    return pd.Series(d["value"].values, index=pd.to_datetime(d["date"]), name=series_id).sort_index()


def bea_series(series_id: str, prov: Optional[Provenance] = None) -> pd.Series:
    if prov:
        prov.use(series_id)
    df = _csv("bea.csv")
    d = df[df["series_id"] == series_id]
    return pd.Series(d["value"].values, index=pd.to_datetime(d["date"]), name=series_id).sort_index()


FRED_PROXIES = {"FRED:NASDAQCOM": ("NASDAQCOM", "nasdaq_dividend_yield")}


def fred_total_return(key: str, prov: Optional[Provenance] = None, column: str = "total_return") -> pd.Series:
    """T1 proxy: FRED monthly price return + dividend-yield assumption / 12 (total return), or the yield itself."""
    sid, div_key = FRED_PROXIES[key]
    dy = float(prov.assumption(div_key) if prov else assumptions()[div_key]["value"])
    pr = fred_monthly(sid, prov)
    if column == "dividend_yield_ttm":
        return pd.Series(dy, index=pr.index)
    return pr + dy / 12


def market_returns(tickers: List[str], prov: Optional[Provenance] = None,
                   column: str = "total_return") -> pd.DataFrame:
    df = _csv("market_monthly.csv")
    out = {}
    for t in tickers:
        if t in FRED_PROXIES:
            out[t] = fred_total_return(t, prov, column)
            continue
        d = df[df["ticker"] == t]
        if d.empty:
            continue
        if prov:
            prov.use(f"YF:{t}")
        out[t] = pd.Series(d[column].values, index=pd.to_datetime(d["month_end"]))
    return pd.DataFrame(out).sort_index()


def gated_tickers() -> List[str]:
    """Series usable as market proxies: Yahoo series that passed the gate, plus T1 FRED proxies."""
    p = SNAP / "yahoo_gate_report.json"
    yahoo = json.loads(p.read_text())["accepted"] if p.exists() else []
    fred_ok = [k for k, (sid, _) in FRED_PROXIES.items() if sid in manifest()]
    return yahoo + fred_ok


def fund_fees() -> pd.DataFrame:
    p = SNAP / "fund_fees.csv"
    return pd.read_csv(p) if p.exists() else pd.DataFrame()
