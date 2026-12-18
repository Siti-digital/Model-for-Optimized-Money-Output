"""Candidate mixes from a constrained Markowitz efficient frontier (step 3).

For each target volatility inside the client's band, find the mix with the highest expected return
(net of fund fees) subject to:
  Client limits (risk profile)
  - equity share inside the profile's equity range (a balanced product counts as 60% equity)
  - commodities in total, gold and any single commodity under their caps
  - volatility at most the target
  House investment policy (data/policy.json: documented policy choices, like a firm's IPS)
  - only model-eligible products: funds open to new money (no legacy share classes, insurance contracts,
    bank deposits, single stocks, or blended funds)
  - core index funds at most 35% each and at least 70% together; satellites at most 10% each
  - category caps (cash, real estate, credit, sector/factor tilts, alternatives, digital assets)
  - international equity 20-40% of all equity; munis only when most money is taxable
  - no position under 2% (small weights are dropped and the problem re-solved)
Markowitz alone piles into whatever the forecasts rate slightly higher; the policy keeps mixes recommendable.
Solved with SLSQP (scipy). The result is 3-5 distinct mixes, each rounded to whole percent.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import minimize

from models import Persona, Product

ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = ROOT / "data" / "policy.json"
BALANCED_EQUITY_SHARE = 0.6
ROUND_TO = 0.01
PRUNE_ROUNDS = 30  # each round bans more products, so this terminates; 30 is ample
# Never bought into a model mix (they can still be current holdings).
MODEL_EXCLUDED_CATEGORIES = {"Legacy & concentrated", "Annuities & insurance", "Bank & government savings"}
MODEL_EXCLUDED_VEHICLES = {"Individual stock", "Fixed annuity", "Fixed indexed annuity", "Income annuity",
                           "Variable annuity", "Bank deposit", "Savings bond"}


def load_policy(path: Path = POLICY_PATH) -> Optional[Dict[str, Any]]:
    return json.loads(path.read_text()) if path.exists() else None


def model_eligible(p: Product) -> bool:
    return (p.open_to_new_money and p.category not in MODEL_EXCLUDED_CATEGORIES
            and p.vehicle not in MODEL_EXCLUDED_VEHICLES)


def _equity_vec(products, order):
    return np.array([1.0 if products[p].asset_class == "equity" else
                     BALANCED_EQUITY_SHARE if products[p].asset_class == "balanced" else 0.0 for p in order])


def _setup(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
           policy: Optional[Dict[str, Any]]):
    mu = np.array([products[p].expected_return - products[p].expense_ratio for p in order])
    sig = np.array([products[p].volatility for p in order])
    cov = np.outer(sig, sig) * corr
    eligible = np.array([model_eligible(products[p]) for p in order])
    is_comm = np.array([products[p].is_commodity for p in order], dtype=float)
    is_gold = np.array([products[p].asset_class == "gold" for p in order], dtype=float)
    single = np.array([products[p].single_commodity for p in order])
    eq = _equity_vec(products, order)
    cat = [products[p].category for p in order]

    hi = np.where(eligible, 1.0, 0.0)
    hi = np.where(single, np.minimum(hi, persona.max_single_commodity_weight), hi)
    ones = np.ones(len(order))
    cons = [
        {"type": "eq", "fun": lambda w: w.sum() - 1.0, "jac": lambda w: ones},
        _lin(-is_comm, persona.max_commodity_weight),
        _lin(-is_gold, persona.max_gold_weight),
        _lin(eq, -persona.equity_min),
        _lin(-eq, persona.equity_max),
    ]
    applied: List[str] = []
    if policy:
        core_ids = set(policy["core"]["ids"])
        core = np.array([p in core_ids for p in order])
        hi = np.where(core, np.minimum(hi, policy["core"]["max_weight"]),
                      np.minimum(hi, policy["satellite_max_weight"]))
        applied.append(f"core funds <= {policy['core']['max_weight']:.0%} each, satellites <= "
                       f"{policy['satellite_max_weight']:.0%} each")
        excluded = set(policy.get("excluded_categories", {}).get("list", []))
        level = persona.risk_level or 3
        min_level = {k: v for k, v in policy.get("category_min_risk_level", {}).items() if not k.startswith("_")}
        for i, c in enumerate(cat):
            if c in excluded or level < min_level.get(c, 0):
                hi[i] = 0.0
        if excluded:
            applied.append("excluded from mixes: " + ", ".join(sorted(excluded)))
        for c, lvl in min_level.items():
            if level < lvl:
                applied.append(f"{c}: not allowed below risk level {lvl}")
        totals = persona.account_totals()
        taxable_share = totals["taxable"] / max(persona.total_value, 1e-9)
        muni_min = policy.get("municipal_bonds_min_taxable_share", {}).get("value")
        if muni_min is not None and taxable_share < muni_min:
            for i, p in enumerate(order):
                if products[p].tax_class == "muni":
                    hi[i] = 0.0
            applied.append(f"munis excluded (taxable share {taxable_share:.0%} < {muni_min:.0%})")
        sat_max = policy.get("satellite_total_max")
        if sat_max is not None:
            sat = (~core).astype(float)
            cons.append(_lin(-sat, sat_max))
            applied.append(f"satellites together <= {sat_max:.0%}")
        if core[eligible & (hi > 0)].any():
            m = policy["core"]["min_total"]
            cons.append(_lin(core.astype(float), -m))
            applied.append(f"core funds >= {m:.0%} of the mix")
        for c, cap in policy.get("category_caps", {}).items():
            vec = np.array([x == c for x in cat], dtype=float)
            if vec.any():
                cons.append(_lin(-vec, cap))
        applied.append("category caps: " + ", ".join(f"{c} <= {v:.0%}" for c, v in policy.get("category_caps", {}).items()))
        intl = np.array([x == "International equity" for x in cat], dtype=float)
        band = policy.get("international_share_of_equity")
        if band and (intl * (hi > 0)).any():
            lo_s, hi_s = band["min"], band["max"]
            cons.append(_lin(intl - lo_s * eq, 0.0))
            cons.append(_lin(hi_s * eq - intl, 0.0))
            applied.append(f"international equity {lo_s:.0%}-{hi_s:.0%} of equity")
    bounds = [(0.0, float(h)) for h in hi]
    min_pos = policy.get("min_position", 0.0) if policy else 0.0
    return mu, cov, bounds, cons, min_pos, applied


def _lin(a: np.ndarray, b: float) -> Dict[str, Any]:
    """Linear inequality a @ w + b >= 0 with its exact gradient (SLSQP otherwise differences every product)."""
    a = np.asarray(a, dtype=float)
    return {"type": "ineq", "fun": lambda w, a=a, b=b: a @ w + b, "jac": lambda w, a=a: a}


def _solve(fun, x0, bounds, cons, jac=None):
    res = minimize(fun, x0, method="SLSQP", jac=jac, bounds=bounds, constraints=cons,
                   options={"maxiter": 500, "ftol": 1e-12})
    return res.x if res.success else None


def _solve_pruned(fun, x0, bounds, cons, min_pos, jac=None):
    """Solve; then drop positions below min_pos and re-solve, until none are left (or it stops being feasible)."""
    w = _solve(fun, x0, bounds, cons, jac)
    if w is None or min_pos <= 0:
        return w
    b = list(bounds)
    for _ in range(PRUNE_ROUNDS):
        small = (w > 1e-6) & (w < min_pos - 1e-9)
        if not small.any():
            return w
        b_drop = [(0.0, 0.0) if s else bb for s, bb in zip(small, b)]
        w2 = _solve(fun, w * ~small / max((w * ~small).sum(), 1e-9), b_drop, cons, jac)
        if w2 is None:  # the solver can fail from that start: try again from a clean feasible start
            w2 = _solve(fun, _feasible_start(b_drop), b_drop, cons, jac)
        if w2 is None:
            # dropping them breaks a rule (e.g. the international share of equity needs that fund): hold each at
            # least at the minimum position instead, rather than returning a mix with a sub-minimum position
            b_raise = [(max(bb[0], min_pos), max(bb[1], min_pos)) if s else bb for s, bb in zip(small, b)]
            w2 = _solve(fun, np.where(small, min_pos, w) / max(np.where(small, min_pos, w).sum(), 1e-9), b_raise,
                        cons, jac)
            if w2 is None:
                return w
            b = b_raise
        else:
            b = b_drop
        w = w2
    return w


def _feasible_start(bounds) -> np.ndarray:
    hi = np.array([b[1] for b in bounds])
    return hi / hi.sum() if hi.sum() > 0 else hi


def _max_return_at(mu, cov, bounds, cons, target_vol, x0, min_pos=0.0):
    c = cons + [{"type": "ineq", "fun": lambda w: target_vol ** 2 - w @ cov @ w, "jac": lambda w: -2.0 * (cov @ w)}]
    return _solve_pruned(lambda w: -(mu @ w), x0, bounds, c, min_pos, jac=lambda w: -mu)


def frontier(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
             n_points: int = 12, policy: Optional[Dict[str, Any]] = None) -> Dict[str, object]:
    """Minimum-variance point, maximum-return point and the curve between them (for display and targeting)."""
    mu, cov, bounds, cons, min_pos, applied = _setup(persona, products, order, corr, policy)
    x0 = _feasible_start(bounds)
    w_min = _solve_pruned(lambda w: w @ cov @ w, x0, bounds, cons, min_pos, jac=lambda w: 2.0 * (cov @ w))
    w_max = _solve_pruned(lambda w: -(mu @ w), x0, bounds, cons, min_pos, jac=lambda w: -mu)
    if w_min is None or w_max is None:
        raise ValueError("The client's limits and the investment policy cannot all be met with these products "
                         "(check the equity range, commodity caps and which products are open to new money).")
    v_lo, v_hi = float(np.sqrt(w_min @ cov @ w_min)), float(np.sqrt(w_max @ cov @ w_max))
    curve = []
    for v in np.linspace(v_lo, v_hi, n_points):
        w = _max_return_at(mu, cov, bounds, cons, v, w_min)
        if w is not None:
            curve.append({"volatility": float(np.sqrt(w @ cov @ w)), "expected_return": float(mu @ w)})
    return {"mu": mu, "cov": cov, "bounds": bounds, "cons": cons, "w_min": w_min, "min_pos": min_pos,
            "applied": applied, "vol_min": v_lo, "vol_max": v_hi, "curve": curve}


ROUND_STEPS = (0.01, 0.005, 0.001)  # try whole percent first, then finer, until every rule still holds


def _round_step(w: np.ndarray, step: float, ub: np.ndarray, min_pos: float) -> np.ndarray:
    """Largest-remainder rounding to multiples of `step` on the mix's own holdings (sums to exactly 1)."""
    w = np.where(w < max(min_pos - 1e-9, 1e-9), 0.0, w)
    w = w / w.sum()
    units = w / step
    r = np.floor(units + 1e-9)
    r = np.minimum(r, np.floor(ub / step + 1e-9))
    left = int(round(1 / step - r.sum()))
    order = np.argsort(-(units - r))
    for i in order:
        if left <= 0:
            break
        if w[i] > 0 and (r[i] + 1) * step <= ub[i] + 1e-12:
            r[i] += 1
            left -= 1
    return r * step


def _satisfies(w: np.ndarray, bounds, cons, tol: float = 1e-9) -> bool:
    if abs(w.sum() - 1.0) > 1e-9:
        return False
    if any(x < lo - tol or x > hi + tol for x, (lo, hi) in zip(w, bounds)):
        return False
    for c in cons:
        v = c["fun"](w)
        if (c["type"] == "eq" and abs(v) > 1e-9) or (c["type"] == "ineq" and v < -tol):
            return False
    return True


def _round(w: np.ndarray, bounds, min_pos: float = 0.0, cons=()) -> np.ndarray:
    """Round for readability without breaking any rule: whole percent if every constraint (caps, category limits,
    international share, core minimum...) still holds, else 0.5%, else 0.1%, else the exact solver weights."""
    ub = np.array([b[1] for b in bounds])
    for step in ROUND_STEPS:
        r = _round_step(w, step, ub, min_pos)
        if _satisfies(r, bounds, cons):
            return r
    return np.clip(w, 0.0, 1.0) / np.clip(w, 0.0, 1.0).sum()


_PREP_CACHE: Dict[str, Any] = {}


def _prep_key(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
              policy: Optional[Dict[str, Any]]) -> str:
    """Everything the frontier depends on: the client's limits, the products' numbers and labels, the
    correlations and the policy."""
    import hashlib
    lim = [persona.min_volatility, persona.max_volatility, persona.equity_min, persona.equity_max,
           persona.max_commodity_weight, persona.max_gold_weight, persona.max_single_commodity_weight,
           persona.risk_level, round(persona.account_totals()["taxable"] / max(persona.total_value, 1e-9), 9)]
    prod = [(p, products[p].expected_return, products[p].volatility, products[p].expense_ratio, products[p].category,
             products[p].vehicle, products[p].asset_class, products[p].tax_class, products[p].open_to_new_money,
             products[p].single_commodity) for p in order]
    h = hashlib.sha1(json.dumps([lim, prod, policy], sort_keys=True, default=str).encode())
    h.update(np.ascontiguousarray(corr, dtype=float).tobytes())
    return h.hexdigest()


def _prepare(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
             policy: Optional[Dict[str, Any]]):
    """Resolve the policy and build the frontier (cached on its inputs: a run builds it up to three times).
    Returns (frontier dict, effective policy, active policy, relaxed)."""
    key = _prep_key(persona, products, order, corr, policy)
    if key in _PREP_CACHE:
        return _PREP_CACHE[key]
    out = _prepare_uncached(persona, products, order, corr, policy)
    if len(_PREP_CACHE) > 32:
        _PREP_CACHE.clear()
    _PREP_CACHE[key] = out
    return out


def _prepare_uncached(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
                      policy: Optional[Dict[str, Any]]):
    # policy: None -> data/policy.json; a dict -> that policy (edited in the UI); {"enabled": false} -> none
    policy = load_policy() if policy is None else policy
    if policy is not None and policy.get("enabled") is False:
        policy = None
    effective = policy
    if policy and not any(products[p].category for p in order):
        policy = None  # custom universe without categories: client limits only
    relaxed = None
    try:
        f = frontier(persona, products, order, corr, policy=policy)
    except ValueError as e:
        if policy is None:
            raise
        relaxed = f"Investment policy relaxed: {e}"
        policy = None
        f = frontier(persona, products, order, corr, policy=None)
    return f, effective, policy, relaxed


def _point(f, w) -> Dict[str, float]:
    return {"volatility": float(np.sqrt(w @ f["cov"] @ w)), "expected_return": float(f["mu"] @ w)}


def mix_at_volatility(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
                      target_vol: float, policy: Optional[Dict[str, Any]] = None):
    """Highest after-fee expected return with volatility <= target_vol (clipped to what is achievable), under the
    persona's limits and the policy; pruned and rounded. Returns (weights, stats)."""
    f, _, _, relaxed = _prepare(persona, products, order, corr, policy)
    v = min(max(target_vol, f["vol_min"]), f["vol_max"])
    w = _max_return_at(f["mu"], f["cov"], f["bounds"], f["cons"], v, f["w_min"], f["min_pos"])
    if w is None:
        raise ValueError(f"No mix found at volatility {target_vol:.1%}.")
    w = _round(w, f["bounds"], f["min_pos"], f["cons"])
    return ({p: float(x) for p, x in zip(order, w) if x > 1e-9},
            {**_point(f, w), "target_volatility": float(target_vol), "relaxed": relaxed})


def band_targets(persona: Persona, f: Dict[str, Any], n_mixes: int) -> Tuple[np.ndarray, float, float]:
    """n_mixes target volatilities spread evenly over the client's band, clipped to what is achievable."""
    hi = min(persona.max_volatility - 0.002, f["vol_max"])  # small margin so rounding stays under the cap
    hi = max(hi, f["vol_min"])  # cap below the least risky achievable mix: offer that mix (the evaluator flags it)
    lo = min(max(persona.min_volatility, f["vol_min"]), hi)
    targets = np.linspace(lo, hi, n_mixes) if n_mixes > 1 else np.array([hi])
    return targets, lo, hi


def solve_targets(f: Dict[str, Any], mu: np.ndarray, targets, prune: bool = True,
                  round_: bool = True) -> List[Optional[np.ndarray]]:
    """The plain (point-estimate) frontier: for each target volatility, the max-return mix for this mu."""
    out = []
    for v in targets:
        w = _max_return_at(mu, f["cov"], f["bounds"], f["cons"], v, f["w_min"], f["min_pos"] if prune else 0.0)
        if w is not None and round_:
            w = _round(w, f["bounds"], f["min_pos"], f["cons"])
        out.append(w)
    return out


def project(f: Dict[str, Any], target: np.ndarray, vol_cap: float) -> Optional[np.ndarray]:
    """The feasible mix nearest to `target` (least squares) under every rule, the volatility cap and the minimum
    position (weights under it are dropped and the projection re-solved). Turns an averaged mix into a valid one."""
    cov = f["cov"]
    cons = f["cons"] + [{"type": "ineq", "fun": lambda w: vol_cap ** 2 - w @ cov @ w,
                         "jac": lambda w: -2.0 * (cov @ w)}]
    x0 = np.clip(target, 0, None)
    x0 = x0 / x0.sum() if x0.sum() > 0 else _feasible_start(f["bounds"])
    return _solve_pruned(lambda w: float(((w - target) ** 2).sum()), x0, f["bounds"], cons, f["min_pos"],
                         jac=lambda w: 2.0 * (w - target))


def efficient_mixes(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
                    n_mixes: int = 7, policy: Optional[Dict[str, Any]] = None, resample: int = 0, seed: int = 7
                    ) -> Tuple[List[Dict[str, float]], Dict[str, object]]:
    """n_mixes frontier mixes spread evenly across the client's volatility band (clipped to what is achievable).
    Returns are after fund fees and before tax (mu = expected return - expense ratio). The house policy applies to
    catalogue products; if it cannot be met (e.g. a custom universe), it is relaxed and the trace says so.
    resample > 0: the resampled frontier (src/robust.py) with that many draws of mu; 0: the plain frontier."""
    f, effective, policy, relaxed = _prepare(persona, products, order, corr, policy)
    targets, lo, hi = band_targets(persona, f, n_mixes)
    robust_info = None
    if resample and resample > 0:
        from robust import resampled_weights
        ws, robust_info = resampled_weights(f, products, order, targets, n_draws=int(resample), seed=seed)
    else:
        ws = solve_targets(f, f["mu"], targets)
    mixes, points, seen = [], [], set()
    for v, w in zip(targets, ws):
        if w is None:
            continue
        key = tuple(np.round(w, 4))
        if key in seen:
            continue
        seen.add(key)
        mixes.append({p: float(x) for p, x in zip(order, w) if x > 1e-9})
        points.append({"target_volatility": float(v), **_point(f, w)})
    if not mixes:
        raise ValueError("No efficient mix fits inside the client's volatility band.")
    info = {"vol_min": f["vol_min"], "vol_max": f["vol_max"], "band": [lo, hi], "curve": f["curve"],
            "points": points, "method": "resampled" if robust_info else "plain", "robust": robust_info,
            "policy": {"applied": f["applied"], "relaxed": relaxed, "active": policy is not None,
                       "settings": effective}}
    return mixes, info
