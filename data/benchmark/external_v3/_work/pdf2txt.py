import sys; sys.path.insert(0,'/private/tmp/claude-501/-Users-jils-momo-server/47b357e4-708b-4e47-8ef2-9fcf6f3bbfe6/scratchpad/pylib')
from pypdf import PdfReader
r=PdfReader(sys.argv[1]); out=open(sys.argv[2],'w')
for i,p in enumerate(r.pages):
    out.write(f'\n\n=== page {i+1} ===\n'+(p.extract_text() or ''))
