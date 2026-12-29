"""Offline review files. Keep the matching and grouping rules in turn_stitch."""

from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path


VERSION = 1
MAX_SAFE_MS = 2**53 - 1
TEMPLATE = Path(__file__).with_name("review.html")
PLACEHOLDER = "__REVIEW_DATA__"


def source_id(words, intervals):
    """Bind indices to the actual word sequence and normalized speaker activity."""
    content = [
        [(w.start_ms, w.end_ms, w.text) for w in words],
        sorted((i.start_ms, i.end_ms, i.speaker) for i in intervals),
    ]
    canonical = json.dumps(content, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def write_page(path, source, assignments, intervals, max_gap_ms):
    """Serialize the input as data, including any literal HTML or script tags."""
    if path.suffix.lower() != ".html":
        raise ValueError("--review requires a new .html file")
    if not 0 <= max_gap_ms <= MAX_SAFE_MS:
        raise ValueError(f"--max-gap-ms must be nonnegative and at most {MAX_SAFE_MS}")
    rows = []
    for word, coverage in assignments:
        scores = sorted(coverage.items(), key=lambda item: (-item[1], item[0]))
        rows.append({**asdict(word), "coverage": scores})
    if any(row["end_ms"] > MAX_SAFE_MS for row in rows) or any(i.end_ms > MAX_SAFE_MS for i in intervals):
        raise ValueError(f"review timestamps cannot exceed {MAX_SAFE_MS} ms")

    data = {"version": VERSION, "source": source, "words": rows,
            "intervals": [asdict(i) for i in intervals], "max_gap_ms": max_gap_ms}
    encoded = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    encoded = encoded.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count(PLACEHOLDER) != 1:
        raise ValueError("review template is missing its unique data placeholder")
    page = template.replace(PLACEHOLDER, encoded)
    # The page embeds the transcript. Restrict it at creation, before writing.
    with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        output.write(page)


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key in review file")
        obj[key] = value
    return obj


def apply_edits(path, source, words, intervals):
    """Validate a saved review before changing any labels. Null is intentional."""
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
    if not isinstance(data, dict) or data.keys() != {"version", "source", "edits"}:
        raise ValueError("review requires exactly version, source and edits")
    if type(data["version"]) is not int or data["version"] != VERSION:
        raise ValueError("unsupported review version")
    if data["source"] != source:
        raise ValueError("review does not match this transcript and speaker activity")
    if not isinstance(data["edits"], list):
        raise ValueError("review edits must be an array")
    speakers = {i.speaker for i in intervals}
    changes = {}
    for n, edit in enumerate(data["edits"]):
        if not isinstance(edit, dict) or edit.keys() != {"index", "speaker"}:
            raise ValueError(f"edits[{n}] requires exactly index and speaker")
        index, speaker = edit["index"], edit["speaker"]
        if type(index) is not int or not 0 <= index < len(words):
            raise ValueError(f"edits[{n}] has an invalid word index")
        if index in changes:
            raise ValueError(f"duplicate review for word {index}")
        if speaker is not None and (not isinstance(speaker, str) or speaker not in speakers):
            raise ValueError(f"edits[{n}] has an unknown speaker")
        changes[index] = speaker
    result = list(words)
    for index, label in changes.items():
        result[index] = replace(words[index], speaker=label, reason="manual")
    return result
