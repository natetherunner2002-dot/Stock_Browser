const [application, guild] = process.argv.slice(2);
const token = process.env.DISCORD_REPORT_TOKEN;
if (!token || ![application, guild].every(id => /^\d{17,22}$/.test(id || ''))) {
  console.error('Set DISCORD_REPORT_TOKEN and pass the application ID and server ID.');
  process.exit(1);
}
for (const [name, description] of [['status', 'Show the latest agent event'], ['report', 'Summarize recent agent events']]) {
  const response = await fetch(`https://discord.com/api/v10/applications/${application}/guilds/${guild}/commands`, {
    method: 'POST', redirect: 'error', signal: AbortSignal.timeout(10000),
    headers: {Authorization: 'Bot ' + token, 'Content-Type': 'application/json'},
    body: JSON.stringify({name, description, options: [{type: 3, name: 'ticker', description: 'Optional stock symbol'}]}),
  });
  if (!response.ok) throw new Error(`Discord returned HTTP ${response.status} for /${name}.`);
  console.log(`Registered /${name}`);
}
