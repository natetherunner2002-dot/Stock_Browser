"""Show a Backtrader strategy's trades on the Agent Towers app.

    from towers_backtrader import TowersAnalyzer
    cerebro.addanalyzer(TowersAnalyzer, agent="My strategy")
    cerebro.run()

Each Backtrader trade becomes one light: white when it opens, green or red when
it closes, using Backtrader's own profit after commission (pnlcomm).
Set delay=0.05 to slow the replay down so you can watch a fast backtest.
"""
import time

import backtrader as bt

from towers_client import send


class TowersAnalyzer(bt.Analyzer):
    params = (("agent", "backtrader"), ("delay", 0.0))

    def start(self):
        self.run_id = int(time.time() * 1000)

    def notify_trade(self, trade):
        tid = f"bt{self.run_id}-{trade.ref}"
        sym = trade.data._name or None
        if trade.justopened:
            send({"agent": self.p.agent, "id": tid, "status": "open", "symbol": sym,
                  "side": "BUY" if trade.size > 0 else "SELL"})
        elif trade.isclosed:
            send({"agent": self.p.agent, "id": tid, "status": "closed", "pnl": round(trade.pnlcomm, 2)})
        if self.p.delay:
            time.sleep(self.p.delay)

    def get_analysis(self):
        return {}
