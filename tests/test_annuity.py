"""Lifetime income annuity choice (src/annuity.py, engine hook, pipeline pass)."""
from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import annuity  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix, evaluate, make_shocks  # noqa: E402
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402


class AnnuityPricing(unittest.TestCase):
    def test_calibrated_to_the_market_quote(self):
        q = annuity._quote()
        self.assertAlmostEqual(annuity.payout_rate(q["age"], q["sex"]), q["payout"], places=6)

    def test_independent_quotes_are_close(self):
        # woman 65: $672/month per $100k (same source); joint 65/65 100% survivor: $622/month
        self.assertAlmostEqual(annuity.payout_rate(65, "female"), 672 * 12 / 1e5, delta=0.002)
        joint = annuity.payout_rate(65, "male", 65, "female")
        self.assertLess(abs(joint / annuity._quote()["joint_payout"] - 1), 0.07)  # within 7%, on the low side
        self.assertLess(joint, annuity.payout_rate(65, "female"))

    def test_older_buyers_get_more(self):
        rates = [annuity.payout_rate(a, "male") for a in (60, 65, 70, 75, 80)]
        self.assertTrue(all(b > a for a, b in zip(rates, rates[1:])))


class AnnuityInEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = json.loads((ROOT / "data" / "persona.json").read_text())
        d.pop("_note", None)
        cls.p = replace(persona_from_dict(d), consider_annuity=True)
        items, ov, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, ov)
        cls.shocks = make_shocks(len(cls.order), cls.p.horizon_age - cls.p.age, 400, seed=5, corr=cls.corr)

    def run_plan(self, share):
        pol = replace(Policy(ss_claim_age=self.p.ss_claim_age), annuity_share=share)
        c = Candidate(f"A{share}", {"EQ": 0.5, "BD": 0.5}, pol, mix="A")
        return evaluate(self.p, self.products, c, self.shocks, self.order, self.corr)

    def test_purchase_moves_savings_into_lifetime_income(self):
        r0, _ = self.run_plan(0.0)
        r2, _ = self.run_plan(0.2)
        a = r2.extra["annuity"]
        self.assertIsNone(r0.extra["annuity"])
        self.assertEqual(a["purchase_age"], max(self.p.retirement_age, self.p.age))
        self.assertGreater(a["premium_median"], 0)
        t = a["purchase_age"] - self.p.age
        # income in dollars of the purchase year = premium (today's dollars) x payout x price level then (medians of a
        # product: close, not equal)
        expect = a["premium_median"] * a["payout_rate"] * (1 + self.p.inflation) ** t
        self.assertAlmostEqual(a["income_median_nominal"], expect, delta=0.10 * expect)
        inc0, inc2 = r0.extra["pension_by_age"], r2.extra["pension_by_age"]
        self.assertTrue(np.allclose(inc0[:t], inc2[:t]))  # nothing before the purchase
        self.assertTrue((inc2[t:] > inc0[t:]).all())  # income for life after it
        acc0, acc2 = r0.extra["accounts_median"], r2.extra["accounts_median"]
        trad = lambda acc: acc["trad_401k"][t + 1] + acc["trad_ira"][t + 1]  # noqa: E731
        self.assertLess(trad(acc2), trad(acc0))  # paid from the IRA/401(k)

    def test_eligibility(self):
        self.assertTrue(annuity.eligible(self.p))
        self.assertFalse(annuity.eligible(replace(self.p, consider_annuity=False)))  # only when the client asks
        young = replace(self.p, age=30, retirement_age=65)
        self.assertFalse(annuity.eligible(young))  # retirement more than 10 years away
        no_trad = replace(self.p, current_portfolio=[h for h in self.p.current_portfolio
                                                     if h.account not in ("trad_401k", "trad_ira")])
        self.assertFalse(annuity.eligible(no_trad))


if __name__ == "__main__":
    unittest.main()


class CoupleClaimingRule(unittest.TestCase):
    def test_rules_restrict_the_pairs(self):
        from social_security import claiming_options
        d = json.loads((ROOT / "data" / "persona.json").read_text())
        d.pop("_note", None)
        p = persona_from_dict(d)
        if p.spouse is None:
            self.skipTest("reference persona has no spouse")
        p.age = p.spouse.age = 60
        p.ss_claim_age = p.spouse.ss_claim_age = 67
        for rule, ok in (("same_age", lambda a, b: a == b),
                         ("higher_earner_delays",
                          lambda a, b: (a >= b) if p.social_security_fra_benefit >= p.spouse.social_security_fra_benefit
                          else (b >= a))):
            p.ss_couple_strategy = rule
            o = claiming_options(p)
            best = o["pairs"][0]
            self.assertTrue(ok(*best), (rule, best))
            self.assertEqual(o["couple_rule"], rule)
        p.ss_couple_strategy = "nonsense"
        with self.assertRaises(ValueError):
            claiming_options(p)
