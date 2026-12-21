// Optional: keeps the event history in a GitHub repository, so it survives restarts
// (a free Render server forgets everything when it sleeps).
//
// Turned on by three environment variables:
//   HISTORY_GITHUB_TOKEN   fine-grained token with "Contents: read and write" on that repo only
//   HISTORY_GITHUB_REPO    owner/repo, e.g. natetherunner2002-dot/Stock_Browser
//   HISTORY_GITHUB_BRANCH  optional, default "towers-history" (kept apart from main so saves never redeploy)
// The history is saved to history.json on that branch at most once a minute, and on shutdown.
const TOKEN = process.env.HISTORY_GITHUB_TOKEN || '';
const REPO = process.env.HISTORY_GITHUB_REPO || '';
const BRANCH = process.env.HISTORY_GITHUB_BRANCH || 'towers-history';
const FILE = 'history.json';
const API = process.env.HISTORY_GITHUB_API || 'https://api.github.com'; // overridable for tests

const enabled = Boolean(TOKEN && /^[\w.-]+\/[\w.-]+$/.test(REPO));
let sha = null;

async function gh(method, url, body, accept = 'application/vnd.github+json') {
  const res = await fetch(API + url, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, Accept: accept, 'X-GitHub-Api-Version': '2022-11-28',
               'User-Agent': 'agent-towers', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  return res;
}

async function ensureBranch() {
  const r = await gh('GET', `/repos/${REPO}/git/ref/heads/${encodeURIComponent(BRANCH)}`);
  if (r.ok) return;
  if (r.status !== 404) throw new Error(`branch check failed: HTTP ${r.status}`);
  const repo = await (await gh('GET', `/repos/${REPO}`)).json();
  const base = await (await gh('GET', `/repos/${REPO}/git/ref/heads/${encodeURIComponent(repo.default_branch)}`)).json();
  const c = await gh('POST', `/repos/${REPO}/git/refs`, { ref: `refs/heads/${BRANCH}`, sha: base.object.sha });
  if (!c.ok) throw new Error(`could not create branch ${BRANCH}: HTTP ${c.status}`);
}

async function load() {
  if (!enabled) return [];
  await ensureBranch();
  const meta = await gh('GET', `/repos/${REPO}/contents/${FILE}?ref=${encodeURIComponent(BRANCH)}`);
  if (meta.status === 404) return [];
  if (!meta.ok) throw new Error(`load failed: HTTP ${meta.status}`);
  sha = (await meta.json()).sha;
  const raw = await gh('GET', `/repos/${REPO}/contents/${FILE}?ref=${encodeURIComponent(BRANCH)}`, null, 'application/vnd.github.raw+json');
  const data = JSON.parse(await raw.text());
  return Array.isArray(data.events) ? data.events : [];
}

async function save(events) {
  if (!enabled) return;
  const body = () => ({ message: `Save towers history (${events.length} events)`, branch: BRANCH, sha: sha || undefined,
    content: Buffer.from(JSON.stringify({ saved: new Date().toISOString(), events })).toString('base64') });
  let r = await gh('PUT', `/repos/${REPO}/contents/${FILE}`, body());
  if (r.status === 409 || r.status === 422) { // file changed elsewhere: pick up its sha and retry once
    const m = await gh('GET', `/repos/${REPO}/contents/${FILE}?ref=${encodeURIComponent(BRANCH)}`);
    sha = m.ok ? (await m.json()).sha : null;
    r = await gh('PUT', `/repos/${REPO}/contents/${FILE}`, body());
  }
  if (!r.ok) throw new Error(`save failed: HTTP ${r.status}`);
  sha = (await r.json()).content.sha;
}

// Another file in the same repository, e.g. one a workflow saves.
async function readFile(branch, file) {
  const r = await gh('GET', `/repos/${REPO}/contents/${file}?ref=${encodeURIComponent(branch)}`, null, 'application/vnd.github.raw+json');
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.text();
}

module.exports = { enabled, load, save, readFile, describe: () => (enabled ? `${REPO}@${BRANCH}/${FILE}` : 'off') };
