"""Calibration clients C1-C8 (tests/calibration/*.json): the transition ledger must give the verdict written in each
file BEFORE the engine was built. Run from the repo root:  python3 -m unittest tests.test_calibration -v
Also runnable as a script that prints each case's ledger:  python3 tests/test_calibration.py --show
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from models import persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from transition.ledger import key_of, ledger_for_holding, make_context  # noqa: E402

CASES = sorted((ROOT / "tests" / "calibration").glob("C*.json"))
N_PATHS = 1000


def run_case(path: Path):
    case = json.loads(path.read_text())
    items, overrides, _ = load_universe(extra_products=case.get("products_extra", []))
    products = products_from_list(items)
    persona = persona_from_dict(case["persona"])
    ctx = make_context(persona, products, overrides, case["target"], n_paths=N_PATHS, seed=7)
    i = next(j for j, h in enumerate(persona.current_portfolio) if key_of(h) == case["expected"]["holding"])
    return case, ledger_for_holding(ctx, i, case.get("mode", "transition"))


class CalibrationTest(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(len(CASES), 8)
        for path in CASES:
            with self.subTest(case=path.stem):
                case, led = run_case(path)
                self.assertIn(led["verdict"], case["expected"]["verdict"],
                              f"{case['id']}: got {led['verdict']} ({led['reason']})")
                if "benefit" in case["expected"]:
                    self.assertEqual(led["benefit"], case["expected"]["benefit"])
                self.assertTrue(led["reason"])
                self.assertTrue(led["flip_condition"])


def show():
    for path in CASES:
        case, led = run_case(path)
        ok = led["verdict"] in case["expected"]["verdict"]
        print(f"\n{case['id']} {'PASS' if ok else 'FAIL'}  expected {case['expected']['verdict']}  got {led['verdict']}"
              f"  — {case['title']}")
        print("  reason:", led["reason"])
        print("  flip:  ", led["flip_condition"])
        for o in led["options"]:
            if not o.get("allowed"):
                print(f"   {o['label']:<28} not allowed: {o['note']}")
                continue
            print(f"   {o['label']:<28} cost {o['cost_total']:>10,.0f}  med@eval {o['median_eval']:>12,.0f}  "
                  f"p10 {o['p10_eval']:>11,.0f}  success {o['success']:.1%}  benefit {o['benefit']:>11,.0f}  "
                  f"BE {o.get('break_even_age')}  {o['note']}")


if __name__ == "__main__":
    if "--show" in sys.argv:
        show()
    else:
        unittest.main()
