"""US federal retirement tax rules, tax year 2026.

Source: finance research team, "US Pension Funds - Advisor Playbook" (Nov 2026), which cites
IRS Rev. Proc. 2025-32, IRS Notice 2025-67, Tax Foundation and SECURE / SECURE 2.0.

The engine simulates in real (today's) dollars. Brackets, deductions and contribution limits are
inflation-indexed, so they stay constant in real terms. Social Security and NIIT thresholds are
NOT indexed (playbook), so in real terms they shrink every year: callers pass `defl`
(= (1 + inflation) ** years_from_now) and those thresholds are divided by it.

All functions accept numpy arrays (one value per simulated path).
"""
from __future__ import annotations

import numpy as np

BASE_YEAR = 2026
STATUSES = ("single", "married_joint")

# Ordinary income brackets: (upper bound of taxable income, rate)
BRACKETS = {
    "single": [(12_400, 0.10), (50_400, 0.12), (105_700, 0.22), (201_775, 0.24),
               (256_225, 0.32), (640_600, 0.35), (np.inf, 0.37)],
    "married_joint": [(24_800, 0.10), (100_800, 0.12), (211_400, 0.22), (403_550, 0.24),
                      (512_450, 0.32), (768_700, 0.35), (np.inf, 0.37)],
}
STD_DEDUCTION = {"single": 16_100, "married_joint": 32_200}
AGE65_EXTRA = {"single": 2_050, "married_joint": 2 * 1_650}  # assumes both spouses are the client's age
# OBBBA senior bonus deduction: tax years 2025-2028 only, phases out at 6% of MAGI above the threshold.
SENIOR_BONUS = {"single": 6_000, "married_joint": 12_000}
SENIOR_BONUS_PHASEOUT = {"single": 75_000, "married_joint": 150_000}
SENIOR_BONUS_LAST_YEAR = 2028
# Long-term capital gains: 0% up to first threshold, 15% up to second, 20% above (total taxable income).
LTCG_THRESHOLDS = {"single": (49_450, 545_500), "married_joint": (98_900, 613_700)}
NIIT_RATE = 0.038
NIIT_THRESHOLD = {"single": 200_000, "married_joint": 250_000}  # not indexed
SS_THRESHOLDS = {"single": (25_000, 34_000), "married_joint": (32_000, 44_000)}  # not indexed

EARLY_WITHDRAWAL_PENALTY = 0.10  # IRC 72(t), before 59 1/2
COLLECTIBLE_MAX_RATE = 0.28
SEC1256_LONG_SHARE = 0.60  # futures: 60% long-term / 40% short-term

# Contribution limits 2026
DEFERRAL_LIMIT = 24_500
CATCHUP_50 = 8_000
CATCHUP_60_63 = 11_250
TOTAL_DC_LIMIT = 72_000  # 415(c)
ROTH_CATCHUP_WAGE_THRESHOLD = 150_000  # catch-ups must be Roth above this prior-year FICA wage
IRA_LIMIT = 7_500
IRA_CATCHUP_50 = 1_100

# IRS Uniform Lifetime Table (2022+). Playbook quotes 26.5 at 73 and 24.6 at 75.
UNIFORM_LIFETIME = {
    72: 27.4, 73: 26.5, 74: 25.5, 75: 24.6, 76: 23.7, 77: 22.9, 78: 22.0, 79: 21.1, 80: 20.2,
    81: 19.4, 82: 18.5, 83: 17.7, 84: 16.8, 85: 16.0, 86: 15.2, 87: 14.4, 88: 13.7, 89: 12.9,
    90: 12.1, 91: 11.4, 92: 10.8, 93: 10.1, 94: 9.5, 95: 8.9, 96: 8.4, 97: 7.8, 98: 7.3, 99: 6.8,
    100: 6.4, 101: 6.0, 102: 5.6, 103: 5.2, 104: 4.9, 105: 4.6,
}

# Social Security benefit as a share of the full-retirement-age (67) benefit, by claiming age.
# Playbook: ~30% permanent cut at 62; +8% a year of delay after FRA, stopping at 70.
SS_CLAIM_FACTOR = {62: 0.70, 63: 0.75, 64: 0.80, 65: 0.8667, 66: 0.9333, 67: 1.00, 68: 1.08, 69: 1.16, 70: 1.24}

# Playbook "age-wise investment approach": typical equity share by life stage (target-date practice).
EQUITY_GUIDELINE = [  # (min age, max age, low, high)
    (0, 29, 0.85, 0.95), (30, 39, 0.85, 0.90), (40, 49, 0.75, 0.85), (50, 59, 0.60, 0.75),
    (60, 64, 0.45, 0.60), (65, 72, 0.40, 0.55), (73, 200, 0.30, 0.50),
]
# Commodities playbook "age-wise allocation": commodities as % of portfolio by life stage.
COMMODITY_GUIDELINE = [
    (0, 29, 0.03, 0.10), (30, 49, 0.05, 0.10), (50, 59, 0.05, 0.08), (60, 70, 0.03, 0.07), (71, 200, 0.02, 0.05),
]


def guideline(table, age: int):
    for lo, hi, a, b in table:
        if lo <= age <= hi:
            return a, b
    return table[-1][2], table[-1][3]


def rmd_start_age(current_age: int) -> int:
    """SECURE 2.0: 73 for those born 1951-1959, 75 for 1960 or later."""
    birth_year = BASE_YEAR - current_age
    return 75 if birth_year >= 1960 else 73


def rmd_factor(age: int) -> float:
    return UNIFORM_LIFETIME.get(age, UNIFORM_LIFETIME[105] if age > 105 else UNIFORM_LIFETIME[72])


def ss_factor(claim_age: int) -> float:
    return SS_CLAIM_FACTOR[min(70, max(62, int(claim_age)))]


def deferral_limit(age: int) -> float:
    """Employee 401(k) deferral limit including catch-up for this age."""
    if 60 <= age <= 63:
        return DEFERRAL_LIMIT + CATCHUP_60_63
    if age >= 50:
        return DEFERRAL_LIMIT + CATCHUP_50
    return DEFERRAL_LIMIT


def ordinary_tax(taxable, status: str):
    taxable = np.maximum(np.asarray(taxable, dtype=float), 0.0)
    tax = np.zeros_like(taxable)
    lower = 0.0
    for upper, rate in BRACKETS[status]:
        tax += np.clip(taxable - lower, 0.0, upper - lower) * rate
        lower = upper
    return tax


def marginal_rate(taxable: float, status: str) -> float:
    for upper, rate in BRACKETS[status]:
        if taxable < upper:
            return rate
    return BRACKETS[status][-1][1]


def bracket_top(rate: float, status: str) -> float:
    """Top of the taxable-income bracket with this rate (the 'fill up to' level for Roth conversions)."""
    for upper, r in BRACKETS[status]:
        if abs(r - rate) < 1e-9:
            return float(upper)
    raise ValueError(f"No {rate:.0%} bracket")


def ltcg_rate(taxable_income: float, status: str) -> float:
    t0, t15 = LTCG_THRESHOLDS[status]
    return 0.0 if taxable_income <= t0 else 0.15 if taxable_income <= t15 else 0.20


def deduction(age: int, status: str, year: int, magi, defl: float = 1.0):
    d = STD_DEDUCTION[status] + (AGE65_EXTRA[status] if age >= 65 else 0)
    if age >= 65 and year <= SENIOR_BONUS_LAST_YEAR:
        start = SENIOR_BONUS_PHASEOUT[status] / defl
        return d + np.maximum(0.0, SENIOR_BONUS[status] - 0.06 * np.maximum(0.0, magi - start))
    return d + np.zeros_like(np.asarray(magi, dtype=float))


def taxable_social_security(ss, other_income, status: str, defl: float = 1.0):
    """Taxable part of Social Security from provisional income (= other income + 50% of benefits)."""
    ss = np.asarray(ss, dtype=float)
    b1, b2 = (t / defl for t in SS_THRESHOLDS[status])
    prov = other_income + 0.5 * ss
    tier1 = np.minimum(0.5 * ss, 0.5 * np.maximum(0.0, prov - b1))
    tier2 = np.minimum(0.85 * ss, 0.85 * np.maximum(0.0, prov - b2) + np.minimum(0.5 * ss, 0.5 * (b2 - b1)))
    return np.where(prov <= b1, 0.0, np.where(prov <= b2, tier1, tier2))


def federal_tax(ordinary, ltcg, nii, age: int, status: str, year: int, defl: float = 1.0):
    """Federal income tax: ordinary brackets, LTCG stacked on top at 0/15/20%, plus 3.8% NIIT.

    ordinary: ordinary income incl. taxable Social Security; ltcg: long-term gains + qualified dividends;
    nii: net investment income for NIIT (retirement-plan distributions excluded, per playbook).
    """
    ordinary = np.asarray(ordinary, dtype=float)
    ltcg = np.maximum(np.asarray(ltcg, dtype=float), 0.0)
    magi = ordinary + ltcg
    ded = deduction(age, status, year, magi, defl)
    ord_taxable = np.maximum(0.0, ordinary - ded)
    lt_taxable = np.maximum(0.0, ltcg - np.maximum(0.0, ded - ordinary))
    tax = ordinary_tax(ord_taxable, status)

    t0, t15 = LTCG_THRESHOLDS[status]
    lt0 = np.minimum(lt_taxable, np.maximum(0.0, t0 - ord_taxable))
    lt15 = np.minimum(lt_taxable - lt0, np.maximum(0.0, t15 - np.maximum(ord_taxable, t0)))
    lt20 = lt_taxable - lt0 - lt15
    tax = tax + 0.15 * lt15 + 0.20 * lt20

    niit_base = np.minimum(np.maximum(np.asarray(nii, dtype=float), 0.0),
                           np.maximum(0.0, magi - NIIT_THRESHOLD[status] / defl))
    return tax + NIIT_RATE * niit_base


def rules_summary(status: str) -> dict:
    """The rule values the engine applies, for display."""
    return {
        "tax_year": BASE_YEAR,
        "filing_status": status,
        "brackets": [{"up_to": None if np.isinf(u) else u, "rate": r} for u, r in BRACKETS[status]],
        "standard_deduction": STD_DEDUCTION[status],
        "age65_extra_deduction": AGE65_EXTRA[status],
        "senior_bonus_deduction": SENIOR_BONUS[status],
        "senior_bonus_years": f"2025-{SENIOR_BONUS_LAST_YEAR}",
        "ltcg_thresholds": LTCG_THRESHOLDS[status],
        "niit_threshold": NIIT_THRESHOLD[status],
        "ss_thresholds": SS_THRESHOLDS[status],
        "early_withdrawal_penalty": EARLY_WITHDRAWAL_PENALTY,
        "deferral_limit": DEFERRAL_LIMIT,
        "catchup_50": CATCHUP_50,
        "catchup_60_63": CATCHUP_60_63,
        "total_dc_limit": TOTAL_DC_LIMIT,
        "ira_limit": IRA_LIMIT,
        "rmd_factor_73": UNIFORM_LIFETIME[73],
        "rmd_factor_75": UNIFORM_LIFETIME[75],
    }
