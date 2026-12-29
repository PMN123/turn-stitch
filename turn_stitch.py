"""Align whisper.cpp word timestamps with time intervals labeled by speaker."""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path


@dataclass(frozen=True)
class Word:
    start_ms: int
    end_ms: int
    text: str
    speaker: str | None = None
    reason: str = "uncovered"


@dataclass(frozen=True)
class Interval:
    start_ms: int
    end_ms: int
    speaker: str


def require_object(value, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be an object")
    return value


def time_range(obj, where, *, token=False):
    fields = ("from", "to") if token else ("start_ms", "end_ms")
    start, end = (require_object(obj, where).get(key) for key in fields)
    if type(start) is not int or type(end) is not int or start < 0 or end < start:
        raise ValueError(f"{where} requires ordered nonnegative integer milliseconds")
    return start, end


def load_words(data: dict) -> list[Word]:
    """Rebuild space-delimited words, keeping subwords and punctuation together."""
    segments = require_object(data, "transcript").get("transcription")
    if not isinstance(segments, list) or not segments:
        raise ValueError("transcription must be a nonempty array")
    words = []
    for index, segment in enumerate(segments):
        label = f"transcription[{index}]"
        tokens = require_object(segment, label).get("tokens", [])
        if not isinstance(tokens, list):
            raise ValueError(f"{label}.tokens must be an array")
        before = len(words)
        previous_start = -1
        current = None
        for n, item in enumerate(tokens):
            where = f"{label}.tokens[{n}]"
            text = require_object(item, where).get("text")
            if not isinstance(text, str):
                raise ValueError(f"{where}.text must be a string")
            if not text or text.startswith("[_"):
                continue
            if text[0].isspace() and current:
                words.append(current)
                current = None
            if not text.strip():
                continue
            start, end = time_range(item.get("offsets"), where + ".offsets", token=True)
            if start < previous_start:
                raise ValueError(f"{where} is out of order within its segment")
            previous_start = start
            if current is None:
                current = Word(start, end, text.strip())
            else:
                current = replace(current, end_ms=max(current.end_ms, end),
                                  text=current.text + text.strip())
        if current:
            words.append(current)
        if len(words) == before:
            # With no lexical tokens, finer boundaries cannot be recovered.
            text = segment.get("text", "")
            if not isinstance(text, str):
                raise ValueError(f"{label}.text must be a string")
            if text.strip():
                start, end = time_range(segment.get("offsets"), label + ".offsets", token=True)
                words.append(Word(start, end, text.strip()))
    if not words:
        raise ValueError("transcript has no usable words")
    return sorted(words, key=lambda word: word.start_ms)


def load_intervals(data: list) -> list[Interval]:
    """Union overlapping intervals per speaker before counting any coverage."""
    if not isinstance(data, list):
        raise ValueError("speaker intervals must be an array")
    by_speaker = defaultdict(list)
    for index, item in enumerate(data):
        where = f"intervals[{index}]"
        start, end = time_range(item, where)
        speaker = item.get("speaker")
        if not isinstance(speaker, str) or not speaker.strip() or start == end:
            raise ValueError(f"{where} requires a speaker and a positive duration")
        by_speaker[speaker.strip()].append((start, end))
    merged = []
    for speaker, spans in by_speaker.items():
        spans.sort()
        start, end = spans[0]
        for left, right in spans[1:]:
            if left > end:
                merged.append(Interval(start, end, speaker))
                start = left
            end = max(end, right)
        merged.append(Interval(start, end, speaker))
    return sorted(merged, key=lambda interval: interval.start_ms)


def assignments(words: list[Word], intervals: list[Interval]) -> Iterator[tuple[Word, dict[str, int]]]:
    """Yield each assignment with the evidence used to make it."""
    active = []
    cursor = 0
    for word in words:
        while cursor < len(intervals) and intervals[cursor].start_ms < word.end_ms:
            active.append(intervals[cursor])
            cursor += 1
        active = [turn for turn in active if turn.end_ms > word.start_ms]
        coverage = defaultdict(int)
        for turn in active:
            overlap = min(turn.end_ms, word.end_ms) - max(turn.start_ms, word.start_ms)
            if overlap > 0:
                coverage[turn.speaker] += overlap
        best = max(coverage.values(), default=0)
        winners = [speaker for speaker, duration in coverage.items() if duration == best]
        if len(winners) == 1:
            labeled = replace(word, speaker=winners[0], reason="overlap")
        else:
            labeled = replace(word, speaker=None, reason="tie" if winners else "uncovered")
        yield labeled, coverage


def assign(words: list[Word], intervals: list[Interval]) -> list[Word]:
    """Scan sorted inputs. A unique largest positive overlap wins."""
    return [word for word, _ in assignments(words, intervals)]


def group(words: list[Word], max_gap_ms: int = 2000) -> list[Word]:
    """Join adjacent words only if the attribution and pause permit it."""
    if type(max_gap_ms) is not int or max_gap_ms < 0:
        raise ValueError("max_gap_ms must be a nonnegative integer")
    result = []
    for word in words:
        if result:
            last = result[-1]
            if (word.speaker == last.speaker and word.reason == last.reason
                    and word.start_ms - last.end_ms <= max_gap_ms):
                result[-1] = replace(last, text=last.text + " " + word.text,
                                     end_ms=max(last.end_ms, word.end_ms))
                continue
        result.append(word)
    return result


def align(transcript: dict, intervals: list, *, max_gap_ms=2000, words=False) -> list[Word]:
    labeled = assign(load_words(transcript), load_intervals(intervals))
    return labeled if words else group(labeled, max_gap_ms)


def timestamp(ms):
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path, help="whisper.cpp full JSON")
    parser.add_argument("intervals", type=Path, help="speaker intervals in milliseconds")
    parser.add_argument("--json", action="store_true", help="emit structured JSON")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--words", action="store_true", help="keep individual words")
    mode.add_argument("--max-gap-ms", type=int, default=2000, help="largest pause to join (default 2000)")
    review_mode = parser.add_mutually_exclusive_group()
    review_mode.add_argument("--review", type=Path, metavar="OUTPUT.html",
                             help="create a standalone speaker review page")
    review_mode.add_argument("--apply-review", type=Path, metavar="EDITS.json",
                             help="apply a saved review before grouping")
    args = parser.parse_args()
    if args.review and (args.words or args.json):
        parser.error("--review cannot be combined with --words or --json")
    try:
        transcript = json.loads(args.transcript.read_text(encoding="utf-8"))
        intervals = json.loads(args.intervals.read_text(encoding="utf-8"))
        if args.review or args.apply_review:
            import review

            words = load_words(transcript)
            spans = load_intervals(intervals)
            source = review.source_id(words, spans)
            if args.review:
                review.write_page(args.review, source, assignments(words, spans), spans, args.max_gap_ms)
                return
            labeled = review.apply_edits(args.apply_review, source, assign(words, spans), spans)
            rows = labeled if args.words else group(labeled, args.max_gap_ms)
        else:
            rows = align(transcript, intervals, max_gap_ms=args.max_gap_ms, words=args.words)
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps([asdict(row) for row in rows], ensure_ascii=False, indent=2))
    else:
        for row in rows:
            speaker = row.speaker or f"? ({row.reason})"
            print(f"[{timestamp(row.start_ms)}] {speaker}  {row.text}")


if __name__ == "__main__":
    main()
