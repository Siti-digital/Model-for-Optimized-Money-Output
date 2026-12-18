"""Decumulation rules (spec 4.7) and Medicare IRMAA (spec 4.2). Opt-in via persona options:

    options.withdrawal_rule   "fixed" (default: persona.annual_spending_real every year; also "constant_real")
                              "four_percent"        W_t = 4% x B_retirement, constant real
                              "guardrails"          Guyton-Klinger: start at the persona's spending; cut 10% if
                                                    W/B > 1.2 x initial rate, raise 10% if < 0.8 x initial rate
                              "variable_percentage" W_t = B_t r / (1 - (1 + r)^-n_t), n_t = years to horizon
                              "rmd_based"           W_t = B_t / DP(age) (Uniform Lifetime; IRS life expectancy < 72)
    options.vpw_real_rate     real rate for variable_percentage (default 3%, assumption)
    options.model_irmaa       true: add the CMS 2026 Part B IRMAA surcharge from 65, based on MAGI two years earlier

W is the portfolio withdrawal; spending = W + guaranteed income (Social Security, pension), grossed up for tax
by the engine. All amounts are real (CMS IRMAA thresholds are inflation-indexed, so constant in real terms).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RULES = ("fixed", "constant_real", "four_percent", "guardrails", "variable_percentage", "rmd_based")


class WithdrawalRule:
    def __init__(self, persona, n_paths: int):
        opts = getattr(persona, "options", {}) or {}
        self.rule = opts.get("withdrawal_rule", "fixed") or "fixed"
        if self.rule not in RULES:
            raise ValueError(f"withdrawal_rule must be one of {RULES}")
        self.persona = persona
        self.r = float(opts.get("vpw_real_rate", 0.03))
        self.w = None  # current withdrawal per path
        self.rate0 = None
        self.n = n_paths

    @property
    def active(self) -> bool:
        return self.rule not in ("fixed", "constant_real")

    def withdrawal(self, age: int, balance: np.ndarray, guaranteed: np.ndarray) -> np.ndarray:
        p = self.persona
        b = np.maximum(balance, 0.0)
        if self.rule == "four_percent":
            if self.w is None:
                self.w = 0.04 * b
            return self.w
        if self.rule == "guardrails":
            if self.w is None:
                self.w = np.maximum(p.annual_spending_real - guaranteed, 0.0) + np.zeros(self.n)
                self.rate0 = np.where(b > 0, self.w / np.maximum(b, 1.0), 0.0)
                return self.w
            rate = np.where(b > 0, self.w / np.maximum(b, 1.0), np.inf)
            self.w = np.where(rate > 1.2 * self.rate0, self.w * 0.9,
                              np.where(rate < 0.8 * self.rate0, self.w * 1.1, self.w))
            return self.w
        if self.rule == "variable_percentage":
            n = max(1, p.horizon_age - age + 1)
            f = self.r / (1 - (1 + self.r) ** (-n)) if self.r else 1 / n
            return b * f
        if self.rule == "rmd_based":
            from tax import UNIFORM_LIFETIME, rmd_factor
            if age >= 72:
                dp = rmd_factor(age)
            else:
                import mortality
                dp = mortality.life_expectancy(age)
            return b / dp
        raise ValueError(self.rule)


def irmaa_table(status: str) -> Dict[str, object]:
    """CMS 2026 Part B: (MAGI thresholds, monthly surcharge above the standard premium) per person."""
    v = json.loads((ROOT / "data/official/values.json").read_text())["cms_irmaa_part_b_2026"]["value"]
    std = v["standard_premium"]
    surcharge = list(v["irmaa_by_tier"])  # tier 0 = standard premium, no surcharge
    th = v["joint_thresholds"] if status == "married_joint" else v["single_thresholds"]
    return {"thresholds": th, "monthly_surcharge": surcharge, "people": 2 if status == "married_joint" else 1,
            "standard_premium": std}


def irmaa_cost(magi: np.ndarray, status: str, table: Optional[dict] = None) -> np.ndarray:
    """Annual IRMAA surcharge (real $) for the household given MAGI two years earlier."""
    t = table or irmaa_table(status)
    th, s = t["thresholds"], t["monthly_surcharge"]
    # thresholds are tier upper bounds ("less than or equal to"), so MAGI equal to a bound stays in that tier
    tier = np.searchsorted(np.asarray(th), np.asarray(magi, float), side="left")  # 0 = standard
    return np.asarray(s)[np.minimum(tier, len(s) - 1)] * 12 * t["people"]
