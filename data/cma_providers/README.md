# Other firms' capital market assumptions

Cross-check of the J.P. Morgan 2027 LTCMA (`../cma.json`) against other firms' published expected returns, for the robustness claim that the verdict holds under several sets of assumptions. Retrieved 2026-11-30. Numbers are copied from each firm's own document (see the per-provider JSON for index proxies, ranges, volatility and notes); nothing is estimated.

## Nominal 10-year-style compound returns (USD)

| Asset class | J.P. Morgan | BlackRock | Schwab | Vanguard | Northern Trust | Invesco | Capital Group | PGIM | Goldman Sachs | **Median** | n |
|---|---|---|---|---|---|---|---|---|---|---|---|
| U.S. large cap | 7.5% | 9.8% | 5.9% | 5.8% | 7.6% | 5.5% | 6.1% | 6.0% | - | **6.0%** | 8 |
| EAFE | 7.7% | 8.5% | 7.0% | 6.3% | - | - | 5.7% | - | - | **7.0%** | 5 |
| EM equity | 7.1% | 10.2% | 6.8% | 4.7% | 7.8% | 7.1% | 6.5% | 7.0% | - | **7.1%** | 8 |
| U.S. aggregate | 5.6% | 5.7% | 4.8% | 5.6% | 5.9% | 5.2% | 4.5% | 5.9% | - | **5.6%** | 8 |
| U.S. high yield | 6.6% | 7.2% | - | 5.9% | 7.1% | 5.9% | 5.9% | 6.4% | - | **6.4%** | 7 |
| Cash | 3.2% | 4.3% | 3.3% | - | 4.3% | - | 3.2% | - | - | **3.3%** | 5 |
| Commodities | 4.8% | - | - | - | - | 6.5% | - | - | - | **5.7%** | 2 |
| Gold | 5.5% | - | - | - | - | - | - | - | - | **5.5%** | 1 |

Median includes J.P. Morgan and every nominal provider that covers the class. `-` means the provider does not publish a matching class. Proxies (full detail in each JSON `note`): Vanguard "U.S. equities" is the broad U.S. market and EAFE is developed ex-U.S., both stored as range midpoints; BlackRock EAFE is MSCI World ex-US (includes Canada); Northern Trust and Capital Group U.S. equity is MSCI USA; Capital Group EAFE is MSCI World ex-USA; BlackRock figures are its 10-year column (its headline 5-year numbers are in each row's `compound_5y`) and look high relative to peers, and its workbook does not say geometric vs arithmetic.

## Real-return forecasts (not in the median)

| Asset class | AQR (real, 5-10y, as of 2025-12-31) | GMO (real, 7y, as of 2026-10-31, "Normal" rates) | J.P. Morgan nominal minus its 2.4% inflation (for scale only) |
|---|---|---|---|
| U.S. large cap | 3.9% | -6.8% | 5.1% (approx.) |
| EAFE | 4.9% | -1.2% | 5.3% (approx.) |
| EM equity | 5.1% | 1.9% | 4.7% (approx.) |
| U.S. aggregate | 2.5% | 3.0% | 3.2% (approx.) |
| U.S. high yield | 2.7% | - | 4.2% (approx.) |
| Cash | 1.3% | 1.7% | 0.8% (approx.) |
| Commodities | 4.3% | - | 2.4% (approx.) |
| Gold | - | - | 3.1% (approx.) |

AQR and GMO publish only real forecasts, so they are marked `"real_or_nominal": "real"` and kept out of the nominal median. AQR's U.S. 10-year inflation forecast is 2.4%; GMO does not state one. The last column is a simple subtraction of J.P. Morgan's inflation assumption, not a published figure.

## Sources

| Provider | File | Document | As of | Published | Horizon | Return basis | Classes mapped (of 22) | Link |
|---|---|---|---|---|---|---|---|---|
| J.P. Morgan | `../cma.json` | J.P. Morgan Asset Management, 2027 Long-Term Capital Market Assumptions | 2026-09-30 | 2026 | 10-15 years | compound + arithmetic | 59 | [report](https://am.jpmorgan.com/content/dam/jpm-am-aem/global/en/insights/portfolio-insights/ltcma/noindex/ltcma-2027-report.pdf) |
| BlackRock Investment Institute | `blackrock.json` | BlackRock Capital Market Assumptions workbook (asset class return, uncertainty, volatility and correlation expectations), USD sheet 'Starting point' | 2026-09-30 | 2026-11 (November 2026) | 10 years used here (workbook publishes 5, 7, 10, 15, 20, 25, 30; BlackRock's headline is the 5-year) | compound, nominal | 14 | [link](https://www.blackrock.com/institutions/en-global/institutional-insights/thought-leadership/capital-market-assumptions) |
| Charles Schwab (Schwab Center for Financial Research) | `schwab.json` | Schwab's 2026 Long-Term Capital Market Expectations | 2025-10-31 | 2025-12 / 2026-01 (2026 edition; exact day not shown on page) | 10 years (2026-2035) | compound, nominal | 8 | [link](https://www.schwab.com/learn/story/schwabs-long-term-capital-market-expectations) |
| Vanguard | `vanguard.json` | Vanguard Capital Markets Model forecasts ('Setting realistic expectations') | 2026-09-30 | 2026-10-21 | 10 years | compound, nominal | 6 | [link](https://corporate.vanguard.com/content/corporatesite/us/en/corp/vemo/vemo-return-forecasts.html) |
| Northern Trust Asset Management | `northern_trust.json` | Capital Market Assumptions: 2027 Edition (detailed forecasts + returns and correlations matrix) | 2026-09-30 | 2026-11 (released November 2026) | 10 years | both, nominal | 9 | [link](https://pages.e.northerntrust.com/am-cma-10-year-outlook.html) |
| Invesco (Invesco Solutions and Custom Strategies) | `invesco.json` | Capital Market Assumptions, USD, Q3 Update (Figure 6: 10-year asset class expected returns, risk) | 2026-06-30 | 2026-10-12 | 10 years | both, nominal | 15 | [link](https://www.invesco.com/no/en/insights/capital-markets-assumptions.html) |
| Capital Group | `capital_group.json` | 2026 Capital Market Assumptions (2026-CMA-data-report spreadsheet) | 2025-12-31 | 2026 (January 2026 edition; valuations as of 2025-09-30) | 20 years | compound, nominal | 14 | [link](https://www.capitalgroup.com/institutional/insights/capital-market-assumptions.html) |
| PGIM | `pgim.json` | 10-Year Strategic Forecast: Capital Market Assumptions, November 2026 | 2026-09-30 | 2026-11 (November 2026) | 10 years | compound, nominal | 5 | [link](https://www.pgim.com/us/en/individual/insights/market-portfolio/outlooks/capital-market-assumptions) |
| Goldman Sachs Research (Global Investment Research) | `goldman_sachs.json` | Global Stocks Are Forecast to Return 7.7% Annually in Coming Decade (long-term equity forecast, Peter Oppenheimer) | 2025-11-21 | 2025-11-21 | 10 years | compound, nominal | 1 | [link](https://www.goldmansachs.com/insights/articles/global-stocks-are-forecast-to-return-7-point-7-percent-annually-in-coming-decade) |
| AQR Capital Management (Portfolio Solutions Group) | `aqr.json` | 2026 Capital Market Assumptions for Major Asset Classes (Alternative Thinking, 2026 Issue 1) | 2025-12-31 | 2026-01-14 | 5 to 10 years | compound, real | 11 | [link](https://www.aqr.com/insights/research/alternative-thinking/2026-capital-market-assumptions-for-major-asset-classes) |
| GMO | `gmo.json` | 7-Year Asset Class Real Return Forecasts, as of October 31, 2026 | 2026-10-31 | 2026-11 (monthly chart) | 7 years | compound, real | 7 | [link](https://www.gmo.com/globalassets/articles/gmo-7-year-asset-class-forecast/2026/gmo-7-year-asset-class-forecastoct26.pdf) |

## Not sourced

- **Research Affiliates (Asset Allocation Interactive):** the interactive tool and site pages returned HTTP 403 or a landing page to automated fetches; no published table could be retrieved. Real-return forecasts, would have been marked real.
- **Neuberger Berman (2026 CMA):** the page returned HTTP 429 (rate limited) on repeated tries.
- **Morgan Stanley, PIMCO, Horizon Actuarial survey:** no retrievable table with current asset-class numbers (PIMCO only 2024 CMA table surfaced; Horizon survey not found). Not recorded.
- **Goldman Sachs:** only a global equity headline (7.7%, Nov 2025) was retrievable; regional and bond forecasts were not.
- **PGIM:** only six figures on the page text; its full data download was not retrievable.
- Vanguard's interactive table (cash, TIPS, REITs, volatility), Schwab volatility and Invesco/Capital Group gold/cash gaps are noted in the respective JSON `notes`.
