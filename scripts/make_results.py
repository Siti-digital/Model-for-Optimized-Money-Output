"""Build the submission deliverables (no network), on the full 8-step engine:

  results/results.csv, results/results.json   one row per persona x strategy x age x return model (fixed schema)
  results/sources.csv                         every data series, official file, assumption, forecast firm and price
                                              history behind the results
  dataset/*.csv, dataset/dataset.xlsx         the snapshots, downloadable without authentication

Strategies per persona: the recommended plan, the runner-up, the client's own proposal (if any), the best mean-CVaR
mix and today's portfolio with the best retirement choices, each against today's plan, under every return model
(normal, Student t, bootstrap, GARCH, Heston, regime, Merton, t-copula) on the same futures.

    python scripts/make_results.py [--paths 2000] [--model-paths 2000] [--personas reference_couple,...]
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import personas as pz  # noqa: E402
import pipeline_trace as pt  # noqa: E402
from cma import load_universe  # noqa: E402

SCHEMA = ["persona_id", "persona_name", "strategy_id", "strategy_label", "strategy_role", "evaluation_age", "model",
          "median_wealth_ci", "median_wealth_pi", "net_benefit_median", "p10_wealth_pi", "p90_wealth_pi",
          "ce_spending_ci", "ce_spending_pi", "ce_gain", "ruin_ci", "ruin_pi", "model_vote", "strategy_verdict",
          "persona_verdict", "switching_cost", "breakeven_age", "hard_limits_pass", "cma_mode", "n_paths", "seed",
          "tax_year", "units", "snapshot_date"]
TAX_YEAR = 2026
UNITS = "after-tax wealth and spending in today's (2026) dollars; ruin_* and ce_gain are fractions"
# dollars as whole numbers, fractions to 4 decimals: no scientific notation, and net_benefit = pi - ci exactly
MONEY = ("median_wealth_ci", "median_wealth_pi", "net_benefit_median", "p10_wealth_pi", "p90_wealth_pi",
         "ce_spending_ci", "ce_spending_pi", "switching_cost")
FRACTIONS = ("ce_gain", "ruin_ci", "ruin_pi")
AGES = (60, 70, 80, 90)
SNAPSHOT_DATE = json.loads((ROOT / "data/snapshots/manifest.json").read_text()).get("generated_at", "")[:10]


def _capture():
    """Keep the pipeline's own candidates, specs and schedules (to re-simulate strategies under every model)."""
    cap = {}
    orig = pt._simulate_all

    def spy(*args, **kw):
        cap.setdefault("args", args)  # the first call simulates every plan (later ones re-check a few on fresh futures)
        return orig(*args, **kw)
    pt._simulate_all = spy
    return cap, orig


def strategies(tr, cands):
    by_id = {f"c{i}": c for i, c in enumerate(cands)}
    rec = tr["recommendation"]
    ev = tr["evaluator"]
    ranking = ev["ranking"]
    mix_type = {m["id"]: m["type"] for m in tr["optimizer"]["mixes"]}
    cand_meta = {c["id"]: c for c in tr["optimizer"]["candidates"]}
    out = [("recommended", rec["best_id"])]
    if ev["verdict"].get("runner_up_id"):
        out.append(("runner_up", ev["verdict"]["runner_up_id"]))
    # every client proposal (best retirement choices for each), then the best mean-CVaR mix
    seen_mix = []
    for c in ranking:
        mid = cand_meta[c]["mix_id"]
        if mix_type.get(mid) == "PI" and mid not in seen_mix:
            seen_mix.append(mid)
            out.append(("client_proposal" if len(seen_mix) == 1 else f"client_proposal_{len(seen_mix)}", c))
    cid = next((c for c in ranking if mix_type.get(cand_meta[c]["mix_id"]) == "cvar"), None)
    if cid:
        out.append(("milp", cid))
    cid = next((c for c in ranking if cand_meta[c]["is_ci"]), None)
    if cid and cid != rec["ci_id"]:
        out.append(("current_investments_new_choices", cid))
    seen, res = set(), []
    for role, cid in out:
        if cid in by_id and cid not in seen:
            seen.add(cid)
            res.append((role, cid, by_id[cid]))
    return res


def rows_for(pid, tr, persona, products, order, corr, cands, specs, sched_for, model_paths, seed, n_paths):
    from engine import evaluate, market_shocks
    from evaluator import certainty_equivalent_spending
    from scenario_models import MODELS
    ev = tr["evaluator"]
    v = ev["verdict"]
    crra = v["config"]["crra"]
    hurdle = v["hurdle"]
    ci_c = next(c for c in cands if c.label == pt.CI_LABEL)
    strat = strategies(tr, cands)
    # the recommended plan is re-simulated with its chosen transition (1035 exchanges, phased sales), like the headline
    spec_for = lambda c: None if c.is_ci else (pt.TRANSITION_SPECS.get(c.label) or specs.get(c.mix))  # noqa: E731
    name = tr["inputs"]["persona"]["name"]
    rows, votes = [], {}
    results = {}
    for m in ("normal", "student_t") + MODELS:
        p2 = dataclasses.replace(persona, return_distribution=m)
        sh = market_shocks(p2, products, order, corr, model_paths, seed=seed)
        for c in [ci_c] + [x[2] for x in strat]:
            if (m, c.label) in results:
                continue
            r, paths = evaluate(p2, products, c, sh, order, corr, trad_schedule=sched_for(c), transition=spec_for(c))
            w = paths[:, r.extra["eval_t"]].astype(float)
            results[(m, c.label)] = (r, paths, certainty_equivalent_spending(r, w, crra))
    for role, cid, c in strat:
        checks = ev["checks"].get(cid, {})
        eng = tr["engine"].get(cid, {})
        votes[cid] = []
        for m in ("normal", "student_t") + MODELS:
            r, paths, ce = results[(m, c.label)]
            rc, pc, cec = results[(m, ci_c.label)]
            gain = ce / max(cec, 1e-9) - 1
            votes[cid].append(gain >= hurdle)
            for age in AGES:
                t = age - persona.age
                if not 0 <= t < paths.shape[1]:
                    continue
                rows.append({
                    "persona_id": pid, "persona_name": name, "strategy_id": cid, "strategy_label": c.label,
                    "strategy_role": role, "evaluation_age": age, "model": m,
                    "median_wealth_ci": round(float(np.median(pc[:, t]))),
                    "median_wealth_pi": round(float(np.median(paths[:, t]))),
                    "net_benefit_median": round(float(np.median(paths[:, t]))) - round(float(np.median(pc[:, t]))),
                    "p10_wealth_pi": float(np.quantile(paths[:, t], 0.1)),
                    "p90_wealth_pi": float(np.quantile(paths[:, t], 0.9)),
                    "ce_spending_ci": cec, "ce_spending_pi": ce, "ce_gain": gain,
                    "ruin_ci": 1 - rc.success_probability, "ruin_pi": 1 - r.success_probability,
                    "model_vote": gain >= hurdle, "strategy_verdict": "recommended" if role == "recommended" else
                    ("retain" if gain < hurdle else "switch"), "persona_verdict": v["verdict"],
                    "switching_cost": eng.get("switch", {}).get("total"), "breakeven_age": checks.get("breakeven_age"),
                    "hard_limits_pass": checks.get("feasible"), "cma_mode": tr["inputs"]["market"].get("basis"),
                    "n_paths": model_paths, "seed": seed, "tax_year": TAX_YEAR, "units": UNITS,
                    "snapshot_date": SNAPSHOT_DATE})
    return rows, {cid: float(np.mean(x)) for cid, x in votes.items()}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=2000)
    ap.add_argument("--model-paths", type=int, default=2000)  # the same as the main run, so every figure agrees
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--personas", default=",".join(p["id"] for p in pz.list_personas()))
    a = ap.parse_args(argv)
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    items, ov, mk = load_universe()
    rows, summary = [], {}
    for pid in a.personas.split(","):
        t0 = time.time()
        d, extra = pz.load(pid, {p["id"] for p in items})
        products = pt.products_from_list(items + extra)
        persona = pt.persona_from_dict(d)
        cap, orig = _capture()
        try:
            tr = pt.build_trace(persona, products, n_paths=a.paths, seed=a.seed, correlations=ov, market=mk)
        finally:
            pt._simulate_all = orig
        persona_r, products_r, cands, _sh, order, corr, sched_for, specs = cap["args"]
        r, share = rows_for(pid, tr, persona_r, products_r, order, corr, cands, specs, sched_for, a.model_paths,
                            a.seed, a.paths)
        rows += r
        v = tr["evaluator"]["verdict"]
        rec = tr["recommendation"]
        best = next(c for c in tr["optimizer"]["candidates"] if c["id"] == rec["best_id"])
        summary[pid] = {
            "persona_name": tr["inputs"]["persona"]["name"], "verdict": v["verdict"], "recommended": best["label"],
            "reason": v["reason"], "ce_gain_vs_current": v["ces_gain_vs_ci"],
            "ce_gain_by_risk_aversion": v.get("ce_gain_by_gamma"), "model_vote_share": share,
            "confirmation": tr["evaluator"].get("confirmation", {}).get("text"),
            "balance_sheet": tr["inputs"].get("balance_sheet", {}).get("text"),
            "risk": tr.get("risk"), "validation": tr.get("validation"),
            "backtest_full_period": (tr.get("backtest") or {}).get("full_period"),
            # the 1/3/5/10-year windows to the latest month (with when each plan got back level with today's after
            # its switching cost), rolling start dates, the test period and which funds used a stand-in
            "backtest_windows": _bt_windows(tr.get("backtest") or {}),
            "action_calendar": rec.get("calendar"), "alternatives": rec.get("alternatives"),
            "persona_notes": tr["inputs"]["persona"].get("notes") or [],
            "runtime_seconds": round(time.time() - t0, 1),
        }
        print(f"  {pid}: {v['verdict'].upper()} ({best['label'][:60]}) in {time.time() - t0:.0f}s", flush=True)
    df = pd.DataFrame(rows, columns=SCHEMA)
    for c in MONEY:
        df[c] = pd.to_numeric(df[c], errors="coerce").round(0).astype("Int64")
    for c in FRACTIONS:
        df[c] = pd.to_numeric(df[c], errors="coerce").round(4)
    df.to_csv(out_dir / "results.csv", index=False, float_format="%.4f", lineterminator="\n")
    meta = {"tax_year": TAX_YEAR, "units": UNITS, "snapshot_date": SNAPSHOT_DATE, "paths_main_run": a.paths,
            "paths_per_return_model": a.model_paths, "seed": a.seed,
            "notes": ["Rows cover the evaluation ages 60, 70, 80 and 90 that fall inside each persona's life from today: "
                      "the Texas retiree is already 62, so it has no age-60 rows.",
                      "Each row re-simulates the plan under one return model on 2,000 futures with the same seed as the "
                      "main run; the 'normal' rows use exactly the main run's futures, so they match the persona "
                      "summaries.",
                      "backtest_windows covers today's plan, the proposal and the recommendation only, so it reaches as far "
                      "back as their funds' histories allow (2014 or earlier); backtest_full_period is the common window "
                      "of every tested mix, which a fund launched in June 2020 shortens for some personas."]}
    out = df.astype(object).where(df.notna(), None)
    (out_dir / "results.json").write_text(json.dumps({"schema": SCHEMA, "meta": meta, "personas": summary,
                                                      "rows": out.to_dict(orient="records")}, indent=1, default=float))
    write_sources(out_dir)
    try:
        write_dataset()
    except ImportError as e:  # openpyxl missing: the CSVs are still written
        print(f"dataset.xlsx skipped ({e})")
    print(f"results: {len(df)} rows -> results/results.csv, results.json; sources.csv; dataset/")


def _bt_windows(bt: dict) -> dict:
    """Windows from the today / proposal / recommendation back-test (longest history), else the all-mix one."""
    keep = ("CI", "REC")
    if (bt.get("core") or {}).get("full_period"):
        bt = dict(bt["core"], basis="today's plan, the proposal and the recommendation only")
    return {"basis": bt.get("basis", "every tested mix (common window)"), "test_period": bt.get("test_period"),
            "full_period": bt.get("full_period"),
            "trailing": [x for x in bt.get("trailing") or [] if x.get("plan_id") in keep
                         or str(x.get("plan_id", "")).startswith("PI")],
            "rolling": [x for x in bt.get("rolling") or [] if x.get("plan_id") in keep
                        or str(x.get("plan_id", "")).startswith("PI")],
            "stand_ins": [c for c in bt.get("coverage") or [] if c.get("proxy") or c.get("proxied_months_in_test")]}


def write_sources(out_dir: Path) -> None:
    rows = []
    man = json.loads((ROOT / "data/snapshots/manifest.json").read_text())
    for r in man["series"]:
        rows.append({"kind": "data_series", "id": r["series_id"], "description": r["source_name"],
                     "tier": r["source_tier"], "url": r["source_url"], "as_of": r["as_of"],
                     "retrieved_at": r["retrieved_at"], "sha256": r["sha256"], "licence": r["licence_note"],
                     "file": f"data/snapshots/{r['snapshot_file']}", "is_synthetic": 0, "verified": 1})
    off = json.loads((ROOT / "data/official/sources.json").read_text())
    vals = json.loads((ROOT / "data/official/values.json").read_text())
    for sid, s in off.items():
        used = [k for k, v in vals.items() if v["source_id"] == sid]
        rows.append({"kind": "official_file", "id": sid, "description": f"{s['title']} (values: {', '.join(used)})",
                     "tier": "official_static", "url": s["url"], "as_of": "", "retrieved_at": s["retrieved_at"],
                     "sha256": s.get("sha256", ""), "licence": s["licence_note"], "file": s.get("local_file", ""),
                     "is_synthetic": 0, "verified": int(s["status"] == "pinned")})
    for x in json.loads((ROOT / "data/assumptions.json").read_text())["assumptions"]:
        rows.append({"kind": "assumption", "id": x["id"], "description": f"{x['rationale']} [used by {x['used_by']}]",
                     "tier": "assumption", "url": "", "as_of": "", "retrieved_at": "", "sha256": "",
                     "licence": "", "file": "data/assumptions.json", "is_synthetic": 1, "verified": 0})
    from provenance import sources_report
    rep = sources_report()
    for f in rep["cma"]["firms"]:
        rows.append({"kind": "capital_market_assumptions", "id": f["file"], "description": f"{f['firm']}: {f['name']}",
                     "tier": "published", "url": f.get("url") or "", "as_of": f.get("as_of") or "", "retrieved_at": "",
                     "sha256": "", "licence": "quoted with attribution", "file": f"data/cma_providers/{f['file']}",
                     "is_synthetic": 0, "verified": 1})
    src = rep["cma"]["source"] or {}
    rows.append({"kind": "capital_market_assumptions", "id": "cma.json", "description": src.get("name", ""),
                 "tier": "published", "url": src.get("url", ""), "as_of": src.get("as_of", ""),
                 "retrieved_at": src.get("retrieved", ""), "sha256": "", "licence": src.get("terms", ""),
                 "file": "data/cma.json", "is_synthetic": 0, "verified": 1})
    hist = rep["price_history"]["manifest"] or {}
    for t, h in (hist.items() if isinstance(hist, dict) else []):
        if not isinstance(h, dict):
            continue
        rows.append({"kind": "price_history", "id": t, "description": f"monthly total return {h.get('first')} to "
                     f"{h.get('last')}", "tier": "market_data", "url": h.get("source") or h.get("url") or "",
                     "as_of": h.get("last") or "", "retrieved_at": h.get("retrieved") or "", "sha256": "",
                     "licence": "Yahoo Finance adjusted close", "file": f"data/market/history/{t}.csv",
                     "is_synthetic": 0, "verified": 1})
    pd.DataFrame(rows).to_csv(out_dir / "sources.csv", index=False, lineterminator="\n")


DATASET_NOTES = """# Dataset: licences and known gaps

Every file here is public and downloadable without a login. Sources and terms per series: `manifest.json`
(sheet `manifest` in `dataset.xlsx`) and `DATA_LICENSES.md` in the repository.

## Third-party content
- `market_monthly.csv`: monthly total returns and trailing dividend yields **derived** from Yahoo Finance adjusted
  close prices (unofficial source, research use). Only derived returns are shared, never raw prices, fund NAVs or
  fund data.
- `fred_monthly.csv`: FRED series. Five are third-party and remain their owners' property: `SP500` (S&P Dow Jones
  Indices) and `NASDAQCOM` (Nasdaq), included as monthly returns only; `VIXCLS` (Cboe); `BAMLC0A0CM` and
  `BAMLH0A0HYM2` (ICE Data Indices), included as month-end values under FRED's terms of use.
- Everything else is US government work (BLS, BEA, Treasury, IRS, SEC EDGAR) in the public domain.

## Known gaps
- `bls_monthly.csv`: 2 blank values (months BLS did not publish).
- `market_monthly.csv`: 80 blank `dividend_yield_ttm` values (funds without 12 months of distributions yet).
- `fund_fees.csv`: `fees_asof` is the month-end of the prospectus date, so 8 rows show a date 1-5 days after `filed`.
- Fields blank in `fund_fees.csv` are fees a fund does not charge (loads, 12b-1, redemption) or did not report.

## Added for the results
- `personas.csv`: the five fictional personas and their documented assumptions.
- `proxy_mapping.csv`: for each product, the fund whose history is used and the stand-in (proxy) used before that
  fund existed; the back-test and crisis replays rely on these.
- `irs_mortality_2026.csv`: the IRS 2026 mortality table (also in `manifest.json`).
"""


def _personas_table() -> pd.DataFrame:
    rows = []
    for meta in pz.list_personas():
        d, _ = pz.load(meta["id"], set())
        o = d.get("options") or {}
        rows.append({"persona_id": meta["id"], "name": d.get("name"), "age": d.get("age"),
                     "retirement_age": d.get("retirement_age"), "horizon_age": d.get("horizon_age"),
                     "filing_status": d.get("filing_status"), "state": d.get("state"),
                     "state_tax_rate": d.get("state_tax_rate"), "annual_spending_real": d.get("annual_spending_real"),
                     "inflation": d.get("inflation"), "annual_income": d.get("annual_income"),
                     "social_security_fra_benefit": d.get("social_security_fra_benefit"),
                     "db_pension": (d.get("db_pension") or {}).get("annual_benefit"),
                     "risk_tolerance": o.get("risk_tolerance") or d.get("risk_tolerance"),
                     "liquidity_need_months": o.get("liquidity_need_months"),
                     "max_volatility": d.get("max_volatility"), "min_success_probability": d.get("min_success_probability"),
                     "total_invested": sum(h["value"] for h in d.get("current_portfolio", [])),
                     "holdings": "; ".join(f"{h['product_id']} {h['account']} ${h['value']:,.0f}"
                                           for h in d.get("current_portfolio", [])),
                     "withdrawal_rule": o.get("withdrawal_rule"), "advisory_fee_pi": o.get("advisory_fee_pi"),
                     "assumptions": " | ".join(o.get("assumptions") or []), "is_synthetic": True})
    return pd.DataFrame(rows)


def _proxy_table() -> pd.DataFrame:
    from backtest.data import product_returns
    items, _, _ = load_universe()
    rows = []
    for p in items:
        try:
            s, pv = product_returns(p)
        except Exception as e:  # noqa: BLE001
            s, pv = {}, {"source": f"error: {e}"}
        rows.append({"product_id": p["id"], "name": p.get("name"), "history_source": pv.get("source"),
                     "stand_in_before_inception": pv.get("proxy"), "first_month": pv.get("first"),
                     "last_month": pv.get("last"), "months": len(s or {})})
    return pd.DataFrame(rows)


def write_dataset() -> None:
    ds = ROOT / "dataset"
    ds.mkdir(exist_ok=True)
    snap = ROOT / "data/snapshots"
    files = sorted(snap.glob("*.csv"))
    for f in files:
        shutil.copy(f, ds / f.name)
    for f in ("assumptions.json",):
        shutil.copy(ROOT / "data" / f, ds / f)
    man_d = json.loads((snap / "manifest.json").read_text())
    man_d["series"].append({"series_id": "IRS_MORTALITY_2026", "unit": "q(x), probability of death within the year",
                            "as_of": "2026-01-01", "source_name": "IRS 2026 mortality tables (Notice 2025-40)",
                            "source_tier": "official", "source_url": "https://www.irs.gov/pub/irs-drop/n-25-40.pdf",
                            "retrieved_at": "", "sha256": "", "licence_note": "US government work, public domain",
                            "snapshot_file": "irs_mortality_2026.csv"})
    (ds / "manifest.json").write_text(json.dumps(man_d, indent=1))
    shutil.copy(snap / "yahoo_gate_report.json", ds / "yahoo_gate_report.json")
    mort = json.loads((ROOT / "data/official/irs_mortality_2026.json").read_text())["q"]
    pd.DataFrame(mort).to_csv(ds / "irs_mortality_2026.csv", index=False, lineterminator="\n")
    man = pd.DataFrame(man_d["series"])
    personas = _personas_table()
    personas.to_csv(ds / "personas.csv", index=False, lineterminator="\n")
    proxies = _proxy_table()
    proxies.to_csv(ds / "proxy_mapping.csv", index=False, lineterminator="\n")
    (ds / "LICENSES_AND_NOTES.md").write_text(DATASET_NOTES)
    with pd.ExcelWriter(ds / "dataset.xlsx") as xw:
        man.to_excel(xw, sheet_name="manifest", index=False)
        for f in files:
            pd.read_csv(f).to_excel(xw, sheet_name=f.stem[:31], index=False)
        pd.DataFrame(mort).to_excel(xw, sheet_name="irs_mortality_2026", index=False)
        personas.to_excel(xw, sheet_name="personas", index=False)
        proxies.to_excel(xw, sheet_name="proxy_mapping", index=False)
        pd.DataFrame(json.loads((ROOT / "data/assumptions.json").read_text())["assumptions"]).astype(str).to_excel(
            xw, sheet_name="assumptions", index=False)


if __name__ == "__main__":
    main()
