from pathlib import Path

import numpy as np
import pytest

from cma import apply_cma
from engine import correlation_matrix, evaluate, make_shocks
from models import load_correlations, load_persona, load_products
from optimizer import base_policy
from models import Candidate
from scenarios import MODELS, from_shocks, generate, summary

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = load_products(str(ROOT / "data/products.json"))
ORDER = list(PRODUCTS)
CORR = correlation_matrix(PRODUCTS, ORDER, load_correlations(str(ROOT / "data/products.json")))
PERSONA = load_persona(str(ROOT / "data/persona.json"))


@pytest.mark.parametrize("model", MODELS)
def test_models_are_mean_matched_to_cma(model):
    s = generate(model, PRODUCTS, ORDER, CORR, n_paths=400, years=10, seed=1)
    assert s.returns.shape == (400, 10, len(ORDER))
    assert np.isfinite(s.returns).all()
    if model != "normal":  # normal annual draws can fall below -100%; the engine floors them at -95%
        assert (s.returns > -1).all()
    mean = s.returns.reshape(-1, len(ORDER)).mean(axis=0)
    target = np.array([PRODUCTS[p].expected_return for p in ORDER])
    tol = 0.01 if model == "normal" else 1e-10  # normal is the raw engine draw, not shifted
    assert np.allclose(mean, target, atol=tol), (model, mean - target)


def test_models_differ_in_shape_not_average():
    stats = {m: summary(generate(m, PRODUCTS, ORDER, CORR, n_paths=600, years=20, seed=3)) for m in MODELS}
    eq = {m: s["EQ"] for m, s in stats.items()}
    for m in ("t_copula", "merton", "garch", "heston", "bootstrap"):  # fatter tails than annual normal draws
        assert eq[m]["excess_kurtosis"] > eq["normal"]["excess_kurtosis"] + 0.1, m
    for m in ("heston", "bootstrap"):  # leverage effect / real crash sequences: left-skewed years
        assert eq[m]["skew"] < -0.2, m
    for m in eq:
        assert abs(eq[m]["mean"] - PRODUCTS["EQ"].expected_return) < 0.01


def test_normal_scenarioset_reproduces_legacy_shocks():
    shocks = make_shocks(len(ORDER), PERSONA.horizon_age - PERSONA.age, 300, seed=42, corr=CORR)
    cand = Candidate("Current (CI)", PERSONA.current_weights(), base_policy(PERSONA), is_ci=True)
    r1, p1 = evaluate(PERSONA, PRODUCTS, cand, shocks, ORDER, CORR)
    r2, p2 = evaluate(PERSONA, PRODUCTS, cand, from_shocks(shocks, PRODUCTS, ORDER), ORDER, CORR)
    assert np.allclose(p1, p2, rtol=1e-9, atol=1e-6)
    assert r1.success_probability == r2.success_probability


def test_per_path_inflation_runs_and_matters():
    years = PERSONA.horizon_age - PERSONA.age
    s = generate("t_copula", PRODUCTS, ORDER, CORR, n_paths=300, years=years, seed=5, with_inflation=True,
                 inflation_mean=0.03)
    assert s.inflation.shape == (300, years)
    cand = Candidate("Current (CI)", PERSONA.current_weights(), base_policy(PERSONA), is_ci=True)
    r, p = evaluate(PERSONA, PRODUCTS, cand, s, ORDER, CORR)
    assert np.isfinite(p).all() and 0 <= r.success_probability <= 1


def test_history_models_use_snapshots_with_cma_products():
    a = apply_cma(PRODUCTS, "advanced")
    s = generate("bootstrap", a.products, ORDER, a.corr, n_paths=200, years=5, seed=2)
    assert s.meta["history_months"] >= 60
    g = generate("garch", a.products, ORDER, a.corr, n_paths=200, years=5, seed=2)
    assert any(v["fitted"] for v in g.meta["garch"].values())
