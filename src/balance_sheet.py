"""Step 1 add-on: the household balance sheet (funded status), the first thing a planner shows.

Everything in today's dollars, discounted at the real 10-year TIPS yield (the same rate as the Social Security
claiming optimiser), before income tax (the simulation does the taxes):

  assets      = portfolio today + future 401(k) saving (deferral + match while working)
                + Social Security (client and spouse, at their current claiming ages) + the DB pension
  liabilities = retirement spending (with the health-care share growing faster than prices)

Two versions:
  planning  - everyone lives to the planning horizon (the simulation's convention): conservative;
  expected  - weighted by the US life table: each year counts with the chance someone is alive (a survivor alone
              spends persona.survivor_spending_share of the couple's budget).
funded ratio = assets / liabilities; 1.0 = exactly enough in present value, before market risk.
Guaranteed-income coverage = Social Security + pension at 70 / spending: how much of the budget does not depend on
markets (the "floor" in floor-and-upside planning).
"""
from __future__ import annotations

from typing import Any, Dict

import numpy as np

from mortality import survival
from models import Persona
from social_security import own_factor, real_rate
from tax import deferral_limit


def funded_status(persona: Persona) -> Dict[str, Any]:
    r, r_src = real_rate()
    H = persona.horizon_age - persona.age
    t = np.arange(H)
    d = (1 + r) ** -t
    infl = persona.inflation
    ages = persona.age + t
    ret = ages >= persona.retirement_age
    sp = persona.spouse

    # survival (expected version): client, spouse, and the chance at least one is alive / both alive
    sc = survival(persona.sex, persona.age, H + 1)[:H] / survival(persona.sex, persona.age, H + 1)[0]
    if sp is not None:
        ss_ = survival(sp.sex, sp.age, H + 1)[:H] / survival(sp.sex, sp.age, H + 1)[0]
        both = sc * ss_
        one = sc + ss_ - 2 * both
    else:
        ss_ = np.zeros(H)
        both, one = sc, np.zeros(H)

    hc = 1 - persona.healthcare_share + persona.healthcare_share * (1 + persona.healthcare_excess_inflation) ** t
    spend = persona.annual_spending_real * hc * ret
    liab_plan = float((spend * d).sum())
    liab_exp = float((spend * (both + one * persona.survivor_spending_share) * d).sum()) if sp is not None else \
        float((spend * sc * d).sum())

    working = ~ret
    save = np.array([min(persona.annual_401k_contribution, deferral_limit(int(a))) + persona.employer_match
                     for a in ages]) * working
    ss_c = persona.social_security_fra_benefit * own_factor(persona.ss_claim_age) * (ages >= persona.ss_claim_age)
    if sp is not None:
        sp_ages = sp.age + t
        ss_s = sp.social_security_fra_benefit * own_factor(sp.ss_claim_age) * (sp_ages >= sp.ss_claim_age)
    else:
        ss_s = np.zeros(H)
    db = persona.db_pension
    pen = np.zeros(H)
    if db:
        on = ages >= db.start_age
        pen = db.annual_benefit * on * (1.0 if db.cola else (1 + infl) ** -np.maximum(t, 0))
        if db.cola:  # indexed from the start date only
            pen = pen * (1 + infl) ** -max(0, db.start_age - persona.age)
    port = persona.total_value
    pv = {"portfolio": port, "future_saving": float((save * d).sum()),
          "social_security": float(((ss_c + ss_s) * d).sum()), "pension": float((pen * d).sum())}
    pv_exp = {"portfolio": port, "future_saving": float((save * sc * d).sum()),
              "social_security": float(((ss_c * sc + ss_s * ss_) * d).sum()), "pension": float((pen * sc * d).sum())}
    assets_plan, assets_exp = sum(pv.values()), sum(pv_exp.values())
    a70 = 70 - persona.age
    guaranteed70 = float(ss_c[a70] + ss_s[a70] + pen[a70]) if 0 <= a70 < H else 0.0
    spend70 = float(spend[a70]) if 0 <= a70 < H else persona.annual_spending_real
    fr_plan, fr_exp = assets_plan / max(liab_plan, 1.0), assets_exp / max(liab_exp, 1.0)
    cover = guaranteed70 / max(spend70, 1.0)
    text = (f"In today's dollars at a {r:.2%} real rate, the household has {fr_plan:.2f} times what its retirement "
            f"spending to {persona.horizon_age} costs (planning to {persona.horizon_age}), and {fr_exp:.2f} times when "
            f"weighted by life expectancy. At 70, Social Security and the pension cover {cover:.0%} of spending; the "
            f"rest depends on the portfolio.")
    return {"rate": r, "rate_source": r_src, "assets": pv, "assets_expected": pv_exp,
            "assets_total": assets_plan, "assets_total_expected": assets_exp,
            "liabilities": liab_plan, "liabilities_expected": liab_exp,
            "funded_ratio": fr_plan, "funded_ratio_expected": fr_exp,
            "guaranteed_income_at_70": guaranteed70, "spending_at_70": spend70, "guaranteed_coverage": cover,
            "basis": "before income tax; today's claiming ages and the pension as a single-life annuity",
            "text": text}


def equity_target(persona: Persona, products: Dict[str, Any], gamma: float) -> Dict[str, Any]:
    """The stock share of the portfolio that the household balance sheet points to (Merton's rule with human
    capital, as in Bodie, Merton and Samuelson 1992 and Ibbotson et al. 2007, "Lifetime Financial Advice").

    The household's whole wealth is the portfolio F plus the present value G of income that does not depend on
    markets (future saving, Social Security and the DB pension, life-expectancy weighted, at the real TIPS yield).
    G behaves like a bond, so the optimal risky share of the WHOLE wealth, k = equity premium / (risk aversion x
    equity variance), applies to F + G and all of it sits in the portfolio:  share of F = k x (F + G) / F.
    A household with a large pension or Social Security can hold more stocks; one that relies on the portfolio
    alone holds k. Used by the evaluator to choose among plans that are economically equivalent."""
    eq, cash = products.get("EQ"), products.get("CASH")
    if eq is None or cash is None or eq.volatility <= 0 or gamma <= 0:
        return {"target": None, "reason": "no equity or cash product to price the premium"}
    premium = float(eq.expected_return - cash.expected_return)
    k = premium / (gamma * eq.volatility ** 2)
    bs = funded_status(persona)
    F = max(float(persona.total_value), 1.0)
    a = bs["assets_expected"]
    G = float(a["future_saving"] + a["social_security"] + a["pension"])
    raw = k * (F + G) / F
    return {"target": float(min(max(raw, 0.0), 1.0)), "raw": float(raw), "k": float(k), "premium": premium,
            "equity_volatility": float(eq.volatility), "gamma": float(gamma), "portfolio": F,
            "guaranteed_pv": G, "ratio": (F + G) / F,
            "method": "Merton share k x (F + G) / F; G = PV of future saving, Social Security and pension "
                      "(life-expectancy weighted, real TIPS yield); k = (EQ - CASH return) / (risk aversion x EQ "
                      "variance)"}
