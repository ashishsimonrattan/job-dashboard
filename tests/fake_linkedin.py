"""A small fake of the LinkedIn pages the automation uses, for browser tests (no network, nothing real is contacted).

The markup mirrors what the code relies on: roles, aria-labels, LinkedIn's visually-hidden duplicate texts, the
"More" menu, invite/email/limit modals, the messaging overlay, the connections list, the inbox and a multi-step Easy
Apply modal with inline validation. Everything the browser "sends" is recorded on WORLD for assertions.
"""
import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HEAD = ("<!doctype html><html><head><meta charset='utf-8'><title>LinkedIn (fake)</title><style>"
        ".visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}"
        "[hidden]{display:none!important} .block{display:block}</style></head><body>")
POST_JS = ("async function post(path, data){await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},"
           "body:JSON.stringify(data)});}")

PEOPLE = {
    "anand-kumar-123": {"name": "Anand Kumar", "headline": "Senior Software Engineer at FirstWork",
                        "location": "Bengaluru, Karnataka, India", "degree": "2nd", "mode": "direct",
                        "mutual": "Rahul Verma and 11 other mutual connections",
                        "snippet": "Past: Thapar Institute of Engineering and Technology",
                        "experience": "Senior Software Engineer · FirstWork", "education": "Thapar Institute of Engineering and Technology · B.E."},
    "priya-sharma-9": {"name": "Priya Sharma", "headline": "Engineering Manager | Ex-Amadeus", "location": "Bengaluru, Karnataka, India",
                       "degree": "2nd", "mode": "more", "mutual": "3 mutual connections",
                       "snippet": "Past: Software Engineer at Amadeus Software Labs",
                       "experience": "Engineering Manager · FirstWork Software Engineer · Amadeus Software Labs",
                       "education": "Indian Institute of Technology, Delhi · B.Tech"},
    "sneha-r": {"name": "Sneha Reddy", "headline": "Technical Recruiter at FirstWork", "location": "Hyderabad, Telangana, India",
                "degree": "2nd", "mode": "direct", "experience": "Technical Recruiter · FirstWork", "education": "Osmania University"},
    "rahul-hr": {"name": "Rahul Mehta", "headline": "Talent Acquisition Partner at FirstWork", "location": "Mumbai, Maharashtra, India",
                 "degree": "3rd", "mode": "direct"},
    "vikram-intern": {"name": "Vikram Singh", "headline": "Software Engineering Intern at FirstWork", "location": "Bengaluru",
                      "degree": "2nd", "mode": "direct"},
    "deepa-iyer": {"name": "Deepa Iyer", "headline": "Software Engineer II at FirstWork", "location": "Bengaluru, Karnataka, India",
                   "degree": "1st", "mode": "direct", "experience": "Software Engineer II · FirstWork", "education": "PES University"},
    "karan-email": {"name": "Karan Shah", "headline": "Backend Engineer at FirstWork", "location": "Pune, Maharashtra, India",
                    "degree": "3rd", "mode": "email"},
    "meera-pending": {"name": "Meera Nair", "headline": "SDE 2 at FirstWork", "location": "Chennai, Tamil Nadu, India",
                      "degree": "2nd", "mode": "pending"},
    "zoya-k": {"name": "Zoya Khan", "headline": "Staff Engineer at FirstWork", "location": "Bengaluru", "degree": "2nd", "mode": "direct"},
}
ALUMNI = ["anand-kumar-123", "priya-sharma-9"]
ROLES = ["sneha-r", "rahul-hr", "vikram-intern", "deepa-iyer", "karan-email", "meera-pending"]


class World:
    def __init__(self, emails=("someone.else@example.com",)):
        self.requests, self.invites, self.messages, self.applications = [], [], [], []
        self.accepted, self.inbox, self.saved = set(), [], 0
        self.invite_limit = False
        self.emails = list(emails)

    def degree(self, slug):
        return "1st" if slug in self.accepted else PEOPLE[slug]["degree"]


WORLD = World()


def _esc(value):
    return html.escape(str(value or ""), quote=True)


def card(slug):
    p, deg = PEOPLE[slug], WORLD.degree(slug)
    action = (f'<button aria-label="Message {_esc(p["name"])}">Message</button>' if deg == "1st"
              else f'<button aria-label="Invite {_esc(p["name"])} to connect">Connect</button>')
    return f"""<li class="reusable-search__result-container"><div class="entity-result">
      <a href="/in/{slug}?miniProfileUrn=urn%3Ali%3Afs_miniProfile%3AX" aria-hidden="true"><img alt=""></a>
      <div class="entity-result__title-line"><span class="entity-result__title-text">
        <a href="/in/{slug}?miniProfileUrn=urn%3Ali%3Afs_miniProfile%3AX"><span dir="ltr"><span aria-hidden="true">{_esc(p["name"])}</span>
        <span class="visually-hidden">View {_esc(p["name"])}’s profile</span></span></a></span>
        <span class="entity-result__badge"><div><span aria-hidden="true">• {deg}</span><span class="visually-hidden">{deg} degree connection</span></div></span></div>
      <div class="entity-result__primary-subtitle">{_esc(p["headline"])}</div>
      <div class="entity-result__secondary-subtitle">{_esc(p.get("location"))}</div>
      {f'<p class="entity-result__summary">{_esc(p["snippet"])}</p>' if p.get("snippet") else ''}
      {f'<div class="entity-result__insights"><a href="/search/results/people/?facetConnectionOf=x">{_esc(p["mutual"])}</a></div>' if p.get("mutual") else ''}
      <div class="entity-result__actions">{action}</div></div></li>"""


def people_page(query):
    keywords = (query.get("keywords") or [""])[0]
    slugs = ALUMNI if "Thapar" in keywords else ROLES
    promoted = ("<li class='search-reusables__side-panel'><h3>People also searched</h3>"
                "<a href='/in/not-at-firstwork/'><span aria-hidden='true'>Someone Elsewhere</span></a>"
                "<div>Engineer at Another Company</div></li>")
    return (f"{HEAD}<main><h2>People</h2><ul class='reusable-search__entity-result-list'>{''.join(card(s) for s in slugs)}"
            f"{promoted}</ul></main></body></html>")


def profile_page(slug):
    p, deg = PEOPLE[slug], WORLD.degree(slug)
    name = _esc(p["name"])
    if deg == "1st":
        actions = (f'<button aria-label="Message {name}" onclick="openMsg()">Message</button>'
                   '<button aria-label="More actions" onclick="toggleMore()">More</button>'
                   '<div id="more" hidden><div role="button" tabindex="0" aria-label="Remove your connection">Remove connection</div></div>')
    elif p["mode"] == "pending" or slug in WORLD.invites:
        actions = f'<button aria-label="Pending, click to withdraw invitation sent to {name}">Pending</button>'
    elif p["mode"] == "more":
        actions = (f'<button aria-label="Follow {name}">Follow</button><button aria-label="More actions" onclick="toggleMore()">More</button>'
                   f'<div id="more" hidden><div role="button" tabindex="0" aria-label="Invite {name} to connect" '
                   f'onclick="toggleMore();openInvite()"><span>Connect</span></div></div>')
    else:
        actions = (f'<button aria-label="Invite {name} to connect" onclick="openInvite()">Connect</button>'
                   '<button aria-label="More actions" onclick="toggleMore()">More</button><div id="more" hidden></div>')
    data = json.dumps({"slug": slug, "name": p["name"], "mode": p["mode"], "limit": WORLD.invite_limit})
    return f"""{HEAD}<main>
  <section class="artdeco-card"><div><h1>{name}</h1><div class="text-body-medium">{_esc(p["headline"])}</div>
    <span class="text-body-small">{_esc(p.get("location"))}</span> <span class="dist-value">· {deg}</span>
    <div id="actions" class="pvs-profile-actions">{actions}</div></div></section>
  <section><div id="experience"></div><h2>Experience</h2><p>{_esc(p.get("experience"))}</p></section>
  <section><div id="education"></div><h2>Education</h2><p>{_esc(p.get("education"))}</p></section>
</main>
<aside><section><h2>People also viewed</h2><button aria-label="Invite Someone Else to connect">Connect</button></section></aside>
<div id="invite" role="dialog" hidden><h2>Add a note to your invitation?</h2>
  <button aria-label="Add a note">Add a note</button><button aria-label="Send without a note" onclick="sendInvite()">Send without a note</button>
  <button aria-label="Dismiss" onclick="show('invite',false)">×</button></div>
<div id="email" role="dialog" hidden><p>To verify this member knows you, please enter their email to connect.</p><input type="email">
  <button aria-label="Send invitation">Send</button><button aria-label="Dismiss" onclick="show('email',false)">×</button></div>
<div id="limit" role="dialog" hidden><h2>You’ve reached the weekly invitation limit</h2><button aria-label="Got it" onclick="show('limit',false)">Got it</button></div>
<div id="bubble" class="msg-overlay-conversation-bubble" hidden>
  <ul id="thread" class="msg-s-message-list-content"></ul>
  <div id="editor" class="msg-form__contenteditable" contenteditable="true" role="textbox" aria-label="Write a message…"></div>
  <button id="send" class="msg-form__send-button" type="submit" disabled onclick="sendMsg()">Send</button>
  <button aria-label="Close your conversation with {name}" onclick="show('bubble',false)">×</button></div>
<script>
const D = {data}; {POST_JS}
function show(id, on) {{ document.getElementById(id).hidden = !on; }}
function toggleMore() {{ const m = document.getElementById('more'); m.hidden = !m.hidden; }}
function openInvite() {{ if (D.limit) return show('limit', true); if (D.mode === 'email') return show('email', true); show('invite', true); }}
async function sendInvite() {{
  await post('/api/invite', {{slug: D.slug}}); show('invite', false);
  document.getElementById('actions').innerHTML = '<button aria-label="Pending, click to withdraw invitation sent to ' + D.name + '">Pending</button>';
}}
function openMsg() {{ show('bubble', true); document.getElementById('editor').focus(); }}
document.addEventListener('input', e => {{ if (e.target.id === 'editor') document.getElementById('send').disabled = !e.target.innerText.trim(); }});
async function sendMsg() {{
  const ed = document.getElementById('editor'), text = ed.innerText;
  await post('/api/message', {{slug: D.slug, text}});
  const li = document.createElement('li'); li.className = 'msg-s-event-listitem';
  const body = document.createElement('p'); body.className = 'msg-s-event-listitem__body'; body.textContent = text; li.append(body);
  document.getElementById('thread').append(li); ed.innerHTML = ''; document.getElementById('send').disabled = true;
}}
</script></body></html>"""


def connections_page():
    cards = "".join(
        f'<li class="mn-connection-card"><a class="mn-connection-card__link" href="/in/{slug}/">'
        f'<span class="mn-connection-card__name block">{_esc(PEOPLE[slug]["name"])}</span>'
        f'<span class="mn-connection-card__occupation block">{_esc(PEOPLE[slug]["headline"])}</span></a>'
        f'<time>Connected 1 hour ago</time><button aria-label="Send a message to {_esc(PEOPLE[slug]["name"])}">Message</button></li>'
        for slug in sorted(WORLD.accepted))
    return f"{HEAD}<main><section><h1>Connections</h1><ul>{cards}</ul></section></main></body></html>"


def inbox_page():
    items = "".join(
        f'<li class="msg-conversation-listitem"><a href="/messaging/thread/{i}/">'
        f'<h3 class="msg-conversation-listitem__participant-names">{_esc(name)}</h3>'
        f'<p class="msg-conversation-card__message-snippet">{_esc(snippet)}</p></a></li>'
        for i, (name, snippet) in enumerate(WORLD.inbox))
    return f"{HEAD}<main><ul class='msg-conversations-container__conversations-list'>{items}</ul></main></body></html>"


def _field(inner):
    return f'<div class="fb-form-element">{inner}</div>'


def _twice(text):
    return f'<span aria-hidden="true">{text}</span><span class="visually-hidden">{text}</span>'


def easy_apply_page():
    emails = "".join(f"<option>{_esc(e)}</option>" for e in WORLD.emails)
    return f"""{HEAD}<main>
  <div class="job-details-jobs-unified-top-card"><h1>Software Engineer</h1><div>FirstWork · Bengaluru, Karnataka, India</div>
    <button class="jobs-apply-button" aria-label="Easy Apply to Software Engineer at FirstWork" onclick="openEA()"><span>Easy Apply</span></button></div>
  <div class="jobs-description"><p>Build AI-powered products end to end with Go, Kafka and Kubernetes.</p></div></main>
<div id="ea" class="jobs-easy-apply-modal" role="dialog" hidden><h2>Apply to FirstWork</h2>
  <div data-step="0"><h3>Contact info</h3>
    {_field('<label for="ea-email">' + _twice('Email address') + '</label><select id="ea-email" required><option>Select an option</option>' + emails + '</select>')}
    {_field('<label for="ea-cc">' + _twice('Phone country code') + '</label><select id="ea-cc" required><option>Select an option</option><option>United States (+1)</option><option>India (+91)</option></select>')}
    {_field('<label for="ea-phone">Mobile phone number</label><input id="ea-phone" type="text" required>')}
    <button aria-label="Continue to next step" onclick="next()">Next</button></div>
  <div data-step="1" hidden><h3>Resume</h3>
    {_field('<label for="jobs-document-upload-file-input-upload-resume">Upload resume</label><input type="file" id="jobs-document-upload-file-input-upload-resume" name="file" style="display:none" required>')}
    <button aria-label="Continue to next step" onclick="next()">Next</button></div>
  <div data-step="2" hidden><h3>Additional questions</h3>
    {_field('<label for="ea-yrs-go">How many years of work experience do you have with Go?</label><input id="ea-yrs-go" type="text" data-numeric="1" required>')}
    {_field('<label for="ea-yrs-ruby">How many years of work experience do you have with Ruby?</label><input id="ea-yrs-ruby" type="text" data-numeric="1" required>')}
    <fieldset class="fb-form-element"><legend>{_twice('Are you comfortable working from our Bengaluru office?')}</legend>
      <input type="radio" id="ea-office-yes" name="office" value="Yes" required><label for="ea-office-yes">Yes</label>
      <input type="radio" id="ea-office-no" name="office" value="No"><label for="ea-office-no">No</label></fieldset>
    {_field('<label for="ea-auth">Are you legally authorized to work in India?</label><select id="ea-auth" required><option>Select an option</option><option>Yes</option><option>No</option></select>')}
    <button aria-label="Review your application" onclick="next()">Review</button></div>
  <div data-step="3" hidden><h3>Review your application</h3>
    <input type="checkbox" id="follow-company-checkbox" checked><label for="follow-company-checkbox">Follow FirstWork to stay up to date with their page.</label>
    <button aria-label="Submit application" onclick="submitApp()">Submit application</button></div>
  <div data-step="4" hidden><h3>Your application was sent to FirstWork!</h3>
    <button aria-label="Done" onclick="document.getElementById('ea').hidden = true">Done</button></div>
  <button aria-label="Dismiss" onclick="show('save-dlg', true)">×</button>
</div>
<div id="save-dlg" role="alertdialog" hidden><h2>Save this application?</h2>
  <button onclick="show('save-dlg', false); show('ea', false)">Discard</button><button onclick="saveEA()">Save</button></div>
<script>
{POST_JS}
let cur = 0;
function show(id, on) {{ document.getElementById(id).hidden = !on; }}
function showStep(i) {{ document.querySelectorAll('[data-step]').forEach(s => {{ s.hidden = Number(s.dataset.step) !== i; }}); cur = i; }}
function openEA() {{ show('ea', true); showStep(0); }}
function validStep(i) {{
  const step = document.querySelector('[data-step="' + i + '"]');
  step.querySelectorAll('.artdeco-inline-feedback--error').forEach(e => e.remove());
  let ok = true; const seen = new Set();
  step.querySelectorAll('[required]').forEach(el => {{
    if (el.type === 'radio') {{ if (seen.has(el.name)) return; seen.add(el.name); }}
    let bad, msg = 'Please enter a valid answer';
    if (el.type === 'radio') bad = !step.querySelector('input[name="' + el.name + '"]:checked');
    else if (el.tagName === 'SELECT') bad = /^select an option$/i.test(el.value);
    else if (el.type === 'file') bad = !el.files.length;
    else bad = !el.value.trim();
    if (!bad && el.dataset.numeric && !/^\\d{{1,2}}$/.test(el.value.trim())) {{ bad = true; msg = 'Enter a whole number between 0 and 99'; }}
    if (bad) {{ ok = false; const err = document.createElement('div'); err.className = 'artdeco-inline-feedback--error';
      err.textContent = msg; (el.closest('.fb-form-element') || el.parentElement).append(err); }}
  }});
  return ok;
}}
function next() {{ if (validStep(cur)) showStep(cur + 1); }}
async function submitApp() {{
  const v = id => {{ const el = document.getElementById(id); return el.type === 'file' ? el.files.length : el.value; }};
  const office = document.querySelector('input[name="office"]:checked');
  await post('/api/apply', {{email: v('ea-email'), cc: v('ea-cc'), phone: v('ea-phone'),
    resume: v('jobs-document-upload-file-input-upload-resume'), yrs_go: v('ea-yrs-go'), yrs_ruby: v('ea-yrs-ruby'),
    office: office && office.value, auth: v('ea-auth'), follow: document.getElementById('follow-company-checkbox').checked}});
  showStep(4);
}}
async function saveEA() {{ await post('/api/saved', {{}}); show('save-dlg', false); show('ea', false); }}
</script></body></html>"""


def applied_page():
    return (f"{HEAD}<main><div class='job-details-jobs-unified-top-card'><h1>Backend Engineer</h1><div>FirstWork</div>"
            "<span>Applied 3 days ago</span><a href='#'>See application</a></div></main></body></html>")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body, status=200, content_type="text/html; charset=utf-8", headers=None):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        query, path = parse_qs(url.query), url.path
        WORLD.requests.append(self.path)
        if path.startswith("/search/results/companies"):
            body = (f"{HEAD}<main><ul>"
                    "<li><a href='/company/firstworks-staffing/'><img alt=''></a><a href='/company/firstworks-staffing/'>"
                    "<span aria-hidden='true'>FirstWorks Staffing</span></a><div>Staffing · Delhi</div></li>"
                    "<li><a href='/company/firstwork-ai/'><img alt=''></a><a href='/company/firstwork-ai/'>"
                    "<span aria-hidden='true'>FirstWork</span></a><div>Software Development · Bengaluru</div></li>"
                    "</ul></main></body></html>")
        elif path.startswith("/company/firstwork-ai"):
            body = (f"{HEAD}<main><h1>FirstWork</h1><a href='/search/results/people/?currentCompany=%5B%2212345%22%5D"
                    "&origin=COMPANY_PAGE_CANNED_SEARCH'>See all 120 employees on LinkedIn</a></main></body></html>")
        elif path.startswith("/search/results/people"):
            body = people_page(query)
        elif path.startswith("/in/signed-out"):
            return self._send("", 302, headers={"Location": "/login?session_redirect=x"})
        elif path.startswith("/in/"):
            slug = path.split("/")[2]
            if slug not in PEOPLE:
                return self._send("not found", 404)
            body = profile_page(slug)
        elif path.startswith("/mynetwork/invite-connect/connections"):
            body = connections_page()
        elif path.startswith("/messaging"):
            body = inbox_page()
        elif path.startswith("/jobs/view/4001"):
            body = easy_apply_page()
        elif path.startswith("/jobs/view/4002"):
            body = applied_page()
        elif path.startswith("/login"):
            body = f"{HEAD}<main><h1>Sign in</h1><input type='password'></main></body></html>"
        else:
            return self._send("not found", 404)
        self._send(body)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        path = urlparse(self.path).path
        if path == "/api/invite":
            WORLD.invites.append(data["slug"])
        elif path == "/api/message":
            WORLD.messages.append((data["slug"], data["text"]))
        elif path == "/api/apply":
            WORLD.applications.append(data)
        elif path == "/api/saved":
            WORLD.saved += 1
        self._send('{"ok": true}', content_type="application/json")


def start():
    """Start the fake on a free port. Returns (server, base_url)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
