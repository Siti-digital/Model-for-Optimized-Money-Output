"""Builds a full decision trace of one pipeline run, for the UI.

Every stage records what it received, what it decided and why.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from engine import client_rates, correlation_matrix, evaluate, make_shocks
from evaluator import evaluate_all, exposures
from models import ACCOUNT_LABELS, ACCOUNTS, Candidate, Persona, Product, persona_from_dict, product_from_dict
from optimizer import CONVERSION_BRACKETS, SLEEVES, SS_CLAIM_AGES, stage_a, stage_b
from states import STATES, public_table
from tax import COMMODITY_GUIDELINE, EQUITY_GUIDELINE, deferral_limit, guideline, rmd_start_age, rules_summary

STAGE_B_BASES = 2  # best stage-A allocations refined with policy levers (plus the current portfolio)

ASSUMPTIONS = [
    "Federal tax uses 2026 brackets, standard deduction, 65+ extra deduction and the OBBBA senior bonus "
    "(2025-2028 only); brackets assumed to rise with inflation (pension playbook).",
    "Social Security taxation and NIIT thresholds are not inflation-indexed, so they bite harder each year (pension playbook).",
    "RMDs start at 73 (born 1951-59) or 75 (born 1960+), using the IRS Uniform Lifetime Table.",
    "10% penalty on 401(k)/IRA withdrawals before 59 1/2, except 401(k) money after separating at 55+ (rule of 55); "
    "California adds 2.5%.",
    "401(k) deferrals are capped at the 2026 limit for the client's age ($24,500; +$8,000 at 50+; +$11,250 at 60-63); "
    "catch-ups go to Roth when wages exceed $150,000.",
    "State tax: one flat effective rate, with the state's own treatment of Social Security, pensions, IRA income and "
    "long-term gains (50-state table from the pension and commodities playbooks).",
    "Sales inside 401(k)/IRA/Roth are tax-free; taxable-account sales pay tax by product type: long-term gains, "
    "collectible rate (up to 28%) for physical gold, nothing extra for marked-to-market futures funds.",
    "In taxable accounts, bond interest and 1940-Act commodity fund payouts are taxed yearly as ordinary income; "
    "K-1 futures pools are marked to market yearly (60% long / 40% short).",
    "Returns are normal draws, correlated through each product's equity correlation plus explicit overrides "
    "(commodity correlations from the commodities playbook).",
    "Every account is rebalanced to the plan's mix each year at no cost; all products are assumed available in every account.",
    "Spending is after tax; withdrawals come from taxable, then 401(k), then IRA, then Roth. Roth withdrawals assumed tax-free.",
    "Wealth is after tax: pre-tax balances are reduced by the heirs' tax rate; taxable accounts get a stepped-up basis at death.",
    "DB pension is a private-sector pension, paid in fixed dollars unless COLA is ticked. A lump sum is rolled directly to the IRA.",
    "Expected returns are model assumptions; the playbooks give volatilities, correlations, fees and tax rules, not returns.",
    "All candidates use the same random market paths, so differences come from the plan, not luck. Figures are in today's dollars.",
]

RULE_LABELS = {
    "volatility": ("Risk within tolerance", "<="),
    "success": ("Spending met every year", ">="),
    "commodity": ("Commodities cap", "<="),
    "gold": ("Gold cap", "<="),
    "single_commodity": ("Single-commodity cap", "<="),
}


def products_from_list(items: List[Dict[str, Any]]) -> Dict[str, Product]:
    return {p["id"]: product_from_dict(p) for p in items}


__all__ = ["build_trace", "persona_from_dict", "products_from_list"]


def _policy_dict(c: Candidate) -> Dict[str, Any]:
    p = c.policy
    return {"ss_claim_age": p.ss_claim_age, "db_election": p.db_election,
            "roth_conversion_bracket": p.roth_conversion_bracket, "text": p.describe()}


def build_trace(persona: Persona, products: Dict[str, Product], n_paths: int = 5000, step: float = 0.1,
                seed: int = 42, n_sample_paths: int = 16,
                correlations: Optional[Sequence[Sequence[Any]]] = None,
                cma_mode: str = "legacy", scenario_model: str = "normal", milp: bool = False,
                extra_candidates: Optional[List[Candidate]] = None, keep_objects: bool = False) -> Dict[str, Any]:
    applied = None
    if cma_mode != "legacy":
        from cma import apply_cma
        applied = apply_cma(products, cma_mode)
        products = applied.products
    order = list(products)
    years = persona.horizon_age - persona.age
    ages = list(range(persona.age, persona.horizon_age + 1))
    corr = applied.corr if applied is not None else correlation_matrix(products, order, correlations or [])
    scen_meta = None
    if scenario_model == "normal":
        shocks = make_shocks(len(order), years, n_paths, seed=seed, corr=corr)
    else:  # opt-in: every candidate is scored on the same generated ScenarioSet
        from scenarios import generate, summary
        shocks = generate(scenario_model, products, order, corr, n_paths, years, seed=seed,
                          prov=applied.prov if applied is not None else None)
        scen_meta = {"model": scenario_model, "meta": shocks.meta, "calibration": summary(shocks)}

    results, paths, cands = [], {}, []

    def run(batch: List[Candidate]):
        for c in batch:
            r, p = evaluate(persona, products, c, shocks, order, corr)
            results.append(r)
            paths[c.label] = p
            cands.append(c)

    # 1. Optimizer stage A + engine
    a_cands = stage_a(persona, products, step=step)
    run(a_cands)
    milp_info = None
    if milp:  # opt-in: mean-CVaR MILP weights as one more candidate, scored on the same paths
        from optimizer_cvar import milp_candidate
        from scenarios import ScenarioSet, from_shocks
        scen = shocks if isinstance(shocks, ScenarioSet) else from_shocks(shocks, products, order)
        mc, milp_info = milp_candidate(persona, products, scen.returns, order,
                                       prov=applied.prov if applied is not None else None,
                                       use_black_litterman=cma_mode == "advanced", corr=corr)
        if mc is not None and mc.label not in paths:
            run([mc])
    if extra_candidates:  # e.g. the client's proposed PI from persona options
        run([c for c in extra_candidates if c.label not in paths])
    ranked_a = evaluate_all(persona, products, results, paths, ci_label=a_cands[0].label)
    bases = [a_cands[0]] + [x.result.candidate for x in ranked_a
                            if x.rank is not None and not x.result.candidate.is_ci][:STAGE_B_BASES]

    # 2. Optimizer stage B (policy levers) + engine
    has_trad = any(h.account in ("trad_401k", "trad_ira") for h in persona.current_portfolio) or \
        persona.annual_401k_contribution > 0 or persona.employer_match > 0
    b_cands = stage_b(persona, bases, has_trad)
    run(b_cands)

    # 3. Evaluator on everything
    ranked = evaluate_all(persona, products, results, paths, ci_label=a_cands[0].label)

    ids = {c.label: f"c{i}" for i, c in enumerate(cands)}
    ci_id = ids[a_cands[0].label]
    by_label = {r.candidate.label: r for r in results}
    sample_idx = np.linspace(0, n_paths - 1, n_sample_paths).astype(int)
    mu = {p: products[p].expected_return - products[p].expense_ratio for p in order}

    engine_out: Dict[str, Any] = {}
    for c in cands:
        r = by_label[c.label]
        real = paths[c.label]
        x = r.extra
        q = np.quantile(real, [0.1, 0.25, 0.5, 0.75, 0.9], axis=0)
        weights = persona.current_weights() if c.is_ci else c.weights
        engine_out[ids[c.label]] = {
            "switch": {"tax": r.tax_cost, "exit": r.exit_cost, "total": r.switching_cost,
                       "by_product": x["switch"].rows, "accounts_after": x["switch"].post},
            "start_value": persona.total_value - r.switching_cost,
            "expected_net_return": float(sum(weights.get(p, 0.0) * mu[p] for p in order)),
            "volatility": r.portfolio_volatility,
            "success_probability": r.success_probability,
            "median_at": {str(k): v for k, v in r.median_wealth_real.items()},
            "p10_at": {str(k): v for k, v in r.p10_wealth_real.items()},
            "bands": {name: q[i].tolist() for i, name in enumerate(["p10", "p25", "p50", "p75", "p90"])},
            "depleted_share": x["failed_share"].tolist(),
            "sample_paths": real[sample_idx].tolist(),
            "lifetime_tax": r.lifetime_tax_median,
            "penalties": r.penalties_mean,
            "tax_by_age": x["tax_by_age"].tolist(),
            "rmd_by_age": x["rmd_by_age"].tolist(),
            "conversion_by_age": x["conversion_by_age"].tolist(),
            "pension_by_age": x["pension_by_age"].tolist(),
            "ss_by_age": x["ss_by_age"].tolist(),
            "contrib_by_age": x["contrib_by_age"].tolist(),
            "accounts_median": {a: v.tolist() for a, v in x["accounts_median"].items()},
            "conversions_total": x["conversions_total_median"],
            "ss_annual": x["ss_annual"],
            "exposures": exposures(weights, products),
        }

    checks = {}
    fallback = any("NO FEASIBLE PLAN" in reason for x in ranked for reason in x.reasons)
    for x in ranked:
        cid = ids[x.result.candidate.label]
        checks[cid] = {
            "feasible": x.feasible,
            "rank": x.rank,
            "breakeven_age": x.result.breakeven_age,
            "reasons": [r for r in x.reasons if "NO FEASIBLE" not in r],
            "warnings": x.warnings,
            "rules": x.result.extra["rules"],
        }
    ranking = [ids[x.result.candidate.label] for x in ranked if x.rank is not None]
    best_id = ranking[0] if ranking else ci_id
    best_c = cands[int(best_id[1:])]
    h = str(persona.horizon_age)
    explanation = _explain(persona, products, best_id, ci_id, best_c, engine_out, checks, ranking, fallback, h)

    st = STATES[persona.state]
    status = persona.filing_status
    trace = {
        "meta": {"n_paths": n_paths, "seed": seed, "years": years, "ages": ages,
                 "units": "after-tax real USD (today's dollars)", "product_order": order,
                 "accounts": [{"id": a, "label": ACCOUNT_LABELS[a]} for a in ACCOUNTS],
                 "rmd_start_age": rmd_start_age(persona.age)},
        "inputs": {
            "persona": asdict(persona),
            "products": [asdict(p) for p in products.values()],
            "total_value": persona.total_value,
            "current_weights": persona.current_weights(),
            "account_totals": persona.account_totals(),
            "state": {"code": persona.state, "name": st["name"], "income_tax": st["income_tax"], "note": st["note"]},
            "tax_rules": rules_summary(status),
            "client_rates": client_rates(persona),
            "deferral_limit_now": deferral_limit(persona.age),
            "guidelines": {"equity": guideline(EQUITY_GUIDELINE, persona.age),
                           "commodity": guideline(COMMODITY_GUIDELINE, persona.age)},
            "correlation": {"order": order, "matrix": corr.round(3).tolist()},
        },
        "assumptions": ASSUMPTIONS,
        "optimizer": {
            "method": "two-stage",
            "step": step,
            "sleeves": [{"gold": g, "broad": b, "single": s} for g, b, s in SLEEVES],
            "policy_levers": {"ss_claim_ages": list(SS_CLAIM_AGES), "db_elections": ["annuity", "lump_sum"],
                              "roth_conversion_brackets": list(CONVERSION_BRACKETS)},
            "stage_b_bases": [ids[b.label] for b in bases],
            "candidates": [
                {"id": ids[c.label], "label": c.label, "weights": c.weights, "is_ci": c.is_ci,
                 "stage": c.stage, "parent_id": ids.get(c.parent) if c.parent else None,
                 "policy": _policy_dict(c)}
                for c in cands
            ],
        },
        "engine": engine_out,
        "evaluator": {
            "rules": [{"rule": k, "label": v[0], "op": v[1],
                       "threshold": getattr(persona, {"volatility": "max_volatility",
                                                      "success": "min_success_probability",
                                                      "commodity": "max_commodity_weight",
                                                      "gold": "max_gold_weight",
                                                      "single_commodity": "max_single_commodity_weight"}[k])}
                      for k, v in RULE_LABELS.items()],
            "objective": f"Highest median after-tax wealth at age {h}",
            "fallback": fallback,
            "checks": checks,
            "ranking": ranking,
        },
        "recommendation": {
            "best_id": best_id,
            "ci_id": ci_id,
            "keep_current": best_c.is_ci,
            "actions": explanation["actions"],
            "explanation": explanation["why"],
            "could_change": explanation["could_change"],
            "advisor_notes": explanation["notes"],
        },
        "reference": {"states": public_table()},
    }
    if scen_meta is not None:
        trace["scenarios"] = scen_meta
    if milp_info is not None:
        trace["optimizer"]["milp"] = {k: v for k, v in milp_info.items()}
    if keep_objects:  # in-memory only (analysis.py pops it before anything is serialised)
        trace["_objects"] = {"candidates": {ids[c.label]: c for c in cands}, "products": products, "corr": corr,
                             "order": order, "prov": applied.prov if applied is not None else None}
    if applied is not None:  # opt-in only: the default (legacy) trace keeps its exact shape
        trace["cma"] = cma_block(applied)
        trace["provenance"] = applied.prov.to_dict()
        trace["provenance"]["synthetic_products"] = applied.synthetic_products
    return trace


def cma_block(applied) -> Dict[str, Any]:
    c = applied.cma
    return {"mode": c.mode if c else None, "window": list(c.window) if c else None,
            "covariance": c.cov_info if c else None, "products": applied.table,
            "assets": {a: {"mean_geometric": c.mean_geometric[a], "mean_arith": c.mean_arith[a], "vol": c.vol(a),
                           "detail": c.detail[a]} for a in c.assets} if c else {},
            "ranges": {a: list(r) for a, r in c.ranges.items()} if c else {}}


def _money(x: float) -> str:
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def _explain(persona: Persona, products: Dict[str, Product], best_id, ci_id, best_c: Candidate, eng, checks,
             ranking, fallback, h):
    best, ci = eng[best_id], eng[ci_id]
    why, could, actions, notes = [], [], [], []
    pol = best_c.policy

    # Actions
    if best_c.is_ci:
        actions.append("Keep the current holdings")
    else:
        actions.append(f"Rebalance every account to {best_c.label.split(' · ')[0]}")
    if pol.ss_claim_age != persona.ss_claim_age and persona.social_security_fra_benefit > 0:
        actions.append(f"Claim Social Security at {pol.ss_claim_age} instead of {persona.ss_claim_age}")
    if pol.db_election == "lump_sum":
        actions.append(f"Take the DB pension as a {_money(persona.db_pension.lump_sum)} lump sum at "
                       f"{persona.db_pension.start_age}, direct rollover to the IRA")
    elif persona.db_pension and persona.db_pension.lump_sum > 0 and persona.db_pension.start_age > persona.age:
        actions.append("Keep the DB pension as a lifetime annuity (decline the lump sum)")
    if pol.roth_conversion_bracket:
        actions.append(f"Convert IRA money to Roth each year from {max(persona.retirement_age, persona.age)} until RMDs start at "
                       f"{rmd_start_age(persona.age)}, up to the top of the {pol.roth_conversion_bracket:.0%} bracket")

    # Why
    if best_c.is_ci and best_id == ci_id:
        why.append("Keeping the current portfolio and plan scores best: no alternative beats it after switching costs.")
    else:
        if not best_c.is_ci:
            why.append(f"Switching costs {_money(best['switch']['total'])} ({_money(best['switch']['tax'])} tax, "
                       f"{_money(best['switch']['exit'])} exit/surrender charges).")
        d = best["median_at"][h] - ci["median_at"][h]
        why.append(f"Median after-tax wealth at {h} changes by {'+' if d >= 0 else ''}{_money(d)} vs today's plan "
                   f"({_money(ci['median_at'][h])} to {_money(best['median_at'][h])}).")
        why.append(f"Chance spending is met every year to {h}: {ci['success_probability']:.0%} to "
                   f"{best['success_probability']:.0%}.")
        dt = best["lifetime_tax"] - ci["lifetime_tax"]
        why.append(f"Lifetime taxes (median): {_money(ci['lifetime_tax'])} to {_money(best['lifetime_tax'])} "
                   f"({'+' if dt >= 0 else ''}{_money(dt)}).")
        why.append(f"Volatility: {ci['volatility']:.1%} to {best['volatility']:.1%} (limit {persona.max_volatility:.0%}).")
        be = checks[best_id]["breakeven_age"]
        if be:
            why.append(f"Ahead of the current plan (median) from age {be}.")
    if fallback:
        why.insert(0, f"No plan meets every limit. Best available plan reaches only {best['success_probability']:.0%} "
                      f"chance of meeting spending to {h} (target {persona.min_success_probability:.0%}). "
                      f"Consider lower spending or later retirement.")

    # Could change
    if len(ranking) > 1:
        gap = best["median_at"][h] - eng[ranking[1]]["median_at"][h]
        could.append(f"Runner-up is within {_money(abs(gap))} of median wealth at {h}; small changes in return "
                     f"assumptions could swap them.")
    could.append("Expected returns are model assumptions (the playbooks give risk, fees and tax rules, not returns).")
    could.append("Tax law changes: the OBBBA senior deduction ends after 2028, and state rules change every year.")
    could.append(f"Changing the risk limit ({persona.max_volatility:.0%}), success target "
                 f"({persona.min_success_probability:.0%}) or commodity caps changes which plans are allowed.")

    # Advisor notes (playbook rules that need a human)
    sold_rows = [r for r in best["switch"]["by_product"] if r["sold"] > 0]
    if any(products[r["product_id"]].exit_charge > 0.02 and products[r["product_id"]].asset_class == "balanced"
           for r in sold_rows):
        notes.append({"title": "Annuity surrender charge",
                      "text": "Selling the annuity triggers its surrender charge. Check the contract's schedule: charges "
                              "often fall to 0 over 6-10 years, so waiting or a 1035 exchange may cost less.",
                      "source": "Pension playbook: Switching cost"})
    if not best_c.is_ci or pol.db_election == "lump_sum":
        notes.append({"title": "Document best interest (Reg BI / PTE 2020-02)",
                      "text": "Record why this change is in the client's best interest: compare fees, services, "
                              "investment options and lost protections (ERISA creditor protection, rule of 55, plan loans).",
                      "source": "Pension playbook: Advisor conduct rules; FINRA RN 13-45"})
    if pol.db_election == "lump_sum":
        notes.append({"title": "DB lump sum",
                      "text": "Use a direct trustee-to-trustee rollover: a check to the client carries 20% mandatory "
                              "withholding. The lump sum gives up lifetime income and the PBGC guarantee; longevity and "
                              "investment risk move to the client. With rates near 6% lump sums are smaller.",
                      "source": "Pension playbook: Switching cost, Return-maximising strategy #9"})
    if pol.roth_conversion_bracket:
        notes.append({"title": "Roth conversions",
                      "text": "Each conversion has its own 5-year clock for the penalty; no recharacterisation since 2018. "
                              "Conversion income can raise Medicare IRMAA premiums two years later (age 63+).",
                      "source": "Pension playbook: Roth-specific rules, Social Security taxation"})
    if 55 <= persona.retirement_age < 60 and any(h_.account == "trad_401k" for h_ in persona.current_portfolio):
        notes.append({"title": "Rule of 55",
                      "text": "Retiring at 55-59: keep money in the 401(k) until 59 1/2. Rolling it to an IRA first "
                              "loses penalty-free access.",
                      "source": "Pension playbook: Expiration and reinvestment"})
    wanted = persona.annual_401k_contribution
    limit = deferral_limit(persona.age)
    if wanted > limit and persona.age < persona.retirement_age:
        notes.append({"title": "401(k) contribution above the limit",
                      "text": f"{_money(wanted)} requested; the 2026 limit at age {persona.age} is {_money(limit)}. "
                              f"The model caps it.",
                      "source": "Pension playbook: 2026 contribution limits"})
    taxable = persona.account_totals()["taxable"]
    if taxable < 0.5 * persona.annual_spending_real:
        notes.append({"title": "Liquidity outside retirement accounts",
                      "text": f"Taxable assets ({_money(taxable)}) are below 6 months of spending. The playbook keeps "
                              f"6-12 months outside pension wrappers.",
                      "source": "Pension playbook: Max weightage"})
    w = best_c.weights if not best_c.is_ci else persona.current_weights()
    if any(products[p].tax_class == "sec1256" and v > 0 for p, v in w.items()):
        notes.append({"title": "K-1 commodity pool",
                      "text": "The crude oil fund issues a Schedule K-1 (often in March) and is taxed every year even "
                              "without selling. Prefer it inside an IRA; never hold leveraged/inverse versions long term.",
                      "source": "Commodities playbook: Ways to invest, Taxation"})
    if any(products[p].tax_class == "collectible" and v > 0 for p, v in w.items()) and taxable > 0:
        notes.append({"title": "Gold in a taxable account",
                      "text": "Physical gold ETFs are taxed as collectibles (up to 28%) when sold at a gain.",
                      "source": "Commodities playbook: Taxation"})
    st = STATES[persona.state]
    notes.append({"title": f"State: {st['name']}", "text": st["note"],
                  "source": "Pension playbook: State-wise taxation"})
    notes.append({"title": "RMDs",
                  "text": f"Required minimum distributions start at {rmd_start_age(persona.age)}. Missing one costs a "
                          f"25% excise tax (10% if fixed promptly). QCDs from 70 1/2 count toward the RMD.",
                  "source": "Pension playbook: RMD mechanics"})
    return {"why": why, "could_change": could, "actions": actions, "notes": notes}
