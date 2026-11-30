'use strict';
/* Agent: global status bar + Agent tab (controls, pacing, queue, answer bank). */

function agentHeadline(a) {
  if (!a) return 'Agent…';
  const cur = a.current && state.jobs.find(j => j.id === a.current);
  if (a.paused) return a.current && cur ? `⏸ Stopping after: ${cur.company}` : '⏸ Stopped';
  if (cur) return `⚙ ${cur.company} — ${cur.title}${a.step ? ` · ${a.step}` : ''}`;
  if (a.linkedin_step) return `🔗 LinkedIn: ${a.linkedin_step}`;
  if (a.cooldown_seconds) return `⏱ Cooling down · next batch in ${Math.ceil(a.cooldown_seconds / 60)} min`;
  return `● ${a.idle_reason || 'Idle'}`;
}

function renderAgentBar(a) {
  state.agent = a;
  const pill = $('#agentPill');
  pill.textContent = agentHeadline(a);
  pill.className = `agent-pill ${a.paused ? 'stopped' : a.current ? 'busy' : a.cooldown_seconds ? 'cool' : 'idle'}`;
  pill.title = `${a.mode} mode · ${a.queue.total} queued (${a.queue.user} by you, ${a.queue.agent} picked) · session: ${a.session.attempted} attempted, ${a.session.submitted} submitted`;
  if (document.activeElement !== $('#agentMode')) $('#agentMode').value = a.mode;
  const toggle = $('#agentToggle');
  toggle.textContent = a.paused ? '▶ Start' : '⏸ Stop';
  toggle.className = `btn small ${a.paused ? 'apply' : 'warn'}`;
  $('#tabAgentBadge').textContent = a.queue.total ? a.queue.total : '';
  if (state.view === 'agent') renderAgentHero(a);
}

function renderAgentHero(a) {
  const cur = a.current && state.jobs.find(j => j.id === a.current);
  const batch = a.mode === 'autopilot' ? `<div><b>${a.batch_done}/${a.batch_size}</b><span>batch progress</span></div>` : '';
  $('#agentHero').innerHTML = `
    <div class="hero-status ${a.paused ? 'stopped' : a.current ? 'busy' : 'idle'}">${esc(agentHeadline(a))}</div>
    <div class="stats">
      <div><b>${esc(a.mode)}</b><span>mode</span></div>
      <div><b>${a.queue.total}</b><span>queued (${a.queue.user} yours, ${a.queue.agent} picked)</span></div>
      <div><b>${a.session.submitted}</b><span>submitted this session</span></div>
      <div><b>${a.session.attempted}</b><span>attempted this session</span></div>
      ${batch}
      <div><b>${a.open_tabs}</b><span>browser tabs open (${a.assist_open}/${a.assist_tabs} yours)</span></div>
    </div>
    ${cur ? `<p>Working on <a href="#" data-job="${esc(cur.id)}">${esc(cur.company)} — ${esc(cur.title)}</a></p>` : ''}
    ${a.last_result ? `<p class="muted small">Last result: ${esc(a.last_result.status)} ${ago(a.last_result.at)}</p>` : ''}`;
}

window.renderQueue = function renderQueue() {
  const queued = state.jobs.filter(j => j.status === 'queued' || j.status === 'tailoring' || j.status === 'applying')
    .sort((a, b) => (b.status !== 'queued') - (a.status !== 'queued') || (b.priority || 0) - (a.priority || 0) || (b.match_score || 0) - (a.match_score || 0));
  $('#queueCount').textContent = queued.length ? `(${queued.length})` : '';
  $('#queueList').innerHTML = queued.slice(0, 200).map(j => `<li>
      <span class="pill s-${esc(j.status)}">${esc(STATUS[j.status].label)}</span>
      <a href="#" data-job="${esc(j.id)}">${esc(j.company)} — ${esc(j.title)}</a>
      ${scoreBadge(j)} <span class="muted small">${j.queued_by === 'agent' ? 'picked by agent' : 'yours'}${j.next_attempt_at ? ` · retry ${ago(j.next_attempt_at).replace(' ago', '')}` : ''}</span>
    </li>`).join('') || '<li class="muted">Nothing queued. In Continuous or Autopilot mode the agent picks strong matches itself.</li>';
};

async function loadAnswers() {
  const { answers } = await api('/api/answers');
  const q = ($('#answerSearch').value || '').toLowerCase();
  $('#answerList').innerHTML = answers.filter(a => !q || `${a.question} ${a.answer}`.toLowerCase().includes(q)).map(a => `<li>
      <div><b>${esc(a.question)}</b> <span class="tag ${a.source === 'ai' ? 'gap' : 'ok'}">${a.source === 'ai' ? 'AI' : 'you'}</span>
        <span class="muted small">used ${a.uses}×</span></div>
      <div class="answer">${esc(a.answer)}</div>
      <button class="btn small ghost" data-del="${esc(a.key)}">Delete</button></li>`).join('')
    || '<li class="muted">No saved answers yet. Answers you give to “Needs you” questions appear here.</li>';
}

async function loadAgentView() {
  const [a, s] = await Promise.all([api('/api/agent'), api('/api/settings')]);
  state.settings = s;
  renderAgentBar(a);
  const form = $('#agentForm');
  for (const [k, v] of Object.entries(s.settings.agent)) {
    const input = form.elements[k];
    if (!input) continue;
    if (input.type === 'checkbox') input.checked = !!v; else input.value = v;
  }
  form.elements.auto_submit.checked = !!s.settings.auto_submit;
  form.elements.min_ctc_lpa.value = s.settings.min_ctc_lpa ?? 0;
  form.elements.easy_apply.checked = !!s.settings.linkedin?.easy_apply;
  form.elements.easy_apply_daily.value = s.settings.linkedin?.easy_apply_daily ?? 40;
  window.renderQueue();
  await loadAnswers();
}
viewLoaders.agent = loadAgentView;

async function startAgent(mode) {
  const res = await api('/api/agent/start', mode ? { mode } : {});
  toast(`Agent started (${esc(res.agent.mode)}). ${res.agent.mode === 'manual' ? 'It applies to jobs you queue.' : 'It keeps applying to strong matches until you stop it.'}`, 'ok');
  renderAgentBar(await api('/api/agent'));
}

function bindAgent() {
  $('#agentToggle').onclick = safe(async () => {
    if (state.agent && !state.agent.paused) {
      await api('/api/agent/stop', {});
      toast('Stopping: the application in progress finishes, nothing new starts. Your queue is kept.', 'warn');
      renderAgentBar(await api('/api/agent'));
    } else {
      await startAgent($('#agentMode').value);
    }
  });
  $('#agentMode').onchange = safe(async e => {
    await api('/api/agent/mode', { mode: e.target.value });
    toast(`Mode: <b>${esc(e.target.value)}</b>`, 'ok');
    renderAgentBar(await api('/api/agent'));
  });
  $$('[data-start]').forEach(b => { b.onclick = safe(() => startAgent(b.dataset.start)); });
  $('#agentStop').onclick = safe(async () => { await api('/api/agent/stop', {}); renderAgentBar(await api('/api/agent')); });
  $('#agentClear').onclick = safe(async () => {
    if (!confirm('Remove every waiting job from the queue? They go back to "Not applied". The one in progress finishes.')) return;
    const { cleared } = await api('/api/agent/clear', {});
    toast(`Removed ${cleared} job(s) from the queue`, 'ok');
    await loadJobs();
  });
  $('#agentForm').onsubmit = safe(async e => {
    e.preventDefault();
    const f = e.target.elements, body = {};
    for (const k of ['batch_size', 'cooldown_minutes', 'min_score', 'job_timeout_seconds', 'max_attempts', 'assist_tabs']) body[k] = Number(f[k].value);
    for (const k of ['auto_queue', 'prepare_manual', 'use_ai_answers']) body[k] = f[k].checked;
    await api('/api/agent/settings', body);
    await api('/api/settings', { auto_submit: f.auto_submit.checked, min_ctc_lpa: Number(f.min_ctc_lpa.value || 0),
      linkedin: { easy_apply: f.easy_apply.checked, easy_apply_daily: Number(f.easy_apply_daily.value || 0) } });
    state.minCtc = Number(f.min_ctc_lpa.value || 0);
    toast('Agent settings saved', 'ok');
  });
  $('#answerForm').onsubmit = safe(async e => {
    e.preventDefault();
    await api('/api/answers', { question: e.target.elements.question.value, answer: e.target.elements.answer.value });
    e.target.reset();
    await loadAnswers();
  });
  $('#answerSearch').oninput = safe(loadAnswers);
  $('#answerList').onclick = safe(async e => {
    const key = e.target.dataset.del;
    if (!key) return;
    await api('/api/answers/delete', { key });
    await loadAnswers();
  });
}
