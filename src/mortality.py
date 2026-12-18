"""Mortality for the plan: by default the IRS 2026 static mortality table (Notice 2025-40,
data/official/irs_mortality_2026.json), the table pension plans must use to compute lump sums (IRC 417(e)) and a
retiree-population table, so the annuity-versus-lump-sum comparison and the longevity of an advised household are
on the same basis as the plan's own numbers. MOMO_MORTALITY=nchs_2022 switches to the US general-population table
(data/mortality_us_2022.json: NCHS United States Life Tables, 2022), which gives a 65-year-old man about 3 years
less (17.5 against 20.4).

qx(sex)[age] is the probability of dying between ages x and x+1 ("male", "female", or "unisex" = their average,
used when the client does not state a sex: the model never guesses one). Age 100 is the open interval.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
import os
TABLES = {"irs_2026": ROOT / "data" / "official" / "irs_mortality_2026.json",
          "nchs_2022": ROOT / "data" / "mortality_us_2022.json"}
TABLE_ID = os.environ.get("MOMO_MORTALITY", "irs_2026")
if TABLE_ID not in TABLES:
    raise ValueError(f"MOMO_MORTALITY must be one of {sorted(TABLES)}")
TABLE = TABLES[TABLE_ID]
SEXES = ("male", "female", "unisex")
DEATH_SEED = 20221  # fixed: every plan sees the same deaths (common random numbers, like the market shocks)


@lru_cache(maxsize=None)
def _table() -> Tuple[np.ndarray, np.ndarray, str]:
    d = json.loads(TABLE.read_text())
    if TABLE_ID == "irs_2026":  # {"q": {"age": [...], "male": [...], "female": [...]}} ages 0-120
        q = d["q"]
        src = f"{d['title']} (IRS, source {d['source_id']})"
        m, f_ = np.array(q["male"], dtype=float)[:101], np.array(q["female"], dtype=float)[:101]
        m[-1] = f_[-1] = 1.0  # age 100 is the open interval, as in the life-table convention used here
        return m, f_, src
    return np.array(d["qx"]["male"], dtype=float), np.array(d["qx"]["female"], dtype=float), d["source"]


def qx(sex: str = "unisex") -> np.ndarray:
    m, f, _ = _table()
    if sex not in SEXES:
        raise ValueError(f"sex must be one of {SEXES}, got {sex!r}")
    return m if sex == "male" else f if sex == "female" else (m + f) / 2


def source() -> str:
    return _table()[2]


def survival(sex: str, age: int, years: int) -> np.ndarray:
    """S[t] = probability of being alive at the START of year t (age + t), given alive at `age` now (S[0] = 1)."""
    q = qx(sex)
    s = np.ones(years + 1)
    for t in range(years):
        a = min(age + t, len(q) - 1)
        s[t + 1] = s[t] * (1 - q[a])
    return s


def life_expectancy(sex: str, age: int) -> float:
    """Expected further years of life (curtate + 1/2)."""
    s = survival(sex, age, 120 - age)
    return float(s[1:].sum() + 0.5)


def death_years(sex: str, age: int, n: int, rng: np.random.Generator) -> np.ndarray:
    """For n paths, the year index t (0 = this year) in which the person dies; deaths at or beyond age 100 are
    reported in the year they turn 100."""
    q = qx(sex)
    years = max(1, len(q) - age)
    u = rng.random((n, years))
    qa = np.array([q[min(age + t, len(q) - 1)] for t in range(years)])
    dead = u < qa[None, :]
    dead[:, -1] = True
    return dead.argmax(axis=1)
