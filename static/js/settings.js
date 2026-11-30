'use strict';
/* Settings tab: AI provider, Gmail, outreach options, accounts (automation browser), scanning. */

const ACCOUNT_STATE = { signed_in: ['Signed in', 'ok'], signed_out: ['Not signed in', 'off'], unknown: ['Open to check', 'unknown'] };

function fillForm(form, values) {
  for (const [k, v] of Object.entries(values || {})) {
    const input = form.elements[k];
    if (!input || input.type === 'password') continue;
    if (input.type === 'checkbox') input.checked = !!v; else input.value = v ?? '';
  }
}

function renderLlmStatus(s) {
  const l = s.llm;
  const usage = l.usage || {};
  $('#llmStatus').innerHTML = (l.configured ? `✅ <b>${esc(l.label)}</b> ready` : `⚠ No API key saved for ${esc(l.label)}`)
    + ` · model: <b>${esc(l.model || 'auto')}</b> · today: ${usage.requests || 0} requests${usage.errors ? `, ${usage.errors} errors` : ''}`
    + (usage.last_error ? `<div class="red small">Last error: ${esc(usage.last_error)}</div>` : '');
  const link = $('#llmKeyLink');
  link.href = l.key_url || '#'; link.hidden = !l.key_url;
  $('#chatMode').textContent = l.configured ? ` · ${l.label}` : ' · basic mode (no AI key)';
}

async function loadSettings() {
  const s = await api('/api/settings');
  state.settings = s;
  const provider = $('#llmProvider');
  provider.innerHTML = Object.entries(s.llm.presets).map(([k, v]) => `<option value="${esc(k)}">${esc(v.label)}</option>`).join('');
  fillForm($('#llmForm'), s.settings.llm);
  renderLlmStatus(s);
  fillForm($('#emailForm'), s.settings.email);
  fillForm($('#outreachForm'), { ...s.settings.outreach, include_remote: (s.settings.outreach.regions || []).includes('Remote') });
  $('#emailStatus').innerHTML = s.email.ready ? '✅ Gmail ready' : s.email.has_password ? 'App Password saved; add your address'
    : 'No App Password saved yet';
  fillForm($('#scanForm'), { poll_enabled: s.settings.poll_enabled, poll_seconds: String(s.settings.poll_seconds) });
  if (!$('#profileForm').contains(document.activeElement)) fillForm($('#profileForm'), s.profile);
  $('#aggToggles').innerHTML = Object.entries(s.settings.aggregators || {}).map(([k, v]) =>
    `<label class="check"><input type="checkbox" data-agg="${esc(k)}" ${v ? 'checked' : ''}> ${esc(sourceLabel(k))}</label>`).join('');
  const src = s.sources || {};
  $('#sourceSummary').textContent = 'Company sources: ' + Object.entries(src).map(([k, v]) => `${sourceLabel(k)}: ${v === true ? 'on' : v === false ? 'off' : v}`).join(' · ');
  await loadAccounts();
}
viewLoaders.settings = loadSettings;

async function loadAccounts() {
  const a = await api('/api/accounts');
  state.signin = a.signin;
  $('#signinBanner').hidden = !a.signin;
  if (a.signin) {
    const name = (a.sites.find(s => s.key === a.signin.site) || {}).name || a.signin.site;
    $('#signinText').textContent = a.signin.external
      ? 'An Edge sign-in window is still open on the automation profile. Finish signing in, then close it (or click Done) — applications wait until it is closed.'
      : a.signin.state === 'open'
        ? `A plain Edge window is open for ${name} sign-in. Sign in, then close that window (or click Done) — applications resume afterwards.`
        : `Opening a plain Edge window for ${name} sign-in (after the current application finishes)…`;
  }
  $('#accounts').innerHTML = a.sites.map(s => {
    const [label, cls] = ACCOUNT_STATE[s.state] || ACCOUNT_STATE.unknown;
    const signedIn = s.state === 'signed_in';
    const tip = [s.note, s.expires ? `Login cookie valid until ${new Date(s.expires).toLocaleDateString()}` : ''].filter(Boolean).join(' · ');
    return `<li title="${esc(tip)}"><span class="acct-dot ${cls}"></span><b>${esc(s.name)}</b><span class="acct-state ${cls}">${label}</span>
      <span class="spacer"></span>
      <button class="btn small ${signedIn ? 'ghost' : 'login'}" data-site="${esc(s.key)}" data-clean="${!signedIn && s.clean ? 1 : 0}" ${a.signin ? 'disabled' : ''}>${signedIn ? 'Open' : 'Sign in'}</button>
      ${!s.clean ? `<button class="btn small ghost" data-site="${esc(s.key)}" data-clean="1" ${a.signin ? 'disabled' : ''} title="Use a plain (non-automated) Edge window on the same profile">⧉</button>` : ''}</li>`;
  }).join('');
  $('#accountsMeta').textContent = a.checked_at
    ? `Checked ${ago(a.checked_at)} from the ${a.source}${a.stale ? ' (browser busy, last known)' : ''}. Saved in ${a.profile}`
    : 'Status appears once the browser profile is readable.';
}

function bindSettings() {
  $('#llmForm').onsubmit = safe(async e => {
    e.preventDefault();
    const f = e.target.elements;
    await api('/api/settings', { llm: { provider: f.provider.value, model: f.model.value.trim(), base_url: f.base_url.value.trim(), rpm: Number(f.rpm.value || 10) } });
    toast('AI provider saved', 'ok');
    await loadSettings();
  });
  $('#llmProvider').onchange = e => {
    const preset = state.settings?.llm.presets[e.target.value];
    if (preset) { $('#llmKeyLink').href = preset.key_url || '#'; $('#llmModel').value = ''; }
  };
  $('#llmKeyForm').onsubmit = safe(async e => {
    e.preventDefault();
    await api('/api/settings/llm-key', { api_key: e.target.elements.api_key.value });
    e.target.reset();
    toast('API key saved (encrypted for your Windows user)', 'ok');
    await loadSettings();
  });
  $('#llmTest').onclick = safe(async () => {
    $('#llmStatus').textContent = 'Testing…';
    try {
      const r = await api('/api/settings/llm-test', {});
      $('#llmModels').innerHTML = (r.models || []).map(m => `<option value="${esc(m)}">`).join('');
      toast(`AI works: model <b>${esc(r.model)}</b> replied “${esc(r.reply)}”`, 'ok');
    } finally { await loadSettings(); }
  });
  $('#emailForm').onsubmit = safe(async e => {
    e.preventDefault();
    const f = e.target.elements;
    await api('/api/settings', { email: { address: f.address.value.trim(), from_name: f.from_name.value.trim(), daily_cap: Number(f.daily_cap.value),
      min_gap_seconds: Number(f.min_gap_seconds.value), signature: f.signature.value } });
    toast('Email settings saved', 'ok');
    await loadSettings();
  });
  $('#emailPassForm').onsubmit = safe(async e => {
    e.preventDefault();
    await api('/api/settings/email-password', { password: e.target.elements.password.value });
    e.target.reset();
    toast('App Password saved (encrypted)', 'ok');
    await loadSettings();
  });
  $('#emailTest').onclick = safe(async () => {
    const r = await api('/api/settings/email-test', {});
    toast(`Gmail connection works for ${esc(r.address)} (SMTP + IMAP)`, 'ok');
  });
  $('#outreachForm').onsubmit = safe(async e => {
    e.preventDefault();
    const f = e.target.elements;
    await api('/api/settings', { outreach: { hiring_only: f.hiring_only.checked, allow_guess: f.allow_guess.checked,
      max_team_size: Number(f.max_team_size.value || 0), regions: f.include_remote.checked ? ['India', 'Remote'] : ['India'] } });
    toast('Outreach options saved', 'ok');
  });
  $('#scanForm').onsubmit = safe(async e => {
    e.preventDefault();
    const f = e.target.elements, aggregators = {};
    $$('#aggToggles [data-agg]').forEach(i => { aggregators[i.dataset.agg] = i.checked; });
    await api('/api/settings', { poll_enabled: f.poll_enabled.checked, poll_seconds: Number(f.poll_seconds.value), aggregators });
    toast('Scanning settings saved', 'ok');
  });
  $('#profileForm').onsubmit = safe(async e => {
    e.preventDefault();
    const profile = {};
    for (const input of e.target.querySelectorAll('input[name]')) profile[input.name] = input.value.trim();
    await api('/api/profile', { profile });
    toast('Profile saved: the next applications use it', 'ok');
  });
  $('#accounts').onclick = e => {
    const btn = e.target.closest('button[data-site]'); if (!btn) return;
    safe(async () => {
      const res = await api('/api/accounts/open', { site: btn.dataset.site, clean: btn.dataset.clean === '1' });
      toast(res.mode === 'clean'
        ? 'Opening a plain Edge window with your saved profile. Sign in there, then close it — the login is kept for automation.'
        : 'Opened in the automation browser. Sign in once; it stays saved in the profile.', 'ok');
      setTimeout(() => loadAccounts().catch(() => {}), 2000);
    })();
  };
  $('#signinDone').onclick = safe(async () => { await api('/api/accounts/done', {}); setTimeout(() => loadAccounts().catch(() => {}), 1500); });
}
