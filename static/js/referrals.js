'use strict';
/* Referrals tab: LinkedIn people at target companies -> invites you approve -> personal messages you approve. */

let liData = null;
const liSig = { drafts: '', campaigns: '', jobs: '' };
const liChecks = new Map();  // person id -> checked; your choices survive the periodic refresh
const LI_STATE = {
  suggested: ['Suggested', ''], invite_queued: ['Invite queued', 'progress'], invited: ['Invited · waiting', 'progress'],
  connected: ['Connected', 'ok'], messaged: ['Messaged · waiting', 'progress'], replied: ['Replied', 'ok'],
  referred: ['Referred ✓', 'ok'], skipped: ['Skipped', 'off'], error: ['Problem', 'err'],
};
const LI_GROUPS = {
  active: ['Active', ['invite_queued', 'invited', 'connected', 'messaged']], replied: ['Replied / referred', ['replied', 'referred']],
  error: ['Problems', ['error']], skipped: ['Skipped', ['skipped']], all: ['All', null],
};

function liWhen(p) {
  const stamp = { invited: p.invited_at, connected: p.accepted_at, messaged: p.messaged_at, replied: p.replied_at,
    referred: p.replied_at }[p.status] || p.updated;
  return stamp ? ago(stamp) : '';
}

function renderLiStatus(s) {
  const u = s.usage;
  const signin = s.signed_in === false
    ? '<span class="red">Not signed in to LinkedIn in the automation browser. Click “Sign in to LinkedIn”, then “Check”.</span>'
    : s.signed_in ? '✅ LinkedIn signed in' : 'LinkedIn sign-in is checked on the first action';
  $('#liStatus').innerHTML = `
    <div class="stats">
      <div><b>${s.enabled ? 'On' : 'Paused'}</b><span>LinkedIn outreach</span></div>
      <div><b>${u.invite.today}/${u.invite.limit}</b><span>invites today · ${u.invite.week}/${u.invite.week_limit} this week</span></div>
      <div><b>${u.message.today}/${u.message.limit}</b><span>messages today</span></div>
      <div><b>${u.search.today}/${u.search.limit}</b><span>searches today</span></div>
      <div><b>${u.easy_apply.today}/${u.easy_apply.limit}</b><span>Easy Apply today${s.easy_apply ? '' : ' (off)'}</span></div>
    </div>
    <p class="small">${signin} · active ${s.hours[0]}:00–${s.hours[1]}:00 ${s.in_hours ? '(now)' : '(outside hours: invites and messages wait)'}
      ${s.current ? ` · <b>Now:</b> ${esc(s.current)}` : ''}
      ${s.next_send_in ? ` · next invite/message in ~${Math.max(1, Math.ceil(s.next_send_in / 60))} min` : ''}
      ${u.invite.blocked ? ' · <span class="amber">LinkedIn said the weekly invitation limit is reached; invites pause for a few days</span>' : ''}
      ${u.search.blocked ? ' · <span class="amber">LinkedIn search limit reached; searches pause for a week</span>' : ''}
      ${u.easy_apply.blocked ? ' · <span class="amber">LinkedIn Easy Apply limit reached for today</span>' : ''}</p>
    ${s.last_error ? `<p class="red small">Last problem ${ago(s.last_error.at)} (${esc(s.last_error.action)}): ${esc(s.last_error.message)}</p>` : ''}
    ${s.last_check ? `<p class="muted small">Last check ${ago(s.last_check.at)}: ${s.last_check.accepted} accepted, ${s.last_check.replied} replied</p>` : ''}`;
  const toggle = $('#liToggle');
  toggle.textContent = s.enabled ? '⏸ Pause LinkedIn outreach' : '▶ Resume LinkedIn outreach';
  toggle.className = `btn ${s.enabled ? 'warn' : 'apply'}`;
  $('#tabRefBadge').textContent = s.drafts || '';
  const t = s.selftest;
  $('#liSelftestReport').innerHTML = !t ? '' : t.state === 'queued' || t.state === 'running'
    ? `<p class="muted">🧪 LinkedIn reading test ${t.state === 'queued' ? 'queued (runs after the current application, if any)' : 'running…'}</p>`
    : `<p><b>🧪 LinkedIn reading test ${t.ok ? '<span class="li-state ok">passed</span>' : '<span class="li-state err">found problems</span>'}</b>
        <span class="muted">${ago(t.at)}</span></p>
       ${t.message ? `<p class="red">${esc(t.message)}</p>` : ''}
       <ul class="list">${(t.checks || []).map(c => `<li>${c.ok ? '✅' : '❌'} <b>${esc(c.name)}</b>: ${esc(c.detail)}</li>`).join('')}</ul>`;
}

function renderJobSelect() {
  const select = $('#liJob');
  const sig = `${state.jobs.length}:${state.syncedAt}`;
  if (sig === liSig.jobs || document.activeElement === select) return;
  liSig.jobs = sig;
  const current = select.value;
  const applied = state.jobs.filter(j => j.status === 'submitted')
    .sort((a, b) => (b.applied_at || b.updated_at || '').localeCompare(a.applied_at || a.updated_at || '')).slice(0, 150);
  const strong = state.jobs.filter(j => !DONE.includes(j.status) && (j.match_score || 0) >= 60)
    .sort((a, b) => (b.match_score || 0) - (a.match_score || 0)).slice(0, 150);
  const opt = j => `<option value="${esc(j.id)}">${esc(j.company)} — ${esc(j.title.slice(0, 70))}${j.match_score != null ? ` (${Math.round(j.match_score)})` : ''}</option>`;
  select.innerHTML = '<option value="">Choose a job…</option>'
    + (applied.length ? `<optgroup label="Applied">${applied.map(opt).join('')}</optgroup>` : '')
    + (strong.length ? `<optgroup label="Strong matches (not applied yet)">${strong.map(opt).join('')}</optgroup>` : '');
  select.value = current;
}

function renderDrafts(data) {
  const drafts = data.messages.filter(m => ['draft', 'failed', 'approved', 'sending'].includes(m.status));
  $('#liDraftCount').textContent = drafts.length ? `(${drafts.length})` : '';
  const box = $('#liDrafts');
  const sig = JSON.stringify(drafts.map(m => [m.id, m.status, m.error, m.body]));
  if (sig === liSig.drafts || box.contains(document.activeElement)) return;
  liSig.drafts = sig;
  const dirty = {};
  box.querySelectorAll('article').forEach(a => { const t = a.querySelector('textarea'); if (t?.dataset.dirty) dirty[a.dataset.msg] = t.value; });
  const people = new Map(data.people.map(p => [p.id, p]));
  box.innerHTML = drafts.map(m => {
    const p = people.get(m.person_id) || {};
    const editable = m.status === 'draft' || m.status === 'failed';
    return `<article class="li-draft s-${esc(m.status)}" data-msg="${m.id}">
      <header><b><a href="${esc(m.profile_url)}" target="_blank" rel="noopener">${esc(m.name)}</a></b>
        <span class="muted small">${esc((m.headline || '').slice(0, 120))}</span>
        ${(p.reasons || []).map(r => `<span class="tag ${/alum|Amadeus/.test(r) ? 'ok' : ''}">${esc(r)}</span>`).join('')}
        <span class="spacer"></span><span class="pill">${m.kind === 'followup' ? 'Follow-up' : 'Referral request'}</span></header>
      <div class="muted small">${esc(m.company || '')}${m.job_title ? ` — ${esc(m.job_title)}` : ''}</div>
      ${m.error ? `<p class="red small">${esc(m.error)}</p>` : ''}
      <textarea rows="21" ${editable ? '' : 'readonly'}>${esc(m.body)}</textarea>
      <div class="row">${editable ? `
        <button class="btn apply small" data-li-msg="approve">✓ Approve &amp; send</button>
        <button class="btn small" data-li-msg="save">Save edits</button>
        <button class="btn ghost small" data-li-msg="redraft" title="Rebuild from the template (your edits are lost)">↻ Regenerate</button>
        <button class="btn ghost small" data-li-msg="discard">Discard</button>`
        : `<span class="muted small">${m.status === 'sending' ? 'Sending now…' : 'Approved: it goes out at the next allowed moment (human pace, active hours).'}</span>
        ${m.status === 'approved' ? '<button class="btn ghost small" data-li-msg="discard">Cancel</button>' : ''}`}
        <span class="spacer"></span><span class="muted small">“good morning/afternoon/evening” is set when it's sent</span></div>
    </article>`;
  }).join('') || '<p class="muted">Nothing to approve. When someone accepts your invitation, a personal message is drafted here.</p>';
  for (const [id, value] of Object.entries(dirty)) {
    const t = box.querySelector(`article[data-msg="${id}"] textarea`);
    if (t && !t.readOnly) { t.value = value; t.dataset.dirty = '1'; }
  }
}

function renderCampaigns(data) {
  const box = $('#liCampaigns');
  const sig = JSON.stringify([data.campaigns.map(c => [c.id, c.status, c.found, c.error]),
    data.people.map(p => [p.id, p.status, p.error]), data.status.per_job]);
  if (sig === liSig.campaigns || box.contains(document.activeElement) && document.activeElement.tagName === 'INPUT'
      && document.activeElement.type !== 'checkbox') return;
  liSig.campaigns = sig;
  const perJob = data.status.per_job;
  const byJob = {};
  data.people.forEach(p => { (byJob[p.job_id] = byJob[p.job_id] || []).push(p); });
  box.innerHTML = data.campaigns.map(c => {
    const people = byJob[c.job_id] || [];
    const open = people.filter(p => p.status === 'suggested' || p.status === 'error');
    const later = people.length - open.length;
    const stateText = { queued: '⏳ Waiting to search', searching: '🔎 Searching LinkedIn…', done: `${c.found} found`, error: 'Problem' }[c.status] || c.status;
    return `<div class="li-campaign" data-job="${esc(c.job_id)}">
      <header><b>${esc(c.company)}</b> — <a href="#" data-job="${esc(c.job_id)}">${esc(c.title || 'job')}</a>
        <span class="muted small">${esc(stateText)}${c.requested_by === 'agent' ? ' · started after the agent applied' : ''} · ${ago(c.updated)}</span>
        ${c.error ? `<div class="amber small">${esc(c.error)}</div>` : ''}</header>
      ${open.length ? `<ul class="li-people">${open.map((p, i) => {
        const checked = liChecks.has(p.id) ? liChecks.get(p.id) : (i < perJob && p.status === 'suggested');
        return `<li><label><input type="checkbox" data-person="${p.id}" ${checked ? 'checked' : ''}>
          <b><a href="${esc(p.profile_url)}" target="_blank" rel="noopener">${esc(p.name)}</a></b></label>
          <span class="muted small">${esc((p.headline || '').slice(0, 140))}${p.location ? ` · ${esc(p.location)}` : ''}</span>
          ${(p.reasons || []).map(r => `<span class="tag ${/alum|Amadeus/.test(r) ? 'ok' : ''}">${esc(r)}</span>`).join('')}
          ${p.error ? `<div class="red small">${esc(p.error)}</div>` : ''}</li>`;
      }).join('')}</ul>
      <div class="row"><button class="btn apply small" data-li-camp="invite">Invite selected</button>
        <button class="btn ghost small" data-li-camp="skip">Skip selected</button></div>`
      : c.status === 'done' ? '<p class="muted small">Nobody waiting for your decision here.</p>' : ''}
      ${later ? `<p class="muted small">${later} more in the pipeline below.</p>` : ''}
      <div class="row"><button class="btn ghost small" data-li-camp="again" ${['queued', 'searching'].includes(c.status) ? 'disabled' : ''}>Search again</button>
        <details class="small"><summary>Add someone you found yourself</summary>
          <form class="inline-form li-add"><input name="url" placeholder="linkedin.com/in/…" required>
            <input name="name" placeholder="Their name" required><input name="headline" placeholder="Their role (optional)">
            <button class="btn small">Add</button></form></details></div>
    </div>`;
  }).join('') || '<p class="muted">No referral searches yet. Pick a job above, or use “Ask for referrals” in any job’s details.</p>';
}

function renderPipeline(data) {
  const filter = state.liFilter || 'active';
  const pipeline = data.people.filter(p => p.status !== 'suggested');
  const counts = Object.fromEntries(Object.entries(LI_GROUPS).map(([k, [, statuses]]) =>
    [k, pipeline.filter(p => !statuses || statuses.includes(p.status)).length]));
  $('#liFilters').innerHTML = Object.entries(LI_GROUPS).map(([k, [label]]) =>
    `<span class="chip ${filter === k ? 'active' : ''}" data-li-filter="${k}">${label} <b>${counts[k]}</b></span>`).join('');
  const statuses = LI_GROUPS[filter][1];
  const rows = pipeline.filter(p => !statuses || statuses.includes(p.status));
  const drafted = new Set(data.messages.filter(m => m.status !== 'discarded').map(m => m.person_id));
  $('#liPeople tbody').innerHTML = rows.map(p => {
    const [label, cls] = LI_STATE[p.status] || [p.status, ''];
    const acts = [];
    if (p.status === 'error') acts.push('<button class="btn small" data-li-person="retry">Retry invite</button>');
    if (p.status === 'connected' && !drafted.has(p.id)) acts.push('<button class="btn small" data-li-person="connected">Draft message</button>');
    if (['messaged', 'connected'].includes(p.status)) acts.push('<button class="btn small ghost" data-li-person="replied">They replied</button>');
    if (['messaged', 'replied', 'connected'].includes(p.status)) acts.push('<button class="btn small apply" data-li-person="referred">Referred ✓</button>');
    if (p.status === 'invited') acts.push('<button class="btn small ghost" data-li-person="connected" title="They accepted (if the check missed it)">Accepted</button>');
    if (!['referred', 'skipped'].includes(p.status)) acts.push('<button class="btn small ghost" data-li-person="skipped">Skip</button>');
    if (p.status === 'skipped') acts.push('<button class="btn small ghost" data-li-person="suggested">Undo</button>');
    return `<tr data-person="${p.id}">
      <td><a href="${esc(p.profile_url)}" target="_blank" rel="noopener"><b>${esc(p.name)}</b></a>
        <div class="muted small">${esc((p.headline || '').slice(0, 90))}</div></td>
      <td>${esc(p.company || '')}<div class="muted small">${p.job_id ? `<a href="#" data-job="${esc(p.job_id)}">${esc((p.job_title || '').slice(0, 60))}</a>` : ''}</div></td>
      <td><span class="li-state ${cls}">${esc(label)}</span>${p.error ? `<div class="red small">${esc(p.error)}</div>` : ''}
        ${p.reply_snippet ? `<div class="small">“${esc(p.reply_snippet.slice(0, 140))}”</div>` : ''}</td>
      <td class="small">${liWhen(p)}</td>
      <td><div class="actions">${acts.join('')}</div></td></tr>`;
  }).join('') || `<tr><td colspan="5" class="muted">Nobody here yet.</td></tr>`;
}

function fillLiForm(data) {
  const form = $('#liForm');
  if (form.contains(document.activeElement) || form.dataset.loaded) return;
  form.dataset.loaded = '1';
  const c = state.settings?.settings?.linkedin || {};
  for (const [k, v] of Object.entries(c)) {
    const input = form.elements[k];
    if (!input || k === 'template' || k === 'highlights') continue;
    if (input.type === 'checkbox') input.checked = !!v; else input.value = v;
  }
  form.elements.highlights.value = (c.highlights || []).join('\n');
  form.elements.template.value = data.template;
  $('#liPlaceholders').innerHTML = 'Placeholders: ' + Object.entries(data.placeholders)
    .map(([k, v]) => `<code title="${esc(v)}">{${esc(k)}}</code>`).join(' ');
}

async function loadReferralBadge() {
  const { status } = await api('/api/linkedin?light=1');
  $('#tabRefBadge').textContent = status.drafts || '';
}

async function loadReferrals() {
  const data = await api('/api/linkedin');
  liData = data;
  if (!state.settings) state.settings = await api('/api/settings');
  renderLiStatus(data.status);
  renderJobSelect();
  renderDrafts(data);
  renderCampaigns(data);
  renderPipeline(data);
  fillLiForm(data);
}
viewLoaders.referrals = loadReferrals;

async function findReferrers(jobId) {
  if (!jobId) return toast('Choose a job first', 'warn');
  await api('/api/linkedin/find', { job_id: jobId });
  const job = state.jobs.find(j => j.id === jobId);
  toast(`Looking for people at <b>${esc(job?.company || 'the company')}</b> who could refer you. Suggestions appear in Referrals.`, 'ok');
}

function bindReferrals() {
  $('#liToggle').onclick = safe(async () => {
    await api('/api/linkedin/enabled', { enabled: !liData?.status.enabled });
    await loadReferrals();
  });
  $('#liCheck').onclick = safe(async () => {
    await api('/api/linkedin/check', {});
    toast('Checking accepted invitations and replies at the next opportunity (after the current application, if any)', 'ok');
  });
  $('#liSignin').onclick = safe(async () => {
    await api('/api/accounts/open', { site: 'linkedin', clean: true });
    toast('Opening a plain Edge window with your automation profile. Sign in to LinkedIn there, then close it; the login is kept.', 'ok');
  });
  $('#liSelftest').onclick = safe(async () => {
    await api('/api/linkedin/selftest', {});
    toast('Testing how LinkedIn pages are read (one tab, nothing is clicked or sent)…', 'ok');
    await loadReferrals();
  });
  $('#liFindForm').onsubmit = safe(async e => {
    e.preventDefault();
    await findReferrers($('#liJob').value);
    await loadReferrals();
  });
  $('#liDrafts').addEventListener('input', e => { if (e.target.tagName === 'TEXTAREA') e.target.dataset.dirty = '1'; });
  $('#liDrafts').addEventListener('click', safe(async e => {
    const btn = e.target.closest('[data-li-msg]'); if (!btn) return;
    const article = btn.closest('article');
    const action = btn.dataset.liMsg, body = article.querySelector('textarea').value;
    if (action === 'redraft' && article.querySelector('textarea').dataset.dirty
        && !confirm('Regenerate from the template? Your edits to this message will be lost.')) return;
    if (action === 'discard' && !confirm('Discard this message?')) return;
    await api(`/api/linkedin/messages/${article.dataset.msg}/${action}`, ['approve', 'save'].includes(action) ? { body } : {});
    delete article.querySelector('textarea').dataset.dirty;
    liSig.drafts = '';
    toast({ approve: 'Approved: it is sent at the next allowed moment', save: 'Saved', redraft: 'Regenerated', discard: 'Discarded' }[action], 'ok');
    document.activeElement?.blur();
    await loadReferrals();
  }));
  $('#liCampaigns').addEventListener('change', e => {
    if (e.target.dataset.person) liChecks.set(Number(e.target.dataset.person), e.target.checked);
  });
  $('#liCampaigns').addEventListener('click', safe(async e => {
    const btn = e.target.closest('[data-li-camp]'); if (!btn) return;
    const camp = btn.closest('.li-campaign');
    const ids = [...camp.querySelectorAll('input[data-person]:checked')].map(i => Number(i.dataset.person));
    if (btn.dataset.liCamp === 'again') {
      await findReferrers(camp.dataset.job);
    } else {
      if (!ids.length) return toast('Tick at least one person', 'warn');
      if (btn.dataset.liCamp === 'invite') {
        const res = await api('/api/linkedin/invite', { ids });
        toast(`${res.queued} invitation(s) queued (sent at a human pace)${res.drafted ? `; ${res.drafted} existing connection(s) got a message draft` : ''}`, 'ok');
      } else {
        const res = await api('/api/linkedin/skip', { ids });
        toast(`Skipped ${res.skipped}`, 'ok');
      }
      ids.forEach(id => liChecks.delete(id));
    }
    liSig.campaigns = '';
    await loadReferrals();
  }));
  $('#liCampaigns').addEventListener('submit', safe(async e => {
    if (!e.target.classList.contains('li-add')) return;
    e.preventDefault();
    const f = e.target.elements;
    await api('/api/linkedin/people', { job_id: e.target.closest('.li-campaign').dataset.job, url: f.url.value, name: f.name.value,
      headline: f.headline.value });
    toast('Added; tick them and press “Invite selected”', 'ok');
    document.activeElement?.blur();
    liSig.campaigns = '';
    await loadReferrals();
  }));
  $('#liFilters').onclick = e => {
    const chip = e.target.closest('[data-li-filter]'); if (!chip) return;
    state.liFilter = chip.dataset.liFilter;
    if (liData) renderPipeline(liData);
  };
  $('#liPeople').addEventListener('click', safe(async e => {
    const btn = e.target.closest('[data-li-person]'); if (!btn) return;
    const id = Number(btn.closest('tr').dataset.person), action = btn.dataset.liPerson;
    if (action === 'retry') await api('/api/linkedin/invite', { ids: [id] });
    else await api(`/api/linkedin/people/${id}/status`, { status: action });
    liSig.campaigns = liSig.drafts = '';
    await loadReferrals();
  }));
  $('#liTplReset').onclick = () => { if (liData) $('#liForm').elements.template.value = liData.default_template; };
  $('#liForm').onsubmit = safe(async e => {
    e.preventDefault();
    const f = e.target.elements, body = {};
    for (const k of ['per_job', 'daily_invites', 'weekly_invites', 'daily_messages', 'daily_searches', 'min_gap_seconds', 'active_from',
      'active_to', 'check_minutes', 'followup_days', 'auto_find_min_score']) body[k] = Number(f[k].value);
    body.auto_find = f.auto_find.checked;
    body.intro = f.intro.value.trim();
    body.highlights = f.highlights.value.split('\n').map(s => s.trim()).filter(Boolean);
    const template = f.template.value.trim();
    body.template = template === (liData?.default_template || '').trim() ? '' : template;
    const saved = await api('/api/settings', { linkedin: body });
    state.settings = { ...(state.settings || {}), settings: { ...(state.settings?.settings || {}), linkedin: saved.settings.linkedin } };
    toast('LinkedIn settings saved. New drafts use them; use “Regenerate” to refresh an existing draft.', 'ok');
  });
}
