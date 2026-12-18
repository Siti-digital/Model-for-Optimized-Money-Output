"""Retirement withdrawal strategies and the spending rule.

Withdrawal strategies (which account pays the year's spending, taxes and IRMAA once Social Security, the
pension and RMDs have been counted). RMDs are always taken first, under every strategy.
  taxable_first  (a) taxable -> Traditional (401(k), then IRA) -> Roth. The conventional order.
  bracket_12/22  (b) Traditional first, but only up to the top of the target bracket (taxable income incl. RMDs,
                 pension, taxable Social Security and last year's taxable-account income), then taxable, then the
                 rest of Traditional, then Roth. Draws income into low brackets in every year.
  owl            (c) like (b) but the Traditional amount each year follows a schedule from the Owl planner
                 (owlplanner, a linear-programming retirement optimiser) when it is installed and a schedule was
                 produced (src/owl_bridge.py); otherwise the option is not offered.
Before 59 1/2 the Traditional-first part is skipped (it would cost the 10% penalty), except 401(k) money under the
rule of 55. Every strategy is a dimension of the plan grid: the evaluator chooses, not us.

Spending rule (persona.spending_rule):
  fixed_real  the persona's spending in today's dollars every year of retirement.
  guardrails  Guyton-Klinger style: the initial withdrawal rate WR0 = spending / portfolio at retirement (per path).
              Each later year, if spending / portfolio > WR0 x (1 + upper) spending is cut by `adjust`; if it is
              below WR0 x (1 - lower) it is raised by `adjust`; never below `floor` or above `ceiling` x the
              initial spending. Defaults: upper 20%, lower 20%, adjust 10%, floor 80%, ceiling 150%.
              (The "no inflation raise after a losing year" rule is not modelled: spending is in real terms.)
  Portfolio-based rules (from the team's earlier engine): spending = portfolio withdrawal W + guaranteed income
  (Social Security, pension) that year, so the client spends what the rule allows on top of fixed income:
  four_percent         W = 4% of the portfolio at retirement, then constant in real terms (Bengen)
  variable_percentage  W = B r / (1 - (1 + r)^-n), n = years to the planning horizon, r = persona.vpw_real_rate
                       (default 3% real): an annuity payment on the current balance (Bogleheads VPW)
  rmd_based            W = B / divisor: the IRS Uniform Lifetime divisor from RMD age, the life-table life
                       expectancy before it (Sun and Webb's "RMD rule")
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np

STRATEGIES = {
    "taxable_first": {"label": "Taxable, then 401(k)/IRA, then Roth", "short": "taxable first"},
    "bracket_12": {"label": "401(k)/IRA up to the top of the 12% bracket, then taxable, then Roth", "short": "fill 12%",
                   "bracket": 0.12},
    "bracket_22": {"label": "401(k)/IRA up to the top of the 22% bracket, then taxable, then Roth", "short": "fill 22%",
                   "bracket": 0.22},
    "owl": {"label": "401(k)/IRA amounts from the Owl optimiser, then taxable, then Roth", "short": "Owl"},
}
DEFAULT_STRATEGY = "taxable_first"
GUARDRAIL_DEFAULTS = {"upper": 0.20, "lower": 0.20, "adjust": 0.10, "floor": 0.80, "ceiling": 1.50}
SPENDING_RULES = ("fixed_real", "guardrails", "four_percent", "variable_percentage", "rmd_based")


def describe(strategy: str) -> str:
    return STRATEGIES.get(strategy, {"label": strategy})["label"]


def draw(strategy: str, short: np.ndarray, avail_taxable: np.ndarray, avail_401: np.ndarray, avail_ira: np.ndarray,
         avail_roth: np.ndarray, trad_first: np.ndarray, allow_401: bool, allow_ira: bool,
         working: bool = False) -> Tuple[np.ndarray, ...]:
    """Split this year's shortfall across accounts. Returns (taxable, 401k, IRA, Roth, unmet), all >= 0.

    trad_first: for bracket/schedule strategies, the Traditional amount to take before the taxable account
    (bracket room or the Owl schedule); ignored for taxable_first. allow_401 / allow_ira say whether that
    Traditional-first draw is allowed this year (no penalty)."""
    z = np.zeros_like(short)
    short = np.maximum(short, 0.0)
    a401, aira = np.maximum(avail_401, 0.0), np.maximum(avail_ira, 0.0)
    w4 = wi = z
    if working:  # wages cover anything the taxable account cannot
        wt = np.minimum(short, avail_taxable)
        return wt, z, z, z, z
    if strategy != "taxable_first":
        cap = np.minimum(short, np.maximum(trad_first, 0.0))
        w4 = np.minimum(cap, a401) if allow_401 else z
        wi = np.minimum(cap - w4, aira) if allow_ira else z
        short = short - w4 - wi
        a401, aira = a401 - w4, aira - wi
    wt = np.minimum(short, np.maximum(avail_taxable, 0.0))
    short = short - wt
    x4 = np.minimum(short, a401)
    short = short - x4
    xi = np.minimum(short, aira)
    short = short - xi
    wr = np.minimum(short, np.maximum(avail_roth, 0.0))
    return wt, w4 + x4, wi + xi, wr, short - wr


def guardrail_params(persona) -> Dict[str, float]:
    p = dict(GUARDRAIL_DEFAULTS)
    p.update({k: float(v) for k, v in (getattr(persona, "guardrails", None) or {}).items() if k in GUARDRAIL_DEFAULTS})
    return p


class Spending:
    """Per-path real spending under the persona's rule."""

    def __init__(self, persona, n: int):
        self.rule = getattr(persona, "spending_rule", "fixed_real") or "fixed_real"
        if self.rule not in SPENDING_RULES:
            raise ValueError(f"spending_rule must be one of {SPENDING_RULES}")
        self.base = float(persona.annual_spending_real)
        self.spend = np.full(n, self.base)
        self.wr0: Optional[np.ndarray] = None
        self.p = guardrail_params(persona)
        self.persona = persona
        self.vpw_rate = float(getattr(persona, "vpw_real_rate", 0.03) or 0.0)
        self.w0: Optional[np.ndarray] = None

    def this_year(self, portfolio: np.ndarray, age: Optional[int] = None, guaranteed=0.0) -> np.ndarray:
        """Spending for a retirement year, given the portfolio value at the start of the year (and, for the
        portfolio-based rules, the age and that year's guaranteed income)."""
        if self.rule == "fixed_real":
            return self.spend
        if self.rule in ("four_percent", "variable_percentage", "rmd_based"):
            b = np.maximum(portfolio, 0.0)
            if self.rule == "four_percent":
                if self.w0 is None:
                    self.w0 = 0.04 * b
                w = self.w0
            elif self.rule == "variable_percentage":
                n = max(1, self.persona.horizon_age - int(age) + 1)
                r = self.vpw_rate
                w = b * (r / (1 - (1 + r) ** (-n)) if r else 1.0 / n)
            else:
                from tax import rmd_factor, rmd_start_age
                if int(age) >= rmd_start_age(self.persona.age):
                    dp = rmd_factor(int(age))
                else:
                    from mortality import life_expectancy
                    dp = max(1.0, life_expectancy(getattr(self.persona, "sex", "unisex"), int(age)))
                w = b / dp
            self.spend = w + guaranteed
            return self.spend
        port = np.maximum(portfolio, 1e-9)
        if self.wr0 is None:
            self.wr0 = self.spend / port
            return self.spend
        wr = self.spend / port
        p = self.p
        cut = wr > self.wr0 * (1 + p["upper"])
        rise = wr < self.wr0 * (1 - p["lower"])
        s = np.where(cut, self.spend * (1 - p["adjust"]), np.where(rise, self.spend * (1 + p["adjust"]), self.spend))
        self.spend = np.clip(s, p["floor"] * self.base, p["ceiling"] * self.base)
        return self.spend
