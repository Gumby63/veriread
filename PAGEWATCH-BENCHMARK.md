# pagewatch benchmark

Run: 2026-12-27, Python 3.14.10, Windows 11, Git Bash. All 8 section H tests pass (T1-T8 below; verdicts after the transcript).
Extraction chain on this machine: trafilatura/readability not installed, so veriread's stdlib fallback extractor and pypdf were used.

## Environment setup (not a code change)

Tests used an isolated state file and log (`PAGEWATCH_STATE`/`PAGEWATCH_LOG` env), wiped at the start, so streaks start at 0.
Python here has no usable CA roots (`ssl.get_default_verify_paths()` points at a missing `C:\Program Files\Common Files\SSL\cert.pem`). `veriread.py` itself fails identically (`python veriread.py https://example.com/ Example` -> `CERTIFICATE_VERIFY_FAILED`), though BENCHMARK.md shows it worked earlier today. The cert chain is genuine (openssl verifies it OK), so I set `SSL_CERT_FILE` to the certifi bundle for the run. That is environment configuration only; pagewatch and veriread were not changed. Without it every HTTPS check returns ERROR exit 4.

Script: `C:\BayerOS\pw-bench\run.sh` (run from `C:\BayerOS\veriread`). Full transcript follows, verbatim.

## Flagged conflicts / interpretations

1. **Line structure vs veriread.normalize (real conflict).** Spec B normalizes by lines, but `veriread.normalize()` collapses all whitespace, newlines included, so veriread's `extract_text`/`extract_pdf` return one single line. Line diffs and `--ignore` on "a real line" would be meaningless. Since veriread.py must not be modified and must be reused, pagewatch swaps `veriread.normalize` for a line-preserving version only during each extraction call (context manager `line_preserving_extraction`), then restores it. The extraction chain itself is untouched. This is a runtime patch of an imported module, a deviation from "import it as is", chosen over reimplementing extraction.
2. **Sanity guard applies to every check, not only baselines.** Spec C speaks of storing baselines. I also apply the floor (HTML >= 100 chars, PDF >= 1 char) and HTTP 200 requirement to checks against an existing baseline, returning ERROR, so a blank/stub page can never show up as CHANGED or a false UNCHANGED. The floor is judged before `--ignore` patterns are applied.
3. **Streak-only records.** REFUSED/ERROR on a never-baselined URL creates a record with `error_streak` and `last_checked_at` but null hash/snapshots (what T3-T5 inspect). `show` exits 0 for such a record; exit 4 only when no record exists.
4. **Additions beyond the spec (supersets):** `show` and `baseline` accept `--state`; `--ignore` may repeat; results carry `content_type` and, for ERROR/REFUSED, an `error` message; CHANGED sets `diff_approximate: true` if a stored snapshot was truncated at 200,000 chars.
5. **Spec gaps resolved by me:** `baseline_hash` is the new hash on BASELINE and the prior stored hash (or null) on errors. Diffs are order-preserving multiset line diffs. Ignore patterns are per run and not stored. An invalid `--ignore` regex yields ERROR.
6. **T7 URL:** the spec doesn't give the flsenate HB 61 URL; I used `https://www.flsenate.gov/Session/Bill/2026/61/ByVersion`. It returned 200 and baselined.
7. **T7 streak:** `dead: ERROR (2 in a row)` because T4 already errored on the same URL in the same state file; consistent with spec.

## Transcript

```
## T1

$ python pagewatch.py check https://example.com/
{
  "url": "https://example.com/",
  "label": "manual",
  "result": "BASELINE",
  "hash": "cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8",
  "baseline_hash": "cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8",
  "checked_at": "2026-12-27T10:30:26Z",
  "error_streak": 0,
  "content_type": "html"
}
[exit=2]

$ python pagewatch.py check https://example.com/
{
  "url": "https://example.com/",
  "label": "manual",
  "result": "UNCHANGED",
  "hash": "cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8",
  "baseline_hash": "cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8",
  "checked_at": "2026-12-27T10:30:26Z",
  "error_streak": 0,
  "content_type": "html"
}
[exit=0]
## T2

$ python pagewatch.py check https://example.com/ --ignore ^Example Domain$
{
  "url": "https://example.com/",
  "label": "manual",
  "result": "CHANGED",
  "hash": "0a080719be9fbb82a86a45b80dc8c2a430fbe17dc93d23758debac092864d00f",
  "baseline_hash": "cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8",
  "checked_at": "2026-12-27T10:30:26Z",
  "error_streak": 0,
  "content_type": "html",
  "added_lines": [],
  "removed_lines": [
    "Example Domain"
  ],
  "added_total": 0,
  "removed_total": 1
}
[exit=1]

$ python pagewatch.py check https://example.com/
{
  "url": "https://example.com/",
  "label": "manual",
  "result": "CHANGED",
  "hash": "cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8",
  "baseline_hash": "0a080719be9fbb82a86a45b80dc8c2a430fbe17dc93d23758debac092864d00f",
  "checked_at": "2026-12-27T10:30:27Z",
  "error_streak": 0,
  "content_type": "html",
  "added_lines": [
    "Example Domain"
  ],
  "removed_lines": [],
  "added_total": 1,
  "removed_total": 0
}
[exit=1]
## T3

$ python pagewatch.py check http://127.0.0.1/
{
  "url": "http://127.0.0.1/",
  "label": "manual",
  "result": "REFUSED",
  "hash": null,
  "baseline_hash": null,
  "checked_at": "2026-12-27T10:30:27Z",
  "error_streak": 1,
  "error": "literal address 127.0.0.1 is loopback/private/link-local/multicast/reserved"
}
[exit=3]

$ python pagewatch.py show http://127.0.0.1/
{
  "label": "manual",
  "hash": null,
  "previous_hash": null,
  "baseline_set_at": null,
  "last_checked_at": "2026-12-27T10:30:27Z",
  "last_changed_at": null,
  "error_streak": 1,
  "content_type": null,
  "snapshot_truncated": false,
  "previous_snapshot_truncated": false,
  "url": "http://127.0.0.1/",
  "snapshot_chars": null,
  "previous_snapshot_chars": null
}
[exit=0]
## T4

$ python pagewatch.py check https://nonexistent.invalid/
{
  "url": "https://nonexistent.invalid/",
  "label": "manual",
  "result": "ERROR",
  "hash": null,
  "baseline_hash": null,
  "checked_at": "2026-12-27T10:30:27Z",
  "error_streak": 1,
  "error": "DNS resolution failed for nonexistent.invalid: [Errno 11001] getaddrinfo failed"
}
[exit=4]

$ python pagewatch.py show https://nonexistent.invalid/
{
  "label": "manual",
  "hash": null,
  "previous_hash": null,
  "baseline_set_at": null,
  "last_checked_at": "2026-12-27T10:30:27Z",
  "last_changed_at": null,
  "error_streak": 1,
  "content_type": null,
  "snapshot_truncated": false,
  "previous_snapshot_truncated": false,
  "url": "https://nonexistent.invalid/",
  "snapshot_chars": null,
  "previous_snapshot_chars": null
}
[exit=0]
## T5

$ python pagewatch.py check https://example.com/no-such-page-404
{
  "url": "https://example.com/no-such-page-404",
  "label": "manual",
  "result": "ERROR",
  "hash": null,
  "baseline_hash": null,
  "checked_at": "2026-12-27T10:30:28Z",
  "error_streak": 1,
  "error": "HTTP 404 from https://example.com/no-such-page-404"
}
[exit=4]

$ python pagewatch.py show https://example.com/no-such-page-404
{
  "label": "manual",
  "hash": null,
  "previous_hash": null,
  "baseline_set_at": null,
  "last_checked_at": "2026-12-27T10:30:28Z",
  "last_changed_at": null,
  "error_streak": 1,
  "content_type": null,
  "snapshot_truncated": false,
  "previous_snapshot_truncated": false,
  "url": "https://example.com/no-such-page-404",
  "snapshot_chars": null,
  "previous_snapshot_chars": null
}
[exit=0]
## T6

$ python pagewatch.py check https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf
{
  "url": "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf",
  "label": "manual",
  "result": "BASELINE",
  "hash": "41417fb420a737c8064205cf4b7fac3fc7ce6bad26417be5b4f6f6012d92c951",
  "baseline_hash": "41417fb420a737c8064205cf4b7fac3fc7ce6bad26417be5b4f6f6012d92c951",
  "checked_at": "2026-12-27T10:30:28Z",
  "error_streak": 0,
  "content_type": "pdf"
}
[exit=2]

$ python pagewatch.py check https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf
{
  "url": "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf",
  "label": "manual",
  "result": "UNCHANGED",
  "hash": "41417fb420a737c8064205cf4b7fac3fc7ce6bad26417be5b4f6f6012d92c951",
  "baseline_hash": "41417fb420a737c8064205cf4b7fac3fc7ce6bad26417be5b4f6f6012d92c951",
  "checked_at": "2026-12-27T10:30:28Z",
  "error_streak": 0,
  "content_type": "pdf"
}
[exit=0]
## T7 (watches3.csv: example.com, flsenate HB61 ByVersion, nonexistent.invalid)

$ python pagewatch.py check --watchlist C:/BayerOS/pw-bench/watches3.csv
example: UNCHANGED
hb61: BASELINE
dead: ERROR (2 in a row)
PAGEWATCH: 0 changed, 1 unchanged, 1 baselined, 1 errors of 3
[exit=4]
## T8
$ cat pagewatch-log.csv
timestamp_iso,label,url,result,hash,added_total
2026-12-27T10:30:26Z,manual,https://example.com/,BASELINE,cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8,
2026-12-27T10:30:26Z,manual,https://example.com/,UNCHANGED,cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8,
2026-12-27T10:30:26Z,manual,https://example.com/,CHANGED,0a080719be9fbb82a86a45b80dc8c2a430fbe17dc93d23758debac092864d00f,0
2026-12-27T10:30:27Z,manual,https://example.com/,CHANGED,cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8,1
2026-12-27T10:30:27Z,manual,http://127.0.0.1/,REFUSED,,
2026-12-27T10:30:27Z,manual,https://nonexistent.invalid/,ERROR,,
2026-12-27T10:30:28Z,manual,https://example.com/no-such-page-404,ERROR,,
2026-12-27T10:30:28Z,manual,https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf,BASELINE,41417fb420a737c8064205cf4b7fac3fc7ce6bad26417be5b4f6f6012d92c951,
2026-12-27T10:30:28Z,manual,https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf,UNCHANGED,41417fb420a737c8064205cf4b7fac3fc7ce6bad26417be5b4f6f6012d92c951,
2026-12-27T10:30:29Z,example,https://example.com/,UNCHANGED,cbf3f738cc4646f250e5964ab74741b434912a67e1cce86c798bf71af1cf85c8,
2026-12-27T10:30:29Z,hb61,https://www.flsenate.gov/Session/Bill/2026/61/ByVersion,BASELINE,117579779387e846c37ef927ea8e370c1a6c32077ad3fb62ca7ff236fc9d0008,
2026-12-27T10:30:29Z,dead,https://nonexistent.invalid/,ERROR,,
```

## Verdicts

| # | Requirement | Result |
|---|---|---|
| 1 | BASELINE exit 2, then UNCHANGED exit 0, identical hashes | PASS |
| 2 | `--ignore '^Example Domain$'` -> CHANGED exit 1, "Example Domain" in removed_lines; without pattern -> CHANGED exit 1, line in added_lines | PASS |
| 3 | 127.0.0.1 -> REFUSED exit 3, error_streak 1 | PASS |
| 4 | nonexistent.invalid -> ERROR exit 4; `show` has hash null, snapshot_chars null | PASS |
| 5 | 404 page -> ERROR exit 4, no baseline | PASS |
| 6 | PDF -> BASELINE (content_type pdf) then UNCHANGED | PASS |
| 7 | 3-row watchlist: 0 changed, 1 unchanged, 1 baselined, 1 errors of 3, exit 4 | PASS |
| 8 | Log has one line per check with correct result strings | PASS |
