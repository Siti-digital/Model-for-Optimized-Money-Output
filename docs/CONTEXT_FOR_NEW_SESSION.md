# MOMO (Model for Optimized Money Output): context for a new Claude session (handover, 4 December 2026)

Paste or attach this file at the start of a new session. It records what has been done, how the project works, the
decisions taken and what is left. The working repository is **github.com/Siti-digital/Model-for-Optimized-Money-Output**, branch `main`.

## 1. The project in one paragraph

Inter IIT Tech Meet 15.0, LPL Financial problem statement "Advisor Investment Transition Solution". The engine
(`momo`) takes a client's Current Investment (CI), builds candidate Proposed Investments (PI), simulates each one
year by year with 2026 US federal and state tax, prices the cost of switching, rejects plans that break the client's
limits, ranks the rest by risk-adjusted spending, and recommends switch / phase / part-switch / keep, with ages
60/70/80/90 compared and a historical back-test. Final submission was due **4 December 2026 (EOD)** as one ZIP with
eight deliverables. Brief: `docs/LPL_FINANCIAL.pdf`; submission rules: the organisers' "LPL Endterm Submission
Guidelines" PDF (eight deliverables: solution design PDF <=5 pp, technical report PDF <=10 pp, source code ZIP,
dataset CSV/XLSX, README.md, results CSV/JSON with a fixed schema, client proposal PDF <=5 pp, presentation <=12
slides incl. a 5-minute demo).

## 2. How to work with the owner

- The owner is a computer-science student with no finance background. Explain in plain language; act as their
  finance team and make finance calls, with reasons.
- Commit and push only when asked (pushing validated work to `worker` has been the standing practice).
  Never commit `.env`, keys or the database.
- Do not change the eight engine steps without asking. Check pages with the copilot open and closed.
- Be honest about weak results; the documents state limitations openly.
- Repositories: `origin` = `Siti-digital/Model-for-Optimized-Money-Output` (default upstream and push target). Older `Momo-worker/momo` and `jilsnshah/momo` are retired.

## 3. Architecture

- Engine: Python 3.12 in `src/` (about 65 modules). Pipeline `src/pipeline_trace.py` (8 steps):
  1 risk profile (`risk.py`), 2 market view = median of 11 firms' capital market assumptions (`cma.py`, single-firm
  classes anchored to the consensus), 3 mixes (resampled frontier, house models, mean-CVaR, transition-aware, glide),
  4 plans = mix x Social Security ages x pension x Roth bracket x withdrawal order (`optimizer.py`), 5 switching cost
  (`transition/ledger.py`: switch, phase, partial, retain, 1035 exchange; joint phasing over 2-3 years),
  6 Monte Carlo 2,000 antithetic paths with tax every year (`engine.py`, `tax.py`, `states.py`), 7 evaluator
  (`evaluator.py`: hard limits, certainty-equivalent spending, paired-bootstrap ties, 2% hurdle),
  8 recommendation (`recommendation.py`, `backtest/`, `validation.py`).
- API: FastAPI `api/server.py` (port 8765 locally; `MOMO_GATE=off` disables the access-code gate).
- Web: React + TypeScript + Vite in `web/`.
- Storage: Neon Postgres (`DATABASE_URL` in `~/.config/momo/database.env` locally); benchmark tables
  `benchmark_sources/cases/runs/comparison`, loader `scripts/load_benchmark.py`.
- Copilot: LangChain agent, self-hosted Ollama by default, Amazon Bedrock optional (`AI_PROVIDER=openai`,
  `docs/bedrock.md`, added by a teammate's PR #3).
- Deploy: Render (`https://momo-ggbn.onrender.com`, deploys from `worker`) and an Azure VM
  (`https://172-198-75-128.sslip.io`, `azureuser@172.198.75.128`, Docker Compose in `~/momo`). The Azure VM still
  runs an older build (see open items).
- Env switches: `MOMO_CI_DRIFT=1`, `MOMO_CMA_ANCHOR=1`, `MOMO_ANNUITY` (1 = offered when the client asks,
  `all` = every eligible client, 0 = off), `MOMO_STABLE_SHOCKS=1`, `MOMO_TIE_BREAK` (risk_fit default, mid_band
  option), `MOMO_CE_FORM` (pooled default, time_separable option).

## 4. What was done (chronological highlights)

1. Benchmark against published advice: four rounds, 89 runnable published cases (planner case studies, firm
   samples) plus a 16-case study with an advisor survey. Ground-truth comparison: `evaluation/ground_truth/compare.py
   runs_v12 [mid]`. Final engine: stock share 11.5 pts from planners on average (median 10.0, 20 of 39 within 10);
   10.6 on complete-fact cases vs 13.1 partial; planners hold ~5 pts more stock; Social Security age 2.2 years off;
   survey |z| 0.24; 12 distinct portfolios for 16 clients; back-test return per unit of risk 0.67 vs 0.78 for 60/40.
2. Four decisions (all in the engine):
   - Products: real published products added (`data/universe/benchmark_added.json`, 8 products); paired test showed
     they were not the cause of the gap but catch hidden costs.
   - Gap A (least stock among tied plans): "mid_band" tie rule kept as an option only (changed 3 of 89 picks).
   - Gap B (couples' claiming ages): advisor's choice, `Persona.ss_couple_strategy` (optimise / same_age /
     higher_earner_delays) with a dropdown in the Inputs screen; default optimise.
   - Annuity: lifetime income annuity (`src/annuity.py`, IRS 2026 mortality, SPIA quote) is opt-in via
     `Persona.consider_annuity` and an Inputs toggle "Consider an income annuity" (default off).
   - Also: stable per-product random streams so adding catalogue products never moves other results.
3. Engine locked: tag `engine-final` (commit 4f78113). Later fixes, all tested and pushed:
   - Back-test failed for 4 added funds with no price history: histories fetched (`data/market/history/`), plus a
     test that every buyable product has history.
   - Action plan said "keep REIT" when the chosen phased schedule sells it; 401(k) advice shown to clients without
     a 401(k): fixed in `recommendation.py`.
   - Roth conversion text differed between Summary and Action plan: one shared `roth_conversion_text()` (rule, caps
     for ACA cliff before 65 and IRMAA from 63, years the typical future converts and why it stops). All 2026 Roth
     constants checked against IRS/CMS figures.
   - Top bar: status chip no longer wraps; Run button no longer clipped.
4. Submission documents (LaTeX, `deliverables/latex/`, shared style `momo.sty`, charts in `figures/`):
   solution design (4 pp), technical report (6 pp), client proposal (5 pp), presentation (12 slides, Beamer).
   Screenshots of the running app were taken with Playwright (local server on port 8790, `MOMO_GATE=off`).
5. Client proposal fully reworked after a reviewer's critique, every number re-derived from the engine for the
   section 2.3 client (fictional "Raj and Maya Patel", advisor "Alex Morgan"): phased plan everywhere; 1035 exchange
   into a 5-year MYGA at 6.10% (overall mix about 50% stocks / 36% bonds / 14% guaranteed annuity); 76% chance of
   lasting to 90 vs 58% today; cost $29,327; ahead of today's plan from 55; spending menu ($55k 87%, $51.5k 92%,
   retire 62 88% / 63 91%, save $15k 88%, guardrails 95%); advisory-fee sensitivity (0.25% 72%, 0.5% 68%, 1% 59%;
   today's plan with 1% 40%); chance to 95 71% vs 52%; crisis replays; 5% inflation 29% vs 13%; target holdings
   table; Social Security 69 vs 70 tie; honest back-test (recommended mix trails today's over 10 and 12 years,
   mostly Bitcoin and REITs; p = 0.37).
6. Reviewer's 16-point data check, all verified, approved fixes done (this session's last work):
   - `results.csv`: 29 columns (`age` renamed `evaluation_age`; added `tax_year`, `units`, `snapshot_date`), whole
     dollars, no scientific notation, `net_benefit_median` = pi - ci exactly.
   - `results.json`: `meta` block (tax year, units, snapshot date, path counts, notes) and per persona
     `backtest_windows` (1/3/5/10-year windows with `break_even_month`, rolling windows, funds on stand-ins).
   - Convergence wording split by measure (median within 0.5%, bad-case change reported); UI badge updated.
   - Year-one reconciliation now also checks employer match (engine now records `match_by_age`) and fund fees
     (measured against a zero-fee run): all five personas pass.
   - Dataset: IRS mortality in `manifest.json`; new `personas.csv` and `proxy_mapping.csv` (also sheets in
     `dataset.xlsx`); `LICENSES_AND_NOTES.md` (Yahoo-derived returns, five third-party FRED series, known gaps).
   - `data/assumptions.json`: full risk-aversion rule (level 5/4/3/2.5/2, tolerance 5/3/2, volatility band),
     inflation model, simulation paths, mortality table, advisory-fee note.
   - README: file list, schema, Texas persona has no age-60 rows, reference 2.3 does not meet its target, path
     counts, back-test windows differ by persona, AI disclosure.
   - Technical report: simulation precision, crisis replays on asset-class histories, reconciliation, risk-aversion
     rule.

## 5. Where the deliverables are

- `submission/` (committed, force-added because `*.pdf` is gitignored): the four PDFs, `README.md`, `results.csv`,
  `results.json`, `dataset/` (14 files), `source_code.zip`, and `MID_LPLFINANCIAL_3089.zip` (all of them).
- Rebuild: `python scripts/make_results.py` (results + dataset, ~15 min); compile each `.tex` twice with `pdflatex`
  (TeX at `/Library/TeX/texbin`; extra packages installed with `tlmgr --usermode`); `bash scripts/build_submission.sh`
  (secret-scanned source zip in `dist/`), then copy into `submission/` and zip.
- GitHub: https://github.com/Siti-digital/Model-for-Optimized-Money-Output/tree/main/submission

## 6. Open items as of the earlier handover (superseded by sections 8-10 below)

1. **Azure VM deploy: DONE (4 Dec 2026, evening).** The deploy key `~/.ssh/momo_azure` on the owner's Mac is authorised
   on the VM. Deployed commit is in `~/momo/DEPLOYED_COMMIT`. To redeploy: `git archive --prefix=momo/ main | ssh -i
   ~/.ssh/momo_azure azureuser@172.198.75.128 "sudo tar xf - --no-same-owner -C /home/azureuser && sudo chown -R
   azureuser:azureuser /home/azureuser/momo"`, then on the VM `cd momo && docker compose up -d --build`. The VM keeps its
   own `.env`, `Caddyfile` and `docker-compose.yml`. The live copilot uses Amazon Bedrock (`AI_PROVIDER=openai`, AWS
   ap-south-1).
2. **Access code** for the app gate: not stored in the repo (only its SHA-256 in `api/gate.py`); the owner must add
   it to the submission notes or README so judges can enter.
3. **Bedrock**: the live Azure site's copilot DOES use Amazon Bedrock (AWS ap-south-1). The documents still say
   "self-hosted by default, Bedrock optional"; add a line that the live demo uses Bedrock.
4. **Engine data bug (not fixed, disclosed in the client proposal)**: for the section 2.3 persona the brief's
   Nasdaq-100 fund (1.00% fee in `data/products_reference.json`) is overridden by the catalogue's `NDX` (0.18%),
   because `personas.load()` skips product ids already in the universe. Fix in `src/personas.py` (let the persona's
   products file win for its own ids), then re-run results and update the proposal-shown figures in the documents.
5. Not done by choice: 10,000-path re-runs (stated as a limitation); one common back-test window across personas.
6. Optional: risk-aware yardstick (`MOMO_CE_FORM=time_separable`) as default; wage growth; per-plan back-test
   windows. Listed as next steps in the technical report.
7. Status page (claude.ai artifact Fw2p2yLRLinamNcNWWu9gc) belonged to the previous account; recreate if needed.

## 7. Repository state at the earlier handover (see section 11 for the latest)

All work above is committed on `main` of Momo-worker/momo except the final commit of the reviewer fixes, which is
being made at the time of writing (results, dataset, validation, README, technical report, submission zip). Check
with `git log --oneline -5` and `git status`.


## 8. Final review round (4 Dec 2026, late evening): bugs FIXED and verified

All committed and pushed to Momo-worker/momo `main` (latest `034edaf`), deployed to Azure, and checked by
`python scripts/verify_fixes.py --live` (27 of 27 checks pass). Full test suite: 224 passed, 2 skipped.

| # | Problem | Fix (where) |
|---|---|---|
| 1 | Access-code gate weak: the code itself in the cookie, no limit on guesses, the real code in `tests/test_gate.py` | Cookie = HMAC session token; 10 wrong guesses per 10 min per IP then 429; tests use their own code (`api/gate.py`, `tests/test_gate.py`). The code is still in OLD commits: rotate it after the competition (`MOMO_GATE_SHA256` env on the server). |
| 2 | API could be overloaded (up to 10,000 paths) | `n_paths` capped at 5,000 (the UI's largest option); analyses already run one at a time (`api/server.py`) |
| 3 | Scenario products lost to the catalogue for the same id: the brief's 1.00% Nasdaq fund was simulated at the catalogue ETF's 0.18% | `src/personas.py`: for products the client HOLDS or is PROPOSED, the catalogue's market view (return, volatility) stays, but the client's contract costs (`expense_ratio`, `exit_charge`, surrender, loads) win, only when they differ |
| 4 | Headline and transition inconsistent: results/slides showed switch-at-once (72%), the proposal the ledger's chosen plan (76%); the ledger's "switch everything now" omitted the 1035 exchange | `src/transition/ledger.py` keeps the 1035 exchange in switch_all and returns the chosen plans; `src/pipeline_trace.py` re-scores the recommended mix with the chosen transition on the main futures and uses it as the headline (`engine[best]` has `transition_plan`, `switch_at_once`); break-even recomputed against today's plan; `scripts/make_results.py` uses the same spec (`pt.TRANSITION_SPECS`) |
| 5 | No 10-year back-test for 4 personas (all-mix common window was 78 months) | `trace.backtest.core`: today's plan + proposal(s) + recommendation on their own history (2014 or earlier); `results.json` `backtest_windows` uses it. Texas retiree is a stated exception (its fund DBMF starts 2019-06). |
| 6 | Documents did not say the live copilot uses Amazon Bedrock | README, AI_DISCLOSURE, report, design, deck updated |
| 11 | Mixed path counts (rows 1,000, main 2,000) | `--model-paths` default 2,000; the `normal` rows use exactly the main run's futures |
| 12 | "Money lasts" was pass/fail only | `engine.extra.shortfall` (share of planned spending unpaid, years short) in the trace (`engine[id].shortfall`) |
| 14 | Only one client proposal per run | `Persona.additional_proposals` [{label, weights}] -> candidates PI2, PI3... (engine/API only; NO input form in the web app yet) |
| 17 | Real-to-nominal returns added inflation | Fisher compounding in `src/cma.py` |
| - | Optimizer kept positions under the 2% minimum when dropping them failed (exposed by #17) | `src/frontier.py` `_solve_pruned`: retry from a feasible start, else raise the position to the minimum |
| - | Break-even age blank after the #4 re-score | fixed in `pipeline_trace.py` (uses `evaluator.breakeven_age`) |
| - | Year-one reconciliation checked only deferrals and RMDs | now also employer match (`engine.extra.match_by_age`) and fund fees (zero-fee run difference); all 5 personas pass |
| - | Roth text differed between Summary and Action plan; action plan said "keep REIT" when phased sales sell it; 401(k) advice for clients without one | `recommendation.roth_conversion_text()` shared; calendar follows the chosen schedule |
| - | Back-test failed for 4 benchmark funds without price history | histories fetched; test that every buyable product has history |

Documents and results were all regenerated after these fixes (results 464 rows x 29 columns, 2,000 paths; client
proposal 5 pp, technical report 7 pp, solution design 4 pp, deck 12 slides; `submission/MID_LPLFINANCIAL_3089.zip`).

Key numbers now (section 2.3 client, $700k): chance money lasts to 90 59% today -> 77% recommended (proposal shown
59.7% with its 1.00% fund); one-time cost $26,709 (sales phased 2026-28, 1035 exchange into a 6.10% MYGA); ahead of
today's plan from 54; mix ~41% stocks, 10% real estate, 36% bonds, 14% guaranteed annuity; no plan reaches 85% at
$60k a year ($51.5k -> 93%, guardrails -> 96%).

## 9. What REMAINS (ranked by how much it could cost marks)

### A. Could cost marks in Research & Financial Rigor (25%) - disclosed, not fixed
1. **Scoring rule dilutes risk aversion** (`src/evaluator.py` `level_spending`, `MOMO_CE_FORM=pooled`): pooling paid
   spending and wealth left before applying CRRA gives an effective risk aversion of ~0.05-0.8 instead of 2-5. Causes
   the bond lean, plans at the bottom of the risk band, annuities rarely winning. Fix needs an owner finance decision
   on how to value wealth left at 90 (bequest weight), then `time_separable` as default + re-calibration + full
   re-runs (3-4 h). Disclosed in the technical report.
2. **History favours today's portfolios.** With the longer back-test, today's portfolio beat the recommendation over
   10 years for most personas (2.3 client: 8.0% vs 6.0% a year; p = 0.26, not significant); the 16-case study's plans
   returned 0.67 per unit of risk vs 0.78 for 60/40. Stated honestly everywhere; be ready to defend in the
   presentation (Bitcoin and REIT decade; decision rests on forward-looking 11-firm forecasts).
3. **Engine ~11.5 points below published planners on stock share** (89-case benchmark, v12); planners differ by ~19.
4. **Pre-retirement surplus income is not saved** (wages taxed, unspent income vanishes unless contributions are
   entered). Owner chose NOT to fix; disclosed. Fix ~1 h + re-run (add `pre_retirement_savings` or income - spending -
   tax into the taxable account).
5. **Couples without spouse details** = one household to the horizon (no survivor Social Security switch, no
   mortality). The 2.3 persona has no spouse record. Disclosed.
6. **Simplifications disclosed**: flat real wages; LTC only if a cost is given; flat heirs' rate; no step-up in
   basis at death; no estate tax/AMT; state tax by effective rate + main rules; the 12-month cash reserve is not held.

### B. Consistency risks (a reviewer comparing files could notice)
7. **Validation study and 89-case benchmark numbers predate the final fixes** (survey |z| 0.24, 12 distinct
   portfolios, stock-share gap 11.5 pts come from the v12 runs, engine commit 4f78113). Re-running them
   (`evaluation/run_evaluation.py --no-llm`; `data/benchmark/external/step0/run_v12.sh` with a new label;
   `evaluation/ground_truth/compare.py runs_vNN`) takes ~2 h; numbers would move slightly.
8. **Neon benchmark tables** still hold the v12 runs labelled with commit 4f78113; reload after any re-run
   (`scripts/load_benchmark.py --dataset vN --runs ... --config ... --engine-commit <sha>`).
9. **Git tag `engine-final`** still points to 4f78113 (before the final fixes). Moving a pushed tag needs
   `git tag -f` + `git push -f worker engine-final` and the owner's OK.
10. **The client proposal's extra scenario numbers** (spending menu, fees, replays, Roth by year) were computed with
    a script outside the repo (scratchpad `cp_numbers.py`), not by the app. They match the engine's machinery
    (`transition.ledger`, `validation.stress_replays`) but are not reproducible from a repo command. Consider adding
    `scripts/proposal_numbers.py`.

### C. Product / UI gaps
11. **The web app was not re-checked in a browser after the final engine changes** (owner rule: check every page
    with the copilot open and closed). New trace fields (`switch.over_years`, `by_product[].how/exchange_to`,
    `engine[id].shortfall`, `transition_plan`, `switch_at_once`, `backtest.core`) are not shown in the UI; check the
    Recommendation, Transition, Simulation and Validation > Back-test screens still render (the back-test screen
    still shows the all-mix window, not `backtest.core`).
12. **No web form for additional client proposals** (#14 works through the API/persona JSON only).
13. **79 catch-all `except Exception` blocks**: reviewed; the silent ones are in the copilot agent/session storage,
    not the calculations. Left as is.
14. **The copilot depends on Amazon Bedrock credentials** on the Azure VM (`.env` `AI_PROVIDER=openai`, ap-south-1);
    if they lapse, the copilot fails (the engine still works). Render's copilot depends on the GPU tunnel.

### D. Submission items for the owner (not code)
15. Put the app access code in the submission notes (the owner knows it; it is NOT written in this file).
16. Record the 5-minute demo video (script on slide 11 of `submission/presentation.pdf`); live link
    https://172-198-75-128.sslip.io (backup https://momo-ggbn.onrender.com).
17. Upload `submission/MID_LPLFINANCIAL_3089.zip` through the organisers' process.

## 10. How to check the state quickly
- `python scripts/verify_fixes.py` (repo, results, documents, GitHub sync) and `--live` (Azure). Expect 27/27.
- `env -u DATABASE_URL python -m pytest tests -q -p no:warnings` (about 6 min; expect 224 passed, 2 skipped).
- Rebuild results: `env -u DATABASE_URL MOMO_GATE=off python scripts/make_results.py` (~10 min, 5 personas).
- Rebuild submission: `bash scripts/build_submission.sh` (secret-scanned source zip in `dist/`), copy into
  `submission/`, then zip (see section 5).
- Redeploy Azure: `git archive --prefix=momo/ main | ssh -i ~/.ssh/momo_azure azureuser@172.198.75.128 "sudo tar xf -
  --no-same-owner -C /home/azureuser && sudo chown -R azureuser:azureuser /home/azureuser/momo"`, then on the VM
  `cd momo && echo <sha> > DEPLOYED_COMMIT && docker compose up -d --build`.

## 11. Latest repository state
Siti-digital/Model-for-Optimized-Money-Output `main` holds the latest code and submission artifacts. Nothing is pushed to `jilsnshah/momo` or `Momo-worker/momo`.
