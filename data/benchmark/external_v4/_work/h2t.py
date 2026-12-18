import re,html,sys
def txt(p):
    t=open(p,errors='ignore').read()
    t=re.sub(r'<script.*?</script>|<style.*?</style>|<nav.*?</nav>|<header.*?</header>|<footer.*?</footer>','',t,flags=re.S)
    t=re.sub(r'</(p|h\d|li|div|tr)>','\n',t)
    t=html.unescape(re.sub(r'<[^>]+>',' ',t)); t=re.sub(r'[ \t]+',' ',t); t=re.sub(r'\n\s*\n+','\n',t)
    return t
for p in sys.argv[1:]:
    t=txt(p); open(p.replace('.html','.txt'),'w').write(t); print(p,len(t))
