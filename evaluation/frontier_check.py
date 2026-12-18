"""Component check with true ground truth: the engine's frontier solver (src/frontier.py, SLSQP) against an exact
convex QP solver (quadprog), on the public OR-Library benchmark data (Chang, Meade, Beasley and Sharaiha 2000: Hang Seng
31, DAX 85, FTSE 89, S&P 98, Nikkei 225 assets; copy from the University of Nottingham ASAP group's portfolio
benchmark page, files/POdataset.rar).

The long-only mean-variance frontier is a convex problem with a unique optimum at each target, so the exact
solution is ground truth, not another opinion. For targets across the frontier:
  1. quadprog solves min w'Sw  s.t. mu'w = R, sum w = 1, w >= 0  -> exact volatility v*(R) and weights w*.
  2. The engine's own routine (_max_return_at: max mu'w s.t. w'Sw <= v*^2) is called with v*. A perfect solver
     returns R; the shortfall R - mu'w_engine (and the weight distance to w*) measures solver error.
  3. The engine's minimum-variance solve against quadprog's.
No engine code is changed; the policy and client rules are not applied (plain long-only problem), so this isolates
the numerical solver.

    python evaluation/frontier_check.py   -> evaluation/results/frontier_check.json
"""
from __future__ import annotations

import ast
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import frontier as fr  # noqa: E402

sys.path.append(str(ROOT / "evaluation" / ".deps"))  # evaluation-only dependency, not used by the engine
import quadprog  # noqa: E402

DATA = ROOT / "evaluation" / "data" / "orlib" / "nott" / "dataset"
NAMES = {"port 1": "Hang Seng (31)", "port 2": "DAX 100 (85)", "port 3": "FTSE 100 (89)", "port 4": "S&P 100 (98)",
         "port 5": "Nikkei 225 (225)"}


def load(name):
    parts = [p for p in re.split(r"\n\s*\n", (DATA / f"{name}.dat").read_text().strip()) if p.strip()]
    k, r, cov = (ast.literal_eval(p.strip()) for p in parts)
    return np.array(r, float), np.array(cov, float)


def exact(mu, cov, target=None):
    """Exact convex QP (quadprog: Goldfarb-Idnani dual active-set, exact to machine precision): minimise w'Sw,
    sum w = 1, w >= 0, and mu'w = R if a target is given. quadprog solves min 1/2 x'Gx - a'x s.t. C'x >= b with the
    first meq constraints as equalities."""
    n = len(mu)
    G = 2 * cov + 1e-12 * np.eye(n)  # tiny ridge: quadprog needs G strictly positive definite
    eqs = [np.ones(n)] + ([mu] if target is not None else [])
    C = np.column_stack(eqs + [np.eye(n)])
    b = np.array([1.0] + ([target] if target is not None else []) + [0.0] * n)
    try:
        x = quadprog.solve_qp(G, np.zeros(n), C, b, meq=len(eqs))[0]
    except ValueError:  # infeasible target
        return None
    return np.clip(x, 0, None)


def main():
    out = []
    for name, label in NAMES.items():
        mu, cov = load(name)
        n = len(mu)
        bounds = [(0.0, 1.0)] * n
        cons = [{"type": "eq", "fun": lambda w: w.sum() - 1.0}]
        x0 = np.full(n, 1.0 / n)
        w_mv = exact(mu, cov)
        r_lo, r_hi = float(mu @ w_mv), float(mu.max())
        t0 = time.time()
        e_mv = fr._solve_pruned(lambda w: w @ cov @ w, x0, bounds, cons, 0.0)
        mv_row = {"exact_vol": float(np.sqrt(w_mv @ cov @ w_mv)),
                  "engine_vol": float(np.sqrt(e_mv @ cov @ e_mv)) if e_mv is not None else None,
                  "tvd": float(0.5 * np.abs(e_mv - w_mv).sum()) if e_mv is not None else None}
        pts = []
        for R in np.linspace(r_lo, r_lo + 0.98 * (r_hi - r_lo), 15):
            w = exact(mu, cov, R)
            if w is None:
                continue
            v = float(np.sqrt(w @ cov @ w))
            we = fr._max_return_at(mu, cov, bounds, cons, v, x0)
            if we is None:
                pts.append({"target_return": R, "exact_vol": v, "engine": None})
                continue
            re_ = float(mu @ we)
            pts.append({"target_return": float(R), "exact_vol": v, "engine_return": re_,
                        "engine_vol": float(np.sqrt(we @ cov @ we)),
                        "shortfall": float(R - re_), "shortfall_rel_range": float((R - re_) / (r_hi - r_lo)),
                        "tvd": float(0.5 * np.abs(we - w).sum()),
                        "mae": float(np.abs(we - w).mean()), "rmse": float(np.sqrt(((we - w) ** 2).mean())),
                        "vol_excess": float(np.sqrt(we @ cov @ we) - v)})
        secs = time.time() - t0
        ok = [p for p in pts if p.get("engine_return") is not None]
        row = {"dataset": label, "n_assets": n, "min_variance": mv_row, "points": pts, "seconds": round(secs, 1),
               "failures": len(pts) - len(ok),
               "max_shortfall_rel": max((p["shortfall_rel_range"] for p in ok), default=None),
               "median_shortfall_rel": float(np.median([p["shortfall_rel_range"] for p in ok])) if ok else None,
               "max_tvd": max((p["tvd"] for p in ok), default=None),
               "median_tvd": float(np.median([p["tvd"] for p in ok])) if ok else None,
               "max_vol_excess": max((p["vol_excess"] for p in ok), default=None)}
        out.append(row)
        print(f"{label:18s} n={n:3d} minvar vol exact {mv_row['exact_vol']:.5f} engine {mv_row['engine_vol']:.5f} "
              f"tvd {mv_row['tvd']:.3f} | frontier: fails {row['failures']}, return shortfall median "
              f"{row['median_shortfall_rel']:.2%} max {row['max_shortfall_rel']:.2%} of range, weight TVD median "
              f"{row['median_tvd']:.3f} max {row['max_tvd']:.3f} ({secs:.0f}s)", flush=True)
    p = ROOT / "evaluation" / "results" / "frontier_check.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
