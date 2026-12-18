"""Tests for the rule-based house models, glide paths and sticky asset location.

Run from the repo root:  python3 -m unittest tests.test_step3_extras -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from build_house_models import model_persona  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix, evaluate, make_shocks  # noqa: E402
from frontier import _prepare, _satisfies  # noqa: E402
from location import account_targets, locate  # noqa: E402
from models import Candidate, persona_from_dict  # noqa: E402
from optimizer import base_policy, label_for, plan_list  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from risk import PROFILES, apply_risk_profile  # noqa: E402


class Step3ExtrasTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, ov, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, ov)
        cls.persona = persona_from_dict(json.loads((ROOT / "data/persona.json").read_text()))
        apply_risk_profile(cls.persona)
        cls.models = json.loads((ROOT / "data/house_models.json").read_text())["models"]

    def test_house_models_are_rule_based_and_meet_every_rule(self):
        self.assertEqual([m["level"] for m in self.models], [1, 2, 3, 4, 5])
        policy = json.loads((ROOT / "data/policy.json").read_text())
        for m in self.models:
            self.assertIn("rule-based", m["method"])
            lo, hi = PROFILES[m["level"] - 1][3]
            self.assertAlmostEqual(m["equity_share"], (lo + hi) / 2, places=2)
            f, _, _, _ = _prepare(model_persona(m["level"]), self.products, self.order, self.corr, policy)
            w = np.array([m["weights"].get(p, 0.0) for p in self.order])
            self.assertTrue(_satisfies(w, f["bounds"], f["cons"], 1e-9), f"house model {m['level']} breaks a rule")

    def test_equity_rises_with_risk_level(self):
        eq = [m["equity_share"] for m in self.models]
        self.assertEqual(eq, sorted(eq))

    def test_sticky_location_keeps_costly_holdings_in_place(self):
        # the reference client holds a variable annuity (surrender charge) in the IRA and EQ with a gain in taxable
        w = {"EQ": 0.30, "BD": 0.30, "VA": 0.20, "INTL": 0.20}
        loc = locate(w, self.persona, self.products)
        self.assertAlmostEqual(loc["accounts"]["trad_ira"]["holdings"].get("VA", 0.0), 140000.0, delta=1.0)
        self.assertAlmostEqual(loc["accounts"]["taxable"]["holdings"].get("EQ", 0.0), 120000.0, delta=1.0)
        self.assertTrue(loc["within_tolerance"])
        at = account_targets(w, self.persona, self.products)
        for a, mix in at.items():
            self.assertAlmostEqual(sum(mix.values()), 1.0, places=6, msg=a)

    def test_glide_labels_are_unique_and_the_mix_reaches_its_end(self):
        start = {"EQ": 0.6, "BD": 0.4}
        end = {"EQ": 0.3, "BD": 0.7}
        g = {"end_weights": end, "years": 5}
        self.assertNotEqual(label_for(start, self.order), label_for(start, self.order, g))
        plans = plan_list(self.persona, self.products, [start, start], True, [None, g])
        labels = [c.label for c in plans]
        self.assertEqual(len(labels), len(set(labels)), "plan labels must be unique")
        glide_plan = next(c for c in plans if c.glide)
        fixed_plan = next(c for c in plans if not c.is_ci and not c.glide and c.policy == glide_plan.policy)
        shocks = make_shocks(len(self.order), self.persona.horizon_age - self.persona.age, 200, seed=3, corr=self.corr)
        r_g, p_g = evaluate(self.persona, self.products, glide_plan, shocks, self.order, self.corr)
        r_f, p_f = evaluate(self.persona, self.products, fixed_plan, shocks, self.order, self.corr)
        # same start, same paths: the first year is identical, later years differ as the mix de-risks
        self.assertAlmostEqual(float(np.median(p_g[:, 0])), float(np.median(p_f[:, 0])), delta=1.0)
        self.assertNotAlmostEqual(float(np.std(p_g[:, -1])), float(np.std(p_f[:, -1])), delta=1.0)


if __name__ == "__main__":
    unittest.main()
