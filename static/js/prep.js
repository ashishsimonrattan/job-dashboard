'use strict';
/* Interview prep tab: interview experiences from LeetCode / Reddit, filtered by company, level, source and text. */

const PREP_VISIT_KEY = 'lazyapply.prepVisit';
const LEVELS = ['SDE1', 'SDE2', 'SDE3', 'New grad', 'Intern', 'Other'];
const prep = { company: '', level: '', source: '', q: '', onlyNew: false, offset: 0, items: [], total: 0, facetsAt: 0 };
let prepSearchTimer = null;

function lastPrepVisit() {
  return localStorage.getItem(PREP_VISIT_KEY) || new Date(Date.now() - 7 * 86400000).toISOString();
}

window.markPrepVisited = () => localStorage.setItem(PREP_VISIT_KEY, new Date().toISOString());

async function loadPrepFacets(force = false) {
  if (!force && Date.now() - prep.facetsAt < 60000) return;
  const f = await api(`/api/experiences/facets?since=${encodeURIComponent(lastPrepVisit())}`);
  prep.facetsAt = Date.now();
  if (!f.available) {
    $('#prepList').innerHTML = '<p class="muted">Interview experiences are not available in this build.</p>';
    return f;
  }
  $('#tabPrepBadge').textContent = f.new ? `${f.new} new` : '';
  const company = $('#prepCompany');
  if (document.activeElement !== company) {
    company.innerHTML = '<option value="">All companies</option>' + f.companies.slice(0, 300)
      .map(([name, n]) => `<option value="${esc(name)}">${esc(name)} (${n})</option>`).join('');
    company.value = prep.company;
  }
  const levels = Object.fromEntries(f.levels || []);
  $('#prepLevels').innerHTML = [['', 'All levels']].concat(LEVELS.map(l => [l, l])).map(([value, label]) =>
    `<button class="chip ${prep.level === value ? 'active' : ''}" data-level="${esc(value)}">${esc(label)}${value && levels[value] ? ` <b>${levels[value]}</b>` : ''}</button>`).join('');
  const source = $('#prepSource');
  source.innerHTML = '<option value="">All sources</option>' + (f.sources || []).map(([s, n]) => `<option value="${esc(s)}">${esc(s)} (${n})</option>`).join('');
  source.value = prep.source;
  const refresh = f.refresh || {};
  $('#prepRefresh').disabled = !!refresh.running;
  $('#prepRefresh').textContent = refresh.running ? 'Fetching…' : '↻ Fetch new experiences';
  return f;
}

function prepCard(x) {
  const isNew = x.first_seen && x.first_seen > lastPrepVisit();
  return `<article class="xp">
    <h4><a href="#" data-exp="${esc(x.id)}">${esc(x.title)}</a>${isNew ? '<span class="newbadge">NEW</span>' : ''}</h4>
    <div class="row">${[x.company, x.level, x.role !== 'SDE' ? x.role : '', x.outcome !== 'unknown' ? x.outcome : '', x.location]
      .filter(Boolean).map(t => `<span class="tag">${esc(t)}</span>`).join('')}
      <span class="muted small">${esc(x.source)} · ${x.posted_at ? ago(x.posted_at) : ''}${x.score != null ? ` · ▲ ${x.score}` : ''}${x.comments ? ` · 💬 ${x.comments}` : ''}</span></div>
    <p class="small">${esc((x.summary || '').slice(0, 320))}${(x.summary || '').length > 320 ? '…' : ''}</p>
    <a class="small" href="${esc(x.url)}" target="_blank" rel="noopener">Original ↗</a>
  </article>`;
}

async function loadPrep(reset = true) {
  const facets = await loadPrepFacets(reset);
  if (facets && facets.available === false) return;
  if (reset) { prep.offset = 0; prep.items = []; }
  const params = new URLSearchParams({ limit: 30, offset: prep.offset });
  if (prep.company) params.set('company', prep.company);
  if (prep.level) params.set('level', prep.level);
  if (prep.source) params.set('source', prep.source);
  if (prep.q) params.set('q', prep.q);
  if (prep.onlyNew) params.set('new_since', lastPrepVisit());
  const res = await api(`/api/experiences?${params}`);
  prep.items = prep.items.concat(res.items || []);
  prep.total = res.total || 0;
  prep.offset = prep.items.length;
  $('#prepList').innerHTML = prep.items.map(prepCard).join('')
    || '<p class="muted">No interview experiences match. Try another company/level, or fetch new ones.</p>';
  $('#prepCount').textContent = `${prep.items.length} of ${prep.total}`;
  $('#prepMore').hidden = prep.items.length >= prep.total;
}
viewLoaders.prep = () => loadPrep(true);

window.openPrepFor = company => {
  prep.company = company; prep.level = prep.level || '';
  showView('prep');
};

function bindPrep() {
  $('#prepCompany').onchange = safe(e => { prep.company = e.target.value; return loadPrep(true); });
  $('#prepSource').onchange = safe(e => { prep.source = e.target.value; return loadPrep(true); });
  $('#prepNew').onchange = safe(e => { prep.onlyNew = e.target.checked; return loadPrep(true); });
  $('#prepLevels').onclick = safe(e => {
    const chip = e.target.closest('[data-level]'); if (!chip) return;
    prep.level = prep.level === chip.dataset.level ? '' : chip.dataset.level;
    return loadPrep(true);
  });
  $('#prepSearch').oninput = e => {
    clearTimeout(prepSearchTimer);
    prepSearchTimer = setTimeout(safe(() => { prep.q = e.target.value.trim(); return loadPrep(true); }), 350);
  };
  $('#prepMore').onclick = safe(() => loadPrep(false));
  $('#prepRefresh').onclick = safe(async () => {
    const r = await api('/api/experiences/refresh', {});
    toast(r.started ? 'Fetching new interview experiences from LeetCode and Reddit…' : 'A fetch is already running', 'ok');
    await loadPrepFacets(true);
  });
}
