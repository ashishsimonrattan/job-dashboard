"""Tests for jobapp.experiences: classification rules, post filters and storage/queries on a temporary database."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Point both copies of DB_PATH at a throw-away file before anything opens the database (jobapp.db copies the
# value from jobapp.config when it is imported).
_TMP_DIR = Path(tempfile.mkdtemp(prefix="experiences-test-"))
_TEST_DB = _TMP_DIR / "experiences-test.db"

import jobapp.config as config  # noqa: E402

_LIVE_DB = config.DB_PATH
config.DB_PATH = _TEST_DB
import jobapp.db as db  # noqa: E402

db.DB_PATH = _TEST_DB
from jobapp import experiences as exp  # noqa: E402


def setUpModule():
    # Other test modules re-point the shared DB path on import; take it back for these tests.
    config.DB_PATH = _TEST_DB
    db.DB_PATH = _TEST_DB


def tearDownModule():
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


ROUNDS = ("Round 1: DSA. I was asked two medium problems on graphs, then follow ups on time complexity.\n"
          "Round 2: System design of a URL shortener with the interviewer drilling into caching.\n"
          "Round 3: Hiring manager round with behavioural questions.\n")


class ClassifyTitles(unittest.TestCase):
    # title, company, level, outcome, other expected fields (None = not checked)
    CASES = [
        ("Amazon | SDE1 | Bangalore | Offer", "Amazon", "SDE1", "offer", {"location": "Bangalore"}),
        ("Google L4 Interview Experience (Hyderabad)", "Google", "SDE2", None, {"location": "Hyderabad"}),
        ("Microsoft SDE-2 Rejected", "Microsoft", "SDE2", "reject", {}),
        ("Flipkart SDE 1 off-campus", "Flipkart", "SDE1", None, {}),
        ("Uber SDE-3 interview", "Uber", "SDE3", None, {}),
        ("Atlassian intern interview", "Atlassian", "Intern", None, {}),
        ("Amazon SDE-2 (L5) India | OA + 4 Interview Rounds | ~4 YOE", "Amazon", "SDE2", None,
         {"yoe": 4.0, "location": "India"}),
        ("AWS Dublin | SDE 1 | Software Engineer | Nov 2026 | Reject", "Amazon", "SDE1", "reject", {"location": "Dublin"}),
        ("Meta E4 phone screen experience", "Meta", "SDE2", None, {}),
        ("FB E5 onsite - got the offer", "Meta", "SDE3", "offer", {}),
        ("Goldman Sachs | Intern → PPO | India | OA + 3 Rounds", "Goldman Sachs", "Intern", "offer", {}),
        ("GS Analyst interview | Bangalore | Selected", "Goldman Sachs", "SDE1", "offer", {}),
        ("Walmart SE-3 interview experience | Bangalore", "Walmart", "SDE2", None, {}),
        ("Google SWE III interview - team matching", "Google", "SDE2", "pending", {}),
        ("Microsoft 61 interview loop - selected", "Microsoft", "SDE2", "offer", {}),
        ("Atlassian P40 Interview Feedback Pending", "Atlassian", "SDE2", "pending", {}),
        ("Salesforce MTS interview experience | Hyderabad", "Salesforce", "SDE2", None, {}),
        ("Oracle IC2 interview experience", "Oracle", "SDE1", None, {}),
        ("Bloomberg | Senior Software Engineer | Pune | HackerRank OA", "Bloomberg", "SDE3", None, {"location": "Pune"}),
        ("Meta | E6 | Virtual Interview + Rejection", "Meta", "Other", "reject", {}),
        ("Google New Grad 2025 interview experience", "Google", "New grad", None, {}),
        ("TCS Ninja - Off-Campus Interview Experience for Fresher", "TCS", "New grad", None, {}),
        ("Amazon SDE2 onsite experience - good experience, no offer", "Amazon", "SDE2", "reject", {}),
        ("DE Shaw SMTS (Accepted/Rejected)?", "DE Shaw", None, "unknown", {}),
        ("FleetX | Offline | SDE 2", "FleetX", "SDE2", None, {}),
        ("Socure SDE-2 Interview: System Design & Live Coding Round", "Socure", "SDE2", None, {}),
        ("Interview experience at Vicharak Labs | Compiler Developer", "Vicharak Labs", None, None, {}),
        ("Cleared L1 and L2, L3 pending - Infosys", "Infosys", "Other", "pending", {}),
        ("JPMorgan Chase SDE II interview experience", "JP Morgan", "SDE2", None, {}),
        ("Paytm | Round 1 | Technical Round | Backend Software Engineer", "Paytm", None, None, {"role": "Backend"}),
        ("Swiggy Frontend Engineer SDE-1 interview", "Swiggy", "SDE1", None, {"role": "Frontend"}),
        ("Zomato | Data Engineer | 1.5 YOE | Gurgaon", "Zomato", "SDE1", None,
         {"role": "Data", "yoe": 1.5, "location": "Gurgaon"}),
        ("Razorpay SRE interview experience", "Razorpay", None, None, {"role": "DevOps"}),
        ("PhonePe SDE 2 ML Engineer onsite | Rejected", "PhonePe", "SDE2", "reject", {"role": "ML"}),
    ]

    def test_titles(self):
        self.assertGreaterEqual(len(self.CASES), 20)
        for title, company, level, outcome, extra in self.CASES:
            with self.subTest(title=title):
                result = exp.classify(title, "")
                self.assertEqual(set(result), {"company", "level", "role", "location", "yoe", "outcome"})
                self.assertEqual(result["company"], company)
                if level is not None:
                    self.assertEqual(result["level"], level)
                if outcome is not None:
                    self.assertEqual(result["outcome"], outcome)
                for key, value in extra.items():
                    self.assertEqual(result[key], value, key)
                self.assertIn(result["level"], exp.LEVELS)
                self.assertIn(result["role"], exp.ROLES)
                self.assertIn(result["outcome"], exp.OUTCOMES)

    def test_amazon_and_google_ladders_differ(self):
        self.assertEqual(exp.classify("Amazon L4 interview", "")["level"], "SDE1")
        self.assertEqual(exp.classify("Amazon L6 interview", "")["level"], "SDE3")
        self.assertEqual(exp.classify("Google L3 interview", "")["level"], "SDE1")
        self.assertEqual(exp.classify("Google L5 onsite", "")["level"], "SDE3")
        self.assertEqual(exp.classify("Google Software Engineer II interview", "")["level"], "SDE1")

    def test_unknown_company_needs_company_shape(self):
        self.assertIsNone(exp.classify("Humbling experience at a startup", "")["company"])
        self.assertIsNone(exp.classify("My interview experience | 2 rounds", "")["company"])
        self.assertIsNone(exp.classify("Navi Mumbai startup backend interview", "")["company"])
        self.assertIsNone(exp.classify("Behavioural Interview Stories for Onsite Loop", "")["company"])
        self.assertEqual(exp.classify("6th Interview Rejection | Nation With Namo | 12 Base", "")["company"],
                         "Nation With Namo")
        body = "I appeared for the campus drive.\nRound 1 was conducted through a Google Form."
        self.assertEqual(exp.classify("Caelius Consulting | Application Developer | Campus Placement", body)["company"],
                         "Caelius Consulting")
        self.assertIsNone(exp.classify("Campus placement experience", body)["company"])

    def test_analyst_roles(self):
        self.assertEqual(exp.classify("Tiger Analytics Interview Experience for Trainee Analyst", "")["role"], "Data")
        self.assertEqual(exp.classify("Accenture Advanced Application Engineering Analyst interview", "")["role"], "SDE")


class ClassifyBodies(unittest.TestCase):
    def test_yoe_patterns(self):
        cases = [("YOE: 1.5", 1.5), ("I have 1 year of experience in Java", 1.0), ("18 months of experience", 1.5),
                 ("Experience: ~3.5 years", 3.5), ("2+ yoe, backend", 2.0), ("Round 2 experience was tough", None)]
        for body, yoe in cases:
            with self.subTest(body=body):
                self.assertEqual(exp.classify("Interview experience", body)["yoe"], yoe)

    def test_level_from_yoe(self):
        self.assertEqual(exp.classify("Interview experience at Google", "YOE: 1.5\n" + ROUNDS)["level"], "SDE1")
        self.assertEqual(exp.classify("Interview experience at Google", "3 years of experience\n" + ROUNDS)["level"],
                         "SDE2")
        self.assertEqual(exp.classify("Interview experience at Google", "6 years of experience\n" + ROUNDS)["level"],
                         "SDE3")

    def test_current_role_is_not_the_target_level(self):
        body = "I am currently working as SDE1 at a startup. I interviewed for SDE 2 at Amazon last month.\n" + ROUNDS
        self.assertEqual(exp.classify("Amazon interview experience", body)["level"], "SDE2")

    def test_labelled_fields(self):
        body = ("Company: Juspay\nRole: Software Development Engineer (6-Month Internship + FTE)\n"
                "Location: Bengaluru\nFinal Result: Selected\n" + ROUNDS)
        result = exp.classify("Interview Experience for SDE", body)
        self.assertEqual((result["company"], result["level"], result["location"], result["outcome"]),
                         ("Juspay", "Intern", "Bangalore", "offer"))

    def test_outcome_from_body(self):
        self.assertEqual(exp.classify("Uber interview", ROUNDS + "Verdict: Rejected")["outcome"], "reject")
        self.assertEqual(exp.classify("Uber interview", ROUNDS + "A week later I got the offer!")["outcome"], "offer")
        self.assertEqual(exp.classify("Uber interview", ROUNDS + "I didn't get the offer.")["outcome"], "reject")
        self.assertEqual(exp.classify("Uber interview", ROUNDS + "Still waiting for the result.")["outcome"], "pending")
        self.assertEqual(exp.classify("Uber interview", ROUNDS)["outcome"], "unknown")

    def test_company_hint_and_flair(self):
        self.assertEqual(exp.classify("Coderpad Round", ROUNDS, ["Goldman Sachs", "Interview"])["company"],
                         "Goldman Sachs")
        self.assertEqual(exp.classify("Interview feedback pending", ROUNDS, company_hint="fleetx")["company"], "Fleetx")


class ExperienceFilter(unittest.TestCase):
    def test_experiences(self):
        self.assertTrue(exp.is_experience("Google L4 Interview Experience | Bangalore", ROUNDS))
        self.assertTrue(exp.is_experience("My first big tech loop", ROUNDS, "Interview Experience"))
        self.assertTrue(exp.is_experience("Amazon SDE-1 | 2 YOE | India | Selected", "Sharing my experience.\n" + ROUNDS))

    def test_questions_and_essays(self):
        self.assertFalse(exp.is_experience("Any tips for Amazon SDE1 interview?",
                                           "I have an upcoming interview next week. Any tips? " * 5))
        self.assertFalse(exp.is_experience("Has anyone attended Wayfair F2F interviews?", "Please share. Thanks"))
        self.assertFalse(exp.is_experience(
            "DSA speed vs. debugging messy code under pressure",
            "Pattern recognition gets you past filters. DSA and system design matter, interviewers say. " * 10))
        self.assertFalse(exp.is_experience("10 System Design Questions Every SWE Should Know",
                                           "1. Design a URL shortener. 2. Design a rate limiter. " * 20))


class Companies(unittest.TestCase):
    def test_aliases(self):
        cases = {"AWS": "Amazon", "Amazon Web Services": "Amazon", "FB": "Meta", "facebook": "Meta",
                 "GS": "Goldman Sachs", "goldman-sachs": "Goldman Sachs", "JPMorgan Chase & Co.": "JP Morgan",
                 "Walmart Global Tech India": "Walmart", "D.E. Shaw": "DE Shaw", "Microsoft Corporation": "Microsoft",
                 "Razorpay Software Private Limited": "Razorpay", "FleetX Pvt Ltd": "FleetX", "tiktok": "ByteDance"}
        for raw, canonical in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(exp.normalize_company(raw), canonical)
        self.assertIsNone(exp.normalize_company(""))
        self.assertIsNone(exp.normalize_company(None))

    def test_list_is_large_and_consistent(self):
        self.assertGreaterEqual(len(set(exp._COMPANIES.names.values())), 250)
        self.assertEqual(exp._COMPANIES.conflicts, [])
        self.assertEqual(exp._LOCATIONS.conflicts, [])

    def test_ambiguous_words(self):
        self.assertIsNone(exp.classify("Zoom call interview with a startup", "")["company"])
        self.assertIsNone(exp.classify("H1B Visa interview experience", "")["company"])
        self.assertEqual(exp.classify("Visa SDE 2 interview experience", "")["company"], "Visa")
        self.assertEqual(exp.classify("Target | SDE 2 | Bangalore", "")["company"], "Target")


class SourceItems(unittest.TestCase):
    """Turning raw source payloads into rows, without network access."""

    def test_leetcode_node(self):
        node = {"topicId": 8630002, "slug": "google-l4", "title": "Google | L4 | Interview Experience | India",
                "createdAt": "2026-11-30T16:40:08.354177+00:00",
                "reactions": [{"count": 7, "reactionType": "UPVOTE"}, {"count": 1, "reactionType": "THUMBS_DOWN"}],
                "tags": [{"name": "Python", "tagType": "COMPANY"}, {"name": "Google", "tagType": "COMPANY"},
                         {"name": "Interview", "tagType": None}],
                "topic": {"id": 1, "topLevelCommentCount": 3}}
        item = exp._lc_item(node, "Experience: 3.5 years\nLocation: Bangalore\n" + ROUNDS)
        self.assertEqual(item["id"], "leetcode:8630002")
        self.assertEqual(item["url"], "https://leetcode.com/discuss/post/8630002/google-l4/")
        self.assertEqual((item["company"], item["level"], item["location"], item["yoe"]), ("Google", "SDE2", "Bangalore", 3.5))
        self.assertEqual((item["score"], item["comments"]), (7, 3))
        self.assertEqual(item["posted_at"], "2026-11-30T16:40:08+00:00")
        tags = json.loads(item["tags"])
        self.assertIn("DSA", tags)
        self.assertNotIn("Interview", tags)
        question = dict(node, title="Did anyone attend Google interviews this week?")
        self.assertIsNone(exp._lc_item(question, "Did anyone attend? Please share."))

    def test_reddit_post(self):
        post = {"id": "1x4riak", "title": "My interview experience for compiler developer role at Vicharak",
                "selftext": "Sharing my experience.\n" + ROUNDS, "link_flair_text": "Interviews",
                "subreddit": "developersIndia", "permalink": "/r/developersIndia/comments/1x4riak/my_interview/",
                "created_utc": 1791881533.0, "score": 12, "num_comments": 4, "is_self": True}
        item = exp._reddit_item(post)
        self.assertEqual(item["id"], "reddit:1x4riak")
        self.assertEqual(item["url"], "https://www.reddit.com/r/developersIndia/comments/1x4riak/my_interview/")
        self.assertEqual((item["location"], item["score"], item["comments"]), ("India", 12, 4))
        self.assertIn("r/developersIndia", json.loads(item["tags"]))
        self.assertIsNone(exp._reddit_item(dict(post, selftext="[removed]")))
        self.assertIsNone(exp._reddit_item(dict(post, removed_by_category="moderator")))

    def test_gfg_article(self):
        article = {"article_id": 6085232, "article_title": "Juspay Interview Experience for SDE",
                   "article_excrpt": "Company: Juspay Role: SDE intern...",
                   "article_link": "https://www.geeksforgeeks.org/interview-experiences/juspay-sde/",
                   "last_modified_at": "2026-11-18T17:56:25",
                   "article_tags": [{"tag_name": "Interview Experiences"}, {"tag_name": "On-Campus"}]}
        item = exp._gfg_item(article)
        self.assertEqual(item["id"], "gfg:6085232")
        self.assertEqual(item["company"], "Juspay")
        self.assertEqual(item["posted_at"], "2026-11-18T12:26:25+00:00")  # IST -> UTC
        self.assertEqual(item["content"], "")
        self.assertTrue(item["summary"].startswith("Company: Juspay"))
        detail = {"content": "Final Result: Selected\n" + ROUNDS, "likes": 5, "posted": "2026-10-16T12:18:00+00:00"}
        full = exp._gfg_item(article, detail)
        self.assertEqual((full["outcome"], full["score"], full["posted_at"]), ("offer", 5, "2026-10-16T12:18:00+00:00"))


def _row(native_id, title, company, level, source="leetcode", posted="2026-11-01T00:00:00+00:00", score=1,
         content="Body text " + ROUNDS):
    cls = {"company": company, "level": level, "role": "SDE", "location": None, "yoe": None, "outcome": "unknown"}
    return exp._item(source, native_id, f"https://example.com/{source}/{native_id}", title, content, cls, posted, score,
                     2, ["Tag"])


class Storage(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.DB_PATH, _TEST_DB)
        self.assertNotEqual(Path(db.DB_PATH).resolve(), Path(_LIVE_DB).resolve())
        exp.ensure_schema()
        with db.connect() as conn:
            conn.execute("DELETE FROM experiences")
        rows = [
            _row("1", "Amazon SDE1 interview", "Amazon", "SDE1", posted="2026-11-05T00:00:00+00:00", score=10),
            _row("2", "Amazon SDE2 onsite", "Amazon", "SDE2", posted="2026-11-04T00:00:00+00:00", score=3),
            _row("3", "Google L4 loop", "Google", "SDE2", source="reddit", posted="2026-11-03T00:00:00+00:00", score=30),
            _row("4", "Flipkart machine coding", "Flipkart", "SDE1", source="gfg", posted="2026-11-02T00:00:00+00:00"),
            _row("5", "Atlassian intern", "Atlassian", "Intern", source="gfg", posted=None),
        ]
        self.assertEqual(exp._upsert(rows), 5)
        with db.connect() as conn:
            conn.execute("UPDATE experiences SET first_seen='2026-01-01T00:00:00+00:00'")
            conn.execute("UPDATE experiences SET first_seen='2026-06-01T00:00:00+00:00' WHERE id IN "
                         "('leetcode:2', 'reddit:3')")

    def test_schema_and_indexes(self):
        with db.connect() as conn:
            columns = [row["name"] for row in conn.execute("PRAGMA table_info(experiences)")]
            indexes = {row["name"] for row in conn.execute("PRAGMA index_list(experiences)")}
        self.assertEqual(columns, ["id", "source", "url", "title", "company", "level", "role", "location", "yoe",
                                   "outcome", "posted_at", "first_seen", "score", "comments", "summary", "content",
                                   "tags"])
        self.assertTrue({"experiences_company", "experiences_level", "experiences_posted_at",
                         "experiences_first_seen"} <= indexes)

    def test_query_filters(self):
        self.assertEqual(exp.query()["total"], 5)
        self.assertEqual(exp.query(company="amazon")["total"], 2)
        self.assertEqual(exp.query(company="AWS")["total"], 2)
        self.assertEqual(exp.query(company="AMAZON", level="sde-1")["total"], 1)
        self.assertEqual(exp.query(level="SDE2")["total"], 2)
        self.assertEqual(exp.query(level=["SDE1", "Intern"])["total"], 3)
        self.assertEqual(exp.query(level="SDE1,SDE2")["total"], 4)
        self.assertEqual(exp.query(source="gfg")["total"], 2)
        self.assertEqual(exp.query(q="machine coding")["total"], 1)
        self.assertEqual(exp.query(q="google")["total"], 1)
        self.assertEqual(exp.query(q="100%_off")["total"], 0)
        self.assertEqual(exp.query(new_since="2026-03-01T00:00:00Z")["total"], 2)
        self.assertEqual(exp.query(company="Nobody")["total"], 0)

    def test_query_items_and_sorting(self):
        page = exp.query(limit=2, offset=0)
        self.assertEqual((page["total"], len(page["items"])), (5, 2))
        item = page["items"][0]
        self.assertNotIn("content", item)
        self.assertEqual(item["tags"][0], "Tag")
        self.assertEqual([i["id"] for i in exp.query(sort="recent")["items"]][:4],
                         ["leetcode:1", "leetcode:2", "reddit:3", "gfg:4"])
        self.assertEqual(exp.query(sort="top")["items"][0]["id"], "reddit:3")
        self.assertEqual({i["id"] for i in exp.query(sort="new", limit=2)["items"]}, {"leetcode:2", "reddit:3"})
        self.assertEqual(len(exp.query(limit=2, offset=4)["items"]), 1)

    def test_get(self):
        row = exp.get("leetcode:1")
        self.assertIn("Round 1", row["content"])
        self.assertEqual(row["tags"], json.loads(_row("1", "x", "Amazon", "SDE1")["tags"]))
        self.assertIsNone(exp.get("leetcode:404"))

    def test_facets_and_counts(self):
        facets = exp.facets()
        self.assertEqual(facets["companies"][0], ["Amazon", 2])
        self.assertEqual(sorted(name for name, _ in facets["companies"]), ["Amazon", "Atlassian", "Flipkart", "Google"])
        self.assertEqual(facets["levels"], [["SDE1", 2], ["SDE2", 2], ["Intern", 1]])
        self.assertEqual(dict(facets["sources"]), {"leetcode": 2, "gfg": 2, "reddit": 1})
        self.assertEqual(exp.count_new("2026-03-01T00:00:00+00:00"), 2)
        self.assertEqual(exp.count_new("2026-12-01T00:00:00+00:00"), 0)
        self.assertEqual(exp.count_new(None), 5)

    def test_for_company(self):
        result = exp.for_company("Amazon Web Services", limit=1)
        self.assertEqual((result["company"], result["total"], len(result["items"])), ("Amazon", 2, 1))
        self.assertEqual(exp.for_company("")["items"], [])

    def test_reingest_keeps_first_seen_and_updates_counts(self):
        before = exp.get("leetcode:1")
        again = _row("1", "Amazon SDE1 interview (edited)", "Amazon", "SDE1", posted="2026-11-05T00:00:00+00:00",
                     score=99, content="")
        self.assertEqual(exp._upsert([again]), 0)
        after = exp.get("leetcode:1")
        self.assertEqual(after["first_seen"], before["first_seen"])
        self.assertEqual((after["score"], after["title"]), (99, "Amazon SDE1 interview (edited)"))
        self.assertEqual(after["content"], before["content"])  # an empty body never wipes the stored one

    def test_same_url_new_id_updates_existing_row(self):
        clash = _row("1", "Same post, other id", "Amazon", "SDE1")
        clash["id"] = "leetcode:999"
        self.assertEqual(exp._upsert([clash]), 0)
        self.assertIsNone(exp.get("leetcode:999"))
        self.assertEqual(exp.get("leetcode:1")["title"], "Same post, other id")

    def test_refresh_does_not_overlap(self):
        exp._refresh_lock.acquire()
        try:
            result = exp.refresh(max_per_source=1, time_budget=1)
        finally:
            exp._refresh_lock.release()
        self.assertEqual(set(result), set(exp.SOURCES))
        self.assertTrue(all(value["error"] == "refresh already running" for value in result.values()))


if __name__ == "__main__":
    unittest.main()
