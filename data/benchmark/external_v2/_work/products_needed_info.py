"""Proposed representative funds for holdings / PI funds with no product in data/products.json.
NORMALISE maps the name used in a case to a product category; PROPOSED gives the proposal per category.
Expense ratios: 'verified' = read from a search of the sponsor/aggregator page on 2026-12-03 (URL given);
'approx' = from the sponsor's published figure as last known, to be re-checked by the team before adding."""

NORMALISE = {
    "Employer stock fund (single company stock)": "Single stock / employer stock (concentrated position)",
    "Individual stocks (Google, Apple)": "Single stock / employer stock (concentrated position)",
    "Individual stocks (~40 names)": "Single stock / employer stock (concentrated position)",
    "Single stock: Procter & Gamble": "Single stock / employer stock (concentrated position)",
    "Individual stocks (trading account)": "Single stock / employer stock (concentrated position)",
    "Individual stocks (50+ names)": "Single stock / employer stock (concentrated position)",
    "Employer stock via ESPP": "Single stock / employer stock (concentrated position)",
    "Employer stock in 401(k)": "Single stock / employer stock (concentrated position)",
    "Single-premium immediate annuity (SPIA)": "Single-premium immediate annuity (life income)",
    "Single-premium immediate annuity (in payment)": "Single-premium immediate annuity (life income)",
    "Inflation-indexed single-premium immediate annuity": "Single-premium immediate annuity (life income)",
    "TIAA Traditional (fixed annuity in 403(b))": "Stable value / fixed (general-account) annuity",
    "Vanguard minimal-risk 401(k) option (stable value/money market)": "Stable value / fixed (general-account) annuity",
    "Fixed deferred annuity (MYGA) in IRA": "Fixed deferred annuity (MYGA)",
    "Inherited non-qualified deferred annuity": "Fixed deferred annuity (MYGA)",
    "Equity-indexed (fixed indexed) annuity": "Fixed indexed annuity",
    "American Century International Bond (BEGBX)": "International (non-US) bonds",
    "Hussman Strategic Growth (hedged equity, HSGFX)": "Hedged / options-overlay equity",
    "Pimco All-Asset (PASDX)": "Multi-asset / tactical allocation fund",
    "Currency fund": "Currency fund",
    "Cryptocurrency (bitcoin)": "Bitcoin (spot ETF)",
    "Venture capital trust (Mercia Northern VCT)": "Private equity / venture (UK VCT)",
    "Non-traded REIT": "Non-traded REIT",
    "Home equity conversion mortgage (HECM)": "Reverse mortgage (HECM) - not an investment product",
}

V = "verified 2026-12-03"
PROPOSED = {
    "Single stock / employer stock (concentrated position)": dict(
        asset_class="equity (single issuer)", ticker="(the client's own ticker, e.g. PG, KMB)", fund="Per-ticker product with idiosyncratic volatility; no fund",
        er="0", er_url="n/a (direct holding)", proxy="EQ", proxy_ok="no - EQ removes the concentration risk the PI is fixing",
        note="Most frequent gap. Model as EQ beta plus idiosyncratic vol (~25-35%/yr) and an embedded-gain lot; needed for stage 5 switching cost"),
    "Single-premium immediate annuity (life income)": dict(
        asset_class="income annuity (insurance contract)", ticker="none (contract)", fund="Quoted SPIA payout (e.g. from an annuity quote service); single/joint life, level or CPI-linked",
        er="0 explicit (cost is in the payout rate)", er_url="n/a", proxy="none; DBPension input can stand in for an annuity in payment",
        proxy_ok="partly - db_pension works for income already in payment; not for a purchase decision", note="Several PIs recommend buying one (KIP-003, MM-015)"),
    "Stable value / fixed (general-account) annuity": dict(
        asset_class="stable value", ticker="none public (plan-only); e.g. TIAA Traditional, Vanguard Retirement Savings Trust", fund="Plan stable-value fund",
        er="~0.25-0.50 (plan specific)", er_url="https://www.tiaa.org/public/investment-performance (plan disclosures)", proxy="SHORT",
        proxy_ok="yes for return/vol; misses book-value smoothing and transfer restrictions", note="Common in 401(k)/403(b) CIs"),
    "Fixed deferred annuity (MYGA)": dict(
        asset_class="fixed annuity", ticker="none (contract)", fund="Multi-year guaranteed annuity with surrender schedule",
        er="0 explicit (spread product)", er_url="n/a", proxy="SHORT (plus surrender_schedule/guarantee fields on a custom product)",
        proxy_ok="partly", note="Engine Product already supports guarantee and surrender_schedule; add per case"),
    "Fixed indexed annuity": dict(
        asset_class="fixed indexed annuity", ticker="none (contract)", fund="FIA with cap/participation rate and surrender schedule",
        er="0 explicit; caps/spreads embed cost", er_url="n/a", proxy="VA", proxy_ok="no - VA has equity downside an FIA does not",
        note="Better: BD-like floor (0%) with capped equity upside via the guarantee field"),
    "International (non-US) bonds": dict(
        asset_class="bond", ticker="BNDX", fund="Vanguard Total International Bond ETF (USD hedged)", er="0.07 (" + V + ")",
        er_url="https://investor.vanguard.com/investment-products/etfs/profile/BNDX", proxy="BD", proxy_ok="yes (hedged intl bonds track US agg closely)",
        note="Also in the previous round's PCV-01 PI"),
    "Hedged / options-overlay equity": dict(
        asset_class="equity (hedged)", ticker="JHEQX", fund="JPMorgan Hedged Equity Fund (I)", er="0.57 adjusted / ~0.70 net (" + V + ", Morningstar figures differ)",
        er_url="https://www.morningstar.com/funds/xnas/jheqx/quote", proxy="BAL", proxy_ok="roughly (similar beta ~0.5-0.6)", note="Hussman HSGFX itself is now a small fund"),
    "Multi-asset / tactical allocation fund": dict(
        asset_class="multi-asset", ticker="PAAIX", fund="PIMCO All Asset Fund (Institutional)", er="0.125 own + ~0.74 acquired = ~0.87 adjusted (" + V + ", sources conflict)",
        er_url="https://www.morningstar.com/funds/xnas/paaix/quote", proxy="BAL", proxy_ok="roughly", note="Fund-of-funds; check prospectus fee table"),
    "Currency fund": dict(
        asset_class="currency", ticker="UUP", fund="Invesco DB US Dollar Index Bullish Fund", er="~0.77 (approx; K-1 commodity pool)",
        er_url="https://www.invesco.com/us/financial-products/etfs/product-detail?audienceType=Investor&ticker=UUP", proxy="CASH", proxy_ok="no", note="One CI holding only"),
    "Bitcoin (spot ETF)": dict(
        asset_class="crypto", ticker="IBIT", fund="iShares Bitcoin Trust ETF", er="0.25 (" + V + ")",
        er_url="https://www.blackrock.com/americas-offshore/en/products/333011/ishares-bitcoin-trust", proxy="none", proxy_ok="no",
        note="Needs a high-vol (~60%) asset with low correlation; cap via max_single_commodity_weight-style limit"),
    "Private equity / venture (UK VCT)": dict(
        asset_class="private equity", ticker="PSP (listed PE proxy)", fund="Invesco Global Listed Private Equity ETF", er="~1.4+ incl. acquired fees (approx)",
        er_url="https://www.invesco.com/us/financial-products/etfs/product-detail?audienceType=Investor&ticker=PSP", proxy="SML", proxy_ok="no",
        note="UK-only (FOS) case; low priority"),
    "Non-traded REIT": dict(
        asset_class="real estate (illiquid)", ticker="BREIT (non-traded, no ticker)", fund="Blackstone Real Estate Income Trust (Class I)",
        er="1.25 management fee + performance fee (approx)", er_url="https://www.breit.com/", proxy="REIT",
        proxy_ok="partly - same exposure, but no liquidity limits or appraisal smoothing", note="Use locked=True or a redemption limit"),
    "Reverse mortgage (HECM) - not an investment product": dict(
        asset_class="home equity / liability", ticker="n/a", fund="FHA HECM line of credit", er="n/a (MIP 2% upfront + 0.5%/yr)",
        er_url="https://www.hud.gov/program_offices/housing/sfh/hecm", proxy="none", proxy_ok="no", note="Out of scope for the product catalogue; listed for completeness"),
}


# Every row stays in products_needed.csv even once a holding is mapped (force_list), with its resolution.
for _v in PROPOSED.values():
    _v["force_list"] = True

RESOLUTION = {
    "Single stock / employer stock (concentrated position)": "added STK_GENERIC (generic unnamed single stock, CAPM on the mean of 31 large caps) in data/universe/benchmark_added.json, used by KW-001 and IG-002 (round 4); named stocks already exist (STK_AAPL, STK_MSFT, STK_JNJ, STK_XOM, STK_JPM). MM-014's trading account kept as EQ (about 90 funds and stocks, not one stock). Other listed cases have no runnable CI",
    "Single-premium immediate annuity (life income)": "existing SPIA / DIA. MM-028's SPIA is in payment (premium spent), so it stays in the DB pension input, not a holding; KIP-003 and MM-015 have no runnable CI",
    "Stable value / fixed (general-account) annuity": "existing SVF; MM-010 and SA-009 have no runnable CI, nothing changed",
    "Fixed deferred annuity (MYGA)": "existing MYGA5; SA-020 and SA-027 have no runnable CI, nothing changed",
    "Private equity / venture (UK VCT)": "recommendation only (no CI); existing LPE (listed private equity) is the nearest product; not added",
    "Reverse mortgage (HECM) - not an investment product": "not an investment product: not added",
    "Hedged / options-overlay equity": "recommendation only (no CI holding); not added, proxy kept (COVCALL / BAL exist, JHEQX not sourced)",
    "International (non-US) bonds": "existing INTLBD (hedged international bonds)",
    "Multi-asset / tactical allocation fund": "recommendation only (no CI holding); not added, proxy kept (BAL)",
    "Currency fund": "proxy kept: MM-005 does not say how large the currency fund is, so no amount can be moved to a currency product without inventing it",
    "Fixed indexed annuity": "resolved: MM-022 now uses existing FIA7",
    "Non-traded REIT": "resolved: added case-specific NTREIT_MM028 (5% yield, 40% loss on sale stated in the article); MM-028 now uses it",
    "Bitcoin (spot ETF)": "existing BTC; SA-017 has no runnable CI",
}
