'use strict';
/* Outreach tab: founder discovery, contacts, draft review and per-email approval. */

const CONFIDENCE = {
  verified_site: ['on their site', 'ok', 'Found literally on the company website'],
  role_inbox: ['team inbox', 'mid', 'A shared inbox (founders@ / hello@) found on the website'],
  guessed: ['guessed', 'gap', 'Pattern guess (first@domain); may bounce'],
};
let outreachData = null;

function confBadge(conf) {
  const [label, cls, tip] = CONFIDENCE[conf] || [conf || 'unknown', '', ''];
  return `<span class="tag ${cls}" title="${esc(tip)}">${esc(label)}</span>`;
}

function renderOutreachStatus(s) {
  const d = s.discovery;
  const parts = [
    s.email_ready ? `Sending as <b>${esc(s.address)}</b> · ${s.limits.sent_24h}/${s.limits.daily_cap} sent in the last 24 h`
      : '<b class="amber">Email not set up</b>: add your Gmail address and App Password in Settings (drafting still works)',
    s.ai ? 'AI drafting on' : 'Template drafting (add an AI key in Settings for personal drafts)',
  ];
  if (d.running) parts.push(`<span class="spin inline"></span> Finding founders… ${d.done}/${d.total || '?'} companies, ${d.found} contacts`);
  else if (d.message) parts.push(`${esc(d.message)}${d.errors.length ? ` · ${d.errors.length} issue(s)` : ''}`);
  $('#outreachStatus').innerHTML = parts.join(' · ');
}

function renderContacts() {
  const q = ($('#contactSearch').value || '').toLowerCase();
  const rows = outreachData.contacts.filter(c => !q || `${c.company} ${c.name || ''} ${c.one_liner || ''}`.toLowerCase().includes(q));
  $('#contactCount').textContent = `(${rows.length})`;
  $('#contacts tbody').innerHTML = rows.map(c => `<tr data-id="${c.id}">
      <td><b>${esc(c.company)}</b>${c.website ? ` <a href="${esc(c.website)}" target="_blank" rel="noopener">↗</a>` : ''}
        <div class="src">${esc((c.one_liner || '').slice(0, 90))}</div></td>
      <td>${esc(c.name || '—')}<div class="src">${esc(c.title || '')}${c.linkedin ? ` · <a href="${esc(c.linkedin)}" target="_blank" rel="noopener">LinkedIn</a>` : ''}</div></td>
      <td>${c.email ? `${esc(c.email)}<div>${confBadge(c.email_confidence)}</div>` : '<span class="muted">none found</span>'}</td>
      <td><span class="tag">${esc(c.status)}</span>${c.email_status ? `<div class="src">email: ${esc(c.email_status)}</div>` : ''}</td>
      <td class="actions">
        ${c.email && c.status !== 'do_not_contact' ? '<button class="btn small primary" data-c="draft">Draft email</button>' : ''}
        ${!c.email ? '<button class="btn small" data-c="email">Add email</button>' : ''}
        ${c.status !== 'do_not_contact' ? '<button class="btn small ghost" data-c="dnc" title="Never email this contact">Don’t contact</button>' : ''}
      </td></tr>`).join('') || '<tr><td colspan="5" class="muted">No contacts yet: use “Find founders”.</td></tr>';
}

function renderEmails() {
  const filter = $('#emailFilter').value;
  const rows = outreachData.emails.filter(e => !filter || e.status === filter);
  $('#tabOutreachBadge').textContent = outreachData.emails.filter(e => e.status === 'draft').length || '';
  $('#emailList').innerHTML = rows.map(e => {
    const head = `<div class="email-head"><b>${esc(e.company)}</b> → ${esc(e.contact_name || 'team')} &lt;${esc(e.to_addr)}&gt;
      ${confBadge(e.email_confidence)} <span class="pill email-${esc(e.status)}">${esc(e.status)}</span></div>`;
    if (e.status === 'draft') return `<li class="email" data-id="${e.id}">${head}
      <input class="subject" value="${esc(e.subject)}">
      <textarea class="body" rows="10">${esc(e.body)}</textarea>
      <div class="row">${e.attachment ? `<a class="small" href="/api/outreach/emails/${e.id}/attachment" target="_blank">📎 ${esc(e.attachment.split(/[\\/]/).pop())}</a>` : ''}
        <span class="spacer"></span>
        <button class="btn small" data-e="save">Save</button>
        <button class="btn small ghost" data-e="discard">Discard</button>
        <button class="btn small apply" data-e="send">Approve &amp; send</button></div></li>`;
    const followable = e.status === 'sent' && e.sent_at && (Date.now() - new Date(e.sent_at)) > 4 * 86400000;
    return `<li class="email" data-id="${e.id}">${head}<div class="muted small">${esc(e.subject)} · ${e.sent_at ? `sent ${ago(e.sent_at)}` : `created ${ago(e.created)}`}
      ${e.replied_at ? ` · replied ${ago(e.replied_at)}` : ''}${e.error ? ` · <span class="red">${esc(e.error)}</span>` : ''}</div>
      <details><summary class="small">Show email</summary><pre>${esc(e.body)}</pre></details>
      <div class="row">${followable ? '<button class="btn small" data-e="followup">Draft follow-up</button>' : ''}
        ${e.status === 'failed' ? '<button class="btn small ghost" data-e="discard">Dismiss</button>' : ''}</div></li>`;
  }).join('') || '<li class="muted">No emails yet. Draft one from a contact.</li>';
}

async function loadOutreach() {
  outreachData = await api('/api/outreach');
  renderOutreachStatus(outreachData.status);
  renderContacts();
  renderEmails();
  return outreachData;
}
viewLoaders.outreach = loadOutreach;

function bindOutreach() {
  $('#discoverForm').onsubmit = safe(async e => {
    e.preventDefault();
    await api('/api/outreach/discover', { limit: Number(e.target.elements.limit.value), query: e.target.elements.query.value });
    toast('Finding founders in the background…', 'ok');
    await loadOutreach();
  });
  $('#checkReplies').onclick = safe(async () => {
    const r = await api('/api/outreach/check-replies', {});
    toast(r.skipped ? esc(r.skipped) : `Checked ${r.checked} sent email(s): ${r.replied} replied, ${r.bounced} bounced`, 'ok');
    await loadOutreach();
  });
  $('#contactSearch').oninput = () => outreachData && renderContacts();
  $('#emailFilter').onchange = () => outreachData && renderEmails();
  $('#contacts tbody').onclick = safe(async e => {
    const act = e.target.dataset.c; if (!act) return;
    const id = e.target.closest('tr').dataset.id;
    if (act === 'draft') {
      e.target.disabled = true; e.target.textContent = 'Drafting…';
      const r = await api(`/api/outreach/contacts/${id}/draft`, {});
      toast(r.note ? esc(r.note) : 'Draft ready for your review below', r.note ? 'warn' : 'ok');
      $('#emailFilter').value = 'draft';
    } else if (act === 'email') {
      const email = prompt('Email address for this contact:');
      if (!email) return;
      await api(`/api/outreach/contacts/${id}`, { email: email.trim() });
    } else if (act === 'dnc') {
      await api(`/api/outreach/contacts/${id}`, { status: 'do_not_contact' });
    }
    await loadOutreach();
  });
  $('#emailList').onclick = safe(async e => {
    const act = e.target.dataset.e; if (!act) return;
    const li = e.target.closest('li'); const id = li.dataset.id;
    const email = outreachData.emails.find(x => String(x.id) === id);
    if (act === 'save' || act === 'send') {
      await api(`/api/outreach/emails/${id}`, { subject: li.querySelector('.subject').value, body: li.querySelector('.body').value });
    }
    if (act === 'send') {
      const ok = await confirmDialog('Send this email?', `To <b>${esc(email.contact_name || email.company)}</b> &lt;${esc(email.to_addr)}&gt; at
        <b>${esc(email.company)}</b>, from your Gmail${email.attachment ? ', with your tailored résumé attached' : ''}.`,
        [li.querySelector('.subject').value], 'Send now');
      if (!ok) return;
      await api(`/api/outreach/emails/${id}/send`, { confirm: true });
      toast(`Sent to ${esc(email.to_addr)}`, 'ok');
    } else if (act === 'save') {
      toast('Draft saved', 'ok');
    } else if (act === 'discard') {
      await api(`/api/outreach/emails/${id}/discard`, {});
    } else if (act === 'followup') {
      await api(`/api/outreach/emails/${id}/followup`, {});
      toast('Follow-up drafted for your review', 'ok');
      $('#emailFilter').value = 'draft';
    }
    await loadOutreach();
  });
}
