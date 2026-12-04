// Sends simulated trades to the running app over HTTP, to test the real input path.
// Usage: node examples/send-demo-trades.js [count]
const URL_ = `http://127.0.0.1:${process.env.TOWERS_PORT || 7777}/events`;
const count = Number(process.argv[2]) || 50;
const agents = ['http-agent-A', 'http-agent-B', 'http-agent-C'];
const post = (ev) => fetch(URL_, { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(ev) }).then((r) => r.json());
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  for (let i = 0; i < count; i++) {
    const ev = { agent: agents[i % agents.length], id: `http-${Date.now()}-${i}`, symbol: 'SPY', side: 'BUY' };
    await post({ ...ev, status: 'open' });
    setTimeout(() => post({ ...ev, status: 'closed', pnl: +(Math.random() * 200 - 95).toFixed(2) }), 1500);
    await sleep(200);
  }
  await sleep(1800);
  console.log(`sent ${count} trades to ${URL_}`);
})().catch((e) => { console.error('Is the app running?', e.message); process.exit(1); });
