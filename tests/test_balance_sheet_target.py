"""Step 7 tie-break: the household balance sheet's equity target (Merton share with bond-like guaranteed income)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import personas as pz  # noqa: E402
from balance_sheet import equity_target  # noqa: E402
from cma import load_universe  # noqa: E402
from evaluator import EvalConfig  # noqa: E402
from models import persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402


class EquityTargetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, _, _ = load_universe()
        cls.prods = products_from_list(items)

    def persona(self):
        d, _ = pz.load(None, set())
        return persona_from_dict(d)

    def test_formula(self):
        p = self.persona()
        t = equity_target(p, self.prods, 3.0)
        eq, cash = self.prods["EQ"], self.prods["CASH"]
        k = (eq.expected_return - cash.expected_return) / (3.0 * eq.volatility ** 2)
        self.assertAlmostEqual(t["k"], k)
        self.assertAlmostEqual(t["raw"], k * (t["portfolio"] + t["guaranteed_pv"]) / t["portfolio"])
        self.assertTrue(0.0 <= t["target"] <= 1.0)

    def test_more_guaranteed_income_means_more_equity_and_more_aversion_less(self):
        p = self.persona()
        base = equity_target(p, self.prods, 3.0)["raw"]
        p.social_security_fra_benefit *= 2
        self.assertGreater(equity_target(p, self.prods, 3.0)["raw"], base)
        self.assertLess(equity_target(p, self.prods, 5.0)["raw"], equity_target(p, self.prods, 3.0)["raw"])

    def test_config(self):
        self.assertEqual(EvalConfig().tie_break, "risk_fit")  # balance_sheet is an option (rejected as default, E5)
        self.assertEqual(EvalConfig.from_dict({"tie_break": "balance_sheet"}).tie_break, "balance_sheet")
        self.assertEqual(EvalConfig.from_dict({"materiality": 0.005}).materiality, 0.005)
        with self.assertRaises(ValueError):
            EvalConfig.from_dict({"materiality": 0.5})


if __name__ == "__main__":
    unittest.main()
