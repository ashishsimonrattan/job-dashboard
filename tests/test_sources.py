"""Offline tests for job discovery: title/location rules, Workday parsing, remote eligibility and query rotation.

Run from the project root: python -m unittest discover -s tests -p "test_sources.py" -v
"""
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobapp import aggregators, boards, sources  # noqa: E402
from jobapp.filters import assess, detect_ats, is_india, remote_eligibility, remote_location, title_ok  # noqa: E402


class TitleTests(unittest.TestCase):
    ACCEPTED = [
        "Software Engineer", "SDE-1", "Backend Developer", "Software Engineers",
        "AI Engineer", "AI/ML Engineer", "ML Engineer", "Machine Learning Engineer", "Machine Learning Scientist",
        "Applied ML Scientist", "Applied AI Engineer", "Applied AI ML Associate", "LLM Engineer", "GenAI Engineer",
        "Generative AI Developer", "NLP Scientist", "MLOps Engineer", "MLOps Specialist", "ML Operations Engineer",
        "LLMOps Engineer", "Platform Engineer", "Platform Engineer I", "Site Reliability Engineer", "SRE",
        "SRE / DevOps Engineer", "DevOps Engineer", "DevSecOps Engineer", "Cloud Infrastructure Engineer",
        "Computer Scientist-I (Python)", "SDE II - AI",
    ]
    REJECTED = [
        "Senior Machine Learning Engineer", "Sr. AI Engineer", "SNR ENGINEER, PKG RELIABILITY", "Staff SRE",
        "Principal Applied Scientist", "Lead DevOps Engineer", "Lead MLOps Engineer", "ML Engineering Manager",
        "Engineering Manager, Platform", "Mgr, Software Development", "Director, AI Platform", "Head of Machine Learning",
        "Software Engineer III", "SDE 3", "Python Developer, AVP", "AI Engineer Intern", "Machine Learning Internship",
        "Sales Engineer", "Solutions Engineer, AI", "Technical Support Engineer", "Customer Reliability Engineer",
        "Pre-Sales Engineer", "Forward-Deployed AI Engineer", "AI Trainer - Python", "Python Coding Tutor",
        "AI Training Specialist - Python/Typescript Engineer", "Product Manager, AI Platform", "Recruiter - Engineering",
        "Manufacturing Engineer", "Graduate Engineering Technician", "Analyst - Facility Engineering",
        "Deputy manager_eAxle safety engineer", "Cloud Operations Engineer", "Hardware Engineer",
    ]

    def test_accepts_ai_ml_platform_sre_titles(self):
        for title in self.ACCEPTED:
            with self.subTest(title=title):
                self.assertTrue(title_ok(title))

    def test_still_rejects_senior_manager_intern_and_non_software_titles(self):
        for title in self.REJECTED:
            with self.subTest(title=title):
                self.assertFalse(title_ok(title))

    def test_title_ok_handles_missing_title(self):
        self.assertFalse(title_ok(None))
        self.assertFalse(title_ok(""))

    def test_assess_ai_roles_by_experience(self):
        eligible, exp, fit = assess("AI Engineer", "Bengaluru, India", "0-2 years of experience with Python", 2)
        self.assertEqual((eligible, exp, fit), (True, 0, "entry"))
        eligible, exp, _ = assess("Machine Learning Engineer", "Pune", "5+ years of experience in ML", 2)
        self.assertEqual((eligible, exp), (False, 5))
        self.assertFalse(assess("Senior AI Engineer", "Hyderabad, India", "", 2)[0])
        self.assertFalse(assess("MLOps Engineer", "London, UK", "", 2)[0])


class LocationTests(unittest.TestCase):
    def test_is_india(self):
        for location in ("Bengaluru, Karnataka, India", "IN KA BANGALORE Home Office", "Noida", "India - Remote",
                         "Singapore; Hyderabad", "Remote (India eligible: Worldwide)"):
            with self.subTest(location=location):
                self.assertTrue(is_india(location))
        for location in ("London, UK", "Remote", "Worldwide", "APAC", "Anywhere in the World", ""):
            with self.subTest(location=location):
                self.assertFalse(is_india(location))

    def test_remote_eligibility_accepts_explicit_india_friendly_regions(self):
        cases = {
            "Worldwide": "Worldwide", "Anywhere in the World": "Worldwide", "Anywhere": "Worldwide",
            "Global": "Worldwide", "Worldwide (UTC+0 to UTC+8)": "Worldwide", "APAC": "APAC",
            "LATAM, Europe, USA, Canada, APAC": "APAC", "Asia-Pacific": "APAC", "Asia Only": "Asia",
            "South Asia": "Asia", "India": "India", "Europe, India": "India", "India (UTC+5:30)": "India",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(remote_eligibility(text), expected)

    def test_remote_eligibility_rejects_unstated_or_other_regions(self):
        for text in ("", None, "Remote", "USA Only", "US Only", "Europe", "EMEA", "Americas", "Anywhere in the US",
                     "Southeast Asia", "East Asia", "Worldwide (UTC-5 to UTC+3)", "Worldwide (US time zones)",
                     "Worldwide except India", "Hong Kong, Singapore"):
            with self.subTest(text=text):
                self.assertIsNone(remote_eligibility(text))

    def test_remote_location_passes_is_india_and_assess(self):
        location = remote_location("Worldwide")
        self.assertEqual(location, "Remote (India eligible: Worldwide)")
        self.assertTrue(is_india(location))
        self.assertTrue(assess("Backend Engineer", location, "1+ years of experience", 2)[0])

    def test_himalayas_eligibility(self):
        check = aggregators._himalayas_eligibility
        self.assertEqual(check({"locationRestrictions": ["India", "Nepal"], "timezoneRestrictions": [5.5]}), "India")
        self.assertEqual(check({"locationRestrictions": [], "timezoneRestrictions": [0, 5.5, 8]}), "Worldwide")
        self.assertEqual(check({"locationRestrictions": [], "timezoneRestrictions": []}), "Worldwide")
        self.assertIsNone(check({"locationRestrictions": [], "timezoneRestrictions": [-8, -5]}))
        self.assertIsNone(check({"locationRestrictions": ["United States"], "timezoneRestrictions": [5.5]}))

    def test_detect_ats_for_new_sources(self):
        self.assertEqual(detect_ats("https://wd1.myworkdaysite.com/recruiting/wf/WellsFargoJobs/job/x"), "workday")
        self.assertEqual(detect_ats("https://adobe.wd5.myworkdayjobs.com/external_experienced/job/x"), "workday")
        self.assertEqual(detect_ats("https://jobs.smartrecruiters.com/BoschGroup/744000"), "smartrecruiters")
        self.assertEqual(detect_ats("https://weworkremotely.com/remote-jobs/x"), "other")


class WorkdayTests(unittest.TestCase):
    TODAY = date(2026, 11, 30)

    def test_posted_text_to_iso_date(self):
        cases = {
            "Posted Today": "2026-11-30", "Posted Yesterday": "2026-11-29", "Posted 1 Day Ago": "2026-11-29",
            "Posted 3 Days Ago": "2026-11-27", "Posted 30+ Days Ago": "2026-10-31",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(boards.workday_posted(text, today=self.TODAY), expected)
        self.assertIsNone(boards.workday_posted("", today=self.TODAY))
        self.assertIsNone(boards.workday_posted(None, today=self.TODAY))
        self.assertEqual(boards.workday_posted("Posted Today"), datetime.now(timezone.utc).date().isoformat())
        self.assertEqual(boards.workday_posted("Posted 2 Days Ago", today=self.TODAY),
                         (self.TODAY - timedelta(days=2)).isoformat())

    def test_india_facet_prefers_country_value(self):
        facets = [
            {"facetParameter": "jobFamilyGroup", "values": [{"descriptor": "Engineering", "id": "eng"}]},
            {"facetParameter": "locationMainGroup", "values": [
                {"facetParameter": "locationCountry", "descriptor": "Country", "values": [
                    {"descriptor": "United States of America", "id": "us"},
                    {"descriptor": "India", "id": "c4f78be1a8f14da0ab49ce1162348a5e", "count": 52}]},
                {"facetParameter": "locations", "descriptor": "Locations", "values": [
                    {"descriptor": "India", "id": "city-india"}, {"descriptor": "Bangalore, India", "id": "blr"}]},
            ]},
        ]
        self.assertEqual(boards.workday_india_facets(facets), {"locationCountry": ["c4f78be1a8f14da0ab49ce1162348a5e"]})

    def test_india_facet_falls_back_to_indian_cities(self):
        facets = [{"facetParameter": "locationMainGroup", "values": [
            {"facetParameter": "locations", "descriptor": "Locations", "values": [
                {"descriptor": "Pune, India", "id": "pune"}, {"descriptor": "Bangalore, Karnataka, India", "id": "blr"},
                {"descriptor": "Indianapolis, IN", "id": "indy"}, {"descriptor": "London, UK", "id": "lon"}]}]}]
        self.assertEqual(boards.workday_india_facets(facets), {"locations": ["pune", "blr"]})
        self.assertEqual(boards.workday_india_facets([{"facetParameter": "timeType", "values": []}]), {})
        self.assertEqual(boards.workday_india_facets(None), {})

    def test_job_key_uses_requisition_id(self):
        item = {"externalPath": "/job/San-Jose/Sr-Analyst_R170381-1", "bulletFields": ["R170381"]}
        self.assertEqual(boards.workday_key("adobe", item), "adobe-R170381")
        item = {"externalPath": "/job/IN-KA-BANGALORE/Software-Engineer_R-1671744", "bulletFields": []}
        self.assertEqual(boards.workday_key("walmart", item), "walmart-R-1671744")
        item = {"externalPath": "/job/Bangalore/Engineer_Backend", "bulletFields": ["Bangalore"]}
        key = boards.workday_key("acme", item)
        self.assertRegex(key, r"^acme-[0-9a-f]{12}$")
        self.assertEqual(key, boards.workday_key("acme", dict(item)))


class RotationTests(unittest.TestCase):
    def setUp(self):
        aggregators._query_cursor.clear()

    def test_rotates_through_all_queries(self):
        queries = ["a", "b", "c", "d", "e"]
        scans = [aggregators.rotate_queries(queries, 3, "LinkedIn") for _ in range(3)]
        self.assertEqual(scans, [["a", "b", "c"], ["d", "e", "a"], ["b", "c", "d"]])
        self.assertEqual(set(scans[0] + scans[1]), set(queries))

    def test_cursors_are_per_fetcher(self):
        queries = ["a", "b", "c", "d"]
        self.assertEqual(aggregators.rotate_queries(queries, 2, "LinkedIn"), ["a", "b"])
        self.assertEqual(aggregators.rotate_queries(queries, 2, "Naukri"), ["a", "b"])
        self.assertEqual(aggregators.rotate_queries(queries, 2, "LinkedIn"), ["c", "d"])

    def test_short_lists_bad_limits_and_duplicates(self):
        self.assertEqual(aggregators.rotate_queries(["a", "b"], 3, "x"), ["a", "b"])
        self.assertEqual(aggregators.rotate_queries([" a ", "a", "", "b"], 5, "x"), ["a", "b"])
        self.assertEqual(len(aggregators.rotate_queries(list("abcdef"), None, "y")), aggregators.QUERIES_PER_SCAN)
        self.assertEqual(aggregators.rotate_queries(list("abc"), 0, "z"), ["a"])
        self.assertEqual(aggregators.rotate_queries([], 3, "z"), [])

    def test_all_fetchers_rotates_queries_and_registers_new_sources(self):
        seen = []

        def fake(known, max_years, queries):
            seen.append(list(queries))
            return []

        settings = {
            "sources": {"workday": [{"company": "Adobe", "host": "adobe.wd5.myworkdayjobs.com", "tenant": "adobe",
                                     "site": "external_experienced"}],
                        "smartrecruiters": ["BoschGroup"], "greenhouse": ["stripe"]},
            "aggregators": {"fake": True, "off": False},
            "aggregator_queries": ["q1", "q2", "q3", "q4"],
            "aggregator_queries_per_scan": 3,
        }
        with mock.patch.object(aggregators, "FETCHERS", [("fake", "Fake", fake), ("off", "Off", fake)]):
            fetchers = dict(sources.all_fetchers(settings))
            self.assertIn("Adobe (workday)", fetchers)
            self.assertIn("Bosch (smartrecruiters)", fetchers)
            self.assertIn("Stripe (greenhouse)", fetchers)
            self.assertNotIn("Off", fetchers)
            fetchers["Fake"](set(), 2)
            fetchers["Fake"](set(), 2)
        self.assertEqual(seen, [["q1", "q2", "q3"], ["q4", "q1", "q2"]])

    def test_min_intervals(self):
        self.assertEqual(sources._min_interval("Adobe (workday)"), 900)
        self.assertEqual(sources._min_interval("Bosch (smartrecruiters)"), 900)
        self.assertEqual(sources._min_interval("Remotive"), 21600)
        self.assertEqual(sources._min_interval("Himalayas"), 1800)
        self.assertEqual(sources._min_interval("LinkedIn"), 900)
        self.assertEqual(sources._min_interval("Stripe (greenhouse)"), 0)

    def test_remote_boards_are_aggregator_sources(self):
        self.assertTrue({"remotive", "himalayas", "remoteok", "jobicy", "weworkremotely"} <= aggregators.SOURCES)
        self.assertNotIn("workday", aggregators.SOURCES)
        self.assertNotIn("smartrecruiters", aggregators.SOURCES)


if __name__ == "__main__":
    unittest.main()
