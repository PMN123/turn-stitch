# Turn Stitch

A single transcription segment can contain a question, a one-word reply, and the
first speaker picking up again. Assigning one speaker to that entire segment
loses the reply. Turn Stitch rebuilds words from Whisper tokens, compares each
word with speaker activity intervals, and groups consecutive words into turns.

It runs offline with Python 3.10+ and the standard library. It reads two explicit
JSON paths and writes to standard output. It needs no audio or model downloads.

## Try the example

```sh
python3 turn_stitch.py examples/whisper.json examples/speakers.json
```

```text
[00:00:00.000] A  Paint the lighthouse.
[00:00:00.930] B  Yeah!
[00:00:01.250] A  Then the moon.
[00:00:02.500] ? (tie)  Blue?
[00:00:03.100] ? (uncovered)  Maybe.
```

The examples are entirely fictional. The first three turns came from one
segment. Both speakers overlap “Blue?” for 300 ms each. Neither speaker covers
“Maybe.” The two unresolved words stay separate so a reviewer can tell why.

## Use it in a pipeline

Supply a [whisper.cpp full JSON transcript](examples/whisper.json) and an
[array of speaker intervals](examples/speakers.json) from the same timeline.
One interval looks like this.

```json
{"speaker": "A", "start_ms": 0, "end_ms": 960}
```

Use nonnegative integer milliseconds throughout. If your speaker activity
export uses seconds, convert each endpoint with `round(seconds * 1000)`.
Check that both files use the same time origin before merging them.

```sh
# Inspect individual assignments, including unresolved words.
python3 turn_stitch.py examples/whisper.json examples/speakers.json --words --json

# Start another turn after pauses longer than half a second.
python3 turn_stitch.py examples/whisper.json examples/speakers.json --max-gap-ms 500 --json
```

The JSON result is an array of rows with `start_ms`, `end_ms`, `text`,
`speaker` and `reason`. Unresolved rows use a JSON null speaker. To review
only uncertain words from Python, call `align(transcript, intervals, words=True)`
with parsed JSON and select rows where `row.speaker is None`.

## Rules and limits

1. A leading space starts a new word. Subword pieces and punctuation stay
   together. Control tokens beginning with `[_` are skipped. If a segment has
   no usable tokens, its text and offsets form one indivisible unit.
2. Segments and intervals may arrive in any order. Within one segment, token
   starts must be chronological. Missing or invalid lexical token offsets
   produce a validation error.
3. Time ranges include the start and exclude the end. Overlapping ranges from
   the same speaker are merged to avoid double-counting. The greatest total
   positive overlap wins. Ties, zero-length words, and uncovered words stay
   unresolved. Even a tiny unique overlap can win, so timestamp quality matters.
4. Adjacent words with the same speaker and reason form a turn when separated
   by at most 2,000 ms by default. No smoothing overrides a brief speaker change.

The tokenizer assumes space-delimited words. Speaker identities and timestamps
come from the two inputs. This tool cannot recover a missing interjection or
separate simultaneous voices beyond the evidence in those files.

## Verification

```sh
python3 -B -m unittest -v
```

The tests cover the CLI, invalid inputs, punctuation, brief interruptions, ties,
gaps, nested intervals, and pause limits. A seeded test checks 2,400 word
assignments against an independent millisecond-by-millisecond reference.
