const guildId = '1579621410727526535';
const names = ['nate-claude', 'drew-codex', 'dillon', 'cameron', 'clayton', 'matthew', 'patrick', 'taylor'];
const apply = process.argv.includes('--apply');
const token = process.env.DISCORD_SETUP_TOKEN?.trim();

async function discord(path, body) {
  const response = await fetch('https://discord.com/api/v10' + path, {
    method: body ? 'POST' : 'GET',
    headers: {Authorization: 'Bot ' + token, 'Content-Type': 'application/json'},
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(10000),
    redirect: 'error',
  });
  if (!response.ok) throw new Error(`Discord returned HTTP ${response.status} for ${path}.`);
  return response.json();
}

async function main() {
  if (!token) throw new Error('Set DISCORD_SETUP_TOKEN in this PowerShell window first.');
  const guild = await discord('/guilds/' + guildId);
  if (guild.id !== guildId) throw new Error('Discord returned the wrong server.');
  const path = '/guilds/' + guildId + '/channels';
  const channels = await discord(path);
  const missing = names.filter(name => !channels.some(channel => channel.type === 0 && channel.name === name));
  console.log(`Server: ${guild.name}`);
  console.log(missing.length ? 'Missing text channels: ' + missing.join(', ') : 'All eight text channels exist.');
  if (!apply) return;
  const conflicting = channels.find(c => missing.includes(c.name) && c.type !== 0);
  if (conflicting) throw new Error(`A non-text channel named ${conflicting.name} already exists.`);
  for (const name of missing) {
    const result = await discord(path, {name, type: 0});
    if (result.name !== name || result.type !== 0) throw new Error(`Discord did not confirm #${name}.`);
    console.log(`Created #${name}`);
  }
  const verified = await discord(path);
  if (!names.every(name => verified.some(channel => channel.type === 0 && channel.name === name))) {
    throw new Error('Discord did not return all eight expected text channels.');
  }
  console.log('Verified all eight text channels.');
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
