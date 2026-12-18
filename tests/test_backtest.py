"""Tests for the back-test (src/backtest/).

Run from the repo root:  python3 -m unittest tests.test_backtest -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from backtest.core import BTConfig, metrics, simulate  # noqa: E402
from backtest.data import common_months, product_returns  # noqa: E402
from backtest.run import CSV_COLUMNS, backtest, write  # noqa: E402
from cma import load_universe  # noqa: E402
from models import persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402


def months(first_year=2010, n=150):
    out, y, m = [], first_year, 1
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + (m == 12), m % 12 + 1)
    return out


def persona(holdings):
    return persona_from_dict({"name": "bt", "age": 55, "retirement_age": 65, "horizon_age": 95,
                              "annual_spending_real": 50000, "inflation": 0.024, "max_volatility": 0.2,
                              "min_success_probability": 0.8, "filing_status": "married_joint", "state": "CA",
                              "state_tax_rate": 0.093, "annual_income": 150000, "current_portfolio": holdings})


class BacktestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, _, _ = load_universe()
        cls.raw = {p["id"]: p for p in items}
        cls.products = products_from_list(items)
        rng = np.random.default_rng(3)
        cls.M = months()
        cls.synth = {"EQ": dict(zip(cls.M, rng.normal(0.008, 0.045, len(cls.M)))),
                     "BD": dict(zip(cls.M, rng.normal(0.003, 0.012, len(cls.M))))}

    def test_every_buyable_product_has_history(self):
        # a product the engine may recommend must be back-testable (price history or a contractual rate)
        items, _, _ = load_universe()
        missing = [p["id"] for p in items if p.get("open_to_new_money", True)
                   and not product_returns(p)[0] and product_returns(p)[1]["source"] != "contractual rate"]
        self.assertEqual(missing, [], "run scripts/fetch_history.py --products " + " ".join(missing))

    def test_ci_equals_pi_gives_identical_backtests(self):
        # one account, so a PI with the CI's weights needs no trades (transition cost 0)
        p = persona([{"product_id": "EQ", "value": 600000, "cost_basis": 400000, "account": "taxable"},
                     {"product_id": "BD", "value": 400000, "cost_basis": 400000, "account": "taxable"}])
        w = p.current_weights()
        plans = [{"id": "CI", "type": "CI", "weights": w}, {"id": "PI", "type": "PI", "weights": dict(w)}]
        for override in (self.synth, None):  # synthetic data, then the real saved history
            with self.subTest(data="synthetic" if override else "history"):
                res = backtest(p, self.products, self.raw, plans, series_override=override)
                self.assertEqual(res["plans"][1]["t0_cost"], 0.0)
                for kind in ("trailing", "rolling"):
                    ci = [r for r in res[kind] if r["plan_id"] == "CI"]
                    pi = [r for r in res[kind] if r["plan_id"] == "PI"]
                    for a, b in zip(ci, pi):
                        for k, v in a.items():
                            if k in ("plan_id", "share_beating_ci", "break_even_month_median", "share_breaking_even",
                                     "break_even_month", "vs_ci_ending_wealth"):
                                continue
                            self.assertEqual(v, b[k], f"{kind} {a['window_years']}y {k}")
                    for b in pi:
                        if kind == "trailing" and b.get("available"):
                            self.assertEqual(b["vs_ci_ending_wealth"], 0.0)
                            self.assertEqual(b["break_even_month"], 0)

    def test_no_data_after_window_end_is_used(self):
        p = persona([{"product_id": "EQ", "value": 500000, "cost_basis": 300000, "account": "taxable"},
                     {"product_id": "BD", "value": 500000, "cost_basis": 500000, "account": "trad_ira"}])
        plans = [{"id": "CI", "type": "CI", "weights": p.current_weights()},
                 {"id": "PI", "type": "PI", "weights": {"EQ": 0.8, "BD": 0.2}}]
        end = self.M[120]
        clean = backtest(p, self.products, self.raw, plans, series_override=self.synth, end_month=end)
        poisoned = {k: {m: (v if m <= end else -0.9) for m, v in s.items()} for k, s in self.synth.items()}
        dirty = backtest(p, self.products, self.raw, plans, series_override=poisoned, end_month=end)
        self.assertEqual(clean["test_period"]["last_month"], end)
        self.assertEqual(json.dumps(clean["trailing"], sort_keys=True), json.dumps(dirty["trailing"], sort_keys=True))
        self.assertEqual(json.dumps(clean["rolling"], sort_keys=True), json.dumps(dirty["rolling"], sort_keys=True))

    def test_metrics_on_known_series(self):
        R = np.full((24, 1), 0.01)
        sim = simulate(np.array([1.0]), R, np.array([0.0]), np.array([0.0]), 0.0, 100.0, 0.0, 0.0, 1.0, 0.15)
        m = metrics(sim["wealth"], sim["net"], 100.0)
        self.assertAlmostEqual(m["annualised_return"], 1.01 ** 12 - 1, places=10)
        self.assertAlmostEqual(m["max_drawdown"], 0.0)
        self.assertAlmostEqual(m["downside_deviation"], 0.0)
        R2 = np.array([[0.10], [-0.5], [0.2]])
        sim2 = simulate(np.array([1.0]), R2, np.array([0.0]), np.array([0.0]), 0.0, 100.0, 0.0, 0.0, 1.0, 0.15)
        self.assertAlmostEqual(metrics(sim2["wealth"], sim2["net"], 100.0)["max_drawdown"], -0.5)

    def test_transition_cost_is_taken_at_t0(self):
        R = np.full((12, 1), 0.0)
        sim = simulate(np.array([1.0]), R, np.array([0.0]), np.array([0.0]), 0.0, 1000.0, 50.0, 0.0, 1.0, 0.15)
        self.assertAlmostEqual(sim["wealth"][0], 950.0)
        self.assertAlmostEqual(metrics(sim["wealth"], sim["net"], 1000.0)["cumulative_return"], -0.05)

    def test_fees_reduce_return(self):
        R = np.full((12, 1), 0.0)
        sim = simulate(np.array([1.0]), R, np.array([0.012]), np.array([0.0]), 0.0, 1000.0, 0.0, 0.0, 1.0, 0.15)
        self.assertAlmostEqual(sim["wealth"][-1], 1000.0 * (1 - 0.001) ** 12, places=8)

    def test_proxy_is_spliced_only_before_inception(self):
        ret, prov = product_returns(self.raw["BTC"])  # IBIT, proxy BTC-USD
        own, _ = product_returns({**self.raw["BTC"], "id": "X", "representative_fund": "IBIT"})
        self.assertEqual(prov["proxy"], "BTC-USD")
        inception = min(m for m in own if m >= prov["proxy_until"]) if prov.get("proxy_until") else None
        self.assertTrue(prov["proxy_until"] < "2024-02")
        for m, v in ret.items():
            if m > prov["proxy_until"]:
                self.assertEqual(v, own[m])  # own history wherever it exists

    def test_common_months_is_the_final_unbroken_run(self):
        a = {m: 0.0 for m in ["2020-01", "2020-02", "2020-04", "2020-05", "2020-06"]}
        b = {m: 0.0 for m in ["2020-01", "2020-02", "2020-03", "2020-04", "2020-05", "2020-06"]}
        self.assertEqual(common_months([a, b]), ["2020-04", "2020-05", "2020-06"])

    def test_results_files_follow_the_schema(self):
        p = persona([{"product_id": "EQ", "value": 500000, "cost_basis": 300000, "account": "taxable"}])
        plans = [{"id": "CI", "type": "CI", "weights": p.current_weights()},
                 {"id": "PI", "type": "PI", "weights": {"EQ": 0.6, "BD": 0.4}}]
        res = backtest(p, self.products, self.raw, plans, series_override=self.synth)
        out = write(res, ROOT / "results" / "backtest_test")
        data = json.loads(out["json"].read_text())
        for k in ("label", "test_period", "config", "plans", "coverage", "trailing", "rolling"):
            self.assertIn(k, data)
        self.assertIn("not a guarantee", data["label"])
        header = out["csv"].read_text().splitlines()[0].split(",")
        self.assertEqual(header, CSV_COLUMNS)


if __name__ == "__main__":
    unittest.main()
