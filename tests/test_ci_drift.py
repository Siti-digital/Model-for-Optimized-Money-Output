"""E18: today's portfolio is held as it is (weights drift, nothing is sold), proposals rebalance."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import engine  # noqa: E402
from cma import load_universe  # noqa: E402
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
import personas as pz  # noqa: E402


class CIDriftTest(unittest.TestCase):
    def setUp(self):
        self.saved = engine.CI_DRIFT

    def tearDown(self):
        engine.CI_DRIFT = self.saved

    def test_held_portfolio_realises_no_rebalancing_gains(self):
        items, ov, _ = load_universe()
        prods = products_from_list(items)
        order = list(prods)
        corr = engine.correlation_matrix(prods, order, ov)
        d, _ = pz.load("professional_40_ny_advisory", set())
        p = persona_from_dict(d)
        sh = engine.make_shocks(len(order), p.horizon_age - p.age, 300, seed=5, corr=corr)
        ci = Candidate("CI", p.current_weights(), Policy(ss_claim_age=p.ss_claim_age), is_ci=True, mix="CI")
        pi = Candidate("PI", dict(p.current_weights()), Policy(ss_claim_age=p.ss_claim_age), mix="PI")
        engine.CI_DRIFT = True
        r_ci, w_ci = engine.evaluate(p, prods, ci, sh, order, corr)
        r_pi, w_pi = engine.evaluate(p, prods, pi, sh, order, corr)
        self.assertEqual(r_ci.extra["rebalance_gains_median"], 0.0)
        self.assertGreater(r_pi.extra["rebalance_gains_median"], 0.0)  # the same holdings, rebalanced, do sell
        self.assertFalse(np.allclose(w_ci, w_pi))
        engine.CI_DRIFT = False
        r_off, _ = engine.evaluate(p, prods, ci, sh, order, corr)
        self.assertGreater(r_off.extra["rebalance_gains_median"], 0.0)  # without drift the CI is rebalanced


if __name__ == "__main__":
    unittest.main()
