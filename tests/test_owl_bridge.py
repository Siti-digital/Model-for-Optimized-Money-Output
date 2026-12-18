"""Tests for the Owl bridge (src/owl_bridge.py). Skipped when owlplanner is not installed or cannot solve.

Run from the repo root:  python -m unittest tests.test_owl_bridge -v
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
from models import persona_from_dict  # noqa: E402
from owl_bridge import owl_available, trad_schedule  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from tax import rmd_start_age  # noqa: E402


@unittest.skipUnless(owl_available(), "owlplanner is not installed or its smoke solve failed")
class OwlBridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = json.loads((ROOT / "data/persona.json").read_text())
        d.pop("_note", None)
        cls.persona = persona_from_dict(d)
        items, _, _ = load_universe()
        cls.products = products_from_list(items)
        cls.sched = trad_schedule(cls.persona, cls.products)

    def test_available_is_cached_bool(self):
        self.assertIs(owl_available(), True)
        self.assertIs(owl_available(), True)

    def test_shape(self):
        p = self.persona
        self.assertEqual(self.sched.shape, (p.horizon_age - p.age,))

    def test_range(self):
        self.assertTrue(np.all(np.isfinite(self.sched)))
        self.assertTrue(np.all(self.sched >= 0.0) and np.all(self.sched <= 1.0))

    def test_zero_before_retirement(self):
        p = self.persona
        self.assertTrue(np.all(self.sched[: p.retirement_age - p.age] == 0.0))

    def test_deterministic(self):
        again = trad_schedule(self.persona, self.products)
        np.testing.assert_array_equal(self.sched, again)

    def test_draws_before_rmd_age(self):
        p = self.persona
        lo, hi = p.retirement_age - p.age, rmd_start_age(p.age) - p.age
        self.assertGreater(hi, lo)
        self.assertGreater(float(self.sched[lo:hi].sum()), 0.0)


if __name__ == "__main__":
    unittest.main()
