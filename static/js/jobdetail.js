'use strict';
/* Job detail drawer: match reasons, questions to answer, screenshot, interview experiences, outreach, timeline. */

async function showDetails(id) {
  const data = await api(`/api/jobs/${encodeURIComponent(id)}`);
  const { job, events, needs = [], experiences = [], experiences_total: expTotal = 0 } = data;
  if (job.status === 'new') api(`/api/jobs/${encodeURIComponent(id)}/seen`, {}).then(loadJobs).catch(() => {});
  const r = (() => { try { return JSON.parse(job.match_reasons || '{}'); } catch { return {}; } })();
  const mode = applyMode(job.ats);
  const modeText = { auto: '⚡ The agent can apply here', maybe: '↗ Listed on an aggregator; the agent follows it to the company form when possible',
    manual: '👤 This portal needs your own account; the agent prepares the résumé and you apply via Open' }[mode];
  const needsForm = needs.length && job.status === 'needs_manual' ? `
    <section class="needs card">
      <h3>The agent needs ${needs.length} answer${needs.length === 1 ? '' : 's'}</h3>
      <p class="muted small">Answers are saved to your answer bank and reused for every future application. Saving re-queues this job.</p>
      <form id="needsForm" data-id="${esc(job.id)}">
        ${needs.map((q, i) => `<label>${esc(q)}<textarea name="a${i}" data-q="${esc(q)}" rows="${/why|describe|tell|explain/i.test(q) ? 3 : 1}"></textarea></label>`).join('')}
        <button class="btn apply">Save answers &amp; retry</button>
      </form>
    </section>` : '';
  const shot = job.screenshot ? `<details class="shot"><summary>Screenshot from the last attempt</summary>
    <img src="/api/shot/${encodeURIComponent(job.id)}?t=${encodeURIComponent(job.updated_at || '')}" alt="Last attempt screenshot"></details>` : '';
  const exp = experiences.length ? `<h3>Interview experiences at ${esc(job.company)}</h3><ul class="list">${experiences.map(x =>
    `<li><a href="#" data-exp="${esc(x.id)}">${esc(x.title)}</a> <span class="muted small">${esc(x.level || '')} · ${esc(x.source)} · ${ago(x.posted_at)}</span></li>`).join('')}</ul>
    <p><a href="#" data-prep-company="${esc(job.company)}">See all ${expTotal || ''} ${esc(job.company)} experiences →</a></p>` : '';
  const ref = data.referrals || { people: [] };
  const refStates = { suggested: 'suggested', invite_queued: 'invite queued', invited: 'invited', connected: 'connected',
    messaged: 'messaged', replied: 'replied', referred: 'referred ✓', skipped: 'skipped', error: 'problem' };
  const referrals = `<h3>Referrals on LinkedIn</h3>
    ${ref.campaign ? `<p class="small muted">${ref.campaign.status === 'done' ? `${ref.people.length} people found` : ref.campaign.status === 'error'
      ? esc(ref.campaign.error || 'Search problem') : ref.campaign.status === 'searching' ? 'Searching LinkedIn…' : 'Waiting to search…'}</p>` : ''}
    ${ref.people.length ? `<ul class="list">${ref.people.slice(0, 8).map(p => `<li><a href="${esc(p.profile_url)}" target="_blank" rel="noopener">${esc(p.name)}</a>
      <span class="muted small">${esc((p.headline || '').slice(0, 80))}</span> <span class="tag">${esc(refStates[p.status] || p.status)}</span></li>`).join('')}</ul>
      <p><a href="#referrals">Manage invites and messages in Referrals →</a></p>`
      : '<p class="muted small">Find people at this company who could refer you (alumni and ex-Amadeus first). You approve every invite and message.</p>'}`;
  const ctc = ctcText(job);
  $('#drawerBody').innerHTML = `
    <h2>${esc(job.title)}</h2>
    <p><b>${esc(job.company)}</b> · ${esc(job.location)} · <span class="pill s-${esc(job.status)}">${esc(STATUS[job.status]?.label || job.status)}</span>
      ${job.match_score != null ? ` · ${scoreBadge(job)}` : ''}
      ${ctc ? ` · ${ctcBadge(job)}` : ' · <span class="muted small">pay not stated</span>'}</p>
    <p class="muted">${esc(job.status_detail || '')}</p>
    <p class="small">${modeText}</p>
    ${needsForm}
    <div class="reasons">
      ${(r.matched || []).map(s => `<span class="tag ok">${esc(s)}</span>`).join('')}
      ${(r.missing || []).map(s => `<span class="tag gap" title="Mentioned in the JD, not on your résumé">${esc(s)}</span>`).join('')}
      ${(r.notes || []).map(s => `<span class="tag">${esc(s)}</span>`).join('')}
    </div>
    <p class="row">
      <a class="btn small" href="${esc(job.url)}" target="_blank" rel="noopener">Job posting ↗</a>
      <button class="btn small" data-detail-act="open">Open in automation browser</button>
      ${job.resume_path ? `<a class="btn small" href="/api/resume/${encodeURIComponent(job.id)}" target="_blank">Tailored résumé (PDF)</a>` : ''}
      <button class="btn small ghost" data-detail-act="preview">Preview CV content</button>
      <button class="btn small" data-detail-act="referrals" title="Find people at this company on LinkedIn who could refer you">🤝 Ask for referrals</button>
      <button class="btn small ghost" data-detail-act="founders" title="Find founders/hiring contacts at this company for a cold email">Find founders</button>
      <button class="btn small ghost" data-detail-act="ask" title="Ask the assistant about this job">Ask assistant</button>
    </p>
    ${job.confirmation ? `<p><b>Confirmation:</b> ${esc(job.confirmation)}</p>` : ''}
    ${shot}
    ${referrals}
    ${exp}
    <h3>Timeline</h3>
    <ul class="activity">${events.map(e => `<li class="${e.level === 'error' ? 'error' : ''}"><time>${ago(e.ts)}</time>${esc(e.message)}</li>`).join('') || '<li class="muted">No events</li>'}</ul>
    <h3>Description</h3>
    <pre>${esc(job.description || 'No description stored (imported from tracker).')}</pre>`;
  $('#drawer').dataset.id = job.id;
  $('#drawer').hidden = false;
}

async function showResumePreview(id) {
  const p = await api(`/api/resume-preview/${encodeURIComponent(id)}`);
  const list = (title, items) => `<div class="resume-skills-section"><h4>${title}</h4><div class="resume-skills-list">
    ${(items || []).map(s => `<span class="skill-tag">${esc(s)}</span>`).join('')}</div></div>`;
  showModal(`<h2>Résumé for ${esc(p.title)}</h2><p class="muted">${esc(p.company)}</p>
    <div class="resume-profile"><b>Profile:</b><br>${esc(String(p.profile).replace(/\\textbf\{([^}]*)\}/g, '$1').replace(/\\%/g, '%'))}</div>
    ${list('Languages', p.skills.languages)}${list('Frameworks &amp; libraries', p.skills.frameworks)}${list('Cloud &amp; tools', p.skills.tools)}
    <p class="muted small">The PDF also reorders and selects experience bullets by relevance to this JD so it fits exactly one page.</p>`);
}

async function showExperience(id) {
  const x = await api(`/api/experiences/${encodeURIComponent(id)}`);
  showModal(`<h2>${esc(x.title)}</h2>
    <p class="row">${[x.company, x.level, x.role, x.outcome !== 'unknown' ? x.outcome : '', x.location].filter(Boolean).map(t => `<span class="tag">${esc(t)}</span>`).join('')}
      <span class="muted small">${esc(x.source)} · ${x.posted_at ? new Date(x.posted_at).toLocaleDateString() : ''}${x.score != null ? ` · ▲ ${x.score}` : ''}</span></p>
    <pre class="exp-content">${esc(x.content || x.summary || '')}</pre>
    <p><a href="${esc(x.url)}" target="_blank" rel="noopener">Open the original post ↗</a></p>`);
}

function bindDetails() {
  $('#drawerClose').onclick = () => { $('#drawer').hidden = true; };
  $('#drawer').addEventListener('click', e => {
    if (e.target.id === 'drawer') { $('#drawer').hidden = true; return; }
    if (e.target.closest('a[href="#referrals"]')) { $('#drawer').hidden = true; return; }
    const id = $('#drawer').dataset.id;
    const act = e.target.closest('[data-detail-act]')?.dataset.detailAct;
    if (act === 'open') safe(rowAction)(id, 'open');
    if (act === 'preview') safe(showResumePreview)(id);
    if (act === 'referrals') safe(async () => { await findReferrers(id); await showDetails(id); })();
    if (act === 'founders') safe(async () => {
      const job = state.jobs.find(j => j.id === id);
      await api('/api/outreach/discover', { company: job.company, job_id: id });
      toast(`Looking for founders at <b>${esc(job.company)}</b>… results appear in Outreach`, 'ok');
    })();
    if (act === 'ask') {
      const job = state.jobs.find(j => j.id === id);
      openChat(`Tell me about [${job.company} - ${job.title}](job:${id}): how well do I fit, what should I highlight, and what's the interview like?`);
    }
  });
  document.addEventListener('click', e => {
    const expLink = e.target.closest('a[data-exp]');
    if (expLink) { e.preventDefault(); safe(showExperience)(expLink.dataset.exp); return; }
    const jobLink = e.target.closest('a[data-job]');
    if (jobLink) { e.preventDefault(); safe(showDetails)(jobLink.dataset.job); return; }
    const prepLink = e.target.closest('a[data-prep-company]');
    if (prepLink) { e.preventDefault(); $('#drawer').hidden = true; window.openPrepFor && window.openPrepFor(prepLink.dataset.prepCompany); }
  });
  $('#drawer').addEventListener('submit', safe(async e => {
    if (e.target.id !== 'needsForm') return;
    e.preventDefault();
    const answers = {};
    e.target.querySelectorAll('textarea[data-q]').forEach(t => { if (t.value.trim()) answers[t.dataset.q] = t.value.trim(); });
    if (!Object.keys(answers).length) return toast('Type at least one answer', 'warn');
    const res = await api(`/api/jobs/${encodeURIComponent(e.target.dataset.id)}/answers`, { answers });
    toast(`Saved ${res.saved.length} answer(s); the job is queued again`, 'ok');
    $('#drawer').hidden = true;
    await loadJobs();
  }));
}
