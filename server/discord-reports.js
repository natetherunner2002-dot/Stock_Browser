const {createPublicKey, verify} = require('node:crypto');
const agents = new Set(['Taylor', 'Matthew', 'Patrick', 'Clayton', 'Dillon', 'Cameron']);
const snowflake = /^\d{17,22}$/;

function loadBots(raw) {
  if (!raw) return new Map();
  const entries = JSON.parse(raw);
  return new Map(entries.map(({agent, applicationId, guildId, channelId, publicKey}) => {
    const scoped = Boolean(agent || channelId);
    if (![applicationId, guildId].every(id => typeof id === 'string' && snowflake.test(id)) ||
        (scoped && (!agents.has(agent) || typeof channelId !== 'string' || !snowflake.test(channelId))) ||
        !/^[a-f\d]{64}$/i.test(publicKey)) throw new Error('Invalid Discord reports configuration.');
    const key = createPublicKey({key: Buffer.concat([Buffer.from('302a300506032b6570032100', 'hex'),
      Buffer.from(publicKey, 'hex')]), format: 'der', type: 'spki'});
    return [applicationId, {agent, guildId, channelId, key}];
  }));
}

function report(history, agent, ticker, count, timestamp = ts => `<t:${Math.floor(ts / 1000)}:R>`) {
  const rows = history.filter(e => e.agent === agent && (!ticker || e.symbol === ticker || e.symbols?.includes(ticker)))
    .sort((a, b) => b.ts - a.ts).slice(0, count);
  return rows.length ? rows.map(e => {
    const time = Number.isFinite(e.ts) && Math.abs(e.ts) <= 8.64e15 ? timestamp(e.ts) : '';
    const trade = e.type === 'trade';
    const label = trade ? (e.id?.endsWith('-alpaca-paper') ? 'Alpaca Paper log' : 'Simulation/unverified broker activity')
      : e.kind === 'paper-dry-run' ? 'Dry run, no broker order' : e.kind || e.type;
    const detail = [e.symbol || e.symbols?.join(', '), e.status, e.vote ? 'vote ' + e.vote : null,
      e.feedback || e.text || e.summary || e.vote_reason || e.reasoning || e.reason || e.call].filter(Boolean).join(' | ');
    return `• ${time} ${label}: ${detail.slice(0, 340)}`;
  }).join('\n') : 'No matching Agent Towers records yet.';
}

async function interaction(req, bot, history) {
  const timestamp = req.headers['x-signature-timestamp'];
  const signature = req.headers['x-signature-ed25519'];
  if (!/^\d{10}$/.test(timestamp || '') || Math.abs(Date.now() / 1000 - Number(timestamp)) > 300 ||
      !/^[a-f\d]{128}$/i.test(signature || '')) return [401, {}];
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 65536) return [413, {}];
    chunks.push(chunk);
  }
  const body = Buffer.concat(chunks);
  if (!verify(null, Buffer.concat([Buffer.from(timestamp), body]), bot.key, Buffer.from(signature, 'hex'))) return [401, {}];
  let data;
  try { data = JSON.parse(body); } catch { return [400, {}]; }
  if (data?.type === 1) return [200, {type: 1}];
  const reply = content => [200, {type: 4, data: {content, flags: 64, allowed_mentions: {parse: []}}}];
  const channelAgent = [...agents].find(name => name.toLowerCase() === data?.channel?.name);
  const agent = bot.agent || channelAgent;
  if (data?.type !== 2 || data.guild_id !== bot.guildId || !agent ||
      (bot.channelId && (data.channel_id || data.channel?.id) !== bot.channelId)) {
    return reply('This bot only answers in its configured project channel.');
  }
  const name = data.data?.name;
  if (name !== 'status' && name !== 'report') return reply('Use /status or /report.');
  const ticker = data.data.options?.find(x => x.name === 'ticker')?.value?.toUpperCase();
  if (ticker && !/^[A-Z][A-Z0-9.-]{0,11}$/.test(ticker)) return reply('Enter a valid ticker.');
  return reply(`**${agent} · Agent Towers**\n` + report(history, agent, ticker, name === 'status' ? 1 : 4));
}

module.exports = {loadBots, report, interaction};
