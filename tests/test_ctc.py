"""Offline tests for salary (CTC) extraction: wording -> lakhs per annum, structured API values, false-positive guards,
fields() precedence and the ctc keys added by sources._build.

Run from the project root: python -m unittest discover -s tests -p "test_ctc.py" -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jobapp import aggregators, ctc, sources  # noqa: E402

NONE = {"ctc_min": None, "ctc_max": None, "ctc_text": None}


class PayAssertions(unittest.TestCase):
    def assertPay(self, result, low, high, text=None):
        self.assertIsNotNone(result, "expected a salary, got None")
        for key, expected in (("min", low), ("max", high)):
            if expected is None:
                self.assertIsNone(result[key], f"{key} should be None in {result}")
            else:
                self.assertAlmostEqual(result[key], expected, places=2, msg=f"{key} in {result}")
        if text is not None:
            self.assertEqual(result["text"], text)

    def assertParses(self, text, low, high):
        with self.subTest(text=text):
            self.assertPay(ctc.parse(text), low, high)

    def assertNoPay(self, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(ctc.parse(text))


class IndianFormatTests(PayAssertions):
    def test_lpa_range_with_hyphen(self):
        self.assertPay(ctc.parse("12-18 LPA"), 12, 18, "12-18 LPA")

    def test_lpa_range_with_to(self):
        self.assertParses("12 to 18 lpa", 12, 18)

    def test_single_lpa_sets_both_bounds(self):
        self.assertPay(ctc.parse("CTC: 4 LPA"), 4, 4, "CTC: 4 LPA")

    def test_rupee_lakh_suffix(self):
        self.assertParses("₹12L - ₹18L", 12, 18)
        self.assertParses("₹20L - ₹40L", 20, 40)

    def test_lakhs_word(self):
        self.assertParses("12-18 Lakhs", 12, 18)
        self.assertParses("Rs. 3.5 lakh - Rs. 4.5 lakh p.a.", 3.5, 4.5)

    def test_lacs_per_annum(self):
        self.assertParses("15 Lacs P.A.", 15, 15)
        self.assertParses("4-6 Lacs P.A.", 4, 6)
        self.assertParses("1.75-3 Lacs PA", 1.75, 3)

    def test_compact_lac_spellings(self):
        self.assertParses("Salary package - 2.5lacs to 3 lacs", 2.5, 3)
        self.assertParses("Salary : 2Lac To 5Lac", 2, 5)

    def test_crore(self):
        self.assertParses("1.2 Cr", 120, 120)
        self.assertParses("₹1.2 crore", 120, 120)

    def test_indian_digit_grouping(self):
        self.assertParses("INR 12,00,000 - 18,00,000", 12, 18)
        self.assertParses("Rs.3,60,000/- per annum", 3.6, 3.6)

    def test_western_digit_grouping(self):
        self.assertParses("₹1,200,000 - ₹1,800,000", 12, 18)
        self.assertParses("₹4,408,400", 44.08, 44.08)

    def test_linkedin_per_year_amounts(self):
        self.assertParses("₹1,200,000.00/yr - ₹1,800,000.00/yr", 12, 18)
        self.assertParses("Pay: ₹400,000.00 - ₹1,000,000.00 per year.", 4, 10)

    def test_bare_number_after_pay_keyword_is_lakhs(self):
        self.assertPay(ctc.parse("CTC: 12-15"), 12, 15, "CTC: 12-15")
        self.assertParses("Salary: Rs 4.5", 4.5, 4.5)

    def test_bare_absolute_amount_after_pay_keyword(self):
        self.assertParses("Salary Range: 6,00,000 - 9,00,000", 6, 9)
        self.assertParses("Salary range:\n25000 - 35000 per month", 3, 4.2)
        self.assertParses("3,60,000 - 4,80,000 PA", 3.6, 4.8)

    def test_separators(self):
        self.assertParses("CTC - 3 - 3.6 LPA", 3, 3.6)
        self.assertParses("Salary: ₹4–10 LPA", 4, 10)
        self.assertParses("between 10 and 15 LPA", 10, 15)

    def test_mangled_rupee_sign(self):
        self.assertParses("Compensation: Up to ?20 LPA", None, 20)
        self.assertParses("Salary : competitive, up to ?16 LPA.", None, 16)


class PeriodTests(PayAssertions):
    def test_per_month(self):
        self.assertParses("₹45,000 per month", 5.4, 5.4)

    def test_a_month_range(self):
        self.assertParses("₹25,000 - ₹35,000 a month", 3, 4.2)

    def test_slash_month_and_pm(self):
        self.assertParses("₹30,000/month", 3.6, 3.6)
        self.assertParses("₹30,000 pm", 3.6, 3.6)
        self.assertParses("Stipend: 15k/month", 1.8, 1.8)

    def test_month_named_before_the_amount(self):
        self.assertParses("Monthly stipend: ₹15,000", 1.8, 1.8)
        self.assertParses("Remuneration: 25-30K per month", 3, 3.6)

    def test_hourly(self):
        self.assertParses("$40/hr", 70.72, 70.72)
        self.assertParses("$50-$75 /hour", 88.4, 132.6)

    def test_daily(self):
        self.assertParses("₹2,000 per day", 5.2, 5.2)

    def test_weekly(self):
        self.assertParses("$1,000 per week", 44.2, 44.2)


class BoundTests(PayAssertions):
    def test_up_to_sets_only_max(self):
        self.assertParses("up to 16 LPA", None, 16)
        self.assertParses("Budget: Upto ₹12 LPA", None, 12)

    def test_plus_sets_only_min(self):
        self.assertParses("12+ LPA", 12, None)
        self.assertParses("$80k+", 68, None)

    def test_starting_from_sets_only_min(self):
        self.assertParses("starting from ₹6 LPA", 6, None)

    def test_swaps_reversed_range(self):
        self.assertParses("18-12 LPA", 12, 18)

    def test_rejects_implausible_amounts(self):
        self.assertNoPay("₹10 per month", "₹600 crore", "$800K - $1.6M", "Pay: $50–100")


class ForeignCurrencyTests(PayAssertions):
    def test_dollar_k_range(self):
        self.assertParses("$80k-$120k", 68, 102)
        self.assertParses("$100K - $150K", 85, 127.5)

    def test_currency_code(self):
        self.assertParses("USD 90,000", 76.5, 76.5)
        self.assertParses("$ 21,380.00 to $26,725 USD", 18.17, 22.72)

    def test_euro_and_pound(self):
        self.assertParses("€60k", 55.2, 55.2)
        self.assertParses("£50,000", 54, 54)

    def test_other_currencies(self):
        self.assertParses("CA$195.8K – CA$245.8K", 121.4, 152.4)
        self.assertParses("A$117K", 65.52, 65.52)
        self.assertParses("S$90,000", 57.6, 57.6)
        self.assertParses("AED 20,000 per month", 55.2, 55.2)

    def test_millions_in_salary_fields(self):
        self.assertParses("₹4M - ₹7M INR", 40, 70)
        self.assertParses("₹1.25M - ₹2.49M INR", 12.5, 24.9)

    def test_decimal_comma(self):
        self.assertParses("$35,3k- $52k", 30.0, 44.2)

    def test_rate_table(self):
        self.assertEqual(ctc.INR_PER_UNIT, {"INR": 1.0, "USD": 85.0, "EUR": 92.0, "GBP": 108.0, "CAD": 62.0,
                                            "AUD": 56.0, "SGD": 64.0, "AED": 23.0})
        self.assertEqual(ctc.PER_YEAR, {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080})


class FalsePositiveTests(PayAssertions):
    def test_experience_ranges(self):
        self.assertNoPay("2-4 years", "3+ yrs", "Experience : INR 2 - 5 years", "0-2 years of experience")

    def test_retirement_plans(self):
        self.assertNoPay("401(k) matching", "Competitive salary and 401k matching")

    def test_funding_and_valuation(self):
        self.assertNoPay("raised $50M in Series B", "Series B funded", "valued at $1.4 billion",
                         "Razorpay processes $180+ billion in annualized transactions", "$7 billion in ecosystem value")

    def test_revenue_and_turnover(self):
        self.assertNoPay("₹500 crore revenue", "with INR 2200+ Crores turnover (FY 2024-25)")

    def test_head_and_customer_counts(self):
        self.assertNoPay("50,000+ customers", "serving 10 lakh+ merchants", "Join 2,000+ engineers")

    def test_dates(self):
        self.assertNoPay("Founded in 2015", "Salary: 2025 batch", "Q3 2025 roadmap", "Joining date: 15 Jan 2027")

    def test_phone_numbers(self):
        self.assertNoPay("Call +91 9876543210", "CTC 9876543210", "Salary- best hike on last ctc | WhatsApp 9028300359")

    def test_percentages(self):
        self.assertNoPay("20% hike", "Salary hike of 30%", "Yearly bonuses of up to 40% of your annual salary")

    def test_undisclosed_pay(self):
        self.assertNoPay("Not disclosed", "Competitive salary", "Best in industry", "Salary: As per industry standards",
                         "Budget / CTC Range: As per the standards")

    def test_benefits_are_not_salary(self):
        self.assertNoPay("A USD$500 Home office setup", "Personal learning and development budget of USD 2,000 per year",
                         "INR 75,000 Joining Bonus", "Rs 5 lakh health insurance", "relocation package of $5,000",
                         "Reward Program providing benefits of up to 1.5 Lakhs per annum")

    def test_fees_and_bonds(self):
        self.assertNoPay("Course fee ₹5,000", "Service bond of ₹2,00,000 for 2 years")

    def test_foreign_scoped_ranges(self):
        self.assertNoPay("US Base Salary Pay Range\n$125,000 — $175,000 USD",
                         "The minimum base salary for this role is $120,000 if located in New York.",
                         "Based in Colorado, Hawaii, Illinois: $119,600 - $149,500.",
                         "CAN Pay Range\n$191,620 — $239,860 CAD")

    def test_per_task_gig_rates(self):
        self.assertNoPay("US$400-US$1,000 per task", "Payment will be US$ 60 per approved task")

    def test_numbers_after_pay_keyword_that_are_not_amounts(self):
        self.assertNoPay("1. Competitive Salary\n2. Industry's best ESOPs", "Package: 5 days working",
                         "Salary: 2 rounds of interview", "Stipend: 6 months", "Life insurance at 4x salary")

    def test_times_and_versions(self):
        self.assertNoPay("Shift 9:30 AM - 6:30 PM", "Version 2.5 release", "Python 3.11")

    def test_keeps_salary_next_to_benefit_words(self):
        self.assertParses("INR 6.25 LPA + INR 75,000 Joining Bonus", 6.25, 6.25)
        self.assertParses("Salary : $150,000-$200,000 + Equity", 127.5, 170)
        self.assertParses("Base salary excluding bonus: ₹20 LPA", 20, 20)
        self.assertParses("Cost to company (CTC): 12 LPA", 12, 12)
        self.assertParses("Annual base salary range (excluding equity and bonus):\n₹4,408,400 — ₹4,408,400 INR",
                          44.08, 44.08)

    def test_skips_experience_to_reach_the_salary(self):
        self.assertPay(ctc.parse("Experience : 2 - 4 years | CTC : 12 to 16 LPA | Location : Hyderabad"), 12, 16,
                       "CTC : 12 to 16 LPA")

class FromFieldsTests(PayAssertions):
    def test_annual_inr_amounts_keep_original_wording(self):
        self.assertPay(ctc.from_fields(175000, 300000, "INR", "year", "1.75-3 Lacs PA"), 1.75, 3, "1.75-3 Lacs PA")

    def test_small_inr_values_are_lakhs(self):
        self.assertPay(ctc.from_fields(22, 27), 22, 27, "22 - 27 LPA")
        self.assertPay(ctc.from_fields(None, 12), None, 12, "up to 12 LPA")

    def test_monthly_and_hourly(self):
        self.assertPay(ctc.from_fields(18000, 45000, "INR", "MONTHLY"), 2.16, 5.4, "INR 18,000 - 45,000 per month")
        self.assertPay(ctc.from_fields(40, 140, "USD", "hourly"), 70.72, 247.52)

    def test_api_interval_and_currency_spellings(self):
        for period in ("year", "per-year-salary", "1 YEAR", "YEARLY", "annual", "yearly"):
            with self.subTest(period=period):
                self.assertPay(ctc.from_fields(1200000, None, "INR", period), 12, None)
        self.assertPay(ctc.from_fields(10, None, "USD", "per-hour-wage"), 17.68, None)
        self.assertPay(ctc.from_fields(100000, None, "usd"), 85, None)
        self.assertPay(ctc.from_fields(100000, None, "$"), 85, None)
        self.assertPay(ctc.from_fields(1200000, None, "₹"), 12, None)

    def test_zero_or_missing_means_unstated(self):
        self.assertIsNone(ctc.from_fields(0, 0, "USD"))
        self.assertIsNone(ctc.from_fields())
        self.assertIsNone(ctc.from_fields(None, None, "INR", "year"))
        self.assertIsNone(ctc.from_fields(0, 0, text="Not disclosed"))

    def test_unknown_currency_or_period(self):
        self.assertIsNone(ctc.from_fields(11659000, 13213667, "JPY", "per-year-salary"))
        self.assertIsNone(ctc.from_fields(100000, None, "INR", "one-time"))

    def test_drops_one_impossible_bound(self):
        self.assertPay(ctc.from_fields(170000, 200000000, "USD", "yearly"), 144.5, None)
        self.assertIsNone(ctc.from_fields(10, 20, "USD", "year"))

    def test_text_is_parsed_when_numbers_are_missing(self):
        self.assertPay(ctc.from_fields(text="4-6 Lacs P.A."), 4, 6, "4-6 Lacs P.A.")

    def test_label_without_figures_gets_the_amount(self):
        result = ctc.from_fields(4408400, 4408400, "INR", "year", "Annual base salary range (excluding equity and bonus):")
        self.assertPay(result, 44.08, 44.08, "Annual base salary range (excluding equity and bonus): INR 4,408,400 per year")

    def test_foreign_scoped_label(self):
        self.assertIsNone(ctc.from_fields(120000, 150000, "USD", "year", "US Pay Range"))
        self.assertPay(ctc.from_fields(120000, 150000, "USD", "year", "Pay Range"), 102, 127.5)

    def test_swaps_and_string_numbers(self):
        self.assertPay(ctc.from_fields(300000, 175000), 1.75, 3)
        self.assertPay(ctc.from_fields("1,75,000", "3,00,000"), 1.75, 3)


class FieldsTests(unittest.TestCase):
    def test_structured_dict_beats_description(self):
        self.assertEqual(ctc.fields({"min": 1000000, "max": 1200000}, "CTC: 30 LPA"),
                         {"ctc_min": 10.0, "ctc_max": 12.0, "ctc_text": "INR 1,000,000 - 1,200,000 per year"})

    def test_salary_string_beats_description(self):
        self.assertEqual(ctc.fields("4-6 Lacs P.A.", "CTC: 30 LPA"),
                         {"ctc_min": 4.0, "ctc_max": 6.0, "ctc_text": "4-6 Lacs P.A."})

    def test_unusable_salary_falls_back_to_description(self):
        self.assertEqual(ctc.fields("Not disclosed", "Role: SDE\nCTC: 8-10 LPA"),
                         {"ctc_min": 8.0, "ctc_max": 10.0, "ctc_text": "CTC: 8-10 LPA"})
        self.assertEqual(ctc.fields({"min": 0, "max": 0, "currency": "USD"}, "Salary: $80k-$120k")["ctc_max"], 102.0)

    def test_list_of_candidates_first_usable_wins(self):
        self.assertEqual(ctc.fields(["Not disclosed", {"min": 22, "max": 27}, "30 LPA"], ""),
                         {"ctc_min": 22.0, "ctc_max": 27.0, "ctc_text": "22 - 27 LPA"})

    def test_description_reads_pay_sentences_only(self):
        description = ("We raised $50M in Series B and serve 50,000+ customers.\nWe spent $2,000,000 on research.\n"
                       "You need 2-4 years of experience.\nCompensation: ₹12-18 LPA plus ESOPs.")
        self.assertEqual(ctc.fields(None, description),
                         {"ctc_min": 12.0, "ctc_max": 18.0, "ctc_text": "Compensation: ₹12-18 LPA"})

    def test_amount_on_the_line_after_a_pay_heading(self):
        description = ("Pay Transparency Notice: base salary can range as detailed below.\n"
                       "Annual base salary range (excluding equity and bonus):\n₹4,408,400 — ₹4,408,400 INR\n"
                       "Application Limit: Candidates may submit a maximum of 3 applications.")
        self.assertEqual(ctc.fields(None, description),
                         {"ctc_min": 44.08, "ctc_max": 44.08,
                          "ctc_text": "Annual base salary range (excluding equity and bonus): ₹4,408,400 — ₹4,408,400 INR"})

    def test_first_good_match_wins(self):
        description = "Salary: Not disclosed.\nSalary: 8-10 LPA for SDE-1. Salary: 15-20 LPA for SDE-2."
        self.assertEqual(ctc.fields(None, description)["ctc_min"], 8.0)

    def test_nothing_stated(self):
        self.assertEqual(ctc.fields(), NONE)
        self.assertEqual(ctc.fields(None, None), NONE)
        self.assertEqual(ctc.fields("", "Competitive salary. 2-4 years of experience. Founded in 2015."), NONE)

    def test_ctc_text_is_trimmed(self):
        result = ctc.fields({"min": 1200000, "text": "Salary " + "x" * 300})
        self.assertLessEqual(len(result["ctc_text"]), ctc.TEXT_LIMIT)
        self.assertTrue(result["ctc_text"].endswith("…"))


class BuildTests(unittest.TestCase):
    ARGS = ("test", "ctc-1", "Acme", "Software Engineer", "Bengaluru, India", "https://example.com/jobs/1", None, None)

    def test_build_adds_ctc_from_description(self):
        job = sources._build(*self.ARGS, "Build APIs in Go.\nCTC: 8-10 LPA", 2)
        self.assertEqual((job["ctc_min"], job["ctc_max"], job["ctc_text"]), (8.0, 10.0, "CTC: 8-10 LPA"))

    def test_build_prefers_structured_salary(self):
        job = sources._build(*self.ARGS, "CTC: 8-10 LPA", 2, salary={"min": 1200000, "max": 1500000})
        self.assertEqual((job["ctc_min"], job["ctc_max"]), (12.0, 15.0))

    def test_build_keeps_positional_exp_and_has_none_keys_without_pay(self):
        job = sources._build(*self.ARGS, "Build APIs in Go.", 2, 1)
        self.assertEqual(job["exp_min"], 1)
        for key in ("ctc_min", "ctc_max", "ctc_text"):
            self.assertIn(key, job)
            self.assertIsNone(job[key])

    def test_ineligible_job_is_still_rejected(self):
        self.assertIsNone(sources._build("test", "ctc-uk", "Acme", "Software Engineer", "London, UK",
                                         "https://example.com/jobs/2", None, None, "CTC: 8-10 LPA", 2))
        sources._rejected.discard("test:ctc-uk")


class SourceSalaryTests(PayAssertions):
    """The salary payloads each fetcher passes to _build, shaped like the live API responses."""

    def test_naukri(self):
        item = {"salaryDetail": {"minimumSalary": 175000, "maximumSalary": 300000, "currency": "INR",
                                 "hideSalary": False},
                "placeholders": [{"type": "experience", "label": "0-2 Yrs"}, {"type": "salary", "label": "1.75-3 Lacs PA"}]}
        self.assertEqual(ctc.fields(aggregators._naukri_salary(item)),
                         {"ctc_min": 1.75, "ctc_max": 3.0, "ctc_text": "1.75-3 Lacs PA"})
        hidden = {"salaryDetail": {"minimumSalary": 0, "maximumSalary": 0, "currency": "INR", "hideSalary": True},
                  "placeholders": [{"type": "salary", "label": "Not disclosed"}]}
        self.assertEqual(ctc.fields(aggregators._naukri_salary(hidden)), NONE)

    def test_hirist_values_are_lakhs(self):
        self.assertPay(ctc.from_fields(**aggregators._hirist_salary({}, {"minSal": 22, "maxSal": 27, "hideSal": 0})),
                       22, 27)
        self.assertIsNone(aggregators._hirist_salary({"minSal": 0, "maxSal": 0, "hideSal": 1}, {"hideSal": 1}))

    def test_indeed(self):
        item = {"extractedSalary": {"max": 1290000, "min": 800000, "type": "YEARLY"},
                "salarySnippet": {"currency": "INR", "source": "EXTRACTION", "text": "₹8,00,000 - ₹12,90,000 a year"}}
        self.assertEqual(ctc.fields(aggregators._indeed_salary(item)),
                         {"ctc_min": 8.0, "ctc_max": 12.9, "ctc_text": "₹8,00,000 - ₹12,90,000 a year"})
        self.assertIsNone(aggregators._indeed_salary({"salarySnippet": {"currency": "", "salaryTextFormatted": False}}))

    def test_lever(self):
        item = {"salaryRange": {"min": 75645, "currency": "USD", "interval": "per-year-salary", "max": 94556}}
        self.assertPay(ctc.from_fields(**sources._lever_salary(item)), 64.3, 80.37)
        self.assertIsNone(sources._lever_salary({"salaryRange": {"min": 0, "max": 0, "currency": "INR"}}))
        self.assertIsNone(sources._lever_salary({}))

    def test_ashby(self):
        item = {"shouldDisplayCompensationOnJobPostings": True,
                "compensation": {"compensationTierSummary": "$123K – $150K",
                                 "scrapeableCompensationSalarySummary": "$123K - $150K",
                                 "summaryComponents": [{"compensationType": "EquityPercentage", "minValue": 0.1},
                                                       {"compensationType": "Salary", "interval": "1 YEAR",
                                                        "currencyCode": "USD", "minValue": 123000, "maxValue": 150000}]}}
        self.assertEqual(ctc.fields(sources._ashby_salary(item)),
                         {"ctc_min": 104.55, "ctc_max": 127.5, "ctc_text": "$123K – $150K"})
        self.assertIsNone(sources._ashby_salary({**item, "shouldDisplayCompensationOnJobPostings": False}))
        summary_only = {"compensation": {"compensationTierSummary": "₹20L – ₹30L", "summaryComponents": []}}
        self.assertEqual(ctc.fields(sources._ashby_salary(summary_only))["ctc_max"], 30.0)

    def test_greenhouse_prefers_inr_range(self):
        info = {"pay_input_ranges": [
            {"min_cents": 12000000, "max_cents": 15000000, "currency_type": "USD", "title": "US Pay Range"},
            {"min_cents": 440840000, "max_cents": 440840000, "currency_type": "INR",
             "title": "Annual base salary range (excluding equity and bonus):"}]}
        self.assertEqual(ctc.fields(sources._greenhouse_salary(info)),
                         {"ctc_min": 44.08, "ctc_max": 44.08,
                          "ctc_text": "Annual base salary range (excluding equity and bonus): INR 4,408,400 per year"})
        us_only = {"pay_input_ranges": [info["pay_input_ranges"][0]]}
        self.assertEqual(ctc.fields(sources._greenhouse_salary(us_only)), NONE)
        self.assertIsNone(sources._greenhouse_salary({"pay_input_ranges": []}))


if __name__ == "__main__":
    unittest.main()