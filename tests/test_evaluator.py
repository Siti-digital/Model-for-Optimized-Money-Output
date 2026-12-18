"""Tests for the evaluator (src/evaluator.py).

Run from the repo root:  python3 -m unittest tests.test_evaluator -v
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
from evaluator import EvalConfig, evaluate_all  # noqa: E402
from models import Candidate, EngineResult, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from risk import apply_risk_profile  # noqa: E402

N = 2000
MIX = {"EQ": 0.55, "BD": 0.45}  # inside the Moderate profile's equity range


def reference(**kw):
    d = json.loads((ROOT / "data" / "persona.json").read_text())
    d.pop("_note", None)
    d.update(kw)
    p = persona_from_dict(d)
    apply_risk_profile(p)
    return p


def fake(persona, label, wealth, switching=0.0, vol=0.09, is_ci=False, fail_year=None, weights=None):
    """An EngineResult and its wealth paths, built directly (no simulation)."""
    eval_t = min(persona.evaluation_age, persona.horizon_age) - persona.age
    years = persona.horizon_age - persona.age
    paths = np.zeros((len(wealth), years + 1))
    paths[:, eval_t:] = np.asarray(wealth)[:, None]
    fy = np.full(len(wealth), years, dtype=int) if fail_year is None else np.asarray(fail_year)
    pol = Policy(ss_claim_age=persona.ss_claim_age)
    cand = Candidate(label, dict(weights or MIX), pol, is_ci=is_ci, mix=label)
    r = EngineResult(candidate=cand, switching_cost=switching, tax_cost=0.0, exit_cost=switching,
                     portfolio_volatility=vol, median_wealth_real={}, p10_wealth_real={},
                     success_probability=float(np.mean(fy >= years)),
                     extra={"eval_t": eval_t, "fail_year": fy, "ret_years_to_eval": 30,
                            "funded_to_eval": np.full(len(wealth), 60000.0 * 30)})
    return r, paths


class EvaluatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = reference()
        cls.rng = np.random.default_rng(1)
        cls.base = cls.rng.lognormal(mean=13.5, sigma=0.6, size=N)  # after-tax wealth at 90, per path

    def run_eval(self, plans, ci_label="CI", **cfg):
        results = [r for r, _ in plans]
        paths = {r.candidate.label: p for r, p in plans}
        return evaluate_all(self.p, {}, results, paths, ci_label, EvalConfig.from_dict(cfg)) if False else \
            evaluate_all(self.p, self.products(), results, paths, ci_label, EvalConfig.from_dict(cfg))

    _products = None

    @classmethod
    def products(cls):
        if cls._products is None:
            items, _, _ = load_universe()
            cls._products = products_from_list(items)
        return cls._products

    # ---------------------------------------------------------------- CI = PI

    def test_ci_wins_when_ci_equals_pi(self):
        """Run the real engine: a proposed portfolio identical to the current one must not beat it."""
        products = self.products()
        order = list(products)
        items, overrides, _ = load_universe()
        corr = correlation_matrix(products, order, overrides)
        p = reference(current_portfolio=[{"product_id": "EQ", "value": 420000, "cost_basis": 420000, "account": "taxable"},
                                         {"product_id": "BD", "value": 280000, "cost_basis": 280000, "account": "taxable"}])
        shocks = make_shocks(len(order), p.horizon_age - p.age, 1000, seed=3, corr=corr)
        pol = Policy(ss_claim_age=p.ss_claim_age)
        ci = Candidate("Current (CI)", p.current_weights(), pol, is_ci=True, mix="Current (CI)")
        pi = Candidate("PI", dict(p.current_weights()), pol, mix="PI")
        results, paths = [], {}
        for c in (ci, pi):
            r, w = evaluate(p, products, c, shocks, order, corr)
            results.append(r)
            paths[c.label] = w
        import engine
        if not engine.CI_DRIFT:  # with drift the CI is held as is and the PI is rebalanced: different strategies
            np.testing.assert_allclose(paths["PI"], paths["Current (CI)"])  # same plan, same paths
        order_out, summary = evaluate_all(p, products, results, paths, "Current (CI)")
        self.assertEqual(summary["verdict"], "retain")
        self.assertEqual(summary["winner_label"], "Current (CI)")
        self.assertEqual(order_out[0].result.candidate.label, "Current (CI)")

    # ---------------------------------------------------------------- dominance

    def test_dominated_plan_never_wins(self):
        """B is A minus $1,000 on every path but cheaper to switch and statistically tied: B must not win."""
        for tie_test in ("overlap", "paired"):
            with self.subTest(tie_test=tie_test):
                plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                         fake(self.p, "A", self.base, switching=8000.0),
                         fake(self.p, "B", self.base - 1000.0, switching=100.0)]
                order_out, summary = self.run_eval(plans, tie_test=tie_test)
                self.assertNotEqual(summary["winner_label"], "B")
                self.assertEqual(summary["winner_label"], "A")
                self.assertIn("dominated by A", next(x for x in order_out if x.result.candidate.label == "B").reasons)

    def test_noise_tie_picks_lower_switching_cost(self):
        """A and C are statistically indistinguishable (independent noise, same distribution): the cheaper wins."""
        noise = self.rng.normal(0, 2000, size=N)
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "A", self.base + noise, switching=9000.0),
                 fake(self.p, "C", self.base - noise, switching=500.0)]
        _, summary = self.run_eval(plans, tie_break="switching_cost")
        self.assertEqual(summary["winner_label"], "C")
        self.assertEqual(summary["verdict"], "switch")
        self.assertIsNotNone(summary["margin_vs_runner_up"])

    def test_default_tie_goes_to_the_leader(self):
        """Switching costs are already in the outcomes: by default the tied leader wins, not the cheapest."""
        noise = self.rng.normal(0, 2000, size=N)
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "A", self.base * 1.002 + noise, switching=9000.0),
                 fake(self.p, "C", self.base - noise, switching=500.0)]
        _, summary = self.run_eval(plans)
        ces = summary["ces"]
        self.assertEqual(summary["winner_label"], max(("A", "C"), key=lambda k: ces[k]))  # the leader, not the cheapest
        self.assertEqual(summary["metric"], "ce_spending")

    def test_mid_band_tie_goes_to_the_middle_of_the_stock_range(self):
        """Two tied plans, one at the bottom of the client's stock range and one in its middle: mid_band picks the
        middle one, the default picks by the risk fit."""
        rng = np.random.default_rng(11)
        n1, n2 = rng.normal(0, 30000, size=N), rng.normal(0, 30000, size=N)  # independent noise: a statistical tie
        lo, hi = self.p.equity_min, self.p.equity_max
        mid = 0.5 * (lo + hi)
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "LOW", self.base * 1.001 + n1, weights={"EQ": lo, "BD": 1 - lo}),
                 fake(self.p, "MID", self.base + n2, weights={"EQ": mid, "BD": 1 - mid})]
        _, s = self.run_eval(plans, tie_break="mid_band")
        self.assertEqual(set(s["tied_labels"]), {"LOW", "MID"})
        self.assertEqual(s["winner_label"], "MID")
        # a clearly better plan still wins under mid_band
        plans[1] = fake(self.p, "LOW", self.base * 1.5, weights={"EQ": lo, "BD": 1 - lo})
        _, s = self.run_eval(plans, tie_break="mid_band")
        self.assertEqual(s["winner_label"], "LOW")

    def test_small_safety_gap_is_noise_not_a_rejection(self):
        """A plan that fails on 5 more paths out of 2,000 than the CI (0.25 points) is not rejected."""
        years = self.p.horizon_age - self.p.age
        fy = np.where(np.arange(N) < 5, 10, years)
        plans = [fake(self.p, "CI", self.base, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "R", self.base * 1.5, fail_year=fy)]
        order_out, summary = self.run_eval(plans)
        self.assertEqual(summary["winner_label"], "R")
        # with no tolerance the same gap is significant and the plan is rejected
        _, s0 = self.run_eval(plans, success_tolerance=0.0)
        self.assertNotEqual(s0["winner_label"], "R")

    def test_glide_must_end_inside_the_age_band(self):
        from models import Candidate as Cd
        base_r, base_p = fake(self.p, "G", self.base * 1.5)
        ok = dict(years=10, end_weights={"EQ": 0.50, "BD": 0.50})
        bad = dict(years=10, end_weights={"EQ": 0.20, "BD": 0.80})
        ci = fake(self.p, "CI", self.base, is_ci=True, weights={"EQ": 0.4, "BD": 0.6})
        for glide, expect in ((ok, "G"), (bad, "CI")):
            base_r.candidate = Cd("G", dict(MIX), base_r.candidate.policy, glide=glide, mix="G")
            _, s = self.run_eval([ci, (base_r, base_p)])
            self.assertEqual(s["winner_label"], expect)

    # ---------------------------------------------------------------- filter and hurdle

    def test_plan_less_safe_than_ci_is_filtered(self):
        years = self.p.horizon_age - self.p.age
        fy = np.where(np.arange(N) < N * 0.1, 10, years)  # fails early in 10% of paths
        plans = [fake(self.p, "CI", self.base, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "R", self.base * 1.5, fail_year=fy)]
        order_out, summary = self.run_eval(plans)
        self.assertNotEqual(summary["winner_label"], "R")
        r = next(x for x in order_out if x.result.candidate.label == "R")
        self.assertFalse(r.feasible)

    def test_retain_hurdle(self):
        ci = fake(self.p, "CI", self.base, is_ci=True, weights={"EQ": 0.4, "BD": 0.6})
        small = fake(self.p, "S", self.base * 1.002)  # better on every path, but by far less than 2% of CES
        _, summary = self.run_eval([ci, small])
        self.assertEqual(summary["verdict"], "retain")
        self.assertEqual(summary["winner_label"], "CI")
        big = fake(self.p, "L", self.base * 1.6)
        _, summary = self.run_eval([ci, big])
        self.assertEqual(summary["verdict"], "switch")
        self.assertEqual(summary["winner_label"], "L")
        # the hurdle is configurable
        _, summary = self.run_eval([ci, big], hurdle=0.9)
        self.assertEqual(summary["verdict"], "retain")

    def test_output_has_winner_runner_up_and_band(self):
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "A", self.base * 1.3), fake(self.p, "B", self.base * 1.1)]
        _, s = self.run_eval(plans)
        self.assertEqual((s["winner_label"], s["runner_up_label"]), ("A", "B"))
        m = s["margin_vs_runner_up"]
        self.assertLessEqual(m["lo"], m["point"])
        self.assertLessEqual(m["point"], m["hi"])
        self.assertGreater(m["lo"], 0)
        self.assertTrue(s["reason"].endswith("."))
        self.assertNotIn("\n", s["reason"])

    def test_deterministic(self):
        plans = [fake(self.p, "CI", self.base * 0.7, is_ci=True, weights={"EQ": 0.4, "BD": 0.6}),
                 fake(self.p, "A", self.base * 1.3), fake(self.p, "B", self.base * 1.1)]
        _, s1 = self.run_eval(plans)
        _, s2 = self.run_eval(plans)
        self.assertEqual(json.dumps(s1, sort_keys=True, default=float), json.dumps(s2, sort_keys=True, default=float))


if __name__ == "__main__":
    unittest.main()
