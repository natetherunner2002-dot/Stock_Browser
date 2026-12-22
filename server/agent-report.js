// What each agent's graded calls and spending add up to, for the "Which agents are worth keeping" card.
// Grades come from the call book (branch signal-book); costs come from every agent's spend log.
const NEED_CALLS = 100;
const needDays = (horizon) => (horizon > 10 ? 3 * horizon : 20); // same bar as predictors/callbook.py
const RUN_DAYS = 5; // a week of trading days
const LABELS = { council: 'Votes on trades', sheet: 'Stock ratings', headlines: 'Headline calls',
  earnings: 'Large companies', report: 'Large companies', small: 'Small companies' };
const SPENDER = { QuinnSmall: 'Quinn' };

const lines = (text) => text.split('\n').filter((l) => l.trim()).map((l) => JSON.parse(l));
const day = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' });

// { agent: { usd, days } }: spending since the first of the last RUN_DAYS weekdays on which the daily rounds spent
// money, and how many of those days the agent has existed for. Days without rounds don't count, so an outage or a
// weekend doesn't look like savings.
function costs(rows) {
  const spent = rows.map((r) => ({ agent: SPENDER[r.agent] || r.agent, usd: Number(r.cost_usd) || 0, day: day.format(Date.parse(r.at)), round: r.round }));
  const weekday = (d) => ![0, 6].includes(new Date(d + 'T12:00:00Z').getUTCDay());
  const runDays = [...new Set(spent.filter((r) => r.round && weekday(r.day)).map((r) => r.day))].sort().slice(-RUN_DAYS);
  const first = {}, out = {};
  for (const r of spent) if (!first[r.agent] || r.day < first[r.agent]) first[r.agent] = r.day;
  for (const agent of Object.keys(first)) {
    const usd = spent.filter((r) => r.agent === agent && r.day >= (runDays[0] || '')).reduce((sum, r) => sum + r.usd, 0);
    out[agent] = { usd: Math.round(usd * 100) / 100, days: runDays.filter((d) => d >= first[agent]).length };
  }
  return out;
}

function buildReport(weights, open, spend) {
  const found = new Map(); // agent -> label -> track
  const track = (id, horizon) => {
    const [agent, kind] = id.split(':');
    if (!LABELS[kind]) return null;
    if (!found.has(agent)) found.set(agent, new Map());
    const mine = found.get(agent);
    if (!mine.has(LABELS[kind])) mine.set(LABELS[kind], { label: LABELS[kind], calls: 0, days: 0, right: 0, edge: 0, waiting: 0,
      needCalls: NEED_CALLS, needDays: needDays(horizon), verdict: null });
    return mine.get(LABELS[kind]);
  };
  for (const [id, g] of Object.entries(weights.tracks || {})) {
    const t = g.calls ? track(id, g.horizon) : null;
    if (!t) continue;
    const all = t.calls + g.calls;
    t.right = (t.right * t.calls + g.right_pct * g.calls) / all;
    t.edge = (t.edge * t.calls + g.edge_pct * g.calls) / all;
    t.calls = all;
    t.days = Math.max(t.days, g.days);
    if (g.ready) t.verdict = g.weight > 1 ? 'good' : g.weight < 1 ? 'bad' : 'unclear';
  }
  for (const c of open) { const t = track(c.track, c.horizon); if (t) t.waiting++; }
  const cost = costs(spend), agents = {};
  for (const name of new Set([...found.keys(), ...Object.keys(cost)])) {
    agents[name] = { cost: cost[name] || null, tracks: [...(found.get(name)?.values() || [])] };
  }
  return { updated: weights.updated || null, runDays: RUN_DAYS, agents };
}

// read(branch, file) => Promise<string>. The Cameron logs name no agent, so the file says whose they are.
const LOGS = [['daily-rounds', 'claude_spend.jsonl'], ['daily-rounds', 'intraday_claude_spend.jsonl'],
  ['daily-rounds', 'grok_spend.jsonl', 'Cameron'], ['daily-rounds', 'intraday_grok_spend.jsonl', 'Cameron'],
  ['daily-rounds', 'matthew_openai_spend.jsonl', 'Matthew'], ['signal-book', 'spend.jsonl'],
  ['chase-watch', 'chase_x_spend.jsonl', 'Chase']];

function reportReader(read, now = Date.now) {
  const optional = (...file) => read(...file).catch((e) => { if (e.message === 'HTTP 404') return ''; throw e; });
  return async function load() {
    const month = (back) => { const d = new Date(now()); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() - back); return d.toISOString().slice(0, 7); };
    const logs = [...LOGS, ...[1, 0].map((back) => ['live-reps', `spend-${month(back)}.jsonl`])];
    const [weights, open, ...spend] = await Promise.all([
      read('signal-book', 'weights.json'), read('signal-book', 'open.jsonl'), ...logs.map(([branch, file]) => optional(branch, file)),
    ]);
    return buildReport(JSON.parse(weights), lines(open),
      spend.flatMap((text, i) => lines(text).map((r) => ({ agent: logs[i][2], round: logs[i][0] === 'daily-rounds', ...r }))).filter((r) => r.agent));
  };
}

module.exports = { buildReport, reportReader };
