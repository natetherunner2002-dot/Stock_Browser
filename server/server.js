// Agent Towers live server.
// Agents POST trades to /events (with the write key); anyone with the link opens / to watch live.
// No dependencies: Node 18+ only.
const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { normalizeEvent } = require('./events');

const PORT = Number(process.env.PORT) || 8080;
const WRITE_KEY = process.env.WRITE_KEY || '';
const VIEW_KEY = process.env.VIEW_KEY || ''; // optional: if set, viewers need ?key=VIEW_KEY in the link
const MAX_PER_AGENT = 400;
const MAX_AGENTS = 100;
const MAX_VIEWERS = 200;

if (WRITE_KEY.length < 16) {
  console.error('Set WRITE_KEY to a secret of at least 16 characters (agents send it to post trades).');
  process.exit(1);
}

const page = fs.readFileSync(path.join(__dirname, 'public', 'index.html'), 'utf8')
  .replace('<!--LIVE-->', '<script>window.TOWERS_LIVE=true</script>');

// Latest state of each trade, so a viewer who joins late sees the current towers.
const agents = new Map(); // agent -> Map(id -> event)
const viewers = new Set();

function safeEqual(a, b) {
  const x = Buffer.from(String(a)), y = Buffer.from(String(b));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

function remember(ev) {
  let trades = agents.get(ev.agent);
  if (!trades) {
    if (agents.size >= MAX_AGENTS) return false;
    trades = new Map();
    agents.set(ev.agent, trades);
  }
  if (ev.status === 'canceled') trades.delete(ev.id);
  else {
    // merge with the earlier update, so a closing event keeps the opening event's reasons
    const prev = trades.get(ev.id);
    const merged = prev ? { ...prev } : {};
    for (const [k, v] of Object.entries(ev)) if (v !== null && v !== undefined) merged[k] = v;
    if (ev.status === 'open') merged.pnl = null;
    trades.delete(ev.id); // re-insert so the newest update is last
    trades.set(ev.id, merged);
    while (trades.size > MAX_PER_AGENT) trades.delete(trades.keys().next().value);
  }
  return true;
}

function snapshot() {
  const out = [];
  for (const trades of agents.values()) for (const ev of trades.values()) out.push(ev);
  return out;
}

function broadcast(events) {
  const msg = `data: ${JSON.stringify(events)}\n\n`;
  for (const res of viewers) res.write(msg);
}

function json(res, code, obj) {
  res.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(obj));
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  const viewOk = !VIEW_KEY || safeEqual(url.searchParams.get('key') || '', VIEW_KEY);

  if (req.method === 'GET' && url.pathname === '/health') return json(res, 200, { ok: true, viewers: viewers.size, agents: agents.size });

  if (req.method === 'GET' && url.pathname === '/') {
    if (!viewOk) { res.writeHead(403, { 'Content-Type': 'text/plain' }); return res.end('This link needs the right ?key='); }
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store',
      'Content-Security-Policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; connect-src 'self'",
      'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer' });
    return res.end(page);
  }

  if (req.method === 'GET' && url.pathname === '/stream') {
    if (!viewOk) return json(res, 403, { error: 'wrong key' });
    if (viewers.size >= MAX_VIEWERS) return json(res, 503, { error: 'too many viewers' });
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', Connection: 'keep-alive', 'X-Accel-Buffering': 'no' });
    res.write(`event: snapshot\ndata: ${JSON.stringify(snapshot())}\n\n`);
    viewers.add(res);
    req.on('close', () => viewers.delete(res));
    return;
  }

  if (req.method === 'POST' && (url.pathname === '/events' || url.pathname === '/clear')) {
    const auth = req.headers.authorization || '';
    const key = auth.startsWith('Bearer ') ? auth.slice(7) : req.headers['x-towers-key'] || '';
    if (!safeEqual(key, WRITE_KEY)) return json(res, 401, { error: 'missing or wrong write key' });
    if (url.pathname === '/clear') {
      agents.clear();
      for (const v of viewers) v.write('event: clear\ndata: {}\n\n');
      return json(res, 200, { ok: true });
    }
    let body = '';
    req.on('data', (c) => { body += c; if (body.length > 2e6) req.destroy(); });
    req.on('end', () => {
      let items;
      try {
        const t = body.trim();
        if (t.startsWith('[')) items = JSON.parse(t);
        else if (t.includes('\n')) items = t.split('\n').filter(Boolean).map((l) => JSON.parse(l));
        else items = [JSON.parse(t)];
        if (!Array.isArray(items)) throw new Error('expected an object or array');
      } catch (e) {
        return json(res, 400, { error: 'invalid JSON: ' + e.message });
      }
      const accepted = [], errors = [];
      for (const raw of items.slice(0, 5000)) {
        const r = normalizeEvent(raw);
        if (r.error) errors.push(r.error);
        else if (remember(r.event)) accepted.push(r.event);
        else errors.push('too many agents');
      }
      if (accepted.length) broadcast(accepted);
      json(res, errors.length && !accepted.length ? 400 : 200, { accepted: accepted.length, errors: errors.slice(0, 20) });
    });
    return;
  }

  json(res, 404, { error: 'not found' });
});

// keep connections alive through proxies
setInterval(() => { for (const v of viewers) v.write(': ping\n\n'); }, 20000).unref();

server.listen(PORT, () => console.log(`Agent Towers server on port ${PORT}${VIEW_KEY ? ' (viewers need ?key=)' : ''}`));
