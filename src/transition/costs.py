"""Transition costs: tax lots, marginal-stacking capital-gains tax, exit fees / CDSC / surrender, loads, spreads,
and the rules that limit what can move.

Lots: a holding's `lots` (value, basis, acquired); without lots the whole holding is one long-term lot. Lots are
sold by specific ID, highest basis per dollar first (losses first), so each dollar sold carries the least gain.

Tax on a sale is the INCREMENTAL tax: tax(projected income for that year + the sale) - tax(projected income),
through src/tax.py, so gains stack on top of ordinary income across the 0/15/20% long-term brackets, add the 3.8%
NIIT above its threshold, change how much Social Security is taxable, and add state tax. Lots held one year or less
are short-term (ordinary rates). Net losses offset other gains in the same year and up to $3,000 of ordinary
income (carry-forward of the rest is not modelled). If the client is within two years of 65, the change in the
Medicare IRMAA surcharge (2-year look-back) is added as a cost.

Rules: annuitised contracts and holdings marked `locked` cannot move. Moves inside 401(k)/IRA/Roth are tax-free.
A 1035 exchange (annuity to annuity) has no tax, but the surrender charge applies and the new contract starts its
own surrender clock. Wash sale: a loss is disallowed when the same fund is bought within 30 days before or after
the sale (another lot bought in the last 30 days, or the plan buying that fund now in any account, IRA included;
a loss washed by an IRA purchase is lost for good).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional

import numpy as np

from engine import client_rates
from models import Holding, Persona, Product
from states import STATES
from tax import (BASE_YEAR, NIIT_RATE, STD_DEDUCTION, deferral_limit, federal_tax, irmaa_annual, ss_factor,
                 taxable_social_security)

AS_OF = date(BASE_YEAR, 11, 30)  # the date today's sales are assumed to settle
WASH_DAYS = 30
CAPITAL_LOSS_ORDINARY_LIMIT = 3000.0
SPREAD_BY_VEHICLE = {"ETF": 0.0002, "Individual stock": 0.0005, "Closed-end fund": 0.002, "Commodity pool": 0.0003}
TAX_FREE_ACCOUNTS = ("trad_401k", "trad_ira", "roth")


@dataclass
class Lot:
    value: float
    basis: float
    acquired: Optional[date] = None

    def long_term(self, on: date = AS_OF) -> bool:
        return self.acquired is None or (on - self.acquired).days > 365

    @property
    def gain(self) -> float:
        return self.value - self.basis


def lots_of(h: Holding) -> List[Lot]:
    if h.lots:
        out = []
        for x in h.lots:
            acq = date.fromisoformat(x["acquired"]) if x.get("acquired") else None
            out.append(Lot(float(x["value"]), float(x["basis"]), acq))
        return out
    return [Lot(h.value, h.cost_basis if h.account == "taxable" else h.value, None)]


def sale_order(lots: List[Lot]) -> List[int]:
    """Specific ID: highest basis per dollar first (losses first)."""
    return sorted(range(len(lots)), key=lambda i: -(lots[i].basis / lots[i].value if lots[i].value else 0.0))


def spread_rate(p: Product) -> float:
    return p.spread if p.spread is not None else SPREAD_BY_VEHICLE.get(p.vehicle, 0.0)


def exit_rate(p: Product, contract_year: Optional[int]) -> float:
    """Surrender charge / CDSC for a sale in this contract year (1 = first year); flat exit charge otherwise."""
    if p.surrender_schedule:
        y = max(1, contract_year or 1)
        return float(p.surrender_schedule[y - 1]) if y - 1 < len(p.surrender_schedule) else 0.0
    return float(p.exit_charge)


def years_until_free(p: Product, contract_year: Optional[int]) -> Optional[int]:
    """Years from now until the surrender charge reaches 0 (None if there is no schedule or it never does)."""
    if not p.surrender_schedule:
        return None
    y = max(1, contract_year or 1)
    for k in range(0, 50):
        if exit_rate(p, y + k) <= 0.0:
            return k
    return None


def cannot_move(h: Holding, p: Product) -> Optional[str]:
    if h.locked:
        return "marked as locked"
    if p.vehicle == "Income annuity" or (p.exit_charge >= 0.999 and not p.surrender_schedule):
        return "an annuitised contract cannot be surrendered or exchanged"
    return None


# ---------------------------------------------------------------- income projection and incremental tax

def base_income(persona: Persona, t: int) -> Dict[str, float]:
    """Projected ordinary income (excluding Social Security) and Social Security for year t, today's dollars.
    Working: wages less 401(k) deferral. Retired: pension, plus the part of spending not covered by Social Security
    and the pension drawn from pre-tax accounts in proportion to their share of assets."""
    age = persona.age + t
    status = persona.filing_status
    ss = persona.social_security_fra_benefit * ss_factor(persona.ss_claim_age) if age >= persona.ss_claim_age else 0.0
    sp = getattr(persona, "spouse", None)
    if sp is not None and sp.age + t >= sp.ss_claim_age:  # the spouse's own benefit (household income)
        ss += sp.social_security_fra_benefit * ss_factor(sp.ss_claim_age)
    if age < persona.retirement_age:
        d = min(persona.annual_401k_contribution, deferral_limit(age))
        return {"ordinary": max(0.0, persona.annual_income - d), "ss": ss, "age": age}
    db = persona.db_pension
    pension = db.annual_benefit if db and age >= db.start_age else 0.0
    totals = persona.account_totals()
    total = sum(totals.values()) or 1.0
    trad_share = (totals["trad_401k"] + totals["trad_ira"]) / total
    draw = max(0.0, persona.annual_spending_real - ss - pension) * trad_share
    return {"ordinary": pension + draw, "ss": ss, "age": age}


def _tax(persona: Persona, ordinary: float, st: float, lt: float, ss: float, age: int, year: int) -> Dict[str, float]:
    status = persona.filing_status
    net = st + lt
    ord_ = ordinary + max(st, 0.0)
    ltcg = max(lt, 0.0)
    if net < 0:  # net capital loss: up to $3,000 against ordinary income
        ord_, ltcg = ordinary - min(CAPITAL_LOSS_ORDINARY_LIMIT, -net), 0.0
    elif st < 0:
        ltcg = max(0.0, lt + st)
        ord_ = ordinary
    elif lt < 0:
        ord_, ltcg = ordinary + max(0.0, st + lt), 0.0
    tss = float(taxable_social_security(ss, ord_ + ltcg, status))
    nii = max(0.0, max(st, 0.0) + ltcg) if net >= 0 else 0.0
    fed = float(federal_tax(ord_ + tss, ltcg, nii, age, status, year))
    stt = STATES[persona.state]
    rate = persona.state_tax_rate if stt["income_tax"] else 0.0
    state = rate * max(0.0, ord_ + ltcg * stt["ltcg_factor"])
    magi = ord_ + tss + ltcg
    return {"federal": fed, "state": state, "magi": magi}


def incremental_tax(persona: Persona, t: int, short_gain: float = 0.0, long_gain: float = 0.0,
                    ordinary_extra: float = 0.0) -> Dict[str, float]:
    """Extra tax caused by realising these amounts in year t (marginal stacking), plus the IRMAA change."""
    b = base_income(persona, t)
    year = BASE_YEAR + t
    t0 = _tax(persona, b["ordinary"], 0.0, 0.0, b["ss"], b["age"], year)
    t1 = _tax(persona, b["ordinary"] + ordinary_extra, short_gain, long_gain, b["ss"], b["age"], year)
    fed, state = t1["federal"] - t0["federal"], t1["state"] - t0["state"]
    irmaa = 0.0
    if b["age"] + 2 >= 65:  # MAGI this year sets the surcharge two years later
        irmaa = float(irmaa_annual(t1["magi"], persona.filing_status) - irmaa_annual(t0["magi"], persona.filing_status))
    aca_delta = aca_cost_change(persona, t, b, ordinary_extra + max(short_gain + long_gain, -CAPITAL_LOSS_ORDINARY_LIMIT))
    return {"federal": fed, "state": state, "irmaa": max(0.0, irmaa), "aca": aca_delta,
            "total": fed + state + max(0.0, irmaa) + aca_delta, "magi_before": t0["magi"], "magi_after": t1["magi"]}


def _aca_household(persona: Persona, t: int):
    """(benchmark premium, household size) in year t if the household is retired, under 65 and on the Marketplace."""
    if getattr(persona, "pre_medicare_coverage", "aca") != "aca" or persona.age + t < persona.retirement_age:
        return 0.0, 1
    from aca import benchmark_premium
    bench = benchmark_premium(persona.age + t) if persona.age + t < 65 else 0.0
    sp = getattr(persona, "spouse", None)
    if sp is not None and sp.age + t < 65:
        bench += benchmark_premium(sp.age + t)
    return bench, (2 if sp is not None else 1)


def aca_cost_change(persona: Persona, t: int, b: Dict[str, float], extra_income: float) -> float:
    """Change in the household's Marketplace premium (after the credit) caused by extra income in year t."""
    bench, people = _aca_household(persona, t)
    if bench <= 0:
        return 0.0
    from aca import net_premium
    magi0 = b["ordinary"] + b["ss"]  # ACA MAGI counts all of Social Security
    return float(net_premium(bench, magi0 + extra_income, people) - net_premium(bench, magi0, people))


def thresholds(persona: Persona) -> List[float]:
    """MAGI levels where the cost of realising a gain jumps: top of the 0% and 15% long-term brackets (as MAGI),
    the NIIT threshold and the IRMAA tiers."""
    from tax import IRMAA_TIERS, LTCG_THRESHOLDS, NIIT_THRESHOLD
    s = persona.filing_status
    std = STD_DEDUCTION[s]
    out = [LTCG_THRESHOLDS[s][0] + std, LTCG_THRESHOLDS[s][1] + std, NIIT_THRESHOLD[s]]
    out += [t[0] for t in IRMAA_TIERS[s]]
    if getattr(persona, "pre_medicare_coverage", "aca") == "aca" and persona.retirement_age < 65:
        from aca import poverty_line
        out.append(4.0 * poverty_line(2 if getattr(persona, "spouse", None) is not None else 1))  # ACA cliff
    return sorted(out)


def wash_sale_blocked(h: Holding, product_id: str, all_holdings: List[Holding], buys_product: bool,
                      sale_date: date = AS_OF) -> Optional[str]:
    """Reason a loss on this holding would be disallowed, or None."""
    if buys_product:
        return "the plan buys the same fund within 30 days (losses washed by an IRA purchase are lost for good)"
    for other in all_holdings:
        if other.product_id != product_id or not other.lots:
            continue
        for x in other.lots:
            if x.get("acquired") and abs((sale_date - date.fromisoformat(x["acquired"])).days) <= WASH_DAYS:
                return f"a lot of the same fund was bought on {x['acquired']}, within 30 days"
    return None
