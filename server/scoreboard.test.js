const test = require('node:test');
const assert = require('node:assert/strict');
const { publicScore, scoreReader } = require('./scoreboard');
const { historyKeeper } = require('./history');

const file = {
  generated_at: '2026-12-21T16:50:21-05:00', baseline_equity: 99995.14, budget_usd: 1500, account_equity: 100008.89,
  today_priced_at: 'close',
  days: [{ date: '2026-12-09', equity: 99995.14, book_pnl_usd: 0, book_pct: 0, spy_close: 724.75, spy_pct: 0 },
         { date: '2026-12-21', equity: 100008.89, book_pnl_usd: 13.75, book_pct: 0.916, spy_close: 731.48, spy_pct: 1.257 }],
  positions: [{ symbol: 'LH', qty: '0.1811', value: 68.9 }, { symbol: 'SPY', qty: '1.979', value: 1448.4 }],
  fills_since_baseline: [{ symbol: 'LH', id: 'taylor-secret-buy' }],
};

test('passes on the comparison but no balances, positions or order ids', () => {
  const score = publicScore(file);
  assert.deepEqual(score.days[1], { date: '2026-12-21', profit: 13.75, agents: 0.916, spy: 1.257 });
  assert.equal(score.final, true);
  assert.ok(Math.abs(score.indexShare - 0.957) < 0.001);
  assert.doesNotMatch(JSON.stringify(score), /100008|99995|LH|taylor|qty|positions/);
  assert.equal(publicScore({}), null);
});

test('keeps the last good score when a read fails, and does not re-read every time', async () => {
  let now = 0, reads = 0, fail = false;
  const read = scoreReader(async () => { reads++; if (fail) throw new Error('HTTP 500'); return JSON.stringify(file); }, () => now);
  assert.equal((await read()).budget, 1500);
  await read();
  assert.equal(reads, 1);
  fail = true; now = 6 * 60000;
  assert.equal((await read()).budget, 1500);
  assert.equal(reads, 2);
});

test('a held position keeps its first and newest post only', () => {
  const history = [], keeper = historyKeeper(history);
  const post = (ts, extra) => { const ev = { type: 'trade', agent: 'Taylor', id: 'A', status: 'open', reason: 'held', ts, ...extra }; const dropped = keeper.dropRepeat(ev); history.push(ev); return dropped; };
  assert.deepEqual([post(1), post(2), post(3), post(4)], [false, false, true, true]);
  assert.deepEqual(history.map((e) => e.ts), [1, 4]);
  post(5, { status: 'win', pnl: 2 });
  assert.deepEqual(history.map((e) => e.ts), [1, 4, 5]);
});
