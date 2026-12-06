const assert = require('node:assert/strict');
const {test} = require('node:test');
const {accountReader} = require('./paper-account');

test('reads only paper endpoints and strips broker account identifiers', async () => {
  const paths = [];
  const snapshot = accountReader({
    key: 'test-key', secret: 'test-secret',
    read: async url => {
      paths.push(url);
      let data = [];
      if (url.endsWith('/account')) data = {id: 'hidden-id', cash: '100', equity: '150', buying_power: '200'};
      if (url.includes('/orders?')) data = [{client_order_id: 'taylor-mock-buy', id: 'broker-id',
        symbol: 'ABC', status: 'filled', qty: '0.5', filled_qty: '0.5', filled_avg_price: '12.34'}];
      if (url.includes('/history?')) data = url.includes('5Min') ? {equity: [140, null, 145, 150]} : {equity: [100, 130, 150]};
      return {ok: true, json: async () => data};
    },
  });
  const [a,b] = await Promise.all([snapshot(), snapshot()]);
  assert.equal(a,b);
  assert.equal(paths.length,5);
  assert.ok(paths.every(url => url.startsWith('https://paper-api.alpaca.markets/v2/')));
  assert.deepEqual(a.account,{cash:100,equity:150,buyingPower:200});
  assert.deepEqual(a.equityHistory,[100,130,150]);
  assert.deepEqual(a.equityToday,[140,145,150]);
  assert.equal(a.orders[0].taylor,true);
  assert.equal(a.orders[0].filled,0.5);
  assert.doesNotMatch(JSON.stringify(a),/hidden-id|broker-id|test-secret/);
});
