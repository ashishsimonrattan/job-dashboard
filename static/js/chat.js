'use strict';
/* Assistant panel: conversation with tool-backed answers; proposed actions run only when the user clicks them. */

const ACTION_RUNNERS = {
  queue_jobs: async a => {
    const ids = (a.job_ids || []).filter(id => state.jobs.some(j => j.id === id));
    if (!ids.length) throw new Error('None of those jobs are on the dashboard');
    return applyJobs(ids);
  },
  skip_jobs: async a => {
    if (!confirm(`Skip ${(a.job_ids || []).length} job(s)?`)) return;
    for (const id of a.job_ids || []) await api(`/api/jobs/${encodeURIComponent(id)}/skip`, { reason: 'Skipped via assistant' });
    await loadJobs();
  },
  start_agent: async a => startAgent(a.mode),
  stop_agent: async () => { await api('/api/agent/stop', {}); toast('Agent stopping', 'warn'); },
  set_mode: async a => { await api('/api/agent/mode', { mode: a.mode }); toast(`Mode: ${esc(a.mode)}`, 'ok'); },
  draft_email: async a => {
    if (!a.contact_id) throw new Error('No contact chosen');
    await api(`/api/outreach/contacts/${a.contact_id}/draft`, {});
    showView('outreach');
  },
  find_founders: async a => {
    await api('/api/outreach/discover', a.company ? { company: a.company } : { limit: 10 });
    toast('Finding founders… results appear in Outreach', 'ok');
  },
  scan_now: async () => { await api('/api/refresh', {}); toast('Scanning all sources…', 'ok'); },
  refresh_experiences: async () => { await api('/api/experiences/refresh', {}); toast('Fetching interview experiences…', 'ok'); },
  find_referrers: async a => {
    for (const id of a.job_ids || []) await api('/api/linkedin/find', { job_id: id });
    toast('Looking for people who could refer you… suggestions appear in Referrals', 'ok');
  },
};

function chatBubble(role, content, actions = []) {
  const div = document.createElement('div');
  div.className = `msg ${role}`;
  div.innerHTML = role === 'user' ? `<p>${esc(content)}</p>` : md(content);
  if (actions.length) {
    const row = document.createElement('div');
    row.className = 'proposals';
    actions.forEach(a => {
      const b = document.createElement('button');
      b.className = 'btn small primary';
      b.textContent = a.label || a.action;
      b.title = 'Runs only when you click';
      b.onclick = safe(async () => {
        const run = ACTION_RUNNERS[a.action];
        if (!run) throw new Error(`Unknown action ${a.action}`);
        await run(a);
        b.disabled = true; b.textContent = `✓ ${b.textContent}`;
      });
      row.append(b);
    });
    div.append(row);
  }
  $('#chatLog').append(div);
  $('#chatLog').scrollTop = $('#chatLog').scrollHeight;
}

async function loadChat() {
  const { messages, ai } = await api('/api/chat');
  $('#chatLog').innerHTML = '';
  if (!messages.length) chatBubble('assistant', `Hi! I can see everything on your dashboard: jobs and match scores, what the agent is doing, interview
experiences and outreach. Ask me things like **“Which jobs should I prioritise?”** or **“What do Google L3 interviews cover?”**.${ai ? '' : '\n\n_Basic mode: add an AI key in Settings for full answers._'}`);
  messages.forEach(m => chatBubble(m.role, m.content, m.actions));
}

function openChat(prefill) {
  state.chatOpen = true;
  $('#chat').hidden = false;
  document.body.classList.add('chat-open');
  safe(loadChat)().then(() => {
    if (prefill) { $('#chatInput').value = prefill; sendChat(); }
  });
  $('#chatInput').focus();
}

async function sendChat() {
  const text = $('#chatInput').value.trim();
  if (!text || state.chatBusy) return;
  state.chatBusy = true;
  $('#chatInput').value = '';
  chatBubble('user', text);
  const thinking = document.createElement('div');
  thinking.className = 'msg assistant thinking';
  thinking.innerHTML = '<span class="spin inline"></span> Looking at your dashboard…';
  $('#chatLog').append(thinking);
  $('#chatLog').scrollTop = $('#chatLog').scrollHeight;
  try {
    const r = await api('/api/chat', { message: text });
    thinking.remove();
    chatBubble('assistant', r.reply, r.actions || []);
  } catch (err) {
    thinking.remove();
    chatBubble('assistant', `Sorry, that failed: ${err.message}`);
  } finally {
    state.chatBusy = false;
  }
}

function bindChat() {
  $('#chatToggle').onclick = () => (state.chatOpen ? closeChat() : openChat());
  $('#chatClose').onclick = () => closeChat();
  $('#chatClear').onclick = safe(async () => { await api('/api/chat/clear', {}); await loadChat(); });
  $('#chatForm').onsubmit = e => { e.preventDefault(); sendChat(); };
  $('#chatInput').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); } });
  $('#chatSuggest').onclick = e => {
    const chip = e.target.closest('.chip'); if (!chip) return;
    $('#chatInput').value = chip.textContent; sendChat();
  };
}

function closeChat() {
  state.chatOpen = false;
  $('#chat').hidden = true;
  document.body.classList.remove('chat-open');
}
