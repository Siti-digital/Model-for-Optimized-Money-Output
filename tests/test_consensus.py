"""Tests for the multi-firm consensus market assumptions (src/cma.py consensus_cma).

Run from the repo root:  python3 -m unittest tests.test_consensus -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import MIN_FIRMS, consensus_cma, load_cma, load_universe  # noqa: E402


def firm(name, real=False, **classes):
    return {"provider": name, "real_or_nominal": "real" if real else "nominal", "asset_classes": classes}


class ConsensusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = load_cma(basis="jpm")

    def test_return_is_median_after_conversion(self):
        lc = self.raw["asset_classes"]["us_large_cap"]
        infl = self.raw["inflation"]["compound"]
        prov = [firm("A", us_large_cap={"compound": 0.05, "volatility": 0.16}),
                firm("B", us_large_cap={"compound": 0.06, "volatility": 0.15}),
                firm("C", real=True, us_large_cap={"compound": -0.01})]
        c = consensus_cma(self.raw, prov)["asset_classes"]["us_large_cap"]
        conv = sorted([lc["arithmetic"], 0.05 + 0.16 ** 2 / 2, 0.06 + 0.15 ** 2 / 2,
                       (1 - 0.01) * (1 + infl) - 1 + lc["volatility"] ** 2 / 2])
        self.assertAlmostEqual(c["arithmetic"], (conv[1] + conv[2]) / 2, places=6)
        self.assertEqual(c["consensus"]["n_firms"], 4)
        self.assertFalse(c["consensus"]["low_confidence"])

    def test_one_outlier_barely_moves_the_median(self):
        prov = [firm(n, us_large_cap={"arithmetic": 0.08, "compound": 0.065}) for n in "ABC"]
        a = consensus_cma(self.raw, prov)["asset_classes"]["us_large_cap"]["arithmetic"]
        b = consensus_cma(self.raw, prov + [firm("X", us_large_cap={"arithmetic": -0.5, "compound": -0.5})])
        self.assertAlmostEqual(b["asset_classes"]["us_large_cap"]["arithmetic"], 0.08, places=6)
        self.assertAlmostEqual(a, 0.08, places=6)

    def test_volatility_needs_min_firms(self):
        lc = self.raw["asset_classes"]["us_large_cap"]
        two = [firm("A", us_large_cap={"compound": 0.06, "volatility": 0.30})]
        c = consensus_cma(self.raw, two)["asset_classes"]["us_large_cap"]
        self.assertEqual(c["volatility"], round(lc["volatility"], 6))  # 2 firms publish: J.P. Morgan kept
        three = two + [firm("B", us_large_cap={"compound": 0.06, "volatility": 0.10})]
        c = consensus_cma(self.raw, three)["asset_classes"]["us_large_cap"]
        self.assertAlmostEqual(c["volatility"], sorted([0.30, 0.10, lc["volatility"]])[1], places=6)
        self.assertAlmostEqual(c["compound"], c["arithmetic"] - c["volatility"] ** 2 / 2, places=6)

    def test_correlations_untouched_and_jpm_kept(self):
        c = load_cma()
        self.assertEqual(c["correlations"], self.raw["correlations"])
        for k, v in c["asset_classes"].items():
            self.assertEqual(v["jpm"]["arithmetic"], self.raw["asset_classes"][k]["arithmetic"])
            self.assertEqual(v["consensus"]["low_confidence"], v["consensus"]["n_firms"] < MIN_FIRMS)
            if v["consensus"]["n_firms"] == 1:
                jpm = self.raw["asset_classes"][k]["arithmetic"]
                a = v["consensus"].get("anchor")
                if a is None:  # no well-covered class correlated enough: J.P. Morgan's number unchanged
                    self.assertAlmostEqual(v["arithmetic"], jpm, places=6)
                    continue
                # only J.P. Morgan: its premium over the anchor class is kept (scaled by beta), not its level
                anc = c["asset_classes"][a["class"]]
                self.assertGreaterEqual(a["corr"], 0.5)
                self.assertGreaterEqual(c["asset_classes"][a["class"]]["consensus"]["n_firms"], MIN_FIRMS)
                self.assertAlmostEqual(v["arithmetic"] - jpm,
                                       a["beta"] * (anc["arithmetic"] - anc["jpm"]["arithmetic"]), places=4)
        # J.P. Morgan's own value premium over U.S. large cap survives the consensus (it is not doubled)
        ac = c["asset_classes"]
        jp = self.raw["asset_classes"]["us_equity_value_factor"]["arithmetic"] - \
            self.raw["asset_classes"]["us_large_cap"]["arithmetic"]
        self.assertLess(ac["us_equity_value_factor"]["arithmetic"] - ac["us_large_cap"]["arithmetic"], jp + 0.005)

    def test_universe_basis_switch(self):
        cons, _, s1 = load_universe(basis="consensus")
        jpm, _, s2 = load_universe(basis="jpm")
        self.assertEqual((s1["basis"], s2["basis"]), ("consensus", "jpm"))
        a = {p["id"]: p["expected_return"] for p in cons}
        b = {p["id"]: p["expected_return"] for p in jpm}
        self.assertNotEqual(a["EQ"], b["EQ"])


if __name__ == "__main__":
    unittest.main()
