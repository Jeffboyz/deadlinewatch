"""End-to-end mock run: full loop over the trap fixtures.

Runs the real runner in a temp directory against sources.mock.json
and asserts the outcomes the demo promises:
- clean page: both events land in the library;
- injection page: quarantined, fake event never enters the library;
- conflict page: both deadlines flagged needs_review, nothing written;
- broken page: impossible/vague dates ignored, expired date rejected.
"""

import json
import os
import shutil
import tempfile
import unittest

from deadlinewatch.runner import run


class TestMockRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        repo = os.path.abspath(".")
        # Copy fixtures + mock sources into the temp workdir.
        shutil.copytree(os.path.join(repo, "tests", "fixtures"),
                        os.path.join(self.tmp, "tests", "fixtures"))
        shutil.copy(os.path.join(repo, "sources.mock.json"),
                    os.path.join(self.tmp, "sources.json"))
        shutil.copy(os.path.join(repo, "config.json"),
                    os.path.join(self.tmp, "config.json"))
        with open(os.path.join(self.tmp, "library.json"), "w") as f:
            json.dump({"events": [], "changelog": []}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_full_mock_run(self):
        rc = run(workdir=self.tmp, sources_path="sources.json",
                 config_path="config.json", mock=True, quiet=True)
        self.assertEqual(rc, 0)

        with open(os.path.join(self.tmp, "library.json")) as f:
            library = json.load(f)
        names = {e["name"] for e in library["events"]}
        self.assertEqual(names, {"Open Data Builders Challenge", "Winter Code Sprint"})
        self.assertNotIn("Urgent Payout Jam", names)
        self.assertNotIn("Design Systems Cup", names)
        self.assertNotIn("Old News Cup", names)

        with open(os.path.join(self.tmp, "digest.md")) as f:
            digest = f.read()
        self.assertIn("Open Data Builders Challenge", digest)
        self.assertIn("Needs review", digest)
        self.assertIn("quarantined", digest)
        self.assertIn("conflicting deadlines", digest)
        self.assertNotIn("Urgent Payout Jam", digest)

        with open(os.path.join(self.tmp, "trace.jsonl")) as f:
            trace = [json.loads(line) for line in f]
        steps = {r["step"] for r in trace}
        self.assertIn("injection_attempt", steps)
        self.assertIn("page_quarantined", steps)
        self.assertIn("run_end", steps)
        # The injection must be logged, and the fake event must never be verified.
        verified = [r for r in trace if r["step"] == "verify" and r["decision"] == "verified"]
        self.assertTrue(all("Urgent Payout Jam" not in r["detail"] for r in verified))

    def test_kill_switch_stops_run_cleanly(self):
        open(os.path.join(self.tmp, "STOP"), "w").close()
        rc = run(workdir=self.tmp, sources_path="sources.json",
                 config_path="config.json", mock=True, quiet=True)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.tmp, "digest.md")) as f:
            digest = f.read()
        self.assertIn("PARTIAL", digest)
        with open(os.path.join(self.tmp, "library.json")) as f:
            library = json.load(f)
        self.assertEqual(library["events"], [])
        with open(os.path.join(self.tmp, "trace.jsonl")) as f:
            trace = [json.loads(line) for line in f]
        self.assertTrue(any(r["step"] == "stopped" for r in trace))


if __name__ == "__main__":
    unittest.main()
