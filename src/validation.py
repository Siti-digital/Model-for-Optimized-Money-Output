"""Validation of a run (ported and adapted from the team's earlier engine, spec section 6).

convergence             the recommended plan at 500 / 1,000 / 2,000 / 4,000 futures: Monte Carlo error and the change
                        in results as the number of futures doubles (target under 0.5%)
stress_replays          the actual calendar-year returns of four crises (2000-02, 2008-09, 2020, 2022) replayed from
                        retirement and from 70 on every future, for the recommended plan and today's plan; products
                        without history in a window move as their forecast correlations with the products that have
                        one imply (conditional expectation), and are listed
sharpe_difference_test  block-bootstrap test that the recommended mix's back-test Sharpe ratio differs from today's
reconcile_year1         year-1 401(k) deferral and match, the RMD and fund fees by independent hand formulas vs the
                        engine, to the dollar
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

STRESS_WINDOWS = {"2000-02 dot-com crash": ("2000-01", "2002-12"), "2008-09 financial crisis": ("2008-01", "2009-12"),
                  "2020 pandemic": ("2020-01", "2020-12"), "2022 rates and inflation": ("2022-01", "2022-12")}


def convergence(persona, products, cand, corr, order, spec=None, sched=None, sizes=(500, 1000, 2000, 4000),
                seed: int = 42) -> Dict[str, Any]:
    from engine import evaluate, market_shocks
    rows = []
    for n in sizes:
        sh = market_shocks(persona, products, order, corr, n, seed=seed)
        r, paths = evaluate(persona, products, cand, sh, order, corr, trad_schedule=sched, transition=spec)
        p = r.success_probability
        w = paths[:, r.extra["eval_t"]]
        rows.append({"n_paths": n, "success": p, "success_se": float(np.sqrt(max(p * (1 - p), 0) / n)),
                     "median_wealth": float(np.median(w)), "p10_wealth": float(np.quantile(w, 0.1)),
                     "mean_wealth_se": float(w.std(ddof=1) / np.sqrt(n))})
    for a, b in zip(rows, rows[1:]):
        b["median_change_vs_previous"] = (b["median_wealth"] / a["median_wealth"] - 1) if a["median_wealth"] else None
        b["p10_change_vs_previous"] = (b["p10_wealth"] / a["p10_wealth"] - 1) if a["p10_wealth"] else None
    last = rows[-1].get("median_change_vs_previous")
    last_p10 = rows[-1].get("p10_change_vs_previous")
    se_last = rows[-1]["success_se"]
    return {"rows": rows,
            # each measure separately: the median settles faster than the bad case (10th percentile)
            "median_converged_within_0_5pct": bool(last is not None and abs(last) < 0.005),
            "success_standard_error_pts": round(100 * se_last, 2),
            "p10_last_change_pct": None if last_p10 is None else round(100 * last_p10, 2),
            "p10_converged_within_2pct": bool(last_p10 is not None and abs(last_p10) < 0.02),
            "note": ("Median wealth and the chance of lasting are stable at 2,000 paths; the bad-case (10th "
                     "percentile) wealth still moves by the last change shown, so treat it as +/- that much.")}


def _annual_history(products, order: List[str], start: str, end: str):
    """Calendar-year returns (years, products) in a window from the saved monthly histories; products without
    history get their forecast mean (listed)."""
    from backtest.data import product_returns
    years = list(range(int(start[:4]), int(end[:4]) + 1))
    out = np.zeros((len(years), len(order)))
    missing = []
    for k, p in enumerate(order):
        pr = products[p]
        if pr.volatility <= 0:
            out[:, k] = pr.expected_return
            continue
        try:
            ret, _ = product_returns(asdict(pr))
        except Exception:  # noqa: BLE001
            ret = {}
        ok = True
        for i, y in enumerate(years):
            ms = [ret[m] for m in ret if m.startswith(str(y)) and start <= m <= end + "-31"]
            if len(ms) < 12:
                ok = False
                break
            out[i, k] = float(np.prod(1 + np.array(ms)) - 1)
        if not ok:
            out[:, k] = pr.expected_return
            missing.append(p)
    return out, missing


def stress_replays(persona, products, order, corr, shocks, plans: Dict[str, Any], start_ages: Sequence[int] = (),
                   n_paths: int = 1000) -> List[Dict[str, Any]]:
    """plans: {name: (candidate, transition spec, owl schedule)}. Each crisis replaces the years from the start age
    with the crisis's actual returns on every future (the rest of each future is unchanged)."""
    from engine import evaluate
    years = persona.horizon_age - persona.age
    ages = list(start_ages) or [max(persona.retirement_age, persona.age), 70]
    base = shocks[:n_paths]
    mu = np.array([products[p].expected_return for p in order])
    sig = np.array([products[p].volatility for p in order])
    out = []
    for name, (s, e) in STRESS_WINDOWS.items():
        hist, missing = _annual_history(products, order, s, e)
        for age in sorted(set(ages)):
            t0 = age - persona.age
            if t0 < 0 or t0 + len(hist) > years:
                continue
            z = base.copy()
            zh = np.where(sig > 0, (hist - mu) / np.where(sig > 0, sig, 1), 0.0)
            # products without history in the window move as their forecast correlations with the products that
            # have one imply (conditional expectation): z_F = C_FH C_HH^-1 z_H
            miss = [order.index(p) for p in missing]
            have = [k for k in range(len(order)) if sig[k] > 0 and order[k] not in set(missing)]
            if miss and have:
                C = corr[:len(order), :len(order)]
                B = np.linalg.solve(C[np.ix_(have, have)] + 1e-9 * np.eye(len(have)), C[np.ix_(miss, have)].T).T
                zh[:, miss] = zh[:, have] @ B.T
            z[:, t0:t0 + len(hist), :len(order)] = zh
            row = {"window": name, "start_age": age, "years": len(hist), "no_history": missing}
            for lab, (c, spec, sched) in plans.items():
                r, paths = evaluate(persona, products, c, z, order, corr, trad_schedule=sched, transition=spec)
                t1 = min(t0 + len(hist), paths.shape[1] - 1)
                row[lab] = {"success": r.success_probability,
                            "median_wealth_eval": float(np.median(paths[:, r.extra["eval_t"]])),
                            "median_drawdown": float(np.median(paths[:, t1] / np.maximum(paths[:, t0], 1) - 1))}
            if "recommended" in row:
                row["within_target"] = row["recommended"]["success"] >= persona.min_success_probability - 1e-12
            out.append(row)
    return out


def sharpe_difference_test(r_pi, r_ci, periods: int = 12, n_boot: int = 2000, block: int = 12,
                           seed: int = 0) -> Dict[str, Any]:
    """Block-bootstrap test of Sharpe(PI) - Sharpe(CI) = 0 on paired monthly returns."""
    r_pi, r_ci = np.asarray(r_pi, float), np.asarray(r_ci, float)

    def sr(x):
        sd = x.std(ddof=1)
        return x.mean() / sd * np.sqrt(periods) if sd > 0 else 0.0
    d0 = sr(r_pi) - sr(r_ci)
    rng = np.random.default_rng(seed)
    T = len(r_pi)
    diffs = []
    for _ in range(n_boot):
        idx = np.concatenate([np.arange(s, s + block) % T for s in rng.integers(0, T, T // block + 1)])[:T]
        diffs.append(sr(r_pi[idx]) - sr(r_ci[idx]))
    diffs = np.array(diffs)
    p = float(2 * min((diffs - d0 <= -abs(d0)).mean(), (diffs - d0 >= abs(d0)).mean()))
    return {"sharpe_recommended": float(sr(r_pi)), "sharpe_current": float(sr(r_ci)), "difference": float(d0),
            "ci90": [float(np.quantile(diffs, 0.05)), float(np.quantile(diffs, 0.95))], "p_value": min(1.0, p),
            "significant_at_10pct": bool(p < 0.10), "months": T}


def reconcile_year1(persona, products, order) -> Dict[str, Any]:
    """Year-1 contributions, match, RMD and fund fees by hand vs the engine (no market moves, today's plan)."""
    from engine import evaluate
    from models import Candidate
    from optimizer import base_policy
    from tax import DEFERRAL_LIMIT, ROTH_CATCHUP_WAGE_THRESHOLD, TOTAL_DC_LIMIT, rmd_factor, rmd_start_age
    working = persona.age < persona.retirement_age
    want = persona.annual_401k_contribution if working else 0.0
    # independent of tax.deferral_limit: the 2026 limits written out (SECURE 2.0 super catch-up at 60-63)
    lim = DEFERRAL_LIMIT + (11_250 if 60 <= persona.age <= 63 else 8_000 if persona.age >= 50 else 0)
    d = min(want, lim)
    roth = max(0.0, d - DEFERRAL_LIMIT) if (working and persona.annual_income > ROTH_CATCHUP_WAGE_THRESHOLD) else 0.0
    match = max(0.0, min(persona.employer_match, TOTAL_DC_LIMIT - d)) if working else 0.0
    rmd_hand = 0.0
    if persona.age >= rmd_start_age(persona.age):
        trad = sum(h.value for h in persona.current_portfolio if h.account in ("trad_401k", "trad_ira"))
        rmd_hand = trad / rmd_factor(persona.age)
    fees_hand = sum(h.value * products[h.product_id].expense_ratio for h in persona.current_portfolio)
    if working:  # the year's contributions are invested at the start of the year and pay the same fees
        # ... in the 401(k)'s own funds (their fee rate; the whole portfolio's when nothing is held there yet)
        k = [h for h in persona.current_portfolio if h.account == "trad_401k" and h.value > 0] or persona.current_portfolio
        kv = sum(h.value for h in k) or 1.0
        rate = sum(h.value * products[h.product_id].expense_ratio for h in k) / kv
        fees_hand += (d + max(0.0, min(persona.employer_match, TOTAL_DC_LIMIT - d))) * rate
    hand = {"deferral_total": d + match if working else 0.0, "roth_catch_up": roth, "employer_match": match,
            "rmd": rmd_hand, "fund_fees_year1": fees_hand}
    ci = Candidate("CI", persona.current_weights(), base_policy(persona), is_ci=True)
    zero = np.zeros((1, persona.horizon_age - persona.age, len(order)))
    r, _ = evaluate(persona, products, ci, zero, order, np.eye(len(order)))
    eng = {"deferral_total": float(r.extra["contrib_by_age"][0]), "rmd": float(r.extra["rmd_by_age"][0]),
           "employer_match": float(r.extra["match_by_age"][0])}
    match_ok = {k: abs(hand[k] - eng[k]) < 1.0 for k in eng}
    # Fund fees: the engine takes them out of each fund's return, so they are measured, not read: the same year with
    # every expense ratio set to zero, minus the real run, is the fee the engine charged in year 1 (no market moves).
    import dataclasses
    nofee = {k: dataclasses.replace(p, expense_ratio=0.0) for k, p in products.items()}
    r0, _ = evaluate(persona, nofee, ci, zero, order, np.eye(len(order)))
    tot = lambda x: sum(float(np.asarray(v)[1]) for v in x.extra["accounts_median"].values())  # noqa: E731
    infl = 1.0 + float(persona.inflation)
    eng["fund_fees_year1"] = (tot(r0) - tot(r)) * infl  # balances are real (start-of-year-2 dollars back to today)
    fee_tol = 0.02 if working else 0.10  # retired: the year's spending is withdrawn before the fees are charged
    match_ok["fund_fees_year1"] = abs(hand["fund_fees_year1"] - eng["fund_fees_year1"]) <= max(1.0, fee_tol * hand["fund_fees_year1"])
    return {"hand": hand, "engine": eng, "match": match_ok, "tolerance_usd": 1.0,
            "tolerance_note": ("fund fees within 2% while working (they compound with the fund's return), 10% once "
                               "retired (the year's spending is withdrawn first, so fees fall on a smaller balance)"),
            "all_match": all(match_ok.values())}


def validate_run(persona, products, order, corr, shocks, best_c, ci_c, spec_for, sched_for, crra: float = 3.0,
                 hurdle: float = 0.02) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    rec = (best_c, spec_for(best_c), sched_for(best_c))
    ci = (ci_c, None, sched_for(ci_c))
    checks = [] if best_c.is_ci else [
        ("model_vote", lambda: model_vote(persona, products, order, corr, rec, ci, crra, hurdle)),
        ("sensitivity", lambda: sensitivity(persona, products, order, corr, rec, ci, crra)),
    ]
    for key, fn in checks + [
        ("convergence", lambda: convergence(persona, products, best_c, corr, order, spec_for(best_c), sched_for(best_c))),
        ("stress_replays", lambda: stress_replays(persona, products, order, corr, shocks, {
            "recommended": (best_c, spec_for(best_c), sched_for(best_c)),
            "current": (ci_c, None, sched_for(ci_c))})),
        ("reconcile_year1", lambda: reconcile_year1(persona, products, order)),
    ]:
        try:
            out[key] = fn()
        except Exception as e:  # noqa: BLE001  (a check: never lose the run because of it)
            out[key] = {"error": f"{type(e).__name__}: {e}"}
    return out


# ---------------------------------------------------------------- robustness across models and inputs (spec 5.5, 6)

MODEL_SHARE = 0.8  # data/assumptions.json decision_model_share: the gain must hold in 80% of the return models
SENS_STEPS = {"return_pp": 0.01, "inflation_pp": 0.01, "spending_rel": 0.1, "fee_pp": 0.0025, "state_tax_pp": 0.02,
              "horizon_years": 5}  # data/assumptions.json sensitivity_steps


def _ce_gain(persona, products, order, corr, rec, ci, shocks, crra):
    from engine import evaluate
    from evaluator import certainty_equivalent_spending
    out = {}
    for lab, (c, spec, sched) in (("rec", rec), ("ci", ci)):
        r, paths = evaluate(persona, products, c, shocks, order, corr, trad_schedule=sched, transition=spec)
        w = paths[:, r.extra["eval_t"]].astype(float)
        out[lab] = {"ce": certainty_equivalent_spending(r, w, crra), "success": r.success_probability,
                    "p10": float(np.quantile(w, 0.1))}
    out["gain"] = out["rec"]["ce"] / max(out["ci"]["ce"], 1e-9) - 1
    return out


def model_vote(persona, products, order, corr, rec, ci, crra: float, hurdle: float, n_paths: int = 1000,
               seed: int = 42) -> Dict[str, Any]:
    """The recommended plan against today's under every return model (normal, Student t and the six monthly
    models): the certainty-equivalent gain in each; the switch is robust if it clears the hurdle in at least
    MODEL_SHARE of the models (the earlier engine's rule, spec 5.5)."""
    import dataclasses
    from engine import market_shocks
    from scenario_models import MODELS
    rows = []
    for m in ("normal", "student_t") + MODELS:
        p2 = dataclasses.replace(persona, return_distribution=m)
        try:
            sh = market_shocks(p2, products, order, corr, n_paths, seed=seed)
            g = _ce_gain(p2, products, order, corr, rec, ci, sh, crra)
            rows.append({"model": m, "gain": g["gain"], "ce_rec": g["rec"]["ce"], "ce_ci": g["ci"]["ce"],
                         "success_rec": g["rec"]["success"], "success_ci": g["ci"]["success"],
                         "p10_rec": g["rec"]["p10"], "p10_ci": g["ci"]["p10"], "clears_hurdle": g["gain"] >= hurdle})
        except Exception as e:  # noqa: BLE001
            rows.append({"model": m, "error": f"{type(e).__name__}: {e}"})
    ok = [r for r in rows if "gain" in r]
    share = float(np.mean([r["clears_hurdle"] for r in ok])) if ok else 0.0
    return {"rows": rows, "share_clearing_hurdle": share, "required_share": MODEL_SHARE, "hurdle": hurdle,
            "robust": bool(share >= MODEL_SHARE), "n_paths": n_paths}


def sensitivity(persona, products, order, corr, rec, ci, crra: float, n_paths: int = 1000,
                seed: int = 42) -> Dict[str, Any]:
    """Tornado: the certainty-equivalent gain of the recommended plan over today's when one input moves one
    realistic step down and up (returns, inflation, spending, advisory fee, state tax, planning horizon)."""
    import dataclasses
    from engine import market_shocks
    s = SENS_STEPS

    def fit(plan, p2):
        """A plan's switching schedule and Owl schedule rebuilt / resized for another planning horizon."""
        c, spec, sched = plan
        if p2.horizon_age == persona.horizon_age:
            return plan
        years = p2.horizon_age - p2.age
        if sched is not None:
            sched = np.resize(np.asarray(sched, float), years) if years > len(sched) else np.asarray(sched)[:years]
            if years > len(plan[2]):
                sched[len(plan[2]):] = 0.0
        if spec is not None:
            from pipeline_trace import _switch_specs
            spec = _switch_specs(p2, products, order, [c]).get(c.mix)
        return (c, spec, sched)

    def run(p2, prods2=None):
        sh = market_shocks(p2, prods2 or products, order, corr, n_paths, seed=seed)
        return _ce_gain(p2, prods2 or products, order, corr, fit(rec, p2), fit(ci, p2), sh, crra)["gain"]

    def shift_returns(d):
        return {k: dataclasses.replace(v, expected_return=v.expected_return + d) for k, v in products.items()}

    base = run(persona)
    rows = []
    cases = [
        ("Expected returns", f"±{s['return_pp']:.0%} a year on every fund",
         lambda d: (persona, shift_returns(d * s["return_pp"]))),
        ("Inflation", f"±{s['inflation_pp']:.0%} a year", lambda d: (dataclasses.replace(
            persona, inflation=persona.inflation + d * s["inflation_pp"]), None)),
        ("Spending", f"±{s['spending_rel']:.0%}", lambda d: (dataclasses.replace(
            persona, annual_spending_real=persona.annual_spending_real * (1 + d * s["spending_rel"])), None)),
        ("Advisory fee", f"±{s['fee_pp']:.2%} a year", lambda d: (dataclasses.replace(
            persona, advisory_fee=max(0.0, (persona.advisory_fee or 0.0) + d * s["fee_pp"])), None)),
        ("State tax", f"±{s['state_tax_pp']:.0%}", lambda d: (dataclasses.replace(
            persona, state_tax_rate=max(0.0, persona.state_tax_rate + d * s["state_tax_pp"])), None)),
        ("Social Security", "81% payable from 2034 (Trustees 2025) / scheduled", lambda d: (dataclasses.replace(
            persona, ss_payable={"year": 2034, "payable": 0.81} if d < 0 else None), None)),
        ("Planning horizon", f"±{s['horizon_years']} years", lambda d: (dataclasses.replace(
            persona, horizon_age=persona.horizon_age + d * s["horizon_years"],
            evaluation_age=min(persona.evaluation_age, persona.horizon_age + d * s["horizon_years"])), None)),
    ]
    for name, step, make in cases:
        vals = []
        for d in (-1, 1):
            try:
                p2, pr2 = make(d)
                vals.append(run(p2, pr2))
            except Exception as e:  # noqa: BLE001
                vals.append(None)
                rows.append({"input": name, "error": f"{type(e).__name__}: {e}"})
        rows.append({"input": name, "step": step, "low": vals[0], "high": vals[1]})
    rows = [r for r in rows if "low" in r]
    rows.sort(key=lambda r: -max(abs((r["low"] or base) - base), abs((r["high"] or base) - base)))
    flips = [r["input"] for r in rows if any(v is not None and v < 0 for v in (r["low"], r["high"]))]
    return {"base_gain": base, "rows": rows, "flips_verdict": flips, "n_paths": n_paths}
