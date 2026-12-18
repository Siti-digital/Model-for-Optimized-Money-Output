import re,html,sys,glob,os,json
out={}
for f in glob.glob('dl/mc/*.html'):
    t=open(f,errors='ignore').read()
    m=re.search(r'<article.*?</article>',t,re.S)
    b=m.group(0) if m else t
    b=re.sub(r'<script.*?</script>|<style.*?</style>|<nav.*?</nav>','',b,flags=re.S)
    b=re.sub(r'</(p|h\d|li|div)>','\n',b)
    b=html.unescape(re.sub(r'<[^>]+>',' ',b)); b=re.sub(r'[ \t]+',' ',b); b=re.sub(r'\n\s*\n+','\n',b)
    out[os.path.basename(f)[:-5]]=b
json.dump(out,open('mc_texts.json','w'))
sc=[]
for k,b in out.items():
    s=0
    if re.search(r'planner|adviser|advisor|CFP',b): s+=1
    if re.search(r'\bages? \d\d|\d\d-year-old|, \d\d\b',b): s+=1
    if len(re.findall(r'\$\d',b))>=4: s+=1
    if re.search(r'THE PROBLEM|The Problem|Makeover|makeover|ASSETS|GOALS',b): s+=2
    if re.search(r'401\(k\)|IRA|Roth',b): s+=1
    sc.append((s,len(b),k))
sc.sort(reverse=True)
for s,l,k in sc[:150]: print(s,l,k)
