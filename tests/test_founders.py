import base64
import html
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobapp import founders  # noqa: E402
from jobapp.founders import Page  # noqa: E402

DOMAIN = "acmerobotics.dev"


def cf_encode(email, key=0x5A):
    """Cloudflare's email-protection encoding (first byte = XOR key)."""
    return f"{key:02x}" + "".join(f"{ord(ch) ^ key:02x}" for ch in email)


def bing_redirect(url):
    encoded = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    return f"https://www.bing.com/ck/a?!&amp;&amp;p=abc123&amp;ptn=3&amp;u=a1{encoded}&amp;ntb=1"


SITE_HTML = f"""<html><head><meta charset="utf-8">
<script type="application/ld+json">{{"@type":"Organization","email":"hello\\u0040{DOMAIN}"}}</script></head>
<body>
<a href="mailto:Jane.Doe@AcmeRobotics.dev?subject=Hi%20there">Email Jane</a>
<a href="mailto:careers%40{DOMAIN}">Careers</a>
<p>Founders: rahul [at] acmerobotics [dot] dev</p>
<p>Press: press(at)acmerobotics(dot)dev</p>
<p>Write to priya at acmerobotics dot dev for partnerships.</p>
<p>Questions? SUPPORT AT ACMEROBOTICS DOT DEV</p>
<a href="/cdn-cgi/l/email-protection#{cf_encode('founders@' + DOMAIN)}">[email&#160;protected]</a>
<span class="__cf_email__" data-cfemail="{cf_encode('meera@' + DOMAIN, 0x21)}">[email&#160;protected]</span>
<p>Ping amit&#64;{DOMAIN} or Privacy: privacy@{DOMAIN}</p>
<p>Our investor partner@sequoia.com, personal rahul.k@gmail.com</p>
<p>Template: you@example.com, name@company.com, jane@yourcompany.com</p>
<img src="/img/logo@2x.png"><img srcset="/img/hero@3x.webp 3x">
<script>Sentry.init({{dsn:"https://0123456789abcdef0123456789abcdef@o12345.ingest.sentry.io/678"}});
var deps = "react-dom@18.2.0 lodash@4.17.21";</script>
<p>noreply@{DOMAIN}, no-reply@{DOMAIN}, mailer-daemon@{DOMAIN}</p>
<p>Look at acme dot com for more.</p>
<p>FIND US AT ACMEROBOTICS.DEV</p>
<form><input type="email" placeholder="ravi.k@{DOMAIN}"></form>
</body></html>"""

DDG_HTML = """<div id="links" class="results">
<div class="result results_links results_links_deep result--ad ">
  <div class="links_main links_deep result__body">
    <h2 class="result__title"><a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad_domain=ads.example&amp;u3=x">Sponsored thing</a></h2>
    <a class="result__snippet" href="https://duckduckgo.com/y.js?x">Buy now</a>
  </div>
</div>
<div class="result results_links results_links_deep web-result ">
  <div class="links_main links_deep result__body">
    <h2 class="result__title">
      <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fin.linkedin.com%2Fin%2Fjane%2Ddoe%2D12ab&amp;rut=f00">Jane Doe - Co-Founder &amp; CTO - Acme Robotics | LinkedIn</a>
    </h2>
    <div class="result__extras"><div class="result__extras__url"><a class="result__url" href="x">in.linkedin.com/in/jane-doe-12ab</a></div></div>
    <a class="result__snippet" href="//duckduckgo.com/l/?uddg=x">Co-Founder &amp; CTO at <b>Acme Robotics</b> · Experience: Acme Robotics</a>
  </div>
</div>
<div class="result results_links results_links_deep web-result ">
  <div class="links_main links_deep result__body">
    <h2 class="result__title"><a class="result__a" rel="nofollow" href="https://acmerobotics.dev/about">About us - Acme Robotics</a></h2>
    <a class="result__snippet" href="https://acmerobotics.dev/about">Acme Robotics was founded in 2023.</a>
  </div>
</div>
</div>"""

BING_HTML = f"""<ol id="b_results">
<li class="b_algo" data-id iid=SERP.5316><div class="b_tpcn"><a class="tilk" href="{bing_redirect('https://www.linkedin.com/in/rahulverma')}"><div class="tptt">LinkedIn</div></a></div>
<h2><a target="_blank" href="{bing_redirect('https://www.linkedin.com/in/rahulverma')}" h="ID=SERP,5146.2">Rahul Verma – Acme Robotics | LinkedIn</a></h2>
<div class="b_caption"><p class="b_lineclamp2">Co-founder at Acme Robotics · Experience: <strong>Acme Robotics</strong> · Education: IIT Delhi</p></div></li>
<li class="b_algo"><h2><a href="https://acmerobotics.dev/team">Team - Acme Robotics</a></h2><div class="b_caption"><p>Meet the team.</p></div></li>
</ol>"""

YAHOO_HTML = """<ol class="searchCenterMiddle"><li><div class="dd fst algo algo-sr relsrch Sr" data-yga='{"x":1}'><div class="compTitle options-toggle"><a class="d-ib va-top" target="_blank" referrerpolicy="origin" href="https://r.search.yahoo.com/_ylt=AwrA;_ylu=Y29sbw--/RV=2/RE=1797269613/RO=10/RU=https%3a%2f%2fwww.linkedin.com%2fin%2fpranay01/RK=2/RS=eL.646Q-"><div class="d-ib p-abs t-0"><div class="thmb algo-favicon bd-1"><img src="https://s.yimg.com/x.png"/></div><span class="d-ib va-mid"><span class="fc-141414 d-b">LinkedIn</span>https://www.linkedin.com › in › pranay01</span></div><h3 style="display:block" class="title fc-2015C2-imp"><span class="d-b fz-20">Pranay Prateek - SigNoz | LinkedIn</span></h3></a></div><div class="compText aAbs"><p class="fc-dustygray fz-14">Co-founder at <b>SigNoz</b> · Experience: SigNoz · Education: IIT Madras</p></div></div></li>
<li><div class="dd algo algo-sr relsrch richAlgo" data-yga='{"x":2}'><div class="compTitle"><a href="https://r.search.yahoo.com/_ylt=Q;_ylu=Q--/RV=2/RE=1/RO=10/RU=https%3a%2f%2fsignoz.io%2fabout%2f/RK=2/RS=Q-"><h3 class="title"><span>About - SigNoz</span></h3></a></div><div class="compText aAbs"><p>SigNoz is an open source observability platform.</p></div></div></li></ol>"""


def secured_key(params):
    return base64.b64encode(("ab12" * 16 + params).encode()).decode()


class FakeResponse:
    def __init__(self, status, url, body=b"", headers=None):
        self.status_code, self.url, self.body = status, url, body
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}

    def iter_content(self, size):
        yield self.body

    def close(self):
        pass


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kwargs):
        self.calls.append(url)
        return self.responses.pop(0)


class Base(unittest.TestCase):
    def setUp(self):
        founders._env_ready = True          # offline: skip setup_environment()
        founders._cache.clear()
        founders._engine_block.clear()
        founders._next_slot.clear()


class DomainTests(Base):
    def test_registrable_domains(self):
        cases = {
            "https://www.acme.com/about?x=1": "acme.com", "http://acme.co.in": "acme.co.in",
            "https://app.acme.co.uk/login": "acme.co.uk", "acme.io:8080/path": "acme.io",
            "https://acme.vercel.app/": "acme.vercel.app", "WWW.Acme.AI": "acme.ai",
            "jane@mail.acme.io": "acme.io", "//cdn.acme.dev/x.js": "acme.dev",
        }
        for url, expected in cases.items():
            self.assertEqual(founders.domain_from_url(url), expected, url)

    def test_unusable_hosts(self):
        for url in ("", None, "localhost", "http://192.168.0.1/", "not a url at all"):
            self.assertIsNone(founders.domain_from_url(url), url)

    def test_company_from_algolia_hit(self):
        company = founders._company_from_hit({
            "name": "Acme Robotics", "slug": "acme-robotics", "website": "https://www.acmerobotics.dev/",
            "one_liner": "Robots", "batch": "Winter 2025", "team_size": 12, "regions": ["India", "Remote"],
            "all_locations": "Bengaluru, KA, India", "isHiring": True, "industries": ["B2B"], "tags": ["AI"]})
        self.assertEqual(company["domain"], DOMAIN)
        self.assertEqual(company["yc_url"], "https://www.ycombinator.com/companies/acme-robotics")
        self.assertTrue(company["is_hiring"])
        self.assertEqual(company["location"], "Bengaluru, KA, India")


class EmailExtractionTests(Base):
    def test_extraction_obfuscation_and_junk(self):
        found = dict(founders._extract_emails(SITE_HTML))
        company = {email: method for email, method in found.items()
                   if founders._domain_belongs(email.split("@")[1], {DOMAIN})}
        self.assertEqual(company, {
            "hello@acmerobotics.dev": "text", "jane.doe@acmerobotics.dev": "mailto",
            "careers@acmerobotics.dev": "mailto", "rahul@acmerobotics.dev": "obfuscated",
            "press@acmerobotics.dev": "obfuscated", "priya@acmerobotics.dev": "obfuscated",
            "support@acmerobotics.dev": "obfuscated", "founders@acmerobotics.dev": "cloudflare",
            "meera@acmerobotics.dev": "cloudflare", "amit@acmerobotics.dev": "text",
            "privacy@acmerobotics.dev": "text"})
        for junk in ("you@example.com", "name@company.com", "jane@yourcompany.com", "logo@2x.png",
                     "hero@3x.webp", "noreply@acmerobotics.dev", "no-reply@acmerobotics.dev",
                     "mailer-daemon@acmerobotics.dev", "react-dom@18.2.0", "look@acme.com",
                     "ravi.k@acmerobotics.dev", "us@acmerobotics.dev"):
            self.assertNotIn(junk, found)
        self.assertFalse(any("sentry" in email for email in found))

    def test_normalize_email(self):
        self.assertEqual(founders._normalize_email(" <Jane.Doe@Acme.IO>. "), "jane.doe@acme.io")
        self.assertEqual(founders._normalize_email("mailto:hi@acme.io"), "hi@acme.io")
        for bad in ("logo@2x.png", "a..b@acme.io", "deadbeefdeadbeef00@acme.io", "9876543210@acme.io",
                    "noreply-alerts@acme.io", "user@example.com", "x@sentry.io", "plainword"):
            self.assertIsNone(founders._normalize_email(bad), bad)

    def test_company_domain_rules(self):
        allowed = {"acme.io"}
        self.assertTrue(founders._domain_belongs("acme.io", allowed))
        self.assertTrue(founders._domain_belongs("mail.acme.io", allowed))
        self.assertTrue(founders._domain_belongs("acme.ai", allowed))          # same brand, other TLD
        self.assertTrue(founders._domain_belongs("getacme.com", allowed))
        self.assertFalse(founders._domain_belongs("gmail.com", allowed))
        self.assertFalse(founders._domain_belongs("partner.com", allowed))

    def test_kinds_and_role_ranking(self):
        self.assertEqual(founders._email_kind("jane.doe@acme.io"), "personal")
        for role in ("founders@acme.io", "hello@acme.io", "careers.india@acme.io", "hr-team@acme.io",
                     "contact-us@acme.io", "jobs+eng@acme.io", "privacy@acme.io"):
            self.assertEqual(founders._email_kind(role), "role", role)
        self.assertLess(founders._role_rank("founders@acme.io"), founders._role_rank("careers@acme.io"))
        self.assertLess(founders._role_rank("careers@acme.io"), founders._role_rank("hello@acme.io"))
        self.assertLess(founders._role_rank("hello@acme.io"), founders._role_rank("support@acme.io"))
        self.assertIsNone(founders._role_rank("privacy@acme.io"))
        self.assertIsNone(founders._role_rank("legal@acme.io"))

    def test_cloudflare_decoding(self):
        self.assertEqual(founders._cf_decode(cf_encode("jane@acme.io")), "jane@acme.io")
        self.assertEqual(founders._cf_decode("zz"), "")

    def test_framework_keys_are_not_emails(self):
        rsc = '["$","a","1-hello@acme.io",{"href":"mailto:hello@acme.io"}],["$","a","5-hello@acme.io",{}]'
        self.assertEqual(founders._extract_emails(rsc), [("hello@acme.io", "mailto")])
        self.assertEqual(founders._extract_emails("Write to 2-ravi@acme.io"), [("2-ravi@acme.io", "text")])


class SiteCrawlTests(Base):
    def test_site_emails_crawls_likely_pages_only(self):
        home = (f'<html><body><a href="/about-us">About</a><a href="/team">Our Team</a>'
                f'<a href="/blog/about-our-team-culture">Blog post</a><a href="https://jobs.lever.co/acme">Jobs</a>'
                f'<a href="https://www.linkedin.com/company/acme">LinkedIn</a><a href="/pricing">Pricing</a>'
                f'<a href="/logo.png">x</a><p>hello@{DOMAIN}</p></body></html>')
        pages = {
            f"https://{DOMAIN}/": Page(200, f"https://www.{DOMAIN}/", home, "text/html"),
            f"https://www.{DOMAIN}/team": Page(200, f"https://www.{DOMAIN}/team",
                                              f'<a href="mailto:jane@{DOMAIN}">Jane</a> rahul.k@gmail.com', "text/html"),
            f"https://www.{DOMAIN}/about-us": Page(200, f"https://www.{DOMAIN}/about-us",
                                                  f"<p>Reach us at careers [at] {DOMAIN}</p>", "text/html"),
            f"https://www.{DOMAIN}/about": Page(404, f"https://www.{DOMAIN}/about", "nope", "text/html"),
            f"https://www.{DOMAIN}/contact": Page(200, f"https://www.{DOMAIN}/contact", "form only", "text/html"),
        }
        requested = []

        def fake_request(method, url, **kwargs):
            requested.append(url)
            self.assertNotIn("linkedin.com", url)
            if url in pages:
                return pages[url]
            return Page(404, url, "", "text/html")

        with mock.patch.object(founders, "_request", side_effect=fake_request):
            emails = founders.site_emails(DOMAIN, max_pages=4)
        self.assertEqual(requested[:3], [f"https://{DOMAIN}/", f"https://www.{DOMAIN}/team",
                                         f"https://www.{DOMAIN}/about-us"])
        self.assertEqual(len(requested), 4)
        by_email = {e["email"]: e for e in emails}
        self.assertEqual(set(by_email), {f"hello@{DOMAIN}", f"jane@{DOMAIN}", f"careers@{DOMAIN}"})
        self.assertEqual(by_email[f"jane@{DOMAIN}"]["kind"], "personal")
        self.assertEqual(by_email[f"jane@{DOMAIN}"]["source_url"], f"https://www.{DOMAIN}/team")
        self.assertEqual(by_email[f"careers@{DOMAIN}"]["kind"], "role")

    def test_not_company_domains_are_not_crawled(self):
        with mock.patch.object(founders, "_request", side_effect=AssertionError("no fetch expected")):
            self.assertEqual(founders.site_emails("https://www.linkedin.com/company/acme"), [])
            self.assertEqual(founders.site_emails(""), [])
        parked = Page(200, "https://www.hugedomains.com/domain_profile.cfm?d=acmerobotics.dev",
                      "<html>Buy this domain: sales@hugedomains.com <a href='/about'>About</a></html>", "text/html")
        with mock.patch.object(founders, "_request", return_value=parked) as request:
            self.assertEqual(founders.site_emails(DOMAIN), [])
        self.assertEqual(request.call_count, 1)

    def test_request_refuses_linkedin_even_via_redirect(self):
        session = FakeSession([FakeResponse(302, f"https://{DOMAIN}/", headers={
            "Location": "https://www.linkedin.com/company/acme"})])
        with mock.patch.object(founders, "_session", return_value=session):
            with self.assertRaises(ValueError):
                founders._request("GET", f"https://{DOMAIN}/")
            with self.assertRaises(ValueError):
                founders._request("GET", "https://in.linkedin.com/in/jane")
        self.assertEqual(session.calls, [f"https://{DOMAIN}/"])


class SearchParsingTests(Base):
    def test_duckduckgo_results_and_redirects(self):
        results = founders._parse_ddg(DDG_HTML)
        self.assertEqual(len(results), 2)                     # the ad is skipped
        self.assertEqual(results[0]["url"], "https://in.linkedin.com/in/jane-doe-12ab")
        self.assertEqual(results[0]["title"], "Jane Doe - Co-Founder & CTO - Acme Robotics | LinkedIn")
        self.assertIn("Co-Founder & CTO at Acme Robotics", results[0]["snippet"])
        self.assertEqual(results[1]["url"], "https://acmerobotics.dev/about")

    def test_redirect_decoders(self):
        self.assertEqual(founders._ddg_url("/l/?uddg=https%3A%2F%2Facme.io%2Fteam&rut=1"), "https://acme.io/team")
        self.assertEqual(founders._bing_url(bing_redirect("https://acme.io/a?b=1")), "https://acme.io/a?b=1")
        self.assertEqual(founders._yahoo_url("https://r.search.yahoo.com/_ylt=A;_ylu=B/RV=2/RE=1/RO=10/"
                                             "RU=https%3a%2f%2facme.io%2fteam/RK=2/RS=x-"), "https://acme.io/team")
        self.assertEqual(founders._bing_url("https://acme.io/"), "https://acme.io/")

    def test_bing_and_yahoo_results(self):
        bing = founders._parse_bing(BING_HTML)
        self.assertEqual([r["url"] for r in bing], ["https://www.linkedin.com/in/rahulverma", "https://acmerobotics.dev/team"])
        self.assertEqual(bing[0]["title"], "Rahul Verma – Acme Robotics | LinkedIn")
        yahoo = founders._parse_yahoo(YAHOO_HTML)
        self.assertEqual([r["url"] for r in yahoo], ["https://www.linkedin.com/in/pranay01", "https://signoz.io/about/"])
        self.assertEqual(yahoo[0]["title"], "Pranay Prateek - SigNoz | LinkedIn")
        self.assertEqual(yahoo[0]["snippet"], "Co-founder at SigNoz · Experience: SigNoz · Education: IIT Madras")

    def test_decoy_and_captcha_detection(self):
        query = '"SigNoz" founder linkedin'
        decoys = [{"title": "PEP 560 – Core support for typing module", "url": "https://peps.python.org/pep-0560/",
                   "snippet": "This PEP proposes two special methods"},
                  {"title": "Ludo King - Play Online Ludo", "url": "https://ludoking.com/", "snippet": "Play ludo"},
                  {"title": "Service Plus", "url": "https://serviceonline.gov.in/", "snippet": "Services are available"}]
        self.assertTrue(founders._off_topic(decoys, query))
        self.assertFalse(founders._off_topic(founders._parse_yahoo(YAHOO_HTML) + decoys, query))
        self.assertTrue(founders._ddg_challenged(Page(202, "u", "<form id='challenge-form'>", "text/html")))
        self.assertFalse(founders._ddg_challenged(Page(200, "u", DDG_HTML, "text/html")))

    def test_engine_fallback_and_cooldown(self):
        calls = []

        def ddg(query, n, deadline):
            calls.append("duckduckgo")
            return [], "blocked (CAPTCHA/anomaly page)"

        def bing(query, n, deadline):
            calls.append("bing")
            return [{"title": "Ludo King", "url": "https://ludoking.com/", "snippet": ""}] * 3, None

        def yahoo(query, n, deadline):
            calls.append("yahoo")
            return founders._parse_yahoo(YAHOO_HTML), None

        with mock.patch.dict(founders._ENGINES, {"duckduckgo": ddg, "bing": bing, "yahoo": yahoo}):
            results, info = founders._search('"SigNoz" founder linkedin', 10)
            self.assertEqual(info["engine"], "yahoo")
            self.assertEqual(results[0]["engine"], "yahoo")
            self.assertIn("duckduckgo: blocked", info["attempts"][0])
            self.assertIn("decoy", info["attempts"][1])
            founders.web_search('"SigNoz" co-founder CEO CTO')       # blocked engines are now cooling down
        self.assertEqual(calls, ["duckduckgo", "bing", "yahoo", "yahoo"])


class LinkedInTitleTests(Base):
    def parse(self, title, url="https://www.linkedin.com/in/x", snippet="", company="Acme Robotics", domain=None):
        return founders._person_from_result({"title": title, "url": url, "snippet": snippet}, company, domain)

    def test_name_title_company_format(self):
        person = self.parse("Jane Doe - Co-Founder & CTO - Acme Robotics | LinkedIn",
                            url="https://in.linkedin.com/in/jane-doe-12ab?trk=public")
        self.assertEqual((person["name"], person["first_name"], person["last_name"]), ("Jane Doe", "Jane", "Doe"))
        self.assertEqual(person["title"], "Co-Founder & CTO")
        self.assertEqual(person["linkedin"], "https://www.linkedin.com/in/jane-doe-12ab")
        self.assertEqual(person["source"], "search")

    def test_title_from_snippet_and_dashes(self):
        person = self.parse("Rahul Verma – Acme Robotics | LinkedIn",
                            snippet="Co-founder at Acme Robotics · Experience: Acme Robotics · Location: Bengaluru")
        self.assertEqual(person["title"], "Co-founder at Acme Robotics")
        person = self.parse("Kavya Nair - Founder & CEO - Acme Robotics ...")
        self.assertEqual(person["title"], "Founder & CEO")
        person = self.parse("Dev Shah - Bengaluru, Karnataka, India | Professional Profile | LinkedIn",
                            snippet="CEO · Experience: Acme Robotics · Education: BITS Pilani")
        self.assertEqual((person["name"], person["title"]), ("Dev Shah", "CEO"))

    def test_rejections(self):
        rejected = [
            ("Priya Shah - Software Engineer - Acme Robotics | LinkedIn", "Software Engineer at Acme Robotics"),
            ("Arjun Rao - Founder's Office - Acme Robotics | LinkedIn", ""),
            ("Neha Gupta - Chief of Staff to the CEO - Acme Robotics | LinkedIn", ""),
            ("Sam Lee - Ex-Founder, Acme Robotics | Product at BigCo | LinkedIn", ""),
            ("Ravi Kumar - Founding Engineer - Acme Robotics | LinkedIn", ""),
            ("John Smith - Founder - Other Labs | LinkedIn", "Founder at Other Labs. Previously at Acme Robotics"),
            ("Meera Iyer - CEO - Zeta Corp | LinkedIn", "CEO at Zeta Corp"),
            ("Tom Hall - Acme Robotics | LinkedIn", "Co-founder @ Zeta Corp · Experience: Acme Robotics"),
            ("Jane Doe on LinkedIn: We are hiring at Acme Robotics", "Co-founder at Acme Robotics"),
            ("Acme Robotics | LinkedIn", "Acme Robotics builds robots. Founded by Jane Doe (CEO)."),
            ("Acme Robotics raises $5M seed round - TechCrunch", "Acme Robotics co-founder and CEO Jane Doe said"),
        ]
        for title, snippet in rejected:
            self.assertIsNone(self.parse(title, snippet=snippet), title)
        # A company page is not a person profile even when its title looks like a name.
        self.assertIsNone(self.parse("Leadership Board - Acme Robotics", url="https://acmerobotics.dev/leadership",
                                     snippet="A Acme Robotics co- founder , David believes that robots will"))
        self.assertTrue(founders._founderish("A Acme Robotics co- founder , David believes"))
        self.assertFalse(founders._founderish("Investor | Helping founders scale"))
        self.assertFalse(founders._founderish("Founder’s"))                      # truncated "Founder’s Office"
        self.assertFalse(founders._founderish("CEO's Office | Acme Robotics"))
        self.assertTrue(founders._founderish("Co-Founder & CEO"))
        # A post-like sentence about someone else must not become this person's title.
        self.assertIsNone(self.parse("Shadi Saberi - Acme Robotics | LinkedIn", snippet=(
            "☑️ 🤝 Meet Acme Robotics CEO Neda Razavi, MBA at The MedTech Conference to learn how robots help")))

    def test_company_name_variants(self):
        self.assertEqual(founders._query_name("Shape (ShapeScale)"), ("Shape", "ShapeScale"))
        self.assertEqual(founders._query_name("Vernius Systems, Inc."), ("Vernius Systems", ""))
        self.assertEqual(founders._query_name("Acme Pvt Ltd"), ("Acme", ""))
        self.assertTrue(founders._mentions_company("Co-founder at ShapeScale", "Shape (ShapeScale)"))
        self.assertTrue(founders._mentions_company("CEO, Acme Robotics Inc.", "Acme Robotics"))
        self.assertTrue(founders._mentions_company("Founder at Cal.com", "Calcom"))
        self.assertFalse(founders._mentions_company("Founder at Acmetric", "Acme"))

    def test_non_linkedin_person_result_has_no_linkedin_url(self):
        person = self.parse("Jane Doe - Co-Founder & CEO @ Acme Robotics - Crunchbase Person Profile",
                            url="https://www.crunchbase.com/person/jane-doe")
        self.assertEqual(person["name"], "Jane Doe")
        self.assertIsNone(person["linkedin"])

    def test_linkedin_profile_urls_only(self):
        self.assertEqual(founders._linkedin_profile("https://www.linkedin.com/in/jane-doe/?trk=x"),
                         "https://www.linkedin.com/in/jane-doe")
        for url in ("https://www.linkedin.com/company/acme", "https://www.linkedin.com/posts/jane_x",
                    "https://lnkd.in/abc", "https://example.com/in/jane", ""):
            self.assertIsNone(founders._linkedin_profile(url), url)

    def test_name_splitting(self):
        self.assertEqual(founders._split_name("Dr. Jane A. Doe, PhD"), ("Jane", "Doe"))
        self.assertEqual(founders._split_name("K. Ramesh"), ("Ramesh", ""))
        self.assertEqual(founders._split_name("Harshil Mathur (He/Him)"), ("Harshil", "Mathur"))
        self.assertEqual(founders._split_name("Madonna"), ("Madonna", ""))


class GuessTests(Base):
    def test_patterns(self):
        self.assertEqual(founders.guess_emails("Jane", "Doe", "https://www.acme.io/"),
                         ["jane@acme.io", "jane.doe@acme.io", "janedoe@acme.io", "jdoe@acme.io", "j.doe@acme.io",
                          "jane_doe@acme.io"])
        self.assertEqual(founders.guess_emails("José", "García-López", "acme.io")[:2],
                         ["jose@acme.io", "jose.garcialopez@acme.io"])
        self.assertEqual(founders.guess_emails("Rahul", "", "acme.io"), ["rahul@acme.io"])
        self.assertEqual(founders.guess_emails("", "Doe", "acme.io"), [])
        self.assertEqual(founders.guess_emails("Jane", "Doe", ""), [])
        self.assertEqual(founders._pattern_of("j.doe", "Jane", "Doe"), "f.last")
        self.assertIsNone(founders._pattern_of("jd", "Jane", "Doe"))

    def test_mx_verdicts(self):
        self.assertTrue(founders._mx_verdict({"Status": 0, "Answer": [{"type": 15, "data": "1 aspmx.l.google.com."}]}))
        self.assertFalse(founders._mx_verdict({"Status": 0, "Answer": [{"type": 15, "data": "0 ."}]}))   # null MX
        self.assertFalse(founders._mx_verdict({"Status": 0}))
        self.assertFalse(founders._mx_verdict({"Status": 3}))
        self.assertIsNone(founders._mx_verdict({"Status": 2}))

    def test_mx_ok_falls_back_and_caches(self):
        answer = json.dumps({"Status": 0, "Answer": [{"type": 15, "data": "10 mx.acme.io."}]})
        responses = [OSError("blocked"), Page(200, "u", answer, "application/json")]

        def fake_request(method, url, **kwargs):
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        with mock.patch.object(founders, "_request", side_effect=fake_request) as request:
            self.assertTrue(founders.mx_ok("https://www.acme.io"))
            self.assertTrue(founders.mx_ok("acme.io"))
        self.assertEqual(request.call_count, 2)
        self.assertIn("cloudflare-dns.com", request.call_args_list[1].args[1])


class MatchingTests(Base):
    PEOPLE = [{"first_name": "Jane", "last_name": "Doe"}, {"first_name": "Rahul", "last_name": "Verma"},
              {"first_name": "Ankit", "last_name": "Nayan"}]

    def records(self, *locals_):
        return [{"email": f"{local}@{DOMAIN}", "source_url": f"https://{DOMAIN}/team", "kind": "personal"}
                for local in locals_]

    def test_scores(self):
        score = founders._email_match_score
        self.assertEqual(score("jane.doe", "Jane", "Doe"), 5)
        self.assertEqual(score("jdoe", "Jane", "Doe"), 4)
        self.assertEqual(score("jane", "Jane", "Doe"), 4)
        self.assertEqual(score("doe", "Jane", "Doe"), 2)
        self.assertEqual(score("jan", "Jane", "Doe"), 0)
        self.assertEqual(score("jose.garcia", "José", "García"), 5)

    def test_assignment(self):
        matched = founders._match_founder_emails(self.PEOPLE, self.records("jane", "rverma", "nayan", "amit"))
        self.assertEqual({i: rec["email"].split("@")[0] for i, (rec, _) in matched.items()},
                         {0: "jane", 1: "rverma", 2: "nayan"})

    def test_ambiguous_first_names_are_not_assigned(self):
        people = [{"first_name": "Ankit", "last_name": "Nayan"}, {"first_name": "Ankit", "last_name": "Shah"}]
        matched = founders._match_founder_emails(people, self.records("ankit", "ankit.shah"))
        self.assertEqual({i: rec["email"].split("@")[0] for i, (rec, _) in matched.items()}, {1: "ankit.shah"})


YC_COMPANY = {"name": "Acme Robotics", "website": f"https://www.{DOMAIN}", "founders": [
    {"full_name": "Jane Doe", "title": "Co-Founder & CEO", "linkedin_url": "https://www.linkedin.com/in/janedoe/?isSelfProfile=false",
     "twitter_url": "https://twitter.com/janedoe", "founder_bio": "Builds robots.", "is_active": True},
    {"full_name": "Rahul Verma", "title": "Co-Founder & CTO", "linkedin_url": None, "is_active": True},
    {"full_name": "Old Partner", "title": "Founder", "is_active": False}]}
SEARCH_PEOPLE = [{"name": "Rahul Verma", "first_name": "Rahul", "last_name": "Verma", "title": "Co-founder at Acme",
                  "linkedin": "https://www.linkedin.com/in/rahul-verma", "source": "search",
                  "url": "https://www.linkedin.com/in/rahul-verma"},
                 {"name": "Chris Cox", "first_name": "Chris", "last_name": "Cox", "title": "Founder at Acme Robotics LLC",
                  "linkedin": "https://www.linkedin.com/in/chris-cox", "source": "search",
                  "url": "https://www.linkedin.com/in/chris-cox"}]


def site_records(with_roles=True):
    records = [{"email": f"jane@{DOMAIN}", "source_url": f"https://www.{DOMAIN}/team", "kind": "personal"},
               {"email": f"amit@{DOMAIN}", "source_url": f"https://www.{DOMAIN}/team", "kind": "personal"}]
    if with_roles:
        records += [{"email": f"hello@{DOMAIN}", "source_url": f"https://www.{DOMAIN}/", "kind": "role"},
                    {"email": f"privacy@{DOMAIN}", "source_url": f"https://www.{DOMAIN}/legal", "kind": "role"},
                    {"email": f"careers@{DOMAIN}", "source_url": f"https://www.{DOMAIN}/careers", "kind": "role"}]
    return records


class FindContactsTests(Base):
    def run_find(self, allow_guess=False, with_roles=True, mx=True, yc_slug="acme-robotics", domain=None):
        def fake_site(domain, max_pages, deadline, stats):
            stats.update(pages=3, home=f"https://www.{DOMAIN}/", errors=[])
            return site_records(with_roles)

        with mock.patch.object(founders, "_request", side_effect=AssertionError("network used")), \
                mock.patch.object(founders, "_yc_company", return_value=YC_COMPANY), \
                mock.patch.object(founders, "_founders_by_search", return_value=(SEARCH_PEOPLE, ["search note"])), \
                mock.patch.object(founders, "_site_emails", side_effect=fake_site), \
                mock.patch.object(founders, "mx_ok", return_value=mx) as mx_mock:
            result = founders.find_contacts("Acme Robotics", domain=domain, yc_slug=yc_slug, allow_guess=allow_guess)
        return result, mx_mock

    def test_search_only_people_used_without_yc(self):
        result, _ = self.run_find(yc_slug=None, domain=DOMAIN)
        self.assertEqual([(f["name"], f["source"]) for f in result["founders"]],
                         [("Rahul Verma", "search"), ("Chris Cox", "search")])
        self.assertEqual(result["possible_founders"], [])
        self.assertEqual(result["website"], f"https://{DOMAIN}")
        self.assertEqual(result["founders"][0]["email_confidence"], "role_inbox")

    def test_verified_and_role_inbox(self):
        result, mx_mock = self.run_find()
        self.assertEqual((result["company"], result["domain"], result["website"]),
                         ("Acme Robotics", DOMAIN, f"https://www.{DOMAIN}"))
        jane, rahul = result["founders"]                 # inactive founder skipped; search-only "Chris Cox" set apart
        self.assertTrue(any("possible_founders" in note for note in result["notes"]))
        self.assertEqual([(p["name"], p["source"], p["email_confidence"]) for p in result["possible_founders"]],
                         [("Chris Cox", "search", "role_inbox")])
        self.assertEqual((jane["email"], jane["email_confidence"], jane["email_source"]),
                         (f"jane@{DOMAIN}", "verified_site", f"https://www.{DOMAIN}/team"))
        self.assertEqual((rahul["email"], rahul["email_confidence"]), (f"careers@{DOMAIN}", "role_inbox"))
        self.assertEqual(rahul["linkedin"], "https://www.linkedin.com/in/rahul-verma")
        self.assertEqual(rahul["source"], "yc+search")
        self.assertEqual([e["email"] for e in result["role_emails"]], [f"careers@{DOMAIN}", f"hello@{DOMAIN}"])
        self.assertEqual([e["email"] for e in result["other_emails"]], [f"amit@{DOMAIN}"])
        self.assertFalse(any(c["confidence"] == "guessed" for f in result["founders"] for c in f["email_candidates"]))
        mx_mock.assert_not_called()
        self.assertIn("search note", result["notes"])
        self.assertTrue(any("inactive" in note for note in result["notes"]))

    def test_guesses_only_when_allowed_and_marked(self):
        result, _ = self.run_find(allow_guess=True)
        rahul = result["founders"][1]
        self.assertEqual(rahul["email_confidence"], "role_inbox")   # site facts beat guesses
        guesses = [c for c in rahul["email_candidates"] if c["confidence"] == "guessed"]
        self.assertEqual(guesses[0]["email"], f"rahul@{DOMAIN}")      # jane@ shows the company uses first@
        self.assertIn("pattern seen on site", guesses[0]["source"])
        self.assertEqual(len(guesses), 3)
        result, _ = self.run_find(allow_guess=True, with_roles=False)
        rahul = result["founders"][1]
        self.assertEqual((rahul["email"], rahul["email_confidence"]), (f"rahul@{DOMAIN}", "guessed"))

    def test_no_guesses_without_mx(self):
        result, mx_mock = self.run_find(allow_guess=True, with_roles=False, mx=False)
        rahul = result["founders"][1]
        self.assertIsNone(rahul["email"])
        self.assertIsNone(rahul["email_confidence"])
        mx_mock.assert_called_once_with(DOMAIN)
        self.assertTrue(any("no MX" in note for note in result["notes"]))


class YCTests(Base):
    def test_algolia_opts_discovery(self):
        key = secured_key("analyticsTags=ycdc&restrictIndices=YCCompany_production%2CYCCompany_By_Launch_Date_"
                          "production&tagFilters=%5B%22ycdc_public%22%5D&validUntil=1796146150")
        page = f'<script nonce="x">window.AlgoliaOpts = {{"app":"45BWZJ1SGC","key":"{key}"}}; window.X = 1;</script>'
        opts = founders._parse_algolia_opts(page)
        self.assertEqual((opts["app"], opts["key"], opts["valid_until"]), ("45BWZJ1SGC", key, 1796146150))
        self.assertEqual(opts["indices"], ["YCCompany_production", "YCCompany_By_Launch_Date_production"])
        bundle = 'const c=algoliasearch({appId:"ABCDEF1234",apiKey:"' + "k" * 32 + '"});'
        self.assertEqual(founders._parse_algolia_opts(bundle)["app"], "ABCDEF1234")
        self.assertIsNone(founders._parse_algolia_opts("<html>nothing here</html>"))

    def test_yc_companies_filters(self):
        hit = {"name": "Acme", "slug": "acme", "website": "https://acme.io", "isHiring": True, "regions": ["India"]}
        with mock.patch.object(founders, "_algolia_search", return_value=[hit] * 3) as search:
            companies = founders.yc_companies(limit=2, regions=("India", "Remote"), query="robots", max_team_size=50)
        body, newest = search.call_args.args
        self.assertEqual(body["facetFilters"], ["isHiring:true", ["regions:India", "regions:Remote"]])
        self.assertEqual(body["numericFilters"], ["team_size<=50"])
        self.assertEqual((body["query"], body["hitsPerPage"], newest), ("robots", 2, False))
        self.assertEqual(len(companies), 2)
        self.assertEqual(companies[0]["domain"], "acme.io")
        with mock.patch.object(founders, "_algolia_search", return_value=[]) as search:
            founders.yc_companies(hiring_only=False, regions=None, newest_first=True)
        self.assertEqual(search.call_args.args[0]["facetFilters"], [])
        self.assertTrue(search.call_args.args[1])

    def test_expired_key_is_rediscovered_once(self):
        creds = {"app": "45BWZJ1SGC", "key": "k", "valid_until": None, "indices": []}
        with mock.patch.object(founders, "_algolia_credentials", return_value=creds) as get_creds, \
                mock.patch.object(founders, "_algolia_query",
                                  side_effect=[PermissionError("403"), {"hits": [{"slug": "a"}]}]):
            self.assertEqual(founders._algolia_search({}), [{"slug": "a"}])
        self.assertEqual([c.kwargs for c in get_creds.call_args_list], [{"refresh": False}, {"refresh": True}])

    def test_jobs_page_fallback(self):
        props = {"jobPostings": [
            {"companyUrl": "/companies/signoz", "companyName": "SigNoz", "companyBatchName": "W21",
             "companyOneLiner": "Open source observability", "location": "India / Remote (US)"},
            {"companyUrl": "/companies/signoz", "companyName": "SigNoz"},
            {"companyUrl": "/companies/omnistrate", "companyName": "Omnistrate", "location": "US / Remote (US)"}]}
        with mock.patch.object(founders, "_algolia_search", side_effect=RuntimeError("no key")), \
                mock.patch.object(founders, "_inertia_props", return_value=props) as inertia, \
                self.assertLogs(founders.log, "WARNING"):
            companies = founders.yc_companies(limit=10, regions=("India",))
        self.assertEqual(inertia.call_count, 1)
        self.assertEqual([c["slug"] for c in companies], ["signoz", "omnistrate"])
        self.assertEqual(companies[0]["source"], "yc_jobs_page")
        self.assertIsNone(companies[0]["domain"])

    def test_yc_founders_from_inertia_page(self):
        data = {"component": "ycdc_new/pages/Companies/ShowPage", "props": {"company": YC_COMPANY}}
        page_html = f'<div id="app" data-page="{html.escape(json.dumps(data), quote=True)}"></div>'
        with mock.patch.object(founders, "_request",
                               return_value=Page(200, "https://www.ycombinator.com/companies/acme", page_html, "text/html")) as req:
            people = founders.yc_founders("https://www.ycombinator.com/companies/acme-robotics/jobs")
        self.assertEqual(req.call_args.args[1], "https://www.ycombinator.com/companies/acme-robotics")
        self.assertEqual([p["name"] for p in people], ["Jane Doe", "Rahul Verma", "Old Partner"])
        self.assertEqual(people[0]["linkedin"], "https://www.linkedin.com/in/janedoe")
        self.assertEqual(people[0]["twitter"], "https://twitter.com/janedoe")
        self.assertEqual((people[0]["bio"], people[0]["title"]), ("Builds robots.", "Co-Founder & CEO"))
        self.assertFalse(people[2]["active"])
        with mock.patch.object(founders, "_request", side_effect=AssertionError("cached")):
            self.assertEqual(len(founders.yc_founders("acme-robotics")), 3)
        with self.assertLogs(founders.log, "WARNING"):
            self.assertEqual(founders.yc_founders("../etc/passwd"), [])

    def test_pacing_serialises_requests_per_host(self):
        start = time.monotonic()
        founders._pace("example.test", 0.2)
        founders._pace("example.test", 0.2)
        # Without pacing this is ~0 s. Windows' monotonic clock ticks every ~15.6 ms, so allow one tick of slack.
        self.assertGreaterEqual(time.monotonic() - start, 0.2 - 0.02)


if __name__ == "__main__":
    unittest.main()
