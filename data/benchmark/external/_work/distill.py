import os as _os
from pathlib import Path as _P
REPO = _P(_os.environ.get("BENCH_REPO", _P(__file__).resolve().parents[4]))
WORK = _P(_os.environ.get("BENCH_WORK", REPO / "data/benchmark/external/_work"))  # traces/ and results/
OUTD = _P(_os.environ.get("BENCH_OUT", REPO / "data/benchmark/external"))  # benchmark_comparison.csv
import gzip, json, sys
from pathlib import Path
W = WORK
# published plan expressed as a policy on the client's own (CI) mix; None = any
PI_POLICIES = {
 "KIT-01": [("published baseline: SS 70/70, no conversions", dict(ss=70, sp=70, roth=None)),
            ("published PI: SS 70/70 + Roth conversions in 12% bracket", dict(ss=70, sp=70, roth=0.12))],
 "AAII-01": [("published baseline (CW 63): SS 63, no conversions", dict(ss=63, roth=None)),
             ("published PI (Roth 70): SS 70 + conversions to 22% bracket", dict(ss=70, roth=0.22)),
             ("published PI variant: SS 70 + conversions to 12% bracket", dict(ss=70, roth=0.12))],
 "AAII-02": [("published baseline (CW 62): SS 62/62, no conversions", dict(ss=62, sp=62, roth=None)),
             ("published PI (14% incremental-rate Roth): SS 70/70 + conversions 22%", dict(ss=70, sp=70, roth=0.22)),
             ("published PI variant: SS 70/70 + conversions 12%", dict(ss=70, sp=70, roth=0.12))],
 "TRP-01": [("published PI: SS 70/70 + conversions 24%", dict(ss=70, sp=70, roth=0.24)),
            ("published PI variant: SS 70/70 + conversions 12%", dict(ss=70, sp=70, roth=0.12)),
            ("conventional wisdom proxy: SS 70/70, no conversions", dict(ss=70, sp=70, roth=None))],
 "TRP-02": [("published PI: SS 70/70 + conversions 12%", dict(ss=70, sp=70, roth=0.12)),
            ("published PI variant: SS 70/70 + conversions 22%", dict(ss=70, sp=70, roth=0.22)),
            ("conventional wisdom proxy: SS 70/70, no conversions", dict(ss=70, sp=70, roth=None))],
 "KIT-02": [("published baseline: no conversions", dict(roth=None)),
            ("published PI: conversions within 22% bracket", dict(roth=0.22))],
 "RC-01": [("published baseline: SS at FRA(67), no conversions", dict(ss=67, sp=67, roth=None)),
           ("published PI retirement choices: SS 70/70 + conversions 12%", dict(ss=70, sp=70, roth=0.12)),
           ("published PI allocation (Most Aggressive), client retirement choices", dict(pi_mix=True))],
 "LPL-01": [("vendor sample: no PI on mix; client choices", dict(ss=65, sp=65, roth=None))],
 "PCV-01": [("published PI allocation (Moderate), retirement choices as client", dict(pi_mix=True))],
}
def met(e):
    return {"success_probability": e["success_probability"], "success_lifetime": e.get("success_lifetime"),
            "median_at": e["median_at"], "p10_at": e["p10_at"], "volatility": e["volatility"],
            "expected_net_return": e["expected_net_return"], "annualised_return": e.get("annualised_return"),
            "lifetime_tax": e["lifetime_tax"], "conversions_total": e.get("conversions_total"),
            "ss_annual": e.get("ss_annual"), "fee_rate": e.get("fee_rate"), "switch": e.get("switch"),
            "withdrawal": e.get("withdrawal"), "irmaa_total": e.get("irmaa_total")}
def distill(cid, variant="base"):
    global PI_POLICIES
    if variant == "ss70":
        PI_POLICIES = dict(PI_POLICIES)
        PI_POLICIES[cid] = [("published PI: SS 70 + Roth conversions 22%", dict(ss=70, sp=70 if cid != "AAII-01" else None, roth=0.22)), ("published PI variant: SS 70 + conversions 12%", dict(ss=70, sp=70 if cid != "AAII-01" else None, roth=0.12)), ("published baseline-with-delay: SS 70, no conversions", dict(ss=70, sp=70 if cid != "AAII-01" else None, roth=None))]
        if cid == "RC-01": PI_POLICIES[cid].append(("published PI allocation (Most Aggressive) with SS 70", dict(pi_mix=True)))
    tr = json.load(gzip.open(W / "traces" / f"{cid}_{variant}.json.gz"))
    rec, ev, eng = tr["recommendation"], tr["evaluator"], tr["engine"]
    cands = {c["id"]: c for c in tr["optimizer"]["candidates"]}
    best = rec["best_id"]; ci = rec["ci_id"]
    def cinfo(i):
        c = cands[i]; return {"id": i, "label": c.get("label"), "type": c.get("type"), "weights": c.get("weights"), "policy": c.get("policy"), "metrics": met(eng[i])}
    out = {"case_id": cid, "variant": variant, "verdict": ev["verdict"], "keep_current": rec["keep_current"],
           "actions": rec["actions"], "explanation": rec["explanation"] if isinstance(rec["explanation"], str) else str(rec["explanation"]),
           "best": cinfo(best), "ci": cinfo(ci), "evaluation_age": ev["verdict"].get("evaluation_age"),
           "risk_profile": tr["inputs"].get("risk_profile"),
           "suitability": rec.get("suitability"), "disclosures_n": len(rec.get("disclosures") or []),
           "advisor_notes": [n.get("title") for n in (rec.get("advisor_notes") or [])],
           "gain_split": ev["verdict"].get("gain_split"), "n_candidates": len(cands),
           "stability": ev.get("recommendation_stability"), "validation_vote": tr["validation"].get("model_vote", {}).get("rows"),
           "backtest_summary": tr["backtest"].get("summary") if isinstance(tr["backtest"], dict) else None}
    # published-plan equivalents on the client's own mix
    rows = []
    for label, crit in PI_POLICIES.get(cid, []):
        hit = None
        if crit.get("pi_mix"):
            tw = next((r["weights"] for r in tr["optimizer"]["candidates_table"] if r["id"] == "PI"), None)
            pis = [c for c in cands.values() if tw and c.get("mix_id") != "ci" and max(abs(c["weights"].get(k, 0) - tw.get(k, 0)) for k in set(tw) | set(c["weights"])) < 1e-6]
            pis = [c for c in pis if c["policy"]["ss_claim_age"] == cands[ci]["policy"]["ss_claim_age"] and c["policy"]["roth_conversion_bracket"] == cands[ci]["policy"]["roth_conversion_bracket"] and c["policy"]["withdrawal"] == cands[ci]["policy"]["withdrawal"]] or pis
            hit = pis[0] if pis else None
        else:
            for c in cands.values():
                if c.get("mix_id") != "ci": continue
                p = c["policy"]
                if "ss" in crit and p["ss_claim_age"] != crit["ss"]: continue
                if crit.get("sp") and p.get("spouse_ss_claim_age") != crit["sp"]: continue
                if "roth" in crit and p["roth_conversion_bracket"] != crit["roth"]: continue
                if p["withdrawal"] != cands[ci]["policy"]["withdrawal"]: continue
                if p["db_election"] != cands[ci]["policy"]["db_election"]: continue
                hit = c; break
        rows.append({"label": label, "criteria": crit, "found": cinfo(hit["id"]) if hit else None})
    out["published_plan_on_client_mix"] = rows
    out["cand_types"] = sorted({c.get("type") for c in cands.values() if c.get("type")})
    sf = W / "traces" / f"{cid}_{variant}.settings.json"
    if sf.exists():
        st = json.loads(sf.read_text()); out["settings"] = st; out["n_paths"] = st["n_paths"]; out["engine_commit"] = st["engine_commit"]
    return out
if __name__ == "__main__":
    for cid in sys.argv[1:]:
        cid, _, var = cid.partition(":"); var = var or "base"; d = distill(cid, var); (W / "results" / (f"{cid}.json" if var == "base" else f"{cid}__{var}.json")).write_text(json.dumps(d, indent=1, default=str)); print(cid, d["verdict"]["verdict"], d["best"]["policy"]["text"] if d["best"].get("policy") else "")
