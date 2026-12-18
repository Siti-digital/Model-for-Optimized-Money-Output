"""Tests for the scenario "stochastic_cma" (src/scenarios_cma.py).

Run from the repo root:  python3 -m unittest tests.test_stochastic_cma -v
"""
from __future__ import annotations

import json
import sys
import unittest
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_cma, load_universe  # noqa: E402
from pipeline_trace import build_trace, persona_from_dict, products_from_list  # noqa: E402
from scenarios_cma import S_FLOOR, build_anchors, class_correlation, draw_class_mu  # noqa: E402


def _run(seed: int, scenario: str = "stochastic_cma", n_paths: int = 300):
    persona = json.loads((ROOT / "data" / "persona.json").read_text())
    persona.pop("_note", None)
    prods, ov, market = load_universe()
    return build_trace(persona_from_dict(persona), products_from_list(prods), n_paths=n_paths, seed=seed,
                       correlations=ov, market=market, n_mixes=2, scenario=scenario)


class StochasticCMA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a1, cls.a2, cls.b = _run(7), _run(7), _run(8)
        cls.base = _run(7, "base")

    def test_same_seed_reproduces_exactly(self):
        s1, s2 = self.a1["scenario"], self.a2["scenario"]
        self.assertEqual(s1["verdict"], s2["verdict"])
        self.assertEqual(s1["plans"], s2["plans"])

    def test_different_seed_differs(self):
        v1 = self.a1["scenario"]["verdict"]["recommended_beats_ci"]["probability"]
        v2 = self.b["scenario"]["verdict"]["recommended_beats_ci"]["probability"]
        self.assertNotEqual(v1, v2)
        self.assertNotEqual(self.a1["scenario"]["plans"]["recommended"]["bands"],
                            self.b["scenario"]["plans"]["recommended"]["bands"])

    def test_base_scenario_unchanged_by_the_option(self):
        self.assertEqual(self.base["scenario"], {"mode": "base"})
        best = self.base["recommendation"]["best_id"]
        self.assertEqual(self.base["recommendation"]["best_id"], self.a1["recommendation"]["best_id"])
        self.assertEqual(self.base["engine"][best]["median_at"], self.a1["engine"][best]["median_at"])

    def test_bands_are_ordered(self):
        for plan in self.a1["scenario"]["plans"].values():
            b = plan["bands"]
            self.assertTrue(b["p10"] <= b["p25"] <= b["p50"] <= b["p75"] <= b["p90"])

    def test_anchors_equal_across_firm_medians(self):
        cma = load_cma()
        an = build_anchors(cma)
        by = defaultdict(list)
        for c in an["conversions"]:
            by[c["class"]].append(c["converted"])
        for k, row in an["classes"].items():
            if not row.get("anchored_to"):  # J.P. Morgan-only classes are anchored to a well-covered class instead
                self.assertAlmostEqual(row["anchor"], float(np.median(by[k])), places=4, msg=k)
            # the base run uses the same consensus number
            self.assertAlmostEqual(row["anchor"], cma["asset_classes"][k]["arithmetic"], places=5, msg=k)
            self.assertEqual(row["n_firms"], len(by[k]))
        # every class has J.P. Morgan; the registry must give some classes 3+ firms
        self.assertTrue(any(r["n_firms"] >= 3 for r in an["classes"].values()))

    def test_conversion_rules(self):
        cma = load_cma(basis="jpm")
        prov = [{"provider": "Nominal Co", "real_or_nominal": "nominal",
                 "asset_classes": {"us_large_cap": {"compound": 0.06, "volatility": 0.2}}},
                {"provider": "Real Co", "real_or_nominal": "real",
                 "asset_classes": {"us_large_cap": {"compound": 0.03}}}]
        an = build_anchors(cma, prov)
        conv = {c["firm"]: c for c in an["conversions"] if c["class"] == "us_large_cap"}
        self.assertAlmostEqual(conv["Nominal Co"]["converted"], 0.06 + 0.2 ** 2 / 2, places=5)
        sig = cma["asset_classes"]["us_large_cap"]["volatility"]
        self.assertAlmostEqual(conv["Real Co"]["converted"], (1.03) * (1 + cma["inflation"]["compound"]) - 1 + sig ** 2 / 2,
                               places=5)  # real and inflation compound (Fisher)

    def test_floor_and_fallback(self):
        cma = load_cma(basis="jpm")
        # three firms that agree exactly -> raw std 0 -> floor
        same = [{"provider": f"F{i}", "real_or_nominal": "nominal",
                 "asset_classes": {"us_large_cap": {"compound": 0.06, "arithmetic": 0.0777}}} for i in range(2)]
        for p in same:
            p["asset_classes"]["us_large_cap"]["arithmetic"] = cma["asset_classes"]["us_large_cap"]["arithmetic"]
        an = build_anchors(cma, same)
        row = an["classes"]["us_large_cap"]
        self.assertEqual(row["n_firms"], 3)
        self.assertAlmostEqual(row["s"], S_FLOOR)
        self.assertTrue(row["floor_applied"])
        # classes with fewer than 3 firms get max(floor, median s of the classes with 3+)
        lone = an["classes"]["us_cash"] if an["classes"]["us_cash"]["n_firms"] < 3 else an["classes"]["gold"]
        an2 = build_anchors(cma)
        for k, r in an2["classes"].items():
            self.assertGreaterEqual(r["s"], S_FLOOR - 1e-12, k)
            if r["n_firms"] < 3:
                self.assertAlmostEqual(r["s"], an2["fallback_s"])
        self.assertIsNotNone(lone)

    def test_draws_follow_anchor_and_seed(self):
        cma = load_cma()
        an = build_anchors(cma)
        classes = list(cma["asset_classes"])
        corr = class_correlation(cma, classes)
        d1 = draw_class_mu(an, corr, classes, 4000, 3)
        d2 = draw_class_mu(an, corr, classes, 4000, 3)
        self.assertTrue(np.array_equal(d1, d2))
        k = classes.index("us_large_cap")
        self.assertAlmostEqual(d1[:, k].mean(), an["classes"]["us_large_cap"]["anchor"], delta=0.004)
        self.assertAlmostEqual(d1[:, k].std(), an["classes"]["us_large_cap"]["s"], delta=0.004)


if __name__ == "__main__":
    unittest.main()
