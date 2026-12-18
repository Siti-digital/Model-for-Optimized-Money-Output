"""Offline data pipeline: rebuild snapshots from tests/fixtures/raw with no network and no keys."""
import json
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "raw"
REQUIRED = {"series_id", "unit", "as_of", "source_name", "source_tier", "source_url", "retrieved_at", "sha256",
            "licence_note"}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    import refresh_data
    from datasources import yahoo
    out = tmp_path_factory.mktemp("snap")
    saved = dict(yahoo.TICKERS)
    yahoo.TICKERS.clear()
    yahoo.TICKERS.update({t: (saved[t][0], "2015-02-01") for t in
                          ("^GSPC", "^IXIC", "^TNX", "^SP500TR", "AGG", "GLD", "BTC-USD")})
    try:
        man = refresh_data.main(["--offline", "--raw", str(FIX), "--out", str(out)])
    finally:
        yahoo.TICKERS.clear()
        yahoo.TICKERS.update(saved)
    return out, man


def test_manifest_rows_complete_and_keyless(built):
    out, man = built
    assert man["series"], "manifest is empty"
    for r in man["series"]:
        missing = REQUIRED - set(r)
        assert not missing, f"{r['series_id']} lacks {missing}"
        assert "api_key" not in r["source_url"].lower() and "userid" not in r["source_url"].lower()
        assert r["source_tier"] in ("official", "unofficial", "academic")


def test_yahoo_gate_cases(built):
    out, _ = built
    g = json.loads((out / "yahoo_gate_report.json").read_text())
    assert g["anchors"]["^GSPC vs FRED SP500"]["pass"]
    assert not g["anchors"]["^IXIC vs FRED NASDAQCOM"]["pass"]
    assert g["anchors"]["^TNX vs FRED DGS10"]["pass"]
    assert "AGG" in g["accepted"] and "^SP500TR" in g["accepted"]
    assert "BTC-USD" in g["rejected"]
    assert any("50%" in r for r in g["series"]["BTC-USD"]["reasons"])


def test_market_snapshot_has_returns_not_prices(built):
    out, _ = built
    m = pd.read_csv(out / "market_monthly.csv")
    assert set(m.columns) == {"ticker", "month_end", "total_return", "dividend_yield_ttm", "source_tier"}
    assert (m["source_tier"] == "unofficial").all()
    assert "BTC-USD" not in set(m["ticker"])


def test_official_series_built(built):
    out, man = built
    ids = {r["series_id"] for r in man["series"]}
    assert {"DGS10", "CUUR0000SA0", "CUUR0000SEHA", "BEA_REAL_GDP_PC"} <= ids
    fees = pd.read_csv(out / "fund_fees.csv")
    v = fees[fees["ticker"] == "VFIAX"].iloc[0]
    assert 0 < v["expense_ratio"] < 0.01 and v["is_synthetic"] == 0


def test_scrub_removes_keys():
    from datasources.common import scrub
    assert scrub("https://x/obs?series_id=A&api_key=SECRET123&file_type=json") == "https://x/obs?series_id=A&file_type=json"
    assert "SECRET" not in scrub("https://apps.bea.gov/api/data?UserID=SECRET&method=GetData")


def test_committed_snapshots_have_no_keys():
    for f in (ROOT / "data" / "snapshots").glob("*"):
        txt = f.read_text(errors="ignore")
        assert "api_key=" not in txt.lower() and "registrationkey" not in txt.lower(), f.name
