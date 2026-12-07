const assert = require('node:assert/strict');
const {test} = require('node:test');
const {question, answer} = require('./discord-chat');

const id = '1579627459433996412';
const base = {guildId: '1579621410727526535', channel: {name: 'taylor'}, author: {bot: false}};

test('a mention works without reading ordinary messages', () => {
  assert.deepEqual(question({...base, content: `<@${id}> what are you doing?`}, id, false),
    {agent: 'Taylor', text: 'what are you doing?'});
  assert.equal(question({...base, content: 'Taylor what are you doing?'}, id, false), null);
});

test('the optional plain name trigger stays in the project agent channels', () => {
  assert.equal(question({...base, content: 'Taylor, what are you doing?'}, id, true).agent, 'Taylor');
  assert.equal(question({...base, content: `<@${id}> status`, guildId: 'foreign'}, id, true), null);
  assert.equal(question({...base, content: `<@${id}> status`, channel: {name: 'general'}}, id, true), null);
  assert.equal(question({...base, content: `<@${id}> status`, author: {bot: true}}, id, true), null);
});

test('answers from the selected agent and label simulated trades', () => {
  const ts = Date.now();
  const msg = answer([
    {agent:'Taylor', type:'trade', id:'dry', symbol:'COIN', status:'win', ts},
    {agent:'Taylor', type:'note', symbol:'RBRK', text:'Other ticker', ts},
    {agent:'Matthew', type:'note', symbol:'COIN', text:'Other agent', ts}
  ], 'Taylor', 'Did COIN fill?');
  assert.match(msg, /Simulation\/unverified broker activity/);
  assert.doesNotMatch(msg, /Other ticker|Other agent/);
});
