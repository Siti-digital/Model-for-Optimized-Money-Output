"""Reduce data/raw/ (from scripts/download_data.py) to the columns the engine uses, in data/processed/.

Run from the repo root:   python scripts/build_dataset.py

Writes:
  prices_daily.csv     ticker, date, close, adj_close, dividends, cap_gains
  prices_monthly.csv   month-end adj close, total / price return, distributions
  fund_fees.csv        one row per fund share class (SEC prospectus fee table + optional prospectus returns)
  rates_daily.csv      FRED daily rates, real yields, breakevens, spreads, VIX (wide)
  macro_monthly.csv    every FRED series at month end + BLS CPI + BEA PCE (wide)
  gdp_quarterly.csv    BEA real GDP growth
  shiller_monthly.csv  Shiller S&P price, dividend, earnings, CPI, GS10, CAPE
  damodaran_annual.csv Damodaran annual returns 1928+ by asset class
  ff_factors_monthly.csv  Fama-French 5 factors + RF (3-factor history before 1963)
  data_dictionary.csv  every column: description, unit, source, role (core / optional)
  size_report.csv      raw size -> processed size per dataset
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed"
sys.path.insert(0, str(ROOT / "scripts"))
from download_data import TICKERS  # noqa: E402

DICT: list[dict] = []
SIZES: list[dict] = []


def col(file, name, desc, unit, source, role="core"):
    DICT.append({"file": file, "column": name, "description": desc, "unit": unit, "source": source, "role": role})


def mb(paths) -> float:
    return sum(p.stat().st_size for p in paths if p.is_file()) / 1e6


def save(df: pd.DataFrame, name: str, raw_paths, raw_label: str):
    path = OUT / name
    df.to_csv(path, index=False, float_format="%.6g")
    SIZES.append({"dataset": raw_label, "processed_file": name, "raw_mb": round(mb(raw_paths), 2),
                  "processed_mb": round(path.stat().st_size / 1e6, 2), "rows": len(df), "columns": df.shape[1]})
    print(f"  {name:24s} {len(df):8d} rows x {df.shape[1]:2d} cols  {path.stat().st_size/1e6:7.2f} MB")


# ---------------------------------------------------------------- prices

def build_prices():
    group_of = {t: g for g, ts in TICKERS.items() for t in ts}
    files = sorted((RAW / "prices").glob("*.csv"))
    frames = []
    for f in files:
        t = f.stem.replace("IDX_", "^")
        df = pd.read_csv(f, parse_dates=["date"])
        df = df.rename(columns={"Close": "close", "Adj Close": "adj_close", "Dividends": "dividends",
                                "Capital Gains": "cap_gains"})
        if "cap_gains" not in df:
            df["cap_gains"] = 0.0
        df["ticker"] = t
        frames.append(df[["ticker", "date", "close", "adj_close", "dividends", "cap_gains"]])
    d = pd.concat(frames, ignore_index=True).dropna(subset=["adj_close"])
    d["date"] = d["date"].dt.date
    save(d, "prices_daily.csv", files, "Yahoo Finance daily prices (56 tickers)")

    src = "Yahoo Finance via yfinance (adjusted for splits and distributions)"
    f = "prices_daily.csv"
    col(f, "ticker", "Yahoo symbol; ^ = index, -USD = crypto spot", "text", src)
    col(f, "date", "Trading date", "YYYY-MM-DD", src)
    col(f, "close", "Closing price (split-adjusted, not dividend-adjusted); with dividends gives yield", "USD", src)
    col(f, "adj_close", "Close adjusted for splits and reinvested distributions (total-return series)", "USD", src)
    col(f, "dividends", "Cash dividend / income distribution per share on ex-date", "USD per share", src)
    col(f, "cap_gains", "Capital-gain distribution per share (mutual funds/ETFs); drives taxable-account tax drag",
        "USD per share", src)

    d["date"] = pd.to_datetime(d["date"])
    d["month"] = d["date"].dt.to_period("M")
    g = d.sort_values("date").groupby(["ticker", "month"])
    m = g.agg(adj_close=("adj_close", "last"), close=("close", "last"), dividends=("dividends", "sum"),
              cap_gains=("cap_gains", "sum"), trading_days=("date", "size")).reset_index()
    m["total_return"] = m.groupby("ticker")["adj_close"].pct_change()
    m["price_return"] = m.groupby("ticker")["close"].pct_change()
    m["asset_group"] = m["ticker"].map(group_of)
    m["month_end"] = m["month"].dt.to_timestamp("M").dt.date
    m = m[["ticker", "asset_group", "month_end", "adj_close", "total_return", "price_return", "dividends",
           "cap_gains", "trading_days"]]
    save(m, "prices_monthly.csv", [], "(derived from prices_daily)")
    f = "prices_monthly.csv"
    col(f, "ticker", "Yahoo symbol", "text", "derived")
    col(f, "asset_group", "Universe bucket: equity_us, equity_intl, active_mf, balanced, bonds, cash, real_estate, "
        "commodities, crypto, indices", "category", "project classification")
    col(f, "month_end", "Calendar month end", "YYYY-MM-DD", "derived")
    col(f, "adj_close", "Last adjusted close of the month", "USD", "derived")
    col(f, "total_return", "Monthly total return incl. distributions; input to back-tests, bootstrap MC, "
        "volatility, correlations, drawdowns", "decimal", "derived")
    col(f, "price_return", "Monthly price-only return; total minus price = income yield", "decimal", "derived")
    col(f, "dividends", "Income distributions paid in the month", "USD per share", "derived")
    col(f, "cap_gains", "Capital-gain distributions paid in the month", "USD per share", "derived")
    col(f, "trading_days", "Trading days observed (data-quality check)", "count", "derived", "optional")


# ---------------------------------------------------------------- SEC fees

FEE_TAGS = {
    "ExpensesOverAssets": ("expense_ratio_gross", "Total annual fund operating expenses (gross)", "core"),
    "NetExpensesOverAssets": ("expense_ratio_net", "Total annual operating expenses after waivers (what investor pays)",
                              "core"),
    "ManagementFeesOverAssets": ("management_fee", "Management (advisory) fee", "core"),
    "DistributionAndService12b1FeesOverAssets": ("fee_12b1", "12b-1 distribution and service fee", "core"),
    "OtherExpensesOverAssets": ("other_expenses", "Other operating expenses", "optional"),
    "AcquiredFundFeesAndExpensesOverAssets": ("acquired_fund_fees", "Fees of underlying funds (fund-of-funds)",
                                              "optional"),
    "FeeWaiverOrReimbursementOverAssets": ("fee_waiver", "Contractual fee waiver / reimbursement (negative)",
                                           "optional"),
    "MaximumSalesChargeImposedOnPurchasesOverOfferingPrice": ("front_load_max",
                                                              "Maximum front-end sales charge on purchases", "core"),
    "MaximumDeferredSalesChargeOverOfferingPrice": ("cdsc_max", "Maximum contingent deferred sales charge (exit fee)",
                                                    "core"),
    "MaximumDeferredSalesChargeOverOther": ("cdsc_max_alt", "Max CDSC stated on another base (e.g. lower of cost/NAV)",
                                            "optional"),
    "RedemptionFeeOverRedemption": ("redemption_fee", "Short-term redemption fee", "core"),
    "MaximumAccountFee": ("account_fee_max_usd", "Maximum annual account fee", "optional"),
    "ExpenseBreakpointMinimumInvestmentRequiredAmount": ("load_breakpoint_min_usd",
                                                         "Smallest investment that earns a sales-load discount",
                                                         "optional"),
    "PortfolioTurnoverRate": ("turnover", "Portfolio turnover rate; proxy for capital-gain distribution drag", "core"),
    "ExpenseExampleYear01": ("cost_10k_1y_usd", "Prospectus cost example: $ paid on $10,000 over 1 year", "optional"),
    "ExpenseExampleYear03": ("cost_10k_3y_usd", "Prospectus cost example over 3 years", "optional"),
    "ExpenseExampleYear05": ("cost_10k_5y_usd", "Prospectus cost example over 5 years", "optional"),
    "ExpenseExampleYear10": ("cost_10k_10y_usd", "Prospectus cost example over 10 years", "optional"),
}
DROP_FEE_COLS = {"cdsc_max_alt", "load_breakpoint_min_usd"}  # merged into cdsc_max / ~1% populated
RET_MEASURES = {"": "before_tax", "ReturnBeforeTaxes": "before_tax",
                "AfterTaxesOnDistributions": "after_tax_dist",
                "AfterTaxesOnDistributionsAndSales": "after_tax_dist_sale"}
RET_YEARS = {"4": "1y", "20": "5y", "40": "10y"}
BASE_DIMS = {"Class", "LegalEntity", "DocumentInformationDocument", "PerformanceMeasure"}


def _dims(s: str) -> set:
    return {p.split("=")[0] for p in str(s).split(";") if "=" in p}


def build_fees():
    rels = sorted((RAW / "sec" / "risk_return").glob("*_rr1"))
    nums, subs, scns = [], [], []
    for r in rels:
        sub = pd.read_csv(r / "sub.tsv", sep="\t", dtype=str, encoding="latin1",
                          usecols=["adsh", "cik", "name", "form", "filed", "effdate"])
        scn = pd.read_csv(r / "scn.tsv", sep="\t", dtype=str, encoding="latin1")
        num = pd.read_csv(r / "num.tsv", sep="\t", dtype=str, encoding="latin1",
                          usecols=["adsh", "tag", "ddate", "qtrs", "uom", "series", "class", "measure", "otherdims",
                                   "value"])
        num = num[num["tag"].isin(set(FEE_TAGS) | {"AvgAnnlRtrPct"}) & num["class"].notna()]
        nums.append(num), subs.append(sub), scns.append(scn)
    sub = pd.concat(subs).drop_duplicates("adsh")
    num = pd.concat(nums).merge(sub[["adsh", "filed", "form"]], on="adsh", how="left")
    num["value"] = pd.to_numeric(num["value"], errors="coerce")
    num = num.dropna(subset=["value"])
    # keep plain facts: only class / entity / document / performance-measure dimensions
    num = num[num["otherdims"].fillna("").map(lambda s: _dims(s) <= BASE_DIMS)]
    num = num.sort_values(["filed", "ddate"], ascending=False)

    fees = num[num["tag"].isin(FEE_TAGS)].copy()
    fees["field"] = fees["tag"].map(lambda t: FEE_TAGS[t][0])
    agg = {"load_breakpoint_min_usd": "min"}
    latest = fees.drop_duplicates(["class", "field", "adsh"])
    # newest filing per class wins; breakpoints take the smallest within that filing
    newest = latest.groupby("class")["filed"].transform("max")
    latest = latest[latest["filed"] == newest]
    wide = latest.pivot_table(index="class", columns="field", values="value",
                              aggfunc=lambda s: s.min() if s.name in agg else s.iloc[0])
    meta = latest.drop_duplicates("class").set_index("class")[["series", "adsh", "filed", "form", "ddate"]]
    wide = meta.join(wide)

    ret = num[(num["tag"] == "AvgAnnlRtrPct") & num["qtrs"].isin(RET_YEARS)].copy()
    ret["m"] = ret["measure"].fillna("").map(RET_MEASURES)
    ret = ret.dropna(subset=["m"])
    ret = ret[ret["filed"] == ret.groupby("class")["filed"].transform("max")]
    ret["field"] = "ret_" + ret["qtrs"].map(RET_YEARS) + "_" + ret["m"]
    rw = ret.drop_duplicates(["class", "field"]).pivot(index="class", columns="field", values="value")
    rw["returns_asof"] = ret.drop_duplicates("class").set_index("class")["ddate"]
    wide = wide.join(rw, how="left")

    scn = pd.concat(scns).dropna(subset=["classid"])
    scn = scn.merge(sub[["adsh", "filed", "name"]], on="adsh", how="left").sort_values("filed", ascending=False)
    scn = scn.drop_duplicates("classid").set_index("classid")[["ticker", "seriesname", "classname", "name"]]
    wide = scn.join(wide, how="inner").reset_index().rename(columns={
        "classid": "class_id", "series": "series_id", "seriesname": "fund_name", "classname": "share_class",
        "name": "registrant", "adsh": "accession", "ddate": "fees_asof"})
    wide = wide[wide["ticker"].notna() & (wide["ticker"].str.strip() != "")]
    wide["ticker"] = wide["ticker"].str.upper().str.strip()
    universe = {t for ts in TICKERS.values() for t in ts}
    wide["in_universe"] = wide["ticker"].isin(universe).astype(int)
    wide["is_synthetic"] = 0
    if "cdsc_max_alt" in wide:
        wide["cdsc_max"] = wide[["cdsc_max", "cdsc_max_alt"]].max(axis=1)
    # funds tag a net ratio only when a waiver exists; the investor pays net if present, else gross
    wide["expense_ratio"] = wide["expense_ratio_net"].fillna(wide["expense_ratio_gross"])
    lead = ["ticker", "class_id", "series_id", "fund_name", "share_class", "registrant", "form", "filed",
            "fees_asof", "accession", "in_universe", "is_synthetic", "expense_ratio"]
    fee_cols = [v[0] for v in FEE_TAGS.values() if v[0] in wide and v[0] not in DROP_FEE_COLS]
    ret_cols = sorted(c for c in wide if c.startswith("ret_")) + ["returns_asof"]
    wide = wide[lead + fee_cols + ret_cols].sort_values(["in_universe", "ticker"], ascending=[False, True])
    raw = [p for r in rels for p in r.iterdir()] + [RAW / "sec" / "company_tickers_mf.json"]
    save(wide, "fund_fees.csv", raw, "SEC DERA prospectus risk/return summary (5 releases)")

    s = "SEC DERA Mutual Fund Prospectus Risk/Return Summary data sets (XBRL, N-1A filings)"
    f = "fund_fees.csv"
    col(f, "ticker", "Share-class ticker (join key to prices)", "text", s)
    col(f, "class_id", "SEC share-class contract id (C000...)", "text", s)
    col(f, "series_id", "SEC series (fund) id (S000...)", "text", s)
    col(f, "fund_name", "Fund (series) name", "text", s)
    col(f, "share_class", "Share class name (A, C, Admiral, ...)", "text", s)
    col(f, "registrant", "Filing registrant (fund trust)", "text", s, "optional")
    col(f, "form", "Form type of the source filing (485BPOS, 497K, ...)", "text", s, "optional")
    col(f, "filed", "Filing date of the prospectus used", "YYYYMMDD", s)
    col(f, "fees_asof", "Period date of the fee table", "YYYYMMDD", s)
    col(f, "accession", "EDGAR accession number; cite as the source of each fee", "text", s)
    col(f, "in_universe", "1 if ticker is in the engine's product universe", "flag", "project")
    col(f, "is_synthetic", "0 = real filed data (problem statement requires synthetic labelling)", "flag", "project")
    col(f, "expense_ratio", "Annual cost the investor pays: net ratio if the fund reports a waiver, else gross. "
        "Main fee input to the engine", "decimal fraction of assets", s)
    for tag, (name, desc, role) in FEE_TAGS.items():
        if name in fee_cols:
            unit = "USD" if name.endswith("_usd") else "decimal fraction of assets / amount"
            col(f, name, f"{desc} [XBRL tag {tag}]", unit, s, role)
    for c in ret_cols[:-1]:
        _, yrs, *kind = c.split("_")
        col(f, c, f"Prospectus average annual return, {yrs}, {' '.join(kind).replace('dist', 'distributions')} "
            "(validates mutual-fund vs ETF tax-drag model)", "decimal", s, "optional")
    col(f, "returns_asof", "Period end of prospectus returns", "YYYYMMDD", s, "optional")


# ---------------------------------------------------------------- FRED / BLS / BEA

DROP_FRED = {"SP500", "NASDAQCOM", "CPIAUCSL", "CPILFESL", "PCEPI", "DTB3", "GS10", "FEDFUNDS"}
FRED_ROLE_OPTIONAL = {"T5YIFR", "DFII30", "BAMLC0A0CMEY", "BAMLH0A0HYM2EY", "HQMCB2YR", "HQMCB5YR", "MORTGAGE30US",
                      "CSUSHPINSA", "UNRATE", "AAA", "BAA"}
FRED_USE = {
    "rates": "risk-free rate, yield curve for bond pricing (duration/convexity), Vasicek/CIR calibration",
    "real": "real yields and inflation expectations for TIPS and real-return assumptions",
    "credit": "corporate default spread for bond expected return; stress regimes",
    "hqm": "IRS 417(e)-style corporate curve for pension lump-sum vs annuity valuation",
    "markets": "volatility regime / housing / mortgage context",
    "macro": "recession flag for regime labelling; unemployment",
}


def build_macro():
    meta = json.loads((RAW / "fred" / "_series_metadata.json").read_text())
    files = [p for p in (RAW / "fred").glob("*.csv")]
    daily, monthly = {}, {}
    for p in files:
        sid = p.stem
        if sid in DROP_FRED:
            continue
        s = pd.read_csv(p, parse_dates=["date"]).set_index("date")["value"].dropna()
        freq = meta.get(sid, {}).get("frequency", "")
        if freq.startswith("Daily"):
            daily[sid] = s
        monthly[sid] = s.resample("ME").last()
    rd = pd.DataFrame(daily).sort_index()
    rd = rd[rd.index >= "1962-01-01"].dropna(how="all").reset_index().rename(columns={"index": "date"})
    rd["date"] = rd["date"].dt.date
    save(rd, "rates_daily.csv", [], "(FRED daily subset)")

    bls = pd.read_csv(RAW / "bls" / "bls_cpi.csv")
    bls = bls[bls["period"].str.match(r"M(0[1-9]|1[0-2])$")]
    bls["date"] = pd.to_datetime(bls["year"].astype(str) + "-" + bls["period"].str[1:] + "-01") + pd.offsets.MonthEnd()
    bls_names = {"CUUR0000SA0": "cpi_u_nsa", "CUSR0000SA0": "cpi_u_sa", "CUUR0000SA0L1E": "cpi_core_nsa",
                 "CWUR0000SA0": "cpi_w_nsa", "CUUR0000SAM": "cpi_medical_nsa"}
    bw = bls.pivot_table(index="date", columns="series_id", values="value").rename(columns=bls_names)

    bea = pd.read_csv(RAW / "bea" / "nipa_T20804_M.csv", usecols=["SeriesCode", "LineDescription", "TimePeriod",
                                                                    "DataValue"])
    core_code = bea.loc[bea["LineDescription"].str.contains("excluding food and energy", case=False),
                        "SeriesCode"].iloc[0]
    bea = bea[bea["SeriesCode"].isin(["DPCERG", core_code])].copy()
    bea["date"] = pd.to_datetime(bea["TimePeriod"], format="%YM%m") + pd.offsets.MonthEnd()
    bea["DataValue"] = pd.to_numeric(bea["DataValue"].astype(str).str.replace(",", ""), errors="coerce")
    pw = bea.pivot_table(index="date", columns="SeriesCode", values="DataValue").rename(
        columns={"DPCERG": "pce_price_index", core_code: "pce_core_price_index"})

    mm = pd.DataFrame(monthly).join(bw, how="outer").join(pw, how="outer").sort_index()
    mm = mm[mm.index >= "1913-01-01"].reset_index().rename(columns={"index": "date"})
    mm["date"] = mm["date"].dt.date
    save(mm, "macro_monthly.csv", files + [RAW / "bls" / "bls_cpi.csv"] + list((RAW / "bea").glob("*")),
         "FRED (38 series) + BLS CPI + BEA NIPA")

    g = pd.read_csv(RAW / "bea" / "nipa_T10101_Q.csv", usecols=["SeriesCode", "TimePeriod", "DataValue"])
    g = g[g["SeriesCode"] == "A191RL"].copy()
    g["quarter"] = g["TimePeriod"]
    g["real_gdp_growth_saar"] = pd.to_numeric(g["DataValue"], errors="coerce") / 100
    save(g[["quarter", "real_gdp_growth_saar"]], "gdp_quarterly.csv", [], "(BEA T10101 line 1)")

    fs = "FRED, Federal Reserve Bank of St. Louis"
    col("rates_daily.csv", "date", "Business day", "YYYY-MM-DD", fs)
    col("macro_monthly.csv", "date", "Month end (daily/weekly series: last observation of month)", "YYYY-MM-DD", fs)
    for sid in sorted(set(daily) | set(monthly)):
        m = meta.get(sid, {})
        role = "optional" if sid in FRED_ROLE_OPTIONAL else "core"
        use = FRED_USE.get(m.get("group", ""), "")
        desc = f"{m.get('title', sid)}. Use: {use}"
        unit = m.get("units", "")
        if sid in daily:
            col("rates_daily.csv", sid, desc, unit, fs, role)
        col("macro_monthly.csv", sid, desc, unit, fs, role)
    bs = "BLS Consumer Price Index (public API v2)"
    for code, name in bls_names.items():
        role = "optional" if name in ("cpi_u_sa", "cpi_medical_nsa") else "core"
        use = {"cpi_u_nsa": "deflator to real dollars; inflation assumption", "cpi_u_sa": "smoothed headline",
               "cpi_core_nsa": "underlying inflation trend", "cpi_w_nsa": "Social Security COLA indexation",
               "cpi_medical_nsa": "retiree health-cost inflation sensitivity"}[name]
        col("macro_monthly.csv", name, f"{code}: {use}", "index 1982-84=100", bs, role)
    col("macro_monthly.csv", "pce_price_index", "PCE chain price index (Fed's inflation target measure)",
        "index 2017=100", "BEA NIPA Table 2.8.4", "optional")
    col("macro_monthly.csv", "pce_core_price_index", "Core PCE price index (ex food & energy)", "index 2017=100",
        "BEA NIPA Table 2.8.4", "optional")
    col("gdp_quarterly.csv", "quarter", "Quarter", "YYYYQn", "BEA NIPA Table 1.1.1")
    col("gdp_quarterly.csv", "real_gdp_growth_saar", "Real GDP growth, seasonally adjusted annual rate; "
        "growth input to Grinold-Kroner and regime labelling", "decimal", "BEA NIPA Table 1.1.1", "optional")


# ---------------------------------------------------------------- extras

def build_extras():
    ex = RAW / "extras"
    # Shiller
    s = pd.read_excel(ex / "shiller_ie_data.xls", sheet_name="Data", header=None, skiprows=8)
    s = s.iloc[:, [0, 1, 2, 3, 4, 6, 12, 14, 16, 17]]
    s.columns = ["date_code", "sp_price", "sp_dividend", "sp_earnings", "cpi", "gs10", "cape", "tr_cape",
                 "excess_cape_yield", "bond_total_return_index"]
    s = s[pd.to_numeric(s["date_code"], errors="coerce").notna()].copy()
    code = s["date_code"].astype(float).map(lambda x: f"{x:.2f}")
    s.insert(0, "month_end", (pd.to_datetime(code.str[:4] + "-" + code.str[5:7] + "-01") + pd.offsets.MonthEnd()).dt.date)
    s = s.drop(columns="date_code")
    for c in s.columns[1:]:
        s[c] = pd.to_numeric(s[c], errors="coerce")
    s["gs10"] = s["gs10"] / 100
    s = s.dropna(subset=["sp_price"])
    save(s, "shiller_monthly.csv", [ex / "shiller_ie_data.xls"], "Shiller ie_data.xls")
    src = "Robert J. Shiller, Online Data (ie_data.xls)"
    f = "shiller_monthly.csv"
    for c, d, u, r in [("month_end", "Month end", "YYYY-MM-DD", "core"),
                       ("sp_price", "S&P Composite price (monthly average of daily closes)", "index points", "core"),
                       ("sp_dividend", "Trailing 12m dividends; D/P = Grinold-Kroner income term", "index points", "core"),
                       ("sp_earnings", "Trailing 12m earnings; real EPS growth term", "index points", "core"),
                       ("cpi", "CPI-U used by Shiller", "index", "core"),
                       ("gs10", "10-year Treasury yield", "decimal", "core"),
                       ("cape", "Cyclically adjusted P/E (P/E10); valuation-change term", "ratio", "core"),
                       ("tr_cape", "Total-return CAPE (adjusts for payout changes)", "ratio", "optional"),
                       ("excess_cape_yield", "1/CAPE minus real 10y yield; equity risk premium proxy", "decimal",
                        "optional"),
                       ("bond_total_return_index", "Shiller monthly total bond return index", "index", "optional")]:
        col(f, c, d, u, src, r)

    # Damodaran
    d = pd.read_excel(ex / "damodaran_histretSP.xls", sheet_name="Returns by year", header=None)
    hdr = d.index[d.iloc[:, 0].astype(str).str.strip() == "Year"][0]
    d = d.iloc[hdr + 1:, :8]
    d.columns = ["year", "sp500_total_return", "us_small_cap_return", "tbill_3m_return", "tbond_10y_return",
                 "baa_corp_bond_return", "real_estate_return", "gold_return"]
    d = d[pd.to_numeric(d["year"], errors="coerce").between(1900, 2100)].apply(pd.to_numeric, errors="coerce")
    d["year"] = d["year"].astype(int)
    save(d, "damodaran_annual.csv", [ex / "damodaran_histretSP.xls"], "Damodaran histretSP.xls")
    src = "Aswath Damodaran, NYU Stern, Historical Returns on Stocks, Bonds and Bills"
    f = "damodaran_annual.csv"
    col(f, "year", "Calendar year (1928+)", "year", src)
    for c, desc, r in [("sp500_total_return", "S&P 500 incl. dividends", "core"),
                       ("us_small_cap_return", "US small cap (bottom decile)", "optional"),
                       ("tbill_3m_return", "3-month T-bill", "core"), ("tbond_10y_return", "10-year T-bond", "core"),
                       ("baa_corp_bond_return", "Baa corporate bond", "core"),
                       ("real_estate_return", "US home prices (Shiller-based)", "optional"),
                       ("gold_return", "Gold price", "core")]:
        col(f, c, f"Annual return: {desc}. Long history for 2000/2008/2022-style stress tests and bootstrap", "decimal",
            src, r)

    # Fama-French
    def ff(name):
        z = zipfile.ZipFile(ex / name)
        lines = z.read(z.namelist()[0]).decode("latin1").splitlines()
        start = next(i for i, l in enumerate(lines) if l.startswith(",Mkt-RF"))
        end = next(i for i, l in enumerate(lines) if i > start and "Annual" in l)
        df = pd.read_csv(io.StringIO("\n".join(lines[start:end])))
        df = df.rename(columns={df.columns[0]: "ym"})
        df = df[df["ym"].astype(str).str.strip().str.fullmatch(r"\d{6}")]
        df["ym"] = df["ym"].astype(str).str.strip()
        return df.set_index("ym").apply(pd.to_numeric, errors="coerce") / 100
    f3, f5 = ff("ff3_factors.zip"), ff("ff5_factors.zip")
    fac = f5.combine_first(f3)[["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"]]
    fac.columns = ["mkt_rf", "smb", "hml", "rmw", "cma", "rf"]
    fac.insert(0, "month_end", (pd.to_datetime(fac.index, format="%Y%m") + pd.offsets.MonthEnd()).date)
    save(fac.reset_index(drop=True), "ff_factors_monthly.csv", [ex / "ff3_factors.zip", ex / "ff5_factors.zip"],
         "Ken French data library (3 + 5 factor)")
    src = "Kenneth R. French Data Library (Tuck/Dartmouth)"
    f = "ff_factors_monthly.csv"
    col(f, "month_end", "Month end (1926-07+)", "YYYY-MM-DD", src)
    col(f, "mkt_rf", "US market excess return; equity premium and fund beta", "decimal", src)
    col(f, "smb", "Size factor (small minus big)", "decimal", src, "optional")
    col(f, "hml", "Value factor (high minus low B/M)", "decimal", src, "optional")
    col(f, "rmw", "Profitability factor (1963+)", "decimal", src, "optional")
    col(f, "cma", "Investment factor (1963+)", "decimal", src, "optional")
    col(f, "rf", "1-month T-bill return (risk-free rate)", "decimal", src)


def build_implied():
    """Damodaran implied ERP file: S&P 500 dividend, buyback and earnings yields 1960+ (Grinold-Kroner inputs)."""
    raw = RAW / "extras" / "damodaran_histimpl.xls"
    d = pd.read_excel(raw, sheet_name=0, header=None)
    d = d[pd.to_numeric(d[0], errors="coerce").between(1900, 2100)].iloc[:, :18].apply(pd.to_numeric,
                                                                                        errors="coerce")
    d.columns = ["year", "earnings_yield", "dividend_yield", "sp500_level", "earnings", "dividends",
                 "dividends_plus_buybacks", "earnings_growth", "dividend_growth", "tbill_rate", "tbond_rate",
                 "bond_minus_bill", "smoothed_growth", "implied_erp_ddm", "analyst_growth_estimate",
                 "implied_erp_fcfe", "implied_erp_risk_adj_rf", "implied_erp_sustainable_payout"]
    d["year"] = d["year"].astype(int)
    d["cash_yield"] = d["dividends_plus_buybacks"] / d["sp500_level"]
    d["buyback_yield"] = d["cash_yield"] - d["dividend_yield"]
    keep = ["year", "sp500_level", "earnings", "dividends", "dividends_plus_buybacks", "earnings_yield",
            "dividend_yield", "buyback_yield", "cash_yield", "earnings_growth", "dividend_growth", "tbill_rate",
            "tbond_rate", "implied_erp_fcfe", "implied_erp_ddm", "analyst_growth_estimate", "smoothed_growth"]
    save(d[keep], "damodaran_implied_erp.csv", [raw], "Damodaran histimpl.xls")
    src = "Aswath Damodaran, NYU Stern, Implied Equity Risk Premiums (histimpl.xls)"
    f = "damodaran_implied_erp.csv"
    for c, desc, unit, role in [
        ("year", "Calendar year (1960+), values at year end", "year", "core"),
        ("sp500_level", "S&P 500 index level at year end", "index points", "core"),
        ("earnings", "S&P 500 trailing 12m earnings", "index points", "core"),
        ("dividends", "S&P 500 trailing 12m dividends", "index points", "core"),
        ("dividends_plus_buybacks", "Dividends plus net buybacks (total cash returned)", "index points", "core"),
        ("earnings_yield", "Earnings / price", "decimal", "core"),
        ("dividend_yield", "Dividends / price; Grinold-Kroner income term", "decimal", "core"),
        ("buyback_yield", "(Dividends+buybacks - dividends) / price; Grinold-Kroner buyback term (derived)",
         "decimal", "core"),
        ("cash_yield", "Total cash yield (dividends + buybacks) / price (derived)", "decimal", "core"),
        ("earnings_growth", "Year-on-year change in earnings; real EPS growth term (deflate with CPI)", "decimal",
         "core"),
        ("dividend_growth", "Year-on-year change in dividends", "decimal", "optional"),
        ("tbill_rate", "3-month T-bill rate at year end", "decimal", "optional"),
        ("tbond_rate", "10-year T-bond rate at year end", "decimal", "optional"),
        ("implied_erp_fcfe", "Damodaran implied equity risk premium (FCFE model); cross-check for CMA", "decimal",
         "core"),
        ("implied_erp_ddm", "Implied premium from dividend discount model", "decimal", "optional"),
        ("analyst_growth_estimate", "Consensus analyst earnings growth estimate", "decimal", "optional"),
        ("smoothed_growth", "Damodaran smoothed long-run growth", "decimal", "optional")]:
        col(f, c, desc, unit, src, role)


MANUAL = ROOT / "data" / "manual_fees.csv"


def build_manual():
    """Validate data/manual_fees.csv (hand-entered fees for funds without an SEC fee table); export verified rows."""
    m = pd.read_csv(MANUAL, dtype={"checked_on": str})
    sys.path.insert(0, str(ROOT / "src"))
    from models import TAX_CLASSES
    bad = m[~m["tax_class"].isin(TAX_CLASSES)]
    if len(bad):
        raise ValueError(f"manual_fees.csv: unknown tax_class for {bad.ticker.tolist()}")
    v = m[m["verified"] == 1].copy()
    missing = v[v["expense_ratio"].isna() | v["source_url"].isna() | v["checked_on"].isna()]
    if len(missing):
        raise ValueError(f"manual_fees.csv: verified rows need expense_ratio, source_url, checked_on: "
                         f"{missing.ticker.tolist()}")
    v["is_synthetic"] = 0
    v["entry_method"] = "manual"
    save(v, "fund_fees_manual.csv", [MANUAL], "data/manual_fees.csv (hand-entered, verified rows only)")
    print(f"  manual fees: {len(v)} of {len(m)} rows verified"
          + ("" if len(v) == len(m) else f"; still to check: {m[m.verified != 1].ticker.tolist()}"))
    src = "Sponsor fact sheet / prospectus, entered by hand (data/manual_fees.csv)"
    f = "fund_fees_manual.csv"
    for c, desc, unit, role in [
        ("ticker", "Ticker of an exchange-traded trust or commodity pool with no N-1A fee table", "text", "core"),
        ("fund_name", "Product name", "text", "core"),
        ("sponsor", "Sponsor / issuer", "text", "core"),
        ("structure", "Legal structure (UIT, grantor trust, commodity pool)", "text", "core"),
        ("tax_class", "Engine tax class: equity, collectible (28% max LTCG), sec1256 (60/40 futures, K-1)",
         "category", "core"),
        ("expense_ratio", "Total annual expense ratio (sponsor figure)", "decimal", "core"),
        ("front_load_max", "Front-end sales charge (0 for exchange-traded products)", "decimal", "core"),
        ("cdsc_max", "Deferred sales charge (0 for exchange-traded products)", "decimal", "core"),
        ("fee_12b1", "12b-1 fee", "decimal", "core"),
        ("redemption_fee", "Redemption fee", "decimal", "core"),
        ("source_url", "Page the expense ratio was read from", "URL", "core"),
        ("checked_on", "Date the figure was checked", "YYYY-MM-DD", "core"),
        ("verified", "1 = a team member checked the figure against the source", "flag", "core"),
        ("notes", "Fee or tax caveats (waivers, K-1, contango)", "text", "optional"),
        ("is_synthetic", "0 = real sponsor-published figure", "flag", "core"),
        ("entry_method", "manual (vs SEC XBRL in fund_fees.csv)", "text", "core")]:
        col(f, c, desc, unit, src, role)


BUILDERS = {"prices": build_prices, "fees": build_fees, "macro": build_macro, "extras": build_extras,
            "implied": build_implied, "manual": build_manual}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma list of " + ",".join(BUILDERS) + "; updates those files in place "
                    "and keeps the rest of data/processed/ (no raw data needed for other parts)")
    a = ap.parse_args()
    names = a.only.split(",") if a.only else list(BUILDERS)
    if not a.only:
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.mkdir(parents=True)
    print("building data/processed/ :", ", ".join(names))
    for n in names:
        BUILDERS[n]()
    new_dict, new_sizes = pd.DataFrame(DICT), pd.DataFrame(SIZES)
    dpath, spath = OUT / "data_dictionary.csv", OUT / "size_report.csv"
    if a.only and dpath.exists():
        old = pd.read_csv(dpath)
        new_dict = pd.concat([old[~old["file"].isin(set(new_dict["file"]))], new_dict], ignore_index=True)
        olds = pd.read_csv(spath)
        new_sizes = pd.concat([olds[~olds["processed_file"].isin(set(new_sizes["processed_file"]))], new_sizes],
                              ignore_index=True)
    new_dict.to_csv(dpath, index=False)
    new_sizes.to_csv(spath, index=False)
    man = RAW / "manifest.json"
    if man.exists() and not a.only:
        shutil.copy(man, OUT / "sources_manifest.json")
    print(f"processed total {mb(OUT.rglob('*')):.1f} MB")


if __name__ == "__main__":
    main()
