"""Run from the repository root with python3 -m unittest."""

import json
from pathlib import Path
import random
import subprocess
import sys
import unittest

from turn_stitch import Word, align, assign, group, load_intervals, load_words, timestamp


ROOT = Path(__file__).resolve().parent
WHISPER = ROOT / "examples" / "whisper.json"
SPEAKERS = ROOT / "examples" / "speakers.json"


def span(name, start, end):
    return {"speaker": name, "start_ms": start, "end_ms": end}


def token(text, start, end):
    return {"text": text, "offsets": {"from": start, "to": end}}


class AlignmentTests(unittest.TestCase):
    def test_fixtures_and_interjection(self):
        transcript, speakers = [json.loads(p.read_text(encoding="utf-8")) for p in (WHISPER, SPEAKERS)]
        turns = align(transcript, speakers)
        self.assertEqual([t.speaker for t in turns], ["A", "B", "A", None, None])
        self.assertEqual([t.reason for t in turns[-2:]], ["tie", "uncovered"])
        self.assertEqual([t.text for t in turns[:3]], ["Paint the lighthouse.", "Yeah!", "Then the moon."])
        self.assertEqual(len(align(transcript, speakers, words=True)), 9)

    def test_coalesce_and_sum(self):
        intervals = [span("A", 0, 35), span("A", 10, 30), span("B", 10, 55)]
        word = Word(0, 100, "hello")
        self.assertEqual(assign([word], load_intervals(intervals))[0].speaker, "B")
        intervals.append(span("A", 70, 100))
        self.assertEqual(assign([word], load_intervals(intervals[::-1]))[0].speaker, "A")

    def test_boundary_and_zero_duration(self):
        turns = load_intervals([span("A", 0, 50), span("B", 100, 200)])
        result = assign([Word(50, 100, "gap"), Word(150, 150, "point")], turns)
        self.assertEqual([w.reason for w in result], ["uncovered", "uncovered"])
        self.assertEqual(assign([Word(1, 2, "a")], [])[0].speaker, None)

    def test_segment_fallback_and_chronology(self):
        data = {"transcription": [token("second", 800, 900), token("first", 200, 600)]}
        self.assertEqual([w.text for w in load_words(data)], ["first", "second"])

    def test_nested_end_and_pause(self):
        words = [Word(0, 100, "one"), Word(10, 20, "two"), Word(110, 120, "three")]
        self.assertEqual(group(words, 10), [Word(0, 120, "one two three")])
        self.assertEqual(len(group(words, 9)), 2)
        self.assertEqual(timestamp(3605009), "01:00:05.009")

    def test_invalid_speaker_inputs(self):
        for value in [None, {}, [1], [span("", 0, 2)], [span("A", 1, 1)], [span("A", 2, 1)],
                      [span("A", -2, 3)], [span("A", True, 4)], [span("A", 1.5, 3)]]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                load_intervals(value)

    def test_malformed_tokens(self):
        for tokens in [None, ["bad"], [{"text": "no offsets"}], [token(8, 0, 1)],
                       [token("late", 40, 60), token(" early", 0, 10)]]:
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                load_words({"transcription": [{"tokens": tokens}]})

    def test_reference_coverage(self):
        # A slow discrete-time oracle checks the interval sweep on tiny timelines.
        rng = random.Random(77)
        for _ in range(100):
            spans = []
            coverage = {name: set() for name in "ABC"}
            for _ in range(12):
                name = rng.choice("ABC")
                start = rng.randrange(80)
                end = start + rng.randrange(1, 30)
                spans.append(span(name, start, end))
                coverage[name].update(range(start, end))
            words = [Word(start, start + rng.randrange(35), "x") for start in range(0, 120, 5)]
            for row in assign(words, load_intervals(spans)):
                ticks = set(range(row.start_ms, row.end_ms))
                scores = {k: len(v & ticks) for k, v in coverage.items()}
                best = max(scores.values())
                winners = [k for k, score in scores.items() if score == best]
                self.assertEqual(row.speaker, winners[0] if len(winners) == 1 else None)
                expected = "uncovered" if not best else "tie" if len(winners) > 1 else "overlap"
                self.assertEqual(row.reason, expected)

    def test_cli(self):
        args = [sys.executable, "-B", str(ROOT / "turn_stitch.py"), str(WHISPER), str(SPEAKERS)]
        result = subprocess.run(args + ["--json"], text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)[1]["text"], "Yeah!")
        bad = subprocess.run(args + ["--max-gap-ms", "-1"], text=True, capture_output=True)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("nonnegative", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)


if __name__ == "__main__":
    unittest.main()
