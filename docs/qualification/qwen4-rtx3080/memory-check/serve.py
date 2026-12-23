# one engine process, the same prompt N times with an unrelated one between, --dump-layers: does it agree with itself?
import subprocess,sys,os,importlib.util
from collections import Counter
from pathlib import Path
R=Path(__file__).resolve().parents[2]; H=Path.home()
N=int(sys.argv[1]); out=Path(sys.argv[2]); steps=8
trivia=(R/'qwen4-cuda-control/references/chat-trivia.prompt.ids').read_text().strip()
other=(R/'qwen4-cuda-control/references/chat-code.prompt.ids').read_text().strip().split(',')[3:8]
M=next((H/'.local/share/redrock/models').glob('ISTA*'))/'Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf'
E=H/'redrock-candidates/qwen4-cuda86-080c577/runtime/bin/strata-poly-qwen4'
cmd=['systemd-run','--user','--scope','--quiet','-p','MemoryMax=44G','-p','MemorySwapMax=0','-p','RuntimeMaxSec=100',str(E),'--model',str(M),'--max-context','131072','--no-draft','--lookup','0','--window','1','--vram-reserve-mib','2048','--serve','--dump-layers']
env={**os.environ,'CUDA_VISIBLE_DEVICES':'GPU-81c383ac-6537-0a43-cf95-47a50b07d46c'}
with open(out,'w') as err:
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,env=env)
    def until(*w):
        while True:
            l=p.stdout.readline()
            if not l: raise SystemExit('engine ended')
            if l.startswith(w): return l
    until('READY')
    marks=[]
    for i in range(N):
        for ids,k in ((','.join(other),1),(trivia,steps)):
            err.flush(); a=out.stat().st_size
            p.stdin.write(f'GEN {k} {ids}\n'); p.stdin.flush(); d=until('DONE','ERR')
            marks.append((a,out.stat().st_size,k,d.split()[8] if d.startswith('DONE') else d))
    p.stdin.write('QUIT\n'); p.stdin.flush(); p.wait(30)
raw=out.read_bytes(); runs=[[l for l in raw[a:b].decode(errors='replace').splitlines() if l.startswith('dump ')] for a,b,k,_ in marks if k==steps]
print('reused',{m[3] for m in marks if m[2]==steps},'lines',{len(r) for r in runs},'different runs',len(set(map(tuple,runs))),'of',N)
common=[Counter(c).most_common(1)[0][0] for c in zip(*runs)]
for i,r in enumerate(runs):
    d=next((k for k,(x,y) in enumerate(zip(r,common)) if x!=y),None)
    if d is not None: print(f'run {i}: {r[d][5:95]}\n   usual: {common[d][5:95]}')
