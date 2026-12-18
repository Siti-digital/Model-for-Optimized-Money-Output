"""Step 3: the unified candidate grid.

Candidates (each a target mix of products; no taxes here):
  CI        the client's current portfolio (always present)
  PI        a proposed portfolio, if the persona supplies one (persona.proposed_portfolio)
  frontier  n mixes (default 7) spread evenly along the constrained efficient frontier inside the persona's
            volatility band (frontier.efficient_mixes)
  house     the firm's house model for the persona's risk level and its two neighbours (data/house_models.json)
  transition mixes (A, src/transition_frontier.py): the best mix reachable from the current holdings for each
            budget of tax + exit charges (as extra spend above the cheapest rule-compliant mix)
The frontier itself can be the plain one or the resampled one (B, src/robust.py); an optional stability test (C)
measures how much both move when the inputs move. Settings: STEP3_DEFAULTS, overridable per run.
Expected return is AFTER fund expense ratios and BEFORE tax: sum_i w_i (expected_return_i - expense_ratio_i).
The advisory fee is applied later, at account level. Volatility is sqrt(w' Sigma w) with the engine's correlations.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from frontier import efficient_mixes, model_eligible
from models import Persona, Product
from risk import PROFILES

ROOT = Path(__file__).resolve().parent.parent
HOUSE_PATH = ROOT / "data" / "house_models.json"
TYPES = ("CI", "PI", "frontier", "transition", "house", "glide", "cvar")
STEP3_DEFAULTS: Dict[str, Any] = {
    "resample": 40,                     # B: draws for the resampled frontier (0 = plain frontier)
    "seed": 7,
    "transition_budgets": [0.0, 0.005],  # A: extra spend above the cheapest compliant mix (share of portfolio); [] = off
    "transition_band_positions": [0.2, 0.5, 0.8],           # A: where in the risk band (0 low .. 1 cap)
    "transition_track_frontier": True,  # A: minimise tracking error to the frontier mix (False: max return)
    "robust_kappa": 1.0,                # A, max-return mode only: penalty on forecast uncertainty
    "glides": True,                     # glide paths: riskier now, more cautious by retirement
    "stability": False,                 # C: run the perturbation test (slow: about a minute)
    "stability_perturbations": 5,
    "stability_draws": 30,
    "cvar": True,                       # mean-CVaR MILP mixes (forecasts and Black-Litterman), src/optimizer_cvar.py
}


def step3_settings(overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    s = dict(STEP3_DEFAULTS)
    for k, v in (overrides or {}).items():
        if k not in STEP3_DEFAULTS:
            raise ValueError(f"unknown step-3 setting {k!r}; allowed: {sorted(STEP3_DEFAULTS)}")
        s[k] = v
    if not (0 <= int(s["resample"]) <= 500):
        raise ValueError("resample must be between 0 and 500")
    if any(not (0 <= float(b) <= 0.2) for b in s["transition_budgets"]):
        raise ValueError("transition budgets are shares of the portfolio between 0 and 0.2")
    if any(not (0 <= float(x) <= 1) for x in s["transition_band_positions"]):
        raise ValueError("band positions must be between 0 and 1")
    return s


def load_house_models(path: Path = HOUSE_PATH) -> List[Dict[str, Any]]:
    return json.loads(path.read_text())["models"] if path.exists() else []


def stats(weights: Dict[str, float], products: Dict[str, Product], order: List[str], corr: np.ndarray):
    """(expected return after fund fees, pre-tax; volatility) of a mix."""
    w = np.array([weights.get(p, 0.0) for p in order])
    mu = np.array([products[p].expected_return - products[p].expense_ratio for p in order])
    sig = np.array([products[p].volatility for p in order])
    return float(w @ mu), float(np.sqrt(max(0.0, w @ (np.outer(sig, sig) * corr) @ w)))


def persona_level(persona: Persona) -> int:
    """Risk level 1-5: from the questionnaire, else the profile whose band contains the advisor's volatility cap."""
    if persona.risk_level:
        return int(persona.risk_level)
    for level, _, band, _, _ in PROFILES:
        if band[0] <= persona.max_volatility <= band[1]:
            return level
    return 3


def neighbour_levels(level: int) -> List[int]:
    """The persona's level and its two neighbours (at the ends: the two nearest levels)."""
    lo = min(max(level - 1, 1), 3)
    return [lo, lo + 1, lo + 2]


def build_candidates(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray,
                     n_frontier: int = 7, policy: Optional[Dict[str, Any]] = None,
                     step3: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Return (candidates table rows, frontier info). Rows: id, type, label, weights, expected_return, volatility,
    plus level / note where relevant. The CI row is always first."""
    rows: List[Dict[str, Any]] = []

    def add(cid, ctype, weights, **extra):
        r, v = stats(weights, products, order, corr)
        rows.append({"id": cid, "type": ctype, "weights": {k: float(x) for k, x in weights.items() if x > 1e-12},
                     "expected_return": r, "volatility": v, **extra})

    add("CI", "CI", persona.current_weights(), label="Current portfolio")

    if persona.proposed_portfolio:
        pw = {k: float(v) for k, v in persona.proposed_portfolio.items() if float(v) > 0}
        unknown = set(pw) - set(products)
        if unknown:
            raise ValueError(f"Proposed portfolio uses unknown products: {sorted(unknown)}")
        total = sum(pw.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Proposed portfolio weights sum to {total:.4f}, not 1.")
        add("PI", "PI", pw, label="Proposed portfolio")
    for n, prop in enumerate(getattr(persona, "additional_proposals", None) or [], 2):
        pw = {k: float(v) for k, v in (prop.get("weights") or {}).items() if float(v) > 0}
        unknown = set(pw) - set(products)
        if unknown:
            raise ValueError(f"Proposal {n} uses unknown products: {sorted(unknown)}")
        total = sum(pw.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Proposal {n} weights sum to {total:.4f}, not 1.")
        add(f"PI{n}", "PI", pw, label=f"Proposed portfolio {n}" + (f": {prop['label']}" if prop.get("label") else ""))

    cfg = step3_settings(step3)
    mixes, info = efficient_mixes(persona, products, order, corr, n_mixes=n_frontier, policy=policy,
                                  resample=int(cfg["resample"]), seed=int(cfg["seed"]))
    kind = "Resampled frontier" if info.get("method") == "resampled" else "Frontier"
    for i, (w, pt) in enumerate(zip(mixes, info["points"]), 1):
        add(f"F{i}", "frontier", w, label=f"{kind} {i}", target_volatility=pt["target_volatility"])

    info["settings"] = cfg
    if cfg["transition_budgets"]:
        from transition_frontier import exact_cost, transition_mixes
        try:
            # target model for each band position: the frontier mix (resampled when B is on) nearest that risk
            lo_b, hi_b = info["band"]
            targets = {}
            for pos in cfg["transition_band_positions"]:
                v = lo_b + (hi_b - lo_b) * float(pos)
                j = int(np.argmin([abs(pt["target_volatility"] - v) for pt in info["points"]]))
                targets[float(pos)] = mixes[j]
            trows, tinfo = transition_mixes(persona, products, order, corr, budgets=cfg["transition_budgets"],
                                            band_positions=cfg["transition_band_positions"], policy=policy,
                                            robust_kappa=float(cfg["robust_kappa"]), seed=int(cfg["seed"]),
                                            targets=targets if cfg["transition_track_frontier"] else None)
            tinfo["targets"] = {str(k): v for k, v in targets.items()} if cfg["transition_track_frontier"] else None
        except Exception as e:  # noqa: BLE001  (never lose the other candidates because of this one)
            trows, tinfo = [], {"error": f"{type(e).__name__}: {e}"}
        k = 0
        checks = []
        for r in trows:
            if r.get("weights") is None:
                continue
            k += 1
            exact = exact_cost(persona, products, order, r["weights"])
            checks.append({"id": f"T{k}", "surrogate": r["surrogate_cost"], "exact": exact})
            extra = r.get("extra_budget")
            add(f"T{k}", "transition", r["weights"],
                label=f"Transition {k} · +{extra:.2%} spend" if extra is not None else f"Transition {k}",
                target_volatility=r["target_volatility"], budget=r["budget"], extra_budget=extra,
                surrogate_cost=r["surrogate_cost"], exact_cost=exact, turnover=r["turnover"],
                note=(f"closest to the target mix for this budget (tracking error {r['tracking_error']:.2%}); "
                      if r.get("tracking_error") is not None else "best mix for this budget; ")
                + f"tax + exit ${exact:,.0f} (step 5 exact)")
        tinfo["rows"] = trows
        tinfo["surrogate_check"] = checks
        if checks:
            errs = [abs(c["surrogate"] - c["exact"]) / max(c["exact"], 1.0) for c in checks]
            tinfo["surrogate_max_rel_error"] = float(max(errs))
        info["transition"] = tinfo

    if cfg["stability"]:
        from frontier import _prepare, band_targets
        from robust import stability
        f, _, _, _ = _prepare(persona, products, order, corr, policy)
        targets, _, _ = band_targets(persona, f, n_frontier)
        info["stability"] = stability(f, products, order, targets, n_perturb=int(cfg["stability_perturbations"]),
                                      n_draws=int(cfg["stability_draws"]))

    level = persona_level(persona)
    models = {m["level"]: m for m in load_house_models()}
    for lv in neighbour_levels(level):
        m = models.get(lv)
        if not m:
            continue
        w = {k: float(v) for k, v in m["weights"].items()}
        missing = [k for k in w if k not in products]
        closed = [k for k in w if k in products and not model_eligible(products[k])]
        if missing or closed:
            rows.append({"id": f"H{lv}", "type": "house", "label": f"House {lv} · {m['name']}", "weights": w,
                         "expected_return": None, "volatility": None, "level": lv, "skipped": True,
                         "note": f"skipped: products not in this universe or not buyable: {sorted(missing + closed)}"})
            continue
        add(f"H{lv}", "house", w, label=f"House {lv} · {m['name']}", level=lv,
            note="client's own level" if lv == level else ("one level more cautious" if lv < level
                                                           else "one level more aggressive"))

    # Mean-CVaR mixes with fixed switching costs (forecasts, and Black-Litterman returns), projected onto the policy
    if cfg["cvar"]:
        try:
            from optimizer_cvar import cvar_mixes
            from risk import crra_for
            for r in cvar_mixes(persona, products, order, corr, policy=policy, gamma=crra_for(persona)):
                name = "Mean-CVaR" + (" · Black-Litterman" if r["use_bl"] else "")
                if r.get("skipped"):
                    rows.append({"id": r["id"], "type": "cvar", "label": name, "weights": {}, "skipped": True,
                                 "expected_return": None, "volatility": None, "note": r["note"]})
                    continue
                add(r["id"], "cvar", r["weights"], label=name,
                    note=(f"maximises mean wealth minus the worst-5% shortfall over {r['milp']['horizon_years']} years, "
                          f"with switching costs; moved {r['policy_adjustment']:.0%} to meet the house policy"),
                    milp=r["milp"], raw_weights=r["raw_weights"])
        except Exception as e:  # noqa: BLE001  (a candidate source: never lose the run because of it)
            rows.append({"id": "C1", "type": "cvar", "label": "Mean-CVaR", "weights": {}, "skipped": True,
                         "expected_return": None, "volatility": None, "note": f"{type(e).__name__}: {e}"})

    # Glide paths: start riskier, end more cautious, linearly until retirement (10 years if already retired)
    if cfg["glides"]:
        yrs = persona.retirement_age - persona.age if persona.age < persona.retirement_age else 10
        yrs = max(3, int(yrs))
        fr = [r for r in rows if r["type"] == "frontier"]
        hs = sorted((r for r in rows if r["type"] == "house" and not r.get("skipped")), key=lambda r: r["level"])
        pairs = []
        if len(fr) >= 2:
            pairs.append(("frontier", fr[-1], fr[0]))
        if len(hs) >= 2:
            pairs.append(("house", hs[-1], hs[0]))
        for k, (src, a, b) in enumerate(pairs, 1):
            er_b, vol_b = stats(b["weights"], products, order, corr)
            add(f"G{k}", "glide", a["weights"],
                label=f"Glide {a['id']} -> {b['id']} over {yrs} years",
                glide={"end_weights": dict(b["weights"]), "years": yrs, "from": a["id"], "to": b["id"],
                       "source": src, "end_expected_return": er_b, "end_volatility": vol_b},
                note=f"starts as {a['id']} (riskier), moves in a straight line to {b['id']} by "
                     f"{'retirement' if persona.age < persona.retirement_age else 'year ' + str(yrs)}, then stays")

    # Mark exact duplicates (same weights and, for glides, same end) so the plan list does not simulate them twice.
    seen: Dict[Tuple, str] = {}
    for r in rows:
        if r.get("skipped"):
            continue
        key = tuple(sorted((k, round(v, 4)) for k, v in r["weights"].items()))
        if r.get("glide"):
            key = key + (("->",) + tuple(sorted((k, round(v, 4)) for k, v in r["glide"]["end_weights"].items())),)
        if key in seen:
            r["duplicate_of"] = seen[key]
        else:
            seen[key] = r["id"]
    info["level"] = level
    return rows, info


def format_table(rows: List[Dict[str, Any]], order: List[str]) -> str:
    out = [f"{'id':<4} {'type':<9} {'exp.ret':>8} {'vol':>7}  weights"]
    for r in rows:
        if r.get("skipped"):
            out.append(f"{r['id']:<4} {r['type']:<9} {'-':>8} {'-':>7}  {r['note']}")
            continue
        w = " / ".join(f"{p} {r['weights'][p] * 100:.0f}" for p in order if r["weights"].get(p, 0) > 1e-9)
        dup = f"  (= {r['duplicate_of']})" if r.get("duplicate_of") else ""
        out.append(f"{r['id']:<4} {r['type']:<9} {r['expected_return']:>8.2%} {r['volatility']:>7.2%}  {w}{dup}")
    return "\n".join(out)
