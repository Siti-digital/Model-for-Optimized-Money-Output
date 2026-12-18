import os as _os
from pathlib import Path as _P
REPO = _P(_os.environ.get("BENCH_REPO", _P(__file__).resolve().parents[4]))
WORK = _P(_os.environ.get("BENCH_WORK", REPO / "data/benchmark/external/_work"))  # traces/ and results/
OUTD = _P(_os.environ.get("BENCH_OUT", REPO / "data/benchmark/external"))  # benchmark_comparison.csv
import csv, json, sys, glob, os
from pathlib import Path
sys.path.insert(0, str(REPO / "src")); sys.path.insert(0, str(_P(__file__).resolve().parent))
from cma import load_universe
import cases as C, registry as R
from engine_cis import CIS, VARIANTS
import personas as P
OUT = OUTD; W = WORK
items, _, _ = load_universe()
ACLASS = {i["id"]: i.get("asset_class") for i in items}
def eq_share(w): return sum(v * (1 if ACLASS.get(k) == "equity" else 0.6 if ACLASS.get(k) == "balanced" else 0) for k, v in w.items())

RES = {}
for f in glob.glob(str(W / "results" / "*.json")):
    d = json.load(open(f)); RES[(d["case_id"], d["variant"])] = d
def cres(cid): return RES.get((cid, "base"))
def find_pub(cid, key):
    for (c, v), d in sorted(RES.items(), key=lambda kv: kv[0][1] != "base"):
        if c != cid: continue
        for r in d["published_plan_on_client_mix"]:
            if key in r["label"] and r["found"]: return r["found"], v
    return None, None

# ------------------------------------------------------------------ clients.jsonl
def engine_ci(cid):
    if cid not in CIS: return None
    raw = json.loads(json.dumps(CIS[cid])); case = next(c for c in C.CASES if c["case_id"] == cid)
    raw["options"]["assumptions"] = [a["id"] + ": " + a["assumption"] for a in case["assumptions_added"]]
    raw["id"] = cid; raw["products_file"] = None
    return raw
NOCI = {"BAI-01": "SS amounts, pension/annuity/part-time/business cash-flows and per-position allocation not stated in extractable form; building a CI would require inventing them",
        "BAI-02": "no recommendation and $18M multi-account structure with unknown splits; CI-only",
        "SNP-01": "Canadian tax and benefit system (RRSP/TFSA/CPP/OAS) is outside the engine", "GM-01": "Canadian tax and benefit system is outside the engine",
        "MS-01": "Canadian; DB pension amount and spending missing", "KIT-03": "spending, allocation and tax year missing", "KIT-04": "ages, SS, spending and balances missing",
        "DF-01": "no numeric facts", "SP-01": "no numeric facts", "PF-01": "article (PI) not retrieved; allocation and ages missing", "PF-02": "article (PI) not retrieved; allocation missing",
        "FPA-01": "competition case with no portfolio detail (RSU/brokerage balances not given) and no recommendation", "CP-01": "balance sheet is an image exhibit; balances not extractable"}
for c in C.CASES:
    if c["case_id"].startswith("CFP-"): NOCI[c["case_id"]] = "facts too sparse (no spending, tax, state); conduct-standard case"
with open(OUT / "external_benchmark_clients.jsonl", "w") as f:
    for c in C.CASES:
        cid = c["case_id"]; ci = engine_ci(cid)
        row = {"case_id": cid, "source_id": c["source_id"], "case_type": c["case_type"], "jurisdiction": c["jurisdiction"], "as_of_date": c["as_of_date"], "tax_year": c["tax_year"],
               "title": c["title"], "original_facts": c["original_facts"], "missing_fields": c["missing_fields"], "engine_ci": ci,
               "engine_ci_not_built_reason": None if ci else NOCI.get(cid, "not runnable"),
               "assumptions_added": c["assumptions_added"], "completeness": c["completeness"],
               "stages_testable": c.get("stages"), "engine_variants_run": [v for (k, v) in VARIANTS if k == cid]}
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

# ------------------------------------------------------------------ recommendations.jsonl
def eng_rec(d):
    b = d["best"]; p = b["policy"] or {}
    return {"verdict": d["verdict"]["verdict"], "verdict_reason": d["verdict"].get("reason"), "keep_current": d["keep_current"],
            "plan_id": b["id"], "target_allocation": {k: round(v, 4) for k, v in sorted(b["weights"].items(), key=lambda kv: -kv[1])}, "equity_share": round(eq_share(b["weights"]), 3),
            "ss_claim_age": p.get("ss_claim_age"), "spouse_ss_claim_age": p.get("spouse_ss_claim_age"), "db_election": p.get("db_election"),
            "roth_conversion_bracket": p.get("roth_conversion_bracket"), "withdrawal": p.get("withdrawal"), "actions": d["actions"],
            "metrics": {k: b["metrics"][k] for k in ("success_probability", "volatility", "expected_net_return", "lifetime_tax", "conversions_total", "median_at", "p10_at")},
            "ci_metrics": {k: d["ci"]["metrics"][k] for k in ("success_probability", "volatility", "expected_net_return", "lifetime_tax", "median_at")},
            "switch": b["metrics"].get("switch"), "advisor_notes": d["advisor_notes"], "explanation_head": d["explanation"][:700],
            "published_plan_evaluated_in_engine": [{"label": r["label"], "plan_id": r["found"]["id"] if r["found"] else None, "success_probability": r["found"]["metrics"]["success_probability"] if r["found"] else None,
                                                    "lifetime_tax": r["found"]["metrics"]["lifetime_tax"] if r["found"] else None, "median_at": r["found"]["metrics"]["median_at"] if r["found"] else None} for r in d["published_plan_on_client_mix"]]}
with open(OUT / "external_benchmark_recommendations.jsonl", "w") as f:
    for c in C.CASES:
        cid = c["case_id"]; d = cres(cid)
        row = {"case_id": cid, "source_recommendation": c["pi"], "source_recommendation_present": c["pi"] is not None,
               "engine_recommendation": eng_rec(d) if d else None, "engine_variants": {v: eng_rec(RES[(cid, v)]) for (k, v) in sorted(RES) if k == cid and v != "base"} or None}
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

# ------------------------------------------------------------------ registry csv
with open(OUT / "source_registry.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["source_id", "title", "author_publisher", "url", "publication_date", "access", "licence_terms_note", "case_type", "n_cases_found", "n_with_ci", "n_with_pi", "notes"])
    for r in R.SOURCES: w.writerow(["" if x is None else x for x in r])

# ------------------------------------------------------------------ comparison csv
ROWS = []
def add(cid, stage, metric, ref, eng, material, why):
    diff = ""
    if isinstance(ref, (int, float)) and isinstance(eng, (int, float)): diff = round(eng - ref, 4)
    ROWS.append([cid, stage, metric, ref, eng, diff, "yes" if material else "no", why])
CFG = {  # published SS ages, bracket, equity share, source-reported success probability / outcome
 "KIT-01": dict(ss=70, roth=0.12, eq=None, src_ok=None, pi_key="published PI:", base_key="published baseline", note="source keeps allocation; CI equity 69% is my assumption (IRA/Roth 100% equity)"),
 "KIT-02": dict(ss=None, roth=0.22, eq=0.40, pi_key="published PI:", base_key="published baseline"),
 "AAII-01": dict(ss=70, roth=0.22, eq=0.40, pi_key="published PI (Roth 70)", base_key="published baseline-with-delay", ref_text="CW63 fails in last 5 of 27 years"),
 "AAII-02": dict(ss=70, roth=0.22, eq=0.0, pi_key="published PI (14%", base_key="published baseline-with-delay", ref_text="all-bond illustration"),
 "TRP-01": dict(ss=70, roth=0.24, eq=0.60, pi_key="published PI:", base_key="conventional wisdom proxy"),
 "TRP-02": dict(ss=70, roth=0.12, eq=0.60, pi_key="published PI:", base_key="conventional wisdom proxy"),
 "PCV-01": dict(ss=65, roth=None, eq=0.553, pi_key="published PI allocation", base_key=None, src_success=None, ref_text="vendor: funded to 82/83 (88% of goal) today; 100% with recommended"),
 "RC-01": dict(ss=70, roth=0.12, eq=0.90, pi_key="published PI allocation", base_key="published baseline", src_success=(0.67, 0.78)),
 "LPL-01": dict(ss=None, roth=None, eq=None, pi_key=None, base_key=None, src_success=(0.50, None)),
 "RM-01": dict(ss=70, roth=0.22, eq=0.437, pi_key="published PI:", base_key="published baseline"),
 "RM-02": dict(ss=70, roth=0.24, eq=0.40, pi_key="published PI", base_key="published baseline"),
}
for cid, cfg in CFG.items():
    d = cres(cid)
    if not d: continue
    b = d["best"]; ci = d["ci"]; bp = b["policy"]; bm = b["metrics"]; cm = ci["metrics"]
    # stage 1: engine's view of the client's current plan vs source's own success statement
    if cfg.get("src_success"):
        s0, s1 = cfg["src_success"]
        add(cid, "6 simulation", "success probability of CURRENT plan (source tool vs engine)", s0, round(cm["success_probability"], 3), abs(cm["success_probability"] - s0) >= 0.05,
            "Different return/volatility assumptions, tax and health-cost treatment, and goal definitions (source simulates a vendor goal; engine requires spending met every year to the evaluation age). Not a validation of either model.")
        if s1 is not None:
            pa, _ = find_pub(cid, cfg["pi_key"] or "zzz")
            add(cid, "6 simulation", "success probability of PROPOSED plan (source tool vs engine, published plan on client's mix)", s1, round(pa["metrics"]["success_probability"], 3) if pa else None, bool(pa) and abs(pa["metrics"]["success_probability"] - s1) >= 0.05,
                "Source proposed plan bundles allocation + SS + conversions + savings; engine row evaluates only the elements the engine can set (allocation to the published target)")
    elif cfg.get("ref_text"):
        add(cid, "6 simulation", "current-plan outcome (source, deterministic) vs engine success probability", cfg["ref_text"], round(cm["success_probability"], 3), True if cm["success_probability"] < 0.85 else False,
            "Source reports a deterministic or goal-funding result; engine reports the share of 500 simulated futures meeting spending every year to the evaluation age. Directionally compared only.")
    # stage 2-4: SS
    if cfg["ss"] is not None:
        eng_ss = bp.get("ss_claim_age")
        add(cid, "2-4 plans: Social Security", "claim age (primary) - published plan vs engine recommendation", cfg["ss"], eng_ss, abs((eng_ss or 0) - cfg["ss"]) >= 2,
            "Engine ranks plans by certainty-equivalent spending subject to success/volatility limits and searches a small grid of claim ages (see report). Source optimises after-tax legacy/longevity under deterministic returns and tested a few fixed claim ages. Engine spouse claim: " + str(bp.get("spouse_ss_claim_age")))
    # stage 2-4: Roth
    if "roth" in cfg and (cfg["roth"] is not None or True):
        eb = bp.get("roth_conversion_bracket")
        add(cid, "2-4 plans: Roth conversions", "conversion bracket ceiling - published vs engine recommendation", cfg["roth"], eb, (cfg["roth"] is None) != (eb is None) or (cfg["roth"] is not None and eb is not None and abs(cfg["roth"] - eb) > 0.011),
            "Engine bracket ceilings are 12/22/24%. Source uses bracket-filling or incremental-average-rate targets (not the same rule); closest bracket shown." if cfg["roth"] else "Source recommends no conversions; engine chose conversions" if eb else "agreement: none")
    # stage 2-4: engine-evaluated published plan vs baseline: lifetime tax
    pi, pv = find_pub(cid, cfg["pi_key"]) if cfg.get("pi_key") else (None, None)
    bs, bv = find_pub(cid, cfg["base_key"]) if cfg.get("base_key") else (None, None)
    if pi and bs:
        add(cid, "6 simulation: tax", "lifetime tax: published baseline vs published plan (both evaluated in engine on client's mix)", round(bs["metrics"]["lifetime_tax"]), round(pi["metrics"]["lifetime_tax"]),
            abs(pi["metrics"]["lifetime_tax"] - bs["metrics"]["lifetime_tax"]) >= 0.1 * bs["metrics"]["lifetime_tax"],
            "Reference column = engine's lifetime tax (nominal $) under the published baseline; engine column = under the published recommendation. Source reports its own tax saving in the PI field; sign and rough size are comparable, magnitudes are not (different law and returns).")
        add(cid, "6 simulation: wealth", "median real wealth at evaluation horizon: published baseline vs published plan (engine)", round(bs["metrics"]["median_at"].get(str(d['evaluation_age'] or 90), 0) if False else list(bs["metrics"]["median_at"].values())[-1]), round(list(pi["metrics"]["median_at"].values())[-1]), False,
            "Last horizon in engine's median_at (age 90 or 95). Engine wealth is real (today's $) and not reduced for heirs' tax; source 'total value' / 'legacy' figures are after-tax in source dollars.")
    # allocation
    if cfg.get("eq") is not None or cfg.get("note"):
        ref_eq = cfg["eq"] if cfg.get("eq") is not None else round(eq_share(ci["weights"]), 3)
        e_eq = round(eq_share(b["weights"]), 3)
        add(cid, "8 recommendation: allocation", "equity share - published target vs engine recommended mix", ref_eq, e_eq, abs(e_eq - ref_eq) >= 0.10,
            "Engine mix comes from its efficient frontier under the profile's volatility cap and success target, using the engine's capital-market assumptions and catalogue (e.g. MBS, loan, factor and commodity sleeves); source targets are broad asset-class mixes. " + (cfg.get("note") or ""))
    # engine success of best vs published plan
    if pi:
        add(cid, "7 evaluator", "success probability: published plan (engine) vs engine best plan", round(pi["metrics"]["success_probability"], 3), round(bm["success_probability"], 3), bm["success_probability"] - pi["metrics"]["success_probability"] >= 0.05,
            "Both evaluated by the engine on the same simulated futures. A positive gap means the engine found a plan it ranks higher than the published one; this is not a claim the published plan is wrong.")
    add(cid, "7 evaluator", "verdict", "source recommends a change" if d["verdict"]["verdict"] != "retain" else "n/a", d["verdict"]["verdict"], False,
        "Verdict '" + d["verdict"]["verdict"] + "'; engine success of best plan " + str(round(bm["success_probability"], 3)) + " vs target " + str(d["verdict"].get("success_target")))
    sw = bm.get("switch") or {}
    add(cid, "5 switching cost", "tax + exit cost of engine's recommended switch ($)", "not reported by source", sw.get("total") if isinstance(sw, dict) else sw, False, "Source gives no switching-cost analysis; engine prices lot-by-lot tax and exit charges (detail in trace).")
# variants for LPL-01 (vendor option scenarios)
for v, label, ref in (("spend", "reduce spending to $11,333/month", "assets last to 90"), ("retire66", "retire at 66", "assets last to 90"), ("save", "save $125/month more", "assets last to 90")):
    d = RES.get(("LPL-01", v))
    if d: add("LPL-01", "6 simulation", f"vendor option '{label}': engine success probability of client's plan", ref, round(d["ci"]["metrics"]["success_probability"], 3), d["ci"]["metrics"]["success_probability"] < 0.85,
              "Vendor says the option makes assets last to 90 on average-return projection; engine measures probability across simulated futures, so 50-57% is not a contradiction of 'lasts to 90 on average'")
d = RES.get(("PCV-01", "retire64"))
if d: add("PCV-01", "6 simulation", "retire at 64 (published recommendation): engine success probability of client's own plan", "vendor: 100% of goal (with other changes)", round(d["ci"]["metrics"]["success_probability"], 3), True,
          "Vendor recommended plan bundles retire-early, reallocation and more saving; this row isolates retirement age 64 only")
with open(OUT / "benchmark_comparison.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["case_id", "stage", "metric", "reference_value", "engine_value", "difference", "material", "explanation"])
    w.writerows(ROWS)
print("rows", len(ROWS), "cases", len(C.CASES), "results", sorted(RES))
