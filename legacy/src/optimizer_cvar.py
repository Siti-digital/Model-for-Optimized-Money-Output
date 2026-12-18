"""Portfolio formation (spec 5.1-5.3).

mean_variance   Markowitz max-Sharpe with box caps (SLSQP), blended with cash to the persona's target
                volatility. Used to form the CI the way a normal firm would (back-test, spec 5.1).
black_litterman Implied equilibrium returns plus views (spec 5.2).
mean_cvar_milp  Mean-CVaR with fixed switching costs, a mixed-integer LP solved by scipy.optimize.milp
                (HiGHS); Rockafellar-Uryasev linearisation (spec 5.3).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp, minimize


def mean_variance(mu: np.ndarray, cov: np.ndarray, caps: Optional[np.ndarray] = None, rf: float = 0.0,
                  target_vol: Optional[float] = None) -> Dict[str, object]:
    """max (w'mu - rf) / sqrt(w'Cov w) s.t. sum w = 1, 0 <= w <= caps; then w_risky * k + cash * (1 - k)."""
    n = len(mu)
    caps = np.ones(n) if caps is None else np.minimum(np.asarray(caps, float), 1.0)
    if caps.sum() < 1 - 1e-9:
        raise ValueError("caps sum to less than 100%: no feasible fully-invested portfolio")
    w0 = caps / caps.sum()

    def neg_sharpe(w):
        v = float(w @ cov @ w)
        return -(w @ mu - rf) / np.sqrt(max(v, 1e-12))

    res = minimize(neg_sharpe, w0, method="SLSQP", bounds=[(0.0, c) for c in caps],
                   constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.0}], options={"maxiter": 500, "ftol": 1e-12})
    w = np.clip(res.x, 0.0, caps)
    w /= w.sum()
    vol = float(np.sqrt(w @ cov @ w))
    k = 1.0 if target_vol is None or vol <= target_vol else target_vol / vol
    return {"risky_weights": w, "cash_weight": 1.0 - k, "weights": w * k, "tangency_vol": vol,
            "tangency_return": float(w @ mu), "sharpe": float(-res.fun), "converged": bool(res.success)}


def black_litterman(cov: np.ndarray, w_mkt: np.ndarray, delta: float = 2.5, tau: float = 0.05,
                    P: Optional[np.ndarray] = None, q: Optional[np.ndarray] = None,
                    omega: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    """pi = delta Cov w_mkt; mu_BL = [(tau Cov)^-1 + P' Omega^-1 P]^-1 [(tau Cov)^-1 pi + P' Omega^-1 q]."""
    pi = delta * cov @ w_mkt
    if P is None or q is None or len(q) == 0:
        return {"pi": pi, "mu_bl": pi.copy()}
    P = np.atleast_2d(P)
    q = np.asarray(q, float)
    if omega is None:  # He-Litterman default: view uncertainty proportional to the prior's
        omega = np.diag(np.diag(P @ (tau * cov) @ P.T))
    tc_inv = np.linalg.inv(tau * cov)
    o_inv = np.linalg.inv(omega)
    post = np.linalg.inv(tc_inv + P.T @ o_inv @ P)
    return {"pi": pi, "mu_bl": post @ (tc_inv @ pi + P.T @ o_inv @ q), "posterior_cov": post}


def bl_products(products, corr: np.ndarray, prov=None) -> Dict[str, object]:
    """Black-Litterman expected returns for the product set: prior from 60/40 market weights, views = CMA."""
    import snapshots as snap
    order = list(products)
    mw = (prov.assumption("bl_market_weights") if prov else snap.assumptions()["bl_market_weights"]["value"])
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
    sub = cov[np.ix_(idx, idx)]
    out = black_litterman(sub, w[idx], P=np.eye(len(idx)), q=q)
    mu = np.array([products[p].expected_return for p in order], float)
    mu[idx] = out["mu_bl"]
    return {"mu_bl": dict(zip(order, mu)), "prior": dict(zip([order[i] for i in idx], out["pi"])),
            "views": dict(zip([order[i] for i in idx], q)), "market_weights": dict(zip(order, w))}


def mean_cvar_milp(persona, products, scen_returns: np.ndarray, order: List[str], prov=None,
                   mu_override: Optional[Dict[str, float]] = None, years: Optional[int] = None) -> Dict[str, object]:
    """Mean-CVaR with switching costs (spec 5.3), Rockafellar-Uryasev linearisation, solved by HiGHS (milp).

    Decision per current holding h: sell fraction y_h in [0, 1], touched z_h in {0, 1} (y_h <= z_h, fixed cost);
    buys b_{a,k} >= 0 of open products inside the same account a (no transfers between account types).
    Cost of selling: exit charge + realised-gain tax (taxable account, product tax class) + half spread.
    Wealth per scenario: W_s = sum_{a,k} x_{a,k} G_{s,k} tau_a, with buy-and-hold real growth G over the
    horizon (net of expense ratios) and after-tax factor tau_a (pre-tax accounts x (1 - heir rate)).
    Objective: max mean_s W_s - lambda [zeta + sum_s u_s / ((1 - alpha) S)], u_s >= W_ref - W_s - zeta,
    with W_ref = mean wealth of keeping everything (a constant: it shifts CVaR, not the optimum).
    """
    import snapshots as snap
    from engine import client_rates, sale_tax_rate
    from models import ACCOUNTS
    cfg = prov.assumption("milp") if prov else snap.assumptions()["milp"]["value"]
    tc = float(prov.assumption("transaction_cost") if prov else snap.assumptions()["transaction_cost"]["value"])
    alpha, lam, S_max, fixed = cfg["alpha"], cfg["lambda"], cfg["scenarios"], cfg["fixed_cost_per_holding"]
    if cfg.get("lambda_from_gamma"):  # risk weight tied to the persona's CRRA risk aversion
        import risk
        lam = max(lam, risk.gamma_for(persona, prov) - 1.0)
    H = years or max(cfg["min_horizon_years"], persona.retirement_age - persona.age)
    H = min(H, scen_returns.shape[1])
    rng = np.random.default_rng(0)
    idx = rng.choice(scen_returns.shape[0], size=min(S_max, scen_returns.shape[0]), replace=False)
    er = np.array([products[p].expense_ratio for p in order])
    R = scen_returns[idx, :H, :] - er
    if mu_override:  # shift each product's mean annual return (e.g. Black-Litterman)
        mu = np.array([mu_override.get(p, products[p].expected_return) for p in order]) - er
        R = R + (mu - R.reshape(-1, len(order)).mean(axis=0))
    G = np.prod(1 + np.maximum(R, -0.95), axis=1) / (1 + persona.inflation) ** H  # (S, K) real growth
    S, K = G.shape
    rates = client_rates(persona)
    tau = {a: (1 - persona.heir_tax_rate) if a in ("trad_401k", "trad_ira") else 1.0 for a in ACCOUNTS}
    holds = []  # (account, product, value, cost per $ sold)
    for a in ACCOUNTS:
        cur, bas = {}, {}
        for h in persona.current_portfolio:
            if h.account == a:
                cur[h.product_id] = cur.get(h.product_id, 0.0) + h.value
                bas[h.product_id] = bas.get(h.product_id, 0.0) + h.cost_basis
        for p, v in cur.items():
            gain = max(0.0, (v - bas[p]) / v) if a == "taxable" and v > 0 else 0.0
            tax = gain * sale_tax_rate(products[p].tax_class, rates) if a == "taxable" else 0.0
            holds.append((a, p, v, products[p].exit_charge + tax + 0.5 * tc))
    accts = sorted({h[0] for h in holds})
    openk = [k for k, p in enumerate(order) if products[p].open_to_new_money]
    buys = [(a, k) for a in accts for k in openk]
    nH, nB = len(holds), len(buys)
    nv = 2 * nH + nB + 1 + S  # y (nH) | z (nH) | b (nB) | zeta | u (S)
    iy, iz, ib, izeta, iu = 0, nH, 2 * nH, 2 * nH + nB, 2 * nH + nB + 1
    total = persona.total_value

    const = np.zeros(S)  # wealth if nothing is sold
    Wy = np.zeros((S, nH))
    Wb = np.zeros((S, nB))
    for j, (a, p, v, c) in enumerate(holds):
        k = order.index(p)
        const += v * G[:, k] * tau[a]
        Wy[:, j] = -v * G[:, k] * tau[a]
    for j, (a, k) in enumerate(buys):
        Wb[:, j] = G[:, k] * tau[a]
    cvec = np.zeros(nv)  # milp minimises: -(mean W) + lambda * CVaR
    cvec[iy:iy + nH] = -Wy.mean(axis=0)
    cvec[ib:ib + nB] = -Wb.mean(axis=0)
    cvec[izeta] = lam
    cvec[iu:iu + S] = lam / ((1 - alpha) * S)
    A, lo, hi = [], [], []

    def row(entries, l, u):
        r = np.zeros(nv)
        for i, val in entries:
            r[i] += val
        A.append(r); lo.append(l); hi.append(u)

    wref = float(const.mean())
    for s in range(S):  # u_s + zeta + W_s >= W_ref
        e = [(iu + s, 1.0), (izeta, 1.0)] + [(iy + j, Wy[s, j]) for j in range(nH)] + \
            [(ib + j, Wb[s, j]) for j in range(nB)]
        row(e, wref - const[s], np.inf)
    for a in accts:  # budget inside each account: buys = proceeds after costs - fixed ticket costs
        e = [(ib + j, 1.0) for j, (aa, k) in enumerate(buys) if aa == a]
        e += [(iy + j, -v * (1 - c)) for j, (aa, p, v, c) in enumerate(holds) if aa == a]
        e += [(iz + j, fixed) for j, (aa, p, v, c) in enumerate(holds) if aa == a]
        row(e, 0.0, 0.0)
    for j in range(nH):  # y_h <= z_h
        row([(iy + j, 1.0), (iz + j, -1.0)], -np.inf, 0.0)
    groups = {}
    for k, p in enumerate(order):
        if products[p].is_commodity:
            groups.setdefault("commodity", []).append(k)
        if products[p].asset_class == "gold":
            groups.setdefault("gold", []).append(k)
        if products[p].single_commodity:
            groups.setdefault(f"single_{p}", []).append(k)
    caps = {"commodity": persona.max_commodity_weight, "gold": persona.max_gold_weight}
    from tax import EQUITY_GUIDELINE, guideline
    for k, p in enumerate(order):  # concentration: no single product above the cap
        groups[f"product_{p}"] = [k]
        caps[f"product_{p}"] = cfg.get("max_product_weight", 0.5)
    eq_w = {k: 1.0 if products[p].asset_class == "equity" else 0.6 if products[p].asset_class == "balanced" else 0.0
            for k, p in enumerate(order)}
    eq_hi = guideline(EQUITY_GUIDELINE, persona.age)[1]
    cur_eq = sum(v * eq_w[order.index(p)] for (a, p, v, c) in holds)
    e = [(iy + j, -v * eq_w[order.index(p)]) for j, (a, p, v, c) in enumerate(holds) if eq_w[order.index(p)]]
    e += [(ib + j, eq_w[k]) for j, (a, k) in enumerate(buys) if eq_w[k]]
    row(e, -np.inf, max(eq_hi * total - cur_eq, 0.0))  # equity no higher than the playbook band for the age
    for g, ks in groups.items():  # caps on the whole portfolio; an existing breach may not grow
        cap = caps.get(g, persona.max_single_commodity_weight)
        cur = sum(v for (a, p, v, c) in holds if order.index(p) in ks)
        e = [(iy + j, -v) for j, (a, p, v, c) in enumerate(holds) if order.index(p) in ks]
        e += [(ib + j, 1.0) for j, (a, k) in enumerate(buys) if k in ks]
        row(e, -np.inf, max(cap * total - cur, 0.0))
    lb = np.zeros(nv)
    ub = np.full(nv, np.inf)
    ub[iy:iy + nH] = 1.0
    ub[iz:iz + nH] = 1.0
    lb[izeta] = -np.inf
    integrality = np.zeros(nv)
    integrality[iz:iz + nH] = 1
    res = milp(cvec, constraints=LinearConstraint(np.array(A), lo, hi), bounds=Bounds(lb, ub),
               integrality=integrality, options={"time_limit": 60, "mip_rel_gap": 1e-4})
    if res.x is None:
        return {"status": res.message, "success": False}
    x = res.x
    y, z, b = x[iy:iy + nH], np.round(x[iz:iz + nH]), x[ib:ib + nB]
    pos = {a: {} for a in accts}
    for j, (a, p, v, c) in enumerate(holds):
        pos[a][p] = pos[a].get(p, 0.0) + v * (1 - y[j])
    for j, (a, k) in enumerate(buys):
        if b[j] > 1e-6:
            pos[a][order[k]] = pos[a].get(order[k], 0.0) + b[j]
    acct_w = {a: {p: v / sum(m.values()) for p, v in m.items() if v > 1e-6}
              for a, m in pos.items() if sum(m.values()) > 0}
    tot = sum(sum(m.values()) for m in pos.values())
    agg: Dict[str, float] = {}
    for m in pos.values():
        for p, v in m.items():
            agg[p] = agg.get(p, 0.0) + v / tot
    cost = sum(v * y[j] * c + fixed * z[j] for j, (a, p, v, c) in enumerate(holds))
    W = const + Wy @ y + Wb @ b
    q = np.quantile(W, 1 - alpha)
    return {"success": bool(res.success), "status": res.message, "account_weights": acct_w,
            "weights": {p: w for p, w in agg.items() if w > 1e-6}, "switch_cost_estimate": float(cost),
            "sold_fraction": {f"{a}:{p}": float(y[j]) for j, (a, p, v, c) in enumerate(holds)},
            "touched": {f"{a}:{p}": bool(z[j]) for j, (a, p, v, c) in enumerate(holds)},
            "objective": {"mean_wealth": float(W.mean()), "cvar_shortfall": float(wref - W[W <= q].mean()),
                          "alpha": alpha, "lambda": lam}, "horizon_years": H, "scenarios": S}


def milp_candidate(persona, products, scen_returns, order, prov=None, use_black_litterman=False, corr=None):
    """Run the MILP and wrap the result as an engine Candidate (stage 'M') with per-account mixes."""
    from models import Candidate
    from optimizer import base_policy, label_for
    mu = bl_products(products, corr, prov)["mu_bl"] if (use_black_litterman and corr is not None) else None
    out = mean_cvar_milp(persona, products, scen_returns, order, prov, mu_override=mu)
    if not out.get("success"):
        return None, out
    label = "Mean-CVaR MILP: " + label_for({p: round(w, 4) for p, w in out["weights"].items()}, order)
    cand = Candidate(label, out["weights"], base_policy(persona), stage="M", account_weights=out["account_weights"])
    return cand, out
