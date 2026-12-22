import sys,re
from collections import Counter
from pathlib import Path
d=Path.home()/'.local/share/redrock/evidence-81'
arm,name=sys.argv[1:3]
runs=[[l for l in p.read_text(errors='replace').splitlines() if l.startswith('dump ')] for p in sorted(d.glob(f'{arm}.{name}.*.log'))]
print(len(runs),'runs',[len(r) for r in runs])
n=min(map(len,runs))
def key(l): return re.match(r'dump (pos=\d+ blk=\d+ \S+)',l).group(1)
alive=set(range(len(runs)))
# at each stage, majority value among runs that still follow the majority; log where a run leaves
for i in range(n):
    c=Counter(runs[r][i] for r in alive); top=c.most_common(1)[0][0]
    for r in sorted(alive):
        if runs[r][i]!=top:
            print(f'run {r} leaves at line {i}: {runs[r][i]}\n{"":10}majority ({c[top]}): {top}'); 
    alive={r for r in alive if runs[r][i]==top}
print('still together to the end:',sorted(alive))
