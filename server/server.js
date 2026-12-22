// Agent Towers live server.
// Agents POST trades to /events (with the write key); anyone with the link opens / to watch live.
// No dependencies: Node 18+ only.
const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { normalizeEvent } = require('./events');
const store = require('./store');
const { historyKeeper } = require('./history');
const { scoreReader, cached } = require('./scoreboard');
const { reportReader } = require('./agent-report');
const {loadBots, interaction} = require('./discord-reports');
// Discord signing public key; the bot token is never deployed with the server.
const discordBots = loadBots(process.env.DISCORD_REPORT_BOTS || JSON.stringify([{
  applicationId: '1579627459433996412',
  guildId: '1579621410727526535',
  publicKey: '8b6462698a51772f5c6ee1dbec7955c8b45a95a09e075062cc8e0bc47067d024',
}]));
const {operatorClient} = require('./operator');
const {roles, validate, activity, roundActivity, modelFor, modelReply} = require('./agent-chat');

const PORT = Number(process.env.PORT) || 8080;
const WRITE_KEY = process.env.WRITE_KEY || '';
const VIEW_KEY = process.env.VIEW_KEY || ''; // optional: if set, viewers need ?key=VIEW_KEY in the link
const PAPER_VIEW_KEY = process.env.PAPER_VIEW_KEY || '';
const OPERATOR_KEY = process.env.TOWERS_OPERATOR_KEY || '';
const CHAT_KEY = process.env.TOWERS_CHAT_KEY || OPERATOR_KEY;
const chatModels = new Map([...roles.keys()].map(name => [name, modelFor(name, process.env)]));
const chatConfigured = CHAT_KEY.length >= 24 && ![WRITE_KEY, VIEW_KEY, PAPER_VIEW_KEY].includes(CHAT_KEY) &&
  [...chatModels.values()].some(Boolean);
const paidChats = [];
const operator = OPERATOR_KEY.length >= 24 && ![WRITE_KEY, VIEW_KEY, PAPER_VIEW_KEY].includes(OPERATOR_KEY) &&
  process.env.TOWERS_GITHUB_TOKEN ? operatorClient(process.env.TOWERS_GITHUB_TOKEN) : null;
const paperEnabled = PAPER_VIEW_KEY.length >= 24 && PAPER_VIEW_KEY !== VIEW_KEY && PAPER_VIEW_KEY !== WRITE_KEY;
let paperSnapshot = null;
const MAX_PER_AGENT = 800; // events kept per agent
const MAX_AGENTS = 100;
const MAX_VIEWERS = 200;

if (WRITE_KEY.length < 16) {
  console.error('Set WRITE_KEY to a secret of at least 16 characters (agents send it to post trades).');
  process.exit(1);
}

const page = fs.readFileSync(path.join(__dirname, 'public', 'index.html'), 'utf8')
  .replace('<!--LIVE-->', `<script>window.TOWERS_LIVE=true;window.TOWERS_PAPER=${paperEnabled};window.TOWERS_OPERATOR=${Boolean(operator)};window.TOWERS_CHAT=${JSON.stringify({
    agents: [...roles.keys()], models: chatConfigured ? [...chatModels].filter(([, config]) => config).map(([name]) => name) : [],
  })}</script><script src="/agent-chat.js" defer></script>`);

// Everything agents have posted, oldest first, so a viewer who joins late (or after a restart)
// sees the towers and every agent's log.
const history = []; // events
const agentCounts = new Map(); // agent -> number of events kept
const repeats = historyKeeper(history);
const readScore = store.enabled ? scoreReader(() => store.readFile('daily-rounds', 'scoreboard/latest.json')) : null;
const readReport = store.enabled ? cached('Agent report', reportReader(store.readFile), 15) : null;
const viewers = new Set();
let dirty = false;

function safeEqual(a, b) {
  const x = Buffer.from(String(a)), y = Buffer.from(String(b));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

// Group-chat messages are counted apart from each agent's own log, so a chatty round can't push
// research, predictions or trades out of the history.
const countKey = (ev) => (ev.type === 'chat' ? 'chat:' : '') + ev.agent;
function remember(ev) {
  const key = countKey(ev);
  const n = agentCounts.get(key);
  if (n === undefined && agentCounts.size >= MAX_AGENTS) return false;
  const replaced = repeats.dropRepeat(ev);
  history.push(ev);
  agentCounts.set(key, (n || 0) + (replaced ? 0 : 1));
  // drop the oldest event of any agent over its limit
  if (agentCounts.get(key) > MAX_PER_AGENT) {
    const i = history.findIndex((e) => countKey(e) === key);
    repeats.forget(history[i]);
    history.splice(i, 1);
    agentCounts.set(key, agentCounts.get(key) - 1);
  }
  dirty = true;
  return true;
}

function snapshot() {
  return history;
}

function broadcast(events) {
  const msg = `data: ${JSON.stringify(events)}\n\n`;
  for (const res of viewers) res.write(msg);
}

function json(res, code, obj) {
  res.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(obj));
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  if (req.method === 'POST' && url.pathname.startsWith('/discord/reports/')) {
    const bot = discordBots.get(url.pathname.split('/').at(-1));
    if (!bot) return json(res, 404, {});
    try {
      const [code, reply] = await interaction(req, bot, history);
      return json(res, code, reply);
    } catch {
      return json(res, 400, {});
    }
  }
  const viewOk = !VIEW_KEY || safeEqual(url.searchParams.get('key') || '', VIEW_KEY);

  if (req.method === 'POST' && url.pathname === '/agent-chat') {
    if (!viewOk) return json(res, 403, {error: 'This link needs the dashboard viewing key.'});
    if (!(req.headers['content-type'] || '').startsWith('application/json')) {
      return json(res, 415, {error: 'Expected JSON'});
    }
    let chat;
    try {
      let body = '';
      for await (const chunk of req) {
        body += chunk;
        if (body.length > 48000) return json(res, 413, {error: 'Chat request too large'});
      }
      chat = validate(JSON.parse(body));
    } catch {
      return json(res, 400, {error: 'Invalid chat request'});
    }
    if (!chat) return json(res, 400, {error: 'Choose an agent and enter a message of up to 600 characters.'});
    const {agent, messages, room} = chat;
    const {context, ticker} = activity(history, agent, messages);
    const round = room ? roundActivity(history, room) : '';
    const evidence = round ? `Selected group chat round\n${round}\n\nTaylor activity\n${context}` : context;
    const model = chatModels.get(agent);
    if (chatConfigured && model && req.headers.authorization) {
      if (!safeEqual(req.headers.authorization, 'Bearer ' + CHAT_KEY)) {
        return json(res, 401, {error: 'Chat passcode was not accepted.'});
      }
      const now = Date.now();
      while (paidChats.length && now - paidChats[0] >= 3600000) paidChats.shift();
      if (paidChats.length >= 20) return json(res, 429, {error: 'AI chat reached its hourly limit. Clear the passcode to read activity reports.'});
      paidChats.push(now);
      try {
        return json(res, 200, {reply: await modelReply(model, agent, messages, evidence), mode: model.vendor});
      } catch {
        return json(res, 502, {error: 'The AI could not answer. Retry or clear the passcode to read the activity report.'});
      }
    }
    const heading = ticker ? `Recent ${ticker} activity` : 'Recent logged activity';
    const reply = round ? `Selected group chat round\n${round}` : `${heading}\n${context}`;
    return json(res, 200, {reply, mode: 'Activity report'});
  }

  if (req.method === 'GET' && url.pathname === '/health') return json(res, 200, { ok: true, viewers: viewers.size, agents: [...agentCounts.keys()].filter((k) => !k.startsWith('chat:')).length, events: history.length, history: store.describe() });

  if (url.pathname === '/operator' && ['GET', 'POST'].includes(req.method)) {
    if (!operator) return json(res, 404, {error: 'Operator controls are unavailable'});
    if (!safeEqual(req.headers.authorization || '', 'Bearer ' + OPERATOR_KEY)) {
      return json(res, 401, {error: 'Operator key required'});
    }
    try {
      if (req.method === 'GET') return json(res, 200, await operator.status());
      if (!(req.headers['content-type'] || '').startsWith('application/json')) {
        return json(res, 415, {error: 'Expected JSON'});
      }
      let body = '';
      for await (const chunk of req) {
        body += chunk;
        if (body.length > 1024) return json(res, 413, {error: 'Request too large'});
      }
      const data = JSON.parse(body);
      if (data?.action === 'paper_test') return json(res, 202, await operator.runPaperTest());
      if (data?.action === 'paper_schedule') return json(res, 200, await operator.setSchedule(data.enabled));
      return json(res, 400, {error: 'Unknown operator action'});
    } catch (error) {
      if (error instanceof SyntaxError) return json(res, 400, {error: 'Invalid JSON'});
      return json(res, error.status || 502, {error: error.status ? error.message : 'Operator service unavailable'});
    }
  }

  if (req.method === 'GET' && url.pathname === '/paper-account') {
    if (!paperEnabled) return json(res, 404, {error: 'Paper panel is unavailable'});
    if (!safeEqual(req.headers.authorization || '', 'Bearer ' + PAPER_VIEW_KEY)) {
      return json(res, 401, {error: 'Paper viewing key required'});
    }
    if (!paperSnapshot) return json(res, 503, {error: 'Waiting for a paper account snapshot'});
    return json(res, 200, paperSnapshot);
  }

  if (req.method === 'POST' && url.pathname === '/paper-account') {
    if (!paperEnabled) return json(res, 404, {error: 'Paper panel is unavailable'});
    if (!safeEqual(req.headers.authorization || '', 'Bearer ' + WRITE_KEY)) {
      return json(res, 401, {error: 'Write key required'});
    }
    let body = '';
    try {
      for await (const chunk of req) {
        body += chunk;
        if (body.length > 65536) return json(res, 413, {error: 'Snapshot too large'});
      }
      const value = JSON.parse(body);
      const time = Date.parse(value.asOf);
      if (!Number.isFinite(time) || time > Date.now() + 60000 ||
          !value.account || !Array.isArray(value.positions) || !Array.isArray(value.orders)) {
        return json(res, 400, {error: 'Invalid paper snapshot'});
      }
      if (!paperSnapshot || time >= Date.parse(paperSnapshot.asOf)) paperSnapshot = value;
      return json(res, 200, {ok: true});
    } catch {
      return json(res, 400, {error: 'Invalid paper snapshot'});
    }
  }

  if (req.method === 'GET' && url.pathname === '/scoreboard') {
    if (!viewOk) return json(res, 403, { error: 'wrong key' });
    const score = readScore && await readScore();
    return score ? json(res, 200, score) : json(res, 404, { error: 'No scoreboard yet' });
  }

  if (req.method === 'GET' && url.pathname === '/agent-report') {
    if (!viewOk) return json(res, 403, { error: 'wrong key' });
    const report = readReport && await readReport();
    return report ? json(res, 200, report) : json(res, 404, { error: 'No report yet' });
  }

  if (req.method === 'GET' && url.pathname === '/agent-chat.js') {
    res.writeHead(200, {'Content-Type': 'text/javascript; charset=utf-8', 'X-Content-Type-Options': 'nosniff'});
    return res.end(fs.readFileSync(path.join(__dirname, 'public', 'agent-chat.js')));
  }

  if (req.method === 'GET' && (url.pathname === '/' || url.pathname === '/chat')) {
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
      history.length = 0;
      repeats.clear();
      agentCounts.clear();
      dirty = true;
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

// Render's free plan puts the server to sleep after 15 minutes without a visit from outside, and GitHub
// often runs the keep-awake job only every 30-50 minutes. So the server also visits its own public address
// (Render sets RENDER_EXTERNAL_URL). The GitHub job still wakes it if it ever stops.
if (process.env.RENDER_EXTERNAL_URL) {
  setInterval(() => {
    fetch(process.env.RENDER_EXTERNAL_URL + '/health', { signal: AbortSignal.timeout(30000) })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); })
      .catch((e) => console.error('Keep-awake visit failed:', e.message));
  }, (Number(process.env.KEEP_AWAKE_MINUTES) || 10) * 60000).unref();
}

async function saveHistory() {
  if (!dirty || !store.enabled) return;
  dirty = false;
  try { await store.save(history); } catch (e) { dirty = true; console.error('History save failed:', e.message); }
}
setInterval(saveHistory, 60000).unref();
for (const sig of ['SIGTERM', 'SIGINT']) {
  process.on(sig, async () => { await saveHistory(); process.exit(0); });
}

(async () => {
  if (store.enabled) {
    try {
      for (const ev of await store.load()) remember(ev);
      dirty = false;
      console.log(`Loaded ${history.length} saved events from ${store.describe()}`);
    } catch (e) { console.error('Could not load saved history:', e.message); }
  }
  server.listen(PORT, process.env.TOWERS_BIND_HOST, () => console.log(`Agent Towers server on port ${PORT}${VIEW_KEY ? ' (viewers need ?key=)' : ''}; history saving: ${store.describe()}`));
  if (process.env.DISCORD_TAYLOR_BOT_TOKEN) {
    require('./discord-chat').startDiscordChat(process.env.DISCORD_TAYLOR_BOT_TOKEN, snapshot,
      process.env.DISCORD_CHAT_PLAIN_NAMES === 'true');
  }
})();
