"""Decision rule: switch / partial / retain (spec 5.5 and 7).

For each scenario model m and report age a:
    NB(m, a) = median_s [ W_PI(a, s) - W_CI(a, s) ]   (real after-tax wealth, same paths for CI and PI)

A model "votes switch" when NB > 0 at the retirement age and at the horizon age.
SWITCH when all hold:
  1. at least 80% of models vote switch                         (decision_model_share)
  2. median certainty-equivalent spending gain >= hurdle (2%)   (decision_ce_hurdle; CRRA, risk.goal_report)
  3. ruin probability not higher (tolerance: 1 Monte Carlo SE)  (decision_ruin_tolerance_se), in every model
  4. the PI passes the evaluator's hard limits (volatility, success, commodity / gold / single caps)
PARTIAL when the full PI fails but switching one or more accounts alone passes the same tests
(per-holding keep / switch). RETAIN otherwise.

Also: break-even age (first age with median NB > 0) and a one-at-a-time sensitivity search that reports
which single input change would flip the verdict ("what would flip it").
Only the CI, the given PIs (top candidates, MILP, client proposal) are scored across models (memory).
"""
from __future__ import annotations

import copy
from dataclasses import replace
from typing import Dict, List, Optional, Sequence

import numpy as np

import risk
import snapshots as snap
from engine import evaluate
from evaluator import RULE_TEXT, rule_checks
from models import ACCOUNTS, Candidate, Persona, Product, persona_options
from scenarios import MODELS, generate

REPORT_AGES = (60, 70, 80, 90)


def _score(persona, products, order, corr, cand, scen):
    r, paths = evaluate(persona, products, cand, scen, order, corr)
    return r, paths


def _compare(persona, ci_res, ci_paths, pi_res, pi_paths, gamma, ages) -> Dict[str, object]:
    nb = {}
    for a in ages:
        t = a - persona.age
        if 0 <= t < ci_paths.shape[1]:
            nb[str(a)] = float(np.median(pi_paths[:, t] - ci_paths[:, t]))
    g_ci = risk.goal_report(ci_res, persona, gamma, ages)
    g_pi = risk.goal_report(pi_res, persona, gamma, ages)
    n = ci_paths.shape[0]
    p = g_ci["ruin_probability"]
    se = np.sqrt(max(p * (1 - p), 1.0 / n) / n)
    ce_gain = g_pi["ce_spending"] / max(g_ci["ce_spending"], 1.0) - 1
    diff = np.median(pi_paths - ci_paths, axis=0)
    ahead = np.nonzero(diff[1:] > 0)[0]
    return {"nb": nb, "ce_ci": g_ci["ce_spending"], "ce_pi": g_pi["ce_spending"], "ce_gain": ce_gain,
            "ruin_ci": p, "ruin_pi": g_pi["ruin_probability"], "ruin_se": float(se),
            "breakeven_age": int(persona.age + ahead[0] + 1) if len(ahead) else None,
            "wealth_percentiles_pi": g_pi["wealth_percentiles"], "wealth_percentiles_ci": g_ci["wealth_percentiles"]}


def _vote(persona, cmp, ages) -> bool:
    keys = [str(a) for a in ages if a in (persona.retirement_age, persona.horizon_age) or a == max(ages)]
    keys = [k for k in keys if k in cmp["nb"]] or list(cmp["nb"])[-1:]
    return all(cmp["nb"][k] > 0 for k in keys)


def _verdict_tests(per_model: Dict[str, dict], share_req: float, hurdle: float, tol_se: float, persona, ages):
    votes = {m: _vote(persona, c, ages) for m, c in per_model.items()}
    share = float(np.mean(list(votes.values()))) if votes else 0.0
    ce_gain = float(np.median([c["ce_gain"] for c in per_model.values()]))
    higher = [m for m, c in per_model.items() if c["ruin_pi"] > c["ruin_ci"] + tol_se * c["ruin_se"]]
    ruin_ok = not higher
    return {"model_votes": votes, "share_models_positive": share, "share_required": share_req,
            "median_ce_gain": ce_gain, "ce_hurdle": hurdle, "ruin_not_higher": ruin_ok,
            "ruin_higher_in": higher,
            "pass_models": share >= share_req - 1e-12, "pass_ce": ce_gain >= hurdle, "pass_ruin": ruin_ok}


def decide(persona: Persona, products: Dict[str, Product], corr: np.ndarray, ci: Candidate,
           pis: Sequence[Candidate], models: Sequence[str] = MODELS, n_paths: int = 2000, seed: int = 42,
           ages: Sequence[int] = REPORT_AGES, sensitivity: bool = True, per_holding: bool = True,
           prov: Optional[snap.Provenance] = None) -> Dict[str, object]:
    prov = prov or snap.Provenance()
    order = list(products)
    years = persona.horizon_age - persona.age
    ages = [a for a in ages if persona.age <= a <= persona.horizon_age]
    opts = persona_options(persona)
    hurdle = float(opts.get("ce_hurdle", prov.assumption("decision_ce_hurdle")))
    share_req = float(prov.assumption("decision_model_share"))
    tol_se = float(prov.assumption("decision_ruin_tolerance_se"))
    gamma = risk.gamma_for(persona, prov)

    per = {c.label: {} for c in pis}
    ci_by_model = {}
    for m in models:
        scen = generate(m, products, order, corr, n_paths, years, seed=seed, prov=prov)
        ci_res, ci_paths = _score(persona, products, order, corr, ci, scen)
        ci_by_model[m] = {"ruin": float(ci_res.extra["failed_by_path"].mean()),
                          "median_wealth": {str(k): v for k, v in ci_res.median_wealth_real.items()}}
        for c in pis:
            r, p = _score(persona, products, order, corr, c, scen)
            per[c.label][m] = _compare(persona, ci_res, ci_paths, r, p, gamma, ages)
            per[c.label][m]["_result"] = r
        del scen

    results = []
    for c in pis:
        pm = per[c.label]
        tests = _verdict_tests(pm, share_req, hurdle, tol_se, persona, ages)
        normal_r = pm[models[0]]["_result"]
        checks = rule_checks(persona, normal_r, products)
        if c.is_ci:
            checks = [k if k["rule"] in ("volatility", "success") else {**k, "pass": True} for k in checks]
        hard_ok = all(k["pass"] for k in checks)
        passed = tests["pass_models"] and tests["pass_ce"] and tests["pass_ruin"] and hard_ok
        be = [pm[m]["breakeven_age"] for m in pm if pm[m]["breakeven_age"] is not None]
        results.append({
            "candidate": c.label, "weights": dict(c.weights), "is_ci": c.is_ci, "policy": c.policy.describe(),
            "verdict": "switch" if passed else "retain", "tests": tests, "hard_limits_pass": hard_ok,
            "hard_limit_failures": [RULE_TEXT[k["rule"]](k) for k in checks if not k["pass"]],
            "breakeven_age_median": int(np.median(be)) if be else None,
            "switching_cost": normal_r.switching_cost,
            "by_model": {m: {k: v for k, v in pm[m].items() if not k.startswith("_")} for m in pm},
        })
    best = _pick(results)
    out = {"rule": {"share_required": share_req, "ce_hurdle": hurdle, "ruin_tolerance_se": tol_se,
                    "crra_gamma": gamma, "models": list(models), "ages": ages, "n_paths": n_paths,
                    "vote_ages": sorted({persona.retirement_age, persona.horizon_age} & set(ages)) or [max(ages)]},
           "ci": {"label": ci.label, "by_model": ci_by_model}, "candidates": results,
           "best": best["candidate"] if best else None}
    target = best or (results[0] if results else None)
    verdict = target["verdict"] if target else "retain"
    holdings = []
    if per_holding and target and not target["is_ci"]:
        holdings = _per_holding(persona, products, corr, ci, next(c for c in pis if c.label == target["candidate"]),
                                n_paths, seed, gamma, hurdle, tol_se, ages, prov)
        if verdict == "retain" and any(h["action"] == "switch" for h in holdings):
            verdict = "partial"
    out["verdict"] = verdict
    out["per_holding"] = holdings
    out["breakeven_age"] = target["breakeven_age_median"] if target else None
    if sensitivity and target and not target["is_ci"]:
        pc = next(c for c in pis if c.label == target["candidate"])
        out["flip_conditions"] = _sensitivity(persona, products, corr, ci, pc, n_paths, seed, gamma, hurdle,
                                              tol_se, ages, prov)
    else:
        out["flip_conditions"] = []
    out["summary"] = _summary_text(out, target, persona)
    out["provenance"] = prov.to_dict()
    return out


def _pick(results):
    passing = [r for r in results if r["verdict"] == "switch"]
    pool = passing or results
    return max(pool, key=lambda r: r["tests"]["median_ce_gain"]) if pool else None


def _single_model_pass(persona, products, corr, ci, pc, n_paths, seed, gamma, hurdle, tol_se, ages, model="normal"):
    order = list(products)
    scen = generate(model, products, order, corr, n_paths, persona.horizon_age - persona.age, seed=seed)
    ci_r, ci_p = _score(persona, products, order, corr, ci, scen)
    pi_r, pi_p = _score(persona, products, order, corr, pc, scen)
    cmp = _compare(persona, ci_r, ci_p, pi_r, pi_p, gamma, ages)
    ok = _vote(persona, cmp, ages) and cmp["ce_gain"] >= hurdle and \
        cmp["ruin_pi"] <= cmp["ruin_ci"] + tol_se * cmp["ruin_se"]
    return ok, cmp


def _per_holding(persona, products, corr, ci, pc, n_paths, seed, gamma, hurdle, tol_se, ages, prov):
    out = []
    totals = persona.account_totals()
    target_mix = dict(pc.weights)
    for a in ACCOUNTS:
        cur = persona.account_mix(a)
        if not cur or totals[a] <= 0:
            continue
        if all(abs(cur.get(p, 0) - target_mix.get(p, 0)) < 1e-6 for p in set(cur) | set(target_mix)):
            out.append({"account": a, "holdings": cur, "action": "keep", "reason": "already at the proposed mix"})
            continue
        cand = Candidate(f"{pc.label} [{a} only]", target_mix, pc.policy, account_weights={a: target_mix})
        ok, cmp = _single_model_pass(persona, products, corr, ci, cand, n_paths, seed, gamma, hurdle, tol_se, ages)
        out.append({"account": a, "holdings": cur, "value": totals[a], "action": "switch" if ok else "keep",
                    "ce_gain": cmp["ce_gain"], "nb": cmp["nb"], "ruin_ci": cmp["ruin_ci"], "ruin_pi": cmp["ruin_pi"],
                    "reason": ("clears the hurdle on its own" if ok else
                               "does not clear the hurdle on its own (cost, tax or risk outweighs the gain)")})
    return out


def _sensitivity(persona, products, corr, ci, pc, n_paths, seed, gamma, hurdle, tol_se, ages, prov):
    steps = prov.assumption("sensitivity_steps")
    base_ok, base = _single_model_pass(persona, products, corr, ci, pc, n_paths, seed, gamma, hurdle, tol_se, ages)
    held = [p for p, w in pc.weights.items() if w > 0] + [p for p, w in persona.current_weights().items() if w > 0]
    tests = []
    for p in dict.fromkeys(held):
        if products[p].volatility == 0 and products[p].asset_class not in ("equity", "bond"):
            continue
        for sgn in (+1, -1):
            pr = dict(products)
            pr[p] = replace(products[p], expected_return=products[p].expected_return + sgn * steps["return_pp"])
            tests.append((f"{p} expected return {'+' if sgn > 0 else '-'}{steps['return_pp']:.0%}", persona, pr))
        pr = dict(products)
        pr[p] = replace(products[p], expense_ratio=products[p].expense_ratio + steps["fee_pp"])
        tests.append((f"{p} expense ratio +{steps['fee_pp']:.2%}", persona, pr))
        if products[p].exit_charge > 0:
            pr = dict(products)
            pr[p] = replace(products[p], exit_charge=0.0)
            tests.append((f"{p} exit/surrender charge waived (e.g. schedule expired or 1035 exchange)", persona, pr))

    def _persona(**kw):
        q = copy.copy(persona)
        for k, v in kw.items():
            setattr(q, k, v)
        return q
    for sgn in (+1, -1):
        tests.append((f"inflation {'+' if sgn > 0 else '-'}{steps['inflation_pp']:.0%}",
                      _persona(inflation=persona.inflation + sgn * steps["inflation_pp"]), products))
        tests.append((f"spending {'+' if sgn > 0 else '-'}{steps['spending_rel']:.0%}",
                      _persona(annual_spending_real=persona.annual_spending_real * (1 + sgn * steps["spending_rel"])),
                      products))
    if persona.state_tax_rate > 0:
        tests.append((f"state tax rate +{steps['state_tax_pp']:.0%}",
                      _persona(state_tax_rate=persona.state_tax_rate + steps["state_tax_pp"]), products))
    if persona.horizon_age - steps["horizon_years"] > persona.retirement_age:
        tests.append((f"horizon {persona.horizon_age - steps['horizon_years']} instead of {persona.horizon_age}",
                      _persona(horizon_age=persona.horizon_age - steps["horizon_years"]), products))
    out = []
    for name, per2, pr2 in tests:
        a2 = [a for a in ages if a <= per2.horizon_age]
        ok, cmp = _single_model_pass(per2, pr2, corr, ci, pc, n_paths, seed, gamma, hurdle, tol_se, a2)
        out.append({"change": name, "flips": ok != base_ok, "ce_gain": cmp["ce_gain"],
                    "ce_gain_base": base["ce_gain"], "nb_horizon": cmp["nb"].get(str(max(a2)))})
    out.sort(key=lambda x: (not x["flips"], -abs(x["ce_gain"] - x["ce_gain_base"])))
    return out


def _summary_text(out, target, persona) -> List[str]:
    if not target:
        return ["No proposed strategy was evaluated."]
    t = target["tests"]
    lines = [f"Verdict: {out['verdict'].upper()} ({target['candidate']}).",
             f"Net benefit positive at ages {out['rule']['vote_ages']} in {t['share_models_positive']:.0%} of "
             f"{len(t['model_votes'])} scenario models (required {t['share_required']:.0%}).",
             f"Median certainty-equivalent spending change {t['median_ce_gain']:+.1%} (hurdle {t['ce_hurdle']:.0%}).",
             ("Ruin probability is not higher than the current plan in any model." if t["ruin_not_higher"] else
              f"Ruin probability is higher than the current plan in: {', '.join(t['ruin_higher_in'])}.")]
    if target["hard_limit_failures"]:
        lines.append("Hard limits failed: " + "; ".join(target["hard_limit_failures"]))
    if out.get("breakeven_age"):
        lines.append(f"Median break-even age (PI wealth first ahead of CI): {out['breakeven_age']}.")
    flips = [f["change"] for f in out.get("flip_conditions", []) if f["flips"]]
    lines.append("Would flip if (one change at a time, normal-model test): " + "; ".join(flips[:4]) if flips else
                 "No single one-step change to returns, fees, inflation, spending, tax or horizon flips the verdict.")
    return lines
