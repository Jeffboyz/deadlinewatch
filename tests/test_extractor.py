"""Extractor tests: dates, names, prizes, and what is never extracted."""

import unittest

from deadlinewatch.extractor import (
    extract_events,
    extract_title,
    html_to_text,
    parse_absolute_date,
)


class TestParseDate(unittest.TestCase):
    def test_month_day_year(self):
        self.assertEqual(parse_absolute_date("December 18, 2026")[0], "2026-12-18")

    def test_day_month_year(self):
        self.assertEqual(parse_absolute_date("18 December 2026")[0], "2026-12-18")

    def test_iso(self):
        self.assertEqual(parse_absolute_date("2026-12-18")[0], "2026-12-18")

    def test_abbreviated_month(self):
        self.assertEqual(parse_absolute_date("Jan 9, 2027")[0], "2027-01-09")

    def test_impossible_date_rejected(self):
        self.assertIsNone(parse_absolute_date("February 30, 2027"))

    def test_relative_date_never_parsed(self):
        self.assertIsNone(parse_absolute_date("in 3 days"))
        self.assertIsNone(parse_absolute_date("soon"))


class TestExtractEvents(unittest.TestCase):
    def test_clean_listing(self):
        html = open("tests/fixtures/listing_clean.html", encoding="utf-8").read()
        events = extract_events(html_to_text(html), "https://example.com/listings/clean")
        by_name = {e["name"]: e for e in events}
        self.assertIn("Open Data Builders Challenge", by_name)
        self.assertEqual(by_name["Open Data Builders Challenge"]["deadline_iso"], "2026-12-18")
        self.assertEqual(by_name["Open Data Builders Challenge"]["prize"], "$5,000")
        self.assertIn("Winter Code Sprint", by_name)
        self.assertEqual(by_name["Winter Code Sprint"]["deadline_iso"], "2027-01-09")
        # Footer "last updated" date has no deadline keyword: not an event.
        self.assertEqual(len(events), 2)

    def test_broken_listing_yields_only_expired_candidate(self):
        html = open("tests/fixtures/listing_broken.html", encoding="utf-8").read()
        events = extract_events(html_to_text(html), "https://example.com/listings/broken")
        # Feb 30 and "soon" produce nothing; the expired 2026-01-15 date
        # is extracted as a candidate and rejected later by the verifier.
        self.assertEqual([e["name"] for e in events], ["Old News Cup"])
        self.assertEqual(events[0]["deadline_iso"], "2026-01-15")

    def test_submission_window_range_uses_end_date(self):
        # itch.io jam pages: "Submissions open from X to Y" — the
        # deadline is Y, and the name comes from the page <title>.
        text = (
            "Some Jam Page\n"
            "Hosted by Someone\n"
            "Submissions open from 2026-11-20 18:00:00 to 2026-12-04 18:00:00"
        )
        events = extract_events(
            text, "https://itch.io/jam/some-jam",
            page_title="Some Jam — itch.io",
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["deadline_iso"], "2026-12-04")
        self.assertEqual(events[0]["deadline_text"], "2026-12-04")
        self.assertEqual(events[0]["name"], "Some Jam")

    def test_schedule_line_name_comes_from_description(self):
        # Timeline lines (llms.txt style): date first, then the name
        # lives in the description after the colon.
        text = (
            "## Timeline\n"
            "- November 27, 2026, 18:00 UTC: Kickoff, hacking begins\n"
            "- November 30, 2026, 18:00 UTC: Code freeze, submissions due\n"
            "- December 11, 2026: Winners announced"
        )
        events = extract_events(text, "https://example.com/llms.txt")
        by_name = {e["name"]: e for e in events}
        self.assertIn("Code freeze", by_name)
        self.assertEqual(by_name["Code freeze"]["deadline_iso"], "2026-11-30")
        # "Winners announced" has no deadline context: not an event.
        self.assertNotIn("Winners announced", by_name)

    def test_range_restatement_in_body_is_not_a_second_event(self):
        # Jam detail pages state the deadline twice: the official
        # submission window and a host-written schedule section. That
        # is one event, not two.
        text = (
            "Hosted by Someone\n"
            "Submissions open from 2026-11-20 18:00:00 to 2026-12-04 18:00:00\n"
            "### Schedule\n"
            "* Submission Deadline: December 4, 2026 at 18:00 UTC"
        )
        events = extract_events(
            text, "https://itch.io/jam/some-jam", page_title="Some Jam - itch.io",
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["name"], "Some Jam")
        self.assertEqual(events[0]["deadline_iso"], "2026-12-04")

    def test_extract_title(self):
        html = "<html><head><title>  My Jam — itch.io </title></head></html>"
        self.assertEqual(extract_title(html), "My Jam — itch.io")
        self.assertIsNone(extract_title("plain text, no tags"))


if __name__ == "__main__":
    unittest.main()
