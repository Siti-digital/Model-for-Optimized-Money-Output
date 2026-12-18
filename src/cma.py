"""Market assumptions for every product (step 2).

Sources, in order of preference (see data/universe/README.md):
  jpm          J.P. Morgan 2027 LTCMA asset class (or a blend of classes) from data/cma.json
  provider     another firm's published capital market assumptions; correlations borrowed from a J.P. Morgan proxy class
  contractual  a contractual rate (CD, MYGA, I bond, stable value); correlations through a proxy class
  capm         no published assumption: expected return = cash + beta x (U.S. large cap - cash), with beta, volatility
               and the correlation with U.S. large cap measured from the product's own price history

Correlation model. Each product i has an exposure vector e_i over J.P. Morgan classes and a link l_i in [0, 1]:
  corr(i, j) = l_i * l_j * corr(e_i, e_j)          (i != j)
with l = 1 for jpm / provider / contractual and l = measured corr(product, U.S. large cap) for capm (e = U.S. large
cap). This is the single-index model (Sharpe 1963) layered on J.P. Morgan's matrix; it is positive semi-definite
whenever J.P. Morgan's matrix is.

Basis (load_cma): "consensus" (default) replaces each J.P. Morgan class's return and volatility with the median
across firms (J.P. Morgan + data/cma_providers/*.json, converted to arithmetic nominal USD); correlations stay
J.P. Morgan's. "jpm" uses J.P. Morgan as published. The engine draws simple yearly returns, so arithmetic returns are used; a compound
return is converted with arithmetic ~= compound + volatility^2 / 2.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CMA_PATH = ROOT / "data" / "cma.json"
PRODUCTS_PATH = ROOT / "data" / "products.json"
UNIVERSE_DIR = ROOT / "data" / "universe"
EQUITY_CLASS = "us_large_cap"
CASH_CLASS = "us_cash"
METHODS = ("jpm", "provider", "contractual", "capm")


PROVIDERS_DIR = ROOT / "data" / "cma_providers"
BASES = ("consensus", "jpm")
DEFAULT_BASIS = "consensus"
MIN_FIRMS = 3  # fewer firms than this: the class is flagged low-confidence (volatility falls back to J.P. Morgan)
JPM = "J.P. Morgan"


def load_cma(path: Path = CMA_PATH, basis: str = DEFAULT_BASIS) -> Dict[str, Any]:
    """Asset-class assumptions. basis "jpm": J.P. Morgan 2027 LTCMA as published (data/cma.json).
    basis "consensus" (default): every class's return and volatility replaced by the median across firms
    (consensus_cma); correlations stay J.P. Morgan's."""
    if basis not in BASES:
        raise ValueError(f"cma basis must be one of {BASES}, got {basis!r}")
    raw = json.loads(Path(path).read_text())
    return raw if basis == "jpm" else consensus_cma(raw)


def load_providers() -> List[Dict[str, Any]]:
    return [json.loads(f.read_text()) for f in sorted(PROVIDERS_DIR.glob("*.json"))]


def firm_name(p: Dict[str, Any]) -> str:
    return p["provider"].split(" (")[0].split(" Investment")[0].split(" Asset Management")[0]


def firm_estimates(raw: Dict[str, Any], providers: Optional[List[Dict[str, Any]]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Every firm's number for every J.P. Morgan class, converted to USD nominal ARITHMETIC (one basis):
      arithmetic published  -> used as is
      compound, nominal     -> compound + sigma^2 / 2        (sigma: the firm's own, else J.P. Morgan's)
      compound, real        -> (1 + compound)(1 + J.P. Morgan inflation) - 1 + sigma^2 / 2
    Each record keeps the original number, its type, the formula and the firm's own volatility (None if not
    published). `raw` must be the J.P. Morgan file as published (basis "jpm")."""
    providers = load_providers() if providers is None else providers
    infl = float(raw["inflation"]["compound"])
    ac = raw["asset_classes"]
    out: Dict[str, List[Dict[str, Any]]] = {k: [] for k in ac}
    for k, v in ac.items():
        out[k].append({"firm": JPM, "original": v["arithmetic"], "type": "arithmetic (as published)",
                       "arithmetic": float(v["arithmetic"]), "volatility": float(v["volatility"]),
                       "formula": "used as published"})
    for p in providers:
        firm = firm_name(p)
        real = p.get("real_or_nominal") == "real"
        for k, v in p["asset_classes"].items():
            if k not in ac or v.get("compound") is None:
                continue
            sig_own = v.get("volatility")
            sigma = float(sig_own if sig_own is not None else ac[k]["volatility"])
            sig_src = "own" if sig_own is not None else "J.P. Morgan's"
            if v.get("arithmetic") is not None and not real:
                rec = {"original": v["arithmetic"], "type": "arithmetic (as published)",
                       "arithmetic": float(v["arithmetic"]), "formula": "used as published"}
            else:
                comp = float(v["compound"])
                if real:
                    nominal = (1 + comp) * (1 + infl) - 1  # Fisher: real and inflation compound, they do not add
                    rec = {"original": comp, "type": "compound, real", "arithmetic": nominal + sigma ** 2 / 2,
                           "formula": f"(1+{comp:.4f})(1+{infl:.3f})-1 (J.P. Morgan inflation) + {sigma:.4f}^2/2 "
                                      f"({sig_src} sigma)"}
                else:
                    rec = {"original": comp, "type": "compound, nominal", "arithmetic": comp + sigma ** 2 / 2,
                           "formula": f"{comp:.4f} + {sigma:.4f}^2/2 ({sig_src} sigma)"}
            out[k].append({"firm": firm, **rec, "volatility": float(sig_own) if sig_own is not None else None})
    return out


ANCHOR_SINGLE_FIRM = __import__("os").environ.get("MOMO_CMA_ANCHOR", "1") == "1"
ANCHOR_BETA_CAP = (0.0, 1.5)
ANCHOR_MIN_CORR = 0.5  # a weaker link says nothing about the class: it keeps J.P. Morgan's number


def _anchor_single_firm_classes(cma: Dict[str, Any]) -> int:
    """A class only J.P. Morgan covers would otherwise keep J.P. Morgan's level while the well-covered classes move
    to the consensus (U.S. large cap 8.95% -> 7.56%), doubling J.P. Morgan's own premium for value, dividend,
    Japan, China... over the core. Keep J.P. Morgan's RELATIVE view instead: shift the class by its most correlated
    well-covered class's consensus shift (consensus - J.P. Morgan) times its beta to that class (J.P. Morgan
    correlation and volatilities; beta capped to 0-1.5; no anchor below correlation 0.5). Volatility and correlations are unchanged."""
    ac = cma["asset_classes"]
    classes = list(ac)
    idx = {c: i for i, c in enumerate(classes)}
    corr = np.eye(len(classes))
    for a, b, rho in cma["correlations"]["pairs"]:
        if a in idx and b in idx:
            corr[idx[a], idx[b]] = corr[idx[b], idx[a]] = rho
    well = [c for c in classes if ac[c]["consensus"]["n_firms"] >= MIN_FIRMS]
    n = 0
    for k in classes:
        cs = ac[k]["consensus"]
        if cs["n_firms"] != 1 or cs["firms"] != [JPM] or not well:
            continue
        a = max(well, key=lambda w: corr[idx[k], idx[w]])
        rho = float(corr[idx[k], idx[a]])
        if rho < ANCHOR_MIN_CORR:
            continue
        beta = float(np.clip(rho * ac[k]["jpm"]["volatility"] / ac[a]["jpm"]["volatility"], *ANCHOR_BETA_CAP))
        shift = beta * (ac[a]["arithmetic"] - ac[a]["jpm"]["arithmetic"])
        ret = ac[k]["arithmetic"] + shift
        ac[k].update(arithmetic=round(ret, 6), compound=round(ret - ac[k]["volatility"] ** 2 / 2, 6))
        cs["return_rule"] = (f"J.P. Morgan only, anchored: {ac[k]['jpm']['arithmetic']:.4f} + beta {beta:.2f} x "
                             f"consensus shift {shift / beta if beta else 0.0:+.4f} of {a} (corr {rho:.2f})")
        cs["anchor"] = {"class": a, "corr": round(rho, 4), "beta": round(beta, 4), "shift": round(shift, 6)}
        n += 1
    return n


def consensus_cma(raw: Dict[str, Any], providers: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Multi-firm consensus per asset class (J.P. Morgan + data/cma_providers/*.json):
      return      = median of every firm's converted arithmetic return (firm_estimates)
      volatility  = median of the firms that publish one, if at least MIN_FIRMS do; else J.P. Morgan's
      compound    = return - volatility^2 / 2
      correlation = J.P. Morgan's matrix (the only complete, internally consistent one)
    Classes with fewer than MIN_FIRMS firms are flagged low_confidence. J.P. Morgan's own numbers are kept in
    each class's "jpm" field; the per-firm detail is in "consensus"."""
    est = firm_estimates(raw, providers)
    cma = copy.deepcopy(raw)
    n_low = 0
    for k, c in cma["asset_classes"].items():
        recs = est[k]
        rets = [r["arithmetic"] for r in recs]
        vols = [r["volatility"] for r in recs if r["volatility"] is not None]
        ret = float(np.median(rets))
        vol_rule = f"median of {len(vols)} firms" if len(vols) >= MIN_FIRMS else \
            f"J.P. Morgan (only {len(vols)} firm{'s' if len(vols) != 1 else ''} publish volatility)"
        vol = float(np.median(vols)) if len(vols) >= MIN_FIRMS else float(c["volatility"])
        low = len(rets) < MIN_FIRMS
        n_low += low
        c["jpm"] = {"arithmetic": c["arithmetic"], "compound": c.get("compound"), "volatility": c["volatility"]}
        c.update(arithmetic=round(ret, 6), volatility=round(vol, 6), compound=round(ret - vol ** 2 / 2, 6))
        c["consensus"] = {
            "n_firms": len(rets), "firms": [r["firm"] for r in recs],
            "return_rule": f"median of {len(rets)} firm{'s' if len(rets) != 1 else ''}", "volatility_rule": vol_rule,
            "n_vol_firms": len(vols), "low_confidence": low,
            "return_spread": round(max(rets) - min(rets), 6) if len(rets) > 1 else 0.0,
            "estimates": [{"firm": r["firm"], "original": round(r["original"], 5), "type": r["type"],
                           "arithmetic": round(r["arithmetic"], 5),
                           "volatility": None if r["volatility"] is None else round(r["volatility"], 5),
                           "formula": r["formula"]} for r in recs]}
    n_anchored = _anchor_single_firm_classes(cma) if ANCHOR_SINGLE_FIRM else 0
    firms = [JPM] + [firm_name(p) for p in (load_providers() if providers is None else providers)]
    cma["basis"] = "consensus"
    cma["consensus_method"] = {
        "firms": firms, "min_firms": MIN_FIRMS, "low_confidence_classes": n_low,
        "return": "median across firms of the arithmetic nominal USD return (compound + sigma^2/2; real + inflation)",
        "volatility": f"median across firms that publish one (at least {MIN_FIRMS}), else J.P. Morgan",
        "correlation": "J.P. Morgan 2027 LTCMA matrix",
        "single_firm_anchor": (f"{n_anchored} classes only J.P. Morgan covers keep J.P. Morgan's view relative to "
                               f"their most correlated well-covered class (that class's consensus shift x beta)")
        if ANCHOR_SINGLE_FIRM else "off"}
    cma["source"] = {**raw["source"], "jpm_name": raw["source"]["name"],
                     "name": f"Consensus of {len(firms)} firms' capital market assumptions (median; correlations "
                             f"J.P. Morgan 2027 LTCMA)",
                     "table": "data/cma.json + data/cma_providers/*.json"}
    return cma


def _class_cov(cma: Dict[str, Any]) -> Tuple[List[str], np.ndarray]:
    classes = list(cma["asset_classes"])
    idx = {c: i for i, c in enumerate(classes)}
    corr = np.eye(len(classes))
    for a, b, rho in cma["correlations"]["pairs"]:
        if a in idx and b in idx:
            corr[idx[a], idx[b]] = corr[idx[b], idx[a]] = rho
    vol = np.array([cma["asset_classes"][c]["volatility"] for c in classes])
    return classes, np.outer(vol, vol) * corr


def _exposure(mapping: Any, classes: List[str]) -> np.ndarray:
    blend = {mapping: 1.0} if isinstance(mapping, str) else dict(mapping)
    unknown = set(blend) - set(classes)
    if unknown:
        raise ValueError(f"Unknown J.P. Morgan asset classes: {sorted(unknown)}")
    return np.array([blend.get(c, 0.0) for c in classes])


def _label(mapping: Any, cma: Dict[str, Any]) -> str:
    ac = cma["asset_classes"]
    if isinstance(mapping, str):
        return ac[mapping]["label"]
    return " / ".join(f"{w:.0%} {ac[c]['label']}" for c, w in mapping.items())


def _resolve(a: Dict[str, Any], cma, classes, cov, mu) -> Dict[str, Any]:
    """Return {ret, vol, e, link, label} for one product's assumptions block."""
    m = a.get("method")
    if m not in METHODS:
        raise ValueError(f"assumptions.method must be one of {METHODS}, got {m!r}")
    if m == "jpm":
        mapping = a.get("blend") or a.get("class")
        e = _exposure(mapping, classes)
        vol = float(e @ cov @ e) ** 0.5
        if cma.get("basis") == "consensus":
            keys = [mapping] if isinstance(mapping, str) else list(mapping)
            ns = [cma["asset_classes"][c]["consensus"]["n_firms"] for c in keys]
            how = (f"median of {ns[0]} firms" if len(ns) == 1 else f"medians of {min(ns)}-{max(ns)} firms")
            how += " (low confidence)" if min(ns) < MIN_FIRMS else ""
            label = f"{_label(mapping, cma)}, consensus: {how}; correlations J.P. Morgan 2027 LTCMA"
        else:
            label = f"{_label(mapping, cma)}, J.P. Morgan 2027 LTCMA"
        return {"ret": float(e @ mu), "vol": vol, "e": e, "link": 1.0, "label": label}
    if m == "provider":
        vol = float(a["volatility"])
        ret = a.get("arithmetic")
        ret = float(ret) if ret is not None else float(a["compound"]) + vol ** 2 / 2
        e = _exposure(a["correlation_proxy"], classes)
        # Optional: correlation with the proxy class (default 1 = borrow the proxy's correlations unchanged).
        link = float(a.get("correlation_with_proxy", 1.0))
        return {"ret": ret, "vol": vol, "e": e, "link": link,
                "label": f"{a.get('provider', 'provider')} ({a.get('as_of', 'n/a')}); correlations of "
                         f"{_label(a['correlation_proxy'], cma)}"}
    if m == "contractual":
        e = _exposure(a.get("correlation_proxy", CASH_CLASS), classes)
        return {"ret": float(a["rate"]), "vol": float(a.get("volatility", 0.0)), "e": e,
                "link": float(a.get("correlation_with_proxy", 1.0)),
                "label": "contractual rate"}
    # capm
    ac = cma["asset_classes"]
    rf, rm = ac[CASH_CLASS]["arithmetic"], ac[EQUITY_CLASS]["arithmetic"]
    beta, vol, rho = float(a["beta"]), float(a["volatility"]), float(a["corr_us_large_cap"])
    return {"ret": rf + beta * (rm - rf), "vol": vol, "e": _exposure(EQUITY_CLASS, classes),
            "link": max(-1.0, min(1.0, rho)),
            "label": f"CAPM: cash + beta {beta:.2f} x J.P. Morgan equity premium; history {a.get('window', '')}"}


def _corr(i: Dict[str, Any], j: Dict[str, Any], cov: np.ndarray) -> float:
    vi, vj = float(i["e"] @ cov @ i["e"]), float(j["e"] @ cov @ j["e"])
    if vi <= 0 or vj <= 0:
        return 0.0
    return i["link"] * j["link"] * float(i["e"] @ cov @ j["e"]) / (vi * vj) ** 0.5


def _inflation_link(r: Dict[str, Any], method: str, cma: Dict[str, Any], classes: List[str], cov: np.ndarray):
    """Correlation of the product's return shock with the inflation shock (J.P. Morgan's U.S. Inflation column,
    exposure-weighted like any other correlation) and the inflation pass-through of its asset classes
    (cma.json inflation.pass_through: TIPS principal indexation, cash yields resetting a year later). Contractual
    products (fixed rates) and CAPM products get no pass-through."""
    inf = cma.get("inflation") or {}
    rho = inf.get("correlations") or {}
    vols = np.sqrt(np.diag(cov))
    e = r["e"]
    v = float(e @ cov @ e)
    c = r["link"] * float(sum(e[i] * vols[i] * rho.get(k, 0.0) for i, k in enumerate(classes))) / v ** 0.5 if v > 0 else 0.0
    b0 = b1 = 0.0
    if method in ("jpm", "provider"):
        for k, pt in (inf.get("pass_through") or {}).items():
            if k in classes:
                w = float(e[classes.index(k)])
                if pt.get("lag", 0):
                    b1 += w * float(pt["beta"])
                else:
                    b0 += w * float(pt["beta"])
    return {"corr_inflation": round(max(-1.0, min(1.0, c)), 3), "inflation_beta": round(b0, 3),
            "inflation_beta_lag": round(b1, 3)}


def apply_cma(products: List[Dict[str, Any]], overrides: List[List[Any]], cma: Dict[str, Any]):
    """Return (products, correlation overrides, summary). Products with an `assumptions` block (or listed in
    cma.json's product_map) get return, volatility and correlations from it; others keep their own numbers."""
    classes, cov = _class_cov(cma)
    mu = np.array([cma["asset_classes"][c]["arithmetic"] for c in classes])
    eq = {"e": _exposure(EQUITY_CLASS, classes), "link": 1.0}
    pmap = {k: v for k, v in cma.get("product_map", {}).items() if not k.startswith("_")}
    src = cma["source"]

    out = copy.deepcopy(products)
    resolved: Dict[str, Dict[str, Any]] = {}
    rows = []
    for p in out:
        a = p.get("assumptions")
        if a is None and p["id"] in pmap:
            m = pmap[p["id"]]
            a = {"method": "jpm", "blend": m} if isinstance(m, dict) else {"method": "jpm", "class": m}
        if a is None:
            continue
        r = _resolve(a, cma, classes, cov, mu)
        resolved[p["id"]] = r
        corr_eq = _corr(r, eq, cov)
        p.update(expected_return=round(r["ret"], 5), volatility=round(r["vol"], 5), corr_equity=round(corr_eq, 3))
        p.update(_inflation_link(r, a["method"], cma, classes, cov))
        if "assumptions" not in p:  # products.json entries: prepend where the numbers came from
            old = p.get("source", "")
            p["source"] = (f"Return {r['ret']:.2%} (arithmetic), volatility {r['vol']:.2%}: {r['label']} "
                           f"({src['table']}, as of {src['as_of']})." + (f" Other fields: {old}" if old else ""))
        rows.append({"product_id": p["id"], "method": a["method"], "basis": r["label"], "expected_return": r["ret"],
                     "volatility": r["vol"], "corr_equity": corr_eq})

    ids = list(resolved)
    keep = [o for o in overrides if not (o[0] in resolved and o[1] in resolved)]
    pairs = []
    for k, a in enumerate(ids):
        for b in ids[k + 1:]:
            pairs.append([a, b, round(_corr(resolved[a], resolved[b], cov), 3)])
    methods = {}
    for r in rows:
        methods[r["method"]] = methods.get(r["method"], 0) + 1
    summary = {"source": src, "inflation": cma.get("inflation"), "products": rows, "methods": methods,
               "basis": cma.get("basis", "jpm"), "consensus_method": cma.get("consensus_method"),
               "consensus": [{"class": k, "label": c["label"], **{x: c["consensus"][x] for x in (
                   "n_firms", "firms", "return_rule", "volatility_rule", "low_confidence", "return_spread")},
                   "return": c["arithmetic"], "volatility": c["volatility"], "jpm_return": c["jpm"]["arithmetic"],
                   "jpm_volatility": c["jpm"]["volatility"]}
                  for k, c in cma["asset_classes"].items() if "consensus" in c and c["consensus"]["n_firms"] > 1],
               "unmapped": [p["id"] for p in out if p["id"] not in resolved],
               "history_check": cma.get("history_check")}
    return out, keep + pairs, summary


def load_universe(include_extra: bool = True, extra_products: Optional[List[Dict[str, Any]]] = None,
                  basis: str = DEFAULT_BASIS):
    """data/products.json plus every data/universe/*.json file (and `extra_products`), with assumptions applied.
    Returns (products, correlation overrides, summary)."""
    pf = json.loads(PRODUCTS_PATH.read_text())
    items = list(pf["products"])
    overrides = list(pf.get("correlation_overrides", []))
    files = []
    if include_extra and UNIVERSE_DIR.is_dir():
        for f in sorted(f for f in UNIVERSE_DIR.glob("*.json") if not f.name.startswith("_")):
            data = json.loads(f.read_text())
            files.append({"file": f.name, "group": data.get("group", ""), "count": len(data.get("products", []))})
            items.extend(data.get("products", []))
    items.extend(extra_products or [])
    seen = {}
    for p in items:
        if p["id"] in seen:
            raise ValueError(f"Duplicate product id {p['id']!r} in the universe")
        seen[p["id"]] = True
    _check(items)
    out, ov, summary = apply_cma(items, overrides, load_cma(basis=basis))
    summary["files"] = files
    return out, ov, summary


def _check(items: List[Dict[str, Any]]) -> None:
    """Reject malformed products early, with the product id in the message."""
    from models import ASSET_CLASSES, TAX_CLASSES
    for p in items:
        pid = p.get("id", "?")
        if p.get("tax_class", "equity") not in TAX_CLASSES:
            raise ValueError(f"{pid}: tax_class {p.get('tax_class')!r} is not one of {TAX_CLASSES}")
        if p.get("asset_class", "equity") not in ASSET_CLASSES:
            raise ValueError(f"{pid}: asset_class {p.get('asset_class')!r} is not one of {ASSET_CLASSES}")
        for k in ("expense_ratio", "exit_charge"):
            v = p.get(k, 0.0)
            if not isinstance(v, (int, float)) or not 0 <= v <= 1:
                raise ValueError(f"{pid}: {k} must be a fraction between 0 and 1, got {v!r}")
