"""Combo study (2026-12-08): gap-and-go plus filters, and blended portfolios of several setups, scored on
the TUNING years only (105 combos). The best one was then scored once on the holdout (see PR 25).

    python3 examples/combo_study.py runs/bars.json.gz runs/combo_tuning.json
"""
import sys, itertools, json; sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..'))
import numpy as np
from predictors.signal_lab import *
from predictors import signals as S
from predictors.signal_search import feature_matrix
m=Market.load(sys.argv[1]); f=S._features(m)
ds,de,hs,he=periods(m)
def filt(evs, cond):
    return [e for e in evs if cond(e.sym,e.t)]
def fm(n): return feature_matrix(m,n)
gg=S.gap_go(m,regime=None)
filters={
 'none':lambda s,t:True,
 'spy>200':lambda s,t:S.regime_ok(m,t),
 'stock>sma50':lambda s,t:m.C[s,t]>f['sma50'][s,t],
 'mom12>0':lambda s,t:f['mom12_1'][s,t]>0,
 'near52wHi':lambda s,t:fm('hi_dist')[s,t]>=-0.15,
 'closeTop':lambda s,t:f['rng_pos'][s,t]>=0.6,
 'notExtended':lambda s,t:f['r21'][s,t]<0.25,
}
def tag(evs,pri):
    return [Event(e.t,e.sym,e.side,pri*100+min(e.score,99),{'setup':e.info.get('setup')}) for e in evs]
rev=S.reversal(m,regime=None); brk=S.breakout(m,regime=None); mom=S.momentum(m,regime=None)
res=[]; n=0
# 1) gap-and-go + up to 2 filters, 3 portfolio shapes
for k in (1,2):
  for combo in itertools.combinations([x for x in filters if x!='none'],k):
    ev=filt(gg,lambda s,t:all(filters[c](s,t) for c in combo))
    for slots,hold in ((10,10),(20,10),(20,20)):
      n+=1; r=simulate(m,ev,Rules(slots=slots,hold=hold),ds,de,name=f"gg+{'+'.join(combo)} s{slots}h{hold}"); res.append((r,('gg',combo,slots,hold)))
# 2) blends: gap-and-go first, others fill free slots
fams={'rev':rev,'brk':brk,'mom':mom}
for k in (1,2,3):
  for combo in itertools.combinations(fams,k):
    ev=tag(gg,9)+sum([tag(fams[c],5-i) for i,c in enumerate(combo)],[])
    for slots,hold in ((10,10),(20,10),(20,20)):
      for regime in (False,True):
        e2=filt(ev,lambda s,t:S.regime_ok(m,t)) if regime else ev
        n+=1; r=simulate(m,e2,Rules(slots=slots,hold=hold),ds,de,name=f"blend gg+{'+'.join(combo)}{' spy>200' if regime else ''} s{slots}h{hold}"); res.append((r,('blend',combo,slots,hold,regime)))
print('combos tried on tuning years:',n)
ok=[x for x in res if x[0].passed]
print('passed tuning:',len(ok))
for r,_ in sorted(res,key=lambda x:-(x[0].final_equity if x[0].max_dd_pct<10 else 0))[:15]: print(r.line())
json.dump([[r.name,r.final_equity,r.max_dd_pct,r.excess_t,r.passed] for r,_ in res],open(sys.argv[2],'w'))
