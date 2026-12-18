"""Social Security (spec 4.6).

    AIME = sum of top 35 indexed annual earnings / 420
    PIA  = 0.90 min(AIME, b1) + 0.32 [min(AIME, b2) - b1]+ + 0.15 [AIME - b2]+     (2026: b1 1,286, b2 7,749)
    Claiming (FRA 67): -5/9 % a month for the first 36 months early, -5/12 % beyond; +2/3 % a month delayed to 70
    Best claim age = argmax_{62..70} sum_t benefit_t * t p_x * v^t  (real terms: COLA keeps benefits real,
                     discounted at the real TIPS yield), with optional spousal (up to 50% of the worker's PIA)
                     and survivor benefits.

Bend points, taxable maximum and COLA come from data/official/values.json. SSA blocks automated retrieval,
so those three values are taken from the maths spec and flagged verified=false there.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional, Sequence

import numpy as np

import mortality

ROOT = Path(__file__).resolve().parent.parent
OFFICIAL = ROOT / "data" / "official" / "values.json"
FRA = 67


def params() -> Dict[str, object]:
    v = json.loads(OFFICIAL.read_text())
    return {"bend_points": (v["ssa_bend_points_2026"]["value"]["first"], v["ssa_bend_points_2026"]["value"]["second"]),
            "taxable_max": v["ssa_taxable_max_2026"]["value"], "cola": v["ssa_cola_2026"]["value"],
            "verified": all(v[k]["verified"] for k in ("ssa_bend_points_2026", "ssa_taxable_max_2026", "ssa_cola_2026"))}


def aime(indexed_earnings: Sequence[float], taxable_max: Optional[float] = None) -> float:
    cap = taxable_max or params()["taxable_max"]
    top = sorted((min(e, cap) for e in indexed_earnings), reverse=True)[:35]
    return float(sum(top) / 420)


def pia(aime_monthly: float, bend_points: Optional[Sequence[float]] = None) -> float:
    b1, b2 = bend_points or params()["bend_points"]
    a = aime_monthly
    return float(0.90 * min(a, b1) + 0.32 * max(0.0, min(a, b2) - b1) + 0.15 * max(0.0, a - b2))


def claim_factor(claim_age: float, fra: float = FRA) -> float:
    months = round((claim_age - fra) * 12)
    if months >= 0:
        return 1 + min(months, (70 - fra) * 12) * (2 / 3) / 100
    early = -months
    return 1 - (min(early, 36) * 5 / 9 + max(0, early - 36) * 5 / 12) / 100


def spousal_factor(claim_age: float, fra: float = FRA) -> float:
    """Spousal benefit as a share of the worker's PIA (50% at FRA, 25/36 % and 5/12 % a month early, no delay credit)."""
    early = max(0, round((fra - claim_age) * 12))
    return 0.5 * (1 - (min(early, 36) * 25 / 36 + max(0, early - 36) * 5 / 12) / 100)


def pv_benefits(age: int, claim_age: int, fra_benefit: float, real_rate: float, sex: str = "unisex",
                multiplier: float = 1.0, spouse: Optional[dict] = None) -> float:
    """Expected PV (real) of lifetime benefits claimed at `claim_age`; optional spouse dict:
    {age, sex, fra_benefit (own), claim_age} adds spousal top-up and survivor benefit."""
    own = fra_benefit * claim_factor(claim_age)
    pv = 0.0
    for t in range(0, 121 - age):
        a = age + t
        px = mortality.tpx(age, t, sex, multiplier)
        v = (1 + real_rate) ** (-t)
        if spouse is None:
            if a >= claim_age:
                pv += own * px * v
            continue
        py = mortality.tpx(spouse["age"], t, spouse.get("sex", "unisex"))
        sp_claim = spouse.get("claim_age", FRA)
        sp_own = spouse.get("fra_benefit", 0.0) * claim_factor(sp_claim)
        sp_top = max(0.0, fra_benefit * spousal_factor(sp_claim) - sp_own) if a >= claim_age else 0.0
        both = px * py
        if a >= claim_age:
            pv += own * px * v  # worker's own benefit while alive
        if spouse["age"] + t >= sp_claim:
            pv += (sp_own + sp_top) * both * v  # spouse while both alive
            survivor = max(sp_own, own if a >= claim_age else fra_benefit * claim_factor(max(a, 62)))
            pv += survivor * py * (1 - px) * v  # spouse after the worker dies
    return float(pv)


def best_claim_age(age: int, fra_benefit: float, real_rate: float, sex: str = "unisex", multiplier: float = 1.0,
                   spouse: Optional[dict] = None, ages: Sequence[int] = range(62, 71)) -> Dict[str, object]:
    grid = {a: pv_benefits(age, a, fra_benefit, real_rate, sex, multiplier, spouse) for a in ages if a >= age}
    best = max(grid, key=grid.get) if grid else None
    return {"best_claim_age": best, "pv_by_claim_age": grid, "real_rate": real_rate, "params": params()}
