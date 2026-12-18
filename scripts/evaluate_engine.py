"""Independent performance evaluation of the engine: is its recommended portfolio (PI) actually good?

For a set of starting portfolios (CIs) made of real catalogue funds - a client holding the Vanguard Target
Retirement 2035 fund (VTTHX), a classic 60/40 of IVV and BND, a concentrated S&P 500 position with large embedded
gains, and random portfolios drawn from the catalogue - the reference couple's profile is run through the full
pipeline, and the recommendation is then checked with tests the engine did not use to choose it:

  1. fresh futures      everything below is scored on an independent set of simulated futures (another seed)
  2. benchmarks         simple industry portfolios with the same retirement choices and their own exact switching
                        cost: 60/40 (IVV/BND), "110 minus age" in stocks (US / developed / emerging 60/30/10, rest
                        BND), the house model for the client's risk level, and keeping today's portfolio
  3. local search       40 random nudges of the recommended mix (3-10% moved from one holding to another fund),
                        projected back inside the house policy and the volatility cap; a nudge that beats the
                        recommendation beyond noise means it was not (locally) optimal
  4. score              risk-adjusted spending (certainty equivalent, the engine's own yardstick) and bad-case
                        wealth; regret = best alternative found minus the recommendation, with a paired-bootstrap
                        90% band (an alternative counts as better only if the band is above zero)

Writes results/evaluation.json and prints a summary table.

    python scripts/evaluate_engine.py [--paths 2000] [--random 3] [--nudges 40]
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import personas as pz  # noqa: E402
import pipeline_trace as pt  # noqa: E402
from cma import load_universe  # noqa: E402

TOTAL = 700_000.0
ACCOUNT_SPLIT = {"taxable": 0.30, "trad_401k": 0.45, "trad_ira": 0.15, "roth": 0.10}


def holdings(weights, basis_ratio=0.75, split=ACCOUNT_SPLIT):
    out = []
    for a, sh in split.items():
        for p, w in weights.items():
            v = round(TOTAL * sh * w, 2)
            if v > 0:
                out.append({"product_id": p, "value": v, "cost_basis": round(v * (basis_ratio if a == "taxable" else 1.0), 2),
                            "account": a})
    return out


def scenarios(items, n_random, seed=11):
    from frontier import model_eligible
    from models import product_from_dict
    eligible = [p["id"] for p in items if model_eligible(product_from_dict(p)) and (p.get("volatility") or 0) > 0]
    out = [
        ("Target-date fund (VTTHX)", holdings({"TDF": 1.0}, 0.80)),
        ("Classic 60/40 (IVV / BND)", holdings({"EQ": 0.6, "BND": 0.4}, 0.70)),
        ("Concentrated S&P 500, large gains", holdings({"EQ": 0.9, "CASH": 0.1}, 0.30,
                                                     {"taxable": 0.60, "trad_401k": 0.30, "roth": 0.10})),
    ]
    rng = np.random.default_rng(seed)
    for k in range(n_random):
        ids = list(rng.choice(eligible, size=int(rng.integers(3, 6)), replace=False))
        w = rng.dirichlet(np.ones(len(ids)))
        split = dict(zip(ACCOUNT_SPLIT, rng.dirichlet(np.ones(4))))
        out.append((f"Random portfolio {k + 1}: " + " / ".join(f"{i} {x:.0%}" for i, x in zip(ids, w)),
                    holdings(dict(zip(ids, w)), float(rng.uniform(0.4, 1.0)), split)))
    return out


def run_one(name, hold, items, ov, mk, n_paths, n_nudges, seed):
    from engine import evaluate, market_shocks
    from evaluator import certainty_equivalent_spending
    from frontier import _prepare, project
    from location import account_targets
    from models import Candidate
    d, _ = pz.load(None, set())
    d["current_portfolio"] = hold
    persona = pt.persona_from_dict(d)
    products = pt.products_from_list(items)
    cap = {}
    orig = pt._simulate_all

    def spy(*a, **k):
        cap.setdefault("args", a)
        return orig(*a, **k)
    pt._simulate_all = spy
    t0 = time.time()
    try:
        tr = pt.build_trace(persona, products, n_paths=n_paths, seed=seed, correlations=ov, market=mk)
    finally:
        pt._simulate_all = orig
    p_r, prods, cands, _sh, order, corr, sched_for, specs = cap["args"]
    ev = tr["evaluator"]
    v = ev["verdict"]
    crra = v["config"]["crra"]
    by_id = {f"c{i}": c for i, c in enumerate(cands)}
    win = by_id[tr["recommendation"]["best_id"]]
    ci = next(c for c in cands if c.label == pt.CI_LABEL)
    pol = win.policy

    def make(label, weights, glide=None):
        w = {k: float(x) for k, x in weights.items() if x > 1e-9}
        c = Candidate(label, w, pol, mix=label, account_weights=account_targets(w, p_r, prods), glide=glide)
        return c

    alts = {}
    age = p_r.age
    eq = min(0.95, max(0.2, (110 - age) / 100))
    alts["60/40 (IVV / BND)"] = make("bench 60/40", {"EQ": 0.6, "BND": 0.4})
    alts[f"110 minus age ({eq:.0%} stocks)"] = make("bench 110-age", {"EQ": eq * 0.6, "INTL": eq * 0.3, "EM": eq * 0.1,
                                                                     "BND": 1 - eq})
    house = next((r for r in tr["optimizer"]["candidates_table"] if r["type"] == "house" and not r.get("skipped")
                  and r.get("note") == "client's own level"), None)
    if house:
        alts[f"House model {house['id']}"] = make("bench house", house["weights"])
    ci_new = next((by_id[c] for c in ev["ranking"] if by_id[c].is_ci), None)
    # local search around the winner (static mixes; a glide's start mix is nudged and the glide kept)
    f, _, _, _ = _prepare(p_r, prods, order, corr, None)
    rng = np.random.default_rng(seed + 5)
    w0 = np.array([win.weights.get(p, 0.0) for p in order])
    ub = np.array([b[1] for b in f["bounds"]])
    nudges = []
    for k in range(n_nudges):
        held = np.nonzero(w0 > 0.02)[0]
        free = np.nonzero(ub > 0)[0]
        i, j = int(rng.choice(held)), int(rng.choice(free))
        if i == j:
            continue
        w = w0.copy()
        dlt = min(w[i], float(rng.uniform(0.03, 0.10)))
        w[i] -= dlt
        w[j] += dlt
        wp = project(f, w, p_r.max_volatility - 0.002)
        if wp is None:
            continue
        nudges.append(make(f"nudge {k}: {order[i]} -> {order[j]} {dlt:.0%}",
                           {p: x for p, x in zip(order, wp)}, glide=win.glide))
    # exact switching costs for the new mixes, then everything on fresh futures
    new = list(alts.values()) + nudges
    sp = pt._switch_specs(p_r, prods, order, new)
    spec_for = lambda c: None if c.is_ci else (specs.get(c.mix) or sp.get(c.mix))  # noqa: E731
    sh2 = market_shocks(p_r, prods, order, corr, n_paths, seed=seed + 1000)
    rng_b = np.random.default_rng(3)
    idx = rng_b.integers(0, n_paths, size=(200, n_paths))

    def score(c):
        r, paths = evaluate(p_r, prods, c, sh2, order, corr, trad_schedule=sched_for(c), transition=spec_for(c))
        w = paths[:, r.extra["eval_t"]].astype(float)
        from evaluator import level_spending
        cp = level_spending(r, w)
        return {"ce": certainty_equivalent_spending(r, w, crra), "p10": float(np.quantile(w, 0.1)),
                "success": r.success_probability, "_c": cp}

    def ce_boot(c_path):
        g = crra
        return (np.mean(c_path[idx] ** (1 - g), axis=1)) ** (1 / (1 - g))

    sw = score(win)
    base_boot = ce_boot(sw["_c"])
    rows = []
    for lab, c in [("Today's portfolio", ci)] + ([("Today's investments, best retirement choices", ci_new)] if ci_new
                                                  else []) + list(alts.items()) + [(c.label, c) for c in nudges]:
        s = score(c)
        d_ = ce_boot(s["_c"]) - base_boot
        rows.append({"label": lab, "kind": "nudge" if lab.startswith("nudge") else "benchmark",
                     "ce": s["ce"], "p10": s["p10"], "success": s["success"], "ce_vs_rec": s["ce"] - sw["ce"],
                     "band": [float(np.quantile(d_, 0.05)), float(np.quantile(d_, 0.95))],
                     "better_beyond_noise": bool(np.quantile(d_, 0.05) > 0)})
    best = max(rows, key=lambda r: r["ce"])
    bench = [r for r in rows if r["kind"] == "benchmark"]
    nud = [r for r in rows if r["kind"] == "nudge"]
    cur = rows[0]
    return {
        "scenario": name, "verdict": v["verdict"], "recommended": win.label, "seconds": round(time.time() - t0),
        "rec": {k: sw[k] for k in ("ce", "p10", "success")},
        "gain_vs_today_fresh": sw["ce"] / cur["ce"] - 1,
        "beats_every_benchmark": all(sw["ce"] >= r["ce"] for r in bench),
        "benchmarks_better_beyond_noise": [r["label"] for r in bench if r["better_beyond_noise"]],
        "nudges": len(nud), "nudges_better_beyond_noise": sum(r["better_beyond_noise"] for r in nud),
        "nudges_better_point": sum(r["ce_vs_rec"] > 0 for r in nud),
        "best_alternative": best["label"], "regret": max(0.0, best["ce"] - sw["ce"]),
        "regret_pct": max(0.0, best["ce"] / sw["ce"] - 1), "rows": rows,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=2000)
    ap.add_argument("--random", type=int, default=3)
    ap.add_argument("--nudges", type=int, default=40)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args(argv)
    items, ov, mk = load_universe()
    out = []
    for name, hold in scenarios(items, a.random):
        r = run_one(name, hold, items, ov, mk, a.paths, a.nudges, a.seed)
        out.append(r)
        print(f"{name[:60]:60s} {r['verdict']:8s} gain {r['gain_vs_today_fresh']:+.1%}  beats benchmarks "
              f"{r['beats_every_benchmark']}  nudges better (noise-proof) {r['nudges_better_beyond_noise']}/{r['nudges']}"
              f"  regret {r['regret_pct']:.2%}  ({r['seconds']}s)", flush=True)
    (ROOT / "results" / "evaluation.json").write_text(json.dumps(out, indent=1, default=float))
    print("results/evaluation.json written")


if __name__ == "__main__":
    main()
