'use strict';
/* Bootstrap: bindings, global status polling, view routing. Loaded last. */

async function loadStatus() {
  const s = await api('/api/status');
  state.minCtc = s.settings.min_ctc_lpa || 0;
  const btn = $('#refreshBtn');
  btn.querySelector('.spin').hidden = !s.refreshing;
  btn.querySelector('.label').textContent = s.refreshing ? 'Scanning…' : '↻ Refresh';
  btn.disabled = s.refreshing;
  const next = s.settings.poll_enabled ? ` · next scan in ${Math.ceil(s.next_poll_in / 60)} min` : ' · auto-scan off';
  $('#scanState').textContent = s.refreshing ? 'Scanning career sites and job boards…'
    : `Last scan ${s.last_finished ? ago(s.last_finished) : 'never'}${s.last_finished ? ` (${s.last_new.length} new)` : ''}${next}`
      + (s.error ? ` · error: ${s.error}` : '');
  renderAgentBar(s.agent);
  renderSources(s.report);
  if (s.last_finished !== state.lastFinished) {
    state.lastFinished = s.last_finished;
    await loadJobs();
  }
  return s;
}

let ticks = 0;
async function tick() {
  ticks += 1;
  try {
    const s = await loadStatus();
    const busy = s.agent.current || state.jobs.some(j => ACTIVE.includes(j.status));
    if (busy && ticks % 2 === 0) await loadJobs();
    if (state.view === 'jobs' && ticks % 2 === 0) await loadActivity();
    if (state.view === 'agent' && ticks % 3 === 0) window.renderQueue();
    if (state.view === 'outreach' && outreachData?.status?.discovery?.running) await loadOutreach();
    if (state.view === 'referrals' && ticks % 2 === 0) await loadReferrals();
    else if (ticks % 20 === 2) await loadReferralBadge().catch(() => {});
    if ((state.signin || (state.view === 'settings' && ticks % 10 === 0))) await loadAccounts();
    if (ticks % 20 === 1) await loadPrepFacets(true).catch(() => {});
  } catch (err) {
    $('#scanState').textContent = `Server unreachable: ${err.message}`;
  }
}

function bindGlobal() {
  applyTheme(document.documentElement.dataset.theme === 'light' ? 'light' : 'dark');
  $('#themeToggle').onclick = toggleTheme;
  window.addEventListener('storage', e => { if (e.key === THEME_KEY) applyTheme(e.newValue); });  // keep other tabs in sync
  $('#refreshBtn').onclick = safe(async () => { await api('/api/refresh', {}); await loadStatus(); });
  $('#notifyBtn').onclick = safe(async () => {
    if (!('Notification' in window)) return toast('Notifications not supported', 'err');
    const p = await Notification.requestPermission();
    toast(p === 'granted' ? 'Desktop alerts enabled' : 'Alerts blocked by the browser', p === 'granted' ? 'ok' : 'warn');
  });
  $('#tabs').onclick = e => {
    const tab = e.target.closest('.tab'); if (!tab) return;
    e.preventDefault();
    showView(tab.dataset.view);
  };
  window.addEventListener('hashchange', () => showView(location.hash.slice(1)));
  document.addEventListener('visibilitychange', () => { if (!document.hidden) document.title = 'Lazy Apply'; });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if ($('#modal').open) $('#modal').close();
    else if (!$('#drawer').hidden) $('#drawer').hidden = true;
    else if (state.chatOpen) closeChat();
  });
  $('#modal').addEventListener('click', e => { if (e.target === $('#modal')) $('#modal').close(); });  // click on the backdrop
  window.addEventListener('beforeunload', () => { if (state.view === 'prep') window.markPrepVisited(); });
}

restoreFilters();
bindGlobal();
bindJobs();
bindDetails();
bindAgent();
bindOutreach();
bindReferrals();
bindPrep();
bindSettings();
bindChat();
loadJobs().then(() => {
  showView(location.hash.slice(1) || 'jobs');
  return tick();
}).catch(err => toast(esc(err.message), 'err'));
setInterval(tick, 3000);
setInterval(() => loadJobs().catch(() => {}), 15000);
setInterval(() => loadJobs(true).catch(() => {}), 120000);
