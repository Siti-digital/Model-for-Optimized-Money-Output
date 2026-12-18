import copy
from pathlib import Path

import numpy as np
import pytest

from engine import correlation_matrix, evaluate, make_shocks
from models import Candidate, Policy, load_persona, load_products
from optimizer import base_policy
from withdrawals import RULES, WithdrawalRule, irmaa_cost, irmaa_table

ROOT = Path(__file__).resolve().parent.parent
P = load_products(str(ROOT / "data/products.json"))
ORDER = list(P)
CORR = correlation_matrix(P, ORDER)
BASE = load_persona(str(ROOT / "data/persona.json"))


def _with(**opts):
    p = copy.copy(BASE)
    p.options = dict(opts)
    return p


def test_cms_irmaa_tiers():
    t = irmaa_table("married_joint")
    assert t["thresholds"] == [218_000, 274_000, 342_000, 410_000, 750_000]
    c = irmaa_cost(np.array([218_000, 218_001, 800_000]), "married_joint")
    assert c[0] == 0 and c[1] == pytest.approx(81.20 * 12 * 2) and c[2] == pytest.approx(487.0 * 12 * 2)
    assert irmaa_cost(np.array([110_000]), "single")[0] == pytest.approx(81.20 * 12)


def test_rule_formulas():
    per = _with(withdrawal_rule="variable_percentage", vpw_real_rate=0.03)
    w = WithdrawalRule(per, 2).withdrawal(80, np.array([100_000.0, 0.0]), np.zeros(2))
    n = per.horizon_age - 80 + 1
    assert w[0] == pytest.approx(100_000 * 0.03 / (1 - 1.03 ** -n)) and w[1] == 0
    g = WithdrawalRule(_with(withdrawal_rule="guardrails"), 1)
    w0 = g.withdrawal(60, np.array([1_000_000.0]), np.zeros(1))
    assert w0[0] == pytest.approx(BASE.annual_spending_real)
    assert g.withdrawal(61, np.array([500_000.0]), np.zeros(1))[0] == pytest.approx(w0[0] * 0.9)  # rate doubled -> cut
    assert g.withdrawal(62, np.array([5_000_000.0]), np.zeros(1))[0] == pytest.approx(w0[0] * 0.9 * 1.1)
    f = WithdrawalRule(_with(withdrawal_rule="four_percent"), 1)
    assert f.withdrawal(60, np.array([900_000.0]), np.zeros(1))[0] == pytest.approx(36_000)
    assert f.withdrawal(70, np.array([10.0]), np.zeros(1))[0] == pytest.approx(36_000)  # constant real
    r = WithdrawalRule(_with(withdrawal_rule="rmd_based"), 1)
    assert r.withdrawal(75, np.array([246_000.0]), np.zeros(1))[0] == pytest.approx(10_000)


@pytest.mark.parametrize("rule", [r for r in RULES if r not in ("fixed", "constant_real")])
def test_rules_run_in_engine(rule):
    per = _with(withdrawal_rule=rule)
    shocks = make_shocks(len(ORDER), per.horizon_age - per.age, 300, corr=CORR)
    r, paths = evaluate(per, P, Candidate("CI", per.current_weights(), base_policy(per), is_ci=True), shocks, ORDER, CORR)
    assert np.isfinite(paths).all() and r.extra["withdrawal_rule"] == rule
    if rule == "variable_percentage":
        assert r.success_probability > 0.97  # amortised withdrawals cannot run out


def test_irmaa_makes_large_roth_conversions_costlier():
    shocks = make_shocks(len(ORDER), BASE.horizon_age - BASE.age, 300, corr=CORR)
    pol = Policy(ss_claim_age=67, roth_conversion_bracket=0.32)
    cand = Candidate("conv", {"EQ": 0.7, "BD": 0.3}, pol)
    off, p_off = evaluate(BASE, P, cand, shocks, ORDER, CORR)
    on, p_on = evaluate(_with(model_irmaa=True), P, cand, shocks, ORDER, CORR)
    assert on.extra["irmaa_total_mean"] > 0 and off.extra["irmaa_total_mean"] == 0
    # only paths whose MAGI crosses $218k pay, so compare means (the median path may never pay)
    assert p_on[:, -1].mean() < p_off[:, -1].mean()
