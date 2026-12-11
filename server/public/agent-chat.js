(() => {
  const config = window.TOWERS_CHAT;
  if (!config) return;
  const byId = id => document.getElementById(id);
  const choice = byId('agent-choice');
  const input = byId('agent-question');
  const passcode = byId('agent-chat-key');
  const compose = byId('agent-compose');
  const thread = byId('agent-thread');
  const status = byId('agent-chat-status');
  const chats = new Map(config.agents.map(name => [name, {messages: []}]));

  for (const name of config.agents) choice.add(new Option(name, name));
  choice.value = 'Taylor';

  function render() {
    const agent = choice.value;
    const chat = chats.get(agent);
    const model = config.models.includes(agent);
    byId('agent-chat-access').hidden = !model;
    byId('agent-chat-mode').textContent = model
      ? 'Enter the passcode for AI replies based on logged activity. Without it, you’ll get activity reports.'
      : 'Activity reports are available for this agent.';
    byId('agent-send').disabled = Boolean(chat.pending);
    status.textContent = chat.pending ? `Waiting for ${agent}…` : chat.error || '';
    thread.replaceChildren(...chat.messages.map(({role, content, mode}) => {
      const message = document.createElement('article');
      message.className = 'agent-message ' + role;
      const label = document.createElement('small');
      label.textContent = role === 'user' ? 'You' : `${agent} · ${mode}`;
      const text = document.createElement('p');
      text.textContent = content;
      message.append(label, text);
      return message;
    }));
    thread.scrollTop = thread.scrollHeight;
  }

  choice.addEventListener('change', () => {
    input.value = '';
    render();
  });
  byId('agent-new').addEventListener('click', () => {
    chats.set(choice.value, {messages: []});
    input.value = '';
    render();
    input.focus();
  });
  compose.addEventListener('submit', async event => {
    event.preventDefault();
    const agent = choice.value;
    const chat = chats.get(agent);
    const content = input.value.trim();
    if (!content || chat.pending) return;
    chat.error = '';
    chat.pending = true;
    chat.messages.push({role: 'user', content});
    input.value = '';
    render();
    const headers = {'Content-Type': 'application/json'};
    if (config.models.includes(agent) && passcode.value) headers.Authorization = 'Bearer ' + passcode.value;
    const query = new URLSearchParams();
    const viewKey = new URLSearchParams(location.search).get('key');
    if (viewKey) query.set('key', viewKey);
    try {
      const response = await fetch('/agent-chat?' + query, {
        method: 'POST', headers, body: JSON.stringify({agent, messages: chat.messages.slice(-9)}),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Chat unavailable.');
      chat.messages.push({role: 'assistant', content: result.reply, mode: result.mode});
      if (chat.messages.length > 100) chat.messages.splice(0, 2);
    } catch (error) {
      chat.messages.pop();
      chat.error = error.message || 'Chat unavailable.';
      if (chats.get(choice.value) === chat && !input.value) input.value = content;
    } finally {
      chat.pending = false;
      if (chats.get(choice.value) === chat) render();
    }
  });
  window.addEventListener('pagehide', () => { passcode.value = ''; });
  byId('ask-agent').hidden = false;
  byId('ask-agent-link').hidden = false;
  render();
})();
