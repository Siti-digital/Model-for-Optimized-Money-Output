"""Tests for step 6: the market model (stochastic inflation, fat tails, antithetic futures), advisory fee, health care
and long-term care costs, lifetime success.

Run from the repo root:  python3 -m unittest tests.test_step6 -v
"""
from __future__ import annotations

import dataclasses
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from engine import (correlation_matrix, evaluate, inflation_params, inflation_paths, make_shocks,  # noqa: E402
                    market_shocks, with_inflation)
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402


def reference(**kw):
    d = json.loads((ROOT / "data" / "persona.json").read_text())
    d.update(kw)
    return persona_from_dict(d)


class ShockTest(unittest.TestCase):
    def test_antithetic_pairs_are_mirrors(self):
        z = make_shocks(3, 10, 100, seed=1, antithetic=True)
        np.testing.assert_allclose(z[50:], -z[:50])

    def test_student_t_has_unit_variance_and_fat_tails(self):
        z = make_shocks(2, 50, 4000, seed=2, dist="student_t", df=5)
        self.assertAlmostEqual(float(z.var()), 1.0, delta=0.08)
        kurt = float(np.mean(z ** 4) / np.mean(z ** 2) ** 2)
        self.assertGreater(kurt, 4.5)  # normal: 3; t(5): 9 in theory
        # one scale per path-year: both assets have their big moves in the same years
        big = np.abs(z) > 3
        self.assertGreater(np.mean(big[..., 0] & big[..., 1]), 2 * np.mean(big[..., 0]) * np.mean(big[..., 1]))
        with self.assertRaises(ValueError):
            make_shocks(1, 1, 1, dist="student_t", df=2)


class InflationTest(unittest.TestCase):
    def test_fixed_and_stochastic_paths(self):
        p = reference()
        fixed = inflation_paths(p, 10, 5, None)
        self.assertTrue(np.all(fixed == p.inflation))
        z = np.random.default_rng(0).standard_normal((4000, 60))
        pi = inflation_paths(p, 4000, 60, z)
        vol, phi = inflation_params()
        late = pi[:, 20:]
        self.assertAlmostEqual(float(late.mean()), p.inflation, delta=0.002)
        self.assertAlmostEqual(float(late.std()), vol, delta=0.002)
        d = late - late.mean()
        ac = float(np.mean(d[:, 1:] * d[:, :-1]) / np.mean(d * d))
        self.assertAlmostEqual(ac, phi, delta=0.03)
        self.assertGreaterEqual(float(pi.min()), -0.05)

    def test_product_links_from_the_jpm_matrix(self):
        items, _, _ = load_universe()
        by = {p["id"]: p for p in items}
        self.assertEqual(by["TIPS"]["inflation_beta"], 1.0)
        self.assertEqual(by["CASH"]["inflation_beta_lag"], 1.0)
        self.assertEqual(by["CD1"]["inflation_beta"] + by["CD1"]["inflation_beta_lag"], 0.0)  # contractual: fixed rate
        self.assertAlmostEqual(by["BND"]["corr_inflation"], -0.24, places=2)
        self.assertAlmostEqual(by["EQ"]["corr_inflation"], -0.01, places=2)


class EngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, ov, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, ov)
        cls.p = reference()
        cls.years = cls.p.horizon_age - cls.p.age

    def shocks(self, infl_z: float, n=300):
        """Product shocks from a fixed seed plus a constant inflation shock in every year."""
        z = make_shocks(len(self.order), self.years, n, seed=8, corr=self.corr)
        return np.concatenate([z, np.full((n, self.years, 1), infl_z)], axis=2)

    def sim(self, shocks, weights=None, persona=None, pol=None):
        persona = persona or self.p
        pol = pol or Policy(67, "annuity", None, "taxable_first", 67)
        c = Candidate("x", weights or persona.current_weights(), pol, is_ci=weights is None)
        return evaluate(persona, self.products, c, shocks, self.order, self.corr)

    def test_market_shocks_add_an_inflation_column(self):
        s = market_shocks(self.p, self.products, self.order, self.corr, 50, seed=1)
        self.assertEqual(s.shape, (50, self.years, len(self.order) + 1))
        s2 = market_shocks(dataclasses.replace(self.p, inflation_model="fixed"), self.products, self.order, self.corr, 50)
        self.assertEqual(s2.shape[2], len(self.order))
        m = with_inflation(self.corr, self.products, self.order)
        self.assertTrue(np.all(np.linalg.eigvalsh(m) > 0))

    def test_high_inflation_erodes_the_fixed_pension(self):
        hi = self.sim(self.shocks(1.5))[0].extra["pension_by_age"]
        mid = self.sim(self.shocks(0.0))[0].extra["pension_by_age"]
        t = 80 - self.p.age
        self.assertLess(hi[t], 0.9 * mid[t])

    def test_tips_hedge_inflation_better_than_nominal_bonds(self):
        def ratio(pid):
            w = {pid: 1.0}
            hi = self.sim(self.shocks(1.5), w)[0].median_wealth_real[70]
            lo = self.sim(self.shocks(0.0), w)[0].median_wealth_real[70]
            return hi / lo
        self.assertGreater(ratio("TIPS"), ratio("BND"))

    def test_advisory_fee_lowers_wealth(self):
        s = self.shocks(0.0)
        a = self.sim(s)[0].median_wealth_real[70]
        b = self.sim(s, persona=dataclasses.replace(self.p, advisory_fee=0.01))[0].median_wealth_real[70]
        self.assertLess(b, 0.9 * a)

    def test_healthcare_grows_spending_and_ltc_adds_cost(self):
        s = self.shocks(0.0)
        base = dataclasses.replace(self.p, healthcare_share=0.0, healthcare_excess_inflation=0.0)
        r0 = self.sim(s, persona=base)[0]
        r1 = self.sim(s, persona=dataclasses.replace(base, healthcare_share=0.2, healthcare_excess_inflation=0.02))[0]
        t = 70 - self.p.age
        # married at 70 on most paths: compare the median household's spending growth with the multiplier
        mult = 1 - 0.2 + 0.2 * 1.02 ** t
        self.assertAlmostEqual(r1.extra["spending_by_age"][t] / r0.extra["spending_by_age"][t], mult, places=6)
        r2 = self.sim(s, persona=dataclasses.replace(base, ltc={"annual_cost": 100000, "years": 2, "probability": 0.5}))[0]
        self.assertGreater(r2.extra["ltc_share_with_care"], 0.5)  # couple: at least one of two at 50% each
        self.assertLess(r2.extra["ltc_share_with_care"], 0.9)
        self.assertGreater(r2.extra["ltc_total_median"], 0)
        self.assertLess(r2.median_wealth_real[90], r0.median_wealth_real[90])

    def test_lifetime_success_is_at_least_horizon_success(self):
        r = self.sim(self.shocks(0.5, n=400), persona=dataclasses.replace(self.p, annual_spending_real=110000))[0]
        self.assertGreaterEqual(r.extra["success_lifetime"], r.success_probability)
        self.assertLess(r.success_probability, 1.0)


if __name__ == "__main__":
    unittest.main()
