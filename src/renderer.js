// Draws one tower per agent. Each trade is a light that starts white ("open")
// and turns green ("win") or red ("loss") when it closes.
const MAX_LIGHTS = 400; // per tower; oldest are dropped
const agents = new Map(); // name -> { el, stack, statsEl, trades: Map(id -> {status, pnl, el}), wins, losses, pnl }
const towersEl = document.getElementById('towers');
const emptyEl = document.getElementById('empty');

function fmtMoney(v) {
  const s = Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (v < 0 ? '-$' : '$') + s;
}

function getAgent(name) {
  let a = agents.get(name);
  if (a) return a;
  emptyEl.style.display = 'none';
  const el = document.createElement('section');
  el.className = 'tower';
  el.innerHTML = `<div class="stack"></div>
    <div class="base"><div class="name"></div><div class="stats"></div></div>`;
  el.querySelector('.name').textContent = name;
  el.querySelector('.name').title = name;
  a = { el, stack: el.querySelector('.stack'), statsEl: el.querySelector('.stats'),
        trades: new Map(), wins: 0, losses: 0, pnl: 0 };
  agents.set(name, a);
  // keep towers in alphabetical order
  const names = [...agents.keys()].sort((x, y) => x.localeCompare(y));
  const next = agents.get(names[names.indexOf(name) + 1]);
  towersEl.insertBefore(el, next ? next.el : null);
  renderStats(a);
  return a;
}

function renderStats(a) {
  const open = [...a.trades.values()].filter((t) => t.status === 'open').length;
  const closed = a.wins + a.losses;
  const rate = closed ? Math.round((a.wins / closed) * 100) + '%' : '–';
  a.statsEl.innerHTML = '';
  const add = (label, value, cls) => {
    const d = document.createElement('div');
    d.textContent = `${label} ${value}`;
    if (cls) d.className = cls;
    a.statsEl.appendChild(d);
  };
  add('Win', a.wins); add('Loss', a.losses);
  add('Open', open); add('Rate', rate);
  add('P&L', fmtMoney(a.pnl), 'pnl ' + (a.pnl > 0 ? 'pos' : a.pnl < 0 ? 'neg' : ''));
}

function tooltip(id, t) {
  const parts = [`Trade ${id}`];
  if (t.side || t.symbol) parts.push([t.side, t.symbol].filter(Boolean).join(' '));
  parts.push(t.status === 'open' ? 'attempting' : t.status === 'win' ? 'made money' : 'lost money');
  if (t.pnl !== null && t.pnl !== undefined) parts.push(fmtMoney(t.pnl));
  return parts.join(' · ');
}

function applyEvent(ev) {
  if (ev.type && ev.type !== 'trade') return; // research/prediction events are shown in the web view
  const a = getAgent(ev.agent);
  let t = a.trades.get(ev.id);
  if (ev.status === 'canceled') {
    // order never went through: remove its light and undo any result it had
    if (t) {
      if (t.status === 'win') a.wins--;
      if (t.status === 'loss') a.losses--;
      if (t.pnl !== null) a.pnl -= t.pnl;
      t.el.remove();
      a.trades.delete(ev.id);
      renderStats(a);
    }
    return;
  }
  if (!t) {
    const el = document.createElement('i');
    el.className = 'light new';
    el.addEventListener('animationend', () => el.classList.remove('new'), { once: true });
    // wrap-reverse + append = the tower builds upward; newest light is on top
    a.stack.append(el);
    t = { status: null, pnl: null, el, symbol: ev.symbol, side: ev.side };
    a.trades.set(ev.id, t);
    // when the tower is full, the oldest lights make room so the newest always show
    while (a.trades.size > 1 && (a.trades.size > MAX_LIGHTS || a.stack.lastElementChild.offsetTop < 4)) {
      const [oldId, old] = a.trades.entries().next().value;
      old.el.remove();
      a.trades.delete(oldId);
    }
  }
  // undo the trade's previous result before applying the new one (handles corrections)
  if (t.status === 'win') a.wins--;
  if (t.status === 'loss') a.losses--;
  if (t.pnl !== null) a.pnl -= t.pnl;

  t.status = ev.status;
  t.pnl = ev.status === 'open' ? null : ev.pnl;
  t.symbol = ev.symbol || t.symbol;
  t.side = ev.side || t.side;
  if (t.status === 'win') a.wins++;
  if (t.status === 'loss') a.losses++;
  if (t.pnl !== null) a.pnl += t.pnl;

  t.el.classList.remove('open', 'win', 'loss');
  t.el.classList.add(t.status);
  t.el.title = tooltip(ev.id, t);
  renderStats(a);
}

function applyEvents(list) { for (const ev of list) applyEvent(ev); }

// ---- events from real agents (via the local HTTP listener) ----
if (window.towers) {
  window.towers.onTradeEvents(applyEvents);
  window.towers.onServerStatus((s) => {
    const el = document.getElementById('server');
    document.getElementById('endpoint').textContent = `http://127.0.0.1:${s.port}/events`;
    el.className = 'server ' + (s.ok ? 'ok' : 'bad');
    el.textContent = s.ok ? `Listening on 127.0.0.1:${s.port}` : `Listener off: ${s.error || 'starting'}`;
  });
}

// ---- demo mode: simulated agents trading ----
const DEMO_AGENTS = [
  { name: 'Agent Alpha', skill: 0.62 }, { name: 'Agent Beta', skill: 0.5 },
  { name: 'Agent Gamma', skill: 0.4 }, { name: 'Agent Delta', skill: 0.55 },
  { name: 'Agent Epsilon', skill: 0.47 },
];
const SYMBOLS = ['AAPL', 'MSFT', 'NVDA', 'TSLA', 'AMZN', 'SPY', 'QQQ', 'META'];
let demoTimer = null;
let demoSeq = 0;

function demoTick() {
  const ag = DEMO_AGENTS[Math.floor(Math.random() * DEMO_AGENTS.length)];
  const id = `demo-${++demoSeq}`;
  const base = { agent: ag.name, id, symbol: SYMBOLS[Math.floor(Math.random() * SYMBOLS.length)],
                 side: Math.random() < 0.5 ? 'BUY' : 'SELL' };
  applyEvent(normalizeEvent({ ...base, status: 'open' }).event);
  setTimeout(() => {
    if (!demoTimer) return;
    const won = Math.random() < ag.skill;
    const pnl = +((won ? 1 : -1) * (20 + Math.random() * 480)).toFixed(2);
    applyEvent(normalizeEvent({ ...base, status: 'closed', pnl }).event);
  }, 800 + Math.random() * 3500);
}

document.getElementById('demo').addEventListener('click', (e) => {
  if (demoTimer) {
    clearInterval(demoTimer); demoTimer = null;
    e.target.textContent = 'Start demo'; e.target.classList.remove('on');
  } else {
    demoTimer = setInterval(demoTick, 250);
    e.target.textContent = 'Stop demo'; e.target.classList.add('on');
  }
});

document.getElementById('clear').addEventListener('click', () => {
  for (const a of agents.values()) a.el.remove();
  agents.clear();
  emptyEl.style.display = '';
});
