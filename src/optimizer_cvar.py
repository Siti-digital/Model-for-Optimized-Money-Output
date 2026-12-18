"""Mean-CVaR mixes with fixed switching costs, and Black-Litterman returns (ported from the team's earlier engine,
spec 5.2-5.3). They join the step 3 candidates as type "cvar" and go through the same location, exact switching
cost, simulation and evaluator as every other mix.

black_litterman  implied equilibrium returns pi = delta Cov w_mkt plus views; mu_BL =
                 [(tau Cov)^-1 + P' Omega^-1 P]^-1 [(tau Cov)^-1 pi + P' Omega^-1 q] (He-Litterman Omega)
bl_products      the prior from 60/40 market weights over the catalogue's equity and bond products, the views =
                 the forecasts (one view per product): forecasts shrunk towards equilibrium
mean_cvar_milp   max mean wealth - lambda * CVaR_95 of the shortfall vs keeping everything, over simulated futures;
                 per current holding: sell fraction y in [0, 1] and a "touched" binary z with a fixed ticket cost;
                 buys inside the same account (no transfers between account types); cost of selling = exit charge +
                 realised-gain tax at the client's rate (taxable account) + half spread. Rockafellar-Uryasev
                 linearisation, solved as a mixed-integer LP by HiGHS (scipy.optimize.milp).

Constraints: commodity, gold and single-commodity caps, the client's equity range, no product above 50%, and the
house investment policy itself (all its rules are linear: per-product bounds, core minimum, satellite total,
category caps, international share of equity). The volatility cap and the minimum position are applied afterwards
by projecting onto the policy (frontier.project, the same projection the resampled frontier uses).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


def _assumption(key: str, default):
    try:
        import snapshots as snap
        return snap.assumptions()[key]["value"]
    except Exception:  # noqa: BLE001
        return default


def black_litterman(cov: np.ndarray, w_mkt: np.ndarray, delta: float = 2.5, tau: float = 0.05,
                    P: Optional[np.ndarray] = None, q: Optional[np.ndarray] = None,
                    omega: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    pi = delta * cov @ w_mkt
    if P is None or q is None or len(q) == 0:
        return {"pi": pi, "mu_bl": pi.copy()}
    P = np.atleast_2d(P)
    q = np.asarray(q, float)
    if omega is None:  # He-Litterman: view uncertainty proportional to the prior's
        omega = np.diag(np.diag(P @ (tau * cov) @ P.T))
    tc_inv = np.linalg.inv(tau * cov)
    o_inv = np.linalg.inv(omega)
    post = np.linalg.inv(tc_inv + P.T @ o_inv @ P)
    return {"pi": pi, "mu_bl": post @ (tc_inv @ pi + P.T @ o_inv @ q), "posterior_cov": post}


def bl_products(products, order: List[str], corr: np.ndarray) -> Dict[str, Any]:
    """Black-Litterman expected returns per product: prior from 60/40 market weights, views = the forecasts."""
    mw = _assumption("bl_market_weights", {"equity": 0.6, "bond": 0.4})
    sig = np.array([products[p].volatility for p in order])
    cov = np.outer(sig, sig) * corr
    risky = sig > 0
    eq = [i for i, p in enumerate(order) if risky[i] and products[p].asset_class in ("equity", "balanced")]
    bd = [i for i, p in enumerate(order) if risky[i] and products[p].asset_class == "bond"]
    w = np.zeros(len(order))
    for grp, share in ((eq, mw["equity"]), (bd, mw["bond"])):
        for i in grp:
            w[i] = share / len(grp)
    if w.sum() == 0:
        w[risky] = 1 / max(risky.sum(), 1)
    w /= w.sum()
    idx = np.nonzero(risky)[0]
    q = np.array([products[order[i]].expected_return for i in idx])
    sub = cov[np.ix_(idx, idx)] + 1e-10 * np.eye(len(idx))
    out = black_litterman(sub, w[idx], P=np.eye(len(idx)), q=q)
    mu = np.array([products[p].expected_return for p in order], float)
    mu[idx] = out["mu_bl"]
    return {"mu_bl": dict(zip(order, mu)), "prior": dict(zip([order[i] for i in idx], out["pi"])),
            "market_weights": mw}


def linear_policy(f: Dict[str, Any], n: int):
    """The house policy's constraints from frontier._prepare as linear rows: every inequality g(w) = A w + c >= 0
    (they are all linear: caps, core minimum, satellite total, category caps, international share of equity),
    recovered exactly by evaluating g at 0 and at each unit vector; plus the per-product upper bounds."""
    rows = []
    for con in f["cons"]:
        if con["type"] != "ineq":
            continue
        g = con["fun"]
        c0 = float(g(np.zeros(n)))
        A = np.array([float(g(np.eye(n)[i])) - c0 for i in range(n)])
        rows.append((A, c0))
    upper = np.array([b[1] for b in f["bounds"]])
    return rows, upper


def mean_cvar_milp(persona, products, order: List[str], R: np.ndarray,
                   mu_override: Optional[Dict[str, float]] = None, gamma: float = 3.0,
                   policy_rows=None, upper: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """R: simulated annual gross returns (paths, years, products) in `order`. policy_rows / upper: the house policy
    as linear constraints on the final household weights (linear_policy)."""
    from engine import client_rates, sale_tax_rate
    from models import ACCOUNTS
    cfg = _assumption("milp", {"alpha": 0.95, "lambda": 1.0, "lambda_from_gamma": True, "scenarios": 800,
                               "fixed_cost_per_holding": 25.0, "min_horizon_years": 10, "max_product_weight": 0.5})
    tc = float(_assumption("transaction_cost", 0.001))
    alpha, lam, S_max, fixed = cfg["alpha"], cfg["lambda"], cfg["scenarios"], cfg["fixed_cost_per_holding"]
    if cfg.get("lambda_from_gamma"):  # risk weight tied to the client's risk aversion
        lam = max(lam, gamma - 1.0)
    H = min(max(cfg["min_horizon_years"], persona.retirement_age - persona.age), R.shape[1])
    rng = np.random.default_rng(0)
    pick = rng.choice(R.shape[0], size=min(S_max, R.shape[0]), replace=False)
    er = np.array([products[p].expense_ratio for p in order]) + float(getattr(persona, "advisory_fee", 0.0) or 0.0)
    Rs = R[pick, :H, :] - er
    if mu_override:
        mu = np.array([mu_override.get(p, products[p].expected_return) for p in order]) - er
        Rs = Rs + (mu - Rs.reshape(-1, len(order)).mean(axis=0))
    G = np.prod(1 + np.maximum(Rs, -0.95), axis=1) / (1 + persona.inflation) ** H  # (S, K) real growth
    S, K = G.shape
    rates = client_rates(persona)
    tau = {a: (1 - persona.heir_tax_rate) if a in ("trad_401k", "trad_ira") else 1.0 for a in ACCOUNTS}
    holds = []
    for a in ACCOUNTS:
        cur, bas = {}, {}
        for h in persona.current_portfolio:
            if h.account == a:
                cur[h.product_id] = cur.get(h.product_id, 0.0) + h.value
                bas[h.product_id] = bas.get(h.product_id, 0.0) + h.cost_basis
        for p, v in cur.items():
            gain = max(0.0, (v - bas[p]) / v) if a == "taxable" and v > 0 else 0.0
            tax = gain * sale_tax_rate(products[p].tax_class, rates) if a == "taxable" else 0.0
            locked = any(h.locked for h in persona.current_portfolio if h.account == a and h.product_id == p)
            holds.append((a, p, v, products[p].exit_charge + tax + 0.5 * tc, locked))
    accts = sorted({h[0] for h in holds})
    openk = [k for k, p in enumerate(order) if products[p].open_to_new_money]
    buys = [(a, k) for a in accts for k in openk]
    nH, nB = len(holds), len(buys)
    nv = 2 * nH + nB + 1 + S
    iy, iz, ib, izeta, iu = 0, nH, 2 * nH, 2 * nH + nB, 2 * nH + nB + 1
    total = persona.total_value
    pos = {p: i for i, p in enumerate(order)}
    const = np.zeros(S)
    Wy = np.zeros((S, nH))
    Wb = np.zeros((S, nB))
    for j, (a, p, v, c, _l) in enumerate(holds):
        const += v * G[:, pos[p]] * tau[a]
        Wy[:, j] = -v * G[:, pos[p]] * tau[a]
    for j, (a, k) in enumerate(buys):
        Wb[:, j] = G[:, k] * tau[a]
    cvec = np.zeros(nv)
    cvec[iy:iy + nH] = -Wy.mean(axis=0)
    cvec[ib:ib + nB] = -Wb.mean(axis=0)
    cvec[izeta] = lam
    cvec[iu:iu + S] = lam / ((1 - alpha) * S)
    rows, lo, hi = [], [], []

    def row(entries, l_, u_):
        r = np.zeros(nv)
        for i, val in entries:
            r[i] += val
        rows.append(r)
        lo.append(l_)
        hi.append(u_)

    wref = float(const.mean())
    for s in range(S):  # u_s + zeta + W_s >= W_ref
        e = [(iu + s, 1.0), (izeta, 1.0)] + [(iy + j, Wy[s, j]) for j in range(nH)] + \
            [(ib + j, Wb[s, j]) for j in range(nB)]
        row(e, wref - const[s], np.inf)
    for a in accts:  # each account's buys = its sale proceeds after costs and tickets
        e = [(ib + j, 1.0) for j, (aa, k) in enumerate(buys) if aa == a]
        e += [(iy + j, -v * (1 - c)) for j, (aa, p, v, c, _l) in enumerate(holds) if aa == a]
        e += [(iz + j, fixed) for j, (aa, p, v, c, _l) in enumerate(holds) if aa == a]
        row(e, 0.0, 0.0)
    for j in range(nH):
        row([(iy + j, 1.0), (iz + j, -1.0)], -np.inf, 0.0)
    groups: Dict[str, List[int]] = {}
    caps: Dict[str, float] = {"commodity": persona.max_commodity_weight, "gold": persona.max_gold_weight}
    for k, p in enumerate(order):
        if products[p].is_commodity:
            groups.setdefault("commodity", []).append(k)
        if products[p].asset_class == "gold":
            groups.setdefault("gold", []).append(k)
        if products[p].single_commodity:
            groups.setdefault(f"single_{p}", []).append(k)
            caps[f"single_{p}"] = persona.max_single_commodity_weight
        groups[f"product_{p}"] = [k]
        caps[f"product_{p}"] = cfg.get("max_product_weight", 0.5)
    eq_w = {k: 1.0 if products[p].asset_class == "equity" else 0.6 if products[p].asset_class == "balanced" else 0.0
            for k, p in enumerate(order)}
    cur_eq = sum(v * eq_w[pos[p]] for (a, p, v, c, _l) in holds)
    e = [(iy + j, -v * eq_w[pos[p]]) for j, (a, p, v, c, _l) in enumerate(holds) if eq_w[pos[p]]]
    e += [(ib + j, eq_w[k]) for j, (a, k) in enumerate(buys) if eq_w[k]]
    # the client's equity range (after costs the total shrinks slightly; the evaluator re-checks it)
    row(e, persona.equity_min * total - cur_eq, persona.equity_max * total - cur_eq)
    for g, ks in groups.items():
        cap = caps[g]
        cur = sum(v for (a, p, v, c, _l) in holds if pos[p] in ks)
        e = [(iy + j, -v) for j, (a, p, v, c, _l) in enumerate(holds) if pos[p] in ks]
        e += [(ib + j, 1.0) for j, (a, k) in enumerate(buys) if k in ks]
        row(e, -np.inf, max(cap * total - cur, 0.0))
    if policy_rows is not None or upper is not None:
        # final household weight of product k ~ (kept value + buys) / total: linear in (y, b)
        def weight_terms(k):
            e = [(iy + j, -v / total) for j, (a, p, v, c, _l) in enumerate(holds) if pos[p] == k]
            e += [(ib + j, 1.0 / total) for j, (a, kk) in enumerate(buys) if kk == k]
            kept = sum(v for (a, p, v, c, _l) in holds if pos[p] == k) / total
            return e, kept
        terms = [weight_terms(k) for k in range(K)]
        for A, c0 in (policy_rows or []):  # A w + c0 >= 0
            e, const_part = [], c0
            for k in np.nonzero(np.abs(A) > 1e-12)[0]:
                tk, kept = terms[k]
                e += [(i, A[k] * v) for i, v in tk]
                const_part += A[k] * kept
            if e:
                row(e, -const_part, np.inf)
        if upper is not None:  # per-product policy bounds (0 for products the policy excludes); kept holdings may
            for k in range(K):  # stay above a bound only up to what is already held
                tk, kept = terms[k]
                if tk:
                    row(tk, -np.inf, max(float(upper[k]), kept) - kept)
    lb = np.zeros(nv)
    ub = np.full(nv, np.inf)
    ub[iy:iy + nH] = [0.0 if h[4] else 1.0 for h in holds]  # locked holdings cannot be sold
    ub[iz:iz + nH] = 1.0
    lb[izeta] = -np.inf
    integrality = np.zeros(nv)
    integrality[iz:iz + nH] = 1
    res = milp(cvec, constraints=LinearConstraint(np.array(rows), lo, hi), bounds=Bounds(lb, ub),
               integrality=integrality, options={"time_limit": 60, "mip_rel_gap": 1e-4})
    if res.x is None:
        return {"success": False, "status": res.message}
    x = res.x
    y, z, b = x[iy:iy + nH], np.round(x[iz:iz + nH]), x[ib:ib + nB]
    posv: Dict[str, Dict[str, float]] = {a: {} for a in accts}
    for j, (a, p, v, c, _l) in enumerate(holds):
        posv[a][p] = posv[a].get(p, 0.0) + v * (1 - y[j])
    for j, (a, k) in enumerate(buys):
        if b[j] > 1e-6:
            posv[a][order[k]] = posv[a].get(order[k], 0.0) + b[j]
    tot = sum(sum(m.values()) for m in posv.values())
    agg: Dict[str, float] = {}
    for m in posv.values():
        for p, v in m.items():
            agg[p] = agg.get(p, 0.0) + v / tot
    W = const + Wy @ y + Wb @ b
    q = np.quantile(W, 1 - alpha)
    return {"success": bool(res.success), "status": res.message,
            "weights": {p: w for p, w in agg.items() if w > 1e-6},
            "switch_cost_estimate": float(sum(v * y[j] * c + fixed * z[j]
                                              for j, (a, p, v, c, _l) in enumerate(holds))),
            "sold_fraction": {f"{a}:{p}": float(y[j]) for j, (a, p, v, c, _l) in enumerate(holds)},
            "objective": {"mean_wealth": float(W.mean()), "cvar_shortfall": float(wref - W[W <= q].mean()),
                          "alpha": alpha, "lambda": lam}, "horizon_years": H, "scenarios": S}


def cvar_mixes(persona, products, order: List[str], corr: np.ndarray, policy=None, gamma: float = 3.0,
               seed: int = 101) -> List[Dict[str, Any]]:
    """The step 3 rows: the mean-CVaR mix on the forecasts and on Black-Litterman returns, each projected onto
    the house investment policy and the volatility cap. Scenarios come from the client's own market model."""
    from engine import market_shocks
    from frontier import _prepare, project
    cfg = _assumption("milp", {"scenarios": 800})
    z = market_shocks(persona, products, order, corr, int(cfg.get("scenarios", 800)), seed=seed)
    mu = np.array([products[p].expected_return for p in order])
    sig = np.array([products[p].volatility for p in order])
    R = mu + sig * z[:, :, :len(order)]
    f, _, _, _ = _prepare(persona, products, order, corr, policy)
    prow, upper = linear_policy(f, len(order))
    out = []
    for key, use_bl in (("C1", False), ("C2", True)):
        mo = bl_products(products, order, corr)["mu_bl"] if use_bl else None
        r = mean_cvar_milp(persona, products, order, R, mu_override=mo, gamma=gamma, policy_rows=prow, upper=upper)
        if not r.get("success"):
            out.append({"id": key, "skipped": True, "note": f"MILP failed: {r.get('status')}", "use_bl": use_bl})
            continue
        raw = np.array([r["weights"].get(p, 0.0) for p in order])
        w = project(f, raw, persona.max_volatility - 0.002)
        if w is None:
            out.append({"id": key, "skipped": True, "note": "could not be projected onto the house policy",
                        "use_bl": use_bl})
            continue
        moved = float(0.5 * np.abs(w - raw).sum())
        out.append({"id": key, "use_bl": use_bl, "weights": {p: float(x) for p, x in zip(order, w) if x > 1e-6},
                    "raw_weights": r["weights"], "policy_adjustment": moved, "milp": {
                        k: r[k] for k in ("switch_cost_estimate", "objective", "horizon_years", "scenarios")}})
    return out
