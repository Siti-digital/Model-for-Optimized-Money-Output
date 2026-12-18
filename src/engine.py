"""Finance engine: switching cost + year-by-year simulation of one candidate plan (PI).

Model (rules from the finance team's pension and commodities playbooks, Nov 2026):
- Simulated in real (today's) dollars. Product returns are yearly draws (normal, or fat-tailed Student t),
  correlated through the J.P. Morgan matrix (src/cma.py) plus explicit overrides; futures come in antithetic pairs.
- Inflation (market_shocks / inflation_paths): random each year, AR(1) around persona.inflation with J.P. Morgan's
  volatility and its correlation with every asset class, persistence from BLS CPI 1951-2025; or fixed. Balances
  are deflated by each path's own inflation; TIPS returns include realised inflation and cash yields last year's;
  a pension without COLA, the lump sum and every un-indexed tax threshold lose value with the path's price level.
- Advisory fee on invested assets (persona.advisory_fee); health care share of spending grows faster than CPI;
  optional long-term-care event before each person's death (persona.ltc).
- Four accounts: taxable, 401(k), traditional IRA, Roth. Every account is rebalanced yearly to the plan's
  mix (the current portfolio keeps each account's own mix).
- Switching (once, at the start): exit charges on everything sold; tax only on gains sold in the taxable
  account, at a rate set by the product's tax class. Sales inside 401(k)/IRA/Roth are tax-free.
- While working: 401(k) deferrals up to the legal limit for the age (catch-ups; Roth catch-up above
  $150k wages) plus employer match. Tax on taxable-account income is paid from that account.
- From retirement: spending is met from Social Security, DB pension, RMDs, then withdrawals under the plan's
  withdrawal strategy (src/withdrawals.py: taxable-first, bracket-filling, or an Owl schedule), with the
  persona's spending rule (fixed real or guardrails). Taxes (federal, state, early-withdrawal penalty) are grossed up
  so spending is after tax. Surplus income is reinvested in the taxable account.
- Optional Roth conversions in the years between retirement and RMD age.
- Yearly rebalancing back to the plan's mix: in the taxable account the gain on what is sold is taxed
  (long-term rate, next year), using the account's average cost basis.
- Medicare IRMAA from 65: a surcharge set by MAGI two years earlier, paid like spending (CMS 2026 tiers).
- Success = spending met in every year to the horizon. Wealth is after-tax: pre-tax balances are
  reduced by the heirs' tax rate; taxable accounts get a stepped-up basis at death.
- All candidates use the same random paths, so differences come from the plan, not luck.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from models import ACCOUNTS, Candidate, EngineResult, Persona, Product
from states import STATES, state_tax
from withdrawals import STRATEGIES as WD_STRATEGIES, Spending, draw
from tax import (
    BASE_YEAR, COLLECTIBLE_MAX_RATE, DEFERRAL_LIMIT, IRMAA_LOOKBACK_YEARS, IRMAA_START_AGE, IRMAA_TIERS, irmaa_annual, EARLY_WITHDRAWAL_PENALTY, NIIT_RATE, NIIT_THRESHOLD,
    ROTH_CATCHUP_WAGE_THRESHOLD, SEC1256_LONG_SHARE, STD_DEDUCTION, AGE65_EXTRA, TOTAL_DC_LIMIT, bracket_top,
    deferral_limit, federal_tax, ltcg_rate, marginal_rate, rmd_factor, rmd_start_age, ss_factor,
    taxable_social_security,
)

REPORT_AGES = (60, 70, 80, 90)
# Withdrawals are sized for the tax they cause: iterate to a fixed point (tax is a fraction of each extra dollar, so it
# converges geometrically). It was a fixed 4 passes with the remainder dropped: up to $740/yr of unpaid tax on the
# median path of the professional_40 persona and $26k in one year of the default persona (audit finding 9, 4 Dec).
GROSS_UP_ITERATIONS = 25
GROSS_UP_TOL = 1.0  # dollars
# Today's portfolio held without rebalancing (E18, 4 Dec; validated in v9/v10); MOMO_CI_DRIFT=0 switches it off
CI_DRIFT = __import__("os").environ.get("MOMO_CI_DRIFT", "1") == "1"
REIT_199A_DEDUCTION = 0.20
PENALTY_FREE_AGE = 59  # withdrawals from the year turning 59 1/2 assumed timed after the birthday


# ---------------------------------------------------------------- market paths

def correlation_matrix(products: Dict[str, Product], order: List[str], overrides=()) -> np.ndarray:
    c = np.array([products[p].corr_equity for p in order], dtype=float)
    m = np.outer(c, c)
    np.fill_diagonal(m, 1.0)
    idx = {p: i for i, p in enumerate(order)}
    for a, b, rho in overrides or ():
        if a in idx and b in idx and a != b:
            m[idx[a], idx[b]] = m[idx[b], idx[a]] = rho
    # Clip to the nearest positive-definite matrix so user edits can never break the Cholesky step.
    w, v = np.linalg.eigh(m)
    m = v @ np.diag(np.clip(w, 1e-6, None)) @ v.T
    d = np.sqrt(np.diag(m))
    return m / np.outer(d, d)


# Shocks keyed by product id, independent of what else is in the catalogue (MOMO_STABLE_SHOCKS=0: one joint draw)
STABLE_SHOCKS = __import__("os").environ.get("MOMO_STABLE_SHOCKS", "1") == "1"


def make_shocks(n_products: int, years: int, n_paths: int, seed: int = 42,
                corr: Optional[np.ndarray] = None, dist: str = "normal", df: float = 5.0,
                antithetic: bool = False, ids: Optional[List[str]] = None,
                active: Optional[np.ndarray] = None) -> np.ndarray:
    """Unit-variance shocks (paths, years, products), correlated across products. Shared by all candidates.
    dist "student_t": multivariate t with `df` degrees of freedom, scaled to unit variance - fat tails, and one
    common scale per path-year so crashes hit every asset in the same year (tail dependence).
    antithetic: the second half of the paths are the mirror image (-z) of the first half (variance reduction)."""
    if dist not in ("normal", "student_t"):
        raise ValueError("dist must be 'normal' or 'student_t'")
    rng = np.random.default_rng(seed)
    m = (n_paths + 1) // 2 if antithetic else n_paths
    if ids is not None and STABLE_SHOCKS:
        # Catalogue-independent draws: each product's own stream (keyed by its id), and the products a plan can hold
        # first in the Cholesky order, so products no plan can hold (closed funds, other clients' legacy holdings)
        # never change anyone's shocks. Adding a product to the catalogue then changes only the products after it.
        import zlib
        z = np.stack([np.random.default_rng([seed, zlib.crc32(str(i).encode())]).standard_normal((m, years))
                      for i in ids], axis=2)
        act = np.ones(len(ids), dtype=bool) if active is None else np.asarray(active, dtype=bool)
        perm = np.concatenate([np.nonzero(act)[0][np.argsort([ids[i] for i in np.nonzero(act)[0]])],
                               np.nonzero(~act)[0][np.argsort([ids[i] for i in np.nonzero(~act)[0]])]])
        if corr is not None:
            zp = z[:, :, perm] @ np.linalg.cholesky(corr[np.ix_(perm, perm)]).T
            z = np.empty_like(zp)
            z[:, :, perm] = zp
    else:
        z = rng.standard_normal((m, years, n_products))
        if corr is not None:
            z = z @ np.linalg.cholesky(corr).T
    if dist == "student_t":
        if df <= 2:
            raise ValueError("t_df must be above 2 (finite variance)")
        w = rng.chisquare(df, size=(m, years, 1))
        z = z * np.sqrt((df - 2) / w)
    if antithetic:
        z = np.concatenate([z, -z], axis=0)[:n_paths]
    return z


def advisory_fee_for(persona: Persona, cand: Candidate) -> float:
    """The advisory fee a plan pays: persona.advisory_fee_current on today's plan when it is set (e.g. 0 for a
    self-directed client), persona.advisory_fee otherwise."""
    cur = getattr(persona, "advisory_fee_current", None)
    if cand.is_ci and cur is not None:
        return float(cur)
    return float(getattr(persona, "advisory_fee", 0.0) or 0.0)


_INFLATION: Optional[Tuple[float, float]] = None


def inflation_params() -> Tuple[float, float]:
    """(volatility, AR(1) persistence) of annual US inflation (data/cma.json: J.P. Morgan volatility, persistence
    estimated from BLS CPI-U 1951-2025)."""
    global _INFLATION
    if _INFLATION is None:
        import json
        from pathlib import Path
        inf = json.loads((Path(__file__).resolve().parent.parent / "data" / "cma.json").read_text())["inflation"]
        _INFLATION = (float(inf["volatility"]), float(inf.get("persistence", 0.0)))
    return _INFLATION


def with_inflation(corr: np.ndarray, products: Dict[str, Product], order: List[str]) -> np.ndarray:
    """The product correlation matrix plus one last row/column for the inflation shock (clipped to PSD)."""
    k = len(order)
    m = np.eye(k + 1)
    m[:k, :k] = corr
    c = np.array([products[p].corr_inflation for p in order])
    m[k, :k] = m[:k, k] = c
    w, v = np.linalg.eigh(m)
    m = v @ np.diag(np.clip(w, 1e-6, None)) @ v.T
    d = np.sqrt(np.diag(m))
    return m / np.outer(d, d)


LAST_MODEL_META: Dict[str, Any] = {}  # what the last market_shocks call used (model parameters, fits, fallbacks)


def market_shocks(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
                  n_paths: int, seed: int = 42, active: Optional[np.ndarray] = None) -> np.ndarray:
    """The shocks the pipeline simulates every plan on, per the persona's market model: products, plus a last column
    for the inflation shock when inflation is stochastic; normal or fat-tailed; antithetic pairs."""
    years = persona.horizon_age - persona.age
    stoch = getattr(persona, "inflation_model", "stochastic") == "stochastic"
    c = with_inflation(corr, products, order) if stoch else corr
    dist = getattr(persona, "return_distribution", "normal")
    from scenario_models import MODELS, annual_returns, to_shocks
    if dist in MODELS:  # monthly return models from the team's earlier engine (src/scenario_models.py)
        R, meta = annual_returns(dist, products, order, corr, n_paths, years, seed=seed)
        LAST_MODEL_META.clear()
        LAST_MODEL_META.update(meta)
        return to_shocks(R, products, order, c if stoch else None, seed)
    LAST_MODEL_META.clear()
    LAST_MODEL_META.update({"model": dist})
    ids = list(order) + (["__inflation__"] if stoch else [])
    if active is None:  # what a plan can hold: the client's own products and everything open to new money
        held = {h.product_id for h in persona.current_portfolio}
        active = np.array([p in held or bool(getattr(products[p], "open_to_new_money", True)) for p in order])
    act = np.concatenate([np.asarray(active, dtype=bool), [True] * (len(ids) - len(order))])
    return make_shocks(c.shape[0], years, n_paths, seed=seed, corr=c,
                       dist=getattr(persona, "return_distribution", "normal"), df=float(getattr(persona, "t_df", 5.0)),
                       antithetic=bool(getattr(persona, "antithetic", True)), ids=ids, active=act)


def inflation_paths(persona: Persona, n: int, years: int, z: Optional[np.ndarray]) -> np.ndarray:
    """Annual inflation per path and year. z (paths, years): the inflation shocks, or None for fixed inflation.
    AR(1) around persona.inflation: pi_t = mean + phi (pi_{t-1} - mean) + vol sqrt(1 - phi^2) z_t, so the long-run
    volatility is J.P. Morgan's; starts at the mean; floored at -5% a year."""
    mean = float(persona.inflation)
    if z is None:
        return np.full((n, years), mean)
    vol, phi = inflation_params()
    e = vol * np.sqrt(1 - phi ** 2)
    out = np.empty((n, years))
    prev = np.full(n, mean)
    for t in range(years):
        prev = np.maximum(-0.05, mean + phi * (prev - mean) + e * z[:, t])
        out[:, t] = prev
    return out


def portfolio_volatility(weights: Dict[str, float], products: Dict[str, Product], order, corr) -> float:
    w = np.array([weights.get(p, 0.0) for p in order])
    s = np.array([products[p].volatility for p in order])
    return float(np.sqrt(max(0.0, w @ (np.outer(s, s) * corr) @ w)))


# ---------------------------------------------------------------- switching cost

def client_rates(persona: Persona) -> Dict[str, float]:
    """Client's current marginal rates, used to price a sale in the taxable account."""
    status = persona.filing_status
    working = persona.age < persona.retirement_age
    wages = persona.annual_income if working else 0.0
    deferral = min(persona.annual_401k_contribution, deferral_limit(persona.age)) if working else 0.0
    income = wages - deferral
    if not working:
        # A retiree's income is not zero (audit finding 5: wages-only gave retirees a 0% gain rate and no NIIT):
        # Social Security already claimed (85% taxable, the usual upper bound), the DB pension, and the part of
        # spending not covered by them that comes from pre-tax accounts, pro rata to their share of the portfolio.
        from social_security import own_factor
        ss = 0.0
        for who in (persona, persona.spouse):
            if who is not None and who.age >= who.ss_claim_age:
                ss += who.social_security_fra_benefit * own_factor(who.ss_claim_age)
        db = persona.db_pension
        pen = db.annual_benefit if db and persona.age >= db.start_age else 0.0
        tot = persona.account_totals()
        port = max(sum(tot.values()), 1.0)
        pretax = (tot.get("trad_401k", 0.0) + tot.get("trad_ira", 0.0)) / port
        need = max(persona.annual_spending_real - ss - pen, 0.0)
        income = 0.85 * ss + pen + need * pretax
    taxable = max(0.0, income - STD_DEDUCTION[status])
    st = STATES[persona.state]
    state = persona.state_tax_rate if st["income_tax"] else 0.0
    return {
        "ordinary": marginal_rate(taxable, status),
        "ltcg": ltcg_rate(taxable, status),
        "niit": NIIT_RATE if income > NIIT_THRESHOLD[status] else 0.0,
        "state": state,
        "state_ltcg": state * st["ltcg_factor"],
    }


def sale_tax_rate(tax_class: str, rates: Dict[str, float]) -> float:
    """Tax on each $ of gain realised when selling in a taxable account (commodities playbook, Taxation)."""
    if tax_class == "sec1256":
        return 0.0  # already marked to market every 31 Dec, so selling adds little
    if tax_class == "collectible":
        return min(COLLECTIBLE_MAX_RATE, rates["ordinary"]) + rates["niit"] + rates["state"]
    if tax_class == "annuity":
        return rates["ordinary"] + rates["state"]
    # equity, bond, muni, reit, ordinary_fund: long-term gain on the sale
    return rates["ltcg"] + rates["niit"] + rates["state_ltcg"]


def account_mixes(persona: Persona, cand: Candidate, order: List[str]) -> Dict[str, np.ndarray]:
    agg = np.array([cand.weights.get(p, 0.0) for p in order])
    out = {}
    for a in ACCOUNTS:
        if cand.is_ci:
            m = persona.account_mix(a)
        elif cand.account_weights is not None:
            m = cand.account_weights.get(a, {})
        else:
            m = {}
        out[a] = np.array([m.get(p, 0.0) for p in order]) if m else agg
    return out


COMMUNITY_PROPERTY_STATES = {"AZ", "CA", "ID", "LA", "NV", "NM", "TX", "WA", "WI"}


@dataclass
class TransitionSpec:
    """How the client gets from today's holdings to the plan, over time (built by src/transition/).
    Replaces the one-time switch: balances after the moves made now, account mixes year by year (holdings not yet
    moved stay as their own slice of the account until the year they are sold), and costs charged later."""
    post: Dict[str, float]  # account balances after today's moves and their costs (real $)
    taxable_basis: float  # nominal cost basis of the taxable account after today's moves
    mix_by_year: Dict[str, np.ndarray]  # account -> (years, len(order)) target weights at the start of each year
    costs_by_year: Dict[str, np.ndarray]  # account -> (years,) taxes/fees paid at the start of year t (real $)
    basis_add_by_year: np.ndarray  # (years,) nominal basis added to the taxable account (gains realised) at year t
    tax_now: float = 0.0
    exit_now: float = 0.0
    rows: List[dict] = field(default_factory=list)


@dataclass
class Switch:
    tax: float
    exit: float
    post: Dict[str, float]  # account balances after switching
    taxable_basis: float
    rows: List[dict]


def switching(persona: Persona, products: Dict[str, Product], cand: Candidate, order: List[str]) -> Switch:
    rates = client_rates(persona)
    mixes = account_mixes(persona, cand, order)
    rows, post = [], {}
    tax = exit_ = 0.0
    basis_after = 0.0
    for a in ACCOUNTS:
        cur: Dict[str, float] = {}
        bas: Dict[str, float] = {}
        for h in persona.current_portfolio:
            if h.account == a:
                cur[h.product_id] = cur.get(h.product_id, 0.0) + h.value
                bas[h.product_id] = bas.get(h.product_id, 0.0) + h.cost_basis
        total = sum(cur.values())
        a_tax = a_exit = sold_total = basis_sold = 0.0
        for i, p in enumerate(order):
            c = cur.get(p, 0.0)
            target = c if cand.is_ci else mixes[a][i] * total
            if c <= 0 and target <= 0:
                continue
            sold = max(0.0, c - target)
            gf = max(0.0, (c - bas.get(p, 0.0)) / c) if (a == "taxable" and c > 0) else 0.0
            rate = sale_tax_rate(products[p].tax_class, rates) if a == "taxable" else 0.0
            t = sold * gf * rate
            e = sold * products[p].exit_charge + max(0.0, target - c) * products[p].front_load
            a_tax += t
            a_exit += e
            sold_total += sold
            basis_sold += sold * (bas.get(p, 0.0) / c) if c else 0.0
            rows.append({
                "account": a, "product_id": p, "current_value": c, "target_value_before_costs": target,
                "sold": sold, "bought": max(0.0, target - c), "gain_fraction": gf, "tax_rate": rate,
                "tax": t, "exit": e,
            })
        post[a] = total - a_tax - a_exit
        if a == "taxable":
            basis_after = sum(bas.values()) - basis_sold + max(0.0, sold_total - a_tax - a_exit)
        tax += a_tax
        exit_ += a_exit
    return Switch(tax=tax, exit=exit_, post=post, taxable_basis=basis_after, rows=rows)


# ---------------------------------------------------------------- simulation

def evaluate(
    persona: Persona,
    products: Dict[str, Product],
    cand: Candidate,
    shocks: np.ndarray,
    order: List[str],
    corr: np.ndarray,
    mu_paths: Optional[np.ndarray] = None,
    detail: bool = False,
    trad_schedule: Optional[np.ndarray] = None,
    transition: Optional["TransitionSpec"] = None,
) -> Tuple[EngineResult, np.ndarray]:
    """Simulate one candidate. Returns the result and after-tax real wealth paths (paths, years+1).
    mu_paths (paths, all products in `order`): gross expected return per path (scenario "stochastic_cma");
    None keeps each product's own expected return on every path.
    detail: also return per-path yearly withdrawals, RMDs, taxes and balances in extra["detail"] (tests).
    trad_schedule (years,): for the "owl" withdrawal strategy, the share of the Traditional balance to draw
    first each year (from src/owl_bridge.py)."""
    status = persona.filing_status
    st = STATES[persona.state]
    inf = persona.inflation
    n, years, _ = shocks.shape
    if transition is not None:  # a time-phased transition (src/transition/) instead of a one-time switch
        sw = Switch(tax=transition.tax_now, exit=transition.exit_now, post=dict(transition.post),
                    taxable_basis=transition.taxable_basis, rows=list(transition.rows))
        mix_s = {a: np.asarray(transition.mix_by_year[a], dtype=float) for a in ACCOUNTS}
        t_costs = {a: np.asarray(transition.costs_by_year.get(a, np.zeros(years)), dtype=float) for a in ACCOUNTS}
        t_basis = np.asarray(transition.basis_add_by_year, dtype=float)
    else:
        sw = switching(persona, products, cand, order)
        mix0 = account_mixes(persona, cand, order)
        mix_s = {a: np.tile(m, (years, 1)) for a, m in mix0.items()}
        if cand.glide and not cand.is_ci:  # glide path: interpolate each account's mix towards its end mix
            g_years = max(1, int(cand.glide["years"]))
            frac = np.minimum(np.arange(years) / g_years, 1.0)[:, None]
            agg_end = np.array([cand.glide["end_weights"].get(p, 0.0) for p in order])
            for a in ACCOUNTS:
                e_map = (cand.glide.get("end_account_weights") or {}).get(a) or {}
                end = np.array([e_map.get(p, 0.0) for p in order]) if e_map else agg_end
                mix_s[a] = mix0[a][None, :] * (1 - frac) + end[None, :] * frac
        t_costs, t_basis = None, None
    # Inflation: the last shock column when the pipeline made one (market_shocks), else fixed at persona.inflation
    infl_z = shocks[:, :, len(order)] if shocks.shape[2] == len(order) + 1 else None
    pi = inflation_paths(persona, n, years, infl_z)  # (paths, years)
    pi_lag = np.concatenate([np.full((n, 1), inf), pi[:, :-1]], axis=1)
    defl_cum = np.concatenate([np.ones((n, 1)), np.cumprod(1 + pi, axis=1)], axis=1)  # price level at start of t
    # Only simulate the products this plan holds (the universe can have 100+ products).
    used = np.zeros(len(order), dtype=bool)
    for a in ACCOUNTS:
        used |= (mix_s[a] > 0).any(axis=0)
    cols = np.nonzero(used)[0]
    prods = [products[order[i]] for i in cols]
    mix_s = {a: m[:, cols] for a, m in mix_s.items()}
    shocks = shocks[:, :, cols]

    # Today's portfolio drifts (buy and hold) when CI_DRIFT is on: per-path weights per account, from its starting mix
    drift_w = ({a: np.tile(mix_s[a][0], (n, 1)) for a in ACCOUNTS}
               if (cand.is_ci and transition is None and CI_DRIFT) else None)
    fee = advisory_fee_for(persona, cand)  # advisory fee on invested assets, like a fund fee
    mu = np.array([p.expected_return - p.expense_ratio - fee for p in prods])
    sig = np.array([p.volatility for p in prods])
    gross = np.array([p.expected_return for p in prods])
    tc = np.array([p.tax_class for p in prods])
    is_bond, is_ordfund, is_1256 = tc == "bond", tc == "ordinary_fund", tc == "sec1256"
    div = np.array([p.dividend_yield if p.tax_class == "equity" else 0.0 for p in prods])
    # REIT dividends: ordinary income, 20% deductible under IRC 199A (made permanent by the OBBBA)
    reit_div = np.array([p.dividend_yield * (1 - REIT_199A_DEDUCTION) if p.tax_class == "reit" else 0.0 for p in prods])
    # Muni funds pay federally tax-exempt interest: nothing added to taxable income yearly.
    if mu_paths is not None:  # scenario mode: each path has its own expected returns (paths, products)
        gross = mu_paths[:, cols]
        mu = (gross - np.array([p.expense_ratio for p in prods]) - fee)[:, None, :]
    # inflation pass-through (TIPS indexation this year, cash yields resetting a year later); 0 for other products
    b0 = np.array([p.inflation_beta for p in prods])
    b1 = np.array([p.inflation_beta_lag for p in prods])
    r_nom = mu + sig * shocks
    if infl_z is not None and (b0.any() or b1.any()):
        r_nom = r_nom + b0 * (pi - inf)[:, :, None] + b1 * (pi_lag - inf)[:, :, None]
    r_nom = np.maximum(r_nom, -0.95)

    bal = {a: np.full(n, sw.post[a], dtype=float) for a in ACCOUNTS}
    basis = np.full(n, sw.taxable_basis)  # nominal $
    d_ord = np.zeros(n)  # taxable-account income from last year, taxed this year (real $)
    d_lt = np.zeros(n)
    failed = np.zeros(n, dtype=bool)
    heir = persona.heir_tax_rate

    pol = cand.policy
    ss_amt = persona.social_security_fra_benefit * ss_factor(pol.ss_claim_age)
    # Couple: the first death on each path (fixed seed: every plan sees the same deaths); the survivor lives to the
    # horizon (src/mortality.py, src/social_security.py, src/pension.py)
    sp = persona.spouse
    couple = sp is not None
    spouse_claim = (pol.spouse_ss_claim_age or sp.ss_claim_age) if couple else None
    if couple and persona.model_mortality:
        from mortality import DEATH_SEED, death_years
        rng_d = np.random.default_rng([DEATH_SEED, n])
        dp = death_years(persona.sex, persona.age, n, rng_d)
        ds = death_years(sp.sex, sp.age, n, rng_d)
        first_p = dp <= ds  # the client dies first (ties: the client)
        t_first = np.minimum(dp, ds)
    elif couple:
        first_p = np.zeros(n, dtype=bool)
        t_first = np.full(n, 10 ** 6)
    if couple:
        from pension import SURVIVOR_SHARE, joint_benefit
        db_form = pol.db_election if pol.db_election in SURVIVOR_SHARE else "annuity"
        db_surv = SURVIVOR_SHARE[db_form]
        db_amount = (persona.db_pension.annual_benefit if db_form == "annuity" else joint_benefit(persona, db_surv)) \
            if persona.db_pension else 0.0
    else:
        db_form, db_surv = "annuity", 0.0
        db_amount = persona.db_pension.annual_benefit if persona.db_pension else 0.0
    survivor_share = float(persona.survivor_spending_share)
    # Lifetime: the year the last of the household dies (life table; the simulation itself still runs every path to
    # the horizon, the standard planning convention). Used for "money lasts as long as you do" and for long-term care.
    if persona.model_mortality:
        from mortality import DEATH_SEED, death_years
        if couple:
            d_people = [dp, ds]
        else:
            d_people = [death_years(persona.sex, persona.age, n, np.random.default_rng([DEATH_SEED, n]))]
        t_last = np.minimum(np.maximum.reduce(d_people), years)
    else:
        d_people = [np.full(n, years)] + ([np.full(n, years)] if couple else [])
        t_last = np.full(n, years)
    # Long-term care (optional, persona.ltc): with the given probability, each person needs paid care for `years`
    # years before their death (not before start_age); the cost is added to spending (today's dollars)
    ltc = persona.ltc or {}
    ltc_cost = np.zeros((n, years))
    if float(ltc.get("annual_cost", 0) or 0) > 0:
        from mortality import DEATH_SEED as _DS
        rng_l = np.random.default_rng([_DS + 1, n])
        ages0 = [persona.age] + ([sp.age] if couple else [])
        tt = np.arange(years)[None, :]
        for d, a0 in zip(d_people, ages0):
            need_care = rng_l.random(n) < float(ltc.get("probability", 0.5))
            start = np.maximum(d - int(ltc.get("years", 2)), int(ltc.get("start_age", 65)) - a0)
            ltc_cost += float(ltc["annual_cost"]) * (need_care[:, None] & (tt >= start[:, None]) & (tt < d[:, None]))
    # Health care costs grow faster than CPI: that share of spending compounds at the excess rate from today
    hc_share = float(getattr(persona, "healthcare_share", 0.0) or 0.0)
    hc_excess = float(getattr(persona, "healthcare_excess_inflation", 0.0) or 0.0)
    # Pre-Medicare health insurance on the ACA Marketplace (src/aca.py), from retirement until 65
    use_aca = getattr(persona, "pre_medicare_coverage", "aca") == "aca"
    aca_rec = np.zeros((n, years))
    aca_cap = use_aca and bool(getattr(persona, "conversion_aca_cap", True))
    widowed_any = np.zeros(n, dtype=bool)
    rmd_age = rmd_start_age(persona.age)
    db = persona.db_pension
    lump_possible = bool(db and db.lump_sum > 0 and db.start_age > persona.age)
    take_lump = lump_possible and pol.db_election == "lump_sum"
    conv_top = bracket_top(pol.roth_conversion_bracket, status) if pol.roth_conversion_bracket else None
    irmaa_cap = bool(getattr(persona, "conversion_irmaa_cap", True))
    irmaa_tier1 = float(IRMAA_TIERS[status][0][0]) if irmaa_cap else 0.0
    rule55 = persona.retirement_age >= 55
    strategy = pol.withdrawal or "taxable_first"
    if strategy not in WD_STRATEGIES:
        raise ValueError(f"Unknown withdrawal strategy {strategy!r}")
    wd_bracket = WD_STRATEGIES[strategy].get("bracket")
    wd_top = bracket_top(wd_bracket, status) if wd_bracket else None
    spending = Spending(persona, n)
    spend_rec = np.zeros((n, years))
    bracket_binding = False
    eval_t = min(persona.evaluation_age, persona.horizon_age) - persona.age  # years until the evaluation age
    fail_year = np.full(n, years, dtype=int)  # first year spending was not met (years = never)
    funded_to_eval = np.zeros(n)  # real spending actually paid in retirement years before the evaluation age
    ret_years_to_eval = 0
    det = {k: np.zeros((n, years)) for k in ("taxable", "trad_401k", "trad_ira", "roth", "rmd_401k_required",
                                             "rmd_ira_required", "tax", "unmet", "bal_taxable", "bal_401k",
                                             "bal_ira", "bal_roth", "start_401k", "start_ira",
                                             "spending", "basis_taxable")} if detail else None

    after_tax = np.empty((n, years + 1))
    acct_hist = {a: np.empty((n, years + 1)) for a in ACCOUNTS}
    tax_paid = np.zeros((n, years))
    rmd_rec = np.zeros((n, years))
    conv_rec = np.zeros((n, years))
    pen_rec = np.zeros((n, years))
    magi_rec = np.zeros((n, years))
    irmaa_rec = np.zeros((n, years))
    rebal_rec = np.zeros((n, years))
    failed_share = np.zeros(years + 1)
    unmet_total = np.zeros(n)
    planned_total = np.zeros(n)
    short_years = np.zeros(n)
    pension_path, ss_path, contrib_path, match_path = [], [], [], []

    def snapshot(t):
        for a in ACCOUNTS:
            acct_hist[a][:, t] = bal[a]
        after_tax[:, t] = bal["taxable"] + bal["roth"] + (1 - heir) * (bal["trad_401k"] + bal["trad_ira"])

    snapshot(0)
    zeros = np.zeros(n)
    # Lifetime income annuity bought at retirement from the IRA/401(k) (policy.annuity_share; src/annuity.py)
    ann_share = float(getattr(pol, "annuity_share", 0.0) or 0.0)
    ann_t, ann_rate, ann_nom, ann_premium = None, 0.0, None, zeros
    if ann_share > 0:
        from annuity import payout_for, purchase_year
        ann_t, ann_rate = purchase_year(persona), payout_for(persona)
    for t in range(years):
        age = persona.age + t
        year = BASE_YEAR + t
        defl = defl_cum[:, t]  # per path: nominal thresholds that are not indexed shrink with realised inflation
        working = age < persona.retirement_age
        if t_costs is not None:  # transition: taxes and fees of sales scheduled for this year
            for a in ACCOUNTS:
                if t_costs[a][t]:
                    bal[a] = np.maximum(0.0, bal[a] - t_costs[a][t])
            if t_basis[t]:
                basis = basis + t_basis[t]

        # Contributions while working
        wages = persona.annual_income if working else 0.0
        pretax_def = roth_def = match = 0.0
        if working:
            d = min(persona.annual_401k_contribution, deferral_limit(age))
            roth_def = max(0.0, d - DEFERRAL_LIMIT) if wages > ROTH_CATCHUP_WAGE_THRESHOLD else 0.0
            pretax_def = d - roth_def
            match = max(0.0, min(persona.employer_match, TOTAL_DC_LIMIT - d))
            bal["trad_401k"] += pretax_def + match
            bal["roth"] += roth_def
        contrib_path.append(pretax_def + roth_def + match)
        match_path.append(match)
        base_ord = wages - pretax_def
        n65_wages = (age >= 65) + ((sp.age + t >= 65) if couple else 0)
        base_tax = np.asarray(federal_tax(base_ord, 0.0, 0.0, age, status, year, defl, n65=n65_wages)) + float(state_tax(
            persona.state, persona.state_tax_rate, age, status, other_ordinary=np.array(base_ord), pension=0.0,
            ira_dist=0.0, ss_federal_taxable=0.0, ss=0.0, agi=np.array(base_ord), ltcg=0.0))

        # Who is alive this year (couple): both, or the survivor (filing single from the year after the death)
        if couple:
            both = t < t_first
            alone = ~both
            single = t > t_first
            widowed_any |= alone
        else:
            both = np.ones(n, dtype=bool)
            alone = single = np.zeros(n, dtype=bool)
        # Step-up in basis at the first death (IRC 1014): the taxable account's basis resets to market value - all of
        # it in community-property states (IRC 1014(b)(6)), the deceased's half elsewhere (joint ownership assumed)
        if couple and persona.model_mortality:
            stepped = t == t_first + 1
            if stepped.any():
                v_nom = bal["taxable"] * defl
                share = 1.0 if persona.state in COMMUNITY_PROPERTY_STATES else 0.5
                basis = np.where(stepped, basis + share * (v_nom - basis), basis)
        # Guaranteed income
        if couple:
            from social_security import household_benefit
            alive_p = both | (alone & ~first_p)
            alive_s = both | (alone & first_p)
            ss = household_benefit(np.full(n, age), np.full(n, sp.age + t), alive_p, alive_s,
                                   persona.social_security_fra_benefit, sp.social_security_fra_benefit,
                                   pol.ss_claim_age, spouse_claim,
                                   death_age_p=persona.age + t_first, death_age_s=sp.age + t_first)
        else:
            ss = (ss_amt if age >= pol.ss_claim_age else 0.0) + zeros
        pension = zeros
        if db:
            if take_lump:
                if age == db.start_age:
                    bal["trad_ira"] += db.lump_sum / defl
            elif age >= db.start_age:
                real = db_amount / (defl_cum[:, min(years, max(0, db.start_age - persona.age))] if db.cola else defl)
                # after the client's death: single life stops, joint and survivor pays the survivor share
                pension = real * (np.where(alone & first_p, db_surv, 1.0) if couple else 1.0) + zeros
        if ann_t is not None and t == ann_t:  # buy: a share of all savings, paid from the IRA/401(k) (tax-free transfer)
            total = bal["taxable"] + bal["trad_401k"] + bal["trad_ira"] + bal["roth"]
            trad = bal["trad_401k"] + bal["trad_ira"]
            ann_premium = np.minimum(ann_share * total, trad)
            take = np.where(trad > 0, ann_premium / np.maximum(trad, 1e-9), 0.0)
            bal["trad_401k"] = bal["trad_401k"] * (1 - take)
            bal["trad_ira"] = bal["trad_ira"] * (1 - take)
            ann_nom = ann_premium * defl_cum[:, t] * ann_rate  # level in dollars for life
        if ann_nom is not None:  # ordinary income, like a pension; a couple's contract pays the survivor in full
            pension = pension + ann_nom / defl_cum[:, t]
        cut = getattr(persona, "ss_payable", None)
        if cut and year >= int(cut.get("year", 2034)):  # trust-fund depletion: only the payable share is paid
            ss = ss * float(cut.get("payable", 0.81))
        ss_path.append(float(np.mean(ss)))
        pension_path.append(float(np.mean(pension)))

        # Required minimum distributions (prior year-end balance / Uniform Lifetime factor)
        if age >= rmd_age:
            f = rmd_factor(age)
            r401, rira = bal["trad_401k"] / f, bal["trad_ira"] / f
        else:
            r401 = rira = zeros
        rmd = r401 + rira
        if det is not None:
            det["start_401k"][:, t], det["start_ira"][:, t] = bal["trad_401k"], bal["trad_ira"]

        # Medicare IRMAA (from 65, on MAGI two years back; for the first two years, this year's base income)
        irmaa = zeros
        if age >= IRMAA_START_AGE and not working:
            if t >= IRMAA_LOOKBACK_YEARS:
                magi_back = magi_rec[:, t - IRMAA_LOOKBACK_YEARS]
            else:
                magi_back = base_ord + pension + ss + rmd
            irmaa = irmaa_annual(magi_back, status) + zeros
            if couple and single.any():  # the survivor: single thresholds, one person on Medicare
                irmaa = np.where(single, irmaa_annual(magi_back, "single"), irmaa)
        if working:
            need = 0.0
        else:
            spend = spending.this_year(bal["taxable"] + bal["trad_401k"] + bal["trad_ira"] + bal["roth"], age=age,
                                       guaranteed=ss + pension)
            if couple:  # the survivor's household needs less (persona.survivor_spending_share)
                spend = spend * np.where(alone, survivor_share, 1.0)
            if hc_share and hc_excess:
                spend = spend * (1 - hc_share + hc_share * (1 + hc_excess) ** t)
            spend_rec[:, t] = spend
            need = spend + irmaa + ltc_cost[:, t]
        cash_in = ss + pension + rmd
        gf = np.clip(1 - basis / np.maximum(bal["taxable"] * defl, 1e-9), 0.0, 1.0)
        early = age < PENALTY_FREE_AGE
        convert = conv_top is not None and not working and age < rmd_age
        # filers aged 65+ this year, each at their own age: joint returns count both spouses, a survivor counts
        # themself (age-65 extra deduction and the OBBBA senior bonus are per person)
        if couple:
            sp_age = sp.age + t
            n65_joint = (age >= 65) + (sp_age >= 65) + zeros
            n65_single = np.where(first_p, float(sp_age >= 65), float(age >= 65))
        else:
            n65_joint = n65_single = float(age >= 65) + zeros
        per65 = AGE65_EXTRA[status] / (2 if status == "married_joint" else 1)
        ded0 = STD_DEDUCTION[status] + per65 * n65_joint
        any_single = bool(couple and single.any())
        wd_top_v, conv_top_v = wd_top, conv_top
        if any_single:  # the survivor files single: deduction and bracket tops change on those paths
            ded0 = np.where(single, STD_DEDUCTION["single"] + AGE65_EXTRA["single"] * n65_single, ded0)
            if wd_top is not None:
                wd_top_v = np.where(single, bracket_top(wd_bracket, "single"), wd_top)
            if conv_top is not None:
                conv_top_v = np.where(single, bracket_top(pol.roth_conversion_bracket, "single"), conv_top)

        # ACA benchmark premium for the household members under 65 (once retired), and the household size
        aca_bench = zeros
        people = (1 + (both if couple else zeros)).astype(float) if couple else np.ones(n)
        if use_aca and not working:
            from aca import benchmark_premium, poverty_line
            ap = (alive_p if couple else np.ones(n, bool)) & (age < 65)
            bp = benchmark_premium(age) if age < 65 else 0.0
            aca_bench = ap * bp
            if couple:
                as_ = alive_s & (sp.age + t < 65)
                aca_bench = aca_bench + as_ * (benchmark_premium(sp.age + t) if sp.age + t < 65 else 0.0)
            if persona.aca_benchmark_annual:  # the client's own quote, for the whole household
                full = (benchmark_premium(age) if age < 65 else 0.0) + (
                    benchmark_premium(sp.age + t) if couple and sp.age + t < 65 else 0.0)
                aca_bench = np.where(aca_bench > 0, aca_bench * persona.aca_benchmark_annual / max(full, 1e-9), 0.0)
            aca_cliff = 4.0 * (poverty_line(1) + 5500.0 * (people - 1))
        aca_cost = zeros

        T = zeros
        tss = 0.85 * ss + zeros
        wt = w4 = wi = wr = x4 = xi = unmet = zeros
        for _ in range(GROSS_UP_ITERATIONS):
            T_prev, aca_prev = T, aca_cost
            short = np.maximum(0.0, need + T + aca_cost - cash_in)
            if wd_top is not None:  # bracket-filling: Traditional first, up to the top of the target bracket
                trad_first = np.maximum(0.0, wd_top_v + ded0 - (base_ord + pension + rmd + d_ord + tss))
            elif strategy == "owl" and trad_schedule is not None:
                trad_first = trad_schedule[t] * np.maximum(0.0, bal["trad_401k"] + bal["trad_ira"] - rmd)
            else:
                trad_first = zeros
            wt, w4, wi, wr, unmet = draw(strategy, short, bal["taxable"], bal["trad_401k"] - r401,
                                         bal["trad_ira"] - rira, bal["roth"], trad_first,
                                         allow_401=(not early) or rule55, allow_ira=not early, working=working)
            if convert:
                room = np.maximum(0.0, conv_top_v + ded0 - (base_ord + pension + rmd + w4 + wi + d_ord + tss))
                if aca_cap and np.any(aca_bench > 0):
                    # on the Marketplace: stay below the 400%-of-poverty-line cliff if the household is below it
                    magi_aca = base_ord + pension + rmd + w4 + wi + d_ord + ss + wt * gf + d_lt
                    below = magi_aca < aca_cliff
                    room = np.where((aca_bench > 0) & below, np.minimum(room, np.maximum(0.0, aca_cliff - 1.0 - magi_aca)),
                                    room)
                if irmaa_cap and age >= IRMAA_START_AGE - IRMAA_LOOKBACK_YEARS:
                    # MAGI (this year's) sets the Medicare premium two years later: stay under the first tier
                    magi_now = base_ord + pension + rmd + w4 + wi + d_ord + tss + wt * gf + d_lt
                    tier1 = np.where(single, float(IRMAA_TIERS["single"][0][0]), irmaa_tier1) if any_single \
                        else irmaa_tier1
                    room = np.minimum(room, np.maximum(0.0, tier1 - magi_now))
                xi = np.minimum(room, bal["trad_ira"] - rira - wi)
                x4 = np.minimum(room - xi, bal["trad_401k"] - r401 - w4)
            pen_base = (wi + (zeros if rule55 else w4)) if early else zeros
            ira_dist = rmd + w4 + wi + xi + x4
            ordinary = base_ord + pension + ira_dist + d_ord
            realized = wt * gf
            lt = realized + d_lt
            def _taxes(stat):
                tss_ = taxable_social_security(ss, ordinary + lt, stat, defl)
                fed_ = federal_tax(ordinary + tss_, lt, realized + d_lt + d_ord, age, stat, year, defl, n65=n65_joint)
                stx_ = state_tax(persona.state, persona.state_tax_rate, age, stat, other_ordinary=base_ord + d_ord,
                                 pension=pension, ira_dist=ira_dist, ss_federal_taxable=tss_, ss=ss,
                                 agi=ordinary + tss_ + lt, ltcg=lt)
                return tss_, fed_, stx_
            tss, fed, stx = _taxes(status)
            if any_single:  # survivors: the single-filer tax, computed only on their paths
                ix = np.nonzero(single)[0]
                sub = lambda v: v[ix] if np.ndim(v) else v  # noqa: E731
                tss_s = taxable_social_security(sub(ss), sub(ordinary + lt), "single", sub(defl))
                fed_s = federal_tax(sub(ordinary) + tss_s, sub(lt), sub(realized + d_lt + d_ord), age, "single", year,
                                    sub(defl), n65=sub(n65_single))
                stx_s = state_tax(persona.state, persona.state_tax_rate, age, "single",
                                  other_ordinary=sub(base_ord + d_ord), pension=sub(pension), ira_dist=sub(ira_dist),
                                  ss_federal_taxable=tss_s, ss=sub(ss), agi=sub(ordinary) + tss_s + sub(lt), ltcg=sub(lt))
                tss, fed, stx = np.array(tss, dtype=float), np.array(fed, dtype=float), np.array(stx, dtype=float)
                tss[ix], fed[ix], stx[ix] = tss_s, fed_s, stx_s
            pen = pen_base * (EARLY_WITHDRAWAL_PENALTY + st["early_extra"])
            T = np.maximum(0.0, fed + stx + pen - base_tax)
            if np.any(aca_bench > 0):  # premium after the credit, on this iteration's income (ACA MAGI adds all SS)
                from aca import net_premium
                aca_cost = np.where(aca_bench > 0, net_premium(aca_bench, ordinary + lt + ss, people), 0.0)

            # converged when the tax (and ACA premium) the withdrawals were sized for equals the tax they cause
            if float(np.max(np.abs(T - T_prev) + np.abs(aca_cost - aca_prev))) < GROSS_UP_TOL:
                break
        # Tax still owed after the last pass (not converged) is a real shortfall, never silently dropped: it is paid
        # from what is left, and anything that cannot be paid counts as unmet spending.
        owed = np.maximum(0.0, need + T + aca_cost - (cash_in + wt + w4 + wi + wr) - unmet)
        if np.any(owed > GROSS_UP_TOL):
            unmet = unmet + owed
        magi_rec[:, t] = ordinary + tss + lt
        irmaa_rec[:, t] = irmaa
        # did the bracket limit ever bind? if not, a wider bracket would give the identical plan (pipeline reuses it)
        if wd_top is not None and not working and ((not early) or rule55) and not bracket_binding:
            bracket_binding = bool(np.any(short > trad_first + 1e-6))

        # Apply the year's cash flows
        basis = basis * (1 - wt / np.maximum(bal["taxable"], 1e-9))
        bal["taxable"] = bal["taxable"] - wt
        bal["trad_401k"] = bal["trad_401k"] - r401 - w4 - x4
        bal["trad_ira"] = bal["trad_ira"] - rira - wi - xi
        bal["roth"] = bal["roth"] + xi + x4 - wr
        aca_rec[:, t] = aca_cost
        surplus = np.maximum(0.0, cash_in + wt + w4 + wi + wr - need - T - aca_cost)
        bal["taxable"] = bal["taxable"] + surplus
        basis = basis + surplus * defl
        if not working and t < eval_t:  # shortfall depth: how much of the planned spending went unpaid, and for how long
            unmet_total += np.minimum(unmet, spend_rec[:, t])
            planned_total += spend_rec[:, t]
            short_years += (unmet > 1.0)
        newly = (unmet > 1.0) & ~failed
        fail_year[newly] = t
        failed |= unmet > 1.0
        if not working and t < eval_t:
            funded_to_eval += np.maximum(spend_rec[:, t] - unmet, 0.0)
            ret_years_to_eval += 1
        if det is not None:
            for k, v in (("taxable", wt), ("trad_401k", w4), ("trad_ira", wi), ("roth", wr),
                         ("rmd_401k_required", r401), ("rmd_ira_required", rira), ("tax", T), ("unmet", unmet),
                         ("bal_taxable", bal["taxable"]), ("bal_401k", bal["trad_401k"]),
                         ("bal_ira", bal["trad_ira"]), ("bal_roth", bal["roth"]), ("spending", spend_rec[:, t]),
                         ("basis_taxable", basis / defl)):
                det[k][:, t] = v
        tax_paid[:, t] = T
        rmd_rec[:, t] = rmd
        conv_rec[:, t] = xi + x4
        pen_rec[:, t] = pen

        # Market year: taxable-account income realised (taxed next April), then growth
        r = r_nom[:, t, :]
        # Rebalancing the taxable account back to its mix realises gains on what is sold (taxed next year).
        if drift_w is not None:
            # Today's portfolio, held as it is: each account's weights drift with returns, nothing is sold to
            # rebalance, so no rebalancing gain is realised (audit finding 7; E18). Proposals rebalance (below).
            mt = drift_w["taxable"]
            realised = np.zeros(n)
        else:
            mt = mix_s["taxable"][t]
            port_g = (1 + r) @ mt
            drift = mt[None, :] * (1 + r) / np.maximum(port_g, 1e-9)[:, None]
            turnover = 0.5 * np.abs(drift - mt[None, :]).sum(axis=1)
            value_nom = bal["taxable"] * port_g * defl
            # A proposal is rebalanced yearly and pays the tax on the gains it sells.
            realised = turnover * value_nom * np.clip(1 - basis / np.maximum(value_nom, 1e-9), 0.0, 1.0)
        basis = basis + realised
        rebal_rec[:, t] = realised / defl_cum[:, t + 1]
        v_tax = bal["taxable"][:, None] * (mt if np.ndim(mt) == 2 else mt[None, :])
        g1256 = np.maximum(0.0, (v_tax * r * is_1256).sum(axis=1))
        ord_inc = (v_tax * (gross * is_bond + np.maximum(r, 0.0) * is_ordfund + reit_div)).sum(axis=1) \
            + (1 - SEC1256_LONG_SHARE) * g1256
        lt_inc = (v_tax * div).sum(axis=1) + SEC1256_LONG_SHARE * g1256
        for a in ACCOUNTS:
            if drift_w is not None:
                g_a = (r * drift_w[a]).sum(axis=1)
                bal[a] = np.maximum(0.0, bal[a] * (1 + g_a) / (1 + pi[:, t]))
                drift_w[a] = drift_w[a] * (1 + r) / np.maximum(1 + g_a, 1e-9)[:, None]
            else:
                bal[a] = np.maximum(0.0, bal[a] * (1 + r @ mix_s[a][t]) / (1 + pi[:, t]))
        d_ord, d_lt = ord_inc / (1 + pi[:, t]), lt_inc / (1 + pi[:, t]) + rebal_rec[:, t]
        basis = basis + (ord_inc + lt_inc) * defl  # distributions reinvested
        snapshot(t + 1)
        failed_share[t + 1] = failed.mean()

    def at(age: int, q: float) -> float:
        return float(np.quantile(after_tax[:, age - persona.age], q))

    ages = [a for a in REPORT_AGES if persona.age <= a <= persona.horizon_age]
    if persona.horizon_age not in ages:
        ages.append(persona.horizon_age)
    lifetime_tax = tax_paid.sum(axis=1)
    weights_for_vol = persona.current_weights() if cand.is_ci else cand.weights
    result = EngineResult(
        candidate=cand,
        switching_cost=sw.tax + sw.exit,
        tax_cost=sw.tax,
        exit_cost=sw.exit,
        portfolio_volatility=portfolio_volatility(weights_for_vol, products, order, corr),
        median_wealth_real={a: at(a, 0.5) for a in ages},
        p10_wealth_real={a: at(a, 0.1) for a in ages},
        success_probability=float(1 - failed.mean()),
        lifetime_tax_median=float(np.median(lifetime_tax)),
        penalties_mean=float(pen_rec.sum(axis=1).mean()),
        extra={
            "switch": sw,
            "failed_share": failed_share,
            # beyond pass/fail: the share of planned retirement spending (to the evaluation age) that went unpaid,
            # on average and on the paths that fell short, and how many years were short on those paths
            "shortfall": {"unpaid_share_mean": float(unmet_total.sum() / max(planned_total.sum(), 1e-9)),
                          "unpaid_share_if_short": float(np.mean(unmet_total[short_years > 0] / np.maximum(
                              planned_total[short_years > 0], 1e-9))) if (short_years > 0).any() else 0.0,
                          "years_short_if_short_median": float(np.median(short_years[short_years > 0]))
                          if (short_years > 0).any() else 0.0},
            "tax_by_age": np.median(tax_paid, axis=0),
            "rmd_by_age": np.median(rmd_rec, axis=0),
            "conversion_by_age": np.median(conv_rec, axis=0),
            "pension_by_age": np.array(pension_path),
            "ss_by_age": np.array(ss_path),
            "contrib_by_age": np.array(contrib_path),
            "match_by_age": np.array(match_path),
            "accounts_median": {a: np.median(acct_hist[a], axis=0) for a in ACCOUNTS},
            "ss_annual": ss_amt,
            "annuity": ({"share": ann_share, "purchase_age": persona.age + ann_t, "payout_rate": ann_rate,
                         "premium_median": float(np.median(ann_premium)),
                         "income_median_nominal": float(np.median(ann_nom)) if ann_nom is not None else 0.0}
                        if ann_t is not None else None),
            "rmd_start_age": rmd_age,
            "lump_sum_taken": take_lump,
            "lump_sum_possible": lump_possible,
            "conversions_total_median": float(np.median(conv_rec.sum(axis=1))),
            "failed": failed.copy(),
            "fail_year": fail_year,
            "funded_to_eval": funded_to_eval,
            "ret_years_to_eval": ret_years_to_eval,
            "eval_t": eval_t,
            # planning years left after the evaluation age: the wealth left then is consumed over them
            "years_after_eval": max(persona.horizon_age - min(persona.evaluation_age, persona.horizon_age), 1),
            "withdrawal": strategy,
            "bracket_binding": bracket_binding,
            "widowed_share": float(widowed_any.mean()),
            # money lasts through the last full year of the household's life (life table), not just to the horizon
            "success_lifetime": float(np.mean(fail_year >= t_last)),
            "inflation_model": "stochastic" if infl_z is not None else "fixed",
            "inflation_median": float(np.median(pi.mean(axis=1))),
            "inflation_p90": float(np.quantile(pi.mean(axis=1), 0.9)),
            "price_level_end_p10_p50_p90": [float(x) for x in np.quantile(defl_cum[:, -1], [0.1, 0.5, 0.9])],
            "ltc_total_median": float(np.median(ltc_cost.sum(axis=1))),
            "ltc_share_with_care": float(np.mean(ltc_cost.sum(axis=1) > 0)),
            "aca_by_age": np.median(aca_rec, axis=0),
            "aca_total_median": float(np.median(aca_rec.sum(axis=1))),
            "first_death_age_median": (float(np.median(np.minimum(t_first, years) + persona.age)) if couple else None),
            "spending_rule": spending.rule,
            "spending_by_age": np.median(spend_rec, axis=0),
            "spending_p10_by_age": np.quantile(spend_rec, 0.10, axis=0),
            "detail": det,
            "irmaa_by_age": np.median(irmaa_rec, axis=0),
            "irmaa_total_median": float(np.median(irmaa_rec.sum(axis=1))),
            "rebalance_gains_median": float(np.median(rebal_rec.sum(axis=1))),
        },
    )
    return result, after_tax
