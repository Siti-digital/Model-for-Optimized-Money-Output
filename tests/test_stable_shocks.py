"""Shocks do not depend on unrelated catalogue products (engine.make_shocks with ids, MOMO_STABLE_SHOCKS)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import engine  # noqa: E402


def corr_for(ids):
    rng = np.random.default_rng(0)
    base = {i: rng.uniform(0.2, 0.9) for i in ("A", "B", "C", "D", "Z")}
    c = np.array([base[i] for i in ids])
    m = np.outer(c, c)
    np.fill_diagonal(m, 1.0)
    return m


@unittest.skipUnless(engine.STABLE_SHOCKS, "stable shocks switched off")
class StableShocks(unittest.TestCase):
    def test_inactive_product_changes_nothing(self):
        ids1 = ["A", "B", "C"]
        ids2 = ["A", "Z", "B", "C"]  # Z inserted in the middle, not holdable
        s1 = engine.make_shocks(3, 10, 200, seed=3, corr=corr_for(ids1), antithetic=True, ids=ids1)
        s2 = engine.make_shocks(4, 10, 200, seed=3, corr=corr_for(ids2), antithetic=True, ids=ids2,
                                active=np.array([True, False, True, True]))
        np.testing.assert_allclose(s1, s2[:, :, [0, 2, 3]])

    def test_order_does_not_matter(self):
        ids1, ids2 = ["A", "B", "C", "D"], ["D", "B", "A", "C"]
        s1 = engine.make_shocks(4, 5, 100, seed=9, corr=corr_for(ids1), ids=ids1)
        s2 = engine.make_shocks(4, 5, 100, seed=9, corr=corr_for(ids2), ids=ids2)
        np.testing.assert_allclose(s1[:, :, [0, 1, 2, 3]], s2[:, :, [2, 1, 3, 0]])

    def test_correlation_kept(self):
        ids = ["A", "B", "C"]
        c = corr_for(ids)
        s = engine.make_shocks(3, 50, 4000, seed=1, corr=c, ids=ids).reshape(-1, 3)
        np.testing.assert_allclose(np.corrcoef(s.T), c, atol=0.02)


if __name__ == "__main__":
    unittest.main()
