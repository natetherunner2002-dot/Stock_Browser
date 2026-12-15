(() => {
  const config = window.TOWERS_CHAT;
  if (!config) return;
  const byId = id => document.getElementById(id);
  const choice = byId('agent-choice');
  for (const name of config.agents) choice.add(new Option(name, name));
  choice.value = 'Taylor';

  function mount(prefix, getTarget) {
    const get = name => byId(prefix + '-' + name);
    const input = get('question');
    const passcode = get('chat-key');
    const thread = get('thread');
    const chats = new Map();
    let activeChat;

    function refresh() {
      const {agent, room} = getTarget();
      const key = room ? 'room:' + room : agent;
      if (!chats.has(key)) chats.set(key, {messages: [], draft: ''});
      const chat = chats.get(key);
      if (activeChat !== chat) {
        if (activeChat) activeChat.draft = input.value;
        activeChat = chat;
        input.value = chat.draft;
      }
      const model = config.models.includes(agent);
      get('chat-access').hidden = !model;
      get('chat-mode').textContent = model
        ? 'Enter the passcode for AI replies based on logged activity. Without it, you’ll get activity reports.'
        : 'Activity reports are available for this agent.';
      get('send').disabled = Boolean(chat.pending);
      get('chat-status').textContent = chat.pending ? `Waiting for ${agent}…` : chat.error || '';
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

    get('new').addEventListener('click', () => {
      const {agent, room} = getTarget();
      chats.delete(room ? 'room:' + room : agent);
      refresh();
      input.focus();
    });
    get('compose').addEventListener('submit', async event => {
      event.preventDefault();
      const {agent, room} = getTarget();
      const chat = activeChat;
      const content = input.value.trim();
      if (!content || chat.pending) return;
      chat.error = '';
      chat.pending = true;
      chat.messages.push({role: 'user', content});
      input.value = '';
      refresh();
      const headers = {'Content-Type': 'application/json'};
      if (config.models.includes(agent) && passcode.value) headers.Authorization = 'Bearer ' + passcode.value;
      const query = new URLSearchParams();
      const viewKey = new URLSearchParams(location.search).get('key');
      if (viewKey) query.set('key', viewKey);
      try {
        const response = await fetch('/agent-chat?' + query, {
          method: 'POST', headers, body: JSON.stringify({agent, room, messages: chat.messages.slice(-9)}),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Chat unavailable.');
        chat.messages.push({role: 'assistant', content: result.reply, mode: result.mode});
        if (chat.messages.length > 100) chat.messages.splice(0, 2);
      } catch (error) {
        chat.messages.pop();
        chat.error = error.message || 'Chat unavailable.';
        if (activeChat === chat) {
          if (!input.value) input.value = content;
        } else if (!chat.draft) {
          chat.draft = content;
        }
      } finally {
        chat.pending = false;
        if (activeChat === chat) refresh();
      }
    });
    window.addEventListener('pagehide', () => { passcode.value = ''; });
    refresh();
    return refresh;
  }

  choice.addEventListener('change', mount('agent', () => ({agent: choice.value})));
  byId('ask-agent').hidden = false;
  byId('ask-agent-link').hidden = false;

  const group = byId('chat');
  group.addEventListener('roomchange', mount('taylor', () => ({
    agent: 'Taylor', room: group.dataset.room || undefined,
  })));
  byId('group-taylor').hidden = false;
})();
