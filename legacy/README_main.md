# momo — Investment Transition Engine

Inter IIT Tech Meet 15.0 · LPL Financial problem statement.

Given a client persona, their current portfolio (CI) and a universe of products, the engine generates candidate
plans (PIs), simulates each one, filters them on the client's hard limits and recommends the best plan with a
transparent explanation. On top of that, an opt-in **analysis** mode scores the current plan, the top candidates,
a mean-CVaR optimiser's plan and the client's own proposal under seven scenario models, back-tests them on real
history, and returns a **switch / partial / retain** verdict with the conditions that would flip it. The web UI
visualises every step.

```
Inputs (persona + CI by account + products)
  → Capital market assumptions  src/cma.py        legacy (products.json) | simple (history to 2017) | advanced (forward-looking)
  → Optimizer      src/optimizer.py               stage A: allocation grid; stage B: SS age, DB lump sum, Roth conversions
                   src/optimizer_cvar.py          Markowitz, Black-Litterman, mean-CVaR MILP with switching costs (HiGHS)
  → Scenarios      src/scenarios.py               normal, block bootstrap, GARCH, Heston, regime HMM, Merton jumps, t-copula
  → Finance engine src/engine.py                  switching cost + taxed Monte Carlo to horizon (accounts, RMDs, SS, IRMAA)
                   src/tax.py, src/states.py      2026 federal rules; 50-state treatment
                   src/withdrawals.py             4% rule, guardrails, variable percentage, RMD-based; CMS IRMAA
  → Evaluator      src/evaluator.py               hard limits (risk, success, commodity caps), warnings, ranking
  → Risk           src/risk.py                    VaR (3 ways), CVaR, drawdown, Sharpe ± SE, ruin, CE spending, ...
  → Decision       src/decision.py                cross-model net benefit, 80% rule, 2% CE hurdle, per-account, flips
  → Back-test      src/backtest.py                CI vs firm mean-variance vs PI on 1/3/5/10-year history, net of costs
  → Products       src/funds.py                   share-class TCO, CDSC, tax drag, tracking, lot-level switching, break-even
                   src/mortality.py, pension.py, socialsecurity.py   IRS 2026 mortality, 417(e) lump sums, PIA, claim age
```

## Setup

Python 3.11+ (the Docker image uses 3.11; development used 3.12) and Node 20+.

```bash
pip install -r requirements-refresh.txt   # runtime + data refresh + tests
# or only what the server needs:
pip install -r requirements.txt
```

### Environment variables (`.env`, only for refreshing data)

The server and engine never call an external API and need no keys. Only `scripts/refresh_data.py` reads `.env`:

| Variable | Used for |
| --- | --- |
| `FRED_API_KEY` | FRED series (Treasury curve, TIPS, breakevens, credit spreads, CPI, VIX, Nasdaq) |
| `BLS_API_KEY` | BLS CPI-U and rent of primary residence (optional, raises limits) |
| `BEA_API_KEY` | BEA real GDP per capita and PCE price index |
| `SEC_USER_AGENT` | SEC EDGAR fair-access contact string (name + email) |

Copy `.env.example` to `.env`. Keys are stripped from every stored URL; `python scripts/check_secrets.py` fails if
any key value appears in a tracked file.

## Data: snapshots, not live calls

```bash
python scripts/refresh_data.py             # fetch FRED/BLS/BEA/SEC/Yahoo into data/raw/ (gitignored), gate Yahoo,
                                           # write data/snapshots/*.csv + manifest.json + yahoo_gate_report.json
python scripts/refresh_data.py --offline   # rebuild the snapshots from data/raw/ only (no network, no keys)
python scripts/fetch_official.py           # pin IRS / CMS / SSA files by URL + sha256 (data/official/sources.json)
python scripts/fetch_official.py --verify  # re-hash local copies against the pins
python scripts/build_official.py           # parse them into data/official/values.json and the IRS mortality table
python scripts/validate_yahoo.py           # rerun the Yahoo reliability gate on its own
```

Tiers: **T1** official APIs (FRED, BLS, BEA, SEC), **T1b** pinned official files (IRS, CMS; SSA refuses automated
access, so its three values are marked unverified), **T2** Yahoo price/total-return history only, and only if it
passes the gate in `scripts/validate_yahoo.py`, **T3** academic series (off unless `ENABLE_ACADEMIC=1`). Every number
the engine consumes is a row in `data/snapshots/manifest.json` or an `is_synthetic` entry in `data/assumptions.json`;
both are attached to every analysis result. See `DATA_LICENSES.md`.

## Run

```bash
uvicorn api.server:app --port 8765         # API (+ the built frontend from web/dist if present)
cd web && npm install && npm run dev       # UI at http://localhost:5173, proxies /api to :8765
```

CLI:

```bash
python src/main.py --paths 2000                                  # default run (matches tests/golden/baseline.json)
python src/main.py --cma-mode advanced --scenario heston         # forward-looking returns, Heston paths
python scripts/make_results.py --paths 2000                      # all personas: results/, dataset/
```

Main options (all opt-in; the defaults reproduce the original engine to 1e-9):

| Option | Values | Effect |
| --- | --- | --- |
| `cma_mode` | `legacy` (default), `simple`, `advanced` | where expected returns, volatilities and correlations come from |
| `scenario_model` | `normal` (default), `bootstrap`, `garch`, `heston`, `regime`, `merton`, `t_copula` | path generator |
| `analysis` | `false` (default) / `true` | adds MILP candidate, cross-model verdict, back-test, risk and provenance |
| persona `options.withdrawal_rule` | `fixed`, `four_percent`, `guardrails`, `variable_percentage`, `rmd_based` | decumulation rule |
| persona `options.model_irmaa` | `true` / `false` | Medicare IRMAA (CMS 2026 tiers, MAGI two years earlier) |
| persona `options.proposed_pi` | per-account mixes + policy | the client's / advisor's proposal, scored like every other plan |
| persona `options.advisory_fee_ci/pi` | fraction a year | advisory-program fees |

API: `GET /api/defaults` (also lists the saved personas), `POST /api/run` (`persona` + `products`, or `persona_id`;
`analysis: true` for the verdict), `POST /api/backtest`, `GET /api/data/sources`, `GET /api/health`.

## Personas

`data/persona.json` (default) and `data/personas/*.json`:

| id | Who | Proposal |
| --- | --- | --- |
| `reference_2_3` | Problem statement 2.3: $700k across a S&P fund, fixed annuity, IRA, real estate, alternatives; 50, CA | Nasdaq fund 1%, Fidelity annuity 3.25%, IRA to Roth |
| `retiree_62_tx_no_change` | Single, 62, Texas, conservative | none (tests that "retain" is real) |
| `professional_40_ny_advisory` | Married, 40, New York, aggressive | taxable account into a 1% advisory model |
| `preretiree_55_fl_annuity` | Single, 55, Florida, moderate | surrender a variable annuity inside the IRA |

## Tests

```bash
pytest -q
```

Includes the golden-baseline test (default settings must match `tests/golden/baseline.json` to 1e-9), offline data
tests on `tests/fixtures/raw/` (real public-domain responses; licensed index prices replaced by synthetic series),
and tests for every new module.

## Deliverables

| Path | What |
| --- | --- |
| `results/results.csv`, `results/results.json` | fixed schema: persona × strategy × age × scenario model (+ per-persona verdicts, back-tests, risk) |
| `results/sources.csv` | every data series, official file and assumption behind the results |
| `dataset/` | the snapshots as `.csv` and `dataset.xlsx`, downloadable without authentication |
| `docs/DECISIONS.md`, `docs/OPEN_QUESTIONS.md` | design decisions; conflicts between the docs and official sources |
| `DATA_LICENSES.md`, `AI_DISCLOSURE.md` | data licences; AI-assisted work |

## Deploy

`Dockerfile` builds the frontend and serves it from the FastAPI app on `$PORT` (Render, Docker web service). The
image installs only `requirements.txt` and copies `data/` without `data/raw/` or the official downloads. A default
run needs about 100 MB; an analysis run of a 7-product persona peaks near 250 MB in Python, so use 1,000-2,000 paths
on small instances.

## AI disclosure

Parts of this code were written with AI assistance (Claude Code) and reviewed by the team. See `AI_DISCLOSURE.md`.
