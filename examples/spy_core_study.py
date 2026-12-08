"""SPY core study (2026-12-08): $1,500 with idle money in SPY; each trade sells a slice of SPY at entry and
puts the proceeds back at exit. Current rules (the backtest trades: Clayton + Taylor, 1 day, 5% stop) and
gap-and-go variants, at $500/$300/$50 a trade, vs holding SPY. Run from the repo root (reads backtest-data).

    python3 examples/spy_core_study.py runs/bars.json.gz
"""
import sys,json,subprocess; sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..'))
from predictors.signal_lab import *
from predictors import signals as S
m=Market.load(sys.argv[1]); f=S._features(m)
ds,de,hs,he=periods(m)
tr=[json.loads(x) for x in subprocess.check_output(['git','show','origin/backtest-data:trades.jsonl']).decode().splitlines() if x.strip()]
cur=[Event(m.ix[t['decided']],m.si[t['symbol']],1 if t['side'] in('BUY','buy','long',1) else -1,1.0) for t in tr if t['decided'] in m.ix and t['symbol'] in m.si and not t.get('skipped_by_lessons')]
gg=S.gap_go(m,regime=None); ggm=[e for e in gg if f['mom12_1'][e.sym,e.t]>0]
print(len(cur),'current-rule trades')
for lab,(a,b) in (('all',(ds,he)),('holdout',(hs,he))):
  print('==',lab, m.dates[a],m.dates[b])
  print(simulate(m,[],Rules(park='spy'),a,b,capital=1500,name='SPY only (park)').line())
  for name,ev,hold,stop in (('current rules (Clayton+Taylor)',cur,1,5),('gap-and-go h10 stop5',gg,10,5),('gap-and-go h10',gg,10,None),('gap-and-go+mom h10 stop5',ggm,10,5),('gap-and-go h1 stop5',gg,1,5)):
    for slots in (3,5,30):
      r=simulate(m,ev,Rules(slots=slots,hold=hold,stop_pct=stop,park='spy'),a,b,capital=1500,name=f'{name} ${1500//slots}/trade')
      print(r.line())
