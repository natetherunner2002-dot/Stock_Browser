"""Serve the animated ACME test and optionally forward trades to Agent Towers."""
import argparse
import json
import os
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from mock_trade import complete_run


def stages(run):
    predictors = [item["agent"] for item in run["predictions"]]
    for report in run["research"]:
        yield [report["agent"], '🔎', "Researching", report["finding"]], None
        yield [report["agent"], '📨', "Sending research", report["finding"], *predictors], None
        if report["uncertainty"]:
            yield [report["agent"], '⚠️', "Report sent · evidence flagged", report["uncertainty"]], None
    for case in run["predictions"]:
        name = case["agent"]
        yield [name, '🤔', "Preparing forecast", name + " is reviewing the inputs"], None
        yield [name, '💡', "Forecast $" + str(case["forecast_usd"]), case["rationale"]], None
    for voter, candidate in run["tally"]["votes"].items():
        yield [voter, '🙋', "Votes for " + candidate, voter + " votes for " + candidate, "Taylor"], None
    winner = run["tally"]["winner"]
    yield ["Taylor", '🗳️', "Selects " + winner, winner + " wins 2–1"], None
    trade = run["trade"]
    identity = {"id": str(uuid.uuid4()), "agent": "Taylor", "symbol": trade["ticker"]}
    yield ["Taylor", '🛒', "Simulated buy", "Entry $" + str(trade["entry_usd"])], {
        **identity, "status": "open", "side": "BUY"}
    yield ["Taylor", '📊', f"Trade closed · P&L {trade['profit_usd']:+} USD", "Close $" + str(trade["exit_usd"])
           + " · P/L $" + str(trade["profit_usd"]), *predictors], {
        **identity, "status": "closed", "pnl": trade["profit_usd"]}
    for review in run["reviews"]:
        error = review["forecast_minus_actual_usd"]
        direction = "correct" if review["direction_correct"] else "missed"
        yield [review["agent"], '📝', f"Direction {direction} · error {error:+} USD",
               review["adjustment_to_test"]], None


def handler(towers_url, interval):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                page = Path(__file__).with_name("acme_live.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page)
            elif self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    for step, trade_event in stages(complete_run()):
                        self.send_event("stage", step)
                        if trade_event and towers_url:
                            headers = {"Content-Type": "application/json"}
                            key = os.environ.get("TOWERS_KEY")
                            if key:
                                headers["Authorization"] = "Bearer " + key
                            try:
                                request = Request(towers_url, json.dumps(trade_event).encode(), headers)
                                with urlopen(request, timeout=4) as response:
                                    response.read()
                            except OSError:
                                self.send_event("notice", "Agent Towers did not accept a trade event.")
                        time.sleep(interval)
                    self.send_event("done", None)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.send_error(404)

        def send_event(self, name, payload):
            self.wfile.write(f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode())
            self.wfile.flush()

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--interval", type=float, default=1.05)
    parser.add_argument("--towers-url", help="Optional Agent Towers /events endpoint")
    args = parser.parse_args()
    if args.interval < 0:
        parser.error("--interval must be nonnegative")
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.towers_url, args.interval)) as server:
        print("Open http://127.0.0.1:" + str(server.server_port), file=sys.stderr, flush=True)
        server.serve_forever()

