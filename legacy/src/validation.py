"""Validation (spec section 6): convergence, bootstrap bands, historical stress replays, Sharpe-difference test,
and a year-1 reconciliation of the engine against independent hand formulas.
"""
from __future__ import annotations

import copy
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

import snapshots as snap
from engine import client_rates, evaluate, make_shocks, sale_tax_rate
from models import ACCOUNTS, Candidate, Persona, Product
from scenarios import ScenarioSet, from_shocks, product_history
from tax import (DEFERRAL_LIMIT, ROTH_CATCHUP_WAGE_THRESHOLD, TOTAL_DC_LIMIT, deferral_limit, rmd_factor,
                 rmd_start_age)

STRESS_WINDOWS = {"2000-02 dot-com": ("2000-01-01", "2002-12-31"), "2008-09 financial crisis": ("2008-01-01", "2009-12-31"),
                  "2020 pandemic": ("2020-01-01", "2020-12-31"), "2022 rates and inflation": ("2022-01-01", "2022-12-31")}


def convergence(persona, products, cand, corr, order, sizes=(500, 1000, 2000, 4000), seed=42) -> Dict[str, object]:
    """Monte Carlo error = sd / sqrt(N); change in results as N doubles (target < 0.5%)."""
    years = persona.horizon_age - persona.age
    rows = []
    for n in sizes:
        r, paths = evaluate(persona, products, cand, make_shocks(len(order), years, n, seed=seed, corr=corr), order, corr)
        p = r.success_probability
        w = paths[:, -1]
        rows.append({"n_paths": n, "success": p, "success_se": float(np.sqrt(p * (1 - p) / n)),
                     "median_wealth": float(np.median(w)), "mean_wealth_se": float(w.std(ddof=1) / np.sqrt(n))})
    for a, b in zip(rows, rows[1:]):
        b["median_change_vs_previous"] = (b["median_wealth"] / a["median_wealth"] - 1) if a["median_wealth"] else None
    last = rows[-1].get("median_change_vs_previous")
    return {"rows": rows, "converged_within_0_5pct": bool(last is not None and abs(last) < 0.005)}


def bootstrap_bands(paths: np.ndarray, failed: np.ndarray, n_boot: int = 500, seed: int = 0) -> Dict[str, List[float]]:
    """90% bands on P(success) and median final wealth by resampling simulated paths."""
    rng = np.random.default_rng(seed)
    n = len(failed)
    succ, med = [], []
    for _ in range(n_boot):
        i = rng.integers(0, n, n)
        succ.append(1 - failed[i].mean())
        med.append(np.median(paths[i, -1]))
    return {"success_90": [float(np.quantile(succ, 0.05)), float(np.quantile(succ, 0.95))],
            "median_wealth_90": [float(np.quantile(med, 0.05)), float(np.quantile(med, 0.95))]}


def _annual_history(products, order, start, end) -> Optional[np.ndarray]:
    hist = product_history(products, order)
    h = hist[(hist.index >= start) & (hist.index <= end)]
    if h.empty:
        return None
    ann = (1 + h.fillna(0.0)).groupby(h.index.year).prod() - 1  # calendar-year returns; partial years compound
    out = np.zeros((len(ann), len(order)))
    for k, p in enumerate(order):
        if p in ann:
            out[:, k] = ann[p].values
        else:  # no history (fixed annuity, no proxy): its expected return
            out[:, k] = products[p].expected_return
    return out


def stress_replays(persona, products, cand, corr, order, ci: Candidate, n_paths: int = 1000, seed: int = 42,
                   start_ages: Sequence[int] = (60, 70)) -> List[Dict[str, object]]:
    """Replace the years from `start_age` with the actual calendar-year proxy returns of each crisis window."""
    years = persona.horizon_age - persona.age
    base = from_shocks(make_shocks(len(order), years, n_paths, seed=seed, corr=corr), products, order)
    out = []
    for name, (s, e) in STRESS_WINDOWS.items():
        hist = _annual_history(products, order, s, e)
        if hist is None:
            continue
        for age in start_ages:
            t0 = age - persona.age
            if t0 < 0 or t0 + len(hist) > years:
                continue
            r = base.returns.copy()
            r[:, t0:t0 + len(hist), :] = hist[None, :, :]
            sc = ScenarioSet(f"stress {name}", r, order)
            row = {"window": name, "start_age": age, "years": len(hist)}
            for label, c in (("ci", ci), ("pi", cand)):
                res, paths = evaluate(persona, products, c, sc, order, corr)
                row[f"ruin_{label}"] = 1 - res.success_probability
                row[f"median_wealth_horizon_{label}"] = float(np.median(paths[:, -1]))
                t1 = min(t0 + len(hist), paths.shape[1] - 1)
                row[f"median_drawdown_{label}"] = float(np.median(paths[:, t1] / np.maximum(paths[:, t0], 1) - 1))
            row["within_limit"] = row["ruin_pi"] <= 1 - persona.min_success_probability + 1e-12
            out.append(row)
    return out


def sharpe_difference_test(r_pi: np.ndarray, r_ci: np.ndarray, periods: int = 12, n_boot: int = 2000,
                           block: int = 12, seed: int = 0) -> Dict[str, float]:
    """Block-bootstrap test of Sharpe(PI) - Sharpe(CI) = 0 on paired monthly returns (spec 6)."""
    r_pi, r_ci = np.asarray(r_pi, float), np.asarray(r_ci, float)
    sr = lambda x: x.mean() / x.std(ddof=1) * np.sqrt(periods)  # noqa: E731
    d0 = sr(r_pi) - sr(r_ci)
    rng = np.random.default_rng(seed)
    T = len(r_pi)
    diffs = []
    for _ in range(n_boot):
        idx = np.concatenate([np.arange(s, s + block) % T for s in rng.integers(0, T, T // block + 1)])[:T]
        diffs.append(sr(r_pi[idx]) - sr(r_ci[idx]))
    diffs = np.array(diffs)
    p = float(2 * min((diffs - d0 <= -abs(d0)).mean(), (diffs - d0 >= abs(d0)).mean()))
    return {"sharpe_pi": float(sr(r_pi)), "sharpe_ci": float(sr(r_ci)), "difference": float(d0),
            "ci90": [float(np.quantile(diffs, 0.05)), float(np.quantile(diffs, 0.95))], "p_value": min(1.0, p),
            "significant_at_10pct": p < 0.10, "months": T}


def reconcile_year1(persona: Persona, products: Dict[str, Product], cand: Optional[Candidate], order) -> Dict[str, object]:
    """Year-1 contributions, match, RMD, fund fees and switching cost by hand vs the engine (to the dollar)."""
    working = persona.age < persona.retirement_age
    want = persona.annual_401k_contribution if working else 0.0
    lim = DEFERRAL_LIMIT + (11_250 if 60 <= persona.age <= 63 else 8_000 if persona.age >= 50 else 0)
    d = min(want, lim)
    roth = max(0.0, d - DEFERRAL_LIMIT) if (working and persona.annual_income > ROTH_CATCHUP_WAGE_THRESHOLD) else 0.0
    match = max(0.0, min(persona.employer_match, TOTAL_DC_LIMIT - d)) if working else 0.0
    rmd_hand = 0.0
    if persona.age >= rmd_start_age(persona.age):
        trad = sum(h.value for h in persona.current_portfolio if h.account in ("trad_401k", "trad_ira"))
        rmd_hand = trad / rmd_factor(persona.age)
    fees_hand = sum(h.value * products[h.product_id].expense_ratio for h in persona.current_portfolio)
    hand = {"deferral_total": d + match if working else 0.0, "roth_catch_up": roth, "employer_match": match,
            "rmd": rmd_hand, "fund_fees_year1_on_start_values": fees_hand}
    ci = Candidate("CI", persona.current_weights(), copy.deepcopy(cand.policy) if cand else None, is_ci=True)
    from optimizer import base_policy
    ci.policy = base_policy(persona)
    zero = np.zeros((1, persona.horizon_age - persona.age, len(order)))
    r_ci, _ = evaluate(persona, products, ci, zero, order, np.eye(len(order)))
    eng = {"deferral_total": float(r_ci.extra["contrib_by_age"][0]), "rmd": float(r_ci.extra["rmd_by_age"][0])}
    out = {"hand": hand, "engine": eng,
           "match": {k: abs(hand[k] - eng[k]) < 1.0 for k in eng}, "tolerance_usd": 1.0}
    if cand is not None:
        from engine import switching
        sw = switching(persona, products, cand, order)
        rates = client_rates(persona)
        exit_hand = tax_hand = 0.0
        for row in sw.rows:  # recompute each line independently from the holdings
            p = products[row["product_id"]]
            exit_hand += row["sold"] * p.exit_charge
            if row["account"] == "taxable" and row["current_value"] > 0:
                bas = sum(h.cost_basis for h in persona.current_portfolio
                          if h.account == "taxable" and h.product_id == row["product_id"])
                gf = max(0.0, 1 - bas / row["current_value"])
                tax_hand += row["sold"] * gf * sale_tax_rate(p.tax_class, rates)
        out["switching"] = {"hand_exit": exit_hand, "engine_exit": sw.exit, "hand_tax": tax_hand, "engine_tax": sw.tax,
                            "match": abs(exit_hand - sw.exit) < 1.0 and abs(tax_hand - sw.tax) < 1.0}
    out["all_match"] = all(out["match"].values()) and out.get("switching", {}).get("match", True)
    return out
