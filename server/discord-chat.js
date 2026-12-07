const {report} = require('./discord-reports');

const GUILD_ID = '1579621410727526535';
const TAYLOR_ID = '1579627459433996412';
const names = ['Taylor', 'Matthew', 'Patrick', 'Clayton', 'Dillon', 'Cameron'];

function question(message, userId, allowNames) {
  if (message.guildId !== GUILD_ID || message.author?.bot || !message.content) return null;
  const agent = names.find(name => name.toLowerCase() === message.channel?.name);
  if (!agent) return null;
  const mention = new RegExp('^<@!?' + userId + '>\\s*');
  const name = new RegExp('^' + agent + '(?=[,:?!\\s]|$)[,:?!\\s]*', 'i');
  if (!mention.test(message.content) && !(allowNames && name.test(message.content))) return null;
  const text = message.content.replace(mention, '').replace(name, '');
  return {agent, text};
}

function answer(events, agent, text) {
  // Use a mentioned symbol only if it actually appears in this agent's records.
  const tokens = new Set(text.toUpperCase().match(/[A-Z][A-Z0-9.-]{0,11}/g) || []);
  const symbols = events.filter(e => e.agent === agent).flatMap(e => [e.symbol, ...(e.symbols || [])]);
  const ticker = symbols.find(symbol => tokens.has(symbol));
  return `**${agent} · Recent logged activity**\n` + report(events, agent, ticker, 4);
}

function startDiscordChat(token, getEvents, allowNames = false) {
  const {Client, Events, GatewayIntentBits} = require('discord.js');
  const intents = [GatewayIntentBits.Guilds, GatewayIntentBits.GuildMessages];
  if (allowNames) intents.push(GatewayIntentBits.MessageContent);
  const client = new Client({intents});
  client.once(Events.ClientReady, ready => {
    if (ready.user.id !== TAYLOR_ID) {
      console.error('Discord chat token belongs to a different app. Listener disabled.');
      client.destroy();
    } else {
      console.log('Taylor Discord chat is connected.');
    }
  });
  client.on(Events.Error, () => console.error('Discord chat connection error.'));
  client.on(Events.MessageCreate, async message => {
    if (client.user?.id !== TAYLOR_ID) return;
    const parsed = question(message, TAYLOR_ID, allowNames);
    if (!parsed) return;
    const options = {allowedMentions: {parse: [], repliedUser: false}};
    try {
      await message.reply({...options, content: answer(await getEvents(), parsed.agent, parsed.text)});
    } catch {
      console.error('Discord chat could not deliver a report.');
    }
  });
  client.login(token).catch(() => {
    console.error('Could not start Taylor Discord chat. Check the app token and enabled intents.');
    client.destroy();
    if (require.main === module) process.exitCode = 1;
  });
  return client;
}

async function hostedEvents() {
  const response = await fetch('https://agent-towers.onrender.com/stream', {
    signal: AbortSignal.timeout(15000), redirect: 'error',
  });
  if (!response.ok || !response.body) throw new Error('Agent Towers is unavailable.');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let text = '';
  try {
    for (;;) {
      const {value, done} = await reader.read();
      if (done) throw new Error('Agent Towers did not provide a snapshot.');
      text += decoder.decode(value, {stream: true});
      if (text.length > 12_000_000) throw new Error('Agent Towers snapshot is too large.');
      const end = text.indexOf('\n\n');
      if (end < 0) continue;
      const block = text.slice(0, end);
      const data = block.split('\n').find(line => line.startsWith('data: '));
      if (!block.startsWith('event: snapshot\n') || !data) throw new Error('Unexpected Agent Towers response.');
      const events = JSON.parse(data.slice(6));
      if (!Array.isArray(events)) throw new Error('Invalid Agent Towers snapshot.');
      return events;
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

if (require.main === module) {
  const token = process.env.DISCORD_TAYLOR_BOT_TOKEN;
  if (!token) {
    console.error('Set DISCORD_TAYLOR_BOT_TOKEN before starting conversational replies.');
    process.exitCode = 1;
  } else {
    startDiscordChat(token, hostedEvents, process.env.DISCORD_CHAT_PLAIN_NAMES === 'true');
  }
}

module.exports = {question, answer, startDiscordChat};
