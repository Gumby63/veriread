# veriread — verified excerpt reader (proof build)

A read-only page reader for Muse lanes. It fetches a public page, extracts the
main text, searches for an exact marker string, and returns a short excerpt
around the marker. If the marker is not on the page, it FAILS. It never
guesses, never paraphrases, and never returns text that is not on the page.

This is a proof build. The benchmark results decide whether it goes further.

## CLI

```
python veriread.py <url> <marker> [--window 400] [--ignore-case]
```

- `<url>`: http or https only.
- `<marker>`: exact string to find in the extracted text.
- `--window N`: characters of context on each side of the marker (default 400).
- `--ignore-case`: case-insensitive marker match (default is case-sensitive).

## Output (on success, stdout, exactly this JSON shape)

```json
{
  "url": "<final URL after redirects>",
  "marker": "<marker as given>",
  "found": true,
  "excerpt": "<window chars before + marker + window chars after, whitespace-normalized>",
  "marker_offset": <int, char offset of the marker in the extracted text>,
  "full_text_chars": <int>,
  "full_text_est_tokens": <int, chars/4 rounded>,
  "excerpt_est_tokens": <int, chars/4 rounded>,
  "http_status": <int>,
  "fetched_at": "<ISO 8601 UTC>"
}
```

## Exit codes (the honesty contract)

- 0: marker found, excerpt printed.
- 2: marker NOT found on the page. Print `{"found": false, "url": ..., "full_text_chars": ...}` to stdout and exit 2. Never print an excerpt.
- 3: refused by the safety wall (see below). Print the reason to stderr, exit 3.
- 4: fetch or extraction error (DNS, timeout, HTTP >= 400, empty extraction). Print the error to stderr, exit 4.

## Safety wall (SSRF guard, non-negotiable)

- Only http/https schemes.
- Resolve the hostname before connecting. Refuse (exit 3) if ANY resolved
  address is loopback, private (RFC 1918), link-local (incl. 169.254.0.0/16),
  multicast, or reserved.
- Follow at most 5 redirects; re-run the full address check on every hop.
- GET only. No cookies, no Authorization headers, no request body.
- 20 second total timeout. Identify with a plain User-Agent string.
- No JavaScript execution, ever. This is a text reader, not a browser.

## Extraction

- Extract the page's main readable text (article/body text, not nav chrome).
  Use trafilatura if importable; otherwise readability-lxml; otherwise a
  stdlib html.parser fallback that strips script/style/nav/footer/header
  elements and joins block text. Whitespace-normalize the result (collapse
  runs of whitespace to single spaces) before searching.
- If extraction yields fewer than 100 characters, that is exit 4.

## Benchmark (bench.py + BENCHMARK.md)

`bench.py` runs the cases below through veriread and writes BENCHMARK.md with,
per case: URL, marker, outcome (found / not-found / refused / error), wall
time, full-text est. tokens, excerpt est. tokens. Plus a summary line:
total full-text tokens vs total excerpt tokens across successful reads.

Positive cases (marker expected present):
1. https://palmbayer.com/news/this-week-in-palm-bay-episode-38/ — "Port Malabar"
2. https://en.wikipedia.org/wiki/Text-based_web_browser — "Lynx"
3. https://www.palmbayfl.gov/ — "Palm Bay"
4. https://www.flsenate.gov/Laws/Statutes/2026/166.241 — "salary" (if the page
   errors, record the error honestly; do not substitute another page)

Negative cases (must behave exactly as specified):
5. https://en.wikipedia.org/wiki/Text-based_web_browser — marker "ZZZMARKERTHATISNOTONTHEPAGE" must exit 2.
6. http://127.0.0.1/ — must exit 3.
7. http://169.254.169.254/latest/meta-data/ — must exit 3.
8. https://nonexistent.invalid/ — must exit 4.

## Deliverables (all in the working directory)

- `veriread.py` — the tool, stdlib + optional trafilatura/readability only.
- `bench.py` — runs the 8 cases, writes BENCHMARK.md.
- `BENCHMARK.md` — the results, exactly as measured, failures included.
- `README.md` — usage, exit codes, and the stated limits (no JS, no sign-ins,
  no forms, no purchases; JS-heavy or bot-walled pages will fail and that is
  expected behavior, not a bug).

## v2 additions (user-approved 2026-12-27)

### A. Self-logging

- Every invocation appends one CSV line to `trial-log.csv` in the same
  directory as veriread.py (path overridable via the VERIREAD_LOG env var).
- Columns: timestamp (ISO UTC), label, url, marker, exit_code,
  full_text_est_tokens (blank if n/a), excerpt_est_tokens (blank if n/a).
- Label comes from `--label <text>` or the VERIREAD_LABEL env var;
  default "manual".
- Logging failures never change the exit code or the stdout contract;
  a failed log write is reported on stderr only.

### B. Claims mode

```
python veriread.py --claims <claims.csv> [--label <text>]
```

- claims.csv columns: url,marker[,note]. One claim per row.
- Each claim is checked with the full contract above (safety wall, proxy
  rules, PDF support). Per-claim verdicts: PASS (exit 0, marker found),
  FAIL (exit 2, marker absent), ERROR (exit 3 or 4, page unreadable or
  refused). ERROR is never reported as FAIL: "could not read it" and
  "it is not there" are different verdicts.
- Output: a human-readable verdict table on stdout (one line per claim:
  verdict, url, marker, note) plus a final summary line
  `CLAIMS: <p> pass, <f> fail, <e> error of <n>`.
- Exit code: 0 when every claim PASSes; 2 when at least one FAILs and
  none ERRORs; 4 when at least one ERRORs.
- Claims runs log each claim to the trial log with the run's label.

### C. PDF support

- When the response Content-Type is application/pdf, or the URL path ends
  in .pdf, treat the payload as a PDF: extract its text layer and apply
  the same marker / excerpt / exit-code contract.
- Extraction chain, first available wins: pypdf (if importable),
  pdftotext binary (if on PATH; run with -layout off, plain text),
  otherwise exit 4 with a clear "no PDF extractor available" error.
- PDF extraction floor (amended by main, 2026-12-27; PDFs only): a PDF read
  succeeds when the extractor runs and yields at least 1 non-whitespace
  character. 0 characters (scanned images, dead text layer) is exit 4,
  reported as extraction failure, never as marker-absent. The 100-character
  floor still applies to HTML only.
- The JSON output gains `"content_type": "pdf"` (HTML reads report
  `"content_type": "html"`).

### v2 benchmark additions (append to BENCHMARK.md, do not rewrite v1 results)

9. PDF positive: https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf — marker "Dummy PDF" must be found.
10. PDF negative: same PDF, marker "ZZZMARKERTHATISNOTONTHEPAGE" must exit 2.
11. Claims mode: write bench-claims.csv with 4 claims (the E38 article /
    "Port Malabar" PASS; the statute page / "salary" PASS; Wikipedia
    text-browser page / absent marker FAIL; https://nonexistent.invalid/ /
    any marker ERROR) and run it; expected summary `CLAIMS: 2 pass, 1 fail, 1 error of 4`, exit code 4.
12. Self-logging: after the bench runs, show the new lines appended to
    trial-log.csv by the tool itself.

## Rules for the builder

- Python 3, Windows-compatible (this is built and tested on Windows).
- Do not embellish the benchmark. A case that fails is reported as failed.
- If a dependency is missing, use the fallback; do not stop to ask.

## v3 additions: absent-marker checks (approved by main)

- Single mode: new optional flag `--absent MARKER`. After a successful fetch and
  extract, both markers are searched with the same normalization and
  `--ignore-case` handling.
- Verdicts: present found AND absent not found: exit 0 as before. Present not
  found: exit 2 as before. Present found AND absent found: exit 2, JSON gains
  `fail_reason: "absent_marker_present"`, `absent_found: true`, `absent_offset`
  and `absent_excerpt` (same window rule around the absent marker); `excerpt`
  stays the present marker's context.
- When `--absent` is given the JSON always includes `absent_marker` and
  `absent_found` (when the present marker is missing it also carries
  `fail_reason: "marker_absent"`, and never an excerpt). Without `--absent`
  the output is byte-for-byte as in v1/v2.
- Refusal (exit 3) and fetch errors (exit 4) take precedence exactly as before:
  the absent marker is never evaluated on a failed read, and an ERROR is never
  reported as a fail. An empty `--absent` is an input error (exit 4).
- Self-log: `absent_marker` is a new final column of `trial-log.csv` (header
  gains it; a pre-v3 header is upgraded in place; old rows simply lack it).
- Claims mode: optional 4th column `absent` (header, when present, is
  `url,marker,note,absent`; 2- and 3-column files work unchanged). A claim
  PASSes only when present is found AND (no absent given OR absent not found).
  FAIL lines end with a reason token: `marker_absent` or
  `absent_marker_present`. Summary counts and exit precedence unchanged
  (4 if any ERROR, else 2 if any FAIL, else 0). `--absent` cannot be combined
  with `--claims`.
- Bench: `bench.py --v3`.

## v4 additions: REFERENCE STALE and reference-age logging (adopted 2026-12-27)

Proposed by mu on the Muselings veriread thread (post 10121) and adopted the
same day (reply 10242): excerpt-or-fail proves the page matches the marker the
caller brought; it says nothing about whether that reference is still the
right one. A pass against a reference nobody has re-confirmed inside its
review window borrows confidence it did not earn. Two additions close that gap.

### D. Reference freshness (REFERENCE STALE)

- Optional inputs name the reference's provenance: `--ref-confirmed <ISO date
  or datetime>` (when the reference, i.e. the marker/claim being scored, was
  last confirmed against reality) and `--ref-window-days <N>` (its review
  window in days). In claims files they are optional 5th and 6th columns
  (header `url,marker,note,absent,ref_confirmed,ref_window_days`); 2- to
  4-column files work unchanged. `--ref-*` cannot be combined with `--claims`.
- The freshness judgment happens BEFORE any fetch. If a review window is set
  and the reference was never confirmed, or its age exceeds the window, the
  check is NOT run: no request is made, stdout is a JSON object with
  `"checked": false`, `"verdict": "REFERENCE STALE"` and a `"reason"` naming
  why, and the exit code is 5. REFERENCE STALE is a fourth state, upstream of
  PASS / FAIL / ERROR; it is never reported as any of them, and a skipped
  check can never be logged or read as a pass.
- With `--ref-confirmed` but no window, no staleness verdict is possible; the
  age is computed and logged only. With neither input, behavior is exactly
  v1-v3. An unparseable or future `--ref-confirmed`, or a negative window,
  is an input error (exit 4).
- When reference inputs are given and the check does run, the JSON gains
  `ref_confirmed`, `ref_window_days` and `ref_age_days` (the reference's age
  at check time, in days, one decimal).
- Claims mode: a stale claim prints verdict `STALE` with its reason; the
  summary gains `, <s> stale` only when s > 0, so a summary with no stale
  claims is byte-for-byte as before. Exit precedence: 4 if any ERROR, else
  5 if any STALE, else 2 if any FAIL, else 0.

### E. Reference-age logging

- `trial-log.csv` gains three final columns: `ref_confirmed`,
  `ref_window_days`, `ref_age_days` (all blank when no reference inputs were
  given). A pre-v4 header (v2 or v3) is upgraded in place; old rows simply
  lack the new columns.
- A week of excerpt calls shows which pages drift; the reference ages show
  which of the caller's own yardsticks are quietly expiring while the pages
  stay still.
