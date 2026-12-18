from pathlib import Path

import numpy as np
import pytest
from scipy import stats

import risk
from engine import correlation_matrix, evaluate, make_shocks
from models import Candidate, load_correlations, load_persona, load_products
from optimizer import base_policy

ROOT = Path(__file__).resolve().parent.parent


def test_drawdown_recovery_ulcer():
    v = np.array([100, 120, 60, 90, 130])
    assert risk.max_drawdown(v) == pytest.approx(-0.5)
    assert risk.recovery_time(v) == 2
    assert risk.recovery_time(np.array([100, 50, 60])) is None
    d = np.array([0, 0, -0.5, -0.25, 0])
    assert risk.ulcer_index(v) == pytest.approx(np.sqrt(np.mean(d ** 2)))


def test_var_family_and_cvar():
    r = stats.norm.rvs(0.005, 0.04, size=200_000, random_state=1)
    p = risk.var_parametric(r)
    assert p == pytest.approx(-(0.005 - 1.6449 * 0.04), rel=0.01)
    assert risk.var_cornish_fisher(r) == pytest.approx(p, rel=0.02)  # no skew / kurtosis -> same as normal
    assert risk.var_historical(r) == pytest.approx(p, rel=0.02)
    assert risk.cvar(r) > risk.var_historical(r)
    skewed = np.concatenate([r, np.full(4000, -0.25)])
    assert risk.var_cornish_fisher(skewed) > risk.var_parametric(skewed)


def test_sharpe_standard_error_matches_spec_example():
    # spec 2: Sharpe 0.5 over 10 years has an error of about +-0.33
    assert np.sqrt((1 + 0.5 ** 2 / 2) / 10) == pytest.approx(0.335, abs=0.001)
    r = np.random.default_rng(0).normal(0.01, 0.04, 120)
    s = risk.sharpe(r, 0.0, 12)
    assert s["std_error"] == pytest.approx(np.sqrt((1 + s["sharpe"] ** 2 / 2) / 10))


def test_relative_and_ratio_metrics():
    rb = np.random.default_rng(2).normal(0.007, 0.04, 240)
    r = rb - 0.001  # fund = index minus 0.1%/month fee
    assert risk.tracking_difference(r, rb, 12) == pytest.approx(-0.012)
    assert risk.tracking_error(r, rb, 12) == pytest.approx(0.0, abs=1e-12)
    assert risk.sortino(rb, 0.0, 12) > risk.sharpe(rb, 0.0, 12)["sharpe"]
    assert risk.downside_deviation(np.array([0.1, -0.1])) == pytest.approx(np.sqrt(0.01 / 2))


def test_crra_certainty_equivalent():
    assert risk.crra_ce(np.full(10, 50_000.0), 3) == pytest.approx(50_000)
    c = np.array([40_000.0, 60_000.0])
    assert risk.crra_ce(c, 3) < c.mean()
    assert risk.crra_ce(c, 1) == pytest.approx(np.sqrt(40_000 * 60_000))


def test_sustainable_spending_bisection():
    f = lambda s: 0.0 if s <= 61_000 else 1.0  # noqa: E731
    persona = load_persona(str(ROOT / "data/persona.json"))
    assert risk.sustainable_spending(f, persona, tol=100) == pytest.approx(61_000, abs=150)


def test_goal_report_on_engine_output():
    prods = load_products(str(ROOT / "data/products.json"))
    order = list(prods)
    persona = load_persona(str(ROOT / "data/persona.json"))
    corr = correlation_matrix(prods, order, load_correlations(str(ROOT / "data/products.json")))
    shocks = make_shocks(len(order), persona.horizon_age - persona.age, 500, corr=corr)
    r, _ = evaluate(persona, prods, Candidate("CI", persona.current_weights(), base_policy(persona), is_ci=True),
                    shocks, order, corr)
    g = risk.goal_report(r, persona, risk.gamma_for(persona))
    assert g["ruin_probability"] == pytest.approx(1 - r.success_probability)
    assert g["ruin_probability_by_age"]["60"] <= g["ruin_probability_by_age"]["90"] <= g["ruin_probability"] + 1e-12
    assert g["wealth_percentiles"]["90"]["p50"] == pytest.approx(r.median_wealth_real[90])
    assert g["ce_spending"] <= g["mean_spending_capacity"]
    assert risk.gamma_for(persona) == 3.0  # max_volatility 12% -> moderate
