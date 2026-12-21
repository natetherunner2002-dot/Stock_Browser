const test = require('node:test');
const assert = require('node:assert/strict');
const { teamStatus, isTradingDay } = require('../src/status');
const at = (s) => Date.parse(s);
const level = (seen, now) => teamStatus(at(seen), at(now)).level;

test('the Dec 17 outage turns red once the morning round is missed, and clears when agents post again', () => {
  const seen = '2026-12-16T17:49:00-05:00';
  assert.equal(level(seen, '2026-12-17T10:29:00-05:00'), 'ok');
  assert.equal(level(seen, '2026-12-17T10:31:00-05:00'), 'down');
  assert.equal(level(seen, '2026-12-20T12:00:00-05:00'), 'down');
  assert.equal(level('2026-12-21T17:00:00-05:00', '2026-12-21T17:01:00-05:00'), 'ok');
});

test('nights, weekends and market holidays are not outages', () => {
  assert.equal(level('2026-12-18T17:00:00-05:00', '2026-12-21T09:00:00-05:00'), 'ok'); // Fri evening to Mon morning
  assert.equal(level('2026-12-24T14:00:00-05:00', '2026-12-28T10:00:00-05:00'), 'ok'); // Christmas on a Friday
  assert.equal(level('2026-12-24T14:00:00-05:00', '2026-12-28T10:31:00-05:00'), 'down');
});

test('missing only the after-close results is a softer warning', () => {
  assert.equal(level('2026-12-16T09:00:00-05:00', '2026-12-16T18:29:00-05:00'), 'ok');
  assert.equal(level('2026-12-16T09:00:00-05:00', '2026-12-16T18:31:00-05:00'), 'late');
});

test('check-in times follow New York clocks in summer too', () => {
  assert.equal(level('2027-07-06T17:00:00-04:00', '2027-07-07T10:29:00-04:00'), 'ok');
  assert.equal(level('2027-07-06T17:00:00-04:00', '2027-07-07T10:31:00-04:00'), 'down');
});

test('knows the NYSE holidays', () => {
  const closed = ['2026-04-03', '2026-05-25', '2026-06-19', '2026-07-03', '2026-09-07', '2026-11-26', '2026-12-25',
    '2027-01-01', '2027-01-18', '2027-02-15', '2027-03-26', '2027-05-31', '2027-06-18', '2027-07-05', '2027-09-06', '2027-11-25', '2027-12-24'];
  const isOpen = (d) => isTradingDay(new Date(d + 'T00:00:00Z'));
  assert.deepEqual(closed.filter(isOpen), []);
  const all = [];
  for (let t = at('2027-01-01T00:00:00Z'); t < at('2028-01-01T00:00:00Z'); t += 86400000) if (isTradingDay(new Date(t))) all.push(t);
  assert.equal(all.length, 251);
  assert.ok(isOpen('2027-12-31')); // New Year's Day 2028 is a Saturday and is not moved to Friday
});

test('no history yet means no verdict', () => assert.equal(teamStatus(null).level, 'unknown'));
