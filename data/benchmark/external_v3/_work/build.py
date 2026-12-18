"""Build data/benchmark/external_v3 outputs from the cases_*.py family modules. Re-run after every batch."""
import csv, importlib, json, os, sys, collections, glob

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from lib import RETRIEVED  # noqa: E402
from products_needed_info import PROPOSED, NORMALISE, RESOLUTION  # noqa: E402

import glob as _g
_DATA = os.path.join(OUT, "..", "..")
PRODUCTS = {p["id"] for p in json.load(open(os.path.join(_DATA, "products.json")))["products"]}
for _f in _g.glob(os.path.join(_DATA, "universe", "[!_]*.json")):  # every catalogue file (core funds + data/universe)
    PRODUCTS |= {p["id"] for p in json.load(open(_f))["products"]}
OLD = {json.loads(l)["case_id"] for l in open(os.path.join(OUT, "..", "external", "external_benchmark_clients.jsonl"))}
OLD |= {json.loads(l)["case_id"] for l in open(os.path.join(OUT, "..", "external_v2", "clients.jsonl"))}

mods = sorted(os.path.basename(f)[:-3] for f in glob.glob(os.path.join(HERE, "cases_*.py")))
cases = []
for m in mods:
    cases += importlib.import_module(m).CASES

ids = collections.Counter(c["case_id"] for c in cases)
dup = [k for k, v in ids.items() if v > 1]
assert not dup, f"duplicate case ids {dup}"
assert not (set(ids) & OLD), "collides with v1/v2 ids"

problems = []
with open(os.path.join(OUT, "clients.jsonl"), "w") as fc, open(os.path.join(OUT, "recommendations.jsonl"), "w") as fr:
    for c in cases:
        facts = dict(c["original_facts"])
        ci_map = [dict(name=n, product_id=p, asset_class=a) for n, r, p, a, *_ in c["pmap"] if r == "ci"]
        pi_map = [dict(name=n, product_id=p, asset_class=a) for n, r, p, a, *_ in c["pmap"] if r == "pi"]
        if ci_map:
            facts["product_mapping"] = ci_map
        if c["engine_ci"]:
            for h in c["engine_ci"]["current_portfolio"]:
                if h["product_id"] not in PRODUCTS:
                    problems.append(f"{c['case_id']}: unknown product {h['product_id']}")
        for n, r, p, a, *_ in c["pmap"]:
            if p and p not in PRODUCTS:
                problems.append(f"{c['case_id']}: pmap unknown product {p}")
        crec = {k: c[k] for k in ("case_id", "source_id", "case_type", "jurisdiction", "as_of_date", "tax_year", "title")}
        crec.update(original_facts=facts, missing_fields=c["missing_fields"], engine_ci=c["engine_ci"],
                    engine_ci_not_built_reason=c["engine_ci_not_built_reason"], assumptions_added=c["assumptions_added"],
                    completeness=c["completeness"], stages_testable=c["stages_testable"], engine_variants_run=[])
        fc.write(json.dumps(crec, ensure_ascii=False) + "\n")
        pi = dict(c["pi"])
        if pi_map:
            pi["product_mapping"] = pi_map
        fr.write(json.dumps({"case_id": c["case_id"], "source_recommendation": pi, "source_recommendation_present": True,
                             "engine_recommendation": None, "engine_variants": None}, ensure_ascii=False) + "\n")

# registry: one row per source_id
reg = collections.OrderedDict()
for c in cases:
    r = reg.setdefault(c["source_id"], dict(source_id=c["source_id"], family=c["family"], title=c["title"],
                                            author_publisher=c["publisher"], planner=c["planner"], url=c["url"],
                                            publication_date=c["as_of_date"], retrieval_date=RETRIEVED, access=c["access"],
                                            licence_terms_note=c["licence"], case_type=c["case_type"], n_cases_found=0,
                                            n_with_ci=0, n_with_pi=0, notes=c["notes"]))
    r["n_cases_found"] += 1
    r["n_with_ci"] += c["completeness"] in ("complete", "partial", "ci_only")
    r["n_with_pi"] += c["completeness"] in ("complete", "partial", "pi_only")
with open(os.path.join(OUT, "source_registry.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(next(iter(reg.values())).keys()))
    w.writeheader()
    w.writerows(reg.values())

# products needed
need = collections.OrderedDict()
for c in cases:
    for n, r, p, a, *rest in c["pmap"]:
        key = NORMALISE.get(n, n)
        if p is None or key in PROPOSED and PROPOSED[key].get("force_list"):
            e = need.setdefault(key, dict(name=key, asset_class=a, cases=set(), roles=set()))
            e["cases"].add(c["case_id"]); e["roles"].add(r)
rows = []
for k, e in need.items():
    info = PROPOSED.get(k, {})
    if not info:
        problems.append(f"products_needed: no proposal for {k!r}")
    rows.append(dict(name=k, asset_class=info.get("asset_class", e["asset_class"]), n_cases=len(e["cases"]),
                     case_ids=" ".join(sorted(e["cases"])), used_as="/".join(sorted(e["roles"])),
                     proposed_ticker=info.get("ticker", ""), proposed_fund=info.get("fund", ""),
                     expense_ratio=info.get("er", ""), expense_ratio_source=info.get("er_url", ""),
                     existing_proxy=info.get("proxy", ""), proxy_acceptable=info.get("proxy_ok", ""),
                     note=info.get("note", ""), resolution=RESOLUTION.get(k, "")))
rows.sort(key=lambda r: -r["n_cases"])
with open(os.path.join(OUT, "products_needed.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["name"])
    w.writeheader()
    w.writerows(rows)

cnt = collections.Counter
print("cases", len(cases), "engine_ci", sum(1 for c in cases if c["engine_ci"]))
print("family", dict(cnt(c["family"] for c in cases)))
print("completeness", dict(cnt(c["completeness"] for c in cases)))
print("jurisdiction", dict(cnt(c["jurisdiction"] for c in cases)))
print("case_type", dict(cnt(c["case_type"] for c in cases)))
print("products_needed rows", len(rows))
for p in problems:
    print("PROBLEM", p)
