"""How far is the engine's proposed portfolio (PI) from the published planner's PI?

Reads every benchmark round's engine runs (current engine) and the published recommendations, and compares:
  1. stock share (all cases with a published share)
  2. stocks / bonds / cash split (cases whose published allocation is fully numeric)
  3. Social Security claim ages (published recommendations only, not inputs)
Multi-planner cases (one household, several planners) are scored against the planners' range.
Writes evaluation/ground_truth/cases.csv and summary.json.
"""
from __future__ import annotations

import csv, glob, gzip, json, re, statistics as st, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "data/benchmark/external_v2/_work"))
from run_v2 import published_equity  # noqa: E402
from cma import load_universe  # noqa: E402

RUN = sys.argv[1] if len(sys.argv) > 1 else "runs_v10"
# PICK=mid scores the middle-of-the-band pick among tied plans (rule "mid_band") instead of the engine's pick
PICK = sys.argv[2] if len(sys.argv) > 2 else "engine"
ROUNDS = {"2": "external_v2", "3": "external_v3", "4": "external_v4"}
# households advised by several planners: scored against the range of their published shares
GROUPS = {"RIJ-A&L": ["RIJ-002", "RIJ-003", "RIJ-004", "RIJ-005"], "RIJ-Knestor": ["RIJ-006", "RIJ-007"]}
# weak ground truth (from the gatherer's own notes): kept in the table, left out of the headline numbers
WEAK = {"RIJ-001": "100% applies only to the money left after annuities (about half the savings)",
        "RIJ-006": "50% covers only the pre-tax 400k of 755k",
        "KW-001": "expert-panel endorsement; spending and Social Security are placeholders",
        "KW-002": "expert-panel endorsement; spending and Social Security are placeholders"}
# published claiming RECOMMENDATIONS (inputs and assumptions excluded), as (age, spouse age or None), hand-read
SS = {"KIP-001": (67, 67), "MM-014": (66, None), "SA-012": (70, None), "FB-001": (66, 62), "FB-002": (66, 62),
      "FB-003": (70, 70), "TP-001": (70, 70), "TP-002": (70, None), "TP-003": (70, 70), "TP-004": (70, 65.5),
      "VG-001": (69, None), "VG-011": (62, None), "VG-012": (62, 62), "VG-013": (67, 62), "VG-014": (62, 62),
      "VG-015": (67, 62), "VG-016": (70, 67), "MC-007": (62, None), "EC-001": (65, 65), "EC-002": (67, 67),
      "EC-003": (65, 65), "ERA-001": (63, 67), "FFN-001": (70, None), "IG-001": (70, 67), "IG-002": (70, 70),
      "MJ-001": (67, 67)}

items, _, _ = load_universe()
ACLASS = {p["id"]: p["asset_class"] for p in items}
NAME = {p["id"]: (p.get("name") or "").lower() for p in items}


def is_cash(pid):
    return pid == "CASH" or any(k in NAME.get(pid, "") for k in ("money market", "treasury bill", "t-bill"))


def engine_buckets(weights):
    b = {"stocks": 0.0, "bonds": 0.0, "cash": 0.0, "other": 0.0}
    for pid, w in weights.items():
        ac = ACLASS.get(pid, "other")
        if ac == "equity":
            b["stocks"] += w
        elif ac == "balanced":
            b["stocks"] += 0.6 * w; b["bonds"] += 0.4 * w
        elif ac == "bond":
            b["cash" if is_cash(pid) else "bonds"] += w
        else:
            b["other"] += w
    return b


def num(v):
    if isinstance(v, (int, float)):
        return float(v)
    return None


def published_buckets(ta):
    """stocks/bonds/cash/other from a published allocation; None unless every value is a plain number."""
    if not isinstance(ta, dict):
        return None
    vals = {k: num(v) for k, v in ta.items() if k not in ("label", "note", "notes")}
    if not vals or any(v is None for v in vals.values()):
        return None
    tot = sum(vals.values())
    if not 95 <= tot <= 105 and not 0.95 <= tot <= 1.05:
        return None
    b = {"stocks": 0.0, "bonds": 0.0, "cash": 0.0, "other": 0.0}
    for k, v in vals.items():
        kl = k.lower()
        kl = {"bnd": "bonds", "agg": "bonds", "bil": "cash", "sgov": "cash", "vti": "stocks", "voo": "stocks"}.get(kl, kl)
        if ("cash" in kl and "bond" in kl) or "conservative" in kl:  # mixed bucket: the split cannot be read
            return None
        if any(s in kl for s in ("cash", "money market")):
            b["cash"] += v
        elif any(s in kl for s in ("stock", "equit", "cap", "international", "emerging", "reit", "real estate",
                                   "s&p", "total market", "russell", "nasdaq")):
            b["stocks"] += v
        elif any(s in kl for s in ("bond", "fixed", "treasur", "tips", "cd", "income", "muni")):
            b["bonds"] += v
        else:
            b["other"] += v
    return {k: v / tot for k, v in b.items()}


rows = []
# round 1 (its own runner): stock share and claim age from its comparison table
for r in csv.DictReader(open(ROOT / ("data/benchmark/external/step0/" + RUN.replace("runs_", "") + "/benchmark_comparison.csv"))):
    if r["metric"].startswith("equity share"):
        rows.append({"round": "1", "case_id": r["case_id"], "published_equity": float(r["reference_value"]),
                     "engine_equity": float(r["engine_value"])})
r1_ss = [(r["case_id"], float(r["reference_value"]), float(r["engine_value"]))
         for r in csv.DictReader(open(ROOT / ("data/benchmark/external/step0/" + RUN.replace("runs_", "") + "/benchmark_comparison.csv")))
         if r["metric"].startswith("claim age")]

ss_rows = []
for rnd, d in ROUNDS.items():
    R = {json.loads(l)["case_id"]: json.loads(l) for l in open(ROOT / f"data/benchmark/{d}/recommendations.jsonl")}
    for f in sorted(glob.glob(str(ROOT / f"data/benchmark/{d}/_work/{RUN}/*.summary.json"))):
        s = json.load(open(f))
        if s.get("error"):
            continue
        cid = s["case_id"]
        if PICK == "mid" and s.get("mid_equity") is not None:
            s["engine_equity"] = s["mid_equity"]
            s["ss_claim_age"], s["spouse_ss_claim_age"] = s.get("mid_ss_claim_age"), s.get("mid_spouse_ss_claim_age")
        tr = json.load(gzip.open(f.replace(".summary.json", ".json.gz")))
        w = tr["evaluator"]["verdict"]["winner_id"]
        cand = next(c for c in tr["optimizer"]["candidates"] if c["id"] == w)
        ta = (R.get(cid, {}).get("source_recommendation") or {}).get("target_allocation")
        row = {"round": rnd, "case_id": cid, "age": s["age"], "verdict": s["verdict"],
               "engine_equity": s["engine_equity"], "band_lo": (s.get("equity_range") or [None, None])[0],
               "band_hi": (s.get("equity_range") or [None, None])[1], "published_equity": published_equity(R.get(cid, {})),
               "weak": WEAK.get(cid, ""), "completeness": s.get("completeness"),
               "annuity_share": s.get("annuity_share")}
        eb, pb = engine_buckets(cand["weights"]), published_buckets(ta)
        row.update({f"engine_{k}": round(v, 4) for k, v in eb.items()})
        if pb:
            row.update({f"published_{k}": round(v, 4) for k, v in pb.items()})
            row["moved_share"] = round(0.5 * sum(abs(eb[k] - pb[k]) for k in eb), 4)
        rows.append(row)
        if cid in SS:
            ss_rows.append((cid, SS[cid], (s.get("ss_claim_age"), s.get("spouse_ss_claim_age"))))

# ---------------------------------------------------------------- stock share
def gap(r):
    return None if r.get("published_equity") is None or r.get("engine_equity") is None else \
        r["published_equity"] - r["engine_equity"]

grouped = {c for g in GROUPS.values() for c in g}
scored = []  # (label, published or range, engine, signed gap)
for r in rows:
    if gap(r) is None or r["case_id"] in grouped or r.get("weak"):
        continue
    scored.append((r["case_id"], r["published_equity"], r["engine_equity"], gap(r), r.get("band_lo"), r.get("band_hi")))
for g, ids in GROUPS.items():
    m = [r for r in rows if r["case_id"] in ids and r.get("published_equity") is not None and not r.get("weak")]
    if not m:
        continue
    lo, hi = min(r["published_equity"] for r in m), max(r["published_equity"] for r in m)
    e = m[0]["engine_equity"]
    scored.append((g, (lo, hi), e, 0.0 if lo <= e <= hi else (lo - e if e < lo else hi - e), m[0].get("band_lo"), m[0].get("band_hi")))

absg = [abs(x[3]) for x in scored]
signed = [x[3] for x in scored]
pub_in_band = [x for x in scored if x[4] is not None and not isinstance(x[1], tuple)]
summary = {
    "engine_run": RUN,
    "stock_share": {
        "n": len(scored), "mean_abs_gap_pts": round(100 * st.mean(absg), 1), "median_abs_gap_pts": round(100 * st.median(absg), 1),
        "mean_signed_gap_pts (published - engine)": round(100 * st.mean(signed), 1),
        "within_5_pts": sum(a <= 0.05 + 1e-9 for a in absg), "within_10_pts": sum(a <= 0.10 + 1e-9 for a in absg),
        "within_15_pts": sum(a <= 0.15 + 1e-9 for a in absg),
        "published_above_engine": sum(s > 0.005 for s in signed), "published_below_engine": sum(s < -0.005 for s in signed),
        "published_inside_engine_band": sum(x[4] - 1e-9 <= x[1] <= x[5] + 1e-9 for x in pub_in_band),
        "published_above_band": sum(x[1] > x[5] + 1e-9 for x in pub_in_band),
        "published_below_band": sum(x[1] < x[4] - 1e-9 for x in pub_in_band), "n_with_band": len(pub_in_band),
        "engine_at_band_floor": sum(abs(x[2] - x[4]) < 0.01 for x in pub_in_band),
        "weak_excluded": sorted(WEAK), "groups": {g: ids for g, ids in GROUPS.items()}},
}
# band-limited ceiling: best the engine could do inside its own band
best_in_band = [min(abs(x[1] - x[4]), abs(x[1] - x[5])) if not (x[4] <= x[1] <= x[5]) else 0.0 for x in pub_in_band]
comp = {r["case_id"] for r in rows if r.get("completeness") == "complete"}
cg = [abs(x[3]) for x in scored if x[0] in comp]
pg = [abs(x[3]) for x in scored if x[0] not in comp and x[0] not in GROUPS]
summary["stock_share"]["complete_cases"] = {"n": len(cg), "mean_abs_gap_pts": round(100 * st.mean(cg), 1) if cg else None}
summary["stock_share"]["partial_cases"] = {"n": len(pg), "mean_abs_gap_pts": round(100 * st.mean(pg), 1) if pg else None}
summary["pick"] = PICK
summary["annuity_chosen"] = sorted(r["case_id"] for r in rows if (r.get("annuity_share") or 0) > 0)
summary["n_engine_runs"] = sum(1 for r in rows if r.get("round") != "1")
summary["stock_share"]["mean_abs_gap_if_engine_picked_best_point_in_its_band_pts"] = round(100 * st.mean(best_in_band), 1)
for lo, hi in ((0, 50), (50, 60), (60, 70), (70, 120)):
    sel = [x for x, r in zip(scored, scored) if True]
by_age = {}
age = {r["case_id"]: r.get("age") for r in rows}
for x in scored:
    a = age.get(x[0]) or age.get(GROUPS.get(x[0], [None])[0])
    if a is None:
        continue
    k = "<50" if a < 50 else "50-59" if a < 60 else "60-64" if a < 65 else "65+"
    by_age.setdefault(k, []).append(x[3])
summary["stock_share"]["by_age_signed_gap_pts"] = {k: {"n": len(v), "mean": round(100 * st.mean(v), 1)} for k, v in sorted(by_age.items())}

# ---------------------------------------------------------------- stocks / bonds / cash
mv = [r for r in rows if r.get("moved_share") is not None and not r.get("weak")]
if mv:
    summary["allocation_split"] = {
        "n": len(mv), "mean_share_to_move_pts": round(100 * st.mean(r["moved_share"] for r in mv), 1),
        "median_share_to_move_pts": round(100 * st.median(r["moved_share"] for r in mv), 1),
        "mean_gap_pts": {k: round(100 * st.mean(r[f"published_{k}"] - r[f"engine_{k}"] for r in mv), 1)
                         for k in ("stocks", "bonds", "cash", "other")},
        "cases": [(r["case_id"], r["moved_share"]) for r in mv]}

# ---------------------------------------------------------------- Social Security
def pair(p):
    return sorted(x for x in p if x is not None)

ss_out = []
for cid, pub, eng in ss_rows:
    pp, ee = pair(pub), pair(eng)
    if len(pp) != len(ee):  # single published age for a couple, or vice versa: compare the first person only
        d = abs((pub[0] or 0) - (eng[0] or 0)); kind = "primary only"
    else:
        d = st.mean(abs(a - b) for a, b in zip(pp, ee)); kind = "pair (sorted)"
    same_pub = len(pp) == 2 and abs(pp[0] - pp[1]) <= 1
    same_eng = len(ee) == 2 and abs(ee[0] - ee[1]) <= 1
    ss_out.append({"case_id": cid, "published": pub, "engine": eng, "mean_abs_years": round(d, 2), "compare": kind,
                   "published_same_age_couple": same_pub, "engine_same_age_couple": same_eng})
for cid, pubv, engv in r1_ss:
    ss_out.append({"case_id": cid, "published": (pubv, None), "engine": (engv, None),
                   "mean_abs_years": abs(pubv - engv), "compare": "primary only (round 1)"})
d = [x["mean_abs_years"] for x in ss_out]
couples = [x for x in ss_out if x["compare"] == "pair (sorted)"]
summary["social_security"] = {
    "n": len(ss_out), "mean_abs_years": round(st.mean(d), 2), "median_abs_years": round(st.median(d), 2),
    "within_1_year": sum(v <= 1 for v in d), "exact": sum(v == 0 for v in d),
    "couples": len(couples), "couples_published_same_age": sum(x["published_same_age_couple"] for x in couples),
    "couples_engine_same_age": sum(x["engine_same_age_couple"] for x in couples),
    "cases": ss_out}

out = ROOT / "evaluation/ground_truth"
keys = sorted({k for r in rows for k in r}, key=lambda k: (k not in ("round", "case_id", "age"), k))
with open(out / "cases.csv", "w", newline="") as f:
    wr = csv.DictWriter(f, fieldnames=keys); wr.writeheader(); wr.writerows(rows)
if PICK == "mid":
    out = out / "mid"; out.mkdir(exist_ok=True)
(out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
print(json.dumps({k: (v if k != "social_security" else {kk: vv for kk, vv in v.items() if kk != "cases"})
                  for k, v in summary.items()}, indent=1, default=str))
print("\nstock share per case (published, engine, signed gap, band):")
for x in sorted(scored, key=lambda x: -abs(x[3])):
    print(f"  {x[0]:12} {str(x[1]):14} {x[2]:.2f} {100*x[3]:+5.1f}  [{x[4]}, {x[5]}]")
print("\nclaim ages:")
for x in ss_out:
    print(f"  {x['case_id']:10} pub {x['published']} eng {x['engine']} |d| {x['mean_abs_years']}")
