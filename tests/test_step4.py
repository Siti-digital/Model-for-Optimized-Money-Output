"""Tests for step 4: Social Security for couples, pension forms, mortality, ACA premiums, duplicate plans.

Run from the repo root:  python3 -m unittest tests.test_step4 -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import aca  # noqa: E402
import mortality  # noqa: E402
import pension  # noqa: E402
import social_security as ssa  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix, evaluate, make_shocks  # noqa: E402
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402


def reference(**kw):
    d = json.loads((ROOT / "data" / "persona.json").read_text())
    d.update(kw)
    return persona_from_dict(d)


class SocialSecurityTest(unittest.TestCase):
    def test_own_spousal_and_survivor_rules(self):
        t = np.array([True])
        f = np.array([False])
        # own benefit with delayed credits: 124% at 70
        self.assertAlmostEqual(float(ssa.household_benefit([70], None, t, None, 36000, 0, 70, 0)[0]), 44640, places=3)
        # spousal top-up: low earner PIA 10,000, high 36,000, both claimed at 67: 10,000 + (18,000 - 10,000)
        both = ssa.household_benefit([67], [67], t, t, 36000, 10000, 67, 67)[0]
        self.assertAlmostEqual(float(both), 36000 + 18000, places=3)
        # survivor (age 67) of a high earner who claimed at 70: keeps the larger benefit, 44,640
        surv = ssa.household_benefit([75], [67], f, t, 36000, 10000, 70, 67, death_age_p=np.array([75]))[0]
        self.assertAlmostEqual(float(surv), 44640, places=3)
        # widow floor: the deceased claimed at 62 -> the survivor gets at least 82.5% of the PIA
        surv62 = ssa.household_benefit([75], [67], f, t, 36000, 5000, 62, 67, death_age_p=np.array([75]))[0]
        self.assertAlmostEqual(float(surv62), 0.825 * 36000, places=3)
        # no survivor benefit before 60
        self.assertAlmostEqual(float(ssa.survivor_factor(59)), 0.0)
        self.assertAlmostEqual(float(ssa.survivor_factor(67)), 1.0)

    def test_claiming_optimiser_delays_the_higher_earner(self):
        p = reference()
        co = ssa.claiming_options(p)
        top = co["scored"][0]
        self.assertGreaterEqual(top["claim_age"], top["spouse_claim_age"])
        self.assertIn(co["own"], [tuple(x) for x in co["pairs"]])
        self.assertTrue(all(r["vs_best"] <= 1e-9 for r in co["scored"]))


class PensionTest(unittest.TestCase):
    def test_joint_forms_are_actuarially_equivalent_and_smaller(self):
        p = reference()
        single = pension.expected_value(p, "annuity")
        for form in ("joint_50", "joint_100"):
            self.assertAlmostEqual(pension.expected_value(p, form), single, delta=1e-6 * single)
        j50, j100 = pension.joint_benefit(p, 0.5), pension.joint_benefit(p, 1.0)
        self.assertLess(j100, j50)
        self.assertLess(j50, p.db_pension.annual_benefit)
        self.assertEqual(pension.options_for_grid(p)["elections"][0], "joint_50")  # ties go to the legal default


class MortalityTest(unittest.TestCase):
    def test_survival_and_life_expectancy(self):
        s = mortality.survival("unisex", 65, 40)
        self.assertTrue(np.all(np.diff(s) <= 0))
        le = mortality.life_expectancy("unisex", 65)
        self.assertGreater(le, 17)
        self.assertLess(le, 22)
        self.assertGreater(mortality.life_expectancy("female", 65), mortality.life_expectancy("male", 65))


class ACATest(unittest.TestCase):
    def test_subsidy_cliff_at_400_percent(self):
        b = aca.benchmark_premium(60) * 2
        cliff = 4.0 * aca.poverty_line(2)
        below = float(aca.net_premium(b, cliff, 2))
        above = float(aca.net_premium(b, cliff + 1, 2))
        self.assertAlmostEqual(below, 0.0996 * cliff, delta=1.0)
        self.assertAlmostEqual(above, b, delta=1e-6)
        self.assertAlmostEqual(float(aca.applicable_percentage(1.0)), 0.021)

    def test_age_curve_rises(self):
        self.assertLess(aca.benchmark_premium(50), aca.benchmark_premium(60))
        self.assertAlmostEqual(aca.benchmark_premium(64) / aca.benchmark_premium(21), 3.0, places=6)


class EnginePlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, ov, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, ov)
        cls.p = reference()
        cls.shocks = make_shocks(len(cls.order), cls.p.horizon_age - cls.p.age, 400, seed=5, corr=cls.corr)

    def sim(self, pol, persona=None):
        persona = persona or self.p
        c = Candidate("x", persona.current_weights(), pol, is_ci=True)
        return evaluate(persona, self.products, c, self.shocks, self.order, self.corr)

    def test_wider_bracket_is_identical_when_the_narrower_never_binds(self):
        r12, p12 = self.sim(Policy(70, "joint_50", None, "bracket_12", 62))
        r22, p22 = self.sim(Policy(70, "joint_50", None, "bracket_22", 62))
        if not r12.extra["bracket_binding"]:
            self.assertTrue(np.array_equal(p12, p22))

    def test_aca_cap_keeps_conversions_under_the_cliff(self):
        on = self.sim(Policy(70, "joint_50", 0.22, "taxable_first", 62))[0]
        off = self.sim(Policy(70, "joint_50", 0.22, "taxable_first", 62), reference(conversion_aca_cap=False))[0]
        self.assertLess(on.extra["aca_total_median"], off.extra["aca_total_median"])

    def test_couple_sees_first_deaths_and_single_client_does_not(self):
        r = self.sim(Policy(67, "joint_50", None, "taxable_first", 67))[0]
        self.assertGreater(r.extra["widowed_share"], 0.5)
        r1 = self.sim(Policy(67, "annuity", None, "taxable_first", None), reference(spouse=None))[0]
        self.assertEqual(r1.extra["widowed_share"], 0.0)


if __name__ == "__main__":
    unittest.main()
