"""Build docs/Dataset_Features.pdf from data/processed/ (run scripts/build_dataset.py first)."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (CondPageBreak, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parent.parent
P = ROOT / "data" / "processed"
OUT = ROOT / "docs" / "Dataset_Features.pdf"
sys.path.insert(0, str(ROOT / "scripts"))
from download_data import TICKERS  # noqa: E402

INK, MUTED, RULE, HEAD, CORE, OPT = (colors.HexColor(c) for c in
                                     ("#1b1f24", "#5b6470", "#d5dae1", "#eef1f5", "#1f5fa8", "#8a5a00"))
ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=17, leading=21, textColor=INK, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, leading=16, textColor=INK, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12.5, textColor=INK, alignment=TA_LEFT)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=7.6, leading=9.6)
SMALLB = ParagraphStyle("sb", parent=SMALL, fontName="Helvetica-Bold")
NOTE = ParagraphStyle("n", parent=BODY, fontSize=8.2, leading=11, textColor=MUTED)


def p(text, style=BODY):
    return Paragraph(text, style)


def table(rows, widths, header=True, zebra=True):
    data = [[c if isinstance(c, Paragraph) else p(str(c), SMALLB if (header and i == 0) else SMALL) for c in r]
            for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
          ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
          ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), HEAD), ("LINEBELOW", (0, 0), (-1, 0), 0.8, MUTED)]
    t.setStyle(TableStyle(st))
    return t


def date_range(df: pd.DataFrame) -> str:
    for c in ("date", "month_end", "year", "quarter", "filed"):
        if c in df:
            s = df[c].dropna().astype(str)
            return f"{s.min()} to {s.max()}"
    return "-"


FILES = {
    "prices_daily.csv": ("Daily prices and distributions", "ticker + date",
                         "Back-tests at 1/3/5/10 years, maximum drawdown, break-even timing, mutual-fund "
                         "capital-gain distribution history."),
    "prices_monthly.csv": ("Monthly total returns (derived)", "ticker + month_end",
                           "Main return series for the engine: volatility, correlations, historical bootstrap "
                           "Monte Carlo, stress replays (2000, 2008, 2022), CI roll-forward."),
    "fund_fees.csv": ("Fund fee tables from SEC prospectuses", "ticker (one row per share class)",
                      "Expense ratios, 12b-1 fees, front loads, CDSC exit charges and redemption fees for the "
                      "switching-cost and ongoing-cost model; prospectus after-tax returns to validate tax drag. "
                      "Covers 26k share classes so an advisor can enter any fund as a PI."),
    "rates_daily.csv": ("Daily rates, spreads, volatility", "date",
                        "Yield curve for bond pricing (duration/convexity), risk-free rate, credit spreads, "
                        "inflation breakevens; daily detail for rate-shock stress tests."),
    "macro_monthly.csv": ("Monthly macro panel", "date (month end)",
                          "All FRED series at month end plus official CPI (BLS) and PCE (BEA): real-dollar "
                          "deflator, Social Security COLA, HQM curve for pension lump sums, regime labels."),
    "gdp_quarterly.csv": ("Real GDP growth", "quarter", "Growth term in equity return model; regime labelling."),
    "shiller_monthly.csv": ("Shiller S&P valuation data", "month_end",
                            "Grinold-Kroner equity expected return: dividend yield, real EPS growth, CAPE "
                            "(valuation change). Long history from 1871."),
    "damodaran_annual.csv": ("Long-run annual asset-class returns", "year",
                             "Annual returns since 1928 for stocks, bonds, bills, Baa corporates, real estate, gold: "
                             "long-horizon stress tests and capital-market assumptions sanity check."),
    "damodaran_implied_erp.csv": ("S&P 500 yields and implied ERP", "year",
                                  "Grinold-Kroner inputs through 2025: dividend yield, buyback yield, earnings "
                                  "growth; Damodaran implied equity risk premium as a cross-check. Replaces Shiller "
                                  "for recent years (Shiller copy ends 2023-09)."),
    "fund_fees_manual.csv": ("Hand-entered fees (trusts and commodity pools)", "ticker",
                             "Expense ratios and tax class for the 7 universe tickers with no SEC fee table. Only "
                             "rows marked verified=1 in data/manual_fees.csv are exported; the engine reads this "
                             "alongside fund_fees.csv."),
    "ff_factors_monthly.csv": ("Fama-French factors", "month_end",
                               "Market risk premium and risk-free rate; factor betas / returns-based style analysis "
                               "of funds (Sharpe style analysis)."),
}

SOURCES = [
    ("FRED (St. Louis Fed)", "API key", "Free; cite FRED. Some series are third-party data that keep their "
     "owners' copyright (ICE BofA spreads, Moody's Aaa/Baa, Case-Shiller, CBOE VIX). Check before republishing "
     "raw values."),
    ("BLS Consumer Price Index", "API key", "US government work, public domain."),
    ("BEA NIPA tables", "API key", "US government work, public domain."),
    ("SEC EDGAR / DERA risk-return data sets", "User-Agent", "US government work, public domain."),
    ("Yahoo Finance via yfinance", "none", "Unofficial access. Yahoo's terms restrict redistribution: for the "
     "public Dataset deliverable, ship the download script and ticker list, or re-source prices from a provider "
     "that permits redistribution."),
    ("Ken French Data Library", "none", "Free for research; cite Kenneth R. French."),
    ("Robert Shiller online data", "none", "Free; cite Shiller, Irrational Exuberance data."),
    ("Aswath Damodaran, NYU Stern", "none", "Free; cite Damodaran Online."),
]

DROPPED = [
    ("SEC txt.tsv (5 x ~190 MB)", "Prospectus narrative text (strategy and risk paragraphs). No numbers the engine "
     "uses. About 70% of the raw size."),
    ("SEC lab, cal, tag, readme", "XBRL labels, calculation links and tag definitions; only needed to read raw "
     "XBRL."),
    ("SEC sub.tsv address / phone / EIN columns", "Registrant contact details, irrelevant to the model."),
    ("SEC num.tsv non-fee tags and dimensioned facts", "Bar-chart quarters, index benchmark rows, footnotes; kept "
     "fee tags and fund-level returns only."),
    ("SEC company_tickers_mf.json", "Ticker map duplicated by scn.tsv inside each release."),
    ("Prices: Open, High, Low, Volume, Stock Splits", "Engine uses close-to-close total returns; splits already in "
     "adjusted prices."),
    ("FRED SP500, NASDAQCOM", "Duplicate of ^GSPC / ^IXIC price history (FRED keeps only 10 years of SP500)."),
    ("FRED CPIAUCSL, CPILFESL, PCEPI", "Duplicates; official BLS CPI and BEA PCE kept instead."),
    ("FRED DTB3, GS10, FEDFUNDS", "Duplicates of DGS3MO / TB3MS, DGS10 and DFF."),
    ("BLS annual-average rows (M13)", "Derivable from monthly values."),
    ("BEA PCE component lines (goods, services, ...)", "Only headline and core PCE are used."),
    ("Fund fee columns cdsc_max_alt, load_breakpoint_min_usd", "Folded into cdsc_max / populated for ~1% of funds."),
    ("Shiller real-price and 10-year annualised columns", "Derivable from price, dividend and CPI."),
]

LIMITS = [
    "<b>Shiller file ends 2023-09.</b> The Yale-hosted ie_data.xls is no longer updated (the series moved to "
    "shillerdata.com). Recent dividend, buyback and earnings yields come from damodaran_implied_erp.csv (to 2025); "
    "Shiller is used for the long monthly history and CAPE.",
    "<b>7 universe tickers have no SEC fee table</b> (SPY, GLD, IAU, IBIT, USO, DBC, GSG). They are trusts or "
    "commodity pools that do not file N-1A prospectuses. Their fees are entered by hand in data/manual_fees.csv "
    "with a source URL and check date; only rows marked verified=1 reach fund_fees_manual.csv.",
    "<b>Damodaran yields are annual (year end)</b>; use them for long-run assumptions, not month-level timing.",
    "<b>Fee coverage varies by field:</b> expense_ratio is filled for 99.9% of share classes, turnover for about 20% "
    "and after-tax returns for 24-37%. Missing values mean the fund did not tag the item, not zero.",
    "<b>Prices start at each fund's inception</b> (e.g. IBIT 2024, SGOV 2020). For long back-tests and the 2000/2008 "
    "stress replays use older proxies: VFINX, VBMFX, VGSIX, ^GSPC, ^IXIC, or Damodaran annual returns.",
    "<b>Latest months are partial</b> for some macro series (CPI, HQM, unemployment are released with a lag); "
    "use the last complete month for current assumptions.",
    "<b>Units differ by source:</b> FRED yields are in percent (4.91 = 4.91%); fund fees, Shiller gs10, "
    "Fama-French factors and all returns are decimals (0.0004 = 0.04%).",
]

ENGINE_MAP = [
    ("Expected returns (Grinold-Kroner, CMAs)", "damodaran_implied_erp (dividend, buyback yield, earnings growth), "
     "shiller_monthly (CAPE), macro_monthly (DFII10, T10YIE), gdp_quarterly, damodaran_annual"),
    ("Bond expected return and pricing", "rates_daily / macro_monthly (DGS*, DFII*, BAMLC0A0CM, BAMLH0A0HYM2)"),
    ("Volatility, correlation, simulation", "prices_monthly.total_return, ff_factors_monthly"),
    ("Historical back-test 1/3/5/10y and drawdown", "prices_daily.adj_close, prices_monthly"),
    ("Stress tests 2000 / 2008 / 2022", "prices_monthly (long-history proxies), damodaran_annual, macro_monthly.USREC"),
    ("Switching and ongoing costs", "fund_fees + fund_fees_manual (expense_ratio, fee_12b1, front_load_max, "
     "cdsc_max, redemption_fee)"),
    ("Mutual fund vs ETF tax drag", "prices_daily.cap_gains, fund_fees.turnover, fund_fees.ret_*_after_tax_*"),
    ("Inflation, real dollars, SS COLA", "macro_monthly (cpi_u_nsa, cpi_w_nsa, T10YIE)"),
    ("Pension lump sum vs annuity", "macro_monthly (HQMCB*YR corporate curve)"),
    ("Regime labelling (calm / inflation / crisis)", "macro_monthly (USREC, VIXCLS, cpi), gdp_quarterly"),
]


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "momo - Dataset features (working document for the Technical Report)")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def main():
    dd = pd.read_csv(P / "data_dictionary.csv")
    sizes = pd.read_csv(P / "size_report.csv")
    W = A4[0] - 36 * mm
    story = [p("Dataset Features and Sources", H1),
             p(f"Advisor Investment Transition engine (momo) &middot; Inter IIT Tech Meet 15.0, LPL Financial "
               f"&middot; generated {date.today():%d %B %Y}", NOTE), Spacer(1, 6),
             p("This document lists every dataset and column the engine will use, where each comes from, its unit, "
               "and whether it is a <font color='#1f5fa8'><b>core</b></font> input or an "
               "<font color='#8a5a00'><b>optional</b></font> one that enables an extra feature. "
               "Raw downloads (1.4 GB) were reduced to the columns below (about 25 MB). Everything is regenerated with "
               "<font face='Courier'>python scripts/download_data.py</font> then "
               "<font face='Courier'>python scripts/build_dataset.py</font>; every raw file's URL and download time is "
               "in <font face='Courier'>data/processed/sources_manifest.json</font> (API keys removed)."),
             ]

    story.append(p("1. Files at a glance", H2))
    rows = [["File", "Content", "Rows", "Cols", "Coverage", "MB"]]
    for f, (title, key, _) in FILES.items():
        df = pd.read_csv(P / f, low_memory=False)
        rows.append([f, title, f"{len(df):,}", df.shape[1], date_range(df),
                     f"{(P / f).stat().st_size / 1e6:.2f}"])
    story.append(table(rows, [36 * mm, 50 * mm, 18 * mm, 11 * mm, 43 * mm, 16 * mm]))

    story.append(p("2. Size reduction", H2))
    raw_rows = [["Raw source", "Raw MB", "Processed file(s)", "Processed MB"]]
    groups = [("SEC prospectus risk/return data (5 releases)", ["fund_fees.csv"]),
              ("Yahoo Finance prices (56 tickers)", ["prices_daily.csv", "prices_monthly.csv"]),
              ("FRED + BLS + BEA", ["rates_daily.csv", "macro_monthly.csv", "gdp_quarterly.csv"]),
              ("Shiller ie_data.xls", ["shiller_monthly.csv"]), ("Damodaran histretSP.xls", ["damodaran_annual.csv"]),
              ("Damodaran histimpl.xls", ["damodaran_implied_erp.csv"]),
              ("data/manual_fees.csv (hand-entered)", ["fund_fees_manual.csv"]),
              ("Ken French factor files", ["ff_factors_monthly.csv"])]
    s = sizes.set_index("processed_file")
    tot_r = tot_p = 0.0
    for label, files in groups:
        r = s.loc[files, "raw_mb"].sum()
        q = s.loc[files, "processed_mb"].sum()
        tot_r, tot_p = tot_r + r, tot_p + q
        raw_rows.append([label, f"{r:,.2f}", ", ".join(files), f"{q:,.2f}"])
    raw_rows.append([p("<b>Total</b>", SMALL), p(f"<b>{tot_r:,.1f}</b>", SMALL), "",
                     p(f"<b>{tot_p:,.1f}</b>", SMALL)])
    story.append(table(raw_rows, [62 * mm, 20 * mm, 70 * mm, 22 * mm]))

    story.append(p("3. Sources and licensing", H2))
    story.append(table([["Source", "Access", "Licence / use notes"]] + SOURCES, [48 * mm, 18 * mm, 108 * mm]))

    story.append(p("4. Which data feeds which part of the engine", H2))
    story.append(table([["Engine component", "Datasets and columns"]] + ENGINE_MAP, [62 * mm, 112 * mm]))

    story.append(p("5. Product universe (price tickers)", H2))
    names = {"equity_us": "US equity", "equity_intl": "International equity", "active_mf": "Active mutual funds",
             "balanced": "Balanced / target date", "bonds": "Bonds", "cash": "Cash / T-bills",
             "real_estate": "Real estate", "commodities": "Gold and commodities", "crypto": "Crypto",
             "indices": "Indices (long history, rates, VIX)"}
    story.append(table([["Group", "Tickers"]] + [[names[g], ", ".join(t)] for g, t in TICKERS.items()],
                       [48 * mm, 126 * mm]))

    story.append(PageBreak())
    story.append(p("6. Column dictionary", H2))
    story.append(p("Role: <font color='#1f5fa8'><b>core</b></font> = used by the base model; "
                   "<font color='#8a5a00'><b>optional</b></font> = kept to enable an extra feature "
                   "(validation, sensitivity, extra display).", NOTE))
    for f, (title, key, use) in FILES.items():
        sub = dd[dd["file"] == f]
        head = [p(f"<b>{f}</b> &middot; {title}", ParagraphStyle("fh", parent=BODY, fontSize=10, spaceBefore=8)),
                p(f"<b>Key:</b> {key}. <b>Used for:</b> {use}", NOTE), Spacer(1, 3)]
        rows = [["Column", "Description", "Unit", "Role"]]
        for _, r in sub.iterrows():
            role = r["role"]
            rows.append([p(f"<font face='Courier'>{r['column']}</font>", SMALL),
                         p(str(r["description"]).replace("&", "&amp;"), SMALL), p(str(r["unit"]), SMALL),
                         p(f"<font color='{'#1f5fa8' if role == 'core' else '#8a5a00'}'>{role}</font>", SMALL)])
        story.append(CondPageBreak(45 * mm))  # keep the heading with the start of its table
        story += head + [table(rows, [40 * mm, 92 * mm, 28 * mm, 14 * mm])]
        story.append(p(f"Source: {sub['source'].iloc[0]}", NOTE))

    story.append(p("7. What was removed and why", H2))
    story.append(table([["Removed", "Reason"]] + DROPPED, [62 * mm, 112 * mm]))
    story.append(p("8. Known limitations to disclose", H2))
    for x in LIMITS:
        story.append(p("&bull; " + x))
        story.append(Spacer(1, 2))
    story.append(Spacer(1, 6))
    story.append(p("No personal data: all datasets are public market, macro and fund-filing data. Client personas are "
                   "kept separately in data/persona.json and are illustrative. Download and reduction scripts were "
                   "written with AI assistance (Claude Code) and reviewed by the team.", NOTE))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title="Dataset Features and Sources", author="momo team")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(OUT)


if __name__ == "__main__":
    main()
