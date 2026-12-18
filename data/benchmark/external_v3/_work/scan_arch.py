import re,glob,sys
sys.path.insert(0,'.')
from html2txt import txt
seen=set(open('arch_seen.txt').read().split()) if __import__('os').path.exists('arch_seen.txt') else set()
out=[]
for f in sorted(glob.glob('dl/arch/*.html')):
    if f in seen: continue
    h=open(f,errors='ignore').read()
    if len(h)<3000: continue
    seen.add(f)
    m=re.search(r'<title>(.*?)</title>',h,re.S)
    t=re.sub(r'\s+',' ',txt(f))
    pl=len(re.findall(r'financial planner|financial adviser|financial advisor|planner',t))
    am=len(re.findall(r'\$\d',t))
    ag=len(re.findall(r'\b(\d\d)-year-old|\bage[sd]? \d\d|, \d\d,|\(\d\d\)',t))
    if pl>=2 and am>=6: out.append((f[8:-5],len(t),pl,am,ag,(m.group(1).strip()[:75] if m else '')))
open('arch_seen.txt','w').write('\n'.join(seen))
for o in out: print(*o)
