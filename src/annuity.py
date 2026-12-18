"""Lifetime income annuity (SPIA) as a retirement choice (plan step 4, simulated in step 6).

The choice: at retirement (or now, if already retired) move a share of savings from the IRA/401(k) into a single
premium immediate annuity. It is a direct, tax-free transfer (a qualified annuity); every payment is ordinary income,
like a pension. Payments are level in dollars (no inflation adjustment, the usual contract), last for life - for a
couple, as long as either spouse lives (joint and 100% survivor) - and nothing is left to heirs.

Price. payout rate = load / a(ages), where a is the life-contingent annuity factor (IRS 2026 mortality table, the
engine's own, discounted at the consensus intermediate Treasury return) and `load` is calibrated once so a 65-year-old
man gets the market quote in data/universe/annuities_insurance.json (SPIA: $701/month per $100,000, 8.41%/yr). The
load carries the insurer's margin and annuitant (healthier-than-average) mortality. Other ages, sexes and the joint
contract follow from the same table; the joint 65/65 quote ($622/month, 7.46%) is an independent check (tests).

Eligibility (who is offered it): savings in an IRA or 401(k), retirement within 10 years, and an age at purchase
from 55 to 85, and the client has asked for it (persona.consider_annuity). MOMO_ANNUITY=0 switches it off,
MOMO_ANNUITY=all offers it to every eligible client.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
# MOMO_ANNUITY: "1" (default) offers it when the client asks (persona.consider_annuity); "all" offers it to every
# eligible client (benchmark runs); "0" switches it off
MODE = os.environ.get("MOMO_ANNUITY", "1")
ENABLED = MODE != "0"
SHARES = (0.10, 0.20, 0.30)  # shares of savings tested
TOP_PLANS = 3  # the annuity is tested on the best few plans of the first ranking (keeps the plan count small)
MAX_YEARS_TO_PURCHASE = 10
PURCHASE_AGES = (55, 85)
RATE_CLASS = "us_int_treasuries"


@lru_cache(maxsize=1)
def _quote() -> dict:
    d = json.loads((ROOT / "data" / "universe" / "annuities_insurance.json").read_text())
    g = next(p for p in d["products"] if p["id"] == "SPIA")["guarantee"]
    return {"age": int(g["age"]), "sex": g["sex"], "payout": float(g["payout_rate"]),
            "joint_payout": float(g["joint_65_65_payout_rate"])}


@lru_cache(maxsize=1)
def discount_rate() -> float:
    from cma import load_cma
    return float(load_cma()["asset_classes"][RATE_CLASS]["arithmetic"])


def annuity_factor(age: int, sex: str, spouse_age: Optional[int] = None, spouse_sex: Optional[str] = None,
                   rate: Optional[float] = None) -> float:
    """Present value of $1 a year for life (paid mid-year), last-survivor for a couple."""
    from mortality import survival
    r = discount_rate() if rate is None else rate
    n = 121 - min(age, spouse_age if spouse_age is not None else age)
    s = survival(sex, age, n)
    if spouse_age is not None:
        s2 = survival(spouse_sex or "unisex", spouse_age, n)
        s = 1.0 - (1.0 - s) * (1.0 - s2)  # at least one alive
    mid = 0.5 * (s[:-1] + s[1:])
    t = np.arange(n) + 0.5
    return float((mid / (1.0 + r) ** t).sum())


@lru_cache(maxsize=None)
def _load() -> float:
    q = _quote()
    return q["payout"] * annuity_factor(q["age"], q["sex"])


def payout_rate(age: int, sex: str, spouse_age: Optional[int] = None, spouse_sex: Optional[str] = None) -> float:
    """Yearly payment per $1 of premium for a purchase at these ages."""
    return _load() / annuity_factor(age, sex, spouse_age, spouse_sex)


def purchase_year(persona) -> int:
    return max(0, persona.retirement_age - persona.age)


def eligible(persona) -> bool:
    if not ENABLED or (MODE != "all" and not getattr(persona, "consider_annuity", False)):
        return False
    t = purchase_year(persona)
    age = persona.age + t
    has_trad = any(h.account in ("trad_401k", "trad_ira") and h.value > 0 for h in persona.current_portfolio)
    return has_trad and t <= MAX_YEARS_TO_PURCHASE and PURCHASE_AGES[0] <= age <= PURCHASE_AGES[1]


def payout_for(persona) -> float:
    t = purchase_year(persona)
    sp = persona.spouse
    if sp is not None:
        return payout_rate(persona.age + t, persona.sex, sp.age + t, sp.sex)
    return payout_rate(persona.age + t, persona.sex)
