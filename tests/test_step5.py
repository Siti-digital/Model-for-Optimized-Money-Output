"""Tests for step 5: exact switching costs in the plan grid, glide paths in the ledger, step-up at the first death,
the ACA cliff in switching costs, loss carry-forward, the risk-adjusted verdict and whole-portfolio plans.

Run from the repo root:  python3 -m unittest tests.test_step5 -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from engine import correlation_matrix, evaluate, make_shocks  # noqa: E402
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from transition import build_ledger  # noqa: E402
from transition.costs import incremental_tax  # noqa: E402
from transition.ledger import Plan, Sale, build_spec, excess  # noqa: E402
from transition_frontier import exact_cost  # noqa: E402


def reference(**kw):
    d = json.loads((ROOT / "data" / "persona.json").read_text())
    d.update(kw)
    return persona_from_dict(d)


class Step5Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, ov, _ = load_universe()
        cls.ov = ov
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, ov)

    def switch_all(self, persona, target):
        return {i: Plan("switch_now", [Sale(0, excess(persona, h, target, self.products))])
                for i, h in enumerate(persona.current_portfolio)}

    def test_glide_path_reaches_its_end_mix_in_the_ledger(self):
        p = reference()
        start = {"EQ": 0.6, "BD": 0.4}
        end = {"EQ": 0.3, "BD": 0.7}
        spec, _ = build_spec(p, self.products, self.order, start, self.switch_all(p, start), 30,
                             {"end_weights": end, "years": 10})
        i_eq = self.order.index("EQ")
        tot = sum(spec.post.values())
        hh = sum(spec.post[a] * spec.mix_by_year[a][:, i_eq] for a in spec.post) / tot  # household equity share by year
        self.assertGreater(hh[0], hh[10] + 0.05, "the glide should cut household equity over 10 years")
        self.assertLess(abs(hh[20] - hh[10]), 0.03, "after the glide only the kept holdings drift")

    def test_plan_grid_switch_cost_is_the_exact_ledger_cost(self):
        p = reference()
        target = {"EQ": 0.3, "INTL": 0.2, "BD": 0.4, "TIPS": 0.1}
        spec, _ = build_spec(p, self.products, self.order, target, self.switch_all(p, target),
                             p.horizon_age - p.age)
        self.assertAlmostEqual(spec.tax_now + spec.exit_now,
                               exact_cost(p, self.products, self.order, target, with_spreads=True), places=6)

    def test_step_up_at_first_death_full_in_community_property_half_elsewhere(self):
        ratios = {}
        for state in ("CA", "NY"):
            p = reference(state=state, state_tax_rate=0.06)
            shocks = make_shocks(len(self.order), p.horizon_age - p.age, 300, seed=4, corr=self.corr)
            c = Candidate("ci", p.current_weights(), Policy(67, "joint_50", None, "taxable_first", 67), is_ci=True)
            r, _ = evaluate(p, self.products, c, shocks, self.order, self.corr, detail=True)
            d = r.extra["detail"]
            v, b = d["bal_taxable"], d["basis_taxable"]
            ratios[state] = float(np.nanmedian(np.where(v[:, 30] > 1, b[:, 30] / np.maximum(v[:, 30], 1), np.nan)))
        self.assertGreater(ratios["CA"], ratios["NY"])

    def test_aca_cliff_is_part_of_the_switching_cost(self):
        p = reference(age=61, retirement_age=60, annual_income=0, spouse={"age": 60, "social_security_fra_benefit": 0})
        small = incremental_tax(p, 0, long_gain=10000)
        big = incremental_tax(p, 0, long_gain=120000)
        self.assertGreater(big["aca"], 10000, "crossing the 400% cliff loses the whole credit")
        self.assertGreaterEqual(small["aca"], 0.0)

    def test_capital_loss_carries_forward(self):
        p = reference(current_portfolio=[
            {"product_id": "EQ", "value": 100000, "cost_basis": 200000, "account": "taxable"},
            {"product_id": "BD", "value": 100000, "cost_basis": 50000, "account": "taxable"}])
        plans = {0: Plan("switch_now", [Sale(0, 100000)]), 1: Plan("phased", [Sale(1, 100000)])}
        spec, hcost = build_spec(p, self.products, self.order, {"INTL": 1.0}, plans, 10)
        # a $100k loss now offsets the $50k gain sold next year: no tax next year
        self.assertLessEqual(spec.costs_by_year["taxable"][1], 1.0)
        self.assertLessEqual(spec.tax_now, 0.0)  # this year's loss even lowers tax ($3,000 against income)

    def test_verdict_uses_risk_adjusted_spending_and_whole_portfolio_plans(self):
        p = reference()
        led = build_ledger(p, self.products, self.ov, {"EQ": 0.3, "INTL": 0.15, "BD": 0.45, "TIPS": 0.1},
                           n_paths=300, seed=3)
        for x in led["holdings"]:
            for o in x["options"]:
                if o.get("allowed"):
                    self.assertIn("ce", o)
        plan = led["plan"]
        keys = [o["key"] for o in plan["options"]]
        self.assertIn("combined", keys)
        self.assertIn("switch_all", keys)
        ok = [o for o in plan["options"] if o["success"] >= p.min_success_probability - 1e-12] or plan["options"]
        self.assertEqual(plan["best"], max(ok, key=lambda o: (round(o["ce"], 2), o["key"] == "combined"))["key"])


if __name__ == "__main__":
    unittest.main()
