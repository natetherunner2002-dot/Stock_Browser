// Turns an incoming message into a clean event. Shared by the desktop app, the live server and the web page.
//
// type "trade" (default): { agent, id, status, pnl, symbol, side, qty, reason, research[], predictions[], winner, tiebreak, feedback }
//   status: "open" (white), "win" (green), "loss" (red), "canceled" (light removed), or "closed" + pnl.
// type "research":   { agent, id, summary, source, symbols[], uncertainty, links[], to[] }   a research agent's finding
// type "prediction": { agent, id, symbol, call, confidence, horizon, reasoning, evidence[], assumptions[], vote, vote_reason }
// type "note":       { agent, id, kind, text, symbol, ref }   anything else an agent is thinking or posting
//                    (kind e.g. "thought", "review", "vote", "skip"; ref = a trade id it is about)
// type "chat":       { agent, id, room, title, symbol, kind, text, to[] }   one message in the team's group chat;
//                    room = the conversation (one per round), to = who it is addressed to (empty = everyone)
const OPEN = new Set(['open', 'pending', 'attempting', 'submitted', 'entered']);
const WIN = new Set(['win', 'profit', 'won', 'gain']);
const LOSS = new Set(['loss', 'lose', 'lost']);
const CANCEL = new Set(['canceled', 'cancelled', 'cancel', 'rejected', 'expired']);
const CLOSED = new Set(['closed', 'close', 'exit', 'filled_close', 'done']);
const TYPES = new Set(['trade', 'research', 'prediction', 'note', 'chat']);

const str = (v, n) => (v === undefined || v === null || v === '' ? null : String(v).slice(0, n));
const strList = (v, maxItems, n) => (Array.isArray(v) ? v.slice(0, maxItems).map((x) => str(x, n)).filter(Boolean) : []);
function conf(v) {
  if (v === undefined || v === null || v === '') return null;
  let c = Number(v);
  if (!Number.isFinite(c)) return null;
  if (c > 1) c = c / 100;
  return Math.max(0, Math.min(1, c));
}
function prediction(p) {
  if (!p || typeof p !== 'object') return null;
  const agent = str(p.agent, 64);
  if (!agent) return null;
  return { agent, symbol: str(p.symbol, 16), call: str(p.call, 240), confidence: conf(p.confidence),
           horizon: str(p.horizon, 40), reasoning: str(p.reasoning, 1200), evidence: strList(p.evidence, 8, 300),
           assumptions: strList(p.assumptions, 8, 300), vote: str(p.vote, 64), vote_reason: str(p.vote_reason, 600) };
}
function finding(r) {
  if (!r || typeof r !== 'object') return null;
  const agent = str(r.agent, 64);
  if (!agent) return null;
  return { agent, source: str(r.source, 80), summary: str(r.summary, 900), symbols: strList(r.symbols, 10, 12),
           uncertainty: str(r.uncertainty, 400), links: links(r.links) };
}

// only plain web links, so a page can safely show them as links
const links = (v) => strList(v, 8, 300).filter((u) => /^https?:\/\/[^\s"'<>]+$/i.test(u));

let autoId = 0;
function normalizeEvent(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return { error: 'event must be a JSON object' };
  const type = String(raw.type || 'trade').toLowerCase();
  if (!TYPES.has(type)) return { error: `unknown type "${type}" (use trade, research, prediction, note or chat)` };
  const agent = raw.agent ?? raw.agent_id ?? raw.agentId;
  if (agent === undefined || agent === null || agent === '') return { error: 'missing "agent"' };
  let id = raw.id ?? raw.trade_id ?? raw.tradeId;
  const ts = Number(raw.ts) || Date.now();
  const base = { type, agent: String(agent).slice(0, 64), ts };

  if (type === 'research') {
    id = id ?? `r${ts}-${++autoId}`;
    return { event: { ...base, id: String(id).slice(0, 128), ...finding({ ...raw, agent: base.agent }), agent: base.agent,
                      to: strList(raw.to, 8, 64) } };
  }
  if (type === 'note') {
    const text = str(raw.text ?? raw.summary ?? raw.message, 1500);
    if (!text) return { error: 'note needs "text"' };
    id = id ?? `n${ts}-${++autoId}`;
    return { event: { ...base, id: String(id).slice(0, 128), kind: str(raw.kind, 24) || 'thought', text,
                      symbol: str(raw.symbol, 16), ref: str(raw.ref, 128) } };
  }
  if (type === 'chat') {
    const text = str(raw.text ?? raw.message, 1500);
    if (!text) return { error: 'chat needs "text"' };
    const room = str(raw.room, 128) || 'team';
    id = id ?? `c${ts}-${++autoId}`;
    return { event: { ...base, id: String(id).slice(0, 128), room, title: str(raw.title, 120), symbol: str(raw.symbol, 16),
                      kind: str(raw.kind, 24) || 'say', text, to: strList(raw.to, 8, 64) } };
  }
  if (type === 'prediction') {
    id = id ?? `p${ts}-${++autoId}`;
    return { event: { ...base, id: String(id).slice(0, 128), ...prediction({ ...raw, agent: base.agent }), agent: base.agent } };
  }

  if (id === undefined || id === null || id === '') return { error: 'missing "id" (trade id)' };
  const pnl = raw.pnl === undefined || raw.pnl === null ? null : Number(raw.pnl);
  if (pnl !== null && !Number.isFinite(pnl)) return { error: '"pnl" must be a number' };
  const s = String(raw.status ?? (pnl === null ? 'open' : 'closed')).toLowerCase();
  let status;
  if (OPEN.has(s)) status = 'open';
  else if (WIN.has(s)) status = 'win';
  else if (LOSS.has(s)) status = 'loss';
  else if (CANCEL.has(s)) status = 'canceled';
  else if (CLOSED.has(s)) {
    if (pnl === null) return { error: 'status "closed" needs "pnl" to pick green or red' };
    status = pnl >= 0 ? 'win' : 'loss';
  } else return { error: `unknown status "${s}" (use open, win, loss, canceled, or closed with pnl)` };

  const qty = raw.qty === undefined || raw.qty === null ? null : Number(raw.qty);
  return {
    event: {
      ...base,
      id: String(id).slice(0, 128),
      status,
      pnl,
      symbol: str(raw.symbol, 16),
      side: str(raw.side, 8),
      qty: Number.isFinite(qty) ? qty : null,
      reason: str(raw.reason, 800),
      research: Array.isArray(raw.research) ? raw.research.slice(0, 8).map(finding).filter(Boolean) : null,
      predictions: Array.isArray(raw.predictions) ? raw.predictions.slice(0, 6).map(prediction).filter(Boolean) : null,
      winner: str(raw.winner, 64),
      tiebreak: raw.tiebreak === undefined ? null : Boolean(raw.tiebreak),
      feedback: str(raw.feedback, 800),
    },
  };
}

if (typeof module !== 'undefined') module.exports = { normalizeEvent };
if (typeof window !== 'undefined') window.normalizeEvent = normalizeEvent;
