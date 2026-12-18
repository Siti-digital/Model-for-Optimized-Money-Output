# MOMO (Model for Optimized Money Output): Investment Transition Engine

Inter IIT Tech Meet 15.0 · LPL Financial problem statement · team IIT_3089 · final submission (4 December 2026).

## Live demo: try the final engine

Use the Azure deployment to run the final engine:

- **Main link (Azure, runs the final engine):** https://172-198-75-128.sslip.io
- **Backup link (Render):** https://momo-ggbn.onrender.com (a free instance, so the first load can take a minute
  while it wakes up)

Both links open a page called **Wiggle Land**. Type the access code **`LPLFINANCIALWEALTHMANAGER`** on that page to get
into the engine. The code is checked on the server and stays valid in your browser for 30 days.

Engine version: git tag `engine-final` plus the fixes listed in `git log`.

## Submission contents

In the submission ZIP every file sits at the top level. In the repository the same files are in `submission/`.

| Deliverable | File |
| --- | --- |
| Plan and Solution Design (PDF, ≤5 pages) | `solution_design_plan.pdf` |
| Technical Report (PDF, ≤10 pages) | `technical_report.pdf` |
| Client Proposal (PDF, ≤5 pages) | `client_proposal.pdf` |
| Source code, configuration, dependencies | `source_code.zip` (this repository) |
| Dataset (CSV and XLSX, no login needed) | `dataset/`: `dataset.xlsx` (one sheet per file), `market_monthly.csv`, `fred_monthly.csv`, `bls_monthly.csv`, `bea.csv`, `fund_fees.csv`, `sec_ticker_map.csv`, `irs_mortality_2026.csv`, `personas.csv`, `proxy_mapping.csv`, `assumptions.json`, `manifest.json`; licences and gaps in `dataset/LICENSES_AND_NOTES.md` and `DATA_LICENSES.md` |
| Results (fixed schema across personas) | `results.csv`, `results.json` (schema below; also in `results/` in the repository) |
| README | this file |

LaTeX sources for the documents are in `deliverables/latex/` (`pdflatex <name>.tex`, run twice). The submitted PDFs were edited further by the team after the last LaTeX build, so the wording can differ.

### Results file schema

There is one row per persona × strategy × evaluation age (60, 70, 80, 90) × return model, with the same 29 columns
for every persona: `persona_id, persona_name, strategy_id, strategy_label, strategy_role, evaluation_age, model,
median_wealth_ci, median_wealth_pi, net_benefit_median, p10_wealth_pi, p90_wealth_pi, ce_spending_ci, ce_spending_pi,
ce_gain, ruin_ci, ruin_pi, model_vote, strategy_verdict, persona_verdict, switching_cost, breakeven_age,
hard_limits_pass, cma_mode, n_paths, seed, tax_year, units, snapshot_date`. Money is in whole dollars, after tax, in
today's (2026) dollars. `ruin_*` (the chance the money runs out before the horizon) and `ce_gain` are fractions, and
`ce_*` is risk-adjusted spending a year. Tax year 2026; market data snapshot 26 November 2026.

`results.json` holds the same rows. For each persona it also has the verdict, risk measures, validation checks
(convergence, year-one reconciliation, crisis replays), the full-period back-test, the action plan and the
alternatives considered. Its `backtest_windows` entry gives the 1, 3, 5 and 10-year windows to the latest month, the
month each plan got back level with today's after paying its switching cost, rolling start dates, and the funds that
used a stand-in. `meta` records the tax year, units, snapshot date and path counts.

Things to know when reading it:
- There are five personas (`data/personas/`, `data/persona.json`; also `dataset/personas.csv`). All are fictional, and
  each documents its own assumptions.
- The Texas retiree is already 62, so it has no age-60 rows. Its rows cover 70, 80 and 90.
- Reference 2.3 does not meet its target, and its verdict is `no_plan_meets_target`. No plan reaches an 85% chance of
  lasting to 90 at $60,000 a year, so the engine shows the best plan available and what would close the gap.
- Every figure uses 2,000 paired futures with a fixed seed, so runs are reproducible. The `normal` rows use exactly
  the main run's futures; the other seven return models each draw their own 2,000. Going from 2,000 to 4,000 paths
  moves median wealth by under 1% and the chance of lasting by under 1 point. The bad case (10th percentile) still
  moves by 2-6%, so treat it as approximate.
- `backtest_windows` (1, 3, 5 and 10 years, rolling, break-even month) covers only today's plan, the proposal and the
  recommendation, so it goes back as far as their funds allow (2014 or earlier). Every persona has a 10-year window
  except the Texas retiree: its recommended mix holds a managed-futures fund (DBMF) launched in 2019, so its windows
  start in June 2019. `backtest_full_period` compares every tested mix over their common window, which a fund
  launched in June 2020 cuts to 78 months for some personas.
- To rebuild: `python scripts/make_results.py` (results, sources and the dataset).

## How the engine works

Given a client, their current portfolio (CI) and a universe of products, the engine builds candidate plans (PIs),
simulates each one with taxes, drops the ones that break the client's limits and recommends a plan, with every number
behind it. The web app has one screen per step.

```
1 Risk profile       src/risk.py          questionnaire (willingness) + facts (ability) -> limits: volatility cap,
                                          stock band, commodity and single-asset caps, success target
2 Market view        src/cma.py           median of 11 firms' 2026-27 long-term capital market assumptions;
                                          J.P. Morgan 2027 correlations (data/cma.json); data/products.json maps
                                          each product to its fund, fees and tax class
3 Candidate mixes    src/frontier.py      resampled efficient frontier inside the risk band, house models,
                                          mean-CVaR, transition-aware mixes, glide paths
4 Plans              src/optimizer.py     each mix x Social Security ages x pension choice x Roth bracket
                                          x withdrawal order
5 Switching cost     src/transition/      tax on gains sold, surrender and exit charges, 1035 exchanges;
                                          switch, phase over 2-3 years, partly switch or keep each holding
6 Simulation         src/engine.py        2,000 paired futures, year by year: contributions, RMDs, withdrawals,
                     src/tax.py           2026 federal tax, IRMAA, ACA premiums; src/states.py for 50 states + DC
7 Evaluator          src/evaluator.py     hard limits, then the highest risk-adjusted spending (certainty
                                          equivalent); plans within simulation noise are tied and the one closest
                                          to the client's risk level wins; switch only if the gain beats today's
                                          plan by more than 2% after costs
8 Recommendation     src/pipeline_trace.py, src/recommendation.py, src/backtest/
                                          actions by year, back-test, crisis replays, suitability notes
```

Tax rules, limits and commodity caps come from the finance research team's playbooks ("US Pension Funds" and "Top 10
Traded Commodities", Nov 2026). Correlations come from J.P. Morgan's 2027 Long-Term Capital Market Assumptions (USD
matrix, as of 30 Sep 2026). Medicare IRMAA tiers come from CMS (2026). Every product in `data/products.json` names its
representative fund and the source of each number.

The datasets need no login: `data/cma.json`, `data/stress.json` and `data/market/` (Treasury, FRED, BLS and BEA
series downloaded once by `scripts/fetch_market_data.py`; see `data/market/README.md`). To refresh them, put API keys
in `.env` (template: `.env.example`) and run `python3 scripts/fetch_market_data.py`. `--check-cma` compares history
with the CMA file.

## Run locally

Backend (Python 3.12, the version the Docker image uses):

```bash
pip install -r requirements.txt
MOMO_GATE=off uvicorn api.server:app --reload --port 8765
```

`MOMO_GATE=off` skips the Wiggle Land access page on your own machine. Leave it out to keep the page.

Frontend (Node 20+), in another terminal:

```bash
cd web
npm install
npm run dev        # http://localhost:5173, proxies /api to :8765
```

CLI only (no UI): `python3 src/main.py` writes `results/results.json`. Add `--method grid --step 0.1` to run the
fixed-step grid instead of the frontier, for comparison.

## Deploy

The `Dockerfile` builds the frontend and serves it from the FastAPI app on `$PORT`. The app runs on an Azure VM
(Docker Compose behind Caddy for HTTPS) and on Render as a Docker web service.

The live copilot on Azure uses Amazon Bedrock (see [docs/bedrock.md](docs/bedrock.md)). To use a self-hosted Ollama
model instead, which needs a GPU that Render does not have, point the app at the GPU machine through an authenticated
gateway and a Cloudflare tunnel: set `OLLAMA_URL` and `OLLAMA_API_KEY` in the environment, as described in
[docs/remote_ollama.md](docs/remote_ollama.md).

The team's earlier engine (from `main` before this merge) is kept, and still runs, in [legacy/](legacy/README.md).
See also [AI_DISCLOSURE.md](AI_DISCLOSURE.md), [DATA_LICENSES.md](DATA_LICENSES.md) and the financial
[decision register](docs/decision_register.json).

## AI disclosure

Parts of the code, tests and documents (including the three PDFs) were written with an AI coding assistant (Claude
Code, Anthropic) and reviewed by the team; details are in [AI_DISCLOSURE.md](AI_DISCLOSURE.md). The engine's
recommendations come from deterministic code, and no AI model makes them. The optional copilot uses a self-hosted
language model by default, or Amazon Bedrock (see docs/bedrock.md). The live demo on Azure uses Amazon Bedrock in the
AWS Mumbai region. The copilot can only call the engine's tools, every number it writes is checked against the run,
and any change to client data or the catalogue needs the advisor's approval.
