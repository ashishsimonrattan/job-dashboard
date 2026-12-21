'use strict';
/* Shared helpers, state and navigation for Lazy Apply. Loaded first. */

const STATUS = {
  new:            { label: 'New',          color: 'var(--new)',       hint: 'Just discovered — not reviewed yet' },
  seen:           { label: 'Not applied',  color: 'var(--seen)',      hint: 'Reviewed / imported, not applied' },
  queued:         { label: 'Queued',       color: 'var(--progress)',  hint: 'Waiting for the agent' },
  tailoring:      { label: 'Tailoring CV', color: 'var(--progress)',  hint: 'Building the one-page résumé' },
  applying:       { label: 'Applying…',    color: 'var(--progress)',  hint: 'Filling the form in the browser' },
  login_required: { label: 'Sign-in needed', color: 'var(--login)',   hint: 'The portal wants you to sign in once (Settings → Accounts), then Retry' },
  needs_manual:   { label: 'Needs you',    color: 'var(--manual)',    hint: 'Questions to answer, or a portal that needs your own account' },
  blocked:        { label: 'Blocked',      color: 'var(--blocked)',   hint: 'CAPTCHA / closed posting — open it to finish yourself' },
  failed:         { label: 'Error',        color: 'var(--failed)',    hint: 'Automation failed after retries' },
  submitted:      { label: 'Submitted ✓',  color: 'var(--submitted)', hint: 'The portal confirmed the application' },
  skipped:        { label: 'Skipped',      color: 'var(--skipped-fg)', hint: 'You chose not to apply' },
};
const ACTIVE = ['queued', 'tailoring', 'applying'];
const DONE = ['submitted', 'skipped'];
const HDRS = { 'Content-Type': 'application/json', 'X-Requested-With': 'job-dashboard' };
const SOURCES = {
  google: ['Google', 'Company career sites'], microsoft: ['Microsoft', 'Company career sites'],
  amazon: ['Amazon', 'Company career sites'], greenhouse: ['Greenhouse boards', 'Company career sites'],
  lever: ['Lever boards', 'Company career sites'], ashby: ['Ashby boards', 'Company career sites'],
  workday: ['Workday (big tech)', 'Company career sites'], smartrecruiters: ['SmartRecruiters', 'Company career sites'],
  linkedin: ['LinkedIn', 'Job aggregators'], naukri: ['Naukri', 'Job aggregators'], yc: ['Y Combinator', 'Job aggregators'],
  hirist: ['Hirist', 'Job aggregators'], indeed: ['Indeed', 'Job aggregators'],
  remotive: ['Remotive', 'Remote boards'], himalayas: ['Himalayas', 'Remote boards'], remoteok: ['RemoteOK', 'Remote boards'],
  jobicy: ['Jobicy', 'Remote boards'], weworkremotely: ['We Work Remotely', 'Remote boards'],
  tracker: ['Excel tracker', 'Other'],
};
const SOURCE_GROUPS = ['Company career sites', 'Job aggregators', 'Remote boards', 'Other'];
const AUTO_ATS = ['greenhouse', 'lever', 'ashby', 'workable'];
const MAYBE_ATS = ['linkedin', 'naukri', 'indeed', 'hirist'];
const applyMode = ats => AUTO_ATS.includes(ats) ? 'auto' : MAYBE_ATS.includes(ats) ? 'maybe' : 'manual';
const sourceLabel = s => (SOURCES[s] || [s])[0];

const state = {
  view: 'jobs', jobs: [], selected: new Set(), status: '', sort: { key: 'match_score', dir: -1 }, savedSource: '',
  sourceSig: '', knownIds: null, flash: new Set(), lastFinished: null, prevStatus: {}, settingsLoaded: false,
  signin: null, limit: 150, agent: null, settings: null, chatOpen: false, chatBusy: false,
};

const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, body) {
  const res = await fetch(path, body === undefined ? { headers: HDRS } : { method: 'POST', headers: HDRS, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function ago(iso) {
  if (!iso) return '';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return `${Math.max(0, Math.round(s))}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = msg;
  $('#toasts').append(el);
  setTimeout(() => el.remove(), 7000);
}

function safe(fn) {
  return (...args) => Promise.resolve().then(() => fn(...args)).catch(err => toast(esc(err.message), 'err'));
}

/* Light / dark theme. The <head> script applies the saved choice before the first paint; this keeps the button in sync. */
const THEME_KEY = 'lazyapply.theme';

function applyTheme(theme) {
  const light = theme === 'light';
  if (light) document.documentElement.dataset.theme = 'light';
  else delete document.documentElement.dataset.theme;
  const button = $('#themeToggle');
  if (button) {
    button.textContent = light ? '🌙' : '☀️';
    button.title = `Switch to ${light ? 'dark' : 'light'} theme`;
    button.setAttribute('aria-label', button.title);
    button.setAttribute('aria-pressed', String(light));
  }
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  try { localStorage.setItem(THEME_KEY, next); } catch { /* storage blocked: applies to this page only */ }
  applyTheme(next);
}

/* Minimal, safe markdown: escapes everything first, then adds bold/italics/code/links/lists.
   [text](job:ID) and [text](exp:ID) become in-app links. */
function md(text) {
  const inline = s => esc(s)
    .replace(/\[([^\]]+)\]\((job|exp):([^)\s]+)\)/g, (_, label, kind, id) => `<a href="#" data-${kind}="${id}">${label}</a>`)
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/(^|[\s(])_([^_]+)_(?=[\s).,!?]|$)/g, '$1<i>$2</i>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
  const out = [];
  let list = null;
  for (const raw of String(text || '').split('\n')) {
    const line = raw.trimEnd();
    const item = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (item) { (list = list || []).push(`<li>${inline(item[1])}</li>`); continue; }
    if (list) { out.push(`<ul>${list.join('')}</ul>`); list = null; }
    const heading = line.match(/^#{1,4}\s+(.*)$/);
    if (heading) out.push(`<h4>${inline(heading[1])}</h4>`);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push(`<ul>${list.join('')}</ul>`);
  return out.join('');
}

function showModal(html) {
  $('#modalBody').innerHTML = html;
  $('#modal').showModal();
}

async function confirmDialog(title, text, items = [], okLabel = 'Yes') {
  $('#confirmTitle').textContent = title;
  $('#confirmText').innerHTML = text;
  $('#confirmList').innerHTML = items.map(i => `<li>${esc(i)}</li>`).join('');
  $('#confirmOk').textContent = okLabel;
  const dialog = $('#confirmDialog');
  dialog.showModal();
  const result = await new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue), { once: true }));
  return result === 'ok';
}

const VIEWS = ['jobs', 'agent', 'outreach', 'referrals', 'prep', 'settings'];
const viewLoaders = {};

function showView(name) {
  if (!VIEWS.includes(name)) name = 'jobs';
  const leaving = state.view;
  state.view = name;
  $$('.view').forEach(v => { v.hidden = v.id !== `view-${name}`; });
  $$('#tabs .tab').forEach(t => t.classList.toggle('active', t.dataset.view === name));
  if (location.hash !== `#${name}`) history.replaceState(null, '', `#${name}`);
  if (leaving === 'prep' && name !== 'prep' && window.markPrepVisited) window.markPrepVisited();
  if (viewLoaders[name]) viewLoaders[name]().catch(err => toast(esc(err.message), 'err'));
}
