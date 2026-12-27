# PAGEWATCH SPEC — change detection for watched pages

Sibling to veriread (same folder, imports its fetch/extract plumbing). Where
veriread answers "is marker X on this page," pagewatch answers "has this page
changed since I last looked," IFTTT-style: silent on no change, surface the
diff on change, never confuse an error with "unchanged."

## A. Commands

```
python3 pagewatch.py check <url> [--label L] [--ignore REGEX] [--state PATH] [--log PATH]
python3 pagewatch.py check --watchlist watches.csv [--state PATH] [--log PATH]
python3 pagewatch.py baseline <url> [--label L] [--ignore REGEX]
python3 pagewatch.py show <url>
```

- `check` on a URL with no stored baseline: fetch, sanity-check (section C),
  store baseline, report BASELINE.
- `check` on a URL with a baseline: fetch, normalize, hash, compare.
  UNCHANGED or CHANGED. On CHANGED the stored baseline advances to the new
  snapshot (the previous snapshot is retained, section D).
- `baseline` forces a baseline reset for the URL (same sanity rules).
- `show` prints the stored record for the URL as JSON (label, hashes,
  timestamps, error streak, snapshot sizes). Exit 4 if no record exists.
- Watchlist CSV columns: `url,label,ignore` where `ignore` is optional and
  holds one or more regex patterns separated by `;`.

## B. Fetch, extraction, normalization

- Reuse veriread.py's fetch and extraction code by importing it (same
  directory): the SSRF wall, proxy handling, redirect re-checks, GET-only,
  no cookies, 20s timeout, trafilatura/readability/stdlib extraction chain,
  and the PDF text-layer path (pypdf, then pdftotext) all carry over
  unchanged. Do not reimplement them.
- Normalization of extracted text: split into lines, strip each line, drop
  empty lines, drop lines matching any ignore pattern (case-sensitive
  regex), rejoin with "\n".
- Hash: SHA-256 hex of the normalized text encoded as UTF-8.

## C. Baseline sanity guard

A baseline is stored ONLY when the fetch returns HTTP 200 and the extracted
text clears the floor (HTML: >= 100 chars; PDF: >= 1 non-whitespace char,
same amended rule as veriread). Any other outcome is an ERROR: no baseline
is stored or overwritten, and a later clean fetch can still set it.

## D. State

- Default state file: `pagewatch-state.json` beside pagewatch.py;
  `--state PATH` or env `PAGEWATCH_STATE` overrides.
- One record per URL: label, current hash, previous hash, baseline_set_at,
  last_checked_at, last_changed_at (null until first change),
  error_streak (consecutive error/refused results; resets to 0 on any
  successful fetch), and the last two normalized snapshots (current and
  previous). Snapshots are stored in full unless over 200,000 chars, in
  which case store the first 200,000 and mark `snapshot_truncated: true`.
- State writes are atomic (write temp file, rename).

## E. Results and exit codes (single-URL check)

Print one JSON object: url, label, result, hash (current fetch),
baseline_hash (or null), checked_at ISO-8601 UTC, error_streak.
On CHANGED add: added_lines (max 20), removed_lines (max 10),
added_total, removed_total (true counts even when the lists are capped).

- 0 = UNCHANGED
- 1 = CHANGED
- 2 = BASELINE (baseline stored by this run)
- 3 = REFUSED (SSRF wall)
- 4 = ERROR (fetch/extraction failure, or sanity-guard rejection)

REFUSED and ERROR both increment error_streak and never touch the baseline.

## F. Watchlist mode

For each row, run the same check. Print one line per watch:
`<label>: UNCHANGED` / `<label>: BASELINE` / `<label>: REFUSED` /
`<label>: ERROR (<error_streak> in a row)`, and for a change:
`<label>: CHANGED` followed by its added lines each prefixed `  + `
(capped at 20, then `  + ... and <n> more`).
Final line: `PAGEWATCH: <c> changed, <u> unchanged, <b> baselined, <e> errors of <n>`.
Exit code: 4 if any error/refused, else 1 if any changed, else 2 if any
baselined, else 0.

## G. Self-logging

Every check (single or watchlist) appends one line per URL to
`pagewatch-log.csv` beside pagewatch.py (env `PAGEWATCH_LOG` overrides):
`timestamp_iso,label,url,result,hash,added_total`.
Label comes from --label, then the watchlist row, then env PAGEWATCH_LABEL,
then "manual". A logging failure never changes the result or exit code.

## H. Acceptance tests (must all pass; deterministic)

1. check https://example.com/ -> BASELINE, exit 2. check again ->
   UNCHANGED, exit 0, identical hashes.
2. Change machinery: check https://example.com/ with an --ignore pattern
   that matches a real line of its text -> CHANGED vs the stored baseline,
   exit 1, the ignored line reported under removed_lines. Then check
   without the pattern -> CHANGED again, that line under added_lines.
3. check http://127.0.0.1/ -> REFUSED, exit 3, error_streak 1 for that URL.
4. check https://nonexistent.invalid/ -> ERROR, exit 4, and `show` proves
   no baseline record was created for it beyond the streak record (no hash,
   no snapshot).
5. Baseline guard: check a URL that returns HTTP 404 (e.g.
   https://example.com/no-such-page-404) -> ERROR, exit 4, no baseline.
6. PDF: check https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf
   -> BASELINE (content_type pdf), then UNCHANGED.
7. Watchlist: a 3-row CSV (example.com, the flsenate HB 61 ByVersion page,
   nonexistent.invalid) -> summary line counts match the three results,
   exit 4.
8. Log: after the above, pagewatch-log.csv holds one line per check with
   the right result strings.
