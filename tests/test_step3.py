"""Tests for the robust step 3: resampled frontier (B), stability test (C), transition-aware frontier (A).

Run from the repo root:  python3 -m unittest tests.test_step3 -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import frontier as F  # noqa: E402
import robust as R  # noqa: E402
import transition_frontier as T  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix  # noqa: E402
from models import persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from risk import apply_risk_profile  # noqa: E402
from transition.costs import incremental_tax  # noqa: E402


class Step3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, ov, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.persona = persona_from_dict(json.loads((ROOT / "data/persona.json").read_text()))
        apply_risk_profile(cls.persona)
        cls.corr = correlation_matrix(cls.products, cls.order, ov)
        cls.f, _, _, _ = F._prepare(cls.persona, cls.products, cls.order, cls.corr, None)
        cls.targets, _, _ = F.band_targets(cls.persona, cls.f, 3)

    # ---------------------------------------------------------------- B
    def test_resampled_mixes_keep_every_rule(self):
        ws, info = R.resampled_weights(self.f, self.products, self.order, self.targets, n_draws=8, seed=3)
        self.assertEqual(info["n_draws"], 8)
        for v, w in zip(self.targets, ws):
            self.assertIsNotNone(w)
            self.assertTrue(F._satisfies(w, self.f["bounds"], self.f["cons"], 1e-6), "a rule is broken")
            self.assertLessEqual(float(np.sqrt(w @ self.f["cov"] @ w)), v + 0.003)  # rounding margin
            held = w[w > 1e-9]
            self.assertTrue((held >= self.f["min_pos"] - 1e-9).all(), "position under the minimum")

    def test_resample_zero_is_the_plain_frontier(self):
        a, ia = F.efficient_mixes(self.persona, self.products, self.order, self.corr, n_mixes=3, resample=0)
        b = F.solve_targets(self.f, self.f["mu"], self.targets)
        self.assertEqual(ia["method"], "plain")
        for wa, wb in zip(a, b):
            vb = {p: float(x) for p, x in zip(self.order, wb) if x > 1e-9}
            self.assertEqual(set(wa), set(vb))
            for p in wa:
                self.assertAlmostEqual(wa[p], vb[p], places=9)

    def test_draws_are_centred_on_the_inputs(self):
        draws, _ = R.mu_draws(self.products, self.order, 400, seed=1)
        fees = np.array([self.products[p].expense_ratio for p in self.order])
        base = np.array([self.products[p].expected_return for p in self.order]) - fees
        se = draws.std(axis=0) / np.sqrt(len(draws))  # each product's standard error of the mean
        diff = np.abs(draws.mean(axis=0) - base)
        fixed = se < 1e-9  # contractual / single-provider products: no uncertainty, must equal the input exactly
        self.assertLess(float(diff[fixed].max(initial=0.0)), 1e-9)
        z = diff[~fixed] / se[~fixed]
        self.assertLess(float(z.max()), 4.5, "a product's draws are not centred on its expected return")

    # ---------------------------------------------------------------- C
    def test_turnover_metric(self):
        a, b = np.array([0.5, 0.5, 0.0]), np.array([0.0, 0.5, 0.5])
        self.assertAlmostEqual(R.turnover(a, a), 0.0)
        self.assertAlmostEqual(R.turnover(a, b), 0.5)
        self.assertAlmostEqual(R.turnover(np.array([1.0, 0, 0]), np.array([0, 1.0, 0])), 1.0)

    def test_stability_report_shape_and_determinism(self):
        s1 = R.stability(self.f, self.products, self.order, self.targets[:2], n_perturb=2, n_draws=4, seed=5)
        s2 = R.stability(self.f, self.products, self.order, self.targets[:2], n_perturb=2, n_draws=4, seed=5)
        for k in ("plain", "resampled"):
            self.assertGreaterEqual(s1[k]["mean_turnover"], 0.0)
            self.assertLessEqual(s1[k]["worst_turnover"], 1.0)
            self.assertEqual(s1[k]["mean_turnover"], s2[k]["mean_turnover"])  # same seed, same answer

    # ---------------------------------------------------------------- A
    def test_tax_curve_is_the_lower_convex_hull(self):
        widths, slopes, pts = T._gain_curve(self.persona, 60000.0)
        self.assertTrue((np.diff(slopes) >= -1e-12).all(), "slopes must be non-decreasing (convex)")
        knots = np.concatenate([[0.0], np.cumsum(widths)])
        vals = np.concatenate([[0.0], np.cumsum(widths * slopes)])
        for p in pts:
            hull = float(np.interp(p["gain"], knots, vals))
            self.assertLessEqual(hull, p["tax"] + 1e-6, "the surrogate never overstates the tax")
            if p["on_hull"]:
                self.assertAlmostEqual(hull, p["tax"], delta=1e-6)

    def test_transition_path_converges_to_the_target(self):
        target = F.solve_targets(self.f, self.f["mu"], [self.targets[1]])[0]
        tw = {p: float(x) for p, x in zip(self.order, target) if x > 1e-9}
        pos = float((self.targets[1] - self.targets[0]) / (self.targets[-1] - self.targets[0]))
        rows, info = T.transition_mixes(self.persona, self.products, self.order, self.corr,
                                        budgets=(0.0, 0.005, 0.05), band_positions=(pos,), targets={pos: tw})
        ok = [r for r in rows if r["weights"]]
        self.assertEqual(len(ok), 3)
        te = [r["tracking_error"] for r in ok]
        cost = [r["surrogate_cost"] for r in ok]
        self.assertTrue(all(te[i + 1] <= te[i] + 1e-4 for i in range(2)), f"tracking error must not grow: {te}")
        self.assertTrue(all(cost[i + 1] >= cost[i] - 1.0 for i in range(2)), f"cost must not fall: {cost}")
        self.assertLess(te[-1], 0.002, "a generous budget reaches the target")
        floor = list(info["cheapest_compliant_cost"].values())[0]
        self.assertGreaterEqual(min(cost) + 1.0, floor)
        for r in ok:
            self.assertTrue(r["rules_ok"])
            exact = T.exact_cost(self.persona, self.products, self.order, r["weights"])
            self.assertLess(abs(r["surrogate_cost"] - exact), 0.05 * max(exact, 1000.0),
                            f"cost model off: {r['surrogate_cost']:.0f} vs exact {exact:.0f}")

    def test_budget_below_the_floor_is_reported_not_faked(self):
        rows, info = T.transition_mixes(self.persona, self.products, self.order, self.corr, budgets=(0.0,),
                                        band_positions=(0.5,), above_floor=False)
        floor = list(info["cheapest_compliant_cost"].values())[0]
        if floor and floor > 1.0:
            self.assertIsNone(rows[0]["weights"])
            self.assertIn("cheapest", rows[0]["note"])


class Step3CalibrationTest(unittest.TestCase):
    """The transition cost model against step 5's exact ledger on calibration clients: mixed lots with a loss (C3),
    a locked income annuity (C6) and an all-taxable household (C8)."""

    def run_case(self, cid):
        case = json.loads((ROOT / "tests" / "calibration" / f"{cid}.json").read_text())
        items, ov, _ = load_universe(extra_products=case.get("products_extra", []))
        products = products_from_list(items)
        order = list(products)
        persona = persona_from_dict(case["persona"])
        apply_risk_profile(persona)
        corr = correlation_matrix(products, order, ov)
        f, _, _, _ = F._prepare(persona, products, order, corr, None)
        targets, lo, hi = F.band_targets(persona, f, 3)
        u = F.solve_targets(f, f["mu"], [targets[1]])[0]
        tw = {p: float(x) for p, x in zip(order, u) if x > 1e-9}
        rows, info = T.transition_mixes(persona, products, order, corr, budgets=(0.0, 0.01, 0.2),
                                        band_positions=(0.5,), targets={0.5: tw})
        return persona, products, order, rows, info, tw

    def check(self, cid):
        persona, products, order, rows, info, tw = self.run_case(cid)
        ok = [r for r in rows if r["weights"]]
        self.assertTrue(ok, f"{cid}: no transition mix")
        for r in ok:
            self.assertTrue(r["rules_ok"], f"{cid}: a rule is broken")
            exact = T.exact_cost(persona, products, order, r["weights"])
            self.assertLess(abs(r["surrogate_cost"] - exact), 0.02 * max(exact, 0.001 * persona.total_value),
                            f"{cid}: cost model {r['surrogate_cost']:.0f} vs exact {exact:.0f}")
        costs = [r["surrogate_cost"] for r in ok]
        self.assertTrue(all(costs[i + 1] >= costs[i] - 1.0 for i in range(len(costs) - 1)))
        self.assertLess(ok[-1]["tracking_error"], 0.003, f"{cid}: a 20% budget should reach the target")
        return rows, info

    def test_c3_loss_lots(self):
        self.check("C3")

    def test_c6_locked_annuity_is_kept_and_policy_applies_to_movable_money(self):
        rows, info = self.check("C6")
        self.assertLess(info["movable_share"], 1.0)

    def test_c8_all_taxable(self):
        rows, info = self.check("C8")
        floor = list(info["cheapest_compliant_cost"].values())[0]
        self.assertLess(floor, 1000.0, "selling bonds at cost and keeping the stock should be nearly free")


if __name__ == "__main__":
    unittest.main()
