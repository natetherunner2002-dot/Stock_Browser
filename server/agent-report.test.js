const test = require('node:test');
const assert = require('node:assert/strict');
const { buildReport, reportReader } = require('./agent-report');

const grade = (o) => ({ calls: 10, days: 5, horizon: 5, right_pct: 60, edge_pct: 0.1, weight: 1, ready: false, ...o });
const spend = (agent, date, cost_usd, round = false) => ({ agent, at: `${date}T15:00:00Z`, cost_usd, round });

test('large and small companies stay apart, and both large-company tracks count as one', () => {
  const r = buildReport({ updated: '2026-12-21', tracks: { 'Quinn:earnings': grade({}), 'Quinn:report': grade({ calls: 30, right_pct: 40, days: 7 }) } },
    [{ track: 'Quinn:small', horizon: 20 }, { track: 'Quinn:small', horizon: 20 }, { track: 'Quinn:report', horizon: 5 }], []);
  const [large, small] = r.agents.Quinn.tracks;
  assert.deepEqual([large.label, large.calls, large.right, large.days, large.waiting, large.needDays], ['Large companies', 40, 45, 7, 1, 20]);
  assert.deepEqual([small.label, small.calls, small.waiting, small.needDays], ['Small companies', 0, 2, 60]);
});

test('no verdict before the call book says a track is ready', () => {
  const verdict = (o) => buildReport({ tracks: { 'Patrick:council': grade(o) } }, [], []).agents.Patrick.tracks[0].verdict;
  assert.equal(verdict({ calls: 99, right_pct: 90 }), null);
  assert.equal(verdict({ ready: true, weight: 1.25 }), 'good');
  assert.equal(verdict({ ready: true, weight: 0.5 }), 'bad');
  assert.equal(verdict({ ready: true, weight: 1 }), 'unclear');
});

test('costs cover the last five days the agents ran, so an outage does not look like savings', () => {
  const days = ['2026-12-09', '2026-12-10', '2026-12-11', '2026-12-12', '2026-12-14', '2026-12-15', '2026-12-16'];
  const rows = [...days.map((d) => spend('Patrick', d, 0.5, true)), spend('Chase', '2026-12-14', 0.3), spend('Quinn', '2026-12-21', 0.4), spend('QuinnSmall', '2026-12-21', 0.2)];
  const { agents } = buildReport({}, [], rows);
  assert.deepEqual(agents.Patrick.cost, { usd: 3, days: 5 });
  assert.deepEqual(agents.Quinn.cost, { usd: 0.6, days: 0 });
  assert.deepEqual(agents.Chase.cost, { usd: 0.3, days: 3 });
});

test('a missing spend log is fine, any other read failure is not reported as free', async () => {
  const files = { 'weights.json': '{"tracks":{}}', 'open.jsonl': '', 'grok_spend.jsonl': '{"at":"2026-12-21T15:00:00Z","cost_usd":0.09}\n' };
  const read = async (_, f) => { if (f in files) return files[f]; throw new Error('HTTP 404'); };
  assert.deepEqual((await reportReader(read)()).agents.Cameron.cost, { usd: 0.09, days: 1 });
  await assert.rejects(reportReader(async (b, f) => { if (f in files) return files[f]; throw new Error('HTTP 500'); })());
});
