"""Kitces: pull worked 'Example N' blocks (example paragraph + following paragraphs until next heading/example)."""
import json, re, glob, os
from bs4 import BeautifulSoup
D = os.path.join(os.path.dirname(__file__), "dl", "kitces")
out = []
for f in sorted(glob.glob(os.path.join(D, "html", "*.html"))):
    s = BeautifulSoup(open(f, errors="ignore").read(), "html.parser")
    title = (s.find("h1").get_text(" ", strip=True) if s.find("h1") else "")
    dm = s.find("meta", attrs={"property": "article:published_time"})
    date = dm["content"][:10] if dm else ""
    body = s.find(class_=re.compile("entry-content|post-content|article-content")) or s
    blocks, cur = [], None
    for el in body.find_all(["p", "h2", "h3", "h4", "li", "table"]):
        t = el.get_text(" ", strip=True)
        if not t: continue
        if el.name in ("h2", "h3", "h4"):
            if cur: blocks.append(cur); cur = None
            continue
        if re.match(r"^(Example|Case Study|Extending Example|Continuing the prior example)\b", t):
            if cur: blocks.append(cur)
            cur = [t]
        elif cur is not None and len(cur) < 6:
            cur.append(t)
    if cur: blocks.append(cur)
    for i, b in enumerate(blocks):
        txt = " ".join(b)
        ages = re.findall(r"\b(?:age[sd]? |is |are |turns? )([5-8]\d)\b|\b([5-8]\d)[- ]year[- ]old", txt)
        money = re.findall(r"\$[\d,.]+ ?(?:million|k|K|M)?", txt)
        if ages and len(money) >= 2:
            out.append({"file": os.path.basename(f)[:-5], "title": title, "date": date, "i": i, "text": txt[:1800]})
json.dump(out, open(os.path.join(D, "examples.json"), "w"))
print(len(out), len({o['file'] for o in out}))
