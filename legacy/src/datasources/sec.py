"""SEC EDGAR / DERA. Tier T1. No key; needs SEC_USER_AGENT (fair access: <= 10 requests/s, declared UA).

- company_tickers_mf.json: mutual fund / ETF ticker -> CIK, series id, class id.
- DERA Mutual Fund Prospectus Risk/Return Summary data sets (XBRL from N-1A filings): fee table per share class
  (expense ratio, 12b-1, front load, CDSC, redemption fee, turnover) and the prospectus 1/5/10-year average
  annual returns before tax, after tax on distributions, and after tax on distributions and sale.
  The after-tax returns give each fund's own distribution tax drag (spec 3.3) without using Yahoo.

The landing page is scraped for release links; nothing else is assumed about URLs.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Iterable

import pandas as pd

from .common import Ctx, RateLimiter, read_meta, write_raw

TICKER_MAP_URL = "https://www.sec.gov/files/company_tickers_mf.json"
RR_PAGE = "https://www.sec.gov/data-research/sec-markets-data/mutual-fund-prospectus-riskreturn-summary-data-sets"
LICENCE = "SEC EDGAR data are US public domain (SEC fair-access policy applies to automated retrieval)."
_limiter = RateLimiter(8.0)

FEE_TAGS = {
    "ExpensesOverAssets": "expense_ratio_gross",
    "NetExpensesOverAssets": "expense_ratio_net",
    "ManagementFeesOverAssets": "management_fee",
    "DistributionAndService12b1FeesOverAssets": "fee_12b1",
    "OtherExpensesOverAssets": "other_expenses",
    "AcquiredFundFeesAndExpensesOverAssets": "acquired_fund_fees",
    "MaximumSalesChargeImposedOnPurchasesOverOfferingPrice": "front_load_max",
    "MaximumDeferredSalesChargeOverOfferingPrice": "cdsc_max",
    "MaximumDeferredSalesChargeOverOther": "cdsc_max_alt",
    "RedemptionFeeOverRedemption": "redemption_fee",
    "PortfolioTurnoverRate": "turnover",
}
RET_MEASURES = {"": "before_tax", "ReturnBeforeTaxes": "before_tax",
                "AfterTaxesOnDistributions": "after_tax_dist",
                "AfterTaxesOnDistributionsAndSales": "after_tax_dist_sale"}
RET_YEARS = {"4": "1y", "20": "5y", "40": "10y"}
BASE_DIMS = {"Class", "LegalEntity", "DocumentInformationDocument", "PerformanceMeasure"}


def _get(ctx: Ctx, url: str, **kw):
    _limiter.wait()
    r = ctx.session.get(url, headers={"Accept-Encoding": "gzip, deflate"}, timeout=kw.pop("timeout", 120), **kw)
    r.raise_for_status()
    return r


def fetch(ctx: Ctx, releases: int = 2) -> None:
    if not ctx.env.get("SEC_USER_AGENT"):
        ctx.log("SEC: SEC_USER_AGENT missing, skipped")
        return
    out = ctx.dir("sec")
    r = _get(ctx, TICKER_MAP_URL)
    write_raw(out / "company_tickers_mf.json", r.content, TICKER_MAP_URL)
    ctx.log(f"  SEC ticker map {len(r.content) / 1e6:.1f} MB")

    page = _get(ctx, RR_PAGE).text
    links = sorted(set(re.findall(r'href="([^"]+_rr1\.zip)"', page)))
    links.sort(key=lambda s: re.search(r"/(\d{4})(?:q(\d)|-(\d\d))?_rr1", s).groups(default="0"), reverse=True)
    if not links:
        ctx.log("  SEC: no risk/return release links found on the landing page")
    for link in links[:releases]:
        url = "https://www.sec.gov" + link if link.startswith("/") else link
        name = url.rsplit("/", 1)[1].replace(".zip", "")
        z = _get(ctx, url, timeout=900)
        folder = out / "risk_return" / name
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            for member in ("sub.tsv", "num.tsv", "scn.tsv"):
                hit = [n for n in zf.namelist() if n.endswith(member)]
                if hit:
                    write_raw(folder / member, zf.read(hit[0]), url)
        ctx.log(f"  SEC {name}: {len(z.content) / 1e6:.0f} MB zip")


def ticker_map(ctx: Ctx) -> tuple[pd.DataFrame, dict]:
    p = ctx.raw / "sec" / "company_tickers_mf.json"
    d = json.loads(p.read_text())
    df = pd.DataFrame(d["data"], columns=d["fields"])
    df.columns = ["cik", "series_id", "class_id", "ticker"]
    df["ticker"] = df["ticker"].str.upper().str.strip()
    return df, read_meta(p)


def _dims(s: str) -> set:
    return {p.split("=")[0] for p in str(s).split(";") if "=" in p}


def fund_fees(ctx: Ctx, universe: Iterable[str]) -> tuple[pd.DataFrame, list]:
    """Newest filed fee table and returns per share class, for tickers in `universe`."""
    universe = {t.upper() for t in universe}
    rels = sorted((ctx.raw / "sec" / "risk_return").glob("*_rr1"))
    subs, nums, scns, metas = [], [], [], []
    for r in rels:
        sub = pd.read_csv(r / "sub.tsv", sep="\t", dtype=str, encoding="latin1",
                          usecols=["adsh", "cik", "name", "form", "filed"])
        scn = pd.read_csv(r / "scn.tsv", sep="\t", dtype=str, encoding="latin1")
        num = pd.read_csv(r / "num.tsv", sep="\t", dtype=str, encoding="latin1",
                          usecols=["adsh", "tag", "ddate", "qtrs", "series", "class", "measure", "otherdims", "value"])
        scn = scn[scn["ticker"].fillna("").str.upper().str.strip().isin(universe)]
        num = num[num["class"].isin(set(scn["classid"])) & num["tag"].isin(set(FEE_TAGS) | {"AvgAnnlRtrPct"})]
        subs.append(sub), nums.append(num), scns.append(scn)
        metas.append({"release": r.name, **read_meta(r / "num.tsv")})
    if not rels:
        return pd.DataFrame(), []
    sub = pd.concat(subs).drop_duplicates("adsh")
    num = pd.concat(nums).merge(sub[["adsh", "filed", "form"]], on="adsh", how="left")
    num["value"] = pd.to_numeric(num["value"], errors="coerce")
    num = num.dropna(subset=["value"])
    num = num[num["otherdims"].fillna("").map(lambda s: _dims(s) <= BASE_DIMS)].sort_values(
        ["filed", "ddate"], ascending=False)

    fees = num[num["tag"].isin(FEE_TAGS)].copy()
    fees["field"] = fees["tag"].map(FEE_TAGS)
    fees = fees[fees["filed"] == fees.groupby("class")["filed"].transform("max")]
    wide = fees.drop_duplicates(["class", "field"]).pivot(index="class", columns="field", values="value")
    meta = fees.drop_duplicates("class").set_index("class")[["series", "adsh", "filed", "form", "ddate"]]
    wide = meta.join(wide)

    ret = num[(num["tag"] == "AvgAnnlRtrPct") & num["qtrs"].isin(RET_YEARS)].copy()
    ret["m"] = ret["measure"].fillna("").map(RET_MEASURES)
    ret = ret.dropna(subset=["m"])
    ret = ret[ret["filed"] == ret.groupby("class")["filed"].transform("max")]
    ret["field"] = "ret_" + ret["qtrs"].map(RET_YEARS) + "_" + ret["m"]
    if not ret.empty:
        rw = ret.drop_duplicates(["class", "field"]).pivot(index="class", columns="field", values="value")
        rw["returns_asof"] = ret.drop_duplicates("class").set_index("class")["ddate"]
        wide = wide.join(rw, how="left")

    scn = pd.concat(scns).merge(sub[["adsh", "filed", "name"]], on="adsh", how="left")
    scn = scn.sort_values("filed", ascending=False).drop_duplicates("classid").set_index("classid")
    wide = scn[["ticker", "seriesname", "classname", "name"]].join(wide, how="inner").reset_index().rename(columns={
        "classid": "class_id", "series": "series_id", "seriesname": "fund_name", "classname": "share_class",
        "name": "registrant", "adsh": "accession", "ddate": "fees_asof"})
    wide["ticker"] = wide["ticker"].str.upper().str.strip()
    if "cdsc_max_alt" in wide:
        wide["cdsc_max"] = wide[["cdsc_max", "cdsc_max_alt"]].max(axis=1)
        wide = wide.drop(columns="cdsc_max_alt")
    gross = wide["expense_ratio_gross"] if "expense_ratio_gross" in wide else pd.Series(index=wide.index, dtype=float)
    wide["expense_ratio"] = (wide["expense_ratio_net"] if "expense_ratio_net" in wide else gross).fillna(gross)
    return wide.sort_values("ticker").reset_index(drop=True), metas
