# Independent validation of the engine's proposed portfolios

December 2026. 16 test clients, 3 sets of simulated futures, 5 public optimisation benchmarks, 1 published advisor survey.
Evaluation code is in `evaluation/`, kept apart from the engine. Raw results: `evaluation/results/`; pre-fix results:
`evaluation/results_before/`; charts: `evaluation/figures/`. Dataset research: `evaluation/DATASETS.md`.

## Conclusion

The numerical core is reliable, and every proposed portfolio (PI) respects the client's risk limits. The verdicts held
up across all three sets of simulated futures. Three defects found by this study have been fixed.

The engine is **not yet shown to choose well for each client**:
- It personalises mostly through the risk level: 9 of 16 clients get the same portfolio.
- It holds more stocks than the average advisor would for the same retired couple.
- Its claimed gain is not borne out by real history: on returns from 2007–2026 its plans do no better per unit of risk
  than a plain 60/40, though they lose less in the worst fall.
- It labels a case "switch" even when nothing is traded.
- In 2 of 8 cases the portfolio itself, not the verdict, changes with the random futures.

There is no independent ground truth for "the right portfolio" for a client. Everything below compares the engine
against references (a survey, simple baselines, real history, exact solvers), not against a correct answer.

## 1. What could be tested against what

| Question | Reference | Truly independent? |
|---|---|---|
| Does the optimiser solve its maths problem correctly? | Exact convex QP solver (quadprog) on OR-Library benchmarks (Hang Seng 31, DAX 85, FTSE 89, S&P 98, Nikkei 225 assets) | Yes: unique exact optimum |
| Is the stock share sensible for a retired couple? | Center for Retirement Research survey of 400 advisors (Aubry & Yin 2025), Table 1; Morningstar target-date path at 65 | Independent, but an opinion distribution, not a right answer |
| Is the PI better than simple alternatives? | Equal weight over the 8 core funds; 60/40 | Independent baselines |
| Does it do well on real data? | Monthly fund history 2007–2026, net of fund fees | Out-of-model, but one history only |
| Does it break its own limits? | Our own recheck of every limit from the policy and the PI weights | Independent recomputation |
| Does it change portfolios that don't need changing? | Starting points that are already suitable (house model, engine's own PI) | Constructed test, expected answer known |
| Is it stable? | Same clients under simulation seeds 7, 42, 1234 | Internal consistency only |
| Second opinion | AI reviewer (local LLM) scoring each PI | **Not** evidence: shown below to be factually wrong |

No public dataset pairs real client portfolios with expert-recommended replacements (see `DATASETS.md`). We built no
"reference PIs" and present none as ground truth.

## 2. Optimiser vs exact solver: passes

On all 5 benchmark universes, 15 frontier points each, the engine's solver reached the exact optimum. The return
shortfall was at most 3.5e-8 of the frontier's range, and the weights differed by at most 0.03% (total variation
distance). The minimum-variance portfolio matched to 0.16%.

The engine's point-solver fails at the exact minimum-variance end of each frontier, where the problem is degenerate.
This is harmless: the engine computes that portfolio with a separate solve, which matches.

## 3. Against 400 advisors: within range, but consistently high

| Case | Engine stocks | Advisor mean ± SD | z | Advisor percentile |
|---|---|---|---|---|
| A1 couple, 65, moderate, $350k | 63% | 48% ± 18 | 0.83 | 80th |
| A2 low risk as level 1 | 34% | 30% ± 19 | 0.21 | 58th |
| A3 low risk as level 2 | 48% | 30% ± 19 | 0.95 | 83rd |
| A4 with $1,000/month pension, $275k | 63% | 44% ± 20 | 0.95 | 83rd |

- **In range.** Every case is within one standard deviation of the advisors.
- **Consistently high.** All four are above the mean, three of them at about the 80th percentile. The Morningstar
  path at 65 is 48% (moderate) and 32% (conservative); the engine is 15 points above the first and 2–16 above the second.
- **The pension makes no difference.** Advisors cut stocks by 4 points (48% → 44%) when the couple has a pension. The
  engine gives the same 63%.
- **"No plan meets the target" is correct.** The engine finds no plan that meets the couple's spending target
  (best success rate 9%). That is arithmetically right: $54k a year of spending against $24k of Social Security means
  withdrawing $30k from $350k, an 8.6% rate. The survey advisors gave an allocation anyway. The engine is more honest
  here, and the survey cannot judge that part.

## 4. Real history, 2007–2026: no better than 60/40 per unit of risk

| | Return / volatility | Worst fall |
|---|---|---|
| Engine PI, moderate (9 cases) | 0.78 | −22% |
| 60/40 baseline | 0.77 | −32% |
| Equal weight, 8 core funds | 0.58 | −23% |
| Engine PI, conservative (A2, B9) | 0.64–0.68 | −14% to −19% |
| Engine PI, aggressive (B10) | 0.87 | −22% |

- **Moderate plans match 60/40 and fall less.** They give the same return per unit of risk as a plain 60/40, with a
  10-point smaller worst fall.
- **The restricted universe (B11) did worse.** Its PI scored 0.64 against 0.77 for what the client held. That is
  despite a claimed in-model gain of 9%, 81% of it from the investments.
- **Weak test.** This is one history, and part of it overlaps the period the market forecasts draw on. It cannot
  show the engine is better. It does show no sign that the engine is better.
- **Cash portfolios score high by construction.** The all-cash starting portfolios (A1–A4, B6) score 2.4–4.1 only
  because their volatility is near zero. This is not a meaningful comparison.

## 5. Unnecessary changes

| Starting point | Before fixes | After fixes |
|---|---|---|
| B4: the engine's own previous PI | 52% traded, $2,100 cost, although a tied plan cost $47 | **0% traded**, $47 |
| B3: the house model for the client's level | 66% traded | 68% traded, $305; return/volatility on history 0.64 → 0.74 |

Remaining problem: B4 is still labelled **"switch"** with a claimed gain of +14% while nothing is traded. The gain comes
from the retirement choices (claiming age, withdrawal order), not the investments. The label should say so.

## 6. Personalisation: 8 distinct PIs for 16 clients

- **One portfolio for nine moderate clients.** 12 of the 16 clients are at risk level 3; they got 4 distinct PIs. The
  same 63%-stock portfolio went to 9 of them: ages 50 and 65, accounts from $100k to $3M, starting points from all
  cash to 100% one tech fund or 70% Apple. Only the conservative (level 1) and aggressive (level 5) clients got
  clearly different mixes.
- **The investments part of the gain could rarely be separated.** That needs the engine's "keep the investments,
  change only the retirement choices" plan, which it produced for only 2 of 16 cases. In those two (B7, B11), 75–81% of
  the claimed gain came from changing the investments.

## 7. Stability across simulated futures

- **Verdicts were stable.** We re-ran 8 clients under seeds 7, 42 and 1234; all 8 kept the same verdict.
- **Most portfolios were identical.** 6 of the 8 got the same PI under every seed.
- **Two portfolios moved materially.**
  - B1 (70% Apple): up to 52% of the portfolio differed between seeds, with stocks ranging 45–63%.
  - B3 (the house model): 32% differed.

  These are cases where several plans are close and the random futures decide among them. The tie rule (cheapest
  plan to switch to) limits the damage but does not remove it.

## 8. Risk limits: 0 of 16 breaches

Our own recheck of each PI against the policy limits found no breach: stock share in range, volatility under the cap,
commodities and gold under their caps.

Before the fixes, A2's PI broke the conservative client's limits: 55% stocks and 10.1% volatility, against a maximum
of 35% and 8%. It is now 34% and 7.7%.

## 9. Defects found and fixed

1. **Crash.** The retirement-withdrawal optimiser crashed the run when the client's plan was infeasible (all four survey
   couples). The engine now drops that withdrawal strategy, records why (`owl_dropped`), and continues.
2. **Fallback broke the risk limits.** When no plan met the spending target, the fallback could pick a plan outside the
   client's risk limits. It now picks the best plan within the limits, and says that spending, retirement date or
   savings must change. It only goes outside the limits, and says so, if no plan stays within them.
3. **Costly tie-break.** Ties between statistically equal plans went to a costly plan. They now go to the cheapest plan
   to switch to.

The tests are in `tests/test_fallback_fixes.py`; the full suite passes (165 tests).

## 10. The AI reviewer is not evidence

A local LLM reviewed each case:
- **Verdicts:** 14 "approve with changes" and 2 "reject" (A3, A4).
- **Rejections rested on a false claim.** Both said the PI exceeded the volatility cap. Our recheck shows it does not.
  It made the same false claim for B6.
- **It invented a cost.** For B4 it called the switching cost "not justified"; the cost was $47 and nothing was traded.

Its scores are reported for completeness and given no weight.

## 11. Weaknesses, in order of importance

1. **Little personalisation.** The PI barely responds to age, account size, a pension or the starting holdings (§3, §6).
2. **More stocks than advisors.** The stock share sits at the 80th–83rd percentile of advisors for three of the four
   survey couples (§3).
3. **The gain is not confirmed by history.** The in-model gain does not show on real data: the PIs match 60/40 per unit
   of risk, and B11 does worse (§4).
4. **The "switch" label hides where the gain comes from.** A case can say "switch" with 0% traded (§5), and the gain
   could be split into retirement choices and investments for only 2 of 16 cases (§6).
5. **Plan choice depends on the random futures.** In 2 of 8 cases the plan changed materially between seeds (§7).
6. **Unproven at the core.** There is no independent ground truth for the client-level choice. The study can bound and
   compare it, not prove it.

## Reliability verdict

| Part | Verdict |
|---|---|
| Optimiser maths | Reliable (exact to 1e-7) |
| Risk-limit compliance | Reliable (0/16, after fix 2) |
| Verdict stability | Reliable (8/8) |
| Portfolio stability | Mostly (6/8) |
| "Is this the best portfolio for this client?" | **Not established.** Plausible and within advisor norms, but generic, stock-heavy, and not better than 60/40 on history |

Use the engine's PI as a well-constructed, limit-respecting starting point for an advisor's review, not as a
client-specific answer.

## Reproduce

```
V=~/.local/share/momo-app/venv/bin/python
$V evaluation/frontier_check.py
$V evaluation/run_evaluation.py                      # seed 42, all cases
$V evaluation/run_evaluation.py --seed 7 --cases A1,A2,B0,B1,B3,B5,B9,B10
$V evaluation/run_evaluation.py --llm-only
$V evaluation/aggregate.py                           # summary.json + figures/
```
