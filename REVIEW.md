# Offline speaker review

Turn Stitch can give a word to a speaker on just 10 ms of evidence. The studio
example does this for “Two” even though the word lasts 320 ms. The reviewer
keeps that original label visible, shows the measured overlap, and lets a
person decide whether to keep it.

## How flags work

The CLI uses the same interval sweep for plain output and HTML. It merges
overlapping intervals from each speaker before adding up milliseconds.
Speakers can talk simultaneously, so the bars can add up to more than the
word's duration. Each bar shows the share of the word covered by that speaker.

| First matching rule | Display | Studio words |
| --- | --- | --- |
| Duration is zero | No duration | Okay. |
| No positive overlap | Gap | Cream? · Great. |
| Multiple speakers share the largest overlap | Tie | Amber? · Right. · Nope. |
| The winner covers less than half of the word | Low coverage | Two |
| A second speaker overlaps and the winning margin is at most 10% of word duration | Close call | And |

The last two rules are review heuristics. They never alter automatic labels.
The 107-word fixture has six unresolved words and two weak matches. A reviewer
can inspect any other word as well.

## Saving and replay

- **Save edits** writes a versioned JSON file containing a source ID and
  zero-based word indices with speaker labels. A null label means the reviewer
  deliberately left that word unknown. The SHA-256 source ID covers reconstructed
  words, times and merged speaker intervals. It detects an input mismatch and
  does not authenticate a reviewer.
- **Load edits** validates the file before replacing the current decisions.
  Undo can restore the previous set. **Reset word** removes one manual decision.
  A browser may cancel a download, so the tab can still warn when closing.
- **Export** always includes all words. Browser text export and the CLI group
  consecutive words only when speaker, reason and pause permit it. Reviewed
  words have reason `manual`, so confirming an automatic choice may introduce
  a turn boundary. Use the same `--max-gap-ms` when replaying a custom gap.
- The HTML includes the full inputs needed for review. The generator refuses
  to overwrite existing paths and creates owner-only files on POSIX. Browser
  downloads follow the browser's own settings. Keep all generated files private.

## Verification and limits

Run `python3 -B -m unittest -v` and, with Playwright Chromium available,
`node tests/browser.cjs`. The browser suite invokes the CLI and the Mac demo
launcher's `--build-only` path. It checks downloads against CLI output, malformed
imports, literal script-like text, zoom, navigation, search, undo, five viewport
widths from 320 to 1440 pixels, and a 25,000-word synthetic transcript.

The transcript renders up to 300 word buttons at a time. Nearby timeline
markers can merge visually. Zoom or use the Flagged filter to reach each one.
The review uses existing speaker names and timing only. It cannot identify a
voice, create missing speech, or verify who actually spoke. Tests use fictional
inputs with no recordings, model calls, device access or live service.
