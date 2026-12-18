"""Robust step 3: the resampled frontier (B) and the stability test (C).

Abstraction. Step 3 is a function  mixes = F(mu, Sigma, rules, targets): for each target volatility, the mix with
the highest expected return mu.w under the rules. mu is an ESTIMATE; the plain solver takes the argmax over its noise,
so a small change in mu can flip the answer (Michaud 1989: mean-variance is an "error maximiser").

B. Resampled frontier (bagging over input noise, Michaud & Michaud 1998):
     for i in 1..N:  mu_i ~ D (the distribution of mu);  W_i = F(mu_i)        (unrounded, no position minimum)
     W = mean_i W_i, then projected onto the rules (least squares, src/frontier.project) and rounded.
   D is not invented: it is the scenario of src/scenarios_cma.py - per asset class, the median across firms as the
   centre and the spread across firms as the uncertainty, correlated through J.P. Morgan's class correlations, mapped to
   products through their asset-class exposure (CAPM products through beta; contractual / provider products fixed).
   Averaging keeps every linear rule (the average of feasible mixes is feasible) and the volatility cap (volatility is
   convex); the projection only restores the minimum position size.

C. Stability test (perturbation / sensitivity analysis): draw M alternative inputs mu_m ~ D, re-run a method, and
   measure how far its mixes move: turnover(w, w') = 0.5 * sum |w - w'| (the share of the portfolio that would trade).
   Reported for the plain and the resampled frontier on the SAME perturbations.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from models import Product

WORKERS = int(os.environ.get("MOMO_SOLVER_WORKERS", str(min(8, os.cpu_count() or 1))))  # capped at the cores
_G: Dict[str, Any] = {}  # read by forked workers (the constraint closures cannot be pickled)
_RS_CACHE: Dict[str, Any] = {}


# ------------------------------------------------------------------ the input distribution D

def mu_draws(products: Dict[str, Product], order: List[str], n: int, seed: int,
             cma: Optional[Dict[str, Any]] = None) -> Tuple[np.ndarray, Dict[str, str]]:
    """(n, len(order)) draws of after-fee expected returns, and how each product's draw was made."""
    from cma import load_cma
    from scenarios_cma import build_anchors, class_correlation, draw_class_mu, product_mu_paths
    cma = cma or load_cma()
    classes = list(cma["asset_classes"])
    anchors = build_anchors(cma)
    class_mu = draw_class_mu(anchors, class_correlation(cma, classes), classes, n, seed)
    pm = product_mu_paths(products, order, class_mu, classes, cma)
    fees = np.array([products[p].expense_ratio for p in order])
    return pm["mu"] - fees, pm["how"]


# ------------------------------------------------------------------ parallel solves

def _solve_one(job: Tuple[int, int]) -> Tuple[int, int, Optional[np.ndarray]]:
    from frontier import _max_return_at
    i, j = job
    f, draws, targets = _G["f"], _G["draws"], _G["targets"]
    w = _max_return_at(draws[i], f["cov"], f["bounds"], f["cons"], targets[j], f["w_min"], 0.0)
    return i, j, w


def _solve_grid(f: Dict[str, Any], draws: np.ndarray, targets) -> List[List[Optional[np.ndarray]]]:
    """W[i][j] = plain max-return mix for draw i at target j, solved in parallel (fork) when possible."""
    import multiprocessing as mp  # noqa: F401
    _G.update(f=f, draws=draws, targets=list(targets))
    jobs = [(i, j) for i in range(len(draws)) for j in range(len(targets))]
    W: List[List[Optional[np.ndarray]]] = [[None] * len(targets) for _ in range(len(draws))]
    results = None
    if WORKERS > 1 and len(jobs) > 8:
        from forksafe import fork_pool
        try:
            with fork_pool(min(WORKERS, len(jobs))) as pool:
                results = pool.map(_solve_one, jobs, chunksize=max(1, len(jobs) // (4 * WORKERS)))
        except Exception:  # noqa: BLE001  (no fork on this platform, or the pool failed): fall back to serial
            results = None
    if results is None:
        results = [_solve_one(j) for j in jobs]
    for i, j, w in results:
        W[i][j] = w
    return W


# ------------------------------------------------------------------ B. resampled frontier

def resample_from(f: Dict[str, Any], draws: np.ndarray, targets) -> Tuple[List[Optional[np.ndarray]], Dict[str, Any]]:
    from frontier import _round, project
    W = _solve_grid(f, draws, targets)
    out, used = [], []
    for j, v in enumerate(targets):
        ok = [W[i][j] for i in range(len(draws)) if W[i][j] is not None]
        used.append(len(ok))
        if not ok:
            out.append(None)
            continue
        avg = np.mean(ok, axis=0)
        w = project(f, avg, float(v))
        out.append(_round(w, f["bounds"], f["min_pos"], f["cons"]) if w is not None else None)
    return out, {"draws_used_per_target": used}


def resampled_weights(f: Dict[str, Any], products: Dict[str, Product], order: List[str], targets,
                      n_draws: int = 40, seed: int = 7) -> Tuple[List[Optional[np.ndarray]], Dict[str, Any]]:
    """The resampled frontier around the current inputs: draws of mu centred on the base mu (the base mu replaces
    the scenario centre, so a user-edited return is respected), averaged per target and projected onto the rules.
    Cached on its inputs (same frontier, targets, draws and seed give the same answer)."""
    import hashlib
    h = hashlib.sha1(repr((f.get("applied"), [tuple(b) for b in f["bounds"]], [round(float(v), 10) for v in targets],
                           int(n_draws), int(seed), tuple(order))).encode())
    for a in (f["mu"], f["cov"]):
        h.update(np.ascontiguousarray(a, dtype=float).tobytes())
    key = h.hexdigest()
    if key in _RS_CACHE:
        ws, info = _RS_CACHE[key]
        return [None if w is None else w.copy() for w in ws], dict(info, cached=True)
    draws, how = mu_draws(products, order, n_draws, seed)
    draws = draws - draws.mean(axis=0) + f["mu"]  # centre the noise on the inputs actually used
    ws, extra = resample_from(f, draws, targets)
    sd = draws.std(axis=0)
    info = {"n_draws": int(n_draws), "seed": int(seed), **extra,
                "noise": {"source": "spread across firms' capital market assumptions (src/scenarios_cma.py)",
                          "median_sd_of_mu": float(np.median(sd)), "max_sd_of_mu": float(sd.max()),
                          "products_with_fixed_mu": sorted(p for p, h in how.items() if not h.startswith(("jpm", "capm")))}}
    if len(_RS_CACHE) > 16:
        _RS_CACHE.clear()
    _RS_CACHE[key] = ([None if w is None else w.copy() for w in ws], info)
    return ws, info


# ------------------------------------------------------------------ C. stability test

def turnover(a: Optional[np.ndarray], b: Optional[np.ndarray]) -> Optional[float]:
    if a is None or b is None:
        return None
    return float(0.5 * np.abs(a - b).sum())


def _describe(f: Dict[str, Any], ws: List[Optional[np.ndarray]]) -> Dict[str, Any]:
    """Concentration of a set of mixes: holdings per mix, the largest weight, positions sitting at their cap."""
    ok = [w for w in ws if w is not None]
    if not ok:
        return {}
    ub = np.array([b[1] for b in f["bounds"]])
    return {"holdings_per_mix": float(np.mean([(w > 1e-9).sum() for w in ok])),
            "largest_weight": float(max(w.max() for w in ok)),
            "positions_at_cap_per_mix": float(np.mean([((w > 1e-9) & (w >= ub - 1e-6)).sum() for w in ok]))}


def stability(f: Dict[str, Any], products: Dict[str, Product], order: List[str], targets,
              n_perturb: int = 5, n_draws: int = 30, seed: int = 11) -> Dict[str, Any]:
    """Re-run the plain and the resampled frontier on n_perturb alternative inputs mu_m ~ D and report how far the
    mixes move (turnover vs the mixes on the base inputs). Same perturbations for both methods."""
    from frontier import solve_targets
    alt, _ = mu_draws(products, order, n_perturb, seed)
    alt = alt - alt.mean(axis=0) + f["mu"] if n_perturb > 1 else f["mu"][None, :]
    noise, _ = mu_draws(products, order, n_draws, seed + 1)
    noise = noise - noise.mean(axis=0)  # zero-mean resampling noise, re-centred on each input below
    base_plain = solve_targets(f, f["mu"], targets)
    base_rs, _ = resample_from(f, noise + f["mu"], targets)
    rows = {"plain": [], "resampled": []}
    for m in range(len(alt)):
        p_m = solve_targets(f, alt[m], targets)
        r_m, _ = resample_from(f, noise + alt[m], targets)
        rows["plain"].append([turnover(a, b) for a, b in zip(base_plain, p_m)])
        rows["resampled"].append([turnover(a, b) for a, b in zip(base_rs, r_m)])

    def summ(tab):
        vals = np.array([[np.nan if x is None else x for x in r] for r in tab], dtype=float)
        per_target = np.nanmean(vals, axis=0)
        return {"mean_turnover": float(np.nanmean(vals)), "worst_turnover": float(np.nanmax(vals)),
                "mean_turnover_per_target": [float(x) for x in per_target]}

    out = {"n_perturbations": int(len(alt)), "n_draws": int(n_draws), "seed": int(seed),
           "metric": "turnover = 0.5 * sum|w - w_base|: share of the portfolio that changes when the inputs move "
                     "within the firms' disagreement (0 = identical mixes, 1 = nothing in common)",
           "plain": {**summ(rows["plain"]), **_describe(f, base_plain)},
           "resampled": {**summ(rows["resampled"]), **_describe(f, base_rs)}}
    p, r = out["plain"]["mean_turnover"], out["resampled"]["mean_turnover"]
    out["improvement"] = (1 - r / p) if p > 0 else None
    return out


# ------------------------------------------------------------------ recommendation stability

def recommendation_stability(persona, products: Dict[str, Product], order: List[str], cands, results, paths,
                             summary: Dict[str, Any], shocks: np.ndarray, corr: np.ndarray, evaluate, sched_for,
                             ci_label: str, n_perturb: int = 6, top_k: int = 8, seed: int = 23,
                             spec_for=None, objective: str = "ce", crra: float = 3.0) -> Dict[str, Any]:
    """Does the recommendation survive forecast error? Re-simulate the winner, the runner-up, the current portfolio
    and the best other plans (by bad-case wealth among those meeting the success target) under n_perturb
    alternative sets of expected returns drawn from the firms' disagreement (the same market shocks), and report
    how often the winner is still the best of them, how often it still beats the current portfolio, and its
    average rank. Same rule as the evaluator: among plans meeting the success target, the highest certainty-equivalent
    spending (objective="ce"; "p10": 10th-percentile after-tax wealth at the evaluation age)."""
    from evaluator import certainty_equivalent_spending, success_to, wealth_at_eval
    by_label = {r.candidate.label: r for r in results}
    target = persona.min_success_probability
    winner = summary.get("winner_label")
    runner = summary.get("runner_up_label")
    if not winner or winner == ci_label:
        return {"skipped": "the recommendation is to keep the current portfolio"}

    def p10_of(r, pth):
        return float(np.quantile(wealth_at_eval(r, pth, persona), 0.10))

    ok = [r for r in results if success_to(r, persona) >= target]
    def obj_of(r, pth):
        if objective == "ce":
            return certainty_equivalent_spending(r, wealth_at_eval(r, pth, persona), crra)
        return p10_of(r, pth)

    ok.sort(key=lambda r: -obj_of(r, paths[r.candidate.label]))
    picks = [winner, runner, ci_label] + [r.candidate.label for r in ok]
    labels = []
    for lab in picks:
        if lab and lab in by_label and lab not in labels:
            labels.append(lab)
        if len(labels) >= top_k:
            break
    cand_by = {c.label: c for c in cands}
    alt, _ = mu_draws(products, order, n_perturb, seed)
    fees = np.array([products[p].expense_ratio for p in order])
    base = np.array([products[p].expected_return for p in order])
    alt = alt - alt.mean(axis=0) + (base - fees) if n_perturb > 1 else (base - fees)[None, :]
    alt = alt + fees  # the engine takes expected returns before fees
    n_paths = shocks.shape[0]
    stays, beats_ci, ranks, rows = 0, 0, [], []
    for m in range(len(alt)):
        mu_paths = np.tile(alt[m], (n_paths, 1))
        score = {}
        for lab in labels:
            c = cand_by[lab]
            r, pth = evaluate(persona, products, c, shocks, order, corr, mu_paths=mu_paths, trad_schedule=sched_for(c),
                              transition=spec_for(c) if spec_for else None)
            score[lab] = (success_to(r, persona), obj_of(r, pth), p10_of(r, pth))
        eligible = sorted((lab for lab in labels if score[lab][0] >= target), key=lambda l: -score[l][1])
        rank = eligible.index(winner) + 1 if winner in eligible else None
        best = eligible[0] if eligible else None
        stays += best == winner
        beats_ci += score[winner][1] > score[ci_label][1]
        ranks.append(rank)
        rows.append({"best": best, "winner_rank": rank, "winner_success": score[winner][0],
                     "winner_p10": score[winner][2], "ci_p10": score[ci_label][2],
                     "winner_objective": score[winner][1], "ci_objective": score[ci_label][1]})
    n = len(alt)
    found = [r for r in ranks if r is not None]
    # the claimed gain over today's plan under each forecast: a range, not one number
    gains = [r["winner_objective"] / r["ci_objective"] - 1 for r in rows if r["ci_objective"] and r["ci_objective"] > 0]
    return {"n_perturbations": n, "plans_compared": labels, "winner": winner,
            "gain_vs_current": ({"min": float(min(gains)), "median": float(np.median(gains)), "max": float(max(gains))}
                                if gains else None),
            "winner_stays_best": stays / n, "winner_beats_current": beats_ci / n,
            "winner_mean_rank": float(np.mean(found)) if found else None,
            "winner_fails_target": sum(r is None for r in ranks) / n,
            "objective": objective,
            "rule": "same as the evaluator: among plans meeting the success target, highest "
                    + ("certainty-equivalent spending" if objective == "ce" else "10th-percentile wealth"),
            "rows": rows}


def robust_tie_scores(persona, products: Dict[str, Product], order: List[str], cands, results, paths, labels,
                      shocks: np.ndarray, corr: np.ndarray, evaluate, sched_for, spec_for=None, crra: float = 3.0,
                      n_perturb: int = 6, seed: int = 23) -> Dict[str, Any]:
    """Minimax regret over forecast error (Savage 1951) for a short list of plans the evaluator cannot separate.

    Scenarios: the consensus forecast (the plans' own paths) and n_perturb alternative sets of expected returns drawn
    from the firms' disagreement (src/scenarios_cma, the same draws as recommendation_stability), on the same market
    shocks. In each scenario a plan's regret is the best certainty-equivalent spending of the short list minus its
    own; its score is minus its worst regret. The plan that is never far from the best, whichever firm is right, wins.
    No tuning parameter. Returns {"scores": {label: -max regret}, "regret": {label: [per scenario]}, ...}."""
    from evaluator import certainty_equivalent_spending, wealth_at_eval
    by_label = {r.candidate.label: r for r in results}
    cand_by = {c.label: c for c in cands}
    labels = [l for l in labels if l in by_label and l in cand_by]
    if len(labels) < 2:
        return {"scores": {}, "skipped": "fewer than two plans to compare"}
    ce = {l: [certainty_equivalent_spending(by_label[l], wealth_at_eval(by_label[l], paths[l], persona), crra)]
          for l in labels}
    alt, _ = mu_draws(products, order, n_perturb, seed)
    fees = np.array([products[p].expense_ratio for p in order])
    base = np.array([products[p].expected_return for p in order])
    alt = alt - alt.mean(axis=0) + (base - fees) if n_perturb > 1 else (base - fees)[None, :]
    alt = alt + fees  # the engine takes expected returns before fees
    n_paths = shocks.shape[0]
    for m in range(len(alt)):
        mu_paths = np.tile(alt[m], (n_paths, 1))
        for l in labels:
            c = cand_by[l]
            r, pth = evaluate(persona, products, c, shocks, order, corr, mu_paths=mu_paths,
                              trad_schedule=sched_for(c), transition=spec_for(c) if spec_for else None)
            ce[l].append(certainty_equivalent_spending(r, wealth_at_eval(r, pth, persona), crra))
    M = np.array([ce[l] for l in labels])  # plans x scenarios
    regret = M.max(axis=0)[None, :] - M
    worst = regret.max(axis=1)
    return {"scores": {l: float(-w) for l, w in zip(labels, worst)},
            "regret": {l: [float(x) for x in row] for l, row in zip(labels, regret)},
            "ce_by_scenario": {l: [float(x) for x in ce[l]] for l in labels},
            "n_scenarios": int(M.shape[1]), "rule": "minimax regret of certainty-equivalent spending over the "
            "consensus and the firms' disagreement"}
