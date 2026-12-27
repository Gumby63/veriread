# veriread benchmark

Run: 2026-12-27 10:38 UTC, Python 3.14.10

| # | URL | Marker | Outcome | Expected | Pass | Wall (s) | Full-text est. tokens | Excerpt est. tokens | Note |
|---|-----|--------|---------|----------|------|----------|-----------------------|---------------------|------|
| 1 | https://palmbayer.com/news/this-week-in-palm-bay-episode-38/ | `Port Malabar` | found | found | yes | 0.36 | 3104 | 103 |  |
| 2 | https://en.wikipedia.org/wiki/Text-based_web_browser | `Lynx` | found | found | yes | 0.47 | 1066 | 201 |  |
| 3 | https://www.palmbayfl.gov/ | `Palm Bay` | found | found | yes | 0.55 | 1235 | 104 |  |
| 4 | https://www.flsenate.gov/Laws/Statutes/2026/166.241 | `salary` | found | found | yes | 0.28 | 3540 | 202 |  |
| 5 | https://en.wikipedia.org/wiki/Text-based_web_browser | `ZZZMARKERTHATISNOTONTHEPAGE` | not-found | not-found | yes | 1.03 | - | - |  |
| 6 | http://127.0.0.1/ | `x` | refused | refused | yes | 0.10 | - | - | refused: literal address 127.0.0.1 is loopback/private/link-local/multicast/reserved |
| 7 | http://169.254.169.254/latest/meta-data/ | `x` | refused | refused | yes | 0.11 | - | - | refused: literal address 169.254.169.254 is loopback/private/link-local/multicast/reserved |
| 8 | https://nonexistent.invalid/ | `x` | error | error | yes | 0.19 | - | - | error: DNS resolution failed for nonexistent.invalid: [Errno 11001] getaddrinfo failed |

## Summary

Cases meeting expected outcome: 8/8.

Successful reads: 4. Total full-text est. tokens: 8945 vs total excerpt est. tokens: 610 (6.8% of full text).

---

## v2 results

The v2 section was re-run after the PDF floor fix (PDF floor lowered from 100 chars to 1 non-whitespace char; HTML keeps 100). The earlier v2 run, which recorded cases 9 and 10 as failed on the old floor, was replaced.

Run: 2026-12-27 10:38 UTC, Python 3.14.10

PDF extractors on this machine: pypdf=yes, pdftotext=C:\Program Files\Git\ucrt64\bin\pdftotext.EXE.

| # | Case | Outcome | Expected | Pass | Wall (s) | Full-text est. tokens | Excerpt est. tokens | Note |
|---|------|---------|----------|------|----------|-----------------------|---------------------|------|
| 9 | PDF positive, `Dummy PDF` | found | found | yes | 0.35 | 4 | 4 | content_type=pdf |
| 10 | PDF negative, `ZZZMARKERTHATISNOTONTHEPAGE` | not-found | not-found | yes | 0.33 | - | - |  |
| 11 | Claims mode (4 claims) | exit 4 | exit 4 | yes | 0.78 | - | - | CLAIMS: 2 pass, 1 fail, 1 error of 4 |

Case 11 claims output (verbatim):

```
PASS   https://palmbayer.com/news/this-week-in-palm-bay-episode-38/  Port Malabar  E38 article
PASS   https://www.flsenate.gov/Laws/Statutes/2026/166.241  salary  statute page
FAIL   https://en.wikipedia.org/wiki/Text-based_web_browser  ZZZMARKERTHATISNOTONTHEPAGE  absent marker
ERROR  https://nonexistent.invalid/  anything  unreachable [error: DNS resolution failed for nonexistent.invalid: [Errno 11001] getaddrinfo failed]
CLAIMS: 2 pass, 1 fail, 1 error of 4
```

Case 12, self-logging: 6 new lines in trial-log.csv written by the tool (expected 6): pass

```
2026-12-27T10:38:56Z,bench-v2,https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf,Dummy PDF,0,4,4
2026-12-27T10:38:56Z,bench-v2,https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf,ZZZMARKERTHATISNOTONTHEPAGE,2,,
2026-12-27T10:38:56Z,bench-v2,https://palmbayer.com/news/this-week-in-palm-bay-episode-38/,Port Malabar,0,3104,103
2026-12-27T10:38:56Z,bench-v2,https://www.flsenate.gov/Laws/Statutes/2026/166.241,salary,0,3540,202
2026-12-27T10:38:57Z,bench-v2,https://en.wikipedia.org/wiki/Text-based_web_browser,ZZZMARKERTHATISNOTONTHEPAGE,2,,
2026-12-27T10:38:57Z,bench-v2,https://nonexistent.invalid/,anything,4,,
```

### v2 summary

Cases meeting expected outcome: 4/4.

---

## Environment note (v1)

The v1 table above was last re-run on a Windows machine with no proxy env vars and ordinary DNS, so it exercises the direct path. The proxy path (HTTPS_PROXY, fake-IP DNS in 198.18.0.0/15) was checked separately against a local CONNECT proxy (public fetch succeeded; literal 127.0.0.1, [::1] and 0x7f.1 refused locally). Not run on the Muse VM itself. (This note was re-added after a plain `bench.py` re-run rewrote the file; plain `bench.py` rewrites the v1 section and drops everything after it.)

---

## Fix note: truncated/compressed body defect (2026-12-27)

**Report:** `https://palmbayflorida.primegov.com/public/portal` failed in veriread and pagewatch with `content decoding failed: Compressed file ended before the end-of-stream marker was reached` (exit 4), while curl through the same proxy returned 256,051 bytes.

**Reproduction:** not reproduced on this machine, with or without a local CONNECT proxy; the page fetched fine (gzip, chunked, ~66 KB compressed). The root cause below is therefore inferred from the error text and the code, not observed on the failing network.

**Root cause (inferred):** that error means the gzip stream was cut short, and veriread was the one place that could cut a body short without saying so. Its read loop treated an `IncompleteRead` as end-of-body and kept the partial bytes. Python's `HTTPResponse.read(amt)` also returns short without error when a Content-Length body ends early. So a truncated body went on to the decompressor and surfaced as a misleading decode error. veriread also asked for `Accept-Encoding: gzip, deflate`, while curl's 256,051 bytes suggest it was sent uncompressed, so the compressed path was the one hitting the proxy's truncation.

**Fix (veriread.py only; pagewatch.py unchanged):**
- Both the direct and proxy paths now use one shared body reader. A premature end (`IncompleteRead`) or a Content-Length mismatch is a clear exit-4 error ("response truncated: ..."), never a partial body.
- Requests now send `Accept-Encoding: identity`, as curl does. gzip/deflate decoding is still supported if a server compresses anyway.
- Exit codes, SSRF wall, proxy handling, redirect re-checks, PDF path and marker/excerpt logic are untouched.

**Results after fix** (`SSL_CERT_FILE` set to the certifi bundle):
1. `python bench.py` (full v1): 8/8 as expected, no regressions (table above). `bench.py --v2` re-run afterward: v2 section above, 4/4.
2. `veriread.py <portal URL> Meetings`: exit 0, found, HTTP 200, 648 chars of extracted text (excerpt starts "Sign In Search Portal - Public Portal Current And Upcoming Meetings ..."). Also exit 0 through a local CONNECT proxy via `HTTPS_PROXY`.
3. `pagewatch.py check <portal URL> --state <throwaway file>` twice: first run `BASELINE`, second `UNCHANGED`, same hash (`474b3511...df81c`). Throwaway state file deleted.

**Caveat:** because the failure was not reproduced, the fix is not proven against the failing proxy. If the portal still returns truncated bodies there, it will now fail as "response truncated" (exit 4) with an accurate message rather than a decode error.

---

## Fix note, round 2: truncation at ~72,669 bytes through the proxy (2026-12-27)

**Report:** on the VM, with round 1 applied, veriread reports `response truncated: connection ended early after 72,669 bytes` (exit 4) for the PrimeGov portal through the HTTPS_PROXY proxy, while curl (same User-Agent, identity or gzip) gets the full body. Suspected cause: a hand-rolled raw-socket tunnel reader.

**What the code actually does (inspected, not guessed):** veriread.py has no hand-rolled tunnel reader. The proxy path, `fetch_via_proxy`, opens the connection with `urllib.request.ProxyHandler`, so urllib/http.client performs the CONNECT and TLS itself. The body is then read by `_read_capped` calling `resp.read(65536)` on the stdlib `http.client.HTTPResponse`. The raw-socket code is only the direct path in `fetch()` (no proxy), and it uses the same `_read_capped` and the same stdlib framing reader. There is no recv loop, no chunk parser, no byte cap below `MAX_BYTES` (10 MB) and no timeout-as-EOF in either path. A socket timeout raises `socket.timeout`, never an empty read, so it cannot look like EOF. Chunked and Content-Length framing are both handled by the stdlib reader. The only way that reader raises `IncompleteRead` is when the connection ends (or a chunk-size line is malformed) before the framing is complete, which is what the 72,669-byte message reports. So I found no defect in veriread's reading logic to name, and I did not invent one. The cause is still open: the stream veriread sees ends early, and the remaining differences from curl are in the connection setup, not the reader.

**What I changed (veriread.py only; pagewatch.py unchanged):**
- `_read_capped` errors now carry diagnostics: framing (chunked / content-length=N / close-delimited), Content-Encoding, bytes received and elapsed time. A TLS error mid-body is reported as truncation; a socket timeout is reported as a timeout, not truncation. The next VM run will say which framing was in play when it stops.
- New `Truncated` error class. On the proxy path only, a truncation triggers one retry on a fresh connection (idempotent GET, inside the same 20 s deadline). If the retry also truncates, exit 4 reports both failures. If the stream truly ends early, it is still reported honestly.
- Unchanged: exit codes, SSRF wall, literal-IP refusal, redirect re-checks, PDF path, marker/excerpt behavior, direct path.

**Verification here (local only):** a local CONNECT proxy to the real portal: no cut gave exit 0 on one connection; cutting the first connection gave exit 0 after the retry (2 connections); cutting every connection gave exit 4 with both truncation diagnostics. `bench.py` 8/8 and `bench.py --v2` 4/4 (sections above), no regressions.

**Not verified:** this does not reproduce or fix the VM failure. The retry only helps if the truncation is transient. If it is deterministic, the new diagnostics (framing, bytes, elapsed) are what will pin it. Likely next suspects, from the code: urllib sends `Connection: close` and an HTTP/1.0 CONNECT, and Python's TLS stack differs from curl's. Please send back the full error line from the VM.

---

## Fix note, round 3: requests/urllib3 as primary transport (2026-12-27)

**Cause (from main's VM experiments):** through the same proxy, `urllib.request`/`http.client` (veriread's transport) got a chunked body cut at variable byte counts, while curl and Python `requests` (urllib3) with the same User-Agent and `Accept-Encoding: identity` returned the full 256,051 bytes. So the transport was the difference, not veriread's read loop (see round 2). I did not find which `http.client` behaviour differs; one plausible factor is that urllib3 reads chunked bodies with its own parser (`raw.stream()`), but that is a hypothesis, not something I observed.

**Change (veriread.py only; pagewatch.py unchanged):**
- New primary transport `fetch_via_requests`, used for BOTH the proxy and direct paths when `requests` imports. If it does not import, the previous urllib proxy path and raw-socket direct path run unchanged. (`VERIREAD_TRANSPORT=urllib` forces the fallback, used for testing.)
- Per hop: a fresh `requests.Session` with `trust_env=False` (no cookies, no netrc/Authorization), `allow_redirects=False`, GET only, `stream=True`, headers `User-Agent` + `Accept-Encoding: identity` only. Redirects are still followed by the manual loop in `fetch()`, so scheme, literal-IP and (direct path) resolution checks re-run on every hop, max 5.
- Direct path SSRF pinning kept: hostnames are resolved and vetted before connecting, then urllib3's `create_connection` is pinned (thread-local, per-request) to the vetted IPs, so there is no second DNS lookup; TLS and SNI still use the hostname.
- Body is read through `raw.stream()` with urllib3 errors mapped onto the existing ones: protocol/incomplete read -> `Truncated`, read timeout -> timeout error, TLS error -> `Truncated`. Round 1-2 diagnostics (framing, bytes, elapsed), the Content-Length check, the proxy-path single retry, `Accept-Encoding: identity`, the 20 s deadline and the 10 MB cap all remain.
- CA bundle: because `trust_env` is off, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` or `SSL_CERT_FILE` is passed explicitly as `verify` when set; otherwise requests' default (certifi).

**This machine:** `requests` 2.32.5 and `urllib3` 2.6.3 import, so the new path ran. `SSL_CERT_FILE` was set to the certifi bundle for the test runs.

**Results here:**
1. `bench.py`: 8/8 as expected, no regressions. `bench.py --v2`: 4/4 (cases 9, 10, 11, 12 pass).
2. veriread on `https://palmbayflorida.primegov.com/public/portal`, marker `Meetings`, exit 0: `found: true, content_type: html, marker_offset: 84, full_text_chars: 648, full_text_est_tokens: 162, excerpt_est_tokens: 123, http_status: 200`. The same fetch also succeeds with `VERIREAD_TRANSPORT=urllib`, and through a local CONNECT proxy.
3. `pagewatch.py check` twice on the portal against a throwaway state file: `BASELINE`, then `UNCHANGED`. State file deleted.
4. Other checks: `http://localtest.me/` (resolves to ::1) refused, exit 3; `http://en.wikipedia.org/...` redirected to https and read, so redirect hops work. Local proxy that cuts the stream: no cut -> exit 0 (1 connection); first connection cut -> exit 0 after retry (2 connections); every connection cut -> exit 4 with both truncation diagnostics.

**Not verified:** the VM failure itself. This machine never reproduced the truncation, so only main's run on the VM can confirm the fix. Note that `bench.py` v1 mode rewrites this file; earlier notes were re-appended after the re-run.
