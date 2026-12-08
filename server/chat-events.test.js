const assert = require('node:assert/strict');
const {test} = require('node:test');
const {normalizeEvent} = require('./events');

test('a group-chat message keeps its room, addressees and kind', () => {
  const {event} = normalizeEvent({type: 'chat', agent: 'Matthew', room: 'r1', title: 'Pre-market round: MS',
    symbol: 'MS', kind: 'debate', text: 'That point is priced in.', to: ['Patrick']});
  assert.equal(event.type, 'chat');
  assert.equal(event.room, 'r1');
  assert.deepEqual(event.to, ['Patrick']);
  assert.equal(event.kind, 'debate');
  assert.equal(event.title, 'Pre-market round: MS');
});

test('a chat message needs text and falls back to one team room', () => {
  assert.match(normalizeEvent({type: 'chat', agent: 'Taylor'}).error, /text/);
  assert.equal(normalizeEvent({type: 'chat', agent: 'Taylor', text: 'hi'}).event.room, 'team');
});
