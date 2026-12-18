from pathlib import Path

import numpy as np
import pytest

from cma import apply_cma
from engine import switching
from models import load_correlations, load_persona, load_products
from optimizer_cvar import bl_products, mean_cvar_milp, milp_candidate
from personas import load
from pipeline_trace import build_trace
from scenarios import generate

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def setup():
    per, prods, _, _ = load("default")
    a = apply_cma(prods, "advanced")
    order = list(a.products)
    s = generate("normal", a.products, order, a.corr, 600, per.horizon_age - per.age, seed=4)
    return per, a, order, s


def test_milp_solves_and_respects_caps_and_budgets(setup):
    per, a, order, s = setup
    out = mean_cvar_milp(per, a.products, s.returns, order)
    assert out["success"]
    w = out["weights"]
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-6)
    com = sum(v for p, v in w.items() if a.products[p].is_commodity)
    assert com <= per.max_commodity_weight + 1e-6
    assert w.get("GLD", 0) <= per.max_gold_weight + 1e-6
    # the 50% cap is in dollars of today's portfolio; switching costs shrink the total slightly
    after = 1 - out["switch_cost_estimate"] / per.total_value
    assert max(w.values()) * after <= 0.5 + 1e-6
    for f in out["sold_fraction"].values():
        assert -1e-9 <= f <= 1 + 1e-9
    for k, sold in out["sold_fraction"].items():  # z_h = 1 whenever anything is sold
        if sold > 1e-6:
            assert out["touched"][k]
    # VA is closed to new money: never bought
    assert all("VA" not in m or m["VA"] <= per.account_mix(acc).get("VA", 0) + 1e-6
               for acc, m in out["account_weights"].items())


def test_high_switch_cost_holding_is_kept(setup):
    per, a, order, s = setup
    from dataclasses import replace
    prods = dict(a.products)
    prods["VA"] = replace(prods["VA"], exit_charge=0.60)  # a 60% surrender charge: selling cannot pay
    out = mean_cvar_milp(per, prods, s.returns, order)
    assert out["sold_fraction"]["trad_ira:VA"] < 1e-6 and not out["touched"]["trad_ira:VA"]


def test_black_litterman_identities(setup):
    from optimizer_cvar import black_litterman
    per, a, order, s = setup
    bl = bl_products(a.products, a.corr)
    assert set(bl["mu_bl"]) == set(order) and all(np.isfinite(list(bl["mu_bl"].values())))
    cov = np.array([[0.04, 0.012], [0.012, 0.01]])
    w = np.array([0.6, 0.4])
    prior = black_litterman(cov, w)["pi"]
    same = black_litterman(cov, w, P=np.eye(2), q=prior)  # views equal to the prior change nothing
    assert np.allclose(same["mu_bl"], prior)
    q = np.array([0.08, 0.03])
    mid = black_litterman(cov, w, P=np.eye(2), q=q, omega=0.05 * cov)  # Omega = tau Sigma -> midpoint
    assert np.allclose(mid["mu_bl"], (prior + q) / 2)


def test_milp_candidate_scored_in_trace_on_same_paths():
    per = load_persona(str(ROOT / "data/persona.json"))
    prods = load_products(str(ROOT / "data/products.json"))
    tr = build_trace(per, prods, n_paths=300, step=0.25, cma_mode="advanced", milp=True,
                     correlations=load_correlations(str(ROOT / "data/products.json")))
    m = [c for c in tr["optimizer"]["candidates"] if c["stage"] == "M"]
    assert m and tr["optimizer"]["milp"]["success"]
    cid = m[0]["id"]
    assert cid in tr["engine"] and cid in tr["evaluator"]["checks"]
