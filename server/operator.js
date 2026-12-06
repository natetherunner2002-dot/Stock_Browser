const API = 'https://api.github.com/repos/natetherunner2002-dot/Stock_Browser';
const WORKFLOW = 'dashboard-paper-test.yml';
const ACTIONS = 'https://github.com/natetherunner2002-dot/Stock_Browser/actions';
const AUTO = 'TAYLOR_PAPER_AUTO';
const VERIFIED = 'TAYLOR_PAPER_VERIFIED';

class OperatorError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function operatorClient(token, send = fetch) {
  let dispatching = false, lastDispatch = 0;
  async function github(path, {method = 'GET', body, allowMissing = false} = {}) {
    let response;
    try {
      response = await send(API + path, {
        method, redirect: 'error', signal: AbortSignal.timeout(12000),
        headers: {Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json',
                  'Content-Type': 'application/json', 'X-GitHub-Api-Version': '2026-03-10'},
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new OperatorError(502, 'GitHub did not confirm the request. Check Actions before retrying.');
    }
    if (response.status === 404 && allowMissing) return null;
    if (!response.ok) throw new OperatorError(502, `GitHub returned HTTP ${response.status}.`);
    const value = await response.text();
    return value ? JSON.parse(value) : null;
  }
  const variable = name => github('/actions/variables/' + name, {allowMissing: true});
  async function status() {
    const [auto, verified] = await Promise.all([variable(AUTO), variable(VERIFIED)]);
    return {paperScheduled: auto?.value === 'true', paperVerified: verified?.value === 'true'};
  }
  async function setSchedule(enabled) {
    if (typeof enabled !== 'boolean') throw new OperatorError(400, 'Send a boolean schedule state.');
    if (enabled && (await variable(VERIFIED))?.value !== 'true') {
      throw new OperatorError(409, 'Verify the supervised paper round trip before enabling the schedule.');
    }
    const old = await variable(AUTO);
    const value = String(enabled);
    if (old && old.value !== value) {
      await github('/actions/variables/' + AUTO, {method: 'PATCH', body: {name: AUTO, value}});
    } else if (!old && enabled) {
      await github('/actions/variables', {method: 'POST', body: {name: AUTO, value}});
    }
    return status();
  }
  async function runPaperTest() {
    if (dispatching || Date.now() - lastDispatch < 30000) {
      throw new OperatorError(429, 'A paper test was just requested. Check GitHub Actions.');
    }
    dispatching = true;
    try {
      if ((await variable(VERIFIED))?.value !== 'true') {
        throw new OperatorError(409, 'Verify the supervised paper round trip before running order-enabled tests.');
      }
      lastDispatch = Date.now();
      const result = await github('/actions/workflows/' + WORKFLOW + '/dispatches', {
        method: 'POST', body: {ref: 'main', return_run_details: true},
      });
      const id = String(result?.workflow_run_id ?? result?.id ?? '');
      return {queued: true, url: /^\d+$/.test(id) ? ACTIONS + '/runs/' + id : ACTIONS + '/workflows/' + WORKFLOW};
    } finally {
      dispatching = false;
    }
  }
  return {status, setSchedule, runPaperTest};
}

module.exports = {operatorClient, OperatorError};
