# veriread

A read-only page reader. It fetches a public page, extracts the main text, looks for an exact marker string, and returns a short excerpt around it. If the marker is not on the page it fails. It never guesses, paraphrases, or returns text that is not on the page.

## Usage

```
python veriread.py <url> <marker> [--window 400] [--ignore-case]
```

- `url`: http or https only.
- `marker`: exact string to find in the whitespace-normalized extracted text (case-sensitive unless `--ignore-case`).
- `--window N`: characters of context on each side (default 400).
- `--ref-confirmed <date>` and `--ref-window-days <N>`: declare when the reference was last confirmed against reality and its review window. See "Reference freshness" below.

On success, stdout is JSON: `url` (final, after redirects), `marker`, `found`, `excerpt`, `marker_offset`, `full_text_chars`, `full_text_est_tokens`, `excerpt_est_tokens`, `http_status`, `fetched_at`.

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Marker found, excerpt printed |
| 2 | Marker not found. Prints `{"found": false, "url", "full_text_chars"}`, never an excerpt |
| 3 | Refused by the safety wall (reason on stderr) |
| 4 | Fetch or extraction error: DNS, timeout, HTTP >= 400, under 100 chars extracted (stderr) |
| 5 | REFERENCE STALE: the reference (the marker/claim) is outside its review window. The check is not run and no fetch is made; the JSON on stdout names the reason |

## Safety wall

http/https only. The hostname is resolved before connecting, and the request is refused if any address is loopback, private, link-local, multicast, reserved or unspecified. The connection goes to the vetted IP, so a second DNS lookup can't swap the address. At most 5 redirects, with the full check on every hop. GET only, with no cookies, no Authorization header and no body. 20 s total timeout. Plain User-Agent. No JavaScript is executed.

### Proxy mode

If `HTTPS_PROXY`/`https_proxy`/`HTTP_PROXY`/`http_proxy` is set (and the host isn't excluded by `NO_PROXY`), requests go through that proxy via an explicit urllib `ProxyHandler`, with redirects still followed manually (max 5). Because the proxy resolves hostnames remotely (needed on fake-IP DNS networks, where public names resolve into 198.18.0.0/15), the local resolved-address refusal is skipped for hostname targets, so address-level protection for those rests on the proxy. URLs whose host is a literal private, loopback, link-local, multicast or reserved IP are still refused locally on every hop, proxy or not. With no proxy configured, behavior is unchanged.

## Extraction

Uses `trafilatura` if installed, else `readability-lxml`, else a stdlib `html.parser` fallback that drops script/style/nav/footer/header. If the preferred extractor returns very little, the stdlib fallback is tried and the longer result is used.

## Limits

veriread is a text reader, not a browser. It does not run JavaScript, sign in, fill forms or make purchases. JS-rendered pages, bot-walled pages, and pages behind logins will fail or return little text. That is expected behavior, not a bug. Any marker that is whitespace-different from the page text is normalized the same way before matching.

## Benchmark

`python bench.py` runs the 8 spec cases and writes `BENCHMARK.md` with the measured results, failures included.

## v2 modes

### PDF support
If the response Content-Type is `application/pdf` or the URL path ends in `.pdf`, the text layer is extracted and the same marker/excerpt/exit-code contract applies. Extractor chain, first available wins: `pypdf` (if importable), then the `pdftotext` binary on PATH (plain text, no `-layout`), else exit 4 with "no PDF extractor available". A PDF yielding 0 non-whitespace characters (scanned images, dead text layer) is exit 4 as an extraction failure, never exit 2; any PDF with at least 1 character is read. (The 100-character floor applies to HTML only.) Output JSON now includes `"content_type": "pdf"` (or `"html"`).

### Claims mode
```
python veriread.py --claims claims.csv [--label text]
```
`claims.csv` has columns `url,marker[,note]` (an optional `url,...` header row is skipped). Each claim gets the full contract. Verdicts: **PASS** (exit 0, marker found), **FAIL** (exit 2, marker absent), **ERROR** (exit 3 or 4: refused or unreadable). ERROR is never reported as FAIL. Output is one line per claim plus `CLAIMS: <p> pass, <f> fail, <e> error of <n>`. Exit code: 0 all pass; 2 at least one FAIL and no ERROR; 4 at least one ERROR.

### Self-logging
Every invocation (each claim, in claims mode) appends one CSV line to `trial-log.csv` beside the script (override with `VERIREAD_LOG`): `timestamp, label, url, marker, exit_code, full_text_est_tokens, excerpt_est_tokens, absent_marker, ref_confirmed, ref_window_days, ref_age_days` (token fields blank unless found; the reference fields are blank unless reference inputs were supplied). A header row is written when the file is created. Label comes from `--label`, else `VERIREAD_LABEL`, else `manual`. A failed log write only warns on stderr; exit code and stdout are unaffected.

`python bench.py --v3` runs the absent-marker cases and appends them too.

`python bench.py --v2` runs v2 cases 9-12 and appends to `BENCHMARK.md` (plain `python bench.py` rewrites the v1 section only).

### Absent markers (v3)

```
python veriread.py <url> <marker> --absent <other marker>
```
Passes (exit 0) only if `marker` is on the page and `--absent` is not. If both are found, exit 2 with `fail_reason: "absent_marker_present"`, `absent_found: true`, `absent_offset`, and `absent_excerpt`; `excerpt` stays the context of the present marker. With `--absent`, the JSON always has `absent_marker` and `absent_found`. Refusals (3) and fetch errors (4) win: the absent marker is never evaluated on a failed read.

In claims files, an optional 4th column `absent` (header `url,marker,note,absent`) does the same; 2- and 3-column files work as before. A FAIL line ends with `marker_absent` or `absent_marker_present`. `trial-log.csv` gains a final `absent_marker` column (blank when unused).

### Reference freshness (v4)

```
python veriread.py <url> <marker> --ref-confirmed 2026-12-14 --ref-window-days 30
```

The marker you bring is a reference, and a reference can go stale. `--ref-confirmed` says when it was last confirmed against reality; `--ref-window-days` is its review window. If a window is set and the reference was never confirmed, or is older than the window, veriread refuses to run the check at all: no fetch, exit 5, and a JSON verdict of `REFERENCE STALE` with the reason named. It is a fourth state upstream of PASS / FAIL / ERROR, so a skipped check can never be read as a pass. Without a window the age is only logged; with neither flag, behavior is unchanged. In claims files the same inputs ride in optional 5th and 6th columns (`ref_confirmed`, `ref_window_days`), stale claims print as `STALE`, and the run exits 5 when any claim is stale and none errored. Every call logs the reference's confirmed date, window and age, so the log shows which yardsticks are expiring, not just which pages drift.
