import urllib.request, os, time, threading, queue
q=queue.Queue()
for l in open('dl/arch_list.txt'):
    u,ts=l.split()
    f='dl/arch/'+u.split('moneymag_archive/')[1].replace('/index.htm','').replace('/','_')+'.html'
    f=f.replace('?','_')
    if os.path.exists(f) and os.path.getsize(f)>2000: continue
    q.put((u,ts,f))
def w():
    while True:
        try: u,ts,f=q.get_nowait()
        except queue.Empty: return
        for k in range(3):
            try:
                r=urllib.request.urlopen(f'https://web.archive.org/web/{ts}id_/{u}',timeout=60).read()
                open(f,'wb').write(r); break
            except Exception as e: time.sleep(5)
        time.sleep(0.5)
ts=[threading.Thread(target=w) for _ in range(3)]
[t.start() for t in ts]; [t.join() for t in ts]
open('dl/arch_done2','w').write('x')
