"""Builds a full decision trace of one pipeline run, for the UI.

Pipeline (industry-aligned):
  1 client profile -> 2 market assumptions -> 3 efficient mixes -> 4 mixes x retirement choices
  -> 5 switching cost -> 6 Monte Carlo -> 7 evaluator -> 8 recommendation (with stress test and suitability)
Every stage records what it received, what it decided and why.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Tuple, Any, Dict, List, Optional, Sequence

import numpy as np

from engine import client_rates, correlation_matrix, evaluate, make_shocks, market_shocks
from evaluator import RULE_TEXT, EvalConfig, exposures, evaluate_all
from candidates import build_candidates, stats as mix_stats
from location import locate
from models import ACCOUNT_LABELS, ACCOUNTS, Candidate, Persona, Product, persona_from_dict, product_from_dict
from optimizer import CI_LABEL, SLEEVES, grid_mixes, label_for, plan_list, policies, policy_options
from risk import apply_risk_profile
from states import STATES, public_table
from tax import COMMODITY_GUIDELINE, EQUITY_GUIDELINE, deferral_limit, guideline, rmd_start_age, rules_summary

ROOT = Path(__file__).resolve().parent.parent
STRESS_PATH = ROOT / "data" / "stress.json"
MIX_METHODS = ("frontier", "grid")

ASSUMPTIONS = [
    "Expected returns and volatilities are the median across 11 firms' published capital market assumptions "
    "(data/cma.json J.P. Morgan 2027 LTCMA + data/cma_providers/), converted to arithmetic nominal USD; volatility "
    "falls back to J.P. Morgan where fewer than 3 firms publish one; correlations are J.P. Morgan's. Applies to "
    "every product mapped to an asset class; fund fees are subtracted.",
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
    "Sales inside 401(k)/IRA/Roth are tax-free; switching out of taxable holdings pays tax by product type: long-term "
    "gains, collectible rate (up to 28%) for physical gold, nothing extra for marked-to-market futures funds.",
    "Every account is rebalanced to the plan's mix each year. In the taxable account the gain on what is sold is taxed "
    "at long-term rates (average cost basis); losses are not harvested.",
    "In taxable accounts, bond interest and 1940-Act commodity fund payouts are taxed yearly as ordinary income; "
    "K-1 futures pools are marked to market yearly (60% long / 40% short).",
    "Medicare IRMAA from 65 uses the 2026 CMS tiers on MAGI from two years earlier (both spouses when married), "
    "paid from the portfolio like spending. Thresholds treated as inflation-indexed.",
    "Returns are normal draws, correlated with the CMA correlation matrix; inflation is fixed at the persona's rate.",
    "Spending is after tax; withdrawals come from taxable, then 401(k), then IRA, then Roth. Roth withdrawals assumed tax-free.",
    "Wealth is after tax: pre-tax balances are reduced by the heirs' tax rate; taxable accounts get a stepped-up basis at death.",
    "DB pension is a private-sector pension, paid in fixed dollars unless COLA is ticked. A lump sum is rolled directly to the IRA.",
    "All plans use the same random market paths, so differences come from the plan, not luck. Figures are in today's dollars.",
]

RULE_LABELS = {
    "volatility": ("Risk within the profile's cap", "<="),
    "success": ("Spending met every year", ">="),
    "equity": ("Equity inside the profile's range", "in"),
    "commodity": ("Commodities cap", "<="),
    "gold": ("Gold cap", "<="),
    "single_commodity": ("Single-commodity cap", "<="),
}


_SIM: Dict[str, Any] = {}  # read by forked workers


def feasible_equity_share(products: Dict[str, Product], max_vol: float, overrides=None) -> Optional[float]:
    """Stock share e of an EQ / BD mix whose volatility equals max_vol (the largest share the cap allows for that
    pair; a broader mix can do slightly better, so this is conservative). None if the products are missing."""
    eq, bd = products.get("EQ"), products.get("BD")
    if eq is None or bd is None:
        return None
    rho = float(correlation_matrix({"EQ": eq, "BD": bd}, ["EQ", "BD"], overrides)[0, 1])
    se, sb = eq.volatility, bd.volatility
    grid = np.linspace(0.0, 1.0, 1001)
    vol = np.sqrt(grid ** 2 * se ** 2 + (1 - grid) ** 2 * sb ** 2 + 2 * grid * (1 - grid) * rho * se * sb)
    ok = grid[vol <= max_vol + 1e-12]
    return float(ok.max()) if len(ok) else 0.0


def _switch_specs(persona, products, order, cands) -> Dict[str, Any]:
    """One exact 'switch everything now' transition per mix (glide paths included)."""
    from transition.costs import cannot_move
    from transition.ledger import Plan, Sale, build_spec, excess
    out: Dict[str, Any] = {}
    years = persona.horizon_age - persona.age
    for c in cands:
        if c.is_ci or c.mix in out:
            continue
        plans = {i: Plan("switch_now", [Sale(0, excess(persona, h, c.weights, products))])
                 for i, h in enumerate(persona.current_portfolio) if not cannot_move(h, products[h.product_id])}
        spec, hcost = build_spec(persona, products, order, c.weights, plans, years, c.glide)
        spec.rows = _trade_rows(persona, products, c.weights, spec, hcost)
        out[c.mix] = spec
    return out


def _trade_rows(persona, products, weights, spec, hcost) -> List[Dict[str, Any]]:
    """The trade table per account and product (now, target, sell / buy, gain share, tax, exit), from the exact
    ledger costs, in the layout the Engine screen shows."""
    from location import account_targets
    at = account_targets(weights, persona, products)
    totals = persona.account_totals()
    rows: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def row(a, pid):
        return rows.setdefault((a, pid), {"account": a, "product_id": pid, "current_value": 0.0, "basis": 0.0,
                                         "sold": 0.0, "tax": 0.0, "exit": 0.0})
    for i, h in enumerate(persona.current_portfolio):
        r = row(h.account, h.product_id)
        r["current_value"] += h.value
        r["basis"] += h.cost_basis
        r["sold"] += sum(x["sold"] for x in spec.rows if x["t"] == 0 and x["holding"] == f"{h.account}:{h.product_id}") \
            / max(1, sum(1 for y in persona.current_portfolio if y.account == h.account and y.product_id == h.product_id))
        c = hcost.get(i, {})
        r["tax"] += c.get("tax", 0.0) + c.get("irmaa", 0.0) + c.get("aca", 0.0)
        r["exit"] += c.get("exit", 0.0) + c.get("load", 0.0)
    for a, mix in at.items():
        for pid, w in mix.items():
            row(a, pid)
    out = []
    for (a, pid), r in rows.items():
        target = at.get(a, {}).get(pid, 0.0) * totals[a]
        cur = r["current_value"]
        gf = max(0.0, (cur - r["basis"]) / cur) if (a == "taxable" and cur > 0) else 0.0
        realised = r["sold"] * gf
        out.append({"account": a, "product_id": pid, "current_value": cur, "target_value_before_costs": target,
                    "sold": r["sold"], "bought": max(0.0, target - (cur - r["sold"])), "gain_fraction": gf,
                    "tax_rate": (r["tax"] / realised) if realised > 1 else 0.0, "tax": r["tax"], "exit": r["exit"]})
    out.sort(key=lambda x: (x["account"], -x["current_value"]))
    return out


def _sim_one(i: int):
    g = _SIM
    c = g["cands"][i]
    spec = None if c.is_ci else g["specs"].get(c.mix)
    r, p = evaluate(g["persona"], g["products"], c, g["shocks"], g["order"], g["corr"], trad_schedule=g["sched_for"](c),
                    transition=spec)
    return i, r, p.astype(np.float32)


# ---------------------------------------------------------------- progress (for start-then-poll runs)

STAGES = [
    ("profile", "Reading the client profile and risk limits"),
    ("candidates", "Building candidate portfolios (frontier, house models, glide paths, mean-CVaR)"),
    ("plans", "Combining each mix with the retirement choices"),
    ("costs", "Pricing the switch from today's holdings, lot by lot"),
    ("simulate", "Simulating every plan on the same market futures"),
    ("evaluate", "Ranking the plans (limits, noise check, retain hurdle)"),
    ("confirm", "Re-checking the winner on fresh futures"),
    ("stability", "Testing the winner against other forecasts"),
    ("risk", "Risk metrics and the highest sustainable spending"),
    ("validation", "Market-model vote, sensitivity and four crisis replays"),
    ("stress", "2008 stress test"),
    ("ledger", "Planning the move holding by holding"),
    ("backtest", "Back-testing on real market history"),
    ("report", "Writing the recommendation and client report"),
]
PROGRESS = None  # set by the API for a run: callable(dict) receiving each stage change and simulation counts


def _progress(stage: str, **extra) -> None:
    if PROGRESS is None:
        return
    keys = [k for k, _ in STAGES]
    i = keys.index(stage) if stage in keys else 0
    try:
        PROGRESS({"stage": stage, "label": dict(STAGES)[stage], "step": i + 1, "of": len(STAGES), **extra})
    except Exception:  # noqa: BLE001
        pass


def _simulate_all(persona, products, cands, shocks, order, corr, sched_for, specs=None, report: bool = False):
    """Simulate every plan; in parallel over MOMO_SOLVER_WORKERS processes (fork) when there are many.
    report: send progress (plans done of total) while simulating."""
    import multiprocessing as mp  # noqa: F401
    import os
    workers = int(os.environ.get("MOMO_SOLVER_WORKERS", str(min(8, os.cpu_count() or 1))))
    _SIM.update(persona=persona, products=products, cands=cands, shocks=shocks, order=order, corr=corr,
                sched_for=sched_for, specs=specs or {})
    out = None
    if workers > 1 and len(cands) > 40:
        from forksafe import fork_pool
        try:
            with fork_pool(workers) as pool:
                out = []
                n = len(cands)
                for x in pool.imap_unordered(_sim_one, range(n), chunksize=max(1, n // (workers * 12))):
                    out.append(x)
                    if report and (len(out) % 20 == 0 or len(out) == n):
                        _progress("simulate", done=len(out), total=n)
        except Exception:  # noqa: BLE001  (no fork here, or the pool failed): one after another
            out = None
    if out is None:
        out = [_sim_one(i) for i in range(len(cands))]
    out.sort(key=lambda x: x[0])
    results = [r for _, r, _ in out]
    paths = {cands[i].label: p for i, _, p in out}  # float32: about $1 precision on $1M, half the memory
    return results, paths


def _retirement_choices(persona: Persona) -> Dict[str, Any]:
    """Why these claiming ages and pension forms are in the grid (src/social_security.py, src/pension.py, src/aca.py)."""
    out: Dict[str, Any] = {"couple": persona.spouse is not None,
                           "survivor_spending_share": persona.survivor_spending_share}
    try:
        from social_security import claiming_options
        co = claiming_options(persona)
        out["claiming"] = {"rate": co["rate"], "rate_source": co["rate_source"], "own": co["own"],
                           "chosen": co["pairs"], "top": co["scored"][:8], "n_scored": len(co["scored"])}
    except Exception as e:  # noqa: BLE001
        out["claiming"] = {"error": str(e)}
    if persona.db_pension:
        from pension import options_for_grid
        out["pension"] = options_for_grid(persona)
    if persona.retirement_age < 65 and persona.pre_medicare_coverage == "aca":
        from aca import rules
        r = rules()
        out["aca"] = {"years": [persona.retirement_age, 65], "benchmark_source": r["benchmark_premium"]["source"],
                      "table_source": r["applicable_percentage"]["source"], "own_quote": persona.aca_benchmark_annual,
                      "conversion_cap": persona.conversion_aca_cap}
    out["conversion_irmaa_cap"] = persona.conversion_irmaa_cap
    return out


def _compact(x: Any) -> Any:
    """Round the per-plan results for transport: money to whole dollars, small numbers (shares, rates) to 5
    decimals. The full-precision numbers stay in the engine; only the JSON gets shorter (about half)."""
    if isinstance(x, float):
        if x != x or x in (float("inf"), float("-inf")):
            return x
        return round(x) if abs(x) >= 100 else round(x, 5)
    if isinstance(x, dict):
        return {k: _compact(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_compact(v) for v in x]
    return x


# the chosen transition's engine spec per recommended plan label (for re-simulating it, e.g. scripts/make_results.py)
TRANSITION_SPECS: Dict[str, Any] = {}


def products_from_list(items: List[Dict[str, Any]]) -> Dict[str, Product]:
    return {p["id"]: product_from_dict(p) for p in items}


__all__ = ["build_trace", "persona_from_dict", "products_from_list"]


def _policy_dict(c: Candidate) -> Dict[str, Any]:
    p = c.policy
    return {"ss_claim_age": p.ss_claim_age, "spouse_ss_claim_age": p.spouse_ss_claim_age, "db_election": p.db_election,
            "roth_conversion_bracket": p.roth_conversion_bracket, "withdrawal": p.withdrawal,
            "annuity_share": p.annuity_share, "text": p.describe()}


def wilson(p: float, n: int, z: float = 1.96) -> List[float]:
    """95% confidence interval for a success rate estimated from n simulated futures."""
    if n <= 0:
        return [p, p]
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [float(max(0.0, c - h)), float(min(1.0, c + h))]


# ---------------------------------------------------------------- stress test

def _load_stress() -> Optional[Dict[str, Any]]:
    if not STRESS_PATH.exists():
        return None
    return json.loads(STRESS_PATH.read_text())["scenarios"][0] | {"verified": json.loads(STRESS_PATH.read_text()).get("verified", False)}


def _stress_shocks(persona: Persona, products: Dict[str, Product], order: List[str], shocks: np.ndarray,
                   scenario: Dict[str, Any]) -> np.ndarray:
    """Same random futures, but the first retirement years replay the historical scenario on every path."""
    z = shocks.copy()
    t0 = max(0, persona.retirement_age - persona.age)
    rets = scenario["returns"]
    for k in range(len(scenario["years"])):
        t = t0 + k
        if t >= z.shape[1]:
            break
        for i, pid in enumerate(order):
            p = products[pid]
            if p.single_commodity:
                h = rets["single_commodity"][k]
            elif p.asset_class == "balanced":
                h = 0.6 * rets["equity"][k] + 0.4 * rets["bond"][k]
            else:
                h = rets.get(p.asset_class, rets["equity"])[k]
            # engine return = (expected - fee) + vol * z; target = historical - fee
            z[:, t, i] = (h - p.expected_return) / p.volatility if p.volatility > 0 else 0.0
    return z


def _eval_cfg(persona: Persona, evaluator: Optional[Dict[str, Any]]) -> EvalConfig:
    """Evaluator settings; risk aversion from the client (src/risk.crra_for) unless the run sets it."""
    from risk import crra_for
    d = dict(evaluator or {})
    d.setdefault("crra", crra_for(persona))
    return EvalConfig.from_dict(d)


def _balance_sheet(persona: Persona) -> Optional[Dict[str, Any]]:
    try:
        from balance_sheet import funded_status
        return funded_status(persona)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------- market model (step 6)

RETURN_MODEL_TEXT = {
    "normal": "normal yearly draws",
    "student_t": "fat-tailed yearly draws (Student t, {df:g} degrees of freedom; crashes hit every asset together)",
    "t_copula": "monthly Student t joint shocks (assets crash together), compounded to years",
    "merton": "monthly normal moves plus sudden jumps (about one crash-type jump every 4 years)",
    "heston": "monthly returns with randomly changing volatility (calm and turbulent stretches)",
    "garch": "monthly returns with volatility clustering fitted to each fund's history (GARCH)",
    "regime": "monthly returns switching between a calm and a stress regime fitted to US stock history",
    "bootstrap": "blocks of 3-5 years of actual monthly history (20 years, incl. 2008), resampled",
}


def _model_meta() -> Dict[str, Any]:
    from engine import LAST_MODEL_META
    keep = ("model", "nu", "jump", "heston", "garch", "regime", "block_months", "history_months", "history_window",
            "normal_fallback", "matched", "note")
    out = {k: v for k, v in LAST_MODEL_META.items() if k in keep}
    if isinstance(out.get("garch"), dict):
        out["garch"] = {"default": out["garch"].get("default"), "fitted_count": len(out["garch"].get("fitted", {})),
                        "history_months": out["garch"].get("history_months")}
    return out


def _market_model(persona: Persona) -> Dict[str, Any]:
    """What the simulation assumes about markets, inflation and costs, for the Engine screen."""
    from engine import inflation_params
    vol, phi = inflation_params()
    stoch = persona.inflation_model == "stochastic"
    return {
        "returns": persona.return_distribution, "t_df": persona.t_df if persona.return_distribution == "student_t" else None,
        "model_meta": _model_meta(),
        "antithetic": persona.antithetic,
        "inflation": {"model": persona.inflation_model, "mean": persona.inflation,
                      "volatility": vol if stoch else 0.0, "persistence": phi if stoch else None,
                      "source": "J.P. Morgan 2027 LTCMA (mean, volatility, correlation with every asset class); "
                                "persistence from BLS CPI-U 1951-2025"},
        "advisory_fee": persona.advisory_fee,
        "healthcare": {"share": persona.healthcare_share, "excess_inflation": persona.healthcare_excess_inflation},
        "ltc": persona.ltc,
        "text": [
            "Returns: " + RETURN_MODEL_TEXT.get(persona.return_distribution, persona.return_distribution).format(
                df=persona.t_df) + "; every model keeps the forecasts' average return and volatility.",
            ("Inflation: random each year around {:.1%} (volatility {:.2%}, persistence {:.2f}), correlated with "
             "returns; TIPS are indexed to it and cash yields follow it a year later; the pension without a "
             "cost-of-living raise loses value with it.".format(persona.inflation, vol, phi) if stoch else
             f"Inflation: fixed at {persona.inflation:.1%} every year."),
            (f"Advisory fee {persona.advisory_fee:.2%} a year on invested assets." if persona.advisory_fee else
             "No advisory fee (set advisory_fee once the firm's rate is known)."),
            (f"Health care is {persona.healthcare_share:.0%} of spending and grows {persona.healthcare_excess_inflation:.1%} "
             f"a year faster than prices." if persona.healthcare_share and persona.healthcare_excess_inflation else
             "Health care grows with prices."),
            ("Long-term care: {:.0%} chance per person of {} years at ${:,.0f}/yr before death.".format(
                persona.ltc.get("probability", 0.5), persona.ltc.get("years", 2), persona.ltc["annual_cost"])
             if persona.ltc and persona.ltc.get("annual_cost") else "Long-term care: not modelled (no cost given)."),
            ("Futures come in mirrored pairs (antithetic): less noise in averages and medians; the bad-case "
             "figure gains little, so ties are still settled by the confirmation run." if persona.antithetic else ""),
        ],
    }


# ---------------------------------------------------------------- risk and goal metrics

SUSTAINABLE_RUIN_TARGET = 0.10  # data/assumptions.json ruin_target_for_sustainable_spending (spec 2)


def _risk_section(persona, products, order, corr, shocks, cands, ids, by_label, paths, best_c, ev_summary,
                  sched_for, spec_for) -> Dict[str, Any]:
    """For the recommended plan, the runner-up and today's plan: simulated yearly return risk (VaR, CVaR,
    drawdown, ulcer, Sharpe, Sortino) on the same futures, the retirement goal report, and the highest spending
    the plan sustains with at most a 10% chance of running short (bisection on the engine)."""
    import dataclasses
    import risk_metrics as rm
    from engine import advisory_fee_for
    labels = [best_c.label, ev_summary.get("runner_up_label"), CI_LABEL]
    by_c = {c.label: c for c in cands}
    cash = products.get("CASH")
    rf = (cash.expected_return - cash.expense_ratio) if cash else 0.0
    sub = shocks[: min(1000, shocks.shape[0])]
    out: Dict[str, Any] = {"ruin_target": SUSTAINABLE_RUIN_TARGET, "plans": {}}
    for lab in labels:
        if not lab or lab not in by_c or ids.get(lab) in out["plans"]:
            continue
        c = by_c[lab]
        w = persona.current_weights() if c.is_ci else c.weights
        r = by_label[lab]
        row = {"label": lab, "risk": rm.plan_risk(shocks, products, order, w, advisory_fee_for(persona, c), rf),
               "goal": rm.goal_report(r, paths[lab], persona)}
        if persona.spending_rule in ("fixed_real", "guardrails"):
            def ruin(spend, c=c):
                p2 = dataclasses.replace(persona, annual_spending_real=float(spend))
                res, _ = evaluate(p2, products, c, sub, order, corr, trad_schedule=sched_for(c), transition=spec_for(c))
                return 1.0 - res.success_probability
            row["sustainable_spending"] = rm.sustainable_spending(ruin, persona, SUSTAINABLE_RUIN_TARGET, tol=500.0,
                                                                  max_iter=12)
        out["plans"][ids[lab]] = row
    return out


# ---------------------------------------------------------------- out-of-sample confirmation

CONFIRM_SEED_OFFSET = 7919
CONFIRM_MAX_PLANS = 30


def _confirm(persona, products, order, corr, cands, ev_summary, sched_for, specs, n_paths, seed, cfg):
    """The winner was picked on one set of simulated futures, so part of its lead can be luck on those paths
    (selection bias, like a model scored on its own training data). Re-simulate the winner, the plans tied with it
    (up to CONFIRM_MAX_PLANS) and the current portfolio on an independent set of futures and report whether the
    verdict still holds there."""
    from evaluator import BAD_CASE_QUANTILE, certainty_equivalent_spending
    win = ev_summary.get("winner_label")
    ci = CI_LABEL
    if not win:
        return {"skipped": "no winner"}
    labels = [win] + [lab for lab in ev_summary.get("tied_labels", []) if lab != win][:CONFIRM_MAX_PLANS - 1]
    if ci not in labels:
        labels.append(ci)
    by = {c.label: c for c in cands}
    sub = [by[lab] for lab in labels if lab in by]
    s2 = seed + CONFIRM_SEED_OFFSET
    shocks2 = market_shocks(persona, products, order, corr, n_paths, seed=s2)
    res, paths = _simulate_all(persona, products, sub, shocks2, order, corr, sched_for, specs)
    p10, ce = {}, {}
    for r in res:
        lab = r.candidate.label
        w = paths[lab][:, r.extra["eval_t"]].astype(float)
        p10[lab] = float(np.quantile(w, BAD_CASE_QUANTILE))
        ce[lab] = certainty_equivalent_spending(r, w, cfg.crra)
    tied = [lab for lab in labels if lab != ci or lab == win]
    score = ce if cfg.objective == "ce" else p10
    rank = sorted(tied, key=lambda lab: -score[lab]).index(win) + 1
    out = {"seed": s2, "n_paths": n_paths, "plans": len(sub), "winner": win,
           "winner_p10_in_sample": float(ev_summary.get("p10", {}).get(win, float("nan"))),
           "winner_p10": p10[win], "ci_p10": p10[ci], "winner_ce": ce[win], "ci_ce": ce[ci],
           "winner_rank_among_tied": rank, "n_tied": len(tied), "n_tied_total": int(ev_summary.get("n_tied", len(tied)))}
    if win == ci:
        best_alt = max((lab for lab in tied if lab != ci), key=lambda lab: ce[lab], default=None)
        gain = (ce[best_alt] - ce[ci]) if best_alt else 0.0
        holds = gain < cfg.hurdle * ce[ci]
        out.update(confirmed=bool(holds), ce_gain=gain,
                   text=("On independent futures the current portfolio still wins: no tied alternative clears the "
                         f"{cfg.hurdle:.0%} hurdle." if holds else
                         "On independent futures an alternative clears the hurdle: the retain verdict is marginal."))
        return out
    gain = ce[win] - ce[ci]
    holds = gain >= cfg.hurdle * ce[ci] and p10[win] > p10[ci]
    out.update(confirmed=bool(holds), ce_gain=gain,
               text=(f"On {n_paths:,} independent futures the winner keeps its lead over the current portfolio "
                     f"(bad-case wealth ${p10[win]:,.0f} vs ${p10[ci]:,.0f}; risk-adjusted spending +${gain:,.0f}/yr). "
                     if holds else
                     f"On {n_paths:,} independent futures the winner's lead over the current portfolio does not hold "
                     f"(bad-case wealth ${p10[win]:,.0f} vs ${p10[ci]:,.0f}; risk-adjusted spending {gain:+,.0f}/yr). ")
               + (f"Re-scored with {len(tied) - 1} of the {out['n_tied_total'] - 1} plans statistically tied with it, it "
                  f"ranks {rank} of {len(tied)} on " + ("risk-adjusted spending" if cfg.objective == "ce" else "bad-case wealth")
                  + ": tied plans are interchangeable. "
                  if len(tied) > 1 else "")
               + (f"Its bad-case wealth moved from ${out['winner_p10_in_sample']:,.0f} to ${p10[win]:,.0f} "
                  f"({p10[win] / out['winner_p10_in_sample'] - 1:+.0%}): part of a plan's lead on the futures it was picked "
                  f"on is luck." if out['winner_p10_in_sample'] == out['winner_p10_in_sample'] else ""))
    return out


# ---------------------------------------------------------------- main

def build_trace(persona: Persona, products: Dict[str, Product], n_paths: int = 2000, step: float = 0.1,
                seed: int = 42, n_sample_paths: int = 16,
                correlations: Optional[Sequence[Sequence[Any]]] = None,
                mix_method: str = "frontier", n_mixes: int = 7,
                market: Optional[Dict[str, Any]] = None,
                policy: Optional[Dict[str, Any]] = None,
                scenario: str = "base",
                evaluator: Optional[Dict[str, Any]] = None,
                step3: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if mix_method not in MIX_METHODS:
        raise ValueError(f"mix_method must be one of {MIX_METHODS}")
    _progress("profile")
    # 1. Client profile -> limits
    profile = apply_risk_profile(persona)
    if getattr(persona, "equity_range_from_playbook", False) and os.environ.get("MOMO_EQ_FEASIBLE", "1") == "1":
        # The playbook's age band is a default, the volatility cap is the client's own limit: a young client's 85-90%
        # band cannot be met under a 12% cap, and the engine then fell back to a plan outside every limit (MM-013:
        # 36% stocks). Cap the band at the stock share of the stock/bond mix whose volatility equals the cap.
        e_max = feasible_equity_share(products, persona.max_volatility, correlations)
        if e_max is not None and persona.equity_min > e_max:
            note = (f"The playbook's {persona.equity_min:.0%}-{persona.equity_max:.0%} for age {persona.age} is above "
                    f"what the {persona.max_volatility:.0%} volatility limit allows; range lowered to "
                    f"{max(e_max - 0.15, 0.0):.0%}-{e_max:.0%}.")
            persona.equity_min, persona.equity_max = max(e_max - 0.15, 0.0), e_max
            profile.equity_range = (persona.equity_min, persona.equity_max)
            profile.reasons.append(note)

    order = list(products)
    years = persona.horizon_age - persona.age
    ages = list(range(persona.age, persona.horizon_age + 1))
    corr = correlation_matrix(products, order, correlations or [])
    shocks = market_shocks(persona, products, order, corr, n_paths, seed=seed)

    _progress("candidates")
    # 3. Candidate grid: CI + optional PI + frontier mixes + house models (after fund fees, before tax)
    frontier_info = None
    if mix_method == "frontier":
        table, frontier_info = build_candidates(persona, products, order, corr, n_frontier=n_mixes, policy=policy,
                                                step3=step3)
    else:
        table = [{"id": "CI", "type": "CI", "label": "Current portfolio", "weights": persona.current_weights()}]
        table += [{"id": f"G{i}", "type": "grid", "label": f"Grid {i}", "weights": w}
                  for i, w in enumerate(grid_mixes(products, step=step), 1)]
        for r in table:
            r["expected_return"], r["volatility"] = mix_stats(r["weights"], products, order, corr)
    # Mixes to combine with retirement choices: every candidate except the CI (handled per account), skipped
    # house models and exact duplicates.
    mix_rows = [r for r in table if r["type"] != "CI" and not r.get("skipped") and not r.get("duplicate_of")]
    mixes = [r["weights"] for r in mix_rows]
    glides = [r.get("glide") for r in mix_rows]

    _progress("plans")
    # 4. Plan list: (current + mixes) x retirement choices
    has_trad = any(h.account in ("trad_401k", "trad_ira") for h in persona.current_portfolio) or \
        persona.annual_401k_contribution > 0 or persona.employer_match > 0
    cands = plan_list(persona, products, mixes, has_trad, glides)
    pol_opts = policy_options(persona, has_trad)
    n_pols = len(policies(persona, has_trad))

    # Owl withdrawal schedule (share of the Traditional balance to draw each year), if that strategy is offered
    owl_sched = None
    owl_dropped = None
    if "owl" in pol_opts.get("withdrawal_strategies", []):
        from owl_bridge import trad_schedule
        try:
            owl_sched = trad_schedule(persona, products)
        except RuntimeError as e:
            # Owl finds no plan that meets every constraint (most often spending above what the assets support).
            # That rules out only Owl's withdrawal order, not a recommendation: drop that strategy, keep the others,
            # and say so in the trace.
            owl_dropped = str(e)
            cands = [c for c in cands if c.policy.withdrawal != "owl"]
            pol_opts = {**pol_opts, "withdrawal_strategies": [w for w in pol_opts["withdrawal_strategies"] if w != "owl"]}
            n_pols = len({tuple(c.policy.describe()) for c in cands})
    sched_for = lambda c: owl_sched if c.policy.withdrawal == "owl" else None  # noqa: E731

    _progress("costs")
    # 5-6. Switching cost + Monte Carlo for every plan
    # Every plan is independent: simulate them in parallel (fork; same shocks, same deaths), then mark a plan that
    # differs from another only by a wider withdrawal bracket as IDENTICAL when the narrower one never bound and the
    # paths match exactly (withdrawals only cover spending): it is ranked and listed once.
    # Switching cost: the exact lot-level cost (step 5's ledger: specific-ID lots, bracket stacking, NIIT, state,
    # IRMAA, ACA, surrender charges, spreads, loads) of moving to each mix now; it does not depend on the retirement
    # choices, so it is built once per mix and used by every plan of that mix (and by the stress test).
    specs = _switch_specs(persona, products, order, cands)
    spec_for = lambda c: None if c.is_ci else specs.get(c.mix)  # noqa: E731
    _progress("simulate", done=0, total=len(cands))
    results, paths = _simulate_all(persona, products, cands, shocks, order, corr, sched_for, specs, report=True)
    same_as: Dict[str, str] = {}
    first_bracket: Dict[Any, int] = {}
    for i, c in enumerate(cands):
        pol = c.policy
        if not (pol.withdrawal or "").startswith("bracket_"):
            continue
        key = (c.mix, pol.ss_claim_age, pol.spouse_ss_claim_age, pol.db_election, pol.roth_conversion_bracket)
        j = first_bracket.setdefault(key, i)
        if j != i and not results[j].extra.get("bracket_binding", True) \
                and np.array_equal(paths[c.label], paths[cands[j].label]):
            same_as[c.label] = cands[j].label

    _progress("evaluate")
    # 7. Evaluator (identical plans are ranked once)
    unique = [r for r in results if r.candidate.label not in same_as]
    curve = {label_for(r["weights"], order, r.get("glide")) for r in mix_rows if r["type"] == "frontier"}
    ev_cfg = _eval_cfg(persona, evaluator)
    try:  # the stock share the household balance sheet points to, inside the client's equity range
        from balance_sheet import equity_target
        eq_target = equity_target(persona, products, ev_cfg.crra)
    except Exception as e:  # noqa: BLE001 - the tie-break then falls back to the risk-fit rule
        eq_target = {"target": None, "reason": f"not computed: {e}"}
    tgt = eq_target.get("target")
    if tgt is not None:
        eq_target["target_in_range"] = tgt = min(max(tgt, persona.equity_min), persona.equity_max)
    ranked, ev_summary = evaluate_all(persona, products, unique, paths, ci_label=CI_LABEL,
                                      config=ev_cfg, risk_curve_mixes=curve, equity_target=tgt)
    ev_summary["equity_target_detail"] = eq_target
    # Lifetime income annuity (src/annuity.py): the best plans of this ranking again, each with 10/20/30% of savings
    # moved into an income annuity at retirement; then everything is ranked together on the same yardstick.
    annuity_pass = None
    try:
        import annuity as _ann
        if _ann.eligible(persona):
            from dataclasses import replace as _replace
            base_ids, seen = [], set()
            for x in ranked:
                c = x.result.candidate
                if c.label in seen or c.policy.annuity_share:
                    continue
                if c.label == CI_LABEL or (x.feasible and len(base_ids) < _ann.TOP_PLANS):
                    base_ids.append(c)
                    seen.add(c.label)
            if not any(c.label == CI_LABEL for c in base_ids):
                base_ids += [c for c in cands if c.label == CI_LABEL][:1]
            new = [Candidate(f"{c.label} · annuity {s_:.0%}", dict(c.weights), _replace(c.policy, annuity_share=s_),
                             is_ci=c.is_ci, mix=c.mix, account_weights=c.account_weights, glide=c.glide)
                   for c in base_ids for s_ in _ann.SHARES]
            r_new, p_new = _simulate_all(persona, products, new, shocks, order, corr, sched_for, specs)
            cands = cands + new
            results = results + r_new
            paths.update(p_new)
            unique = unique + r_new
            ranked, ev_summary = evaluate_all(persona, products, unique, paths, ci_label=CI_LABEL,
                                              config=ev_cfg, risk_curve_mixes=curve, equity_target=tgt)
            ev_summary["equity_target_detail"] = eq_target
            obj = {x.result.candidate.label: (x.objective, x.feasible, x.tied_with_best) for x in ranked}
            annuity_pass = {"tested_on": [c.label for c in base_ids], "shares": list(_ann.SHARES),
                            "scores": [{"plan": c.label, "share": sh,
                                        "objective": obj.get(c.label if not sh else f"{c.label} · annuity {sh:.0%}",
                                                             (None,))[0],
                                        "feasible": obj.get(c.label if not sh else f"{c.label} · annuity {sh:.0%}",
                                                            (None, None))[1]}
                                       for c in base_ids for sh in (0.0,) + tuple(_ann.SHARES)],
                            "payout_rate": _ann.payout_for(persona), "purchase_age": persona.age + _ann.purchase_year(persona),
                            "plans_added": len(new)}
        else:
            annuity_pass = {"offered": False, "why": "switched off" if not _ann.ENABLED else
                            "not requested (turn on 'Consider an income annuity')"
                            if not getattr(persona, "consider_annuity", False) and _ann.MODE != "all" else "needs IRA/401(k) savings, retirement within 10 years and a purchase age of 55-85"}
    except Exception as e:  # noqa: BLE001 - the plans without an annuity are still ranked
        annuity_pass = {"error": f"{type(e).__name__}: {e}"}
    ev_summary["annuity_pass"] = annuity_pass
    if ev_cfg.tie_break == "robust" and len(ev_summary.get("tied_labels") or []) > 1:
        # The plans the evaluator cannot separate: choose the one that holds up best if the consensus forecast is
        # wrong (minimax regret over the firms' disagreement), then rank again with those scores.
        try:
            from robust import robust_tie_scores
            tied8 = [l for l in ev_summary["tied_labels"]][:8]
            rts = robust_tie_scores(persona, products, order, cands, unique, paths, tied8, shocks, corr, evaluate,
                                    sched_for, spec_for=spec_for, crra=ev_cfg.crra)
            if rts.get("scores"):
                ranked, ev_summary = evaluate_all(persona, products, unique, paths, ci_label=CI_LABEL, config=ev_cfg,
                                                  risk_curve_mixes=curve, equity_target=tgt,
                                                  robust_scores=rts["scores"])
                ev_summary["equity_target_detail"] = eq_target
            ev_summary["robust_tie_break"] = rts
        except Exception as e:  # noqa: BLE001 - the risk-fit rule then decides
            ev_summary["robust_tie_break"] = {"error": f"{type(e).__name__}: {e}"}
    _progress("confirm")
    # Out-of-sample check: re-score the winner, the plans tied with it and the current portfolio on fresh futures
    try:
        confirmation = _confirm(persona, products, order, corr, cands, ev_summary, sched_for, specs, n_paths, seed,
                                _eval_cfg(persona, evaluator))
    except Exception as e:  # noqa: BLE001  (a diagnostic: never lose the run because of it)
        confirmation = {"error": f"{type(e).__name__}: {e}"}
    _progress("stability")
    # Does the recommendation survive forecast error? (src/robust.py)
    try:
        from robust import recommendation_stability
        rec_stab = recommendation_stability(persona, products, order, cands, unique, paths, ev_summary, shocks, corr,
                                            evaluate, sched_for, CI_LABEL, spec_for=spec_for,
                                            objective=_eval_cfg(persona, evaluator).objective,
                                            crra=_eval_cfg(persona, evaluator).crra)
    except Exception as e:  # noqa: BLE001  (a diagnostic: never lose the run because of it)
        rec_stab = {"error": f"{type(e).__name__}: {e}"}

    ids = {c.label: f"c{i}" for i, c in enumerate(cands)}
    if isinstance(rec_stab, dict) and rec_stab.get("plans_compared"):
        rec_stab["winner_id"] = ids.get(rec_stab["winner"])
        rec_stab["plans_compared_ids"] = [ids.get(x) for x in rec_stab["plans_compared"]]
        for row in rec_stab.get("rows", []):
            row["best_id"] = ids.get(row.get("best"))
    mix_labels = [CI_LABEL] + [label_for(w, order, g) for w, g in zip(mixes, glides)]
    mix_ids = {m: ("ci" if m == CI_LABEL else f"m{i}") for i, m in enumerate(mix_labels)}
    ci_id = ids[CI_LABEL]
    by_label = {r.candidate.label: r for r in results}
    sample_idx = np.linspace(0, n_paths - 1, n_sample_paths).astype(int)
    mu = {p: products[p].expected_return - products[p].expense_ratio for p in order}

    import risk_metrics as _rm
    from engine import advisory_fee_for as _fee_for
    _ann_cache: Dict[Any, Dict[str, float]] = {}

    def _annualised(c, weights):
        fee = _fee_for(persona, c)
        key = (tuple(round(weights.get(p, 0.0), 6) for p in order), round(fee, 6),
               json.dumps(c.glide.get("end_weights"), sort_keys=True) if (c.glide and not c.is_ci) else "",
               (c.glide or {}).get("years") if not c.is_ci else None)
        if key not in _ann_cache:
            _ann_cache[key] = _rm.annualised_returns(shocks, products, order, weights, fee, None if c.is_ci else c.glide)
        return _ann_cache[key]

    engine_out: Dict[str, Any] = {}

    def _entry(c, r, real):
        x = r.extra
        q = np.quantile(real, [0.1, 0.25, 0.5, 0.75, 0.9], axis=0)
        weights = persona.current_weights() if c.is_ci else c.weights
        return {
            "switch": {"tax": r.tax_cost, "exit": r.exit_cost, "total": r.switching_cost,
                       "by_product": x["switch"].rows, "accounts_after": x["switch"].post},
            "start_value": persona.total_value - r.switching_cost,
            "expected_net_return": float(sum(weights.get(p, 0.0) * mu[p] for p in order)),
            "annualised_return": _annualised(c, weights),
            "volatility": r.portfolio_volatility,
            "success_probability": r.success_probability,
            "success_ci": wilson(r.success_probability, n_paths),
            "success_lifetime": x.get("success_lifetime"),
            "annuity": x.get("annuity"),
            "inflation": {"model": x.get("inflation_model"), "median": x.get("inflation_median"),
                          "p90": x.get("inflation_p90"), "price_level_end": x.get("price_level_end_p10_p50_p90")},
            "ltc_total_median": x.get("ltc_total_median"),
            "median_at": {str(k): v for k, v in r.median_wealth_real.items()},
            "p10_at": {str(k): v for k, v in r.p10_wealth_real.items()},
            "bands": {name: q[i].tolist() for i, name in enumerate(["p10", "p25", "p50", "p75", "p90"])},
            "depleted_share": x["failed_share"].tolist(),
            "shortfall": x.get("shortfall"),
            "sample_paths": real[sample_idx].tolist(),
            "lifetime_tax": r.lifetime_tax_median,
            "penalties": r.penalties_mean,
            "tax_by_age": x["tax_by_age"].tolist(),
            "rmd_by_age": x["rmd_by_age"].tolist(),
            "conversion_by_age": x["conversion_by_age"].tolist(),
            "pension_by_age": x["pension_by_age"].tolist(),
            "ss_by_age": x["ss_by_age"].tolist(),
            "contrib_by_age": x["contrib_by_age"].tolist(),
            "irmaa_by_age": x["irmaa_by_age"].tolist(),
            "irmaa_total": x["irmaa_total_median"],
            "withdrawal": x["withdrawal"],
            "spending_rule": x["spending_rule"],
            "spending_by_age": x["spending_by_age"].tolist(),
            "spending_p10_by_age": x["spending_p10_by_age"].tolist(),
            "rebalance_gains": x["rebalance_gains_median"],
            "accounts_median": {a: v.tolist() for a, v in x["accounts_median"].items()},
            "conversions_total": x["conversions_total_median"],
            "ss_annual": x["ss_annual"],
            "exposures": exposures(weights, products),
            "fee_rate": float(sum(weights.get(p, 0.0) * products[p].expense_ratio for p in order)),
        }

    for c in cands:
        if c.label in same_as:  # identical to another plan: listed under optimizer.duplicates only
            continue
        engine_out[ids[c.label]] = _entry(c, by_label[c.label], paths[c.label])

    checks = {}
    for x in ranked:
        cid = ids[x.result.candidate.label]
        checks[cid] = {
            "feasible": x.feasible,
            "rank": x.rank,
            "breakeven_age": x.result.breakeven_age,
            "reasons": [r for r in x.reasons if "NO FEASIBLE" not in r],
            "warnings": x.warnings,
            "rules": x.result.extra["rules"],
            "objective": x.objective,
            "gap_se": None,
            "p10_band": x.result.extra.get("p10_band"),
            "success_to_eval": x.result.extra.get("success_to_eval"),
            "tied_with_best": x.tied_with_best,
        }
    ranking = [ids[x.result.candidate.label] for x in ranked if x.rank is not None]
    best_id = ranking[0] if ranking else ci_id
    best_c = cands[int(best_id[1:])]
    h = str(persona.horizon_age)

    _progress("risk")
    # Risk and goal metrics of the recommended plan, the runner-up and today's plan (src/risk_metrics.py)
    try:
        risk_out = _risk_section(persona, products, order, corr, shocks, cands, ids, by_label, paths, best_c,
                                 ev_summary, sched_for, spec_for)
    except Exception as e:  # noqa: BLE001
        risk_out = {"error": f"{type(e).__name__}: {e}"}

    _progress("validation")
    # Validation (spec 6): convergence, four historical crisis replays, year-1 hand reconciliation (src/validation.py)
    try:
        from validation import validate_run
        ci_c = next(c for c in cands if c.label == CI_LABEL)
        _vc = _eval_cfg(persona, evaluator)
        validation_out = validate_run(persona, products, order, corr, shocks, best_c, ci_c, spec_for, sched_for,
                                      crra=_vc.crra, hurdle=_vc.hurdle)
    except Exception as e:  # noqa: BLE001
        validation_out = {"error": f"{type(e).__name__}: {e}"}

    _progress("stress")
    # 8. Stress test (recommended plan and current plan) under a replayed 2008-09 at retirement
    stress = None
    scen = _load_stress()
    if scen:
        z = _stress_shocks(persona, products, order, shocks, scen)
        stress = {"scenario": {k: scen[k] for k in ("id", "name", "years", "returns", "sources")},
                  "verified": scen.get("verified", False),
                  "start_age": max(persona.age, persona.retirement_age), "plans": {}}
        for cid in dict.fromkeys([best_id, ci_id]):
            r, p = evaluate(persona, products, cands[int(cid[1:])], z, order, corr,
                            trad_schedule=sched_for(cands[int(cid[1:])]), transition=spec_for(cands[int(cid[1:])]))
            stress["plans"][cid] = {"success_probability": r.success_probability,
                                    "success_ci": wilson(r.success_probability, n_paths),
                                    "median": r.median_wealth_real[persona.horizon_age],
                                    "p10": r.p10_wealth_real[persona.horizon_age]}

    # Scenario "stochastic_cma": same plans, but each path draws its own expected returns (src/scenarios_cma.py).
    scenario_out: Dict[str, Any] = {"mode": "base"}
    if scenario == "stochastic_cma":
        from scenarios_cma import simulate
        roles = {"recommended": int(best_id[1:]), "ci": int(ci_id[1:])}
        if len(ranking) > 1:
            roles["runner_up"] = int(next(r for r in ranking if r != best_id)[1:])
        scenario_out = simulate(persona, products, order, corr, shocks, cands, roles, evaluate, seed,
                                base_wealth={k: paths[cands[i].label] for k, i in roles.items()})
    elif scenario != "base":
        raise ValueError("scenario must be 'base' or 'stochastic_cma'")

    _progress("ledger")
    # Transition: HOW to move each holding from the current portfolio to the chosen mix (src/transition/)
    transition_out = None
    if not best_c.is_ci:
        from transition import build_ledger
        transition_out = build_ledger(persona, products, correlations or [], best_c.weights,
                                      n_paths=min(n_paths, 1000), seed=seed, policy=best_c.policy,
                                      glide=best_c.glide)
        chosen = transition_out.pop("_plans", None)
        if chosen:
            # The headline must describe the plan the client is asked to follow: the recommended mix reached by the
            # chosen transition (1035 exchanges, phased sales), scored on the same main futures as everything else.
            from transition.ledger import build_spec
            try:
                spec_t, hcost = build_spec(persona, products, order, best_c.weights, chosen,
                                           persona.horizon_age - persona.age, best_c.glide)
                r_t, p_t = evaluate(persona, products, best_c, shocks, order, corr, trad_schedule=sched_for(best_c),
                                    transition=spec_t)
                at_once = engine_out[best_id]
                e = _entry(best_c, r_t, p_t)
                tot = {k: float(sum(c_.get(k, 0.0) for c_ in hcost.values())) for k in ("tax", "exit", "spread", "load",
                                                                                      "irmaa", "aca")}
                # product rows in the usual format, with this transition's costs (all years) and amounts sold
                hs = persona.current_portfolio
                rows_t = []
                for row in at_once["switch"]["by_product"]:
                    row = dict(row)
                    i = next((k for k, h in enumerate(hs) if h.product_id == row.get("product_id")
                              and h.account == row.get("account")), None)
                    if i is not None:
                        cst = hcost.get(i, {})
                        pl = chosen.get(i)
                        row["sold"] = float(sum(min(sl.amount, hs[i].value) for sl in pl.sales)) if pl else 0.0
                        row["tax"] = float(cst.get("tax", 0.0) + cst.get("irmaa", 0.0) + cst.get("aca", 0.0))
                        row["exit"] = float(cst.get("exit", 0.0) + cst.get("spread", 0.0) + cst.get("load", 0.0))
                        row["how"] = getattr(pl, "kind", "retain") if pl else "retain"
                        if pl is not None and getattr(pl, "exchange_to", None):
                            row["exchange_to"] = pl.exchange_to
                    rows_t.append(row)
                e["switch"] = {"tax": tot["tax"] + tot["irmaa"] + tot["aca"], "exit": tot["exit"] + tot["spread"]
                               + tot["load"], "total": float(sum(tot.values())), "by_product": rows_t,
                               "accounts_after": at_once["switch"]["accounts_after"], "over_years": True}
                e["start_value"] = persona.total_value - e["switch"]["total"]
                e["transition_plan"] = transition_out["plan"]["best"]
                e["switch_at_once"] = {"success_probability": at_once["success_probability"],
                                       "switch_total": at_once["switch"]["total"],
                                       "median_at": at_once["median_at"], "p10_at": at_once["p10_at"],
                                       "lifetime_tax": at_once["lifetime_tax"]}
                engine_out[best_id] = e
                from evaluator import breakeven_age as _be
                r_t.breakeven_age = _be(p_t, paths[CI_LABEL], persona.age)  # against today's plan, as for every plan
                if best_id in checks:
                    checks[best_id]["breakeven_age"] = r_t.breakeven_age
                TRANSITION_SPECS[best_c.label] = spec_t
            except Exception as ex:  # noqa: BLE001 - the switch-at-once figures stay; say why
                transition_out["headline_error"] = f"{type(ex).__name__}: {ex}"

    explanation = _explain(persona, products, profile, best_id, ci_id, best_c, engine_out, checks, ranking,
                           ev_summary, h, stress, n_paths)

    st = STATES[persona.state]
    status = persona.filing_status
    trace = {
        "scenario": scenario_out,
        "transition": transition_out,
        "backtest": None,
        "meta": {"n_paths": n_paths, "seed": seed, "years": years, "ages": ages,
                 "units": "after-tax real USD (today's dollars)", "product_order": order,
                 "accounts": [{"id": a, "label": ACCOUNT_LABELS[a]} for a in ACCOUNTS],
                 "rmd_start_age": rmd_start_age(persona.age),
                 "market_model": _market_model(persona)},
        "inputs": {
            "persona": asdict(persona),
            "risk_profile": profile.to_dict(),
            "products": [asdict(p) for p in products.values()],
            "market": market,
            "total_value": persona.total_value,
            "balance_sheet": _balance_sheet(persona),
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
            "method": mix_method,
            "step": step if mix_method == "grid" else None,
            "sleeves": [{"gold": g, "broad": b, "single": s} for g, b, s in SLEEVES] if mix_method == "grid" else [],
            "frontier": frontier_info,
            "candidates_table": table,
            # Asset location: account-level holdings for each candidate mix (shown on the Plans screen; the
            # simulation still applies each mix uniformly across accounts).
            "location": {r["id"]: locate(r["weights"], persona, products) for r in mix_rows},
            "mixes": [{"id": mix_ids[m], "label": m, "is_ci": m == CI_LABEL,
                       "weights": persona.current_weights() if m == CI_LABEL else mixes[i - 1],
                       "type": "CI" if m == CI_LABEL else mix_rows[i - 1]["type"],
                       "candidate_id": "CI" if m == CI_LABEL else mix_rows[i - 1]["id"],
                       "name": "Current portfolio" if m == CI_LABEL else mix_rows[i - 1]["label"],
                       "point": (None if m == CI_LABEL else
                                 {"volatility": mix_rows[i - 1]["volatility"],
                                  "expected_return": mix_rows[i - 1]["expected_return"]})}
                      for i, m in enumerate(mix_labels)],
            "policy_levers": pol_opts,
            "owl_dropped": owl_dropped,
            "retirement_choices": _retirement_choices(persona),
            "n_policies": n_pols,
            "candidates": [
                {"id": ids[c.label], "label": c.label, "weights": c.weights, "is_ci": c.is_ci,
                 "mix_id": mix_ids[c.mix], "policy": _policy_dict(c)}
                for c in cands if c.label not in same_as
            ],
            # plans whose outcome is provably identical to another plan's (a wider withdrawal bracket that never
            # binds): not simulated again, not listed, not ranked twice
            "duplicates": {ids[a]: ids[b] for a, b in same_as.items()},
            "n_plans_built": len(cands),
        },
        "engine": engine_out,
        "evaluator": {
            "recommendation_stability": rec_stab,
            "confirmation": confirmation | ({"winner_id": ids.get(confirmation.get("winner"))}
                                            if isinstance(confirmation, dict) else {}),
            "rules": [{"rule": k, "label": v[0], "op": v[1],
                       "threshold": ([persona.equity_min, persona.equity_max] if k == "equity" else
                                     getattr(persona, {"volatility": "max_volatility",
                                                       "success": "min_success_probability",
                                                       "commodity": "max_commodity_weight",
                                                       "gold": "max_gold_weight",
                                                       "single_commodity": "max_single_commodity_weight"}[k]))}
                      for k, v in RULE_LABELS.items()],
            "objective": ev_summary["objective"],
            "metric": ev_summary["metric"],
            "n_tied": ev_summary["n_tied"],
            "tie_rule": {"bootstrap": ev_summary["config"]["bootstrap"], "band": ev_summary["config"]["band"],
                         "quantile": 0.10, **{k: ev_summary["config"][k] for k in (
                             "tie_test", "tie_break", "objective", "crra", "success_tolerance")}},
            "annuity_pass": ev_summary.get("annuity_pass"),
            "mid_band_pick": ids.get(ev_summary.get("mid_band_pick")) if ev_summary.get("mid_band_pick") else None,
            "n_tied_plans": len(ev_summary.get("tied_labels") or []),
            "robust_tie_break": ({k: v for k, v in ev_summary["robust_tie_break"].items() if k != "ce_by_scenario"}
                                 if ev_summary.get("robust_tie_break") else None),
            "fallback": ev_summary["fallback"],
            "verdict": {
                "verdict": ev_summary["verdict"],
                "winner_id": ids.get(ev_summary["winner_label"]),
                "runner_up_id": ids.get(ev_summary["runner_up_label"]) if ev_summary["runner_up_label"] else None,
                "ci_id": ci_id,
                "reason": ev_summary["reason"],
                "evaluation_age": ev_summary["evaluation_age"],
                "success_target": ev_summary["success_target"],
                "ci_success": ev_summary["ci_success"],
                "margin_vs_runner_up": ev_summary["margin_vs_runner_up"],
                "margin_vs_ci": ev_summary["margin_vs_ci"],
                "bands": {ids[k]: v for k, v in ev_summary["bands"].items()},
                "p10": {ids[k]: v for k, v in ev_summary["p10"].items()},
                "ces": {ids[k]: v for k, v in ev_summary["ces"].items()},
                "ces_gain_vs_ci": ev_summary["ces_gain_vs_ci"],
                "ce_gain_by_gamma": ev_summary.get("ce_gain_by_gamma"),
                "hurdle": ev_summary["hurdle"],
                "n_survivors": ev_summary["n_survivors"],
                "n_dominated": ev_summary["n_dominated"],
                "n_tied": ev_summary["n_tied"],
                "config": ev_summary["config"],
                "scope": ev_summary["scope"],
                "investments_change": ev_summary["investments_change"],
                "risk_fit": ev_summary["risk_fit"],
                "keep_investments_id": ids.get(ev_summary["gain_split"]["keep_investments_label"]),
                "gain_split": {k: v for k, v in ev_summary["gain_split"].items() if k != "keep_investments_label"},
            },
            "checks": checks,
            "ranking": ranking,
        },
        "risk": risk_out,
        "validation": validation_out,
        "recommendation": {
            "best_id": best_id,
            "ci_id": ci_id,
            "keep_current": best_c.is_ci,
            "actions": explanation["actions"],
            "explanation": explanation["why"],
            "could_change": explanation["could_change"],
            "advisor_notes": explanation["notes"],
            "suitability": explanation["suitability"],
            "stress": stress,
        },
        "reference": {"states": public_table()},
    }

    _progress("backtest")
    # Historical back-test of the CI, candidates and the recommended mix (src/backtest/); needs saved histories.
    try:
        from backtest.run import backtest as run_backtest, plans_from_trace
        from backtest.core import BTConfig
        # the same advisory fee as the simulation, on every plan including today's (the client is already advised)
        cur_fee = persona.advisory_fee_current
        bt_cfg = BTConfig(advisory_fee=float(persona.advisory_fee or 0.0),
                          advisory_fee_ci=float(cur_fee) if cur_fee is not None else None,
                          advisory_applies_to=("CI", "PI", "frontier", "house", "glide", "transition", "cvar",
                                               "recommended"))
        raw_p = {k: asdict(v) for k, v in products.items()}
        all_plans = plans_from_trace(trace)
        trace["backtest"] = run_backtest(persona, products, raw_p, all_plans, config=bt_cfg)
        # The same test on today's plan, the client's proposal and the recommendation only: the window is set by
        # their funds alone, so it reaches further back (the all-mix window is cut by the youngest fund of any mix)
        core = [p for p in all_plans if p.get("id") in ("CI", "REC") or str(p.get("id", "")).startswith("PI")]
        if len(core) >= 2:
            try:
                c = run_backtest(persona, products, raw_p, core, config=bt_cfg)
                trace["backtest"]["core"] = {k: c.get(k) for k in ("test_period", "full_period", "trailing",
                                                                    "rolling", "coverage")}
            except Exception as e:  # noqa: BLE001
                trace["backtest"]["core"] = {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - missing history must not break the run
        trace["backtest"] = {"error": str(e)}
    try:
        from provenance import run_provenance
        trace["provenance"] = run_provenance(trace)
    except Exception as e:  # noqa: BLE001
        trace["provenance"] = {"error": f"{type(e).__name__}: {e}"}
    _progress("report")
    # Step 8: the recommendation an advisor can act on and file (src/recommendation.py)
    try:
        from recommendation import build as build_step8
        trace["recommendation"].update(build_step8(persona, trace, glide=best_c.glide))
    except Exception as e:  # noqa: BLE001  (never lose the run because of the write-up)
        trace["recommendation"]["step8_error"] = f"{type(e).__name__}: {e}"
    trace["engine"] = _compact(trace["engine"])
    return trace


def _money(x: float) -> str:
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def _pct_ci(e: Dict[str, Any]) -> str:
    lo, hi = e["success_ci"]
    return f"{e['success_probability']:.0%} (95% range {lo:.0%}-{hi:.0%})"


def _explain(persona: Persona, products: Dict[str, Product], profile, best_id, ci_id, best_c: Candidate, eng,
             checks, ranking, ev, h, stress, n_paths):
    best, ci = eng[best_id], eng[ci_id]
    why, could, actions, notes, suit = [], [], [], [], []
    pol = best_c.policy
    metric = ev["metric"]
    fallback = ev["fallback"]

    # Actions
    if best_c.is_ci:
        actions.append("Keep the current holdings")
    else:
        actions.append(f"Rebalance every account to {best_c.mix}")
    if pol.ss_claim_age != persona.ss_claim_age and persona.social_security_fra_benefit > 0:
        actions.append(f"Claim Social Security at {pol.ss_claim_age} instead of {persona.ss_claim_age}")
    if pol.db_election == "lump_sum":
        actions.append(f"Take the DB pension as a {_money(persona.db_pension.lump_sum)} lump sum at "
                       f"{persona.db_pension.start_age}, direct rollover to the IRA")
    elif persona.db_pension and persona.db_pension.lump_sum > 0 and persona.db_pension.start_age > persona.age:
        actions.append("Keep the DB pension as a lifetime annuity (decline the lump sum)")
    if pol.withdrawal != (persona.withdrawal_strategy or "taxable_first"):
        from withdrawals import describe as wd_describe
        actions.append(f"In retirement, withdraw in this order: {wd_describe(pol.withdrawal)}")
    if pol.roth_conversion_bracket:
        from recommendation import roth_conversion_text
        actions.append(roth_conversion_text(persona, pol.roth_conversion_bracket, best.get("conversion_by_age"),
                                            rmd_start_age(persona.age), best.get("accounts_median")))
    if pol.annuity_share:
        a = best.get("annuity") or {}
        actions.append(f"At {a.get('purchase_age', max(persona.retirement_age, persona.age))}, move "
                       f"{pol.annuity_share:.0%} of savings (about {_money(a.get('premium_median', 0.0))}, from the "
                       f"IRA/401(k)) into a lifetime income annuity paying about {a.get('payout_rate', 0.0):.1%} a year"
                       f"{' for as long as either spouse lives' if persona.spouse else ' for life'} (fixed dollars, "
                       f"taxed as ordinary income; irreversible, nothing left to heirs)")

    # Why
    if fallback:
        why.append(f"No plan meets every limit. The best available plan reaches only {_pct_ci(best)} chance of meeting "
                   f"spending to {h} (target {persona.min_success_probability:.0%}). Consider lower spending, later "
                   f"retirement or a different risk profile.")
    n_tied = ev["n_tied"]
    verdict_word = {"switch": "Switch", "retain": "Retain the current portfolio",
                    "no_plan_meets_target": "No plan meets the target"}[ev["verdict"]]
    if ev["verdict"] == "switch" and ev.get("scope") == "retirement_choices":
        verdict_word = "Keep the investments, change the retirement choices"
    why.append(f"Verdict: {verdict_word}. {ev['reason']}")
    gs = ev.get("gain_split") or {}
    if ev["verdict"] != "retain" and gs.get("from_retirement_choices") is not None:
        why.append(f"Where the gain comes from: {gs['total']:+,.0f}/yr of risk-adjusted spending in total; "
                   f"{gs['from_retirement_choices']:+,.0f}/yr from the retirement choices alone (today's investments "
                   f"kept), {gs['from_investments']:+,.0f}/yr from changing the investments.")
    why.append(f"Bad-case wealth at {h}: {_money(ci['p10_at'][h])} today -> {_money(best['p10_at'][h])}. "
               f"Median: {_money(ci['median_at'][h])} -> {_money(best['median_at'][h])}.")
    why.append(f"Chance spending is met every year to {h}: {_pct_ci(ci)} today -> {_pct_ci(best)}.")
    if not best_c.is_ci:
        why.append(f"Switching costs {_money(best['switch']['total'])} ({_money(best['switch']['tax'])} tax, "
                   f"{_money(best['switch']['exit'])} exit/surrender charges).")
    dt = best["lifetime_tax"] - ci["lifetime_tax"]
    irmaa = (f"; Medicare surcharges {_money(ci['irmaa_total'])} -> {_money(best['irmaa_total'])}"
             if max(ci["irmaa_total"], best["irmaa_total"]) > 1 else "")
    why.append(f"Lifetime taxes (median): {_money(ci['lifetime_tax'])} -> {_money(best['lifetime_tax'])} "
               f"({'+' if dt >= 0 else ''}{_money(dt)}){irmaa}.")
    why.append(f"Volatility: {ci['volatility']:.1%} -> {best['volatility']:.1%} "
               f"(profile band {persona.min_volatility:.0%}-{persona.max_volatility:.1%}).")

    # Could change
    if n_tied > 1:
        could.append(f"{n_tied} plans are statistically tied on the objective; the leader is recommended and the "
                     f"others are equally good choices. More simulated futures (now {n_paths:,}) would separate them "
                     f"further.")
    could.append("Return assumptions: the median of 11 firms' 10-15 year forecasts. Different forecasts, or a different "
                 "horizon, could change the mix (see the stability check).")
    could.append(f"The heirs' tax rate ({persona.heir_tax_rate:.0%}) sets how pre-tax money is counted; it drives the "
                 f"value of Roth conversions.")
    could.append("Tax law changes: the OBBBA senior deduction ends after 2028, and state rules change every year.")
    could.append(f"A different risk profile ({profile.name} now) or success target "
                 f"({persona.min_success_probability:.0%}) changes which plans are allowed.")

    # Suitability (Reg BI / fiduciary documentation)
    x = best["exposures"]
    if profile.source == "questionnaire":
        suit.append(f"Risk profile: {profile.name} (willingness {profile.tolerance}/5, ability {profile.capacity}/5; "
                    f"the lower of the two is used).")
    else:
        suit.append("Risk limits were entered by the advisor, not from a questionnaire.")
    suit.append(f"Plan volatility {best['volatility']:.1%} is within the profile's cap of {persona.max_volatility:.1%}; "
                f"equity {x['equity']:.0%} within {persona.equity_min:.0%}-{persona.equity_max:.0%}; commodities "
                f"{x['commodity']:.0%} (cap {persona.max_commodity_weight:.0%}).")
    suit.append(f"Meets the spending goal in {_pct_ci(best)} of simulated futures (target {persona.min_success_probability:.0%}).")
    suit.append(f"Weighted fund fees: {ci['fee_rate']:.2%} today -> {best['fee_rate']:.2%} a year.")
    if stress and best_id in stress["plans"]:
        s = stress["plans"][best_id]
        sc = stress["plans"].get(ci_id, s)
        suit.append(f"Stress test ({stress['scenario']['name']}, from age {stress['start_age']}): success "
                    f"{s['success_probability']:.0%} for this plan vs {sc['success_probability']:.0%} for today's plan"
                    + ("" if stress.get("verified") else " (scenario returns not yet verified)") + ".")
    sold = [r for r in best["switch"]["by_product"] if r.get("sold", 0) > 0]
    pid = lambda r: r.get("product_id") or str(r.get("holding", ":")).split(":", 1)[1]  # noqa: E731  (ledger rows)
    if any(products[pid(r)].tax_class == "annuity" for r in sold if pid(r) in products):
        va_exit = sum(r.get("exit", 0.0) for r in sold if pid(r) in products and products[pid(r)].tax_class == "annuity")
        suit.append(f"Sells the variable annuity ({_money(va_exit)} surrender charge): document the comparison "
                    f"required by FINRA Rule 2330 (surrender cost, lost benefits, alternatives such as waiting).")
    if pol.db_election == "lump_sum":
        suit.append("Recommends a pension lump sum rolled to an IRA: document the rollover comparison required by "
                    "DOL PTE 2020-02 (fees, services, investment options, lost protections).")

    # Advisor notes (playbook rules that need a human)
    if any(products[r["product_id"]].exit_charge > 0.02 and products[r["product_id"]].asset_class == "balanced"
           for r in sold):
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
                              "Conversion income raises Medicare IRMAA two years later; the model counts that cost.",
                      "source": "Pension playbook: Roth-specific rules; CMS 2026 IRMAA tiers"})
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
    return {"why": why, "could_change": could, "actions": actions, "notes": notes, "suitability": suit}
