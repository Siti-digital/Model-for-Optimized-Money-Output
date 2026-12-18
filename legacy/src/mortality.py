"""Mortality and annuity factors (spec 4.4). Base table: IRS 2026 static mortality tables (Notice 2025-40
appendix, pinned in data/official/), male / female / unisex q_x for ages 0-120.

    tpx(x, t)            survival probability  t p_x = prod_{k<t} (1 - q_{x+k}) (fractional t: UDD)
    annuity_due(x, i)    a-double-dot_x = sum_t v^t t p_x  (annual), monthly: a^(12) ~ a - 11/24
    deferred_annuity     n| a_x = v^n n p_x a_{x+n}
    gompertz_fit         mu(x) = (1/b) exp((x - m)/b); t p_x = exp(e^((x-m)/b) (1 - e^(t/b)))
    sample_lifetimes     stochastic age at death per simulated path
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "data" / "official" / "irs_mortality_2026.json"
SEXES = ("male", "female", "unisex")


@lru_cache(maxsize=None)
def _table() -> Dict[str, np.ndarray]:
    d = json.loads(TABLE.read_text())["q"]
    ages = np.array(d["age"])
    if not (ages == np.arange(len(ages))).all():
        raise ValueError("mortality table must list consecutive ages from 0")
    return {s: np.array(d[s], float) for s in SEXES}


def q(age: int, sex: str = "unisex", multiplier: float = 1.0) -> float:
    t = _table()[sex]
    return float(min(1.0, t[min(int(age), len(t) - 1)] * multiplier))


def survival_curve(x: int, sex: str = "unisex", multiplier: float = 1.0) -> np.ndarray:
    """[0p_x, 1p_x, ..., ] up to age 121 (last value 0)."""
    t = _table()[sex]
    qs = np.minimum(1.0, t[min(int(x), len(t) - 1):] * multiplier)
    qs[-1] = 1.0
    return np.concatenate([[1.0], np.cumprod(1 - qs)])


def tpx(x: float, t: float, sex: str = "unisex", multiplier: float = 1.0) -> float:
    s = survival_curve(int(x), sex, multiplier)
    k = int(np.floor(t))
    if k + 1 >= len(s):
        return 0.0
    f = t - k
    return float(s[k] * (1 - f * (1 - s[k + 1] / s[k]))) if s[k] > 0 else 0.0  # UDD between ages


def life_expectancy(x: int, sex: str = "unisex", multiplier: float = 1.0) -> float:
    """Curtate expectation + 1/2 (complete, UDD)."""
    return float(survival_curve(x, sex, multiplier)[1:].sum() + 0.5)


def annuity_due(x: int, i: float, sex: str = "unisex", cola: float = 0.0, multiplier: float = 1.0,
                monthly: bool = False) -> float:
    """a-double-dot_x at rate i; with COLA g use v = (1 + g) / (1 + i). monthly=True applies the -11/24 rule."""
    s = survival_curve(x, sex, multiplier)[:-1]
    v = (1 + cola) / (1 + i)
    a = float(np.sum(v ** np.arange(len(s)) * s))
    return a - 11 / 24 if monthly else a


def deferred_annuity(x: int, n: int, i: float, sex: str = "unisex", cola: float = 0.0, multiplier: float = 1.0,
                     monthly: bool = False) -> float:
    return float((1 / (1 + i)) ** n * tpx(x, n, sex, multiplier) *
                 annuity_due(x + n, i, sex, cola, multiplier, monthly) * (1 + cola) ** n)


def gompertz_fit(sex: str = "unisex", ages: Tuple[int, int] = (50, 100)) -> Dict[str, float]:
    """Least squares on ln mu_x = (x - m)/b - ln b, with mu_x ~ -ln(1 - q_x)."""
    t = _table()[sex]
    x = np.arange(*ages)
    mu = -np.log(1 - t[x])
    slope, icpt = np.polyfit(x, np.log(mu), 1)
    b = 1 / slope
    m = -b * (icpt + np.log(b))  # from ln mu = x/b + icpt, icpt = -m/b - ln b
    return {"m": float(m), "b": float(b), "ages": list(ages)}


def gompertz_tpx(x: float, t: float, m: float, b: float) -> float:
    return float(np.exp(np.exp((x - m) / b) * (1 - np.exp(t / b))))


def sample_lifetimes(x: int, n: int, rng: np.random.Generator, sex: str = "unisex", multiplier: float = 1.0) -> np.ndarray:
    """Age at death for n simulated lives currently aged x (curtate + uniform fraction)."""
    s = survival_curve(x, sex, multiplier)
    deaths = s[:-1] - s[1:]
    deaths = deaths / deaths.sum()
    k = rng.choice(len(deaths), size=n, p=deaths)
    return x + k + rng.random(n)


def joint_survival(x: int, y: int, t: int, sex_x: str = "male", sex_y: str = "female") -> Tuple[float, float, float]:
    """(t p_x, t p_y, t p_xy) assuming independent lives."""
    px, py = tpx(x, t, sex_x), tpx(y, t, sex_y)
    return px, py, px * py


def prob_ruin_before_death(first_unmet_year: np.ndarray, age: int, rng: np.random.Generator,
                           sex: str = "unisex", multiplier: float = 1.0) -> float:
    """Share of paths where money runs out while the client is still alive (stochastic lifespan)."""
    life = sample_lifetimes(age, len(first_unmet_year), rng, sex, multiplier)
    ruined = first_unmet_year >= 0
    return float(np.mean(ruined & (age + first_unmet_year < life)))
