"""Social Security for a single person or a married couple: own, spousal and survivor benefits, and the claiming
optimiser that chooses which claiming ages go into the plan grid.

Rules (SSA, full retirement age 67 for people born in 1960 or later; amounts in today's dollars):
  Own benefit      PIA x own_factor(claim age): 70% at 62 ... 100% at 67 ... 124% at 70 (delayed credits 8%/yr).
  Spousal benefit  while both are alive, from the later of the two claims: a top-up of
                   max(0, 50% x the other's PIA - own PIA) x spousal_factor(own claim age)
                   (65% at 62 ... 100% at 67; no delayed credits).
  Survivor benefit after the first death the survivor receives the larger of their own benefit and the survivor
                   benefit: the deceased's benefit as paid (or, if they had not claimed, their PIA with any delayed
                   credits earned by the age of death), at least 82.5% of the deceased's PIA if they claimed early,
                   reduced if the survivor takes it before 67 (71.5% at 60, linear to 100% at 67; none before 60).
Claiming optimiser (as in Open Social Security): for every pair of claiming ages 62-70 still open, the expected
present value of the household's lifetime benefits, weighting each year by the probability of each survival state
(both alive / only one alive) from the US life table, discounted at the real 10-year TIPS yield. The best pairs
(plus the client's own choice) go into the plan grid, where the Monte Carlo and the evaluator decide together with
the investment, pension, conversion and withdrawal choices.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from mortality import survival
from tax import SS_CLAIM_FACTOR

ROOT = Path(__file__).resolve().parent.parent
FRA = 67
SPOUSAL_FACTOR = {62: 0.65, 63: 0.70, 64: 0.75, 65: 0.8333, 66: 0.9167, 67: 1.0, 68: 1.0, 69: 1.0, 70: 1.0}
WIDOW_FLOOR = 0.825
CLAIM_AGES = tuple(range(62, 71))
DEFAULT_REAL_RATE = 0.02


def own_factor(claim_age: int) -> float:
    return SS_CLAIM_FACTOR[min(70, max(62, int(claim_age)))]


def spousal_factor(claim_age: int) -> float:
    return SPOUSAL_FACTOR[min(70, max(62, int(claim_age)))]


def survivor_factor(age) -> np.ndarray:
    a = np.asarray(age, dtype=float)
    return np.where(a < 60, 0.0, np.where(a >= FRA, 1.0, 0.715 + (1.0 - 0.715) * (a - 60) / (FRA - 60)))


def real_rate() -> Tuple[float, str]:
    """Latest 10-year TIPS yield saved locally (FRED DFII10), as the real discount rate."""
    f = ROOT / "data" / "market" / "fred_DFII10.csv"
    try:
        rows = [r for r in csv.reader(f.open()) if len(r) == 2]
        for d, v in reversed(rows):
            try:
                return float(v) / 100.0, f"10-year TIPS yield {float(v):.2f}% on {d} (FRED DFII10)"
            except ValueError:
                continue
    except FileNotFoundError:
        pass
    return DEFAULT_REAL_RATE, "default 2% real rate (TIPS yield file not found)"


_OWN = np.array([SS_CLAIM_FACTOR[min(70, max(62, a))] for a in range(0, 121)])  # own_factor by age, vectorised


def deceased_benefit(pia: float, claim_age: int, death_age) -> np.ndarray:
    """What the deceased's record pays the survivor (before the survivor's own age reduction)."""
    death_age = np.asarray(death_age)
    as_paid = pia * own_factor(claim_age)
    if claim_age < FRA:
        as_paid = max(as_paid, WIDOW_FLOOR * pia)
    # died before claiming: the PIA with the delayed credits earned by the age of death (no reduction below 67)
    da = np.clip(death_age.astype(int), FRA, 70)
    unclaimed = pia * _OWN[da]
    return np.where(death_age >= claim_age, as_paid, unclaimed)


def household_benefit(age_p, age_s, alive_p, alive_s, pia_p: float, pia_s: float, claim_p: int, claim_s: int,
                      death_age_p=None, death_age_s=None) -> np.ndarray:
    """Annual household benefit (today's $) for arrays of paths in one year. age_s / pia_s may be None (single)."""
    age_p = np.asarray(age_p, dtype=float)
    alive_p = np.asarray(alive_p, dtype=bool)
    own_p = np.where(age_p >= claim_p, pia_p * own_factor(claim_p), 0.0)
    if age_s is None:
        return np.where(alive_p, own_p, 0.0)
    age_s = np.asarray(age_s, dtype=float)
    alive_s = np.asarray(alive_s, dtype=bool)
    own_s = np.where(age_s >= claim_s, pia_s * own_factor(claim_s), 0.0)
    both_claimed = (age_p >= claim_p) & (age_s >= claim_s)
    top_p = np.where(both_claimed, max(0.0, 0.5 * pia_s - pia_p) * spousal_factor(claim_p), 0.0)
    top_s = np.where(both_claimed, max(0.0, 0.5 * pia_p - pia_s) * spousal_factor(claim_s), 0.0)
    both = alive_p & alive_s
    out = np.where(both, own_p + top_p + own_s + top_s, 0.0)
    # survivor states
    if death_age_s is None:
        death_age_s = age_s
    if death_age_p is None:
        death_age_p = age_p
    surv_p = deceased_benefit(pia_s, claim_s, death_age_s) * survivor_factor(age_p)
    surv_s = deceased_benefit(pia_p, claim_p, death_age_p) * survivor_factor(age_s)
    out = np.where(alive_p & ~alive_s, np.maximum(own_p, surv_p), out)
    out = np.where(alive_s & ~alive_p, np.maximum(own_s, surv_s), out)
    return out


def expected_pv(age_p: int, sex_p: str, pia_p: float, claim_p: int, spouse: Optional[Any], claim_s: Optional[int],
                rate: float, horizon_age: int = 100) -> float:
    """Expected present value (today's $) of the household's lifetime benefits for one pair of claiming ages."""
    years = horizon_age - age_p + 1
    sp = survival(sex_p, age_p, years)
    disc = (1 + rate) ** -np.arange(years)
    ages_p = age_p + np.arange(years)
    if spouse is None:
        ben = household_benefit(ages_p, None, np.ones(years, bool), None, pia_p, 0.0, claim_p, 0)
        return float((sp[:years] * ben * disc).sum())
    age_s = int(spouse.age)
    ss = survival(spouse.sex, age_s, years)
    ages_s = age_s + np.arange(years)
    pia_s = float(spouse.social_security_fra_benefit)
    t = np.ones(years, bool)
    f = np.zeros(years, bool)
    both = household_benefit(ages_p, ages_s, t, t, pia_p, pia_s, claim_p, claim_s)
    # one alive: approximate the deceased's age at death by their current age that year (the benefit owed depends
    # only on whether they had claimed by then)
    only_p = household_benefit(ages_p, ages_s, t, f, pia_p, pia_s, claim_p, claim_s, death_age_s=ages_s)
    only_s = household_benefit(ages_p, ages_s, f, t, pia_p, pia_s, claim_p, claim_s, death_age_p=ages_p)
    a, b = sp[:years], ss[:years]
    return float(((a * b * both + a * (1 - b) * only_p + (1 - a) * b * only_s) * disc).sum())


COUPLE_STRATEGIES = ("optimise", "same_age", "higher_earner_delays")


def claiming_options(persona, n_best: int = 1) -> Dict[str, Any]:
    """Score every open pair of claiming ages; return the best n_best plus the client's own choice."""
    rate, rate_src = real_rate()
    sp = getattr(persona, "spouse", None)
    pia_p = float(persona.social_security_fra_benefit)
    open_p = [a for a in CLAIM_AGES if a >= persona.age] if persona.age <= persona.ss_claim_age else [persona.ss_claim_age]
    if persona.ss_claim_age not in open_p:
        open_p.append(persona.ss_claim_age)
    if sp is not None and float(sp.social_security_fra_benefit) > 0:
        open_s = [a for a in CLAIM_AGES if a >= sp.age] if sp.age <= sp.ss_claim_age else [sp.ss_claim_age]
        if sp.ss_claim_age not in open_s:
            open_s.append(sp.ss_claim_age)
    else:
        open_s = [None]
    scored = []
    for cp in sorted(set(open_p)):
        for cs in sorted(set(x for x in open_s if x is not None)) or [None]:
            v = expected_pv(persona.age, getattr(persona, "sex", "unisex"), pia_p, cp,
                            sp if cs is not None else None, cs, rate)
            scored.append({"claim_age": cp, "spouse_claim_age": cs, "expected_pv": v})
    scored.sort(key=lambda r: -r["expected_pv"])
    own = (persona.ss_claim_age, sp.ss_claim_age if (sp is not None and open_s != [None]) else None)
    # The couple's claiming rule, the advisor's choice (persona.ss_couple_strategy): "optimise" (default, the best
    # pair), "same_age" (both claim at the same age), "higher_earner_delays" (the higher earner claims no earlier
    # than the spouse). If no open pair satisfies the rule (one spouse already claimed), the best pair is used.
    rule = getattr(persona, "ss_couple_strategy", "optimise") or "optimise"
    if rule not in COUPLE_STRATEGIES:
        raise ValueError(f"ss_couple_strategy must be one of {COUPLE_STRATEGIES}")
    pool = scored
    if rule != "optimise" and sp is not None and open_s != [None]:
        hi_p = pia_p >= float(sp.social_security_fra_benefit)
        ok = (lambda r: r["claim_age"] == r["spouse_claim_age"]) if rule == "same_age" else \
            (lambda r: (r["claim_age"] >= r["spouse_claim_age"]) if hi_p else (r["spouse_claim_age"] >= r["claim_age"]))
        pool = [r for r in scored if ok(r)] or scored
    pick, seen = [], set()
    for r in pool:
        k = (r["claim_age"], r["spouse_claim_age"])
        if len(pick) < n_best and k not in seen:
            pick.append(k)
            seen.add(k)
    if own not in seen:
        pick.append(own)
    best = scored[0]["expected_pv"] if scored else 0.0
    for r in scored:
        r["vs_best"] = r["expected_pv"] - best
    return {"pairs": pick, "scored": scored, "rate": rate, "rate_source": rate_src, "own": own, "couple_rule": rule}
