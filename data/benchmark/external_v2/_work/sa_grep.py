import json,re,sys
keep={json.loads(l)['file'][:-5]:json.loads(l) for l in open('dl/smartasset/articles.jsonl')}
pat=sys.argv[1]; n=int(sys.argv[3]) if len(sys.argv)>3 else 4
for f in sys.argv[2].split(','):
    d=keep[f]; a=" ".join(d['answer'])
    ss=[s for s in re.split(r'(?<=[.!?])\s+',a) if re.search(pat,s,re.I) and not re.search(r'financial advisor|matching tool|connect with',s,re.I)]
    print(f"[{f}]"," | ".join(s[:260] for s in ss[:n]))
