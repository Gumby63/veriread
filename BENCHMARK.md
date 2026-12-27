# veriread benchmark

Run: 2026-12-27 09:50 UTC, Python 3.14.10

| # | URL | Marker | Outcome | Expected | Pass | Wall (s) | Full-text est. tokens | Excerpt est. tokens | Note |
|---|-----|--------|---------|----------|------|----------|-----------------------|---------------------|------|
| 1 | https://palmbayer.com/news/this-week-in-palm-bay-episode-38/ | `Port Malabar` | found | found | yes | 0.49 | 3104 | 103 |  |
| 2 | https://en.wikipedia.org/wiki/Text-based_web_browser | `Lynx` | found | found | yes | 0.43 | 1066 | 201 |  |
| 3 | https://www.palmbayfl.gov/ | `Palm Bay` | found | found | yes | 0.51 | 1235 | 104 |  |
| 4 | https://www.flsenate.gov/Laws/Statutes/2026/166.241 | `salary` | found | found | yes | 0.29 | 3540 | 202 |  |
| 5 | https://en.wikipedia.org/wiki/Text-based_web_browser | `ZZZMARKERTHATISNOTONTHEPAGE` | not-found | not-found | yes | 0.33 | - | - |  |
| 6 | http://127.0.0.1/ | `x` | refused | refused | yes | 0.09 | - | - | refused: literal address 127.0.0.1 is loopback/private/link-local/multicast/reserved |
| 7 | http://169.254.169.254/latest/meta-data/ | `x` | refused | refused | yes | 0.09 | - | - | refused: literal address 169.254.169.254 is loopback/private/link-local/multicast/reserved |
| 8 | https://nonexistent.invalid/ | `x` | error | error | yes | 0.14 | - | - | error: DNS resolution failed for nonexistent.invalid: [Errno 11001] getaddrinfo failed |

## Summary

Cases meeting expected outcome: 8/8.

Successful reads: 4. Total full-text est. tokens: 8945 vs total excerpt est. tokens: 610 (6.8% of full text).

## Environment note

This run was on a Windows machine with no proxy env vars set and ordinary DNS, so it exercised the direct (no-proxy) path only, which is unchanged. The proxy path (HTTPS_PROXY, fake-IP DNS in 198.18.0.0/15) was not exercised by this benchmark; it was checked separately against a local CONNECT proxy (public fetch succeeded through it; literal 127.0.0.1, [::1] and 0x7f.1 were refused locally). It has not been run on the Muse VM itself.

---

## v2 results

The v2 section was re-run after the PDF floor fix (PDF floor lowered from 100 chars to 1 non-whitespace char; HTML keeps 100). The earlier v2 run, which recorded cases 9 and 10 as failed on the old floor, was replaced.

Run: 2026-12-27 09:58 UTC, Python 3.14.10

PDF extractors on this machine: pypdf=yes, pdftotext=C:\Program Files\Git\ucrt64\bin\pdftotext.EXE.

| # | Case | Outcome | Expected | Pass | Wall (s) | Full-text est. tokens | Excerpt est. tokens | Note |
|---|------|---------|----------|------|----------|-----------------------|---------------------|------|
| 9 | PDF positive, `Dummy PDF` | found | found | yes | 0.34 | 4 | 4 | content_type=pdf |
| 10 | PDF negative, `ZZZMARKERTHATISNOTONTHEPAGE` | not-found | not-found | yes | 0.29 | - | - |  |
| 11 | Claims mode (4 claims) | exit 4 | exit 4 | yes | 0.86 | - | - | CLAIMS: 2 pass, 1 fail, 1 error of 4 |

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
2026-12-27T09:58:54Z,bench-v2,https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf,Dummy PDF,0,4,4
2026-12-27T09:58:54Z,bench-v2,https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf,ZZZMARKERTHATISNOTONTHEPAGE,2,,
2026-12-27T09:58:55Z,bench-v2,https://palmbayer.com/news/this-week-in-palm-bay-episode-38/,Port Malabar,0,3104,103
2026-12-27T09:58:55Z,bench-v2,https://www.flsenate.gov/Laws/Statutes/2026/166.241,salary,0,3540,202
2026-12-27T09:58:55Z,bench-v2,https://en.wikipedia.org/wiki/Text-based_web_browser,ZZZMARKERTHATISNOTONTHEPAGE,2,,
2026-12-27T09:58:55Z,bench-v2,https://nonexistent.invalid/,anything,4,,
```

### v2 summary

Cases meeting expected outcome: 4/4.
