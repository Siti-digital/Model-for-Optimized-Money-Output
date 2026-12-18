"""Health insurance between retirement and Medicare (65), bought on the ACA Marketplace (data/aca_2026.json).

Per person under 65 (each spouse, once the client has retired): the benchmark (second-lowest-cost silver) premium =
KFF's 2026 national average for a 40-year-old x the CMS default age curve ratio (age / 40), unless the client gives
their own quote (persona.aca_benchmark_annual, the household's benchmark premium per year).
Premium tax credit (IRC 36B, 2026 rules): credit = benchmark premium - applicable percentage x household income,
not below 0; income = MAGI (AGI + non-taxable Social Security); applicable percentage from the IRS 2026 table by
income as a multiple of the poverty line (linear within each band); NO credit above 400% of the poverty line (the
enhanced subsidies expired after 2025). The household pays premium - credit, in today's dollars. Below 133% the
2.10% rate is used (Medicaid eligibility is not modelled). A conservative simplification: the household is assumed to
buy the benchmark plan.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def rules():
    return json.loads((ROOT / "data" / "aca_2026.json").read_text())


def age_factor(age: int) -> float:
    f = {int(k): v for k, v in rules()["age_curve"]["factors"].items()}
    ks = sorted(f)
    a = min(max(age, ks[0]), 64)
    return float(np.interp(a, ks, [f[k] for k in ks]))


def benchmark_premium(age: int) -> float:
    """Annual benchmark premium for one person of this age (today's $)."""
    r = rules()
    return 12.0 * r["benchmark_premium"]["monthly_age_40"] * age_factor(age) / age_factor(40)


def poverty_line(people: int) -> float:
    p = rules()["poverty_line"]
    return p["first_person"] + p["each_additional"] * max(0, people - 1)


def applicable_percentage(fpl_multiple) -> np.ndarray:
    x = np.asarray(fpl_multiple, dtype=float)
    out = np.full_like(x, np.nan)
    for lo, hi, a, b in rules()["applicable_percentage"]["rows"]:
        m = (x >= lo) & ((x < hi) | ((hi == 4.0) & (x <= hi)))
        out = np.where(m, a + (b - a) * (x - lo) / (hi - lo), out)
    return out


def net_premium(benchmark, magi, people) -> np.ndarray:
    """Household premium after the credit (today's $; paths as arrays). people: household size per path."""
    benchmark = np.asarray(benchmark, dtype=float)
    fpl = poverty_line(1) + rules()["poverty_line"]["each_additional"] * (np.asarray(people) - 1)
    mult = np.asarray(magi, dtype=float) / fpl
    pct = applicable_percentage(mult)
    credit = np.where(mult <= rules()["applicable_percentage"]["max_fpl_multiple"],
                      np.maximum(0.0, benchmark - np.nan_to_num(pct) * np.asarray(magi, dtype=float)), 0.0)
    return np.maximum(0.0, benchmark - credit)
