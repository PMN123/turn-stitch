"""End-to-end tests for exporting and applying an offline speaker review."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import review
from turn_stitch import Interval, Word


ROOT = Path(__file__).resolve().parent


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.transcript = ROOT / "examples" / "whisper.json"
        self.speakers = ROOT / "examples" / "speakers.json"
        self.page = self.folder / "review.html"
        self.saved = self.folder / "edits.json"

    def cli(self, *options, fails=False):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "turn_stitch.py"),
             self.transcript, self.speakers, *options],
            cwd=self.folder, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 2 if fails else 0, result.stderr)
        if fails:
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        return result.stdout

    def export(self, *options):
        self.assertEqual(self.cli("--review", self.page, *options), "")
        script = re.search(r"""<script\b[^>]*\btype=["']application/json["'][^>]*>(.*?)</script>""",
                           self.page.read_text(encoding="utf-8"), re.DOTALL)
        self.assertIsNotNone(script)
        self.assertNotRegex(script[1], r"[<>&]")
        return json.loads(script[1])

    def test_round_trip(self):
        data = self.export("--max-gap-ms", "5")
        if os.name == "posix":
            self.assertEqual(self.page.stat().st_mode & 0o077, 0)
        self.assertEqual(data["version"], 1)
        self.assertRegex(data["source"], "^[0-9a-f]{64}$")
        self.assertEqual(data["max_gap_ms"], 5)
        self.assertEqual(data["words"][7]["coverage"], [["A", 300], ["B", 300]])
        self.assertEqual(data["words"][8]["coverage"], [])
        original = json.loads(self.cli("--words", "--json"))
        self.assertEqual([{k: v for k, v in w.items() if k != "coverage"}
                          for w in data["words"]], original)
        edits = [{"index": 0, "speaker": None}, {"index": 7, "speaker": "A"},
                 {"index": 8, "speaker": "A"}]
        self.saved.write_text(json.dumps({"version": 1, "source": data["source"], "edits": edits}))
        opts = ("--apply-review", self.saved)
        rows = json.loads(self.cli(*opts, "--words", "--json"))
        for edit in edits:
            original[edit["index"]].update(reason="manual", speaker=edit["speaker"])
        self.assertEqual(rows, original)
        self.assertIn("? (manual)  Paint", self.cli(*opts))
        self.assertEqual(json.loads(self.cli(*opts, "--json"))[-1]["text"], "Blue? Maybe.")
        self.assertEqual(json.loads(self.cli(*opts, "--json", "--max-gap-ms", "5"))[-1]["text"],
                         "Maybe.")

    def test_html_safe_and_preserves_text(self):
        value = '</script><script>alert("&")</script> ✨ café \u2028 __REVIEW_DATA__'
        self.transcript = self.folder / "input.json"
        self.transcript.write_text(json.dumps({"transcription": [
            {"text": value, "offsets": {"from": 1, "to": 8}}]}))
        self.speakers = self.folder / "speakers.json"
        self.speakers.write_text(json.dumps([{"speaker": value, "start_ms": 1, "end_ms": 5},
                                             {"speaker": value, "start_ms": 2, "end_ms": 7}]))
        data = self.export()
        self.assertEqual(data["words"][0]["text"], value)
        self.assertEqual(data["words"][0]["coverage"], [[value, 6]])
        self.assertEqual(data["intervals"], [{"speaker": value, "start_ms": 1, "end_ms": 7}])

    def test_source_uses_normalized_inputs(self):
        source = self.export()["source"]
        original = json.loads(self.speakers.read_text())
        self.speakers = self.folder / "speakers.json"
        self.speakers.write_text(json.dumps(original[::-1] + original))
        self.saved.write_text(json.dumps({"version": 1, "source": source, "edits": []}))
        self.cli("--apply-review", self.saved)
        original[0]["end_ms"] += 1
        self.speakers.write_text(json.dumps(original))
        self.assertIn("does not match", self.cli("--apply-review", self.saved, fails=True))
        self.assertNotEqual(review.source_id([Word(0, 1, "yes")], []),
                            review.source_id([Word(0, 1, "no")], []))

    def test_invalid_output_and_incompatible_options(self):
        for options in [("--json",), ("--words",), ("--apply-review", self.saved),
                        ("--max-gap-ms", "-1"), ("--max-gap-ms", str(2**53))]:
            with self.subTest(options=options):
                self.cli("--review", self.page, *options, fails=True)
                self.assertFalse(self.page.exists())
        self.cli("--review", self.saved, fails=True)
        self.assertFalse(self.saved.exists())
        self.page.write_text("preserve")
        self.cli("--review", self.page, fails=True)
        self.assertEqual(self.page.read_text(), "preserve")
        self.speakers = self.folder / "speakers.json"
        self.speakers.write_text(json.dumps([{"speaker": "A", "start_ms": 0, "end_ms": 2**53}]))
        self.assertIn("timestamps", self.cli("--review", self.folder / "new.html", fails=True))

    def test_malformed_review(self):
        edit = {"index": 0, "speaker": "A"}
        valid = {"version": 1, "source": "id", "edits": [edit]}
        cases = [[], {}, {**valid, "extra": True}, {**valid, "version": True},
                 {**valid, "version": 2}, {**valid, "edits": {}}]
        bad_edits = [None, {}, "x", {**edit, "text": "bad"}]
        bad_edits += [{**edit, "speaker": name} for name in ["B", "", [], 1]]
        bad_edits += [{**edit, "index": i} for i in [-1, 1, 0.0, False, "0"]]
        cases += [{**valid, "edits": [bad]} for bad in bad_edits]
        cases.append({**valid, "edits": [edit, edit]})
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.saved.write_text(json.dumps(case))
                review.apply_edits(self.saved, "id", [Word(0, 10, "one")], [Interval(0, 10, "A")])
        self.saved.write_text('{"version":1,"version":1}')
        self.assertIn("duplicate key", self.cli("--apply-review", self.saved, fails=True))
        self.saved.write_text("{")
        self.cli("--apply-review", self.saved, fails=True)


if __name__ == "__main__":
    unittest.main()
