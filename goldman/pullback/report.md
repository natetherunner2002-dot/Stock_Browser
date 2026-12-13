# Value and momentum with a pull-back rule
Tuning 2022-10-14..2025-04-10, holdout 2025-04-11..2026-12-07. Monthly, top 20. Pass = tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, beat 90%+ of random twins.

## value

### value: no control (reference)
- tuning: $22,409 vs SPY $17,687, DD 14.8%, 580 trades, twins 100% -> fail: drawdown 14.9% (limit 10%)
- holdout: $19,536 vs SPY $16,813, DD 10.4%, 400 trades, twins 95% -> fail: drawdown 10.4% (limit 10%)

### value: stop 10%
- tuning: $18,759 vs SPY $17,687, DD 14.1%, 580 trades, twins 95% -> fail: drawdown 14.1% (limit 10%)
- holdout: $19,655 vs SPY $16,813, DD 9.7%, 400 trades, twins 100% -> pass

### value: trailing 10%
- tuning: $18,906 vs SPY $17,687, DD 11.3%, 580 trades, twins 95% -> fail: drawdown 11.3% (limit 10%)
- holdout: $19,056 vs SPY $16,813, DD 10.7%, 400 trades, twins 95% -> fail: drawdown 10.7% (limit 10%)

### value: losing-streak brake
- tuning: $20,218 vs SPY $17,687, DD 14.8%, 560 trades, twins 100% -> fail: drawdown 14.9% (limit 10%)
- holdout: $16,836 vs SPY $16,813, DD 10.4%, 360 trades, twins 100% -> fail: drawdown 10.4% (limit 10%)

### value: drawdown brake 5%
- tuning: $19,337 vs SPY $17,687, DD 14.9%, 540 trades, twins 100% -> fail: drawdown 14.9% (limit 10%)
- holdout: $16,542 vs SPY $16,813, DD 10.3%, 340 trades, twins 65% -> fail: did not beat SPY; drawdown 10.3% (limit 10%)

### value: calm market
- tuning: $18,584 vs SPY $17,687, DD 10.7%, 400 trades, twins 100% -> fail: drawdown 10.7% (limit 10%)
- holdout: $15,888 vs SPY $16,813, DD 8.3%, 240 trades, twins 75% -> fail: did not beat SPY

### value: SPY 50-day trend
- tuning: $21,727 vs SPY $17,687, DD 13.2%, 460 trades, twins 100% -> fail: drawdown 13.2% (limit 10%)
- holdout: $13,984 vs SPY $16,813, DD 12.3%, 300 trades, twins 70% -> fail: did not beat SPY; drawdown 12.3% (limit 10%)

### value: half size + SPY
- tuning: $19,420 vs SPY $17,687, DD 11.5%, 580 trades, twins 100% -> fail: drawdown 11.5% (limit 10%)
- holdout: $16,725 vs SPY $16,813, DD 7.8%, 400 trades, twins 95% -> fail: did not beat SPY

### value: brake + half size
- tuning: $19,010 vs SPY $17,687, DD 11.5%, 560 trades, twins 100% -> fail: drawdown 11.5% (limit 10%)
- holdout: $15,579 vs SPY $16,813, DD 7.2%, 360 trades, twins 100% -> fail: did not beat SPY

## momentum

### momentum: no control (reference)
- tuning: $30,442 vs SPY $17,687, DD 31.8%, 580 trades, twins 100% -> fail: drawdown 31.8% (limit 10%)
- holdout: $28,702 vs SPY $16,813, DD 43.3%, 400 trades, twins 100% -> fail: drawdown 43.3% (limit 10%)

### momentum: stop 10%
- tuning: $17,367 vs SPY $17,687, DD 22.6%, 580 trades, twins 95% -> fail: did not beat SPY; drawdown 22.6% (limit 10%)
- holdout: $20,203 vs SPY $16,813, DD 32.2%, 400 trades, twins 100% -> fail: drawdown 32.2% (limit 10%)

### momentum: trailing 10%
- tuning: $17,169 vs SPY $17,687, DD 23.3%, 580 trades, twins 90% -> fail: did not beat SPY; drawdown 23.3% (limit 10%)
- holdout: $17,066 vs SPY $16,813, DD 37.5%, 400 trades, twins 75% -> fail: drawdown 37.5% (limit 10%)

### momentum: losing-streak brake
- tuning: $24,101 vs SPY $17,687, DD 27.2%, 440 trades, twins 100% -> fail: drawdown 27.2% (limit 10%)
- holdout: $26,306 vs SPY $16,813, DD 35.8%, 280 trades, twins 100% -> fail: drawdown 35.8% (limit 10%)

### momentum: drawdown brake 5%
- tuning: $31,808 vs SPY $17,687, DD 27.2%, 400 trades, twins 100% -> fail: drawdown 27.2% (limit 10%)
- holdout: $27,398 vs SPY $16,813, DD 25.9%, 260 trades, twins 100% -> fail: drawdown 25.9% (limit 10%)

### momentum: calm market
- tuning: $21,261 vs SPY $17,687, DD 25.1%, 400 trades, twins 100% -> fail: drawdown 25.1% (limit 10%)
- holdout: $14,530 vs SPY $16,813, DD 41.5%, 240 trades, twins 45% -> fail: did not beat SPY; drawdown 41.5% (limit 10%)

### momentum: SPY 50-day trend
- tuning: $25,492 vs SPY $17,687, DD 27.2%, 460 trades, twins 100% -> fail: drawdown 27.2% (limit 10%)
- holdout: $16,104 vs SPY $16,813, DD 39.9%, 300 trades, twins 100% -> fail: did not beat SPY; drawdown 39.9% (limit 10%)

### momentum: half size + SPY
- tuning: $22,958 vs SPY $17,687, DD 20.5%, 580 trades, twins 100% -> fail: drawdown 20.5% (limit 10%)
- holdout: $20,818 vs SPY $16,813, DD 26.8%, 400 trades, twins 100% -> fail: drawdown 26.8% (limit 10%)

### momentum: brake + half size
- tuning: $20,337 vs SPY $17,687, DD 17.3%, 440 trades, twins 100% -> fail: drawdown 17.3% (limit 10%)
- holdout: $19,274 vs SPY $16,813, DD 21.2%, 280 trades, twins 100% -> fail: drawdown 21.2% (limit 10%)

16 new checks (references excluded); luck bar for t: 2.64 counting the 17 earlier. Passed tuning: none. Passed both: none.
