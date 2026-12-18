from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtest import GUARDRAIL, run_backtest
from models import load_persona, load_products
from optimizer_cvar import black_litterman, mean_variance

ROOT = Path(__file__).resolve().parent.parent
P = load_products(str(ROOT / "data/products.json"))
PER = load_persona(str(ROOT / "data/persona.json"))
PI = {"EQ": 0.78, "BD": 0.19, "GLD": 0.03}


@pytest.fixture(scope="module")
def bt():
    return run_backtest(PER, P, PI)


def test_guardrail_and_disclosures_present(bt):
    assert bt["guardrail"] == GUARDRAIL and bt["methodology"]
    assert bt["data_window"] and bt["coverage"]["EQ"]["proxy"]
    for name, w in bt["windows"].items():
        if "skipped" not in w:
            assert w["test_period"][0] <= w["test_period"][1]


def test_firm_ci_has_no_look_ahead(bt):
    w = bt["windows"]["since_2018_formation"]
    assert w["firm_ci_formed_with_data_to"] <= "2017-12-31"
    assert w["test_period"][0] >= "2018-01-01"
    for name, w in bt["windows"].items():
        if "skipped" not in w:
            assert w["firm_ci_formed_with_data_to"] < w["test_period"][0]


def test_transition_cost_reduces_pi_start(bt):
    tc = bt["transition_cost"]
    assert tc["total"] == pytest.approx(tc["tax"] + tc["exit"] + tc["transaction"])
    w = bt["windows"]["5y"]["strategies"]
    assert w["PI (proposed)"]["start_value_after_costs"] == pytest.approx(PER.total_value - tc["total"])
    assert w["CI (current holdings)"]["start_value_after_costs"] == pytest.approx(PER.total_value)


def test_staying_put_costs_nothing():
    from models import Candidate
    from optimizer import base_policy
    keep = Candidate("Current (CI)", PER.current_weights(), base_policy(PER), is_ci=True)
    out = run_backtest(PER, P, PER.current_weights(), candidate=keep)
    assert out["transition_cost"]["total"] == pytest.approx(0.0)
    w = out["windows"]["3y"]
    assert w["pi_minus_ci"]["ending_value"] == pytest.approx(0.0, abs=1.0)


def test_same_mix_but_rebalanced_accounts_still_pays_surrender():
    # aggregate weights equal today's, but every account is moved to that mix: the IRA annuity is surrendered
    out = run_backtest(PER, P, PER.current_weights())
    assert out["transition_cost"]["exit"] > 0


def test_uncovered_product_is_reported_not_faked():
    prods = dict(P)
    prods["XX"] = replace(P["EQ"], id="XX", name="No-history fund")
    out = run_backtest(PER, prods, {"XX": 1.0})
    assert out["uncovered_holdings"] == ["XX"] and "error" in out


def test_mean_variance_two_asset_check_from_spec():
    # spec 5.1: stocks 7%/16%, bonds 4%/6%, rho 0.1 -> a 60/40 mix has 5.8% return and 10.1% risk
    cov = np.array([[0.16 ** 2, 0.1 * 0.16 * 0.06], [0.1 * 0.16 * 0.06, 0.06 ** 2]])
    w = np.array([0.6, 0.4])
    assert w @ np.array([0.07, 0.04]) == pytest.approx(0.058)
    assert np.sqrt(w @ cov @ w) == pytest.approx(0.101, abs=0.001)
    mv = mean_variance(np.array([0.07, 0.04]), cov, rf=0.02, target_vol=0.05)
    assert mv["tangency_vol"] > 0.05
    assert mv["weights"].sum() + mv["cash_weight"] == pytest.approx(1.0)
    assert np.sqrt(mv["weights"] @ cov @ mv["weights"]) == pytest.approx(0.05, abs=1e-6)
    capped = mean_variance(np.array([0.07, 0.04]), cov, caps=np.array([0.3, 1.0]), rf=0.02)
    assert capped["weights"][0] <= 0.3 + 1e-9


def test_black_litterman_no_views_returns_prior():
    cov = np.array([[0.04, 0.006], [0.006, 0.0036]])
    out = black_litterman(cov, np.array([0.6, 0.4]))
    assert np.allclose(out["mu_bl"], out["pi"])
    v = black_litterman(cov, np.array([0.6, 0.4]), P=np.array([[1.0, 0.0]]), q=np.array([0.10]))
    assert out["pi"][0] < v["mu_bl"][0] < 0.10
