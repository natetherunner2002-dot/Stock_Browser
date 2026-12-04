"""Send trade events to the Agent Towers app. Standard library only.

Usage in your agent code:
    from towers_client import trade_opened, trade_closed
    trade_opened("Agent Alpha", trade_id, symbol="AAPL", side="BUY")   # white light
    ...
    trade_closed("Agent Alpha", trade_id, pnl=+42.10)                   # green (pnl >= 0) or red (pnl < 0)

Where events go (environment variables):
    TOWERS_URL  one or more addresses, comma-separated. Default: the desktop app,
                http://127.0.0.1:7777/events. To also send to your live server:
                TOWERS_URL=http://127.0.0.1:7777/events,https://your-server.example.com/events
    TOWERS_KEY  the server's WRITE_KEY (sent as a Bearer token).

Calls never block your agent: events are queued and sent in batches from a
background thread. If the app is not running they are dropped quietly, so
training is never interrupted.
"""
import atexit
import json
import os
import queue
import threading
import time
import urllib.request

TOWERS_URLS = [u.strip() for u in os.environ.get("TOWERS_URL", "http://127.0.0.1:7777/events").split(",") if u.strip()]
TOWERS_KEY = os.environ.get("TOWERS_KEY", "")
_MAX_QUEUE = 20000
_BATCH = 500

_q = queue.Queue(maxsize=_MAX_QUEUE)
_thread = None
_lock = threading.Lock()


def _post(payload, timeout=3.0):
    data = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if TOWERS_KEY:
        headers["Authorization"] = "Bearer " + TOWERS_KEY
    ok = False
    for url in TOWERS_URLS:
        try:
            urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout).read()
            ok = True
        except Exception:
            pass
    return ok


def _drain():
    batch = []
    while len(batch) < _BATCH:
        try:
            batch.append(_q.get_nowait())
        except queue.Empty:
            break
    if batch:
        _post(batch)
    return len(batch)


def _worker():
    while True:
        if not _drain():
            time.sleep(0.05)


def send(event):
    """Queue one event (a dict). Returns False if the queue is full and the event was dropped."""
    global _thread
    if _thread is None:
        with _lock:
            if _thread is None:
                _thread = threading.Thread(target=_worker, name="towers-sender", daemon=True)
                _thread.start()
    try:
        _q.put_nowait({k: v for k, v in event.items() if v is not None})
        return True
    except queue.Full:
        return False


def flush(timeout=2.0):
    """Send everything still queued (called automatically when Python exits)."""
    end = time.time() + timeout
    while not _q.empty() and time.time() < end:
        _drain()


atexit.register(flush)


def trade_opened(agent, trade_id, symbol=None, side=None, qty=None, reason=None,
                 research=None, predictions=None, winner=None, tiebreak=None):
    """A trade is being placed (white light).

    reason:      why it was placed, in plain words.
    research:    findings that prompted it, e.g. [{"agent": "Dillon", "source": "Reuters", "summary": "..."}]
    predictions: each predictor's call and vote, e.g.
                 [{"agent": "Patrick", "call": "NVDA up 2%", "confidence": 0.7, "reasoning": "...", "vote": "Clayton"}]
    winner:      whose prediction was used; tiebreak=True if the vote was tied and the manager decided.
    """
    return send({"agent": agent, "id": str(trade_id), "status": "open", "symbol": symbol, "side": side, "qty": qty,
                 "reason": reason, "research": research, "predictions": predictions, "winner": winner,
                 "tiebreak": tiebreak})


def trade_closed(agent, trade_id, pnl, feedback=None):
    """The trade closed: green if pnl >= 0, red if below. feedback: what the manager reported back."""
    return send({"agent": agent, "id": str(trade_id), "status": "closed", "pnl": round(float(pnl), 2),
                 "feedback": feedback})


def trade_canceled(agent, trade_id):
    return send({"agent": agent, "id": str(trade_id), "status": "canceled"})


def research(agent, summary, source=None, symbols=None, to=None, uncertainty=None, links=None):
    """A research agent reported a finding (blue window). links: source URLs. to: which agents it was sent to."""
    return send({"type": "research", "agent": agent, "summary": summary, "source": source,
                 "symbols": symbols, "to": to, "uncertainty": uncertainty, "links": links})


def prediction(agent, call, symbol=None, confidence=None, reasoning=None, vote=None,
               horizon=None, evidence=None, assumptions=None, vote_reason=None):
    """A predictor made a call (amber window). confidence: 0-1. evidence/assumptions: lists of short strings.
    vote: whose reasoning it voted for; vote_reason: why."""
    return send({"type": "prediction", "agent": agent, "call": call, "symbol": symbol,
                 "confidence": confidence, "reasoning": reasoning, "vote": vote, "horizon": horizon,
                 "evidence": evidence, "assumptions": assumptions, "vote_reason": vote_reason})


def note(agent, text, kind="thought", symbol=None, ref=None):
    """Anything else an agent is thinking or posting; shows in its log.
    kind: e.g. "thought", "review", "vote", "skip". ref: the trade id it is about (e.g. a post-trade review)."""
    return send({"type": "note", "agent": agent, "text": text, "kind": kind, "symbol": symbol, "ref": ref})


if __name__ == "__main__":
    import random
    for i in range(20):
        agent = random.choice(["py-agent-1", "py-agent-2"])
        trade_opened(agent, i, symbol="SPY", side="BUY")
        time.sleep(0.3)
        trade_closed(agent, i, pnl=random.uniform(-100, 100))
    flush()
    print("sent 20 test trades")
