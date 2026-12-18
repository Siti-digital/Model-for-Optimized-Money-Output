"""SmartAsset 'Ask an Advisor': HTML -> {url,title,date,author,question,answer} JSONL (local text only)."""
import json, re, sys, glob, os
from bs4 import BeautifulSoup
D = os.path.join(os.path.dirname(__file__), "dl", "smartasset")
STOP = ("Do you have a financial question", "Next Steps:", "Here's how it works", "Enter your ZIP")
out = open(os.path.join(D, "articles.jsonl"), "w")
for f in sorted(glob.glob(os.path.join(D, "html", "*.html"))):
    s = BeautifulSoup(open(f, errors="ignore").read(), "html.parser")
    meta = {}
    for t in s.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(t.string or "")
        except Exception:
            continue
        for x in (d if isinstance(d, list) else d.get("@graph", [d])):
            if isinstance(x, dict) and x.get("@type") in ("NewsArticle", "Article", "BlogPosting"):
                meta = x
    art = s.find("article") or s
    ps = [p.get_text(" ", strip=True) for p in art.find_all(["p", "h2", "h3", "li"])]
    ps = [p for p in ps if p]
    q, a, mode = [], [], "q"
    for p in ps:
        if mode == "q":
            if any(p.startswith(x) for x in STOP) or (q and len(q) >= 1 and re.search(r"[–-] [A-Z][a-z]+\.?( [A-Z]\.?)?$", q[-1])):
                mode = "a"
                if any(p.startswith(x) for x in STOP):
                    continue
            else:
                q.append(p); continue
        if any(p.startswith(x) for x in STOP) or p in ("Your Retirement Income",):
            continue
        if p.startswith(("Article Sources", "Photo credit", "Please note that")):
            break
        a.append(p)
    auth = meta.get("author")
    if isinstance(auth, list): auth = auth[0] if auth else {}
    author = auth.get("name") if isinstance(auth, dict) else auth
    bio = next((p for p in ps if re.search(r"(CFP|CFA|EA|CPA|RICP)®?,? (is|are) ", p)), "")
    out.write(json.dumps({"file": os.path.basename(f), "url": meta.get("url"), "title": meta.get("headline"),
                          "date": (meta.get("datePublished") or "")[:10], "author": author, "bio": bio[:200],
                          "question": " ".join(q), "answer": a}) + "\n")
