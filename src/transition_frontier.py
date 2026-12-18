"""A. Transition-aware frontier: efficient mixes that start from where the client stands.

The plain frontier solves  max mu.w  s.t. vol(w) <= v, rules(w)  from a blank sheet; the cost of getting from the
current holdings to w is only discovered later (step 5). Here the cost-to-move is part of the problem:

    max  mu.w   s.t.  vol(w) <= v,  rules(w),  cost(holdings -> w) <= B * V          (one solve per budget B)

Every point is "the best mix reachable from THIS portfolio for at most B of tax and exit charges". As B grows the
points approach the plain frontier; the smallest feasible B is reported (the cheapest rule-compliant mix).

cost() is a convex surrogate of step 5's ledger, built on the SAME conventions:
  - Accounts hold their own mixes from asset location, which keeps costly-to-move holdings in place (taxable lots
    with a gain, contracts with surrender charges, products that cannot be bought again) up to what the target needs.
    So, household-wide, a product sells what the household no longer needs, cheapest lots first: tax-advantaged
    holdings and loss lots before taxable gains. One variable per lot, 0 <= s_lot <= lot value, and for every
    product  sum of its lots sold >= held_p - w_p * V.
  - Tax: realised gain G = sum gain_share_lot * s_lot over taxable lots (losses negative, so they offset gains);
    tax(G) is the client's real incremental tax (src/transition/costs.incremental_tax: brackets, NIIT, state,
    IRMAA) sampled densely and replaced by its LOWER CONVEX HULL: exact at the hull's corner points and never
    above the true tax (cliffs such as IRMAA are spread over the band around them; step 5's exact cost is what the
    trace reports). Bands: G <= sum_j q_j, 0 <= q_j <= width_j, tax = sum_j slope_j q_j. A net loss costs 0 (the
    $3,000 ordinary-income offset is not credited).
  - Exit / surrender charge and trading spread on every $ sold.
Locked holdings (annuitised, marked locked) cannot move: the optimised mix u is the MOVABLE money's mix (as asset
location applies it) and the household mix is w = M u + locked weights, M = the movable share. The house policy
applies to u; the volatility cap applies to the whole household w.
Variables x = [u (products), s (lots), q (gain bands)]; everything is linear except the volatility constraint.
Held products that are not buyable (legacy funds, annuities) may be kept or reduced, never increased; the policy's
per-product cap does not force their sale.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import minimize

from frontier import _max_return_at, _prepare, _round, _satisfies, band_targets, model_eligible
from models import Persona, Product
from transition.costs import cannot_move, exit_rate, incremental_tax, lots_of, sale_order, spread_rate

N_BANDS = 16
_WORKERS = int(__import__("os").environ.get("MOMO_SOLVER_WORKERS", str(min(8, __import__("os").cpu_count() or 1))))
_TG: Dict[str, Any] = {}  # read by forked workers (closures cannot be pickled)


def _run_pos_worker(pos):
    return _TG["fn"](pos)


def _gain_curve(persona: Persona, g_max: float) -> Tuple[np.ndarray, np.ndarray, List[Dict[str, float]]]:
    """Band widths and slopes of the lower convex hull of tax(realised long-term gain), from the real tax engine."""
    if g_max <= 0:
        return np.zeros(0), np.zeros(0), []
    pts = np.unique(np.concatenate([np.linspace(0, g_max, 4 * N_BANDS + 1), [g_max]]))
    tax = np.array([incremental_tax(persona, 0, long_gain=float(g))["total"] for g in pts])
    hull = [0]  # lower convex hull (monotone chain) through (gain, tax)
    for k in range(1, len(pts)):
        while len(hull) >= 2:
            i, j = hull[-2], hull[-1]
            # drop j if it lies on or above the segment i -> k
            if (tax[j] - tax[i]) * (pts[k] - pts[i]) >= (tax[k] - tax[i]) * (pts[j] - pts[i]):
                hull.pop()
            else:
                break
        hull.append(k)
    hx, hy = pts[hull], tax[hull]
    widths = np.diff(hx)
    slopes = np.clip(np.diff(hy) / np.where(widths > 0, widths, 1.0), 0.0, None)
    return widths, slopes, [{"gain": float(g), "tax": float(t), "on_hull": bool(i in hull)}
                            for i, (g, t) in enumerate(zip(pts, tax))]


class _Model:
    """The decision variables, the cost and the 'must sell at least' links between the mix and the lots."""

    def __init__(self, persona: Persona, products: Dict[str, Product], order: List[str], f: Dict[str, Any]):
        V = persona.total_value
        idx = {p: i for i, p in enumerate(order)}
        n = len(order)
        locked = np.zeros(n)
        held = np.zeros(n)
        lots, by_prod = [], {}
        for h in persona.current_portfolio:
            p = products[h.product_id]
            i = idx[h.product_id]
            if cannot_move(h, p):
                locked[i] += h.value / V
                continue
            held[i] += h.value / V
            ls = lots_of(h)
            for k in sale_order(ls):
                lot = ls[k]
                gshare = lot.gain / lot.value if (h.account == "taxable" and lot.value) else 0.0
                by_prod.setdefault(i, []).append(len(lots))
                lots.append({"size": lot.value / V, "gain_share": gshare,
                             "per_dollar": exit_rate(p, h.contract_year), "spread": spread_rate(p),
                             "label": f"{h.product_id} in {h.account}" + (f" lot {k + 1}" if len(ls) > 1 else "")})
        g_max = sum(l["size"] * max(l["gain_share"], 0.0) for l in lots) * V
        self.widths, self.slopes, self.curve = _gain_curve(persona, g_max)
        self.V, self.n, self.L, self.J = V, n, len(lots), len(self.widths)
        self.lots, self.by_prod, self.held, self.locked = lots, by_prod, held, locked
        self.M = 1.0 - float(locked.sum())  # movable share of the portfolio
        self.size = np.array([l["size"] for l in lots])
        self.gs = np.array([l["gain_share"] for l in lots])
        self.exitc = np.array([l["per_dollar"] for l in lots])
        self.spr = np.array([l["spread"] for l in lots])
        self.w0 = held + locked
        # u0: today's movable mix; u's upper bound: the policy cap, but a held product may always be kept as it is,
        # and one that cannot be bought again can never be increased
        u0 = held / self.M if self.M > 0 else held
        self.u0 = u0
        buyable = np.array([model_eligible(products[p]) and f["bounds"][i][1] > 0 for i, p in enumerate(order)])
        ub = np.array([max(b[1], u0[i]) if u0[i] > 0 else b[1] for i, b in enumerate(f["bounds"])])
        self.ub = np.where(buyable, ub, np.minimum(ub, u0))

    def split(self, x):
        n, L = self.n, self.L
        return x[:n], x[n:n + L], x[n + L:]

    def w_of(self, u) -> np.ndarray:  # household mix
        return self.M * u + self.locked

    def cost(self, x) -> float:  # tax + exit charges, as a share of the portfolio (what the budget limits)
        _, s, q = self.split(x)
        return float(self.slopes @ q) / self.V + float(self.exitc @ s)

    def spreads(self, x) -> float:
        _, s, _ = self.split(x)
        return float(self.spr @ s)

    def constraints(self) -> List[Dict[str, Any]]:
        cons = []
        for i, ks in self.by_prod.items():  # sold of product i >= what the household no longer needs
            cons.append({"type": "ineq", "fun": lambda x, i=i, ks=ks:
                         self.split(x)[1][ks].sum() - (self.held[i] - self.M * x[i])})
        if self.J:  # realised net gain (in $) is covered by the tax bands (a net loss leaves them at 0)
            cons.append({"type": "ineq", "fun": lambda x:
                         float(self.split(x)[2].sum()) - self.V * float(self.gs @ self.split(x)[1])})
        return cons

    def bounds(self, wb) -> List[Tuple[float, float]]:
        return list(wb) + [(0.0, float(z)) for z in self.size] + [(0.0, float(z)) for z in self.widths]

    def x_for(self, u: np.ndarray) -> np.ndarray:
        """A starting point that reaches movable mix u: each product sells what is no longer needed, cheapest
        lots first."""
        s = np.zeros(self.L)
        for i, ks in self.by_prod.items():
            need = max(0.0, self.held[i] - self.M * u[i])
            for k in sorted(ks, key=lambda k: self.exitc[k] + 0.3 * self.gs[k]):
                take = min(self.size[k], need)
                s[k] += take
                need -= take
        g = max(0.0, self.V * float(self.gs @ s))
        q = np.zeros(self.J)
        for j in range(self.J):
            q[j] = min(self.widths[j], g)
            g -= q[j]
        return np.concatenate([u, s, q])


def _ok(m: "_Model", f, cov, v, x, tol: float = 1e-6) -> bool:
    """Does x meet every rule, the volatility cap and the sell links?"""
    u = x[:m.n]
    if v ** 2 - m.w_of(u) @ cov @ m.w_of(u) < -tol:
        return False
    if not _satisfies(np.clip(u, 0, None), [(0.0, float(z)) for z in m.ub], f["cons"], tol):
        return False
    return all(bool(np.all(np.asarray(c["fun"](x)) >= -tol)) for c in m.constraints() if c["type"] == "ineq")


def _solve(m: _Model, f, mu, cov, v, budget: Optional[float], x0, wb, min_pos, minimise_cost=False,
           omega: Optional[np.ndarray] = None, kappa: float = 0.0, track: Optional[np.ndarray] = None):
    """max mu.w - kappa*sqrt(w' Omega w) (or min cost) under every rule, vol <= v and cost <= budget; prunes
    positions under min_pos. Omega: covariance of the estimate of mu (robust objective, Goldfarb & Iyengar 2003)."""
    base = m.constraints() + [{"type": "ineq", "fun": lambda x: v ** 2 - m.w_of(x[:m.n]) @ cov @ m.w_of(x[:m.n])}]
    base += [{"type": c["type"], "fun": (lambda x, g=c["fun"]: g(x[:m.n]))} for c in f["cons"]]
    if budget is not None:
        base.append({"type": "ineq", "fun": lambda x: budget - m.cost(x)})
    def pen(w):
        return kappa * float(np.sqrt(max(w @ omega @ w, 1e-16))) if (omega is not None and kappa > 0) else 0.0
    if minimise_cost:  # scaled: the raw cost is a small share of the portfolio and SLSQP stops early on it
        obj = lambda x: 100.0 * (m.cost(x) + m.spreads(x))  # noqa: E731
    elif track is not None:  # tracking error to the target model, scaled to order 1 (SLSQP stalls on tiny values)
        scale = 1.0 / max(float(track @ cov @ track), 1e-8)
        obj = lambda x: (scale * float((x[:m.n] - track) @ cov @ (x[:m.n] - track))  # noqa: E731
                         + 1e-2 * (m.spreads(x) + m.cost(x)))
    else:
        obj = lambda x: -(mu @ x[:m.n]) + pen(x[:m.n]) + 1e-3 * (m.spreads(x) + m.cost(x))  # noqa: E731
    wb = list(wb)
    best = None
    for _ in range(12):
        bnds = m.bounds(wb)
        lo, hi = np.array([b[0] for b in bnds]), np.array([b[1] for b in bnds])
        res = minimize(obj, np.clip(x0, lo, hi), method="SLSQP", bounds=bnds, constraints=base,
                       options={"maxiter": 1000, "ftol": 1e-12})
        x = np.clip(res.x, lo, hi)
        ok = all(bool(np.all(np.asarray(c["fun"](x)) >= -1e-7)) if c["type"] == "ineq"
                 else bool(np.all(np.abs(np.asarray(c["fun"](x))) <= 1e-7)) for c in base)
        if not ok:
            break
        best = x
        w = x[:m.n]
        small = (w > 1e-6) & (w < min_pos - 1e-9)
        if not small.any():
            break
        for i in np.where(small)[0]:
            wb[i] = (0.0, 0.0)
        x0 = x
    return best


def transition_mixes(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
                     budgets=(0.0, 0.0025, 0.005, 0.01, 0.02), band_positions=(0.5,),
                     policy: Optional[Dict[str, Any]] = None, above_floor: bool = True,
                     robust_kappa: float = 1.0, seed: int = 7, n_draws: int = 200,
                     targets: Optional[Dict[float, Dict[str, float]]] = None
                     ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """For each target volatility (positions in the client's band: 0 = low end, 1 = cap) and budget B (share of the
    portfolio): the max-return mix reachable for tax + exit charges <= B. above_floor: B is EXTRA spend on top of the
    cheapest rule-compliant mix (so B = 0 is that cheapest mix); otherwise B is the total. robust_kappa > 0: the
    objective is mu.w - kappa * sd(mu.w), sd from the firms' disagreement (src/robust.mu_draws), which stops the
    solver betting on the least certain forecasts. targets {band position: weights}: instead of maximising return,
    minimise TRACKING ERROR to that target model (e.g. the resampled frontier mix) within the budget - the standard
    tax-aware transition problem; as the budget grows the mix converges to the target. Returns (rows, info)."""
    f, _, _, relaxed = _prepare(persona, products, order, corr, policy)
    m = _Model(persona, products, order, f)
    mu, cov, min_pos = f["mu"], f["cov"], f["min_pos"]
    _, lo, hi = band_targets(persona, f, 2)
    wb = [(0.0, float(u)) for u in m.ub]
    omega = None
    if robust_kappa > 0 and not targets:
        from robust import mu_draws
        draws, _ = mu_draws(products, order, n_draws, seed)
        omega = np.cov(draws, rowvar=False)
    def run_pos(pos):
        rows, floors = [], {}
        v = float(lo + (hi - lo) * float(pos))
        w_star = _max_return_at(mu, cov, f["bounds"], f["cons"], v, f["w_min"], min_pos)
        start = m.x_for(w_star) if w_star is not None else m.x_for(m.u0)
        # phase 1: the cheapest mix that meets every rule at this volatility
        track = None
        if targets and float(pos) in targets:
            track = np.array([targets[float(pos)].get(p, 0.0) for p in order])
            tw_h = m.w_of(track)
            v = max(v, float(np.sqrt(tw_h @ cov @ tw_h)) + 1e-6)
        x_min = _solve(m, f, mu, cov, v, None, start, wb, min_pos, minimise_cost=True)
        # the solver can stop short on this flat objective: also price the known compliant mixes, keep the cheapest
        known = [x_min] + [m.x_for(c) for c in (track, w_star) if c is not None]
        known = [z for z in known if z is not None and _ok(m, f, cov, v, z)]
        x_min = min(known, key=m.cost) if known else None
        floor = m.cost(x_min) if x_min is not None else None
        floors[float(pos)] = None if floor is None else floor * m.V
        prev = x_min
        for B0 in budgets:
            B = (floor or 0.0) + B0 if above_floor else B0
            if floor is None or B < floor - 1e-9:
                rows.append({"budget": float(B), "band_position": float(pos), "target_volatility": v, "weights": None,
                             "note": "no rule-compliant mix is that cheap" + (
                                 f" (cheapest costs ${floor * m.V:,.0f})" if floor is not None else "")})
                continue
            x = _solve(m, f, mu, cov, v, float(B), prev, wb, min_pos, omega=omega, kappa=robust_kappa, track=track)
            if track is not None:  # also start from the target itself (feasible whenever the budget can reach it)
                x2 = _solve(m, f, mu, cov, v, float(B), m.x_for(track), wb, min_pos, track=track)
                te = (lambda z: float((z[:m.n] - track) @ cov @ (z[:m.n] - track)))
                if x2 is not None and (x is None or te(x2) < te(x) - 1e-12):
                    x = x2
            if x is None:
                rows.append({"budget": float(B), "band_position": float(pos), "target_volatility": v,
                             "weights": None, "note": "the solver found no mix within this budget"})
                continue
            prev = x
            w = np.clip(x[:m.n], 0, None)
            w = w / w.sum()
            wr = _round(w, wb, min_pos, f["cons"])
            x = m.x_for(wr)  # price the mix actually proposed, lots sold cheapest first
            _, s, _ = m.split(x)
            rows.append({"budget": float(B), "extra_budget": float(B0) if above_floor else None,
                         "band_position": float(pos), "target_volatility": v,
                         "weights": {p: float(z) for p, z in zip(order, wr) if z > 1e-9},
                         "expected_return": float(mu @ wr), "volatility": float(np.sqrt(wr @ cov @ wr)),
                         "household_volatility": float(np.sqrt(m.w_of(wr) @ cov @ m.w_of(wr))),
                         "surrogate_cost": m.cost(x) * m.V, "spreads": m.spreads(x) * m.V,
                         "tracking_error": (float(np.sqrt(max((wr - track) @ cov @ (wr - track), 0.0)))
                                            if track is not None else None),
                         "realised_gain": float(m.gs @ s) * m.V,
                         "turnover": float(0.5 * np.abs(m.w_of(wr) - m.w0).sum()),
                         "sold": [(m.lots[k]["label"], float(s[k]) * m.V) for k in range(m.L) if s[k] * m.V > 1.0],
                         "rules_ok": bool(_satisfies(wr, wb, f["cons"], 1e-6))})
        return rows, floors

    rows, floors = [], {}
    results = None
    if len(band_positions) > 1 and _WORKERS > 1:
        import multiprocessing as mp  # noqa: F401
        _TG["fn"] = run_pos
        from forksafe import fork_pool
        try:
            with fork_pool(min(_WORKERS, len(band_positions))) as pool:
                results = pool.map(_run_pos_worker, list(band_positions))
        except Exception:  # noqa: BLE001  (no fork here, or the pool failed): solve one after another
            results = None
    if results is None:
        results = [run_pos(pos) for pos in band_positions]
    for r, fl in results:
        rows += r
        floors.update(fl)
    info = {"budgets": list(budgets), "budgets_above_floor": above_floor, "robust_kappa": robust_kappa, "band_positions": list(band_positions),
            "relaxed": relaxed,
            "cheapest_compliant_cost": floors, "tax_curve": m.curve, "movable_share": m.M,
            "lots": [{k: l[k] for k in ("label", "size", "gain_share", "per_dollar")} for l in m.lots]}
    return rows, info


def exact_cost(persona: Persona, products: Dict[str, Product], order: List[str], weights: Dict[str, float],
               with_spreads: bool = False) -> float:
    """Step 5's exact cost of switching to `weights` now: lot-level incremental tax incl. NIIT / IRMAA and exit /
    surrender charges (and, with_spreads, trading spreads and loads too), with each account's target from asset
    location - used to check the surrogate."""
    from transition.costs import cannot_move as _cm
    from transition.ledger import Plan, Sale, build_spec, excess
    plans = {i: Plan("switch_now", [Sale(0, excess(persona, h, weights, products))])
             for i, h in enumerate(persona.current_portfolio) if not _cm(h, products[h.product_id])}
    spec, hcost = build_spec(persona, products, order, weights, plans, persona.horizon_age - persona.age)
    if with_spreads:
        return float(spec.tax_now + spec.exit_now)
    return float(sum(c["tax"] + c["irmaa"] + c.get("aca", 0.0) + c["exit"] for c in hcost.values()))
