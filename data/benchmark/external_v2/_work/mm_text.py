import sys, glob, os, json, re
from bs4 import BeautifulSoup
D = os.path.join(os.path.dirname(__file__), "dl", "moneymag")
out = {}
for f in sorted(glob.glob(os.path.join(D, "html", "*"))):
    s = BeautifulSoup(open(f, errors="ignore").read(), "html.parser")
    for x in s(["script", "style"]): x.decompose()
    t = s.get_text(" ", strip=True)
    i = t.find("NEW YORK (Money")
    if i < 0: i = t.find("(Money Magazine)")
    body = t[i:] if i >= 0 else t
    j = body.find("Find this article at")
    body = body[:j] if j > 0 else body[:9000]
    out[os.path.basename(f)] = {"title": (s.title.string if s.title else "").strip(), "len": len(body), "text": body}
json.dump(out, open(os.path.join(D, "texts.json"), "w"))
for k, v in out.items(): print(v["len"], k[:75], "|", v["title"][:60])
