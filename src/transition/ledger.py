"""Decision ledger: HOW to move from the current portfolio (CI) to the target plan, holding by holding.

For every holding, each option is simulated at household level on the SAME random paths (common random numbers):
the holding follows the option while every other holding moves to the target now. Options:
  retain       keep the holding as it is (its own slice of the account) for good
  switch_now   sell what the target does not need now (lots highest-basis first) and buy the target mix
  partial      sell only the best lots now (losses and high-basis lots) and keep the rest for good
  phased       sell over 2-3 years, each year's gains kept under the next tax threshold (yearly tax budget)
  delay        keep until the surrender charge / CDSC ends, then switch
  exchange_1035  annuity in a taxable account: exchange into the lowest-cost annuity (no tax; surrender applies)
For Traditional-IRA money with mode "roth_conversion" the options are Roth conversions instead: retain (no
conversion), switch_now (convert all now), partial (convert now up to the top of the current bracket) and delay
(convert from retirement, up to the top of the 12% bracket, until RMDs start).

Each option gets: costs (tax incl. IRMAA, exit/surrender, spreads, loads), after-tax wealth at 60/70/80/90 (median,
10th percentile), success % (spending met every year to the evaluation age), break-even age vs retain, and the
benefit vs retain (median after-tax wealth at the evaluation age).
Verdict: among allowed options whose success is >= the target (or >= retain's when retain itself misses it), the
highest certainty-equivalent spending (the evaluator's risk-adjusted measure, CRRA risk aversion 3); if it beats retain
by less than the materiality hurdle (1% of the holding's value as yearly spending), or a paired bootstrap does not show
it ahead in 95% of resamples, retain. A reason and a flip condition (what would change the call) are written for each.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from frontier import model_eligible
from engine import ACCOUNTS, TransitionSpec, correlation_matrix, evaluate, market_shocks
from models import Candidate, Holding, Persona, Policy, Product
from tax import BASE_YEAR, bracket_top, marginal_rate
from transition.costs import (CAPITAL_LOSS_ORDINARY_LIMIT, Lot, base_income, cannot_move, exit_rate, incremental_tax,
                              lots_of, sale_order,
                              spread_rate, thresholds, wash_sale_blocked, years_until_free)

REPORT_AGES = (60, 70, 80, 90)
PHASE_YEARS = (2, 3)
HURDLE = 0.01  # retain unless the best option adds more than 1% of the holding's value (bad-case wealth at 90)
BOOT_N, BOOT_SEED = 300, 7  # paired bootstrap of an option's advantage over "retain" (same paths)
CRRA = 3.0  # risk aversion of the certainty equivalent (as src/evaluator.EvalConfig.crra)
OPTION_ORDER = ("retain", "switch_now", "partial", "phased", "delay", "exchange_1035")  # simpler first on ties
LABELS = {"retain": "Retain", "switch_now": "Switch all now", "partial": "Partial (chosen lots)",
          "phased": "Phased", "delay": "Delay until the charge ends", "exchange_1035": "1035 exchange",
          "not_allowed": "Not allowed"}
CONVERSION_LABELS = {"retain": "No conversion", "switch_now": "Convert all now", "partial": "Convert part now",
                     "delay": "Convert later (low-bracket years)"}


def key_of(h: Holding) -> str:
    return f"{h.account}:{h.product_id}"


# ---------------------------------------------------------------- deterministic projection helpers

def _growth(p: Product, inflation: float) -> float:
    return (1 + p.expected_return - p.expense_ratio) / (1 + inflation) - 1


@dataclass
class Sale:
    t: int
    amount: float  # real $ of value sold (0 < amount <= remaining)
    lots: Optional[List[int]] = None  # specific lots (indices) to sell first; None = highest basis first


@dataclass
class Plan:
    """What happens to one holding: a list of sales over time; anything not sold is kept for good."""
    kind: str
    sales: List[Sale] = field(default_factory=list)
    note: str = ""
    exchange_to: Optional[str] = None


def excess(persona: Persona, h: Holding, target: Dict[str, float],
           products: Optional[Dict[str, Product]] = None) -> float:
    """Value of the holding the target does not need in its account. With `products`, each account's target comes
    from asset location (src/location.account_targets, sticky for costly-to-move holdings) - the engine's
    convention; without, every account is assumed to hold the household mix (older callers)."""
    acct_total = persona.account_totals()[h.account]
    same = sum(x.value for x in persona.current_portfolio if x.account == h.account and x.product_id == h.product_id)
    if products is not None:
        from location import account_targets
        keep = account_targets(target, persona, products)[h.account].get(h.product_id, 0.0) * acct_total
    else:
        keep = target.get(h.product_id, 0.0) * acct_total
    return max(0.0, same - keep) * (h.value / same if same else 0.0)


def build_spec(persona: Persona, products: Dict[str, Product], order: List[str], target: Dict[str, float],
               plans: Dict[int, Plan], years: int, glide: Optional[Dict[str, Any]] = None
               ) -> Tuple[TransitionSpec, Dict[int, Dict[str, float]]]:
    """Turn per-holding plans into the engine's time-phased transition. Returns (spec, costs per holding)."""
    inf = persona.inflation
    idx = {p: i for i, p in enumerate(order)}
    tw = np.zeros(len(order))
    for p, w in target.items():
        tw[idx[p]] = w
    # what money sold in an account buys: that account's own target mix (asset location), not the household mix
    from location import account_targets
    at = account_targets(target, persona, products)
    tw_acct = {}
    for a in ACCOUNTS:
        vec = np.zeros(len(order))
        for p, x in at.get(a, {}).items():
            if not any(h.account == a and h.product_id == p and cannot_move(h, products[p]) for h in persona.current_portfolio):
                vec[idx[p]] = x
        tw_acct[a] = vec / vec.sum() if vec.sum() > 0 else tw
    # glide path: the money moved into the target follows the glide (each account towards its end mix)
    tw_end = None
    if glide:
        end_w = glide["end_weights"]
        te = np.zeros(len(order))
        for p_, w_ in end_w.items():
            te[idx[p_]] = w_
        at_end = account_targets(end_w, persona, products)
        tw_end = {}
        for a in ACCOUNTS:
            vec = np.zeros(len(order))
            for p_, x in at_end.get(a, {}).items():
                if not any(h.account == a and h.product_id == p_ and cannot_move(h, products[p_])
                           for h in persona.current_portfolio):
                    vec[idx[p_]] = x
            tw_end[a] = vec / vec.sum() if vec.sum() > 0 else te
        g_years = max(1, int(glide["years"]))
    g_t = float(sum(w * _growth(products[p], inf) for p, w in target.items()))
    hs = persona.current_portfolio
    sleeves = {i: h.value for i, h in enumerate(hs)}
    lots = {i: lots_of(h) for i, h in enumerate(hs)}
    target_part = {a: 0.0 for a in ACCOUNTS}
    mix = {a: np.zeros((years, len(order))) for a in ACCOUNTS}
    costs = {a: np.zeros(years) for a in ACCOUNTS}
    basis_add = np.zeros(years)
    hcost = {i: {"tax": 0.0, "irmaa": 0.0, "aca": 0.0, "exit": 0.0, "spread": 0.0, "load": 0.0} for i in range(len(hs))}
    tax_now = exit_now = 0.0
    carry = 0.0  # capital-loss carry-forward (real $, <= 0)
    post_cost = {a: 0.0 for a in ACCOUNTS}
    rows: List[dict] = []
    buys_load = float(sum(w * (products[p].front_load + spread_rate(products[p])) for p, w in target.items()))
    sales_by_t: Dict[int, List[Tuple[int, Sale]]] = {}
    for i, pl in plans.items():
        for s in pl.sales:
            sales_by_t.setdefault(s.t, []).append((i, s))
    exchanged: Dict[int, str] = {i: pl.exchange_to for i, pl in plans.items() if pl.exchange_to}
    ex_sleeve: Dict[int, float] = {i: 0.0 for i in exchanged}  # value now in the new (1035) contract

    for t in range(years):
        defl = (1 + inf) ** t
        gains_st = gains_lt = 0.0
        ord_extra = 0.0
        gain_share: Dict[int, float] = {}
        for i, s in sales_by_t.get(t, []):
            h, p = hs[i], products[hs[i].product_id]
            amount = min(s.amount, sleeves[i])
            if amount <= 1e-6:
                continue
            ex = amount * exit_rate(p, (h.contract_year or 1) + t)
            sp = amount * spread_rate(p)
            to_target = amount - ex - sp
            load = to_target * buys_load
            hcost[i]["exit"] += ex
            hcost[i]["spread"] += sp + to_target * sum(w * spread_rate(products[q]) for q, w in target.items())
            hcost[i]["load"] += to_target * sum(w * products[q].front_load for q, w in target.items())
            if h.account == "taxable" and i not in exchanged:  # a 1035 exchange realises no gain
                # sell lots (grown to year t) in specific-ID order until `amount` is reached
                grow = (1 + _growth(p, inf)) ** t
                order_l = s.lots if s.lots is not None else sale_order(lots[i])
                left = amount
                st = lt = 0.0
                # the plan BUYS this fund only if the target holds more of it than the household does today
                # (keeping part of a holding is not a purchase, and a non-buyable fund is never bought)
                held_now = sum(x.value for x in hs if x.product_id == h.product_id)
                buys = (target.get(h.product_id, 0.0) * persona.total_value > held_now + 1.0
                        and model_eligible(p))
                washed = wash_sale_blocked(h, h.product_id, hs, buys)
                realised_nominal = 0.0
                for li in order_l:
                    lot = lots[i][li]
                    v = lot.value * grow
                    if v <= 1e-9 or left <= 1e-9:
                        continue
                    take = min(v, left)
                    frac = take / v
                    b = lot.basis * frac
                    g = take * defl - b  # nominal gain
                    if g < 0 and washed:
                        g = 0.0
                    if p.tax_class == "annuity":
                        ord_extra += g / defl
                    elif lot.long_term() or t >= 1:
                        lt += g / defl
                    else:
                        st += g / defl
                    realised_nominal += g
                    lot.value -= lot.value * frac
                    lot.basis -= b
                    left -= take
                gains_st += st
                gains_lt += lt
                gain_share[i] = gain_share.get(i, 0.0) + max(st + lt, 0.0) + (max(0.0, realised_nominal / defl)
                                                                               if p.tax_class == "annuity" else 0.0)
                if t > 0:
                    basis_add[t] += max(0.0, realised_nominal)
            sleeves[i] -= amount
            if i in exchanged:  # 1035: the money moves into the new contract (no tax, no load, no spread)
                ex_sleeve[i] += amount - ex
                sp = load = 0.0
            else:
                target_part[h.account] += to_target - load
            if t == 0:
                exit_now += ex + sp + load
            rows.append({"t": t, "holding": key_of(h), "sold": amount, "exit": ex, "spread": sp, "load": load})
        # capital-loss carry-forward: a net loss offsets up to $3,000 of other income this year, the rest carries on
        lt_eff = gains_lt + carry
        carry = 0.0
        if gains_st + lt_eff < -CAPITAL_LOSS_ORDINARY_LIMIT:
            carry = gains_st + lt_eff + CAPITAL_LOSS_ORDINARY_LIMIT
            lt_eff = -CAPITAL_LOSS_ORDINARY_LIMIT - gains_st
        if gains_st or lt_eff or ord_extra:
            tx = incremental_tax(persona, t, gains_st, lt_eff, ord_extra)
            tot = tx["federal"] + tx["state"]  # may be negative: a loss lowers this year's tax
            ir = tx["irmaa"]
            ac = tx.get("aca", 0.0)  # lost Marketplace premium credit (retired before 65)
            share_sum = sum(gain_share.values()) or 1.0
            for i, gsh in gain_share.items():
                hcost[i]["tax"] += tot * gsh / share_sum
                hcost[i]["irmaa"] += ir * gsh / share_sum
                hcost[i]["aca"] += ac * gsh / share_sum
            if t == 0:
                tax_now += tot + ir + ac
                post_cost["taxable"] += tot + ir + ac
            else:
                costs["taxable"][t] += tot + ir + ac
        # account mixes at the start of year t (after this year's sales)
        f_g = min(t / g_years, 1.0) if tw_end is not None else 0.0
        for a in ACCOUNTS:
            tw_t = tw_acct[a] if tw_end is None else (1 - f_g) * tw_acct[a] + f_g * tw_end[a]
            vec = target_part[a] * tw_t
            for i, h in enumerate(hs):
                if h.account == a and sleeves[i] > 0:
                    vec[idx[h.product_id]] += sleeves[i]
            for i, dest in exchanged.items():
                if hs[i].account == a:
                    vec[idx[dest]] += ex_sleeve[i]
            tot = vec.sum()
            mix[a][t] = vec / tot if tot > 0 else (tw if tw.sum() else vec)
        # project one year
        for i, h in enumerate(hs):
            g = _growth(products[h.product_id], inf)
            sleeves[i] *= 1 + g
            for lot in lots[i]:
                lot.value *= 1 + g
        for a in ACCOUNTS:
            target_part[a] *= 1 + g_t
        for i, dest in exchanged.items():
            ex_sleeve[i] *= 1 + _growth(products[dest], inf)

    # balances after today's moves (values are preserved except today's costs)
    post = {a: 0.0 for a in ACCOUNTS}
    for h in hs:
        post[h.account] += h.value
    for r in rows:
        if r["t"] == 0:
            post[r["holding"].split(":")[0]] -= r["exit"] + r["spread"] + r["load"]
    post["taxable"] -= post_cost["taxable"]
    shortfall = -min(0.0, post["taxable"])
    post = {a: max(0.0, v) for a, v in post.items()}
    if shortfall > 0:  # tax larger than the taxable account: paid from the IRA
        post["trad_ira"] = max(0.0, post["trad_ira"] - shortfall)
    # taxable basis after today's sales: kept lots' basis + money reinvested today (at value)
    tb = 0.0
    for i, h in enumerate(hs):
        if h.account == "taxable":
            tb += sum(l.basis for l in lots_of_after(h, plans.get(i), products, persona))
    tb += max(0.0, sum(r["sold"] - r["exit"] - r["spread"] - r["load"] for r in rows
                       if r["t"] == 0 and r["holding"].startswith("taxable:")) - post_cost["taxable"])
    spec = TransitionSpec(post=post, taxable_basis=max(0.0, tb), mix_by_year=mix, costs_by_year=costs,
                          basis_add_by_year=basis_add, tax_now=tax_now, exit_now=exit_now, rows=rows)
    return spec, hcost


def lots_of_after(h: Holding, plan: Optional[Plan], products, persona) -> List[Lot]:
    """Lots left after today's (t=0) sales of this holding."""
    lots = lots_of(h)
    if not plan:
        return lots
    left = sum(s.amount for s in plan.sales if s.t == 0)
    for s in plan.sales:
        if s.t != 0:
            continue
        for li in (s.lots if s.lots is not None else sale_order(lots)):
            if left <= 1e-9:
                break
            lot = lots[li]
            take = min(lot.value, left)
            frac = take / lot.value if lot.value else 0.0
            lot.basis -= lot.basis * frac
            lot.value -= take
            left -= take
    return lots


# ---------------------------------------------------------------- options for one holding

def options_for(persona: Persona, products: Dict[str, Product], i: int, target: Dict[str, float],
                years: int) -> List[Plan]:
    h = persona.current_portfolio[i]
    p = products[h.product_id]
    blocked = cannot_move(h, p)
    if blocked:
        return [Plan("retain", note=blocked), Plan("not_allowed", note=blocked)]
    ex = excess(persona, h, target, products)
    out = [Plan("retain")]
    if ex <= 1e-6:
        out.append(Plan("switch_now", note="nothing to sell: the target already holds this fund here"))
        return out
    out.append(Plan("switch_now", [Sale(0, ex)]))
    lots = lots_of(h)
    if h.account == "taxable" and len(lots) > 1:
        order_l = sale_order(lots)
        for k in range(1, len(order_l)):
            chosen = order_l[:k]
            amt = min(ex, sum(lots[j].value for j in chosen))
            out.append(Plan("partial", [Sale(0, amt, chosen)], note=f"sell lots {', '.join(str(j + 1) for j in chosen)}"))
    if h.account == "taxable" and sum(l.gain for l in lots) > 0 and p.tax_class != "annuity":
        out.extend(_phased(persona, h, ex, lots))
    k = years_until_free(p, h.contract_year)
    if k and 0 < k < years:
        out.append(Plan("delay", [Sale(k, 1e18)], note=f"wait {k} years until the surrender charge is 0"))
    if h.account == "taxable" and p.tax_class == "annuity":
        dest = min((q for q in products.values() if q.tax_class == "annuity" and q.open_to_new_money
                    and q.vehicle != "Income annuity"), key=lambda q: q.expense_ratio, default=None)
        if dest is not None and dest.id != p.id:
            out.append(Plan("exchange_1035", [Sale(0, ex)], exchange_to=dest.id,
                            note=f"1035 exchange into {dest.id}: no tax; the surrender charge applies; a new contract"))
    return out


def _phased(persona: Persona, h: Holding, ex: float, lots: List[Lot]) -> List[Plan]:
    """Sell over N years; each year's gain is kept under the next threshold above the projected income
    (yearly tax budget), but at least 1/N of the holding is sold each year so it finishes in N years."""
    total_gain = sum(l.gain for l in lots) * (ex / h.value)
    gain_per_dollar = max(total_gain / ex, 1e-9) if ex else 0.0
    plans = []
    for n in PHASE_YEARS:
        left = ex
        sales = []
        for t in range(n):
            if left <= 1e-6:
                break
            if t == n - 1:
                amt = left
            else:
                b = base_income(persona, t)
                magi0 = b["ordinary"] + 0.85 * b["ss"]
                nxt = [x for x in thresholds(persona) if x > magi0 + 1]
                room_gain = (nxt[0] - magi0) if nxt else total_gain
                amt = min(left, max(ex / n, room_gain / gain_per_dollar))
            sales.append(Sale(t, amt))
            left -= amt
        plans.append(Plan("phased", sales, note=f"over {len(sales)} years under a yearly tax budget"))
    return plans


def conversion_options(persona: Persona, i: int) -> List[Tuple[Plan, Policy, float]]:
    """Roth-conversion options for Traditional money: (plan, policy, amount converted now)."""
    h = persona.current_portfolio[i]
    status = persona.filing_status
    base = Policy(ss_claim_age=persona.ss_claim_age)
    b = base_income(persona, 0)
    from tax import STD_DEDUCTION
    taxable_now = max(0.0, b["ordinary"] - STD_DEDUCTION[status])
    rate = marginal_rate(taxable_now, status)
    room = max(0.0, bracket_top(rate, status) - taxable_now)
    out = [(Plan("retain", note="no Roth conversion"), base, 0.0),
           (Plan("switch_now", note=f"convert all now at the current {rate:.0%} marginal rate"), base, h.value),
           (Plan("partial", note=f"convert ${min(room, h.value):,.0f} now, up to the top of the {rate:.0%} bracket"),
            base, min(room, h.value)),
           (Plan("delay", note="convert from retirement up to the top of the 12% bracket until RMDs"),
            replace(base, roth_conversion_bracket=0.12), 0.0)]
    return out


# ---------------------------------------------------------------- simulation and the ledger

@dataclass
class Context:
    persona: Persona
    products: Dict[str, Product]
    order: List[str]
    corr: np.ndarray
    shocks: np.ndarray
    target: Dict[str, float]
    years: int
    policy: Policy
    glide: Optional[Dict[str, Any]] = None


def make_context(persona: Persona, products: Dict[str, Product], overrides, target: Dict[str, float],
                 n_paths: int = 1000, seed: int = 42, policy: Optional[Policy] = None,
                 glide: Optional[Dict[str, Any]] = None) -> Context:
    order = list(products)
    corr = correlation_matrix(products, order, overrides)
    years = persona.horizon_age - persona.age
    shocks = market_shocks(persona, products, order, corr, n_paths, seed=seed)
    return Context(persona, products, order, corr, shocks, dict(target), years,
                   policy or Policy(ss_claim_age=persona.ss_claim_age), glide)


def _run(ctx: Context, plans: Dict[int, Plan], policy: Policy, persona: Optional[Persona] = None):
    persona = persona or ctx.persona
    spec, hcost = build_spec(persona, ctx.products, ctx.order, ctx.target, plans, ctx.years, ctx.glide)
    cand = Candidate("transition", dict(ctx.target), policy, mix="transition", glide=ctx.glide)
    r, paths = evaluate(persona, ctx.products, cand, ctx.shocks, ctx.order, ctx.corr, transition=spec)
    return r, paths, spec, hcost


def _metrics(ctx: Context, r, paths) -> Dict[str, Any]:
    p = ctx.persona
    eval_t = min(p.evaluation_age, p.horizon_age) - p.age
    ages = [a for a in REPORT_AGES if p.age <= a <= p.horizon_age]
    w = {str(a): {"median": float(np.median(paths[:, a - p.age])), "p10": float(np.quantile(paths[:, a - p.age], 0.1))}
         for a in ages}
    return {"wealth": w, "success": float(np.mean(r.extra["fail_year"] >= eval_t)),
            "median_eval": float(np.median(paths[:, eval_t])), "p10_eval": float(np.quantile(paths[:, eval_t], 0.1)),
            "median_path": np.median(paths, axis=0), "w_eval": np.asarray(paths[:, eval_t], dtype=float),
            "c_path": _level_spending(r, paths[:, eval_t], _gamma(p)),
            "ret_years": max(int(r.extra.get("ret_years_to_eval", 0)), 1),
            "ce": _ce(_level_spending(r, paths[:, eval_t], _gamma(p)), _gamma(p))}


def _level_spending(r, w_eval, gamma=None) -> np.ndarray:
    """Per path level yearly spending, the evaluator's certainty-equivalent input (same yardstick:
    src/evaluator.level_spending, time-separable by default)."""
    from evaluator import level_spending
    return level_spending(r, w_eval, gamma)


def _gamma(persona) -> float:
    """The client's risk aversion (src/risk.crra_for: their own value, tolerance or volatility limit)."""
    from risk import crra_for
    return crra_for(persona)


def _ce(c, gamma: float = CRRA) -> np.ndarray:
    """CRRA certainty equivalent along the last axis (risk aversion gamma, as the evaluator)."""
    c = np.asarray(c, dtype=float)
    return np.mean(c ** (1 - gamma), axis=-1) ** (1 / (1 - gamma))


def ledger_for_holding(ctx: Context, i: int, mode: str = "transition", hurdle: float = HURDLE) -> Dict[str, Any]:
    """All options for holding i (others move to the target now) with costs, outcomes and the verdict."""
    persona = ctx.persona
    hs = persona.current_portfolio
    h = hs[i]
    default = {j: Plan("switch_now", [Sale(0, excess(persona, hs[j], ctx.target, ctx.products))]) for j in range(len(hs)) if j != i
               and not cannot_move(hs[j], ctx.products[hs[j].product_id])}
    rows = []
    if mode == "roth_conversion":
        for plan, pol, amount in conversion_options(persona, i):
            pers = persona
            if amount > 0:
                pers = _converted(persona, i, amount)
            r, paths, spec, hcost = _run(ctx, {**default}, pol, persona=pers)
            tax_now = incremental_tax(persona, 0, ordinary_extra=amount)["total"] if amount > 0 else 0.0
            cost = {"tax": tax_now, "irmaa": 0.0, "exit": 0.0, "spread": 0.0, "load": 0.0}
            rows.append({"kind": plan.kind, "note": plan.note, "allowed": True, "cost": cost,
                         "cost_total": sum(cost.values()), **_metrics(ctx, r, paths)})
    else:
        for plan in options_for(persona, ctx.products, i, ctx.target, ctx.years):
            if plan.kind == "not_allowed":
                rows.append({"kind": "not_allowed", "note": plan.note, "allowed": False})
                continue
            plans = {**default, i: plan}
            r, paths, spec, hcost = _run(ctx, plans, ctx.policy)
            c = hcost[i]
            rows.append({"_plan": plan, "kind": plan.kind, "note": plan.note, "allowed": True, "cost": c,
                         "cost_total": float(sum(c.values())), "sales": [{"year": s.t, "amount": min(s.amount, h.value)}
                                                                          for s in plan.sales], **_metrics(ctx, r, paths)})
    # keep the best variant of each kind (e.g. the best partial lot set, the best phasing)
    best_kind: Dict[str, dict] = {}
    for row in rows:
        k = row["kind"]
        if k not in best_kind or (row.get("allowed") and float(row.get("ce", -1e18)) > float(best_kind[k].get("ce", -1e18))):
            best_kind[k] = row
    rows = [best_kind[k] for k in OPTION_ORDER + ("not_allowed",) if k in best_kind]
    return _verdict(ctx, h, rows, hurdle, CONVERSION_LABELS if mode == "roth_conversion" else LABELS, mode)


def _converted(persona: Persona, i: int, amount: float) -> Persona:
    """Persona after converting `amount` of holding i to Roth today, tax paid from the taxable account."""
    tax = incremental_tax(persona, 0, ordinary_extra=amount)["total"]
    hs = [replace(x) for x in persona.current_portfolio]
    h = hs[i]
    hs[i] = replace(h, value=h.value - amount, cost_basis=h.value - amount)
    hs.append(Holding(h.product_id, amount, amount, "roth"))
    taxable = [x for x in hs if x.account == "taxable"]
    left = tax
    for x in taxable:
        cut = min(x.value, left * x.value / max(sum(y.value for y in taxable), 1e-9)) if left > 0 else 0.0
        x.value -= cut
        x.cost_basis = max(0.0, x.cost_basis - cut)
    hs = [x for x in hs if x.value > 1e-6]
    return replace(persona, current_portfolio=hs)


def _verdict(ctx: Context, h: Holding, rows: List[dict], hurdle: float, labels: Dict[str, str] = LABELS,
             mode: str = "transition") -> Dict[str, Any]:
    persona = ctx.persona
    eval_age = min(persona.evaluation_age, persona.horizon_age)
    retain = next(r for r in rows if r["kind"] == "retain")
    # The evaluator's own measure (src/evaluator.py): among options meeting the success floor, the highest
    # certainty-equivalent spending (CRRA, risk aversion 3: typical and bad outcomes both count, bad ones more); an
    # option replaces "retain" only if it gains more than the materiality hurdle AND a paired bootstrap (same paths)
    # shows it ahead in at least 95% of resamples. Bad-case and median wealth are reported alongside.
    rng = np.random.default_rng(BOOT_SEED)
    n_p = len(retain["c_path"])
    boot_idx = rng.integers(0, n_p, size=(BOOT_N, n_p))
    g = _gamma(persona)
    base_ce = _ce(retain["c_path"][boot_idx], g)
    for r in rows:
        if not r.get("allowed"):
            continue
        r["benefit"] = float(r["ce"] - retain["ce"])  # $/yr of risk-adjusted (certainty-equivalent) spending
        r["benefit_p10"] = r["p10_eval"] - retain["p10_eval"]
        r["benefit_median"] = r["median_eval"] - retain["median_eval"]
        if r is not retain:
            d = _ce(r["c_path"][boot_idx], g) - base_ce
            r["benefit_band"] = [float(np.quantile(d, 0.05)), float(np.quantile(d, 0.95))]
            r["confident"] = bool(np.quantile(d, 0.05) > 0)
        diff = r["median_path"] - retain["median_path"]
        ahead = np.nonzero(diff >= 0)[0] if r is not retain else []
        r["break_even_age"] = int(persona.age + ahead[0]) if len(ahead) and r is not retain else None
    allowed = [r for r in rows if r.get("allowed")]
    target = persona.min_success_probability
    floor = target if retain["success"] >= target else retain["success"]
    ok = [r for r in allowed if r["success"] >= floor - 1e-12]
    simple = {k: n for n, k in enumerate(OPTION_ORDER)}
    best = max(ok or allowed, key=lambda r: (round(float(r["ce"]), 2), -simple.get(r["kind"], 9)))
    materiality = hurdle * h.value / retain["ret_years"]  # 1% of the holding, as yearly spending
    blocked = next((r for r in rows if r["kind"] == "not_allowed"), None)
    if blocked:
        verdict, chosen = "not_allowed", retain
        reason = f"Cannot change: {blocked['note']}; the holding stays as it is."
        flip = "No market or tax change can flip this: the contract can no longer be surrendered or exchanged."
    elif best is retain or best["benefit"] < materiality or not best.get("confident", False):
        verdict, chosen = "retain", retain
        alt = max((r for r in ok if r is not retain), key=lambda r: float(r["ce"]), default=None)
        same = alt is not None and abs(alt["ce"] - retain["ce"]) < 0.5 and \
            all(abs(r["ce"] - retain["ce"]) < 0.5 for r in allowed)
        if same:
            reason = "Every option gives the same result (nothing needs to be sold or bought); keep it, benefit $0."
        elif best is not retain and best["benefit"] >= materiality:
            reason = (f"The best alternative ({labels[best['kind']]}) adds ${best['benefit']:,.0f}/yr of risk-adjusted "
                      f"spending, but that gain is within the noise of the simulation (it is not ahead in 95% of "
                      f"resamples); keep it.")
        elif best is not retain:
            reason = (f"The best alternative ({labels[best['kind']]}) adds only ${best['benefit']:,.0f}/yr of "
                      f"risk-adjusted spending, below the materiality hurdle (${materiality:,.0f}/yr, 1% of the "
                      f"holding spread over the retirement years); keep it.")
        elif alt is None:
            reason = "Nothing else is allowed or meets the success target; keep it."
        else:
            reason = (f"Keeping it beats every alternative; the best one ({labels[alt['kind']]}) would cost "
                      f"${-alt['benefit']:,.0f}/yr of risk-adjusted spending"
                      + (f" (it costs ${alt['cost_total']:,.0f} to do)" if alt.get("cost_total") else "") + ".")
        flip = ("Nothing to flip: the target already matches this holding." if same
                else _flip(chosen, alt if best is retain else best, h, eval_age, persona, labels, mode))
    else:
        verdict, chosen = {"switch_now": "switch"}.get(best["kind"], best["kind"]), best
        runner = max((r for r in ok if r is not best), key=lambda r: float(r["ce"]), default=retain)
        reason = (f"{labels[best['kind']]} adds ${best['benefit']:,.0f}/yr of risk-adjusted spending "
                  f"(${best['benefit_p10']:,.0f} of bad-case wealth at {eval_age}) vs "
                  f"keeping it (cost ${best['cost_total']:,.0f}"
                  + (f"; ahead from age {best['break_even_age']}" if best.get("break_even_age") else "")
                  + f"), and ${float(best['ce'] - runner['ce']):,.0f}/yr more than {labels[runner['kind']].lower()}.")
        flip = _flip(best, runner, h, eval_age, persona, labels, mode)
    chosen_plan = chosen.get("_plan")
    for r in rows:
        r.pop("_plan", None)
        r.pop("median_path", None)
        r.pop("w_eval", None)
        r.pop("c_path", None)
        r["ce"] = float(r["ce"]) if "ce" in r else None
        r["label"] = labels[r["kind"]]
    return {"holding": key_of(h), "product": h.product_id, "account": h.account, "value": h.value,
            "verdict": verdict, "chosen": chosen["kind"], "reason": reason, "flip_condition": flip,
            "benefit": float(chosen.get("benefit", 0.0)), "options": rows, "_chosen_plan": chosen_plan}


def _flip(best: dict, runner: Optional[dict], h: Holding, eval_age: int, persona: Persona,
          labels: Dict[str, str] = LABELS, mode: str = "transition") -> str:
    if runner is None:
        return "Only one option is allowed."
    margin = float(best["ce"] - runner["ce"])
    years = max(eval_age - persona.age, 1)
    per_year = margin / max(h.value, 1.0) / years
    b, r = best["kind"], runner["kind"]
    LABELS = labels  # noqa: N806 - local label set for this mode
    if mode == "roth_conversion":
        return (f"Flips to {labels[r].lower()} if the tax rate on converted money now vs later (or the heirs' "
                f"{persona.heir_tax_rate:.0%} rate) changes enough to move ${abs(margin):,.0f}/yr of risk-adjusted spending at "
                f"{eval_age} (about {abs(margin) / max(h.value, 1.0):.0%} of the IRA).")
    if {b, r} == {"retain", "switch_now"} or {b, r} == {"retain", "partial"}:
        what = "the yearly fee/return gap between the current fund and the target"
        return (f"Flips to {LABELS[r].lower()} if {what} moves by roughly {per_year:.2%} a year in its favour "
                f"(a ${margin:,.0f}/yr swing in risk-adjusted spending).")
    if "delay" in (b, r):
        return (f"Flips to {LABELS[r].lower()} if the surrender charge or the fee gap changes by about "
                f"{margin / max(h.value, 1.0):.1%} of the holding (${margin:,.0f} at {eval_age}).")
    if "phased" in (b, r):
        return (f"Flips to {LABELS[r].lower()} if the tax saved by spreading the gain changes by about "
                f"${margin:,.0f} (e.g. different brackets, NIIT or IRMAA in the selling years).")
    return f"Flips to {LABELS[r].lower()} if {LABELS[b].lower()} loses ${margin:,.0f}/yr of risk-adjusted spending."


def build_ledger(persona: Persona, products: Dict[str, Product], overrides, target: Dict[str, float],
                 n_paths: int = 1000, seed: int = 42, policy: Optional[Policy] = None,
                 modes: Optional[Dict[str, str]] = None, hurdle: float = HURDLE,
                 glide: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The ledger for every holding of the persona. modes: holding key -> "transition" | "roth_conversion".
    glide: the plan's glide path (the money moved follows it)."""
    ctx = make_context(persona, products, overrides, target, n_paths, seed, policy, glide)
    out = []
    for i, h in enumerate(persona.current_portfolio):
        out.append(ledger_for_holding(ctx, i, (modes or {}).get(key_of(h), "transition"), hurdle))
    plan = whole_portfolio(ctx, out)
    chosen_plans = plan.pop("_plans", None)
    for x in out:
        x.pop("_chosen_plan", None)
    summary = {"switch": [], "partial": [], "phased": [], "delay": [], "retain": [], "not_allowed": [],
               "exchange_1035": []}
    for x in out:
        summary.setdefault(x["verdict"], []).append(x["holding"])
    return {"holdings": out, "summary": summary, "evaluation_age": min(persona.evaluation_age, persona.horizon_age),
            "n_paths": n_paths, "seed": seed, "hurdle": hurdle, "plan": plan, "_plans": chosen_plans}


def _joint_phased(ctx: Context, chosen: Dict[int, Plan], n_years: int) -> Dict[int, Plan]:
    """All taxable holdings with gains sell over n_years under ONE yearly gain budget (room to the next tax / IRMAA
    / ACA threshold above the projected income), holdings with the least gain per dollar first; each sells at least
    1/n_years a year and the last year sells whatever is left. The other holdings keep their own verdicts."""
    persona, hs = ctx.persona, ctx.persona.current_portfolio
    plans = dict(chosen)
    need = {}
    for i, h in enumerate(hs):
        p = ctx.products[h.product_id]
        if h.account != "taxable" or cannot_move(h, p) or p.tax_class == "annuity":
            continue
        ex = excess(persona, h, ctx.target, ctx.products)
        if ex > 1e-6 and sum(l.gain for l in lots_of(h)) > 0:
            need[i] = ex
    if not need:
        return {}
    gain_share = {i: max(sum(l.gain for l in lots_of(hs[i])) / max(hs[i].value, 1e-9), 1e-9) for i in need}
    left = dict(need)
    sales: Dict[int, List[Sale]] = {i: [] for i in need}
    for t in range(n_years):
        if t == n_years - 1:
            for i, x in left.items():
                if x > 1e-6:
                    sales[i].append(Sale(t, x))
            break
        b = base_income(persona, t)
        magi0 = b["ordinary"] + b["ss"]
        nxt = [x for x in thresholds(persona) if x > magi0 + 1]
        budget = (nxt[0] - magi0) if nxt else float("inf")  # gain this year may use up to here
        for i in sorted(left, key=lambda i: gain_share[i]):
            # at least 1/n of each holding every year (so it finishes on time), more while the shared budget lasts
            amt = min(left[i], max(need[i] / n_years, max(budget, 0.0) / gain_share[i]))
            if amt > 1e-6:
                sales[i].append(Sale(t, amt))
                left[i] -= amt
                budget -= amt * gain_share[i]
    for i, ss in sales.items():
        plans[i] = Plan("phased", ss, note=f"joint phasing over {n_years} years")
    return plans


def whole_portfolio(ctx: Context, holdings: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Whole-portfolio transitions on the same paths, judged by the same rule as the holding verdicts: the combined
    per-holding verdicts, switching everything now, and joint phasing of the taxable gains over 2-3 years."""
    hs = ctx.persona.current_portfolio
    chosen = {}
    for i, x in enumerate(holdings):
        pl = x.get("_chosen_plan")
        if pl is not None and pl.kind not in ("not_allowed",):
            chosen[i] = pl
    switch_all = {i: Plan("switch_now", [Sale(0, excess(ctx.persona, h, ctx.target, ctx.products))])
                  for i, h in enumerate(hs) if not cannot_move(h, ctx.products[h.product_id])}
    for i, pl in chosen.items():  # "everything now" still moves an annuity by tax-free 1035 exchange when that was chosen
        if pl.kind == "exchange_1035" and i in switch_all:
            switch_all[i] = pl
    cands = [("combined", "The holding verdicts together", chosen), ("switch_all", "Switch everything now", switch_all)]
    for n in PHASE_YEARS:
        jp = _joint_phased(ctx, chosen, n)
        if jp:
            cands.append((f"joint_phased_{n}", f"Joint phasing of taxable gains over {n} years", jp))
    rows = []
    plans_by_key = {key: plans for key, _, plans in cands}
    for key, label, plans in cands:
        r, paths, spec, hcost = _run(ctx, plans, ctx.policy)
        m = _metrics(ctx, r, paths)
        rows.append({"key": key, "label": label, "ce": float(m["ce"]), "p10_eval": m["p10_eval"],
                     "median_eval": m["median_eval"], "success": m["success"],
                     "cost_total": float(sum(sum(c.values()) for c in hcost.values())),
                     "sales": {key_of(hs[i]): [{"year": s.t, "amount": float(min(s.amount, hs[i].value))} for s in pl.sales]
                               for i, pl in plans.items() if pl.sales}})
    target = ctx.persona.min_success_probability
    ok = [r for r in rows if r["success"] >= target - 1e-12] or rows
    best = max(ok, key=lambda r: (round(r["ce"], 2), r["key"] == "combined"))
    combined = rows[0]
    return {"options": rows, "best": best["key"], "_plans": plans_by_key[best["key"]],
            "gain_vs_combined": best["ce"] - combined["ce"],
            "note": ("The per-holding verdicts are tested together, against switching everything now and against one "
                     "shared yearly tax budget for all taxable gains; same paths, same rule (risk-adjusted spending).")}
