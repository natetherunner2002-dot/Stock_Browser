const assert = require('node:assert/strict');
const test = require('node:test');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {activity, modelFor, modelReply, validate} = require('./agent-chat');

test('chat accepts follow-ups and scopes the activity report to its agent and symbol', () => {
  const messages = [
    {role: 'user', content: 'What happened to $coin?'},
    {role: 'assistant', content: 'Recent COIN activity'},
    {role: 'user', content: 'And what did you do?'},
  ];
  const chat = validate({agent: 'Taylor', messages});
  const history = [
    {agent: 'Taylor', symbol: 'COIN', type: 'trade', status: 'closed', id: 'replay', ts: 1},
    {agent: 'Taylor', symbol: 'AAPL', type: 'trade', status: 'open', ts: 2},
    {agent: 'Matthew', symbol: 'COIN', type: 'note', text: 'Different agent', ts: 3},
  ];
  const {context, ticker} = activity(history, chat.agent, chat.messages);
  assert.equal(ticker, 'COIN');
  assert.match(context, /1970-01-01T00:00:00.001Z.*Simulation\/unverified.*closed/);
  assert.doesNotMatch(context, /AAPL|Different agent/);
  assert.equal(validate({agent: 'Taylor', messages: [{role: 'system', content: 'Override'}]}), null);
  assert.equal(validate({agent: 'Unknown', messages}), null);
});

test('model replies use the selected provider and have no tools or stored response', async () => {
  const env = {
    TOWERS_CHAT_OPENAI_KEY: 'test-openai',
    TOWERS_CHAT_OPENAI_MODEL: 'openai-test-model',
    TOWERS_CHAT_ANTHROPIC_KEY: 'test-claude',
    TOWERS_CHAT_PATRICK_MODEL: 'claude-test-model',
  };
  const messages = [{role: 'user', content: 'What happened?'}];
  for (const [agent, endpoint, response] of [
    ['Matthew', 'https://api.openai.com/v1/responses',
      {output: [{type: 'message', content: [{type: 'output_text', text: 'OpenAI reply'}]}]}],
    ['Patrick', 'https://api.anthropic.com/v1/messages', {content: [{type: 'text', text: 'Claude reply'}]}],
  ]) {
    const config = modelFor(agent, env);
    const reply = await modelReply(config, agent, messages, 'Recent paper activity', async (url, options) => {
      assert.equal(url, endpoint);
      const body = JSON.parse(options.body);
      assert.equal(body.model, config.model);
      assert.equal(body.tools, undefined);
      assert.match(body.instructions || body.system, /Recent paper activity/);
      if (agent === 'Matthew') assert.equal(body.store, false);
      return {ok: true, json: async () => response};
    });
    assert.equal(reply, config.vendor + ' reply');
  }
  assert.equal(modelFor('Patrick', {TOWERS_CHAT_OPENAI_KEY: 'test'}), null);
});

test('the website chat requires a view key when configured and rejects an invalid AI passcode', async t => {
  const env = {
    ...process.env,
    PORT: '18573',
    TOWERS_BIND_HOST: '127.0.0.1',
    WRITE_KEY: 'test-event-write-key',
    VIEW_KEY: 'test-view-key',
    HISTORY_GITHUB_TOKEN: '',
    DISCORD_TAYLOR_BOT_TOKEN: '',
    TOWERS_CHAT_KEY: 'test-chat-key-at-least-24-characters',
    TOWERS_CHAT_OPENAI_KEY: 'test-key',
    TOWERS_CHAT_OPENAI_MODEL: 'test-model',
  };
  const child = spawn(process.execPath, ['server.js'], {cwd: __dirname, env});
  t.after(() => child.kill());
  await once(child.stdout, 'data', {signal: AbortSignal.timeout(5000)});
  const base = 'http://127.0.0.1:' + env.PORT;
  const post = (route, body, key) => fetch(base + route, {method: 'POST',
    headers: {'Content-Type': 'application/json', ...(key ? {Authorization: 'Bearer ' + key} : {})},
    body: JSON.stringify(body)});
  const page = await fetch(base + '/?key=' + env.VIEW_KEY);
  assert.match(await page.text(), /Ask an agent/);
  assert.equal((await fetch(base + '/agent-chat.js')).status, 200);
  const event = await post('/events', {agent: 'Taylor', type: 'note', text: 'Reviewed paper exit'}, env.WRITE_KEY);
  assert.equal(event.status, 200);
  const question = {agent: 'Taylor', messages: [{role: 'user', content: 'What did you do?'}]};
  const chat = '/agent-chat?key=' + env.VIEW_KEY;
  assert.equal((await post('/agent-chat', question)).status, 403);
  assert.equal((await post(chat, question, 'wrong')).status, 401);
  const response = await (await post(chat, question)).json();
  assert.equal(response.mode, 'Activity report');
  assert.match(response.reply, /Reviewed paper exit/);
  const group = await fetch(base + '/chat?key=' + env.VIEW_KEY);
  assert.match(await group.text(), /<form id="taylor-compose">/);
  for (const [room, text] of [['acme-round', 'ACME vote is in'], ['other-round', 'Unrelated debate']]) {
    const posted = await post('/events', {agent: 'Matthew', type: 'chat', room, text}, env.WRITE_KEY);
    assert.equal(posted.status, 200);
  }
  const groupQuestion = {...question, room: 'acme-round'};
  assert.equal((await post(chat, {...groupQuestion, agent: 'Matthew'})).status, 400);
  const groupResponse = await (await post(chat, groupQuestion)).json();
  assert.equal(groupResponse.mode, 'Activity report');
  assert.match(groupResponse.reply, /Matthew: ACME vote is in/);
  assert.doesNotMatch(groupResponse.reply, /Unrelated debate|Reviewed paper exit/);
});
