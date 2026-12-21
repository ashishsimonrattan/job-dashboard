'use strict';
/* Jobs view: filters, status chips, table (paged), selection, row actions, notifications. */

const FILTER_KEY = 'lazyapply.filters.v2';

function beep() {
  try {
    const ctx = new AudioContext(); const o = ctx.createOscillator(); const g = ctx.createGain();
    o.frequency.value = 880; g.gain.value = 0.08; o.connect(g); g.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.25);
  } catch { /* audio blocked until user interacts */ }
}

function notifyNew(newJobs) {
  if (!newJobs.length) return;
  beep();
  const names = newJobs.slice(0, 4).map(j => `${esc(j.company)} — ${esc(j.title)}`).join('<br>');
  toast(`<b>${newJobs.length} new opening${newJobs.length > 1 ? 's' : ''}</b><br>${names}`);
  if ('Notification' in window && Notification.permission === 'granted') {
    const n = new Notification(`${newJobs.length} new job opening${newJobs.length > 1 ? 's' : ''}`, {
      body: newJobs.slice(0, 4).map(j => `${j.company}: ${j.title}`).join('\n'),
    });
    n.onclick = () => { window.focus(); n.close(); };
  }
  document.title = `(${newJobs.length} new) Lazy Apply`;
}

function reasonsOf(j) {
  try { return JSON.parse(j.match_reasons || '{}'); } catch { return {}; }
}

/* Stated pay in LPA (null when the posting doesn't say). */
const ctcOf = j => j.ctc_max ?? j.ctc_min ?? null;

function ctcText(j) {
  const f = v => (v >= 10 ? Math.round(v) : Math.round(v * 10) / 10);
  if (j.ctc_min != null && j.ctc_max != null) return j.ctc_min === j.ctc_max ? `₹${f(j.ctc_min)} L` : `₹${f(j.ctc_min)}–${f(j.ctc_max)} L`;
  if (j.ctc_max != null) return `≤ ₹${f(j.ctc_max)} L`;
  if (j.ctc_min != null) return `₹${f(j.ctc_min)}+ L`;
  return '';
}

function ctcBadge(j) {
  const text = ctcText(j);
  if (!text) return '<span class="muted small" title="Pay not stated in the posting">—</span>';
  const floor = state.minCtc || 0;
  const low = floor && ctcOf(j) < floor;
  return `<span class="ctc ${low ? 'low' : 'ok'}" title="${esc(j.ctc_text || '')}${low ? `\nBelow your ${floor} LPA floor` : ''}">${esc(text)}</span>`;
}

function saveFilters() {
  localStorage.setItem(FILTER_KEY, JSON.stringify({
    status: state.status, source: $('#sourceFilter').value, fit: $('#fitFilter').value, score: $('#scoreFilter').value,
    mode: $('#modeFilter').value, ctc: $('#ctcFilter').value, search: $('#search').value, hideDone: $('#hideDone').checked,
  }));
}

function restoreFilters() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(FILTER_KEY) || '{}'); } catch { /* corrupt entry: use defaults */ }
  state.status = STATUS[saved.status] ? saved.status : '';
  state.savedSource = saved.source || '';
  for (const [sel, value] of [['#fitFilter', saved.fit], ['#scoreFilter', saved.score], ['#modeFilter', saved.mode], ['#ctcFilter', saved.ctc]]) {
    if (value === undefined && sel === '#ctcFilter') continue;  // first visit: keep the 12 LPA default
    const options = [...$(sel).options].map(o => o.value);
    $(sel).value = options.includes(value) ? value : '';
  }
  $('#search').value = saved.search || '';
  $('#hideDone').checked = saved.hideDone !== false;
}

function clearFilters() {
  state.status = ''; state.savedSource = '';
  for (const sel of ['#sourceFilter', '#fitFilter', '#scoreFilter', '#modeFilter', '#ctcFilter', '#search']) $(sel).value = '';
  $('#hideDone').checked = true;
  applyFilters();
}

function applyFilters() {
  state.savedSource = $('#sourceFilter').value;
  state.limit = 150;
  saveFilters();
  renderLegend();
  renderTable();
}

function matchesBase(j) {
  const q = $('#search').value.trim().toLowerCase();
  const src = $('#sourceFilter').value, fit = $('#fitFilter').value, mode = $('#modeFilter').value, ctc = $('#ctcFilter').value;
  const minScore = Number($('#scoreFilter').value || 0);
  if (src && j.source !== src) return false;
  if (fit && j.fit !== fit) return false;
  if (mode && applyMode(j.ats) !== mode) return false;
  if (minScore && (j.match_score || 0) < minScore) return false;
  if (ctc) {
    const stated = ctcOf(j);
    if (ctc.startsWith('s')) { if (stated == null || stated < Number(ctc.slice(1))) return false; }
    else if (stated != null && stated < Number(ctc)) return false;  // undisclosed pay stays visible
  }
  if (q) {
    const r = reasonsOf(j);
    const hay = `${j.company} ${j.title} ${j.location} ${sourceLabel(j.source)} ${(r.matched || []).join(' ')}`.toLowerCase();
    if (!q.split(/\s+/).every(w => hay.includes(w))) return false;
  }
  return true;
}

function matchesStatus(j) {
  if (state.status) return j.status === state.status;
  return !($('#hideDone').checked && DONE.includes(j.status));
}

function renderLegend() {
  const base = state.jobs.filter(matchesBase);
  const counts = {};
  base.forEach(j => { counts[j.status] = (counts[j.status] || 0) + 1; });
  const all = base.filter(j => !($('#hideDone').checked && DONE.includes(j.status))).length;
  $('#legend').innerHTML = `
    <span class="chip ${state.status ? '' : 'active'}" data-status="" title="Every status${$('#hideDone').checked ? ' except submitted / skipped' : ''}">
      <span style="color:var(--text)">All</span><b>${all}</b></span>` +
    Object.entries(STATUS).map(([k, v]) => `
    <span class="chip ${state.status === k ? 'active' : ''}" data-status="${k}" title="${esc(v.hint)}" style="color:${v.color}">
      <span class="dot" style="background:${v.color}"></span><span style="color:var(--text)">${v.label}</span>
      <b>${counts[k] || 0}</b></span>`).join('');
  const hide = $('#hideDone');
  hide.disabled = !!state.status;
  hide.closest('label').title = state.status ? 'Not applied while a single status is selected — pick "All" to use it' : '';
  const login = state.jobs.filter(j => j.status === 'login_required').length;
  $('#retryLogin').hidden = !login;
  $('#retryLogin').textContent = `Retry ${login} sign-in job${login === 1 ? '' : 's'}`;
  $('#tabJobsCount').textContent = state.jobs.filter(j => j.status === 'new').length || '';
}

function renderSourceOptions() {
  const select = $('#sourceFilter');
  const counts = {};
  state.jobs.forEach(j => { counts[j.source] = (counts[j.source] || 0) + 1; });
  const wanted = select.value || state.savedSource;
  if (wanted && !counts[wanted]) counts[wanted] = 0;
  const sig = JSON.stringify(Object.entries(counts).sort());
  if (sig === state.sourceSig || document.activeElement === select) return;
  state.sourceSig = sig;
  const groups = {};
  Object.keys(counts).sort((a, b) => sourceLabel(a).localeCompare(sourceLabel(b))).forEach(s => {
    const group = (SOURCES[s] || [])[1] || 'Other';
    (groups[group] = groups[group] || []).push(`<option value="${esc(s)}">${esc(sourceLabel(s))} (${counts[s]})</option>`);
  });
  select.innerHTML = '<option value="">All sources</option>' + SOURCE_GROUPS.filter(g => groups[g])
    .map(g => `<optgroup label="${esc(g)}">${groups[g].join('')}</optgroup>`).join('');
  select.value = counts[wanted] !== undefined ? wanted : '';
}

function visibleJobs() {
  const { key, dir } = state.sort;
  const order = Object.keys(STATUS);
  const value = j => key === 'status' ? order.indexOf(j.status) : key === 'match_score' ? (j.match_score ?? -1)
    : key === 'ctc' ? (ctcOf(j) ?? -1) : (j[key] || '');
  return state.jobs.filter(j => matchesBase(j) && matchesStatus(j)).sort((a, b) => {
    const av = value(a), bv = value(b);
    return av < bv ? -dir : av > bv ? dir : 0;
  });
}

function scoreBadge(j) {
  if (j.match_score == null) return '<span class="score none" title="Not scored yet">–</span>';
  const r = reasonsOf(j);
  const tip = [`Match ${Math.round(j.match_score)}/100`, r.matched?.length ? `You have: ${r.matched.join(', ')}` : '',
    r.missing?.length ? `Gaps: ${r.missing.join(', ')}` : '', ...(r.notes || [])].filter(Boolean).join('\n');
  const band = j.match_score >= 80 ? 'hi' : j.match_score >= 65 ? 'mid' : 'lo';
  return `<span class="score ${band}" title="${esc(tip)}">${Math.round(j.match_score)}</span>`;
}

function actions(j) {
  const busy = ACTIVE.includes(j.status);
  const out = [];
  if (j.status !== 'submitted') {
    const label = ['needs_manual', 'blocked', 'failed', 'login_required'].includes(j.status) ? 'Retry' : 'Apply';
    out.push(`<button class="btn small apply" data-act="apply" ${busy ? 'disabled' : ''}>${label}</button>`);
  }
  if (j.needs && j.needs !== '[]' && j.status === 'needs_manual')
    out.push(`<button class="btn small warn" data-act="details" title="Answer the questions the agent couldn't">Answer</button>`);
  if (!DONE.includes(j.status) && !busy)
    out.push(`<button class="btn small" data-act="open" title="Open in the automation browser (pre-filled where possible); this tab stays open for you">Open</button>`);
  if (j.resume_path) out.push(`<a class="btn small" href="/api/resume/${encodeURIComponent(j.id)}" target="_blank" title="Tailored résumé">CV</a>`);
  if (j.status !== 'submitted') out.push(`<button class="btn small ghost" data-act="mark" title="I applied myself">Done</button>`);
  if (!DONE.includes(j.status) && !busy) out.push(`<button class="btn small ghost" data-act="skip">Skip</button>`);
  if (j.status === 'skipped') out.push(`<button class="btn small ghost" data-act="reset">Undo</button>`);
  out.push(`<button class="btn small ghost" data-act="details" title="Details, match reasons, interview experiences">⋯</button>`);
  return out.join('');
}

function renderTable() {
  const rows = visibleJobs();
  const shown = rows.slice(0, state.limit);
  $('#jobs tbody').innerHTML = shown.map(j => {
    const st = STATUS[j.status] || { label: j.status };
    const mode = applyMode(j.ats);
    return `<tr class="s-${esc(j.status)} ${state.flash.has(j.id) ? 'flash' : ''}" data-id="${esc(j.id)}">
      <td><input type="checkbox" class="sel" ${state.selected.has(j.id) ? 'checked' : ''} ${j.status === 'submitted' ? 'disabled' : ''}></td>
      <td><span class="pill s-${esc(j.status)}" title="${esc(st.hint)}">${esc(st.label)}</span>
        ${j.status_detail && j.status !== 'new' ? `<div class="detail">${esc(j.status_detail)}</div>` : ''}</td>
      <td>${scoreBadge(j)}</td>
      <td><div class="company">${esc(j.company)}</div><div class="src">${esc(sourceLabel(j.source))}${j.ats && j.ats !== j.source ? ' · ' + esc(j.ats) : ''}
        <span class="mode ${mode}" title="${mode === 'auto' ? 'The agent can apply here' : mode === 'maybe' ? 'Via an aggregator; may lead to an automatable form' : 'Needs your own account; the agent prepares the résumé'}">${mode === 'auto' ? '⚡' : mode === 'maybe' ? '↗' : '👤'}</span></div></td>
      <td class="role"><a href="${esc(j.url)}" target="_blank" rel="noopener">${esc(j.title)}</a>
        ${j.status === 'new' ? '<span class="newbadge">NEW</span>' : ''}</td>
      <td>${esc((j.location || '').slice(0, 70))}</td>
      <td>${ctcBadge(j)}</td>
      <td title="Posted: ${esc(j.posted_at || 'unknown')}\nFirst seen: ${esc(j.first_seen)}">${ago(j.first_seen)}
        ${j.posted_at ? `<div class="src">posted ${ago(j.posted_at)}</div>` : ''}</td>
      <td><div class="actions">${actions(j)}</div></td>
    </tr>`;
  }).join('');
  $('#empty').hidden = rows.length > 0;
  $('#showMore').hidden = rows.length <= state.limit;
  $('#showMore').textContent = `Show ${Math.min(150, rows.length - state.limit)} more (${rows.length - state.limit} hidden)`;
  $('#resultCount').textContent = `Showing ${shown.length} of ${rows.length} (${state.jobs.length} total)`;
  const selectable = rows.filter(j => j.status !== 'submitted');
  const chosen = selectable.filter(j => state.selected.has(j.id));
  $('#applySelected').textContent = `Apply to selected (${chosen.length})`;
  $('#applySelected').disabled = !chosen.length;
  $('#selectAll').checked = selectable.length > 0 && chosen.length === selectable.length;
  $('#selectAll').indeterminate = chosen.length > 0 && chosen.length < selectable.length;
  $$('th[data-sort]').forEach(th => {
    th.classList.toggle('sorted', th.dataset.sort === state.sort.key);
    th.dataset.dir = th.dataset.sort === state.sort.key ? (state.sort.dir > 0 ? '▲' : '▼') : '';
  });
}

function renderSources(report) {
  $('#sources').innerHTML = (report || []).slice().sort((a, b) => (b.error ? 1 : 0) - (a.error ? 1 : 0) || b.found - a.found)
    .map(r => `<li class="${r.error && !r.error.startsWith('rate-limited') ? 'error' : ''}">
      <b>${esc(r.source)}</b> — ${r.error ? esc(r.error) : `${r.found} new · ${r.seconds}s`}</li>`).join('') || '<li class="muted">No scan yet</li>';
}

async function loadJobs(full = false) {
  const incremental = !full && state.syncedAt && state.jobs.length;
  const data = await api('/api/jobs' + (incremental ? `?since=${encodeURIComponent(state.syncedAt)}` : ''));
  state.syncedAt = data.server_time;
  const before = state.knownIds;
  if (data.partial) {
    if (!data.jobs.length) return;
    const index = new Map(state.jobs.map((j, i) => [j.id, i]));
    for (const job of data.jobs) {
      if (index.has(job.id)) state.jobs[index.get(job.id)] = job; else state.jobs.push(job);
    }
  } else {
    state.jobs = data.jobs;
  }
  const changed = data.partial ? data.jobs : state.jobs;
  if (before) {
    const fresh = changed.filter(j => !before.has(j.id) && j.status === 'new');
    fresh.forEach(j => state.flash.add(j.id));
    notifyNew(fresh);
    setTimeout(() => fresh.forEach(j => state.flash.delete(j.id)), 8000);
  }
  for (const j of changed) {
    const prev = state.prevStatus[j.id];
    if (prev && prev !== j.status) {
      if (j.status === 'submitted') toast(`✅ <b>${esc(j.company)}</b> — submitted`, 'ok');
      if (j.status === 'needs_manual') toast(`🟠 <b>${esc(j.company)}</b> needs you: ${esc((j.status_detail || '').slice(0, 140))}`, 'warn');
      if (['blocked', 'failed'].includes(j.status)) toast(`🔴 <b>${esc(j.company)}</b>: ${esc((j.status_detail || '').slice(0, 140))}`, 'err');
    }
    state.prevStatus[j.id] = j.status;
  }
  state.knownIds = new Set(state.jobs.map(j => j.id));
  renderSourceOptions();
  renderLegend();
  renderTable();
  if (state.view === 'agent' && window.renderQueue) window.renderQueue();
}

async function loadActivity() {
  const { events } = await api('/api/events?limit=60');
  $('#activity').innerHTML = events.map(e => `<li class="${e.level === 'error' ? 'error' : ''}">
    <time>${ago(e.ts)}</time><b>${esc(e.company || '')}</b> ${esc(e.message)}</li>`).join('');
}

async function applyJobs(ids) {
  const jobs = ids.map(id => state.jobs.find(j => j.id === id)).filter(Boolean);
  if (!jobs.length) return;
  const ok = await confirmDialog(`Apply to ${jobs.length} job${jobs.length === 1 ? '' : 's'}?`,
    `For each job the agent tailors a one-page résumé and fills the form in a single tab, then closes it. If auto-submit is on and every
     required field is answered it submits; otherwise the job moves to <b class="amber">Needs you</b> with the exact questions.
     CAPTCHAs and sign-ins are never bypassed.`, jobs.map(j => `${j.company} — ${j.title}`), 'Queue them');
  if (!ok) return;
  const res = await api('/api/apply', { ids });
  res.queued.forEach(id => state.selected.delete(id));
  toast(`Queued ${res.queued.length} application${res.queued.length === 1 ? '' : 's'}`
    + (res.paused ? ' — the agent is stopped; press ▶ Start to begin' : ''), res.paused ? 'warn' : 'ok');
  await loadJobs();
}

async function rowAction(id, act) {
  const job = state.jobs.find(j => j.id === id);
  if (act === 'apply') return applyJobs([id]);
  if (act === 'details') return showDetails(id);
  if (act === 'mark') {
    $('#markText').value = '';
    const d = $('#markDialog'); d.showModal();
    const r = await new Promise(res => d.addEventListener('close', () => res(d.returnValue), { once: true }));
    if (r !== 'ok') return;
    const out = await api(`/api/jobs/${encodeURIComponent(id)}/mark-submitted`, { confirmation: $('#markText').value });
    toast(out.warning ? esc(out.warning) : `Marked ${esc(job.company)} as submitted`, out.warning ? 'warn' : 'ok');
  } else if (act === 'open') {
    await api(`/api/jobs/${encodeURIComponent(id)}/open`, {});
    toast(`Opening <b>${esc(job.company)}</b> in the automation browser…`, 'ok');
  } else {
    await api(`/api/jobs/${encodeURIComponent(id)}/${act}`, {});
  }
  await loadJobs();
}

function bindJobs() {
  ['#search', '#sourceFilter', '#fitFilter', '#scoreFilter', '#modeFilter', '#ctcFilter', '#hideDone'].forEach(s => $(s).addEventListener('input', applyFilters));
  $('#sourceFilter').addEventListener('blur', renderSourceOptions);
  $('#clearFilters').onclick = clearFilters;
  $('#legend').onclick = e => {
    const chip = e.target.closest('.chip'); if (!chip) return;
    state.status = state.status === chip.dataset.status ? '' : chip.dataset.status;
    applyFilters();
  };
  $$('th[data-sort]').forEach(th => th.onclick = () => {
    const key = th.dataset.sort;
    state.sort = { key, dir: state.sort.key === key ? -state.sort.dir : (['match_score', 'first_seen', 'ctc'].includes(key) ? -1 : 1) };
    renderTable();
  });
  $('#jobs tbody').addEventListener('click', e => {
    const tr = e.target.closest('tr'); if (!tr) return;
    const id = tr.dataset.id;
    if (e.target.classList.contains('sel')) {
      e.target.checked ? state.selected.add(id) : state.selected.delete(id);
      return renderTable();
    }
    const btn = e.target.closest('button[data-act]');
    if (btn) safe(rowAction)(id, btn.dataset.act);
  });
  $('#selectAll').onchange = e => {
    visibleJobs().forEach(j => { if (j.status !== 'submitted') e.target.checked ? state.selected.add(j.id) : state.selected.delete(j.id); });
    renderTable();
  };
  $('#selectNew').onclick = () => { visibleJobs().filter(j => j.status === 'new').forEach(j => state.selected.add(j.id)); renderTable(); };
  $('#applySelected').onclick = safe(() => applyJobs(visibleJobs().filter(j => j.status !== 'submitted' && state.selected.has(j.id)).map(j => j.id)));
  $('#showMore').onclick = () => { state.limit += 150; renderTable(); };
  $('#retryLogin').onclick = safe(async () => {
    const res = await api('/api/jobs/retry', { status: 'login_required' });
    toast(`Re-queued ${res.queued.length} job(s) that needed a sign-in`, 'ok');
    await loadJobs();
  });
}
