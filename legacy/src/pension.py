"""Defined-benefit pension valuation (spec 4.5).

    PV single life  = 12 B * sum over months of v^t * t p_x      (monthly payments, UDD survival)
    PV joint & surv = 12 B * sum v^t [ t p_x + s (t p_y - t p_x t p_y) ]
    417(e) lump sum = same sum at the IRC 417(e) segment rates (years 0-5 / 5-20 / 20+) and the IRS
                      unisex 2026 table (Notice 2025-40); segment rates pinned from IRS Notice 2026-65
    implied rate i* : L = 12 B sum t p_x / (1 + i*)^t  (Brent) - the return the client must earn on the lump
                      sum to replicate the pension
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.optimize import brentq

import mortality

ROOT = Path(__file__).resolve().parent.parent
OFFICIAL = ROOT / "data" / "official" / "values.json"


def segment_rates() -> Dict[str, object]:
    v = json.loads(OFFICIAL.read_text())["irc_417e_segment_rates"]
    return {"rates": v["value"]["rates"], "month": v["value"]["month"], "source_id": v["source_id"]}


def _monthly_cashflow_pv(age: float, start_age: float, monthly_benefit: float, rate_fn, sex="unisex",
                         multiplier=1.0, cola: float = 0.0, spouse_age: Optional[float] = None,
                         survivor_share: float = 0.0, spouse_sex: str = "female", max_age: int = 121) -> float:
    pv = 0.0
    k0 = int(round((start_age - age) * 12))
    for k in range(max(k0, 0), int((max_age - age) * 12)):
        t = k / 12
        px = mortality.tpx(age, t, sex, multiplier)
        if spouse_age is not None and survivor_share > 0:
            py = mortality.tpx(spouse_age, t, spouse_sex)
            p = px + survivor_share * (py - px * py)
        else:
            p = px
        if p < 1e-7:
            break
        pv += monthly_benefit * (1 + cola) ** max(0.0, t - (start_age - age)) * p * (1 + rate_fn(t)) ** (-t)
    return float(pv)


def pv_pension(age: float, start_age: float, annual_benefit: float, rate: float, sex: str = "unisex",
               cola: float = 0.0, spouse_age: Optional[float] = None, survivor_share: float = 0.0,
               multiplier: float = 1.0) -> float:
    return _monthly_cashflow_pv(age, start_age, annual_benefit / 12, lambda t: rate, sex, multiplier, cola,
                                spouse_age, survivor_share)


def lump_sum_417e(age: float, start_age: float, annual_benefit: float, rates: Optional[Sequence[float]] = None) -> float:
    """Minimum lump sum under IRC 417(e): segment rates by time to payment, IRS unisex table."""
    r = rates or segment_rates()["rates"]
    seg = lambda t: r[0] if t < 5 else (r[1] if t < 20 else r[2])  # noqa: E731
    return _monthly_cashflow_pv(age, start_age, annual_benefit / 12, seg, "unisex")


def implied_rate(lump_sum: float, age: float, start_age: float, annual_benefit: float, sex: str = "unisex",
                 cola: float = 0.0, multiplier: float = 1.0) -> Optional[float]:
    f = lambda i: pv_pension(age, start_age, annual_benefit, i, sex, cola, multiplier=multiplier) - lump_sum  # noqa: E731
    try:
        return float(brentq(f, -0.05, 0.30, xtol=1e-8))
    except ValueError:
        return None


def lump_sum_vs_annuity(age: float, start_age: float, annual_benefit: float, offered_lump_sum: float,
                        safe_yield: float, sex: str = "unisex", cola: bool = False, inflation: float = 0.025,
                        multiplier: float = 1.0) -> Dict[str, object]:
    """Spec 4.5 decision inputs. Keep the annuity when i* exceeds what a safe portfolio can earn."""
    seg = segment_rates()
    g = inflation if cola else 0.0
    i_star = implied_rate(offered_lump_sum, age, start_age, annual_benefit, sex, g, multiplier)
    l417 = lump_sum_417e(age, start_age, annual_benefit, seg["rates"])
    pv_safe = pv_pension(age, start_age, annual_benefit, safe_yield, sex, g, multiplier=multiplier)
    keep = i_star is not None and i_star > safe_yield
    return {
        "offered_lump_sum": offered_lump_sum, "minimum_lump_sum_417e": l417,
        "offer_below_417e_minimum": offered_lump_sum + 1 < l417,
        "segment_rates": seg, "implied_rate": i_star, "safe_yield": safe_yield,
        "pv_annuity_at_safe_yield": pv_safe,
        "recommendation": "keep the annuity" if keep else "the lump sum is worth at least the annuity at a safe yield",
        "reason": (f"The lump sum must earn {i_star:.2%} a year to replicate the pension, above the "
                   f"{safe_yield:.2%} safe yield" if keep and i_star is not None else
                   f"Replicating the pension needs only {i_star:.2%} a year, at or below the {safe_yield:.2%} safe yield"
                   if i_star is not None else "implied rate not found"),
        "caveats": ["Taking the lump sum is irreversible and gives up the PBGC guarantee and lifetime income.",
                    "Health (mortality multiplier), no-COLA inflation erosion and bequest wishes change the answer.",
                    "Compare also with the price of the same income from a commercial SPIA."],
        "life_expectancy": mortality.life_expectancy(int(age), sex, multiplier),
    }
