const {accountReader} = require('./paper-account');

async function publish() {
  const {ALPACA_PAPER_KEY_ID: key, ALPACA_PAPER_SECRET_KEY: secret, TOWERS_KEY: writeKey} = process.env;
  if (!key || !secret || !writeKey) throw new Error('Missing paper account or Towers credentials');
  const snapshot = await accountReader({key, secret})();
  const response = await fetch('https://agent-towers.onrender.com/paper-account', {
    method: 'POST', redirect: 'error', signal: AbortSignal.timeout(40000),
    headers: {Authorization: 'Bearer ' + writeKey, 'Content-Type': 'application/json'},
    body: JSON.stringify(snapshot),
  });
  if (!response.ok) throw new Error(`Tower snapshot endpoint returned HTTP ${response.status}`);
  console.log('Private Alpaca Paper snapshot refreshed.');
}

publish().catch(error => { console.error(error.message); process.exitCode = 1; });
