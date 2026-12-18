"""Run the engine on every benchmark-v2 case that has an engine-ready client (engine_ci), at production settings,
and compare its stock share with the published recommendation's.

    python data/benchmark/external_v2/_work/run_v2.py [--paths 2000] [--cases MM-004,SA-005] [--out DIR]
Writes DIR/<case>.json.gz (trace), DIR/<case>.summary.json, and DIR/comparison.csv.
"""
import argparse
import csv
import gzip
import json
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))
V2 = REPO / "data" / "benchmark" / "external_v2"


def published_equity(rec):
    """Stock share stated by the published plan (0-1), or None. A stated total ('Stocks', 'Equity', 'Equities')
    wins; otherwise the stock components are summed (keys with stock / equit / cap, or a bare 'International'),
    divided by the allocation's own total (some printed allocations do not sum to 100). Real estate, REITs,
    alternatives and bonds are not counted as stocks."""
    ta = (rec.get("source_recommendation") or {}).get("target_allocation") or {}
    if not isinstance(ta, dict) or any(isinstance(v, dict) for v in ta.values()):
        return None  # nested by account: the household share needs account values, so it is not inferred
    num = {}
    for k, v in ta.items():
        m = re.search(r"[-+]?\d*\.?\d+", str(v))
        if m:
            num[k] = float(m.group())
    if not num:
        return None
    scale = 100.0 if max(num.values()) > 1 else 1.0
    for k, v in num.items():
        kl = k.strip().lower()
        if kl in ("stocks", "stock", "equity", "equities", "stocks/equity", "total stocks") or kl in (
                "stocks_now", "stocks now", "equity_now"):
            return v / scale
    total = sum(num.values())
    sub = [k for k in num if any(w in k.lower() for w in ("stock", "equit", "cap", "s&p", "total market", "russell",
                                                           "nasdaq", "dow ", "wilshire"))
           or k.strip().lower() == "international"]
    if not sub or total <= 0:
        return None
    return sum(num[k] for k in sub) / total


def _mid_pick(tr, ev):
    """Stock share and claim ages of the plan the mid-range tie rule would pick (evaluator.mid_band_pick)."""
    m = ev.get("mid_band_pick")
    if not m:
        return {"mid_equity": None, "mid_ss_claim_age": None, "mid_spouse_ss_claim_age": None}
    c = next((c for c in tr["optimizer"]["candidates"] if c["id"] == m), None)
    rules = {x["rule"]: x for x in (ev.get("checks") or {}).get(m, {}).get("rules", [])}
    pol = (c or {}).get("policy") or {}
    return {"mid_equity": rules.get("equity", {}).get("value"), "mid_ss_claim_age": pol.get("ss_claim_age"),
            "mid_spouse_ss_claim_age": pol.get("spouse_ss_claim_age")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=2000)
    ap.add_argument("--cases", default="")
    ap.add_argument("--out", default=str(V2 / "_work" / "runs"))
    ap.add_argument("--dataset", default=str(V2), help="benchmark folder with clients.jsonl / recommendations.jsonl")
    a = ap.parse_args()
    data = Path(a.dataset)
    import personas as P
    import pipeline_trace as pt
    from cma import load_universe
    from models import persona_from_dict
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    C = {json.loads(l)["case_id"]: json.loads(l) for l in open(data / "clients.jsonl")}
    R = {json.loads(l)["case_id"]: json.loads(l) for l in open(data / "recommendations.jsonl")}
    want = [c for c in (a.cases.split(",") if a.cases else C) if C.get(c, {}).get("engine_ci")]
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    items, ov, mk = load_universe()
    prods = pt.products_from_list(items)
    rows = []
    for cid in want:
        sf = out / f"{cid}.summary.json"
        if sf.exists():
            rows.append(json.loads(sf.read_text()))
            continue
        t0 = time.time()
        try:
            p = persona_from_dict(P.convert(dict(C[cid]["engine_ci"], id=cid)))
            tr = pt.build_trace(p, prods, n_paths=a.paths, correlations=ov, market=mk)
        except Exception as e:  # noqa: BLE001 - record the failure and go on
            row = {"case_id": cid, "error": f"{type(e).__name__}: {e}"}
            sf.write_text(json.dumps(row))
            rows.append(row)
            print(cid, "FAILED", row["error"][:200], flush=True)
            continue
        with gzip.open(out / f"{cid}.json.gz", "wt") as f:
            json.dump(tr, f, default=str)
        ev = tr["evaluator"]
        w = ev["verdict"]["winner_id"]
        rules = {x["rule"]: x for x in ev["checks"][w]["rules"]}
        pub = published_equity(R.get(cid, {}))
        pol = next((c.get("policy") or {} for c in (tr.get("optimizer") or {}).get("candidates", [])
                    if c.get("id") == w), {})
        eng = rules.get("equity", {}).get("value")
        row = {"case_id": cid, "source_family": cid.split("-")[0], "completeness": C[cid].get("completeness"),
               "age": p.age, "verdict": ev["verdict"]["verdict"], "engine_equity": eng,
               "equity_range": rules.get("equity", {}).get("threshold"), "published_equity": pub,
               "gap": (abs(eng - pub) if (eng is not None and pub is not None) else None),
               "success": rules.get("success", {}).get("value"), "n_paths": a.paths, "engine_commit": commit,
               "ss_claim_age": pol.get("ss_claim_age"), "spouse_ss_claim_age": pol.get("spouse_ss_claim_age"),
               "roth_conversion_bracket": pol.get("roth_conversion_bracket"), "withdrawal": pol.get("withdrawal"),
               "published_ss": (R.get(cid, {}).get("source_recommendation") or {}).get("ss_decision"),
               "annuity_share": pol.get("annuity_share"),
               "n_tied": ev.get("n_tied_plans"),
               **_mid_pick(tr, ev),
               "seconds": round(time.time() - t0)}
        sf.write_text(json.dumps(row))
        rows.append(row)
        print(cid, row["verdict"], "engine", eng, "published", pub, f"{row['seconds']}s", flush=True)
    keys = ["case_id", "source_family", "completeness", "age", "verdict", "engine_equity", "equity_range",
            "published_equity", "gap", "success", "ss_claim_age", "spouse_ss_claim_age", "roth_conversion_bracket",
            "withdrawal", "published_ss", "annuity_share", "n_tied", "mid_equity", "n_paths", "engine_commit", "seconds", "error"]
    with open(out / "comparison.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(rows)
    gaps = [r["gap"] for r in rows if r.get("gap") is not None]
    print(f"cases {len(rows)}, with published stock share {len(gaps)}, mean gap "
          f"{(sum(gaps) / len(gaps)) if gaps else float('nan'):.3f}")


if __name__ == "__main__":
    main()
