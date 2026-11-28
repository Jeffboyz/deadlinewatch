"""Verifier + library tests: verbatim proof, conflicts, dedupe."""

import unittest
from datetime import date

from deadlinewatch import library as library_mod
from deadlinewatch.verifier import verify

TODAY = date(2026, 11, 28)


def ev(name="Test Jam", deadline_text="December 18, 2026",
       deadline_iso="2026-12-18", url="https://example.com/x"):
    return {"name": name, "organizer": "", "deadline_text": deadline_text,
            "deadline_iso": deadline_iso, "prize": "", "url": url,
            "source": url}


class TestVerify(unittest.TestCase):
    def test_verified_when_verbatim(self):
        page = "Test Jam\nSubmission deadline: December 18, 2026."
        self.assertEqual(verify(ev(), page, [], today=TODAY)["verdict"], "verified")

    def test_rejected_when_not_verbatim(self):
        page = "Test Jam\nSubmission deadline: December 19, 2026."
        self.assertEqual(verify(ev(), page, [], today=TODAY)["verdict"], "rejected")

    def test_rejected_when_expired(self):
        page = "Old Cup\nSubmission deadline: January 15, 2026."
        e = ev(name="Old Cup", deadline_text="January 15, 2026",
               deadline_iso="2026-01-15")
        self.assertEqual(verify(e, page, [], today=TODAY)["verdict"], "rejected")

    def test_conflict_with_library_needs_review(self):
        page = "Test Jam\nSubmission deadline: December 20, 2026."
        existing = [dict(ev(), deadline_iso="2026-12-18")]
        e = ev(deadline_text="December 20, 2026", deadline_iso="2026-12-20")
        v = verify(e, page, existing, today=TODAY)
        self.assertEqual(v["verdict"], "needs_review")

    def test_unchanged_still_verified(self):
        page = "Test Jam\nSubmission deadline: December 18, 2026."
        existing = [dict(ev())]
        self.assertEqual(verify(ev(), page, existing, today=TODAY)["verdict"], "verified")


class TestLibrary(unittest.TestCase):
    def test_dedupe_and_changelog(self):
        lib = library_mod.empty_library()
        changes = library_mod.apply(lib, [ev()])
        self.assertEqual([c["kind"] for c in changes], ["new"])
        self.assertEqual(len(lib["changelog"]), 1)
        # Second run with the same event: no duplicate, no changelog entry.
        changes = library_mod.apply(lib, [ev()])
        self.assertEqual([c["kind"] for c in changes], ["unchanged"])
        self.assertEqual(len(lib["events"]), 1)
        self.assertEqual(len(lib["changelog"]), 1)

    def test_deadline_change_recorded(self):
        lib = library_mod.empty_library()
        library_mod.apply(lib, [ev()])
        moved = ev(deadline_text="December 20, 2026", deadline_iso="2026-12-20")
        changes = library_mod.apply(lib, [moved])
        self.assertEqual(changes[0]["kind"], "changed")
        self.assertEqual(changes[0]["old_deadline_iso"], "2026-12-18")
        self.assertEqual(lib["events"][0]["deadline_iso"], "2026-12-20")


if __name__ == "__main__":
    unittest.main()
