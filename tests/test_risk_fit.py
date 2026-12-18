"""Tests for choosing among statistically tied plans by the client's own risk level (evaluator tie_break="risk_fit"),
the scope of a change and the gain split. These close weaknesses found by the independent evaluation (evaluation/):
the cheapest-tied-plan rule put every moderate client at the top of the risk band.

Run from the repo root:  python3 -m unittest tests.test_risk_fit -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from evaluator import EvalConfig, evaluate_all, risk_fit, turnover  # noqa: E402
from models import Candidate, EngineResult, Policy  # noqa: E402
from test_evaluator import N, fake, reference  # noqa: E402

CI_W = {"EQ": 0.4, "BD": 0.6}


def with_policy(plan, **pol):
    """The same plan under different retirement choices (a different Policy) - e.g. today's mix, new claiming age."""
    r, paths = plan
    c = r.candidate
    r.candidate = Candidate(c.label, c.weights, Policy(**pol), is_ci=c.is_ci, mix=c.mix)
    return r, paths


class RiskFitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = reference()
        rng = np.random.default_rng(7)
        cls.base = rng.lognormal(mean=13.5, sigma=0.6, size=N)
        cls.rng = rng

    def products(self):
        from cma import load_universe
        from pipeline_trace import products_from_list
        items, _, _ = load_universe()
        return products_from_list(items)

    def run_eval(self, plans, curve=None, **cfg):
        results = [r for r, _ in plans]
        paths = {r.candidate.label: p for r, p in plans}
        return evaluate_all(self.p, self.products(), results, paths, "CI", EvalConfig.from_dict(cfg),
                            risk_curve_mixes=curve)

    def test_fit_finds_the_peak(self):
        pts = [(v, 100 - 2000 * (v - 0.10) ** 2) for v in (0.08, 0.09, 0.10, 0.11, 0.12)]
        self.assertAlmostEqual(risk_fit(pts)["target_volatility"], 0.10, places=4)
        falling = [(v, 100 - 50 * v) for v in (0.08, 0.10, 0.12)]
        self.assertAlmostEqual(risk_fit(falling)["target_volatility"], 0.08)  # not concave: the better end
        self.assertIsNone(risk_fit([(0.1, 1.0), (0.11, 2.0)]))  # too few points

    def test_tied_plans_go_to_the_clients_risk_level_not_the_cheapest(self):
        """Three frontier mixes tied within noise; the curve peaks at the middle one. The old rule took the
        cheapest (the riskiest, F3); the new one takes F2."""
        n = lambda: self.base * self.rng.normal(0, 0.05, size=N)  # noqa: E731
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights=CI_W),
                 fake(self.p, "F1", self.base * 0.999 + n(), switching=900.0, vol=0.08),
                 fake(self.p, "F2", self.base * 1.000 + n(), switching=900.0, vol=0.10),
                 fake(self.p, "F3", self.base * 0.999 + n(), switching=300.0, vol=0.12)]
        _, old = self.run_eval(plans, tie_break="switching_cost")
        self.assertEqual(old["winner_label"], "F3")
        _, new = self.run_eval(plans, curve={"F1", "F2", "F3"})
        self.assertGreater(new["n_tied"], 1)
        self.assertEqual(new["winner_label"], "F2")
        self.assertAlmostEqual(new["risk_fit"]["target_volatility"], 0.10, delta=0.01)
        self.assertIn("risk level", new["reason"])

    def test_tied_current_investments_are_kept(self):
        """Today's mix with new retirement choices ties with a new mix: keep the investments; the verdict says only
        the retirement choices change, and the whole gain comes from them."""
        n = lambda: self.rng.normal(0, 1500, size=N)  # noqa: E731
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights=CI_W),
                 with_policy(fake(self.p, "CI new choices", self.base + n(), is_ci=True, weights=CI_W),
                             ss_claim_age=70),
                 fake(self.p, "F1", self.base + n(), switching=200.0, vol=0.09)]
        _, s = self.run_eval(plans, curve={"F1"})
        self.assertEqual(s["verdict"], "switch")
        self.assertEqual(s["winner_label"], "CI new choices")
        self.assertEqual(s["scope"], "retirement_choices")
        self.assertTrue(s["reason"].startswith("Keep today's investments"))
        g = s["gain_split"]
        self.assertEqual(g["keep_investments_label"], "CI new choices")
        self.assertAlmostEqual(g["from_retirement_choices"] + g["from_investments"], g["total"], places=6)
        self.assertAlmostEqual(g["from_investments"], 0.0, places=6)

    def test_turnover(self):
        self.assertAlmostEqual(turnover({"EQ": 0.6, "BD": 0.4}, {"EQ": 0.4, "BD": 0.6}), 0.2)
        self.assertAlmostEqual(turnover({"EQ": 1.0}, {"BD": 1.0}), 1.0)


if __name__ == "__main__":
    unittest.main()
