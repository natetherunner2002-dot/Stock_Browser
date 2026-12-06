const assert = require('node:assert/strict');
const {test} = require('node:test');
const {operatorClient} = require('./operator');

function fakeGitHub(verified, auto) {
  const calls = [];
  const variables = {TAYLOR_PAPER_VERIFIED: String(verified)};
  if (auto !== undefined) variables.TAYLOR_PAPER_AUTO = String(auto);
  const send = async (url, opts) => {
    const path = new URL(url).pathname;
    const name = path.split('/').at(-1);
    const body = opts.body ? JSON.parse(opts.body) : undefined;
    calls.push({path, method: opts.method, body});
    if (opts.method === 'GET') {
      return name in variables ? Response.json({name, value: variables[name]}) : new Response(null, {status: 404});
    }
    if (body?.name) {
      variables[body.name] = body.value;
      return new Response(null, {status: opts.method === 'POST' ? 201 : 204});
    }
    return Response.json({workflow_run_id: 42});
  };
  return {calls, api: operatorClient('fixture-token', send)};
}

test('verification gate blocks paid dispatch and enabling tomorrow’s schedule', async () => {
  const {api,calls} = fakeGitHub(false, false);
  await assert.rejects(api.runPaperTest(), {status: 409});
  await assert.rejects(api.setSchedule(true), {status: 409});
  assert.ok(calls.every(c => c.method === 'GET'));
});

test('manual paper tests can run while the morning schedule is off', async () => {
  const {api,calls} = fakeGitHub(true, false);
  const result = await api.runPaperTest();
  assert.equal(result.url, 'https://github.com/natetherunner2002-dot/Stock_Browser/actions/runs/42');
  assert.deepEqual(calls.find(c => c.method === 'POST'), {
    path:'/repos/natetherunner2002-dot/Stock_Browser/actions/workflows/dashboard-paper-test.yml/dispatches',
    method:'POST',body:{ref:'main',return_run_details:true},
  });
  await assert.rejects(api.runPaperTest(), {status: 429});
});

test('the schedule switch mutates only the paper schedule variable', async () => {
  const {api,calls} = fakeGitHub(true);
  assert.equal((await api.setSchedule(true)).paperScheduled, true);
  assert.equal((await api.setSchedule(false)).paperScheduled, false);
  assert.deepEqual(calls.filter(c => c.method !== 'GET').map(c => c.body), [
    {name:'TAYLOR_PAPER_AUTO',value:'true'}, {name:'TAYLOR_PAPER_AUTO',value:'false'},
  ]);
});
