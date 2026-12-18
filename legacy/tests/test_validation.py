from pathlib import Path

import numpy as np
import pytest

import validation as V
from cma import apply_cma
from engine import correlation_matrix
from personas import ci_candidate, load, proposed_candidate


@pytest.mark.parametrize("pid", ["default", "reference_2_3", "preretiree_55_fl_annuity",
                                 "professional_40_ny_advisory", "retiree_62_tx_no_change"])
def test_year1_reconciliation_matches_engine_to_the_dollar(pid):
    per, prods, _, _ = load(pid)
    order = list(prods)
    pi = proposed_candidate(per)
    r = V.reconcile_year1(per, prods, pi, order)
    assert r["all_match"], r


def test_stress_replay_uses_history_and_is_shared_by_ci_and_pi():
    per, prods, _, _ = load("reference_2_3")
    a = apply_cma(prods, "advanced")
    order = list(a.products)
    rows = V.stress_replays(per, a.products, proposed_candidate(per), a.corr, order, ci_candidate(per), n_paths=150)
    names = {r["window"] for r in rows}
    assert {"2008-09 financial crisis", "2022 rates and inflation"} <= names
    for r in rows:
        assert 0 <= r["ruin_ci"] <= 1 and 0 <= r["ruin_pi"] <= 1


def test_sharpe_difference_test_detects_a_fee_gap():
    rng = np.random.default_rng(1)
    base = rng.normal(0.007, 0.04, 240)
    same = V.sharpe_difference_test(base, base)
    assert same["difference"] == pytest.approx(0.0) and same["p_value"] == pytest.approx(1.0)
    cheaper = V.sharpe_difference_test(base, base - 0.004)  # 4.8%/yr worse
    assert cheaper["difference"] > 0 and cheaper["p_value"] < 0.05


def test_bootstrap_bands_cover_point_estimate():
    rng = np.random.default_rng(0)
    paths = rng.lognormal(13, 0.5, (800, 5))
    failed = rng.random(800) < 0.1
    b = V.bootstrap_bands(paths, failed, n_boot=200)
    assert b["success_90"][0] <= 1 - failed.mean() <= b["success_90"][1]
