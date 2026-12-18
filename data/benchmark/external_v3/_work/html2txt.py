import re,html,sys
def txt(path):
    t=open(path,errors='ignore').read()
    t=re.sub(r'<script.*?</script>|<style.*?</style>','',t,flags=re.S)
    m=re.search(r'<div id="storytext".*?</div>\s*<div',t,re.S)
    t=re.sub(r'</(p|h\d|li|div|tr)>','\n',t)
    t=html.unescape(re.sub(r'<[^>]+>',' ',t)); t=re.sub(r'[ \t]+',' ',t); t=re.sub(r'\n\s*\n+','\n',t)
    return t
if __name__=='__main__':
    a,b=map(int,sys.argv[1].split(':'))
    for p in sys.argv[2:]:
        t=txt(p); print('=====',p,len(t)); print(re.sub(r'\s*\n\s*',' ',t)[a:b])
