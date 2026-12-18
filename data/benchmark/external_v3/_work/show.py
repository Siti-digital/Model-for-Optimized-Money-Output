import json,sys,re
d=json.load(open(sys.argv[1] if sys.argv[1].endswith('.json') else 'mc_texts.json'))
s0,s1=map(int,sys.argv[2].split(":"))
for k in sys.argv[3:]:
    for x in [x for x in d if x.startswith(k)]:
        b=re.sub(r'\s*\n\s*',' ',d[x])
        a=b.find('Money does not offer advisory services.')
        a=a+40 if a>=0 else 0
        p=re.search(r'Published: ([A-Za-z]+ \d+, \d{4})',b)
        e=b.find(' Connect Physical Address')
        body=b[a:e if e>0 else None]
        print('=====',x,p.group(1) if p else ''); print(body[s0:s1])
