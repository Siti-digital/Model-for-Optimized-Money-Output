"""Tests for step 3, the unified candidate grid (src/candidates.py).

Run from the repo root:  python3 -m unittest tests.test_candidates -v
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from candidates import TYPES, build_candidates, neighbour_levels  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix  # noqa: E402
from evaluator import exposures  # noqa: E402
from frontier import load_policy, model_eligible  # noqa: E402
from models import persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from risk import apply_risk_profile  # noqa: E402

EPS = 1e-6


def _reference_persona_dict():
    d = json.loads((ROOT / "data" / "persona.json").read_text())
    d.pop("_note", None)
    return d


class CandidateGridTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, overrides, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, overrides)
        cls.policy = load_policy()
        cls.persona = persona_from_dict(_reference_persona_dict())
        apply_risk_profile(cls.persona)
        cls.rows, cls.info = build_candidates(cls.persona, cls.products, cls.order, cls.corr)

    # ---------------------------------------------------------------- structure

    def test_ci_always_first(self):
        self.assertEqual(self.rows[0]["id"], "CI")
        self.assertEqual(self.rows[0]["type"], "CI")
        self.assertEqual(sum(r["type"] == "CI" for r in self.rows), 1)

    def test_seven_frontier_mixes_and_three_house_models(self):
        self.assertEqual(sum(r["type"] == "frontier" for r in self.rows), 7)
        house = [r for r in self.rows if r["type"] == "house"]
        self.assertEqual([r["level"] for r in house], neighbour_levels(self.info["level"]))

    def test_table_columns(self):
        for r in self.rows:
            for k in ("id", "type", "weights", "expected_return", "volatility"):
                self.assertIn(k, r)
            self.assertIn(r["type"], TYPES)

    # ---------------------------------------------------------------- weights

    def test_weights_sum_to_one_and_non_negative(self):
        for r in self.rows:
            with self.subTest(candidate=r["id"]):
                self.assertAlmostEqual(sum(r["weights"].values()), 1.0, delta=EPS)
                self.assertTrue(all(v >= -EPS for v in r["weights"].values()))

    def test_expected_return_is_after_fees_before_tax(self):
        for r in self.rows:
            with self.subTest(candidate=r["id"]):
                want = sum(w * (self.products[p].expected_return - self.products[p].expense_ratio)
                           for p, w in r["weights"].items())
                self.assertAlmostEqual(r["expected_return"], want, places=10)

    # ---------------------------------------------------------------- policy caps

    def _check_policy(self, r, level):
        pol = self.policy
        w = r["weights"]
        core = set(pol["core"]["ids"])
        for p, v in w.items():
            self.assertTrue(model_eligible(self.products[p]), f"{p} is not buyable into a model")
            cap = pol["core"]["max_weight"] if p in core else pol["satellite_max_weight"]
            self.assertLessEqual(v, cap + EPS, f"{p} {v:.2%} > {cap:.0%}")
            self.assertGreaterEqual(v, pol["min_position"] - EPS, f"{p} {v:.2%} below the minimum position")
            self.assertNotIn(self.products[p].category, pol["excluded_categories"]["list"])
        self.assertGreaterEqual(sum(v for p, v in w.items() if p in core), pol["core"]["min_total"] - EPS)
        self.assertLessEqual(sum(v for p, v in w.items() if p not in core), pol["satellite_total_max"] + EPS)
        for cat, cap in pol["category_caps"].items():
            self.assertLessEqual(sum(v for p, v in w.items() if self.products[p].category == cat), cap + EPS, cat)
        for cat, min_level in pol["category_min_risk_level"].items():
            if not cat.startswith("_") and level < min_level:
                self.assertEqual(sum(v for p, v in w.items() if self.products[p].category == cat), 0.0, cat)
        eq = exposures(w, self.products)["equity"]
        intl = sum(v for p, v in w.items() if self.products[p].category == "International equity")
        band = pol["international_share_of_equity"]
        if eq > 0:
            self.assertGreaterEqual(intl, band["min"] * eq - EPS)
            self.assertLessEqual(intl, band["max"] * eq + EPS)

    def test_frontier_mixes_respect_policy_caps(self):
        for r in self.rows:
            if r["type"] == "frontier":
                with self.subTest(candidate=r["id"]):
                    self._check_policy(r, self.info["level"])
                    # munis are excluded for this persona (taxable share below the policy threshold)
                    self.assertFalse(any(self.products[p].tax_class == "muni" for p in r["weights"]))

    def test_house_models_respect_policy_caps(self):
        for r in self.rows:
            if r["type"] == "house" and not r.get("skipped"):
                with self.subTest(candidate=r["id"]):
                    self._check_policy(r, r["level"])

    def test_frontier_mixes_respect_client_limits(self):
        p = self.persona
        for r in self.rows:
            if r["type"] == "frontier":
                with self.subTest(candidate=r["id"]):
                    x = exposures(r["weights"], self.products)
                    self.assertLessEqual(r["volatility"], p.max_volatility + EPS)
                    self.assertGreaterEqual(x["equity"], p.equity_min - EPS)
                    self.assertLessEqual(x["equity"], p.equity_max + EPS)
                    self.assertLessEqual(x["commodity"], p.max_commodity_weight + EPS)
                    self.assertLessEqual(x["gold"], p.max_gold_weight + EPS)
                    self.assertLessEqual(x["single_commodity"], p.max_single_commodity_weight + EPS)

    def test_frontier_is_ordered_by_risk_and_return(self):
        f = [r for r in self.rows if r["type"] == "frontier"]
        vols = [r["volatility"] for r in f]
        rets = [r["expected_return"] for r in f]
        self.assertEqual(vols, sorted(vols))
        self.assertEqual(rets, sorted(rets))

    # ---------------------------------------------------------------- PI and neighbours

    def test_pi_is_added_when_given(self):
        d = _reference_persona_dict()
        d["proposed_portfolio"] = {"EQ": 0.6, "BD": 0.4}
        persona = persona_from_dict(d)
        apply_risk_profile(persona)
        rows, _ = build_candidates(persona, self.products, self.order, self.corr, n_frontier=3)
        self.assertEqual([r["id"] for r in rows[:2]], ["CI", "PI"])
        self.assertAlmostEqual(sum(rows[1]["weights"].values()), 1.0, delta=EPS)

    def test_pi_weights_must_sum_to_one(self):
        d = _reference_persona_dict()
        d["proposed_portfolio"] = {"EQ": 0.6, "BD": 0.3}
        persona = persona_from_dict(d)
        apply_risk_profile(persona)
        with self.assertRaises(ValueError):
            build_candidates(persona, self.products, self.order, self.corr, n_frontier=3)

    def test_neighbour_levels(self):
        self.assertEqual(neighbour_levels(1), [1, 2, 3])
        self.assertEqual(neighbour_levels(3), [2, 3, 4])
        self.assertEqual(neighbour_levels(5), [3, 4, 5])


if __name__ == "__main__":
    unittest.main()
