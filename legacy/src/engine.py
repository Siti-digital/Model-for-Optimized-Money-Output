"""Finance engine: switching cost + year-by-year simulation of one candidate plan (PI).

Model (rules from the finance team's pension and commodities playbooks, Nov 2026):
- Simulated in real (today's) dollars. Product returns are normal draws, correlated through each
  product's correlation with US equities plus explicit overrides (commodities playbook gives the
  equity correlations).
- Four accounts: taxable, 401(k), traditional IRA, Roth. Every account is rebalanced yearly to the plan's
  mix (the current portfolio keeps each account's own mix).
- Switching (once, at the start): exit charges on everything sold; tax only on gains sold in the taxable
  account, at a rate set by the product's tax class. Sales inside 401(k)/IRA/Roth are tax-free.
- While working: 401(k) deferrals up to the legal limit for the age (catch-ups; Roth catch-up above
  $150k wages) plus employer match. Tax on taxable-account income is paid from that account.
- From retirement: spending is met from Social Security, DB pension, RMDs, then withdrawals in order
  taxable -> 401(k) -> IRA -> Roth. Taxes (federal, state, early-withdrawal penalty) are grossed up
  so spending is after tax. Surplus income is reinvested in the taxable account.
- Optional Roth conversions in the years between retirement and RMD age.
- Success = spending met in every year to the horizon. Wealth is after-tax: pre-tax balances are
  reduced by the heirs' tax rate; taxable accounts get a stepped-up basis at death.
- All candidates use the same random paths, so differences come from the plan, not luck.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from models import ACCOUNTS, Candidate, EngineResult, Persona, Product
from states import STATES, state_tax
from tax import (
    BASE_YEAR, COLLECTIBLE_MAX_RATE, DEFERRAL_LIMIT, EARLY_WITHDRAWAL_PENALTY, NIIT_RATE, NIIT_THRESHOLD,
    ROTH_CATCHUP_WAGE_THRESHOLD, SEC1256_LONG_SHARE, STD_DEDUCTION, AGE65_EXTRA, TOTAL_DC_LIMIT, bracket_top,
    deferral_limit, federal_tax, ltcg_rate, marginal_rate, rmd_factor, rmd_start_age, ss_factor,
    taxable_social_security,
)

REPORT_AGES = (60, 70, 80, 90)
GROSS_UP_ITERATIONS = 4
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


def make_shocks(n_products: int, years: int, n_paths: int, seed: int = 42,
                corr: Optional[np.ndarray] = None) -> np.ndarray:
    """Standard normal shocks (paths, years, products), correlated across products. Shared by all candidates."""
    z = np.random.default_rng(seed).standard_normal((n_paths, years, n_products))
    if corr is not None:
        z = z @ np.linalg.cholesky(corr).T
    return z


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
    taxable = max(0.0, wages - deferral - STD_DEDUCTION[status])
    st = STATES[persona.state]
    state = persona.state_tax_rate if st["income_tax"] else 0.0
    return {
        "ordinary": marginal_rate(taxable, status),
        "ltcg": ltcg_rate(taxable, status),
        "niit": NIIT_RATE if wages > NIIT_THRESHOLD[status] else 0.0,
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
    return rates["ltcg"] + rates["niit"] + rates["state_ltcg"]


def account_mixes(persona: Persona, cand: Candidate, order: List[str]) -> Dict[str, np.ndarray]:
    agg = np.array([cand.weights.get(p, 0.0) for p in order])
    out = {}
    for a in ACCOUNTS:
        if cand.account_weights is not None:  # partial switch: listed accounts move, the rest stay as held
            m = cand.account_weights.get(a) or persona.account_mix(a)
            out[a] = np.array([m.get(p, 0.0) for p in order]) if m else agg
            continue
        m = persona.account_mix(a) if cand.is_ci else {}
        out[a] = np.array([m.get(p, 0.0) for p in order]) if m else agg
    return out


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
            keep = cand.is_ci or (cand.account_weights is not None and a not in cand.account_weights)
            target = c if keep else mixes[a][i] * total
            if c <= 0 and target <= 0:
                continue
            sold = max(0.0, c - target)
            gf = max(0.0, (c - bas.get(p, 0.0)) / c) if (a == "taxable" and c > 0) else 0.0
            rate = sale_tax_rate(products[p].tax_class, rates) if a == "taxable" else 0.0
            t = sold * gf * rate
            e = sold * products[p].exit_charge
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
) -> Tuple[EngineResult, np.ndarray]:
    """Simulate one candidate. Returns the result and after-tax real wealth paths (paths, years+1).

    `shocks` is either the original (paths, years, products) standard-normal array (returns = mu + sigma z,
    the default and golden-baseline path) or a scenarios.ScenarioSet of gross nominal annual returns with
    optional per-path inflation.
    """
    status = persona.filing_status
    st = STATES[persona.state]
    inf = persona.inflation
    n, years, _ = shocks.shape
    prods = [products[p] for p in order]
    sw = switching(persona, products, cand, order)
    mix = account_mixes(persona, cand, order)

    mu = np.array([p.expected_return - p.expense_ratio for p in prods])
    sig = np.array([p.volatility for p in prods])
    gross = np.array([p.expected_return for p in prods])
    tc = np.array([p.tax_class for p in prods])
    is_bond, is_ordfund, is_1256 = tc == "bond", tc == "ordinary_fund", tc == "sec1256"
    div = np.array([p.dividend_yield if p.tax_class == "equity" else 0.0 for p in prods])
    infl_path = None
    if isinstance(shocks, np.ndarray):
        r_nom = np.maximum(mu + sig * shocks, -0.95)
    else:  # ScenarioSet
        er = np.array([p.expense_ratio for p in prods])
        r_nom = np.maximum(shocks.returns - er, -0.95)
        infl_path = shocks.inflation
    if infl_path is not None:
        cum_defl = np.concatenate([np.ones((n, 1)), np.cumprod(1 + infl_path, axis=1)], axis=1)
    _num = float if infl_path is None else np.asarray

    bal = {a: np.full(n, sw.post[a], dtype=float) for a in ACCOUNTS}
    basis = np.full(n, sw.taxable_basis)  # nominal $
    d_ord = np.zeros(n)  # taxable-account income from last year, taxed this year (real $)
    d_lt = np.zeros(n)
    failed = np.zeros(n, dtype=bool)
    heir = persona.heir_tax_rate

    pol = cand.policy
    ss_amt = persona.social_security_fra_benefit * ss_factor(pol.ss_claim_age)
    rmd_age = rmd_start_age(persona.age)
    db = persona.db_pension
    lump_possible = bool(db and db.lump_sum > 0 and db.start_age > persona.age)
    take_lump = lump_possible and pol.db_election == "lump_sum"
    conv_top = bracket_top(pol.roth_conversion_bracket, status) if pol.roth_conversion_bracket else None
    rule55 = persona.retirement_age >= 55

    after_tax = np.empty((n, years + 1))
    acct_hist = {a: np.empty((n, years + 1)) for a in ACCOUNTS}
    tax_paid = np.zeros((n, years))
    rmd_rec = np.zeros((n, years))
    conv_rec = np.zeros((n, years))
    pen_rec = np.zeros((n, years))
    from withdrawals import WithdrawalRule, irmaa_cost, irmaa_table
    opts = getattr(persona, "options", {}) or {}
    wrule = WithdrawalRule(persona, n)
    irmaa_tab = irmaa_table(status) if opts.get("model_irmaa") else None
    magi_hist: List[np.ndarray] = []
    irmaa_rec = np.zeros(n)
    need_total = np.zeros(n)
    unmet_total = np.zeros(n)  # per-path totals only (memory: no (paths, years) array per candidate)
    first_unmet = np.full(n, -1)
    need_rec = np.zeros(years)
    failed_share = np.zeros(years + 1)
    pension_path, ss_path, contrib_path = [], [], []

    def snapshot(t):
        for a in ACCOUNTS:
            acct_hist[a][:, t] = bal[a]
        after_tax[:, t] = bal["taxable"] + bal["roth"] + (1 - heir) * (bal["trad_401k"] + bal["trad_ira"])

    snapshot(0)
    zeros = np.zeros(n)
    for t in range(years):
        age = persona.age + t
        year = BASE_YEAR + t
        defl = (1 + inf) ** t if infl_path is None else cum_defl[:, t]
        inf_t = inf if infl_path is None else infl_path[:, t]
        working = age < persona.retirement_age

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
        base_ord = wages - pretax_def
        base_tax = _num(federal_tax(base_ord, 0.0, 0.0, age, status, year, defl)) + _num(state_tax(
            persona.state, persona.state_tax_rate, age, status, other_ordinary=np.array(base_ord), pension=0.0,
            ira_dist=0.0, ss_federal_taxable=0.0, ss=0.0, agi=np.array(base_ord), ltcg=0.0))

        # Guaranteed income
        ss = ss_amt if age >= pol.ss_claim_age else 0.0
        pension = 0.0
        if db:
            if take_lump:
                if age == db.start_age:
                    bal["trad_ira"] += db.lump_sum / defl
            elif age >= db.start_age:
                pension = db.annual_benefit / ((1 + inf) ** max(0, db.start_age - persona.age) if db.cola else defl)
        ss_path.append(ss)
        pension_path.append(pension if np.ndim(pension) == 0 else float(np.median(pension)))

        # Required minimum distributions (prior year-end balance / Uniform Lifetime factor)
        if age >= rmd_age:
            f = rmd_factor(age)
            r401, rira = bal["trad_401k"] / f, bal["trad_ira"] / f
        else:
            r401 = rira = zeros
        rmd = r401 + rira

        need = 0.0 if working else persona.annual_spending_real
        if wrule.active and not working:  # opt-in decumulation rule: portfolio withdrawal + guaranteed income
            total_bal = bal["taxable"] + bal["trad_401k"] + bal["trad_ira"] + bal["roth"]
            need = wrule.withdrawal(age, total_bal, ss + pension + zeros) + ss + pension
        if irmaa_tab is not None and age >= 65 and magi_hist:  # Medicare IRMAA: MAGI two years earlier
            cost = irmaa_cost(magi_hist[max(0, t - 2)], status, irmaa_tab)
            need = need + cost
            irmaa_rec += cost
        cash_in = ss + pension + rmd
        gf = np.clip(1 - basis / np.maximum(bal["taxable"] * defl, 1e-9), 0.0, 1.0)
        early = age < PENALTY_FREE_AGE
        convert = conv_top is not None and not working and age < rmd_age
        ded0 = STD_DEDUCTION[status] + (AGE65_EXTRA[status] if age >= 65 else 0)
        # One-off Roth conversion in year 1 (ordinary income; no penalty: tax is paid from outside the IRA)
        xnow = (pol.roth_convert_now_fraction * (bal["trad_ira"] - rira)
                if (t == 0 and pol.roth_convert_now_fraction) else zeros)

        T = zeros
        tss = 0.85 * ss + zeros
        wt = w4 = wi = wr = x4 = xi = unmet = zeros
        for _ in range(GROSS_UP_ITERATIONS):
            short = np.maximum(0.0, need + T - cash_in)
            wt = np.minimum(short, bal["taxable"])
            short = short - wt
            if working:
                unmet = zeros  # wages cover anything the taxable account cannot
                w4 = wi = wr = zeros
            else:
                w4 = np.minimum(short, bal["trad_401k"] - r401)
                short = short - w4
                wi = np.minimum(short, bal["trad_ira"] - rira)
                short = short - wi
                wr = np.minimum(short, bal["roth"])
                unmet = short - wr
            if convert:
                room = np.maximum(0.0, conv_top + ded0 - (base_ord + pension + rmd + w4 + wi + d_ord + tss))
                xi = np.minimum(room, bal["trad_ira"] - rira - wi)
                x4 = np.minimum(room - xi, bal["trad_401k"] - r401 - w4)
            pen_base = (wi + (zeros if rule55 else w4)) if early else zeros
            ira_dist = rmd + w4 + wi + xi + x4 + xnow
            ordinary = base_ord + pension + ira_dist + d_ord
            realized = wt * gf
            lt = realized + d_lt
            tss = taxable_social_security(ss, ordinary + lt, status, defl)
            fed = federal_tax(ordinary + tss, lt, realized + d_lt + d_ord, age, status, year, defl)
            stx = state_tax(persona.state, persona.state_tax_rate, age, status, other_ordinary=base_ord + d_ord,
                            pension=pension, ira_dist=ira_dist, ss_federal_taxable=tss, ss=ss,
                            agi=ordinary + tss + lt, ltcg=lt)
            pen = pen_base * (EARLY_WITHDRAWAL_PENALTY + st["early_extra"])
            T = np.maximum(0.0, fed + stx + pen - base_tax)

        # Apply the year's cash flows
        basis = basis * (1 - wt / np.maximum(bal["taxable"], 1e-9))
        bal["taxable"] = bal["taxable"] - wt
        bal["trad_401k"] = bal["trad_401k"] - r401 - w4 - x4
        bal["trad_ira"] = bal["trad_ira"] - rira - wi - xi - xnow
        bal["roth"] = bal["roth"] + xi + x4 + xnow - wr
        surplus = np.maximum(0.0, cash_in + wt + w4 + wi + wr - need - T)
        bal["taxable"] = bal["taxable"] + surplus
        basis = basis + surplus * defl
        failed |= unmet > 1.0
        unmet_total += np.maximum(unmet, 0.0)
        first_unmet = np.where((first_unmet < 0) & (unmet > 1.0), t, first_unmet)
        need_rec[t] = float(np.mean(need))
        need_total += need
        if irmaa_tab is not None:
            magi_hist.append(np.asarray(ordinary + tss + lt, float) + zeros)
        tax_paid[:, t] = T
        rmd_rec[:, t] = rmd
        conv_rec[:, t] = xi + x4 + xnow
        pen_rec[:, t] = pen

        # Market year: taxable-account income realised (taxed next April), then growth
        r = r_nom[:, t, :]
        v_tax = bal["taxable"][:, None] * mix["taxable"][None, :]
        g1256 = np.maximum(0.0, (v_tax * r * is_1256).sum(axis=1))
        ord_inc = (v_tax * (gross * is_bond + np.maximum(r, 0.0) * is_ordfund)).sum(axis=1) + (1 - SEC1256_LONG_SHARE) * g1256
        lt_inc = (v_tax * div).sum(axis=1) + SEC1256_LONG_SHARE * g1256
        for a in ACCOUNTS:
            if cand.advisory_fees and cand.advisory_fees.get(a):
                bal[a] = np.maximum(0.0, bal[a] * (1 + r @ mix[a] - cand.advisory_fees[a]) / (1 + inf_t))
                continue
            bal[a] = np.maximum(0.0, bal[a] * (1 + r @ mix[a]) / (1 + inf_t))
        d_ord, d_lt = ord_inc / (1 + inf_t), lt_inc / (1 + inf_t)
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
            "tax_by_age": np.median(tax_paid, axis=0),
            "rmd_by_age": np.median(rmd_rec, axis=0),
            "conversion_by_age": np.median(conv_rec, axis=0),
            "pension_by_age": np.array(pension_path),
            "ss_by_age": np.array(ss_path),
            "contrib_by_age": np.array(contrib_path),
            "accounts_median": {a: np.median(acct_hist[a], axis=0) for a in ACCOUNTS},
            "ss_annual": ss_amt,
            "rmd_start_age": rmd_age,
            "lump_sum_taken": take_lump,
            "lump_sum_possible": lump_possible,
            "conversions_total_median": float(np.median(conv_rec.sum(axis=1))),
            "unmet_total_by_path": unmet_total,  # real $ of spending not met (risk.py: shortfall, CE spending)
            "first_unmet_year": first_unmet,  # -1 = never
            "need_by_year": need_rec,
            "need_total_by_path": need_total,
            "irmaa_total_mean": float(irmaa_rec.mean()),
            "withdrawal_rule": wrule.rule,
            "failed_by_path": failed.copy(),
            "after_tax_paths": after_tax,
        },
    )
    return result, after_tax
