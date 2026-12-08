"""Short study (2026-12-08): 40 short variants on the tuning years, 1%/year borrow cost.

    python3 examples/short_study.py runs/bars.json.gz
"""
import sys; sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..'))
from predictors.signal_lab import *
from predictors import signals as S
m=Market.load(sys.argv[1]); ds,de,hs,he=periods(m)
fams={}
for bear in (False,True):
    b=' bear-only' if bear else ''
    fams['gap-down'+b]=S.gap_down(m,bear=bear)
    fams['gap-down 6% 3x'+b]=S.gap_down(m,0.06,3.0,bear=bear)
    fams['breakdown'+b]=S.breakdown(m,bear=bear)
    fams['fade 5-day runup'+b]=S.fade_runup(m,bear=bear)
    fams['momentum losers'+b]=S.momentum_losers(m,bear=bear)
n=0; res=[]
for name,ev in fams.items():
    for slots,hold,stop in ((10,5,None),(20,10,None),(20,10,8),(10,20,None)):
        n+=1; r=simulate(m,ev,Rules(slots=slots,hold=hold,stop_pct=stop),ds,de,name=f'{name} s{slots}h{hold}st{stop}'); res.append((r,name,slots,hold,stop))
print('short variants tried on tuning years:',n,' SPY tuning',res[0][0].spy_equity)
for r,*_ in sorted(res,key=lambda x:-x[0].excess_t)[:12]: print(r.line())
print('passed tuning:',sum(r.passed for r,*_ in res))
