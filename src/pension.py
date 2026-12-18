"""Defined-benefit pension forms for a married client.

Forms: "annuity" (single life on the client), "joint_50" / "joint_100" (joint-and-survivor: paid while the client
lives; the spouse keeps 50% / 100% after the client's death), "lump_sum" (rolled to the IRA at the start age).
For a married participant federal law (ERISA / IRC 417) makes a qualified joint-and-survivor annuity the default;
a single-life annuity or the lump sum needs the spouse's written consent.

When the plan's quote for a joint form is not given, it is derived by ACTUARIAL EQUIVALENCE with the single-life
benefit: the same expected present value at the start age, using the US life table (src/mortality.py) and the real
10-year TIPS yield (cola) or the nominal 10-year Treasury yield (no cola):
    B_joint = B_single * sum_t d^t S_c(t) / sum_t d^t [S_c(t) + x (1 - S_c(t)) S_s(t)]
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from mortality import survival

ROOT = Path(__file__).resolve().parent.parent
FORMS = ("annuity", "joint_50", "joint_100", "lump_sum")
SURVIVOR_SHARE = {"annuity": 0.0, "joint_50": 0.5, "joint_100": 1.0}


from functools import lru_cache


@lru_cache(maxsize=4)
def _rate(cola: bool) -> float:
    name = "fred_DFII10.csv" if cola else "fred_DGS10.csv"
    try:
        rows = [r for r in csv.reader((ROOT / "data" / "market" / name).open()) if len(r) == 2]
        for _, v in reversed(rows):
            try:
                return float(v) / 100.0
            except ValueError:
                continue
    except FileNotFoundError:
        pass
    return 0.02 if cola else 0.042


def joint_benefit(persona, x: float) -> float:
    """Annual joint-and-survivor benefit (survivor keeps share x), quoted or actuarially equivalent."""
    db = persona.db_pension
    quoted = db.joint_50_benefit if x == 0.5 else db.joint_100_benefit if x == 1.0 else None
    if quoted:
        return float(quoted)
    sp = persona.spouse
    if sp is None:
        return float(db.annual_benefit)
    years = 110 - db.start_age
    off = max(0, db.start_age - persona.age)
    sc = survival(persona.sex, persona.age, off + years)[off:off + years]
    ss = survival(sp.sex, sp.age, off + years)[off:off + years]
    sc, ss = sc / sc[0], ss / max(ss[0], 1e-12)  # conditional on both alive at the start age
    d = (1 + _rate(db.cola)) ** -np.arange(years)
    return float(db.annual_benefit * (d * sc).sum() / (d * (sc + x * (1 - sc) * ss)).sum())


def forms(persona) -> List[str]:
    """Pension forms open to this client (joint forms only with a spouse; lump sum only if offered and not started)."""
    db = persona.db_pension
    if not db:
        return []
    out = ["annuity"]
    if persona.spouse is not None:
        out += ["joint_50", "joint_100"]
    if db.lump_sum > 0 and db.start_age > persona.age:
        out.append("lump_sum")
    return out


def expected_value(persona, form: str) -> float:
    """Expected present value at the start age of the annuity forms (for choosing which annuity form to test)."""
    db = persona.db_pension
    if form == "lump_sum":
        return float(db.lump_sum)
    years = 110 - db.start_age
    off = max(0, db.start_age - persona.age)
    sc = survival(persona.sex, persona.age, off + years)[off:off + years]
    sc = sc / sc[0]
    d = (1 + _rate(db.cola)) ** -np.arange(years)
    if form == "annuity" or persona.spouse is None:
        return float(db.annual_benefit * (d * sc).sum())
    sp = persona.spouse
    ss = survival(sp.sex, sp.age, off + years)[off:off + years]
    ss = ss / max(ss[0], 1e-12)
    x = SURVIVOR_SHARE[form]
    return float(joint_benefit(persona, x) * (d * (sc + x * (1 - sc) * ss)).sum())


def options_for_grid(persona) -> Dict[str, Any]:
    """Which pension elections go into the plan grid: the annuity form with the highest expected value (ties go to
    the legal default, the 50% joint-and-survivor annuity for a married client) and the lump sum if offered."""
    fs = forms(persona)
    if not fs:
        return {"elections": ["annuity"], "scored": []}
    ann = [f for f in fs if f != "lump_sum"]
    scored = [{"form": f, "annual_benefit": (persona.db_pension.annual_benefit if f == "annuity"
                                             else joint_benefit(persona, SURVIVOR_SHARE[f])),
               "expected_pv": expected_value(persona, f)} for f in ann]
    default = "joint_50" if "joint_50" in ann else "annuity"
    best = max(scored, key=lambda r: (round(r["expected_pv"], 2), r["form"] == default))["form"]
    out = [best] + (["lump_sum"] if "lump_sum" in fs else [])
    return {"elections": out, "scored": scored, "legal_default": default}
