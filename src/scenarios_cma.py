"""Scenario "stochastic CMA": the capital market assumptions themselves are uncertain.

Base mode simulates every plan with one set of expected returns (J.P. Morgan 2027 LTCMA). Here each Monte Carlo
path first draws its own expected returns, then draws yearly returns around them:

  anchor_k = median over firms of the arithmetic nominal USD return for asset class k   (J.P. Morgan + other firms)
  s_k      = standard deviation across those firms, at least 0.5% (floor)
  mu_k     = anchor_k + s_k * z_k   with z ~ N(0, R), R = J.P. Morgan's asset-class correlation matrix (clipped to PSD)

Firms' numbers are converted to USD nominal ARITHMETIC (every conversion is recorded):
  arithmetic published      -> used as is
  compound published        -> arithmetic = compound + sigma^2 / 2   (sigma: the firm's own, else J.P. Morgan's)
  real (AQR, GMO)           -> nominal compound = real compound + J.P. Morgan inflation (2.4%), then as above
Classes with fewer than 3 firms use the firms that exist, and s_k = max(floor, median s of the classes that have
3 or more firms). Products inherit their path's mu through their mapping in src/cma.py: a J.P. Morgan class or blend
gets the exposure-weighted mu, CAPM products get cash + beta x (large cap - cash) from the path's draws, provider
and contractual products stay fixed (no uncertainty). Volatility, correlations, fees and taxes are unchanged.
The draws use their own seeded generator, so the same seed reproduces the same results exactly.
"""
from __future__ import annotations

import glob
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from cma import CASH_CLASS, EQUITY_CLASS, UNIVERSE_DIR, _class_cov, _exposure, firm_estimates, load_cma, load_providers
from models import Candidate, Persona, Product

ROOT = Path(__file__).resolve().parent.parent
PROVIDERS_DIR = ROOT / "data" / "cma_providers"
SCENARIOS = ("base", "stochastic_cma")
S_FLOOR = 0.005          # minimum uncertainty per class (0.5% a year)
MIN_FIRMS = 3
JPM = "J.P. Morgan"
RNG_STREAM = 0x5CA   # separate stream so the market-view draws never touch the shared return shocks


# ---------------------------------------------------------------- anchors

def _providers() -> List[Dict[str, Any]]:
    return load_providers()


def build_anchors(cma: Optional[Dict[str, Any]] = None, providers: Optional[List[Dict[str, Any]]] = None,
                  floor: float = S_FLOOR) -> Dict[str, Any]:
    """Anchor mu_k (median across firms, the same consensus as the base run), uncertainty s_k and the conversion
    log for every J.P. Morgan asset class. Firm numbers always come from the published files (cma.firm_estimates)."""
    raw = load_cma(basis="jpm")
    providers = _providers() if providers is None else providers
    infl = float(raw["inflation"]["compound"])
    ac = raw["asset_classes"]
    per_class = firm_estimates(raw, providers)
    rows: Dict[str, Dict[str, Any]] = {}
    for k, recs in per_class.items():
        vals = np.array([r["arithmetic"] for r in recs])
        rows[k] = {"label": ac[k]["label"], "n_firms": len(vals), "firms": [r["firm"] for r in recs],
                   "anchor": float(np.median(vals)), "std_raw": float(vals.std(ddof=1)) if len(vals) > 1 else None,
                   "jpm": float(ac[k]["arithmetic"])}
    # classes only J.P. Morgan covers: the same anchored number as the base run (cma._anchor_single_firm_classes)
    from cma import consensus_cma
    for k, c in consensus_cma(raw, providers)["asset_classes"].items():
        if k in rows and c["consensus"].get("anchor"):
            rows[k]["anchor"] = float(c["arithmetic"])
            rows[k]["anchored_to"] = c["consensus"]["anchor"]["class"]
    rich = [r["std_raw"] for r in rows.values() if r["n_firms"] >= MIN_FIRMS]
    fallback = max(floor, float(np.median(rich))) if rich else floor
    for r in rows.values():
        if r["n_firms"] >= MIN_FIRMS:
            r["s"] = max(floor, r["std_raw"])
            r["rule"] = "std across firms" + (" (floor applied)" if r["std_raw"] < floor else "")
        else:
            r["s"] = fallback
            r["rule"] = f"fewer than {MIN_FIRMS} firms: s = max(floor, median s of classes with {MIN_FIRMS}+ firms)"
        r["floor_applied"] = bool(r["n_firms"] >= MIN_FIRMS and r["std_raw"] < floor)
        r["fallback"] = r["n_firms"] < MIN_FIRMS
    conversions = [{"class": k, "firm": r["firm"], "original": round(r["original"], 5), "type": r["type"],
                    "converted": round(r["arithmetic"], 5), "formula": r["formula"]}
                   for k, recs in per_class.items() for r in recs]
    return {"classes": rows, "conversions": conversions, "floor": floor, "fallback_s": fallback,
            "inflation": infl, "firms": [JPM] + [p["provider"] for p in providers]}


def class_correlation(cma: Dict[str, Any], classes: Sequence[str]) -> np.ndarray:
    """J.P. Morgan class correlation matrix, clipped to the nearest PSD matrix as engine.correlation_matrix does."""
    idx = {c: i for i, c in enumerate(classes)}
    m = np.eye(len(classes))
    for a, b, rho in cma["correlations"]["pairs"]:
        if a in idx and b in idx:
            m[idx[a], idx[b]] = m[idx[b], idx[a]] = rho
    w, v = np.linalg.eigh(m)
    m = v @ np.diag(np.clip(w, 1e-6, None)) @ v.T
    d = np.sqrt(np.diag(m))
    return m / np.outer(d, d)


def draw_class_mu(anchors: Dict[str, Any], corr: np.ndarray, classes: Sequence[str], n_paths: int,
                  seed: int) -> np.ndarray:
    """(n_paths, n_classes) expected returns: anchor + s * correlated z. Own seeded generator."""
    rng = np.random.default_rng([int(seed), RNG_STREAM])
    z = rng.standard_normal((n_paths, len(classes))) @ np.linalg.cholesky(corr).T
    a = np.array([anchors["classes"][c]["anchor"] for c in classes])
    s = np.array([anchors["classes"][c]["s"] for c in classes])
    return a + s * z


# ---------------------------------------------------------------- products inherit the draws

def _raw_catalogue() -> Dict[str, Dict[str, Any]]:
    cma_dir = ROOT / "data"
    items = list(json.loads((cma_dir / "products.json").read_text())["products"])
    for f in sorted(UNIVERSE_DIR.glob("*.json")):
        if not f.name.startswith("_"):
            items.extend(json.loads(f.read_text()).get("products", []))
    return {p["id"]: p for p in items}


def product_mu_paths(products: Dict[str, Product], order: List[str], class_mu: np.ndarray, classes: List[str],
                     cma: Dict[str, Any], tol: float = 1e-4) -> Dict[str, Any]:
    """(n_paths, n_products) gross expected returns per path, and how each product was treated."""
    n = class_mu.shape[0]
    ac = cma["asset_classes"]
    mu_base = np.array([ac[c]["arithmetic"] for c in classes])
    ci = {c: i for i, c in enumerate(classes)}
    rf_b, rm_b = ac[CASH_CLASS]["arithmetic"], ac[EQUITY_CLASS]["arithmetic"]
    raw = _raw_catalogue()
    pmap = {k: v for k, v in cma.get("product_map", {}).items() if not k.startswith("_")}
    out = np.empty((n, len(order)))
    how: Dict[str, str] = {}
    for j, pid in enumerate(order):
        p = products[pid]
        a = (raw.get(pid) or {}).get("assumptions")
        if a is None and pid in pmap:
            m = pmap[pid]
            a = {"method": "jpm", "blend": m} if isinstance(m, dict) else {"method": "jpm", "class": m}
        col, kind = None, "fixed"
        if a and a.get("method") == "jpm":
            e = _exposure(a.get("blend") or a.get("class"), classes)
            if abs(float(e @ mu_base) - p.expected_return) < tol:
                col, kind = class_mu @ e, "jpm"
            else:
                kind = "fixed (return edited by the user)"
        elif a and a.get("method") == "capm":
            beta = float(a["beta"])
            if abs(rf_b + beta * (rm_b - rf_b) - p.expected_return) < tol:
                rf, rm = class_mu[:, ci[CASH_CLASS]], class_mu[:, ci[EQUITY_CLASS]]
                col, kind = rf + beta * (rm - rf), "capm"
            else:
                kind = "fixed (return edited by the user)"
        elif a:
            kind = "fixed (" + str(a.get("method")) + ")"
        out[:, j] = p.expected_return if col is None else col
        how[pid] = kind
    return {"mu": out, "how": how}


# ---------------------------------------------------------------- the scenario run

def wilson(p: float, n: int, z: float = 1.96) -> List[float]:
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [float(max(0.0, c - h)), float(min(1.0, c + h))]


def _bands(w: np.ndarray) -> Dict[str, float]:
    q = np.quantile(w, [0.1, 0.25, 0.5, 0.75, 0.9])
    return {k: float(v) for k, v in zip(("p10", "p25", "p50", "p75", "p90"), q)}


def simulate(persona: Persona, products: Dict[str, Product], order: List[str], corr: np.ndarray, shocks: np.ndarray,
             cands: List[Candidate], plan_idx: Dict[str, int], evaluate, seed: int,
             base_wealth: Optional[Dict[str, np.ndarray]] = None,
             cma: Optional[Dict[str, Any]] = None, anchors: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Evaluate the plans named in `plan_idx` ({role: candidate index}, roles 'recommended', 'ci', 'runner_up')
    on the same return shocks but with a market view drawn per path. Returns the trace.scenario block."""
    cma = cma or load_cma()
    anchors = anchors or build_anchors(cma)
    classes = list(cma["asset_classes"])
    n = shocks.shape[0]
    ccorr = class_correlation(cma, classes)
    class_mu = draw_class_mu(anchors, ccorr, classes, n, seed)
    pm = product_mu_paths(products, order, class_mu, classes, cma)
    wealth: Dict[str, np.ndarray] = {}
    detail: Dict[str, Any] = {}
    for role, i in plan_idx.items():
        r, w = evaluate(persona, products, cands[i], shocks, order, corr, mu_paths=pm["mu"])
        wealth[role] = w[:, -1]
        detail[role] = {"label": cands[i].label, "success_probability": r.success_probability,
                        "bands": _bands(w[:, -1])}
    out: Dict[str, Any] = {"mode": "stochastic_cma", "seed": int(seed), "n_paths": int(n),
                           "planning_age": persona.horizon_age, "units": "after-tax real USD (today's dollars)",
                           "plans": detail}

    def beats(a: str, b: str) -> Optional[Dict[str, Any]]:
        if a not in wealth or b not in wealth or plan_idx[a] == plan_idx[b]:
            return None
        pr = float((wealth[a] > wealth[b]).mean() + 0.5 * (wealth[a] == wealth[b]).mean())  # exact ties count half
        res = {"probability": pr, "ci95": wilson(pr, n),
               "median_gain": float(np.median(wealth[a] - wealth[b]))}
        if base_wealth and a in base_wealth and b in base_wealth:
            wa, wb = base_wealth[a][:, -1], base_wealth[b][:, -1]
            bp = float((wa > wb).mean() + 0.5 * (wa == wb).mean())
            res["base_probability"] = bp
        return res

    out["verdict"] = {
        "recommended_beats_ci": beats("recommended", "ci"),
        "runner_up_beats_ci": beats("runner_up", "ci"),
        "recommended_beats_runner_up": beats("recommended", "runner_up"),
        "ci_beats_runner_up": beats("ci", "runner_up") if plan_idx.get("recommended") == plan_idx.get("ci") else None,
        "definition": "Share of simulated futures (each with its own draw of expected returns) in which the plan ends "
                      "with more after-tax wealth at the planning age than keeping the current portfolio.",
    }
    spread = class_mu.std(axis=0, ddof=1)
    out["anchors"] = [{"class": k, "label": v["label"], "anchor": v["anchor"], "s": v["s"], "n_firms": v["n_firms"],
                       "firms": v["firms"], "jpm": v["jpm"], "rule": v["rule"], "floor_applied": v["floor_applied"],
                       "fallback": v["fallback"], "drawn_std": float(spread[i])}
                      for i, (k, v) in enumerate(anchors["classes"].items())]
    out["fallback_classes"] = [k for k, v in anchors["classes"].items() if v["fallback"]]
    out["method"] = {"floor": anchors["floor"], "fallback_s": anchors["fallback_s"], "min_firms": MIN_FIRMS,
                     "inflation": anchors["inflation"], "firms": anchors["firms"],
                     "std": "sample standard deviation (n - 1) across firms",
                     "product_mapping": {k: sum(1 for v in pm["how"].values() if v == k)
                                         for k in sorted(set(pm["how"].values()))},
                     "text": __doc__.strip()}
    out["conversions"] = anchors["conversions"]
    return out
