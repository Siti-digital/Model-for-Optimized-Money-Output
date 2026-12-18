import json
from pathlib import Path

import numpy as np
import pytest

import mortality
import pension
import socialsecurity as ss
from tax import SS_CLAIM_FACTOR

ROOT = Path(__file__).resolve().parent.parent


def test_official_pins_and_values_exist():
    pins = json.loads((ROOT / "data/official/sources.json").read_text())
    vals = json.loads((ROOT / "data/official/values.json").read_text())
    for k, v in vals.items():
        assert v["source_id"] in pins, k
        if v["verified"]:
            assert pins[v["source_id"]]["status"] == "pinned" and len(pins[v["source_id"]]["sha256"]) == 64
    assert vals["irc_417e_segment_rates"]["value"]["rates"] == [0.0506, 0.0599, 0.0672]
    assert vals["src_tax_py_crosscheck"]["verified"]


def test_survival_and_life_expectancy_sane():
    assert mortality.tpx(65, 0) == 1.0
    s = mortality.survival_curve(65)
    assert np.all(np.diff(s) <= 0) and s[-1] == 0
    e_m, e_f = mortality.life_expectancy(65, "male"), mortality.life_expectancy(65, "female")
    assert 17 < e_m < e_f < 26
    assert mortality.tpx(65, 10.5) == pytest.approx((mortality.tpx(65, 10) + mortality.tpx(65, 11)) / 2, rel=1e-9)


def test_annuity_factor_identities():
    a0 = mortality.annuity_due(65, 0.0)
    assert a0 == pytest.approx(mortality.life_expectancy(65) + 0.5, abs=1e-9)  # at i = 0, a = e + 1/2 + 1/2
    assert mortality.annuity_due(65, 0.05) < a0
    assert mortality.annuity_due(65, 0.05, cola=0.05) == pytest.approx(a0)
    d = mortality.deferred_annuity(55, 10, 0.05)
    assert d == pytest.approx(1.05 ** -10 * mortality.tpx(55, 10) * mortality.annuity_due(65, 0.05))


def test_gompertz_fit_tracks_table():
    g = mortality.gompertz_fit()
    assert 80 < g["m"] < 95 and 7 < g["b"] < 14
    assert mortality.gompertz_tpx(65, 20, g["m"], g["b"]) == pytest.approx(mortality.tpx(65, 20), abs=0.05)


def test_stochastic_lifetimes_match_table():
    life = mortality.sample_lifetimes(65, 20_000, np.random.default_rng(0))
    assert np.mean(life - 65) == pytest.approx(mortality.life_expectancy(65), abs=0.2)


def test_lump_sum_417e_and_implied_rate():
    l = pension.lump_sum_417e(65, 65, 12_000)
    rates = pension.segment_rates()["rates"]
    lo = pension.pv_pension(65, 65, 12_000, rates[2])
    hi = pension.pv_pension(65, 65, 12_000, rates[0])
    assert lo < l < hi
    i = pension.implied_rate(l, 65, 65, 12_000)
    assert rates[0] < i < rates[2]
    out = pension.lump_sum_vs_annuity(50, 65, 18_000, 210_000, safe_yield=0.045)
    assert out["implied_rate"] is not None and out["recommendation"]


def test_joint_and_survivor_is_worth_more():
    single = pension.pv_pension(65, 65, 12_000, 0.05, "male")
    js = pension.pv_pension(65, 65, 12_000, 0.05, "male", spouse_age=62, survivor_share=0.5)
    assert js > single


def test_social_security_formulas():
    b1, b2 = ss.params()["bend_points"]
    assert ss.pia(b1) == pytest.approx(0.9 * b1)
    assert ss.pia(b2) == pytest.approx(0.9 * b1 + 0.32 * (b2 - b1))
    assert ss.aime([200_000] * 40) == pytest.approx(35 * ss.params()["taxable_max"] / 420)
    for age, f in SS_CLAIM_FACTOR.items():  # the engine's table agrees with the statutory formula
        assert ss.claim_factor(age) == pytest.approx(f, abs=0.0005)


def test_best_claim_age_delays_for_long_life_and_low_rates():
    long_life = ss.best_claim_age(62, 30_000, 0.01, "female", multiplier=0.6)
    short_life = ss.best_claim_age(62, 30_000, 0.03, "male", multiplier=2.5)
    assert long_life["best_claim_age"] > short_life["best_claim_age"]
