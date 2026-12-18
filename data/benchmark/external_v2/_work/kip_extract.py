"""Kiplinger: find articles with a worked client case (named or hypothetical person with age and $ facts)."""
import json, re, glob, os
from bs4 import BeautifulSoup
D = os.path.join(os.path.dirname(__file__), "dl", "kiplinger")
AGE = re.compile(r"\b(?:age[sd]? |is |are |both |turns? |aged )([4-8]\d)\b|\b([4-8]\d)[- ]year[- ]old|\b([4-8]\d) and ([4-8]\d)\b")
MON = re.compile(r"\$[\d,.]+ ?(?:million|k|K|M)?")
out = []
for f in sorted(glob.glob(os.path.join(D, "html", "*.html"))):
    s = BeautifulSoup(open(f, errors="ignore").read(), "html.parser")
    meta = {}
    for t in s.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(t.string or "")
        except Exception:
            continue
        for x in (d if isinstance(d, list) else [d]):
            if isinstance(x, dict) and "headline" in x:
                meta = x
    body = s.find(id="article-body") or s.find("article") or s
    ps = [p.get_text(" ", strip=True) for p in body.find_all(["p", "li"])]
    hits = [i for i, p in enumerate(ps) if AGE.search(p) and len(MON.findall(p)) >= 2]
    if not hits:
        continue
    au = meta.get("author")
    if isinstance(au, list): au = ", ".join(a.get("name", "") for a in au if isinstance(a, dict))
    elif isinstance(au, dict): au = au.get("name")
    i0 = hits[0]
    ctx = " ".join(ps[i0:i0 + 3])
    hyp = bool(re.search(r"hypothetical|for example|consider|let's say|imagine|case study|client", " ".join(ps), re.I))
    out.append({"file": os.path.basename(f)[:-5], "title": meta.get("headline", ""), "date": (meta.get("datePublished") or "")[:10],
                "author": au, "n_hits": len(hits), "ctx": ctx[:900], "url": meta.get("url") or meta.get("mainEntityOfPage", {}).get("@id") if isinstance(meta.get("mainEntityOfPage"), dict) else meta.get("url"),
                "paras": ps})
json.dump(out, open(os.path.join(D, "cases.json"), "w"))
print(len(out))
