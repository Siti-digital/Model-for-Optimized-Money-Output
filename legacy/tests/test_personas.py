import numpy as np
import pytest

from cma import apply_cma
from decision import decide
from engine import switching
from personas import ci_candidate, list_personas, load, proposed_candidate


def test_four_personas_listed_one_without_proposal():
    ps = {p["id"]: p for p in list_personas()}
    assert {"default", "reference_2_3", "retiree_62_tx_no_change", "professional_40_ny_advisory",
            "preretiree_55_fl_annuity"} <= set(ps)
    assert not ps["retiree_62_tx_no_change"]["has_proposal"]
    states = {ps[k]["persona"]["state"] for k in ps}
    assert len(states) >= 4


def test_reference_2_3_matches_problem_statement():
    per, prods, _, _ = load("reference_2_3")
    assert per.total_value == pytest.approx(700_000)
    spf = next(h for h in per.current_portfolio if h.product_id == "SPF")
    assert (spf.value, spf.cost_basis) == (50_000, 10_000)
    assert prods["SPF"].expense_ratio == 0.0075 and prods["SPF"].exit_charge == 0.01
    assert prods["FIXA"].expected_return == 0.03 and prods["FIXA"].exit_charge == 0.015
    assert prods["NDX"].expense_ratio == 0.01 and prods["FIXA2"].expected_return == 0.0325
    pi = proposed_candidate(per)
    assert pi.policy.roth_convert_now_fraction == 1.0
    assert sum(pi.weights.values()) == pytest.approx(1.0)
    sw = switching(per, prods, pi, list(prods))
    assert sw.exit == pytest.approx(50_000 * 0.01 + 100_000 * 0.015)
    assert {r["account"] for r in sw.rows if r["sold"] > 0} == {"taxable"}  # REIT/ALT kept: only SPF/FIXA sold
    sold = {r["product_id"] for r in sw.rows if r["sold"] > 1}
    assert sold == {"SPF", "FIXA"}


def test_reference_persona_runs_end_to_end_with_verdict_and_flip_conditions():
    per, prods, _, _ = load("reference_2_3")
    a = apply_cma(prods, "advanced")
    d = decide(per, a.products, a.corr, ci_candidate(per), [proposed_candidate(per)],
               models=("normal", "bootstrap"), n_paths=300)
    assert d["verdict"] in ("switch", "partial", "retain")
    assert isinstance(d["flip_conditions"], list) and d["flip_conditions"]
    assert d["summary"][-1].startswith(("Would flip", "No single"))
    assert "ALT" in a.synthetic_products  # bitcoin failed the gate: flagged, not hidden


def test_roth_conversion_now_moves_ira_to_roth_and_taxes_it():
    per, prods, _, _ = load("reference_2_3")
    from engine import correlation_matrix, evaluate, make_shocks
    order = list(prods)
    corr = correlation_matrix(prods, order)
    shocks = make_shocks(len(order), per.horizon_age - per.age, 200, corr=corr)
    pi = proposed_candidate(per)
    r, _ = evaluate(per, prods, pi, shocks, order, corr)
    conv = r.extra["conversion_by_age"]
    assert conv[0] == pytest.approx(200_000, rel=1e-6)
    assert r.extra["accounts_median"]["trad_ira"][1] == pytest.approx(0.0, abs=1e-6)
    assert r.extra["tax_by_age"][0] > 40_000  # conversion income taxed in year 1


def test_advisory_fee_reduces_wealth():
    per, prods, _, _ = load("professional_40_ny_advisory")
    from dataclasses import replace
    from engine import correlation_matrix, evaluate, make_shocks
    order = list(prods)
    corr = correlation_matrix(prods, order)
    shocks = make_shocks(len(order), per.horizon_age - per.age, 200, corr=corr)
    pi = proposed_candidate(per)
    assert pi.advisory_fees == {"taxable": 0.01}
    r_fee, p_fee = evaluate(per, prods, pi, shocks, order, corr)
    r0, p0 = evaluate(per, prods, replace(pi, advisory_fees=None), shocks, order, corr)
    assert np.median(p_fee[:, -1]) < np.median(p0[:, -1])
