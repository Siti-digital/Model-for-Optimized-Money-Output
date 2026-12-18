"""FOS decision text -> compact digest (complaint, ages, amounts, ATR, recommendation sentences, outcome)."""
import re, glob, os, json, sys
D = os.path.join(os.path.dirname(__file__), "dl", "fos", "txt")
def clean(t): return re.sub(r"\s+", " ", t)
out = []
for f in sorted(glob.glob(os.path.join(D, "*.txt"))):
    t = clean(open(f, errors="ignore").read())
    did = os.path.basename(f)[:-4]
    comp = re.search(r"The complaint (.{0,400})", t)
    sents = re.split(r"(?<=[.!?’'])\s+(?=[A-Z‘'])", t)
    pick = lambda pat, n: [s[:260] for s in sents if re.search(pat, s, re.I)][:n]
    d = {"id": did, "chars": len(t),
         "complaint": comp.group(1)[:400] if comp else t[:300],
         "ages": pick(r"\baged? \d\d|\b\d\d years? old|\bage \d\d", 3),
         "money": pick(r"£\s?[\d,.]+ ?(k|m|million)?", 5),
         "atr": pick(r"attitude to risk|ATR|risk profile|risk level", 3),
         "rec": pick(r"\b(recommend(ed|ation)|advised (him|her|them) to)\b", 5),
         "alloc": pick(r"\d{1,3}(\.\d)?% (in |of )?(equit|shares|bonds|fixed|cash|property)", 3),
         "outcome": pick(r"(my final decision|I (do not|don't)? ?uphold|I uphold|I’m upholding|not upholding)", 2)}
    out.append(d)
json.dump(out, open(os.path.join(os.path.dirname(D), "digest.json"), "w"), indent=0)
print(len(out))
