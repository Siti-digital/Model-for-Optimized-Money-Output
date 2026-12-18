import json,re,sys
keep=json.load(open('dl/smartasset/keep.json'))
lo,hi=int(sys.argv[1]),int(sys.argv[2])
KW=r"(recommend|I'd|I would|consider|convert|claim|delay|bracket|allocation|%|withdraw|stocks|bonds|annuit|bucket|should|makes sense)"
for i,d in enumerate(keep[lo:hi],lo):
    a=" ".join(d['answer'])
    sents=[s for s in re.split(r'(?<=[.!?])\s+',a) if re.search(KW,s) and not re.search(r'financial advisor|matching tool|connect with',s,re.I)]
    print(f"[{i}] {d['file'][:-5]} | {d['date']} | {(d['author'] or '?').split(',')[0]}")
    print(" Q:",d['question'][:700])
    print(" A:"," ".join(s[:220] for s in sents[:4]))
