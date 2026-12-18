"""Tests for the fixes from the industry-accuracy audit: per-person age-65 deductions, the IRS 2026 mortality table,
the Social Security trust-fund option, and 2026 rule values checked against official sources.

Run from the repo root:  python3 -m unittest tests.test_audit -v
"""
from __future__ import annotations

import dataclasses
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import tax  # noqa: E402


class RuleValues2026Test(unittest.TestCase):
    def test_official_2026_values(self):
        # IRS Rev. Proc. 2025-32 (brackets, deductions), the IRS 2026 retirement-plan limits, CMS 2026 (Part B, IRMAA)
        self.assertEqual(tax.STD_DEDUCTION, {"single": 16_100, "married_joint": 32_200})
        self.assertEqual(tax.BRACKETS["single"][0][0], 12_400)
        self.assertEqual(tax.BRACKETS["married_joint"][1][0], 100_800)
        self.assertEqual(tax.LTCG_THRESHOLDS["married_joint"], (98_900, 613_700))
        self.assertEqual((tax.DEFERRAL_LIMIT, tax.CATCHUP_50, tax.CATCHUP_60_63), (24_500, 8_000, 11_250))
        self.assertEqual(tax.PART_B_STANDARD_2026, 202.90)
        self.assertEqual(tax.IRMAA_TIERS["married_joint"][0][0], 218_000)


class PerPersonDeductionTest(unittest.TestCase):
    def test_age65_extra_and_senior_bonus_count_each_spouse(self):
        magi = np.array([100_000.0])
        one = float(tax.deduction(66, "married_joint", 2027, magi, n65=1)[0])
        two = float(tax.deduction(66, "married_joint", 2027, magi, n65=2)[0])
        self.assertAlmostEqual(one, 32_200 + 1_650 + 6_000)
        self.assertAlmostEqual(two, 32_200 + 2 * 1_650 + 12_000)
        # after 2028 the senior bonus ends
        self.assertAlmostEqual(float(tax.deduction(66, "married_joint", 2029, magi, n65=1)[0]), 32_200 + 1_650)
        # default (spouse's age unknown): both assumed the client's age, as before
        self.assertAlmostEqual(float(tax.deduction(66, "married_joint", 2027, magi)[0]), two)


class MortalityTableTest(unittest.TestCase):
    def test_irs_2026_table_is_the_default(self):
        import mortality
        self.assertIn("2025-40", mortality.source())
        self.assertAlmostEqual(mortality.life_expectancy("male", 65), 20.4, delta=0.3)
        self.assertGreater(mortality.life_expectancy("female", 65), mortality.life_expectancy("male", 65))


class TrustFundTest(unittest.TestCase):
    def test_payable_share_cuts_benefits_from_the_year(self):
        import json
        import personas as pz
        from cma import load_universe
        from engine import correlation_matrix, evaluate, make_shocks
        from models import Candidate, Policy, persona_from_dict
        from pipeline_trace import products_from_list
        items, ov, _ = load_universe()
        prods = products_from_list(items)
        order = list(prods)
        corr = correlation_matrix(prods, order, ov)
        d, _ = pz.load(None, set())
        p = persona_from_dict(d)
        sh = make_shocks(len(order), p.horizon_age - p.age, 200, seed=2, corr=corr)
        c = Candidate("ci", p.current_weights(), Policy(67, "joint_50", None, "taxable_first", 67), is_ci=True)
        full = evaluate(p, prods, c, sh, order, corr)[0].extra["ss_by_age"]
        cut = evaluate(dataclasses.replace(p, ss_payable={"year": 2034, "payable": 0.81}), prods, c, sh, order,
                       corr)[0].extra["ss_by_age"]
        t = 80 - p.age  # 2056: after the cut
        self.assertAlmostEqual(cut[t] / full[t], 0.81, places=6)
        self.assertAlmostEqual(cut[2033 - 2026], full[2033 - 2026])  # before the cut: unchanged
        del json


if __name__ == "__main__":
    unittest.main()
