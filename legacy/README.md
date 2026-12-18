# legacy/: the team's earlier engine (main before the pipeline-v2 merge)

When pipeline-v2 (the full 8-step engine) was merged into `main`, both lines had their own versions of the core
modules (`cma`, `models`, `engine`, `risk`, `mortality`, `pension`, `withdrawals`, `optimizer`, `pipeline_trace`,
`api/server.py`). The live app uses pipeline-v2's. This folder keeps `main`'s versions intact, with the modules
built on them and their tests, so nothing is lost and it still runs:

- `src/`: main's source tree, including the modules not yet ported to the new engine: risk metrics (VaR, CVaR,
  drawdown, Sharpe standard error, sustainable spending), scenario generators (bootstrap, GARCH, t-copula),
  the mean-CVaR MILP with Black-Litterman returns, personas, the switch/partial/retain decision rule, provenance
  and validation;
- `api/server.py`: main's API (incl. `POST /api/backtest` and `GET /api/data/sources`);
- `tests/`: main's tests, run against `legacy/src`;
- `web/`: main's VerdictCard, Backtest and Sources screens;
- `data`, `dataset`, `results`: links to the shared top-level folders.

Run its tests from this folder (needs `requirements-legacy.txt`, e.g. `arch` for GARCH):

```
cd legacy && python -m pytest -q tests
```

The data pipeline that works with both engines (`src/datasources`, `src/snapshots.py`, `src/funds.py`, the fetch
scripts and their tests) stays at the top level.

## Ported to the new engine

| Earlier module | Now | Changes |
|---|---|---|
| `src/risk.py` (metrics) | `src/risk_metrics.py` | simulated Sharpe pooled over paths and years |
| `src/scenarios.py` | `src/scenario_models.py` (persona.return_distribution) | volatility matched as well as the mean; 20-year history window; funds without history drawn from forecast correlations; one-year chunks |
| `src/optimizer_cvar.py` | `src/optimizer_cvar.py` (step 3 candidates "cvar") | house policy inside the MILP; client equity range; locked holdings |
| `src/personas.py`, `data/personas/` | `src/personas.py` (converts the earlier format), `/api/personas` | proposals placed per account as written |
| `src/withdrawals.py` rules | `src/withdrawals.py` spending rules | four_percent, variable_percentage, rmd_based |
| `risk.gamma_for` | `src/risk.crra_for` | by the five profile levels |
| `src/validation.py` | `src/validation.py` | crisis replays on the new history; model vote; sensitivity tornado |
| provenance, `/api/data/sources`, Sources screen | `src/provenance.py`, Validation & sources screen | forecast firms, price histories, decision register |
| `scripts/make_results.py`, `scripts/run_validation.py` | same paths | on the full engine |
| `decision.py`, `backtest.py`, `socialsecurity.py`, `analysis.py` | superseded by the step 5 ledger, `src/backtest/`, `src/social_security.py`, `src/pipeline_trace.py` | |
