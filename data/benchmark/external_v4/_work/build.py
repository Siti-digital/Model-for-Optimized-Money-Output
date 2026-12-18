"""Build external_v4 outputs from cases_*.py. Run: python3 -I build.py (from _work, with lib on path)."""
import csv, importlib, json, os, sys, collections, glob, re
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from lib import RETRIEVED  # noqa
BM = os.path.join(OUT, "..")
import glob as _g
_DATA = os.path.join(BM, "..")
PRODUCTS = {p["id"] for p in json.load(open(os.path.join(_DATA, "products.json")))["products"]}
for _f in _g.glob(os.path.join(_DATA, "universe", "[!_]*.json")):  # every catalogue file (core funds + data/universe)
    PRODUCTS |= {p["id"] for p in json.load(open(_f))["products"]}
OLD = set()
for f in glob.glob(os.path.join(BM, "external*", "*clients.jsonl")):
    if os.path.abspath(os.path.dirname(f)) != os.path.abspath(OUT):
        OLD |= {json.loads(l)["case_id"] for l in open(f)}
cases = []
for m in sorted(os.path.basename(f)[:-3] for f in glob.glob(os.path.join(HERE, "cases_*.py"))):
    cases += importlib.import_module(m).CASES
ids = collections.Counter(c["case_id"] for c in cases)
assert not [k for k, v in ids.items() if v > 1], "dup ids"
assert not (set(ids) & OLD), "collides with earlier ids"
NO_SS = ("not a recommendation", "no claim-age", "none")
problems = []
def norm(s): return re.sub(r"\s+", " ", s.replace("’", "'").replace("“", '"').replace("”", '"')).strip().lower()
dl = {os.path.basename(p): norm(open(p, errors="ignore").read()) for p in glob.glob(os.path.join(HERE, "dl", "*.txt"))}
with open(os.path.join(OUT, "clients.jsonl"), "w") as fc, open(os.path.join(OUT, "recommendations.jsonl"), "w") as fr:
    for c in cases:
        facts = dict(c["original_facts"])
        ci_map = [dict(name=n, product_id=p, asset_class=a) for n, r, p, a, *_ in c["pmap"] if r == "ci"]
        pi_map = [dict(name=n, product_id=p, asset_class=a) for n, r, p, a, *_ in c["pmap"] if r == "pi"]
        if ci_map: facts["product_mapping"] = ci_map
        for h in c["engine_ci"]["current_portfolio"]:
            if h["product_id"] not in PRODUCTS: problems.append(f"{c['case_id']}: unknown product {h['product_id']}")
        for n, r, p, a, *_ in c["pmap"]:
            if p and p not in PRODUCTS: problems.append(f"{c['case_id']}: pmap unknown {p}")
        crec = {k: c[k] for k in ("case_id", "source_id", "case_type", "jurisdiction", "as_of_date", "tax_year", "title")}
        crec.update(original_facts=facts, missing_fields=c["missing_fields"], engine_ci=c["engine_ci"], engine_ci_not_built_reason=None,
                    assumptions_added=c["assumptions_added"], completeness=c["completeness"], stages_testable=c["stages_testable"], engine_variants_run=[])
        fc.write(json.dumps(crec, ensure_ascii=False) + "\n")
        pi = dict(c["pi"])
        if isinstance(pi.get("ss_decision"), str) and pi["ss_decision"].lower().startswith(NO_SS):
            pi["summary"] += f" [SS: {pi['ss_decision']}]"; pi["ss_decision"] = None
        if pi_map: pi["product_mapping"] = pi_map
        fr.write(json.dumps({"case_id": c["case_id"], "source_recommendation": pi, "source_recommendation_present": True,
                             "engine_recommendation": None, "engine_variants": None}, ensure_ascii=False) + "\n")
        for q in pi["rationale_quotes"]:
            if not any(norm(q["q"]) in t for t in dl.values()): problems.append(f"{c['case_id']}: quote not found verbatim: {q['q'][:60]}")
reg = collections.OrderedDict()
for c in cases:
    r = reg.setdefault(c["source_id"], dict(source_id=c["source_id"], family=c["family"], title=c["title"], author_publisher=c["publisher"], planner=c["planner"],
                                            url=c["url"], publication_date=c["as_of_date"], retrieval_date=RETRIEVED, access=c["access"], licence_terms_note=c["licence"],
                                            case_type=c["case_type"], n_cases_found=0, n_with_ci=0, n_with_pi=0, notes=c["notes"]))
    r["n_cases_found"] += 1; r["n_with_ci"] += 1; r["n_with_pi"] += 1
with open(os.path.join(OUT, "source_registry.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(next(iter(reg.values())).keys())); w.writeheader(); w.writerows(reg.values())
RES4 = {"Single-premium immediate annuity (SPIA)": "existing SPIA; recommended purchase only, not a current holding, so no current portfolio changes",
        "Qualified longevity annuity contract (QLAC)": "existing DIA (deferred income annuity / QLAC); recommended purchase only",
        "Deferred income annuity (DIA)": "existing DIA; recommended purchase only",
        "Secondary-market annuity (period certain)": "no catalogue product and no source for a period-certain contract: not added, proxy kept; recommended purchase only (RIJ-005), not a current holding",
        "Fixed indexed annuity (no rider)": "existing FIA7; recommended purchase only"}
need = collections.OrderedDict()
for c in cases:
    for n, r, p, a, *_ in c["pmap"]:
        if p is None:
            e = need.setdefault(n, dict(asset_class=a, cases=[], roles=set())); e["cases"].append(c["case_id"]); e["roles"].add(r)
hdr = ["name", "asset_class", "n_cases", "case_ids", "used_as", "proposed_ticker", "proposed_fund", "expense_ratio", "expense_ratio_source", "existing_proxy", "proxy_acceptable", "note", "resolution"]
with open(os.path.join(OUT, "products_needed.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=hdr); w.writeheader()
    for n, e in sorted(need.items(), key=lambda x: -len(x[1]["cases"])):
        w.writerow(dict(name=n, asset_class=e["asset_class"], n_cases=len(e["cases"]), case_ids=" ".join(e["cases"]), used_as="/".join(sorted(e["roles"])),
                        proposed_ticker="none (contract)", proposed_fund="quoted contract payout", expense_ratio="n/a", expense_ratio_source="", existing_proxy="DBPension input can stand in once purchased",
                        proxy_acceptable="partly - models income after purchase, not the purchase decision", note="no product research done in v4", resolution=RES4.get(n, "")))
print("cases", len(cases))
for p in problems: print("PROBLEM", p)
