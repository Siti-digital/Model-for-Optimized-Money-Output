# Product universe

One JSON file per group of products. The loader (`src/cma.py`) reads every `*.json` file in this folder,
fills each product's expected return, volatility and correlations from its `assumptions` block, and
checks that ids are unique across all files.

## File shape

```json
{
  "_note": "What this file covers and where the numbers come from.",
  "group": "Sector & factor equity",
  "products": [ { ...product... } ]
}
```

## Product fields

| field | required | meaning |
|---|---|---|
| `id` | yes | short UPPERCASE, unique across ALL files in this folder |
| `name` | yes | plain-English name |
| `category` | yes | one of: Cash, US equity, International equity, Sector & factor equity, Real estate, Core bonds, Credit, International bonds, Municipal bonds, Balanced, Gold & commodities, Alternatives, Digital assets, Annuities & insurance, Bank & government savings, Legacy & concentrated |
| `vehicle` | yes | ETF, Mutual fund, Closed-end fund, Variable annuity, Fixed annuity, Fixed indexed annuity, Income annuity, Commodity pool, Bank deposit, Savings bond, Individual stock, Stable value, Collective trust |
| `representative_fund` | yes | ticker + full name of a real product (or "Generic <type>" when no single ticker makes sense, e.g. a CD) |
| `asset_class` | yes | equity, bond, balanced, gold or commodity (the engine's risk buckets; cash, CDs and fixed annuities are "bond") |
| `tax_class` | yes | equity, bond, muni, reit, collectible, sec1256, ordinary_fund, annuity |
| `expense_ratio` | yes | yearly fee as a decimal (0.0003 = 0.03%). Say net or gross in `source`. Annuities: total yearly charges (M&E + admin + fund + rider) |
| `exit_charge` | yes | one-time charge on selling, as a decimal (ETFs 0; annuities = this year's surrender charge) |
| `front_load` | no | sales charge on money put in (load mutual funds) |
| `dividend_yield` | no | equity: qualified dividend yield; reit: ordinary dividend yield (decimal) |
| `open_to_new_money` | yes | false for products a client can only keep or sell (legacy share classes, closed annuities) |
| `single_commodity` | yes | true for single-commodity funds (counts toward the single-commodity cap) |
| `surrender_schedule` | no | annuities: list of yearly surrender charges, e.g. [0.07, 0.06, 0.05, 0.04, 0.03, 0.02, 0.01, 0] |
| `guarantee` | no | object for contractual products, e.g. {"rate": 0.052, "years": 5} (MYGA/CD) or {"cap": 0.10, "participation": 1.0, "floor": 0.0, "index": "S&P 500"} (indexed annuity) or {"payout_rate": 0.071, "age": 65, "sex": "male"} (income annuity) |
| `source` | yes | every URL used, and "Retrieved YYYY-MM-DD" |
| `assumptions` | yes | how expected return / volatility / correlations are set (see below) |
| `expected_return`, `volatility` | yes | the values the assumptions block produces (arithmetic yearly return, yearly volatility), so the file is readable on its own |

## `assumptions` methods (pick exactly one per product)

1. J.P. Morgan class (preferred when one fits) - an asset class key from `data/cma.json`:
   `{"method": "jpm", "class": "us_large_cap"}`
   or a blend: `{"method": "jpm", "blend": {"ac_world": 0.6, "us_aggregate": 0.4}}`

2. Another firm's published capital market assumptions:
   `{"method": "provider", "provider": "Vanguard", "document": "...", "url": "...", "as_of": "2026-09-30",
     "horizon": "10 years", "compound": 0.045, "arithmetic": null, "volatility": 0.16,
     "correlation_proxy": "eafe"}`
   `correlation_proxy` is the J.P. Morgan class whose correlations this product borrows; optional
   `correlation_with_proxy` (default 1) scales them, e.g. bitcoin vs U.S. large cap 0.33. If the provider gives
   only a compound return, leave `arithmetic` null: the loader converts it (arithmetic ~= compound + vol^2/2).

3. Contractual (CDs, MYGAs, fixed annuities, I bonds, stable value):
   `{"method": "contractual", "rate": 0.045, "volatility": 0.0, "correlation_proxy": "us_cash", "note": "..."}`

4. CAPM from price history (when no published assumption exists):
   `{"method": "capm", "proxy_ticker": "XLK", "history_file": "data/market/etf/XLK.csv",
     "window": "2016-11 to 2026-10, monthly", "beta": 1.18, "volatility": 0.21, "corr_us_large_cap": 0.92}`
   The loader sets expected return = J.P. Morgan cash + beta x (J.P. Morgan U.S. large cap - cash), and
   correlations through U.S. large cap (single-index model). Compute beta, volatility (annualised from monthly
   total returns) and the correlation against a U.S. large-cap proxy (IVV or SPY) over the same window. Save the
   monthly price history you used as CSV (date,adj_close) under `data/market/etf/<TICKER>.csv`.

Never invent a number. If something cannot be sourced, say so in `source` and leave the product out rather than guess.
