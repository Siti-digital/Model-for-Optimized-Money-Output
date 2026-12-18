"""Property tests for the transition package (src/transition/).

Run from the repo root:  python3 -m unittest tests.test_transition -v
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from models import Holding, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from transition.costs import Lot, incremental_tax, sale_order, wash_sale_blocked  # noqa: E402
from transition.ledger import Plan, Sale, build_spec, excess, ledger_for_holding, make_context  # noqa: E402

FUND = {"id": "TFUND", "name": "Test fund (0.8%)", "category": "US equity", "vehicle": "Mutual fund",
        "representative_fund": "test", "asset_class": "equity", "tax_class": "equity", "expense_ratio": 0.008,
        "exit_charge": 0.01, "open_to_new_money": True, "single_commodity": False,
        "assumptions": {"method": "jpm", "class": "us_large_cap"}, "source": "test"}


def persona(holdings, **kw):
    d = {"name": "t", "age": 60, "retirement_age": 60, "horizon_age": 92, "annual_spending_real": 30000,
         "inflation": 0.024, "max_volatility": 0.25, "min_success_probability": 0.5, "filing_status": "married_joint",
         "state": "CA", "state_tax_rate": 0.093, "social_security_fra_benefit": 30000, "ss_claim_age": 67,
         "current_portfolio": holdings}
    d.update(kw)
    return persona_from_dict(d)


def universe(extra):
    items, overrides, _ = load_universe(extra_products=extra)
    return products_from_list(items), overrides


class TransitionPropertyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products, cls.overrides = universe([FUND])

    def _switch_cost(self, holdings, target=None):
        p = persona(holdings)
        target = target or {"EQ": 1.0}
        ctx = make_context(p, self.products, self.overrides, target, n_paths=200)
        plans = {i: Plan("switch_now", [Sale(0, excess(p, h, target))]) for i, h in enumerate(p.current_portfolio)}
        spec, hcost = build_spec(p, self.products, ctx.order, target, plans, ctx.years)
        return spec, hcost

    def test_basis_equal_to_value_means_no_tax(self):
        spec, hcost = self._switch_cost([{"product_id": "TFUND", "value": 400000, "cost_basis": 400000,
                                          "account": "taxable"}])
        self.assertAlmostEqual(hcost[0]["tax"], 0.0, places=6)
        self.assertAlmostEqual(spec.tax_now, 0.0, places=6)
        self.assertEqual(incremental_tax(persona([]), 0)["total"], 0.0)

    def test_ira_sale_is_tax_free(self):
        for acct in ("trad_ira", "trad_401k", "roth"):
            with self.subTest(account=acct):
                spec, hcost = self._switch_cost([{"product_id": "TFUND", "value": 400000, "cost_basis": 50000,
                                                  "account": acct}])
                self.assertEqual(hcost[0]["tax"], 0.0)
                self.assertEqual(spec.tax_now, 0.0)

    def test_gain_in_taxable_is_taxed(self):
        _, hcost = self._switch_cost([{"product_id": "TFUND", "value": 400000, "cost_basis": 100000,
                                       "account": "taxable"}])
        self.assertGreater(hcost[0]["tax"], 0.0)

    def test_higher_exit_fee_never_raises_benefit(self):
        benefits = []
        for fee in (0.0, 0.01, 0.03, 0.06):
            f = dict(FUND, id="XFUND", exit_charge=fee)
            products, overrides = universe([f])
            p = persona([{"product_id": "XFUND", "value": 400000, "cost_basis": 400000, "account": "trad_ira"},
                         {"product_id": "EQ", "value": 100000, "cost_basis": 100000, "account": "taxable"}])
            ctx = make_context(p, products, overrides, {"EQ": 1.0}, n_paths=500, seed=5)
            led = ledger_for_holding(ctx, 0)
            switch = next(o for o in led["options"] if o["kind"] == "switch_now")
            benefits.append(switch["benefit"])
        for a, b in zip(benefits, benefits[1:]):
            self.assertLessEqual(b, a + 1e-6, f"benefit rose with a higher exit fee: {benefits}")

    def test_wash_sale_disallows_the_loss(self):
        h = Holding("TFUND", 100000, 150000, "taxable")
        self.assertIsNotNone(wash_sale_blocked(h, "TFUND", [h], buys_product=True))
        self.assertIsNone(wash_sale_blocked(h, "TFUND", [h], buys_product=False))
        recent = Holding("TFUND", 10000, 9000, "taxable", lots=[{"value": 10000, "basis": 9000, "acquired": "2026-11-15"}])
        self.assertIsNotNone(wash_sale_blocked(h, "TFUND", [h, recent], buys_product=False))
        # a loss sale of a fund the plan also buys gets no tax benefit
        _, hc_wash = self._switch_cost([{"product_id": "TFUND", "value": 100000, "cost_basis": 150000,
                                         "account": "taxable"}, {"product_id": "EQ", "value": 300000,
                                         "cost_basis": 100000, "account": "taxable"}], target={"EQ": 0.8, "TFUND": 0.2})
        self.assertGreaterEqual(hc_wash[0]["tax"], 0.0)

    def test_lots_sold_highest_basis_first(self):
        lots = [Lot(100, 20), Lot(100, 130), Lot(100, 90)]
        self.assertEqual(sale_order(lots), [1, 2, 0])

    def test_1035_exchange_is_tax_free_but_pays_surrender(self):
        va = {"id": "NQVA", "name": "Non-qualified VA", "category": "Annuities & insurance", "vehicle": "Variable annuity",
              "representative_fund": "test", "asset_class": "balanced", "tax_class": "annuity", "expense_ratio": 0.022,
              "exit_charge": 0.05, "surrender_schedule": [0.07, 0.06, 0.05, 0.0], "open_to_new_money": False,
              "single_commodity": False, "assumptions": {"method": "jpm", "blend": {"us_large_cap": 0.6, "us_aggregate": 0.4}},
              "source": "test"}
        products, overrides = universe([va])
        p = persona([{"product_id": "NQVA", "value": 200000, "cost_basis": 120000, "account": "taxable",
                      "contract_year": 3}])
        ctx = make_context(p, products, overrides, {"EQ": 0.6, "BD": 0.4}, n_paths=300)
        led = ledger_for_holding(ctx, 0)
        kinds = {o["kind"]: o for o in led["options"]}
        self.assertIn("exchange_1035", kinds)
        self.assertEqual(kinds["exchange_1035"]["cost"]["tax"], 0.0)
        self.assertAlmostEqual(kinds["exchange_1035"]["cost"]["exit"], 200000 * 0.05, places=6)
        self.assertGreater(kinds["switch_now"]["cost"]["tax"], 0.0)  # surrender: the gain is ordinary income
        self.assertIn("delay", kinds)

    def test_annuitised_contract_cannot_move(self):
        p = persona([{"product_id": "SPIA", "value": 100000, "cost_basis": 100000, "account": "taxable"},
                     {"product_id": "EQ", "value": 200000, "cost_basis": 200000, "account": "taxable"}])
        ctx = make_context(p, self.products, self.overrides, {"EQ": 1.0}, n_paths=200)
        led = ledger_for_holding(ctx, 0)
        self.assertEqual(led["verdict"], "not_allowed")
        self.assertEqual([o["kind"] for o in led["options"] if o.get("allowed")], ["retain"])


if __name__ == "__main__":
    unittest.main()
