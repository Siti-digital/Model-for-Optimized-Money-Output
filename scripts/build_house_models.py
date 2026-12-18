"""Build the firm's five house model portfolios (data/house_models.json), one per risk-profile level.

Rule-based, like published target-risk model families (Morningstar target-risk indexes, Vanguard LifeStrategy):
a fixed equity share per risk level, broad index funds, market-weight splits. NO return forecast is used, so the
models are an independent benchmark for the optimizer's mixes (a mix built from forecasts has to beat them).

Rules (all inputs are the profile definitions in src/risk.py and the house policy in data/policy.json):
  Equity share      midpoint of the level's equity range (risk.PROFILES): 25 / 40 / 55 / 70 / 85%.
  Equity split      approximate global market weights: US 62%, developed ex-US 28%, emerging 10% (international is
                    38% of equity, inside the policy's 20-40% band).
  US equity         S&P 500 fund (EQ) up to the policy's per-fund cap; anything above it goes to mid caps (MID) and
                    small caps (SML) in about 60/40 (each within the satellite cap), approximating the total US
                    market; any remainder goes to the global core fund (WORLD).
  Bonds             the rest. Inflation-protected (TIPS) 15% of bonds; short-term (SHORT) 20 / 15 / 10 / 5 / 0% of
                    bonds by level (more liquidity for cautious investors); the remainder in the aggregate bond fund
                    (BD) up to the cap, then its components in index-like proportions: Treasuries (ITT) 45%,
                    mortgages (MBS) 27%, investment-grade corporates (IGC) 28%.
  Clean-up          weights rounded to whole percent; positions under the policy minimum merged into the largest
                    holding of the same asset class.
Every model is checked against the house policy and the level's limits; the build stops if one fails.

Usage (from the repo root): python3 scripts/build_house_models.py
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from engine import correlation_matrix  # noqa: E402
from frontier import _prepare, _satisfies  # noqa: E402
from models import Holding, Persona  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from risk import PROFILES  # noqa: E402

OUT = ROOT / "data" / "house_models.json"
EQUITY_SPLIT = {"US": 0.62, "DEV": 0.28, "EM": 0.10}
US_OVERFLOW = {"MID": 0.6, "SML": 0.4}
TIPS_SHARE = 0.15
SHORT_SHARE = {1: 0.20, 2: 0.15, 3: 0.10, 4: 0.05, 5: 0.0}
AGG_COMPONENTS = {"ITT": 0.45, "MBS": 0.27, "IGC": 0.28}
FUNDS = {"US": "EQ", "DEV": "INTL", "EM": "EM", "TIPS": "TIPS", "SHORT": "SHORT", "AGG": "BD"}


def model_persona(level: int) -> Persona:
    _, name, band, eq, (c, g, s) = PROFILES[level - 1]
    return Persona(name=f"house model {level}", age=50, retirement_age=65, horizon_age=95, annual_spending_real=0.0,
                   inflation=0.024, max_volatility=band[1], min_success_probability=0.85,
                   current_portfolio=[Holding("EQ", 1.0, 1.0, "trad_ira")], min_volatility=band[0],
                   equity_min=eq[0], equity_max=eq[1], max_commodity_weight=c, max_gold_weight=g,
                   max_single_commodity_weight=s, risk_level=level)


def rule_weights(level: int, cap: float, min_pos: float, sat_cap: float = 0.10) -> dict:
    _, _, _, (eq_lo, eq_hi), _ = PROFILES[level - 1]
    equity = round((eq_lo + eq_hi) / 2, 4)
    bonds = 1.0 - equity
    w: dict = {}
    us = equity * EQUITY_SPLIT["US"]
    w["EQ"] = min(us, cap)
    over = max(0.0, us - cap)
    if over > 0:  # about 60/40 mid / small caps, each within the satellite cap; any rest in the global core fund
        mid = min(over * US_OVERFLOW["MID"], sat_cap)
        sml = min(over - mid, sat_cap)
        w["MID"], w["SML"] = mid, sml
        if over - mid - sml > 1e-9:
            w["WORLD"] = over - mid - sml
    w["INTL"] = equity * EQUITY_SPLIT["DEV"]
    w["EM"] = equity * EQUITY_SPLIT["EM"]
    w["TIPS"] = bonds * TIPS_SHARE
    w["SHORT"] = bonds * SHORT_SHARE[level]
    agg = bonds - w["TIPS"] - w["SHORT"]
    w["BD"] = min(agg, cap)
    for k, share in AGG_COMPONENTS.items():
        if agg > cap:
            w[k] = (agg - cap) * share
    # whole percent (largest remainder), then merge positions under the minimum into the biggest of their class
    w = {k: v for k, v in w.items() if v > 1e-9}
    units = {k: v * 100 for k, v in w.items()}
    r = {k: int(np.floor(v)) for k, v in units.items()}
    for k in sorted(units, key=lambda k: -(units[k] - r[k]))[:100 - sum(r.values())]:
        r[k] += 1
    w = {k: v / 100 for k, v in r.items() if v > 0}
    equity_ids, bond_ids = {"EQ", "MID", "SML", "WORLD", "INTL", "EM"}, {"BD", "ITT", "MBS", "IGC", "TIPS", "SHORT"}
    for k in [k for k, v in w.items() if v < min_pos - 1e-9]:
        group = equity_ids if k in equity_ids else bond_ids
        dest = max((j for j in w if j in group and j != k and w[j] >= min_pos), key=lambda j: w[j])
        w[dest] += w.pop(k)
    return w


def main() -> None:
    items, overrides, market = load_universe()
    products = products_from_list(items)
    order = list(products)
    corr = correlation_matrix(products, order, overrides)
    policy = json.loads((ROOT / "data" / "policy.json").read_text())
    cap, min_pos = policy["core"]["max_weight"], policy.get("min_position", 0.0)
    models = []
    for level, name, band, eq, caps in PROFILES:
        w = rule_weights(level, cap, min_pos, policy.get("satellite_max_weight", 0.10))
        persona = model_persona(level)
        f, _, _, _ = _prepare(persona, products, order, corr, policy)
        vec = np.array([w.get(p, 0.0) for p in order])
        if not _satisfies(vec, f["bounds"], f["cons"], 1e-9):
            raise SystemExit(f"House model {level} breaks the policy or the profile limits: {w}")
        vol = float(np.sqrt(vec @ f["cov"] @ vec))
        ret = float(f["mu"] @ vec)
        models.append({"level": level, "name": name, "method": "rule-based (no forecasts)",
                       "equity_share": round(sum(v for k, v in w.items() if k in ("EQ", "MID", "SML", "WORLD", "INTL", "EM")), 4),
                       "weights": {k: round(v, 4) for k, v in sorted(w.items(), key=lambda kv: -kv[1])},
                       "volatility": round(vol, 5), "expected_return_after_fees": round(ret, 5),
                       "inside_volatility_band": bool(band[0] - 1e-9 <= vol <= band[1] + 1e-9),
                       "limits": {"volatility_band": band, "equity_range": eq,
                                  "commodity": caps[0], "gold": caps[1], "single_commodity": caps[2]}})
        print(f"{level} {name:<24} equity {models[-1]['equity_share']:.0%}  vol {vol:.2%} "
              f"({'in' if models[-1]['inside_volatility_band'] else 'OUTSIDE'} band {band[0]:.0%}-{band[1]:.1%})  "
              f"ret {ret:.2%}  " + " / ".join(f"{k} {v:.0%}" for k, v in models[-1]["weights"].items()))
    out = {
        "_note": "The firm's five house model portfolios, one per risk level. Rule-based (scripts/build_house_models.py):"
                 " equity share = the midpoint of the level's equity range; equity split by approximate global market"
                 " weight (US 62%, developed ex-US 28%, emerging 10%); bonds in broad index funds with TIPS and a"
                 " short-term sleeve. No return forecast is used, so the models are an independent benchmark. The"
                 " volatility and expected return shown use the current market assumptions for reference only.",
        "built": date.today().isoformat(),
        "method": "rule-based target-risk models",
        "reference_assumptions": market["source"]["name"],
        "models": models,
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
