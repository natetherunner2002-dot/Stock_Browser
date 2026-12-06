// Read-only Alpaca Paper snapshot. Never send account IDs or raw broker responses to the viewer.
const PAPER = 'https://paper-api.alpaca.markets/v2';
const digits = /^-?\d+(?:\.\d+)?$/;
const amount = value => digits.test(String(value)) && Number.isFinite(Number(value)) ? Number(value) : null;
const label = value => typeof value === 'string' ? value.slice(0, 80) : '';

function accountReader({key, secret, read = fetch, now = Date.now}) {
  let cached, pending;
  async function get(path) {
    const response = await read(PAPER + path, {
      headers: {'APCA-API-KEY-ID': key, 'APCA-API-SECRET-KEY': secret, Accept: 'application/json'},
      signal: AbortSignal.timeout(8000),
      redirect: 'error',
    });
    if (!response.ok) throw new Error('Alpaca Paper request failed');
    return response.json();
  }
  return async function snapshot() {
    if (cached && now() - cached.time < 15000) return cached.value;
    if (!pending) {
      pending = Promise.all([get('/account'), get('/positions'), get('/orders?status=all&limit=30&direction=desc'),
                             get('/account/portfolio/history?period=1M&timeframe=1D').catch(() => null)])
        .then(([a, positions, orders, history]) => {
          const time = now();
          const value = {
            asOf: new Date(time).toISOString(),
            account: {cash: amount(a.cash), equity: amount(a.equity), buyingPower: amount(a.buying_power)},
            equityHistory: Array.isArray(history?.equity) ? history.equity.slice(-35).map(amount).filter(n => n !== null) : [],
            positions: positions.slice(0, 100).map(p => ({
              symbol: label(p.symbol), qty: amount(p.qty), average: amount(p.avg_entry_price),
              marketValue: amount(p.market_value), unrealized: amount(p.unrealized_pl),
            })),
            orders: orders.map(o => ({
              symbol: label(o.symbol), side: label(o.side), type: label(o.type), status: label(o.status),
              qty: amount(o.qty), filled: amount(o.filled_qty), average: amount(o.filled_avg_price),
              time: label(o.submitted_at), taylor: /^taylor-/.test(o.client_order_id || ''),
            })),
          };
          cached = {time, value};
          return value;
        }).finally(() => { pending = null; });
    }
    return pending;
  };
}

module.exports = {accountReader};
