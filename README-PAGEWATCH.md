# pagewatch

Change detection for watched pages. Silent on no change, shows the diff on change, and never mistakes an error for "unchanged". It imports `veriread.py` for fetching (SSRF wall, proxy handling, redirects, PDF text), so keep the two files together. Full contract: `PAGEWATCH-SPEC.md`.

## Usage

```
python pagewatch.py check <url> [--label L] [--ignore REGEX]... [--state PATH] [--log PATH]
python pagewatch.py check --watchlist watches.csv [--state PATH] [--log PATH]
python pagewatch.py baseline <url> [--label L] [--ignore REGEX]   # force a baseline reset
python pagewatch.py show <url>                                    # stored record as JSON
```

Single-URL `check` prints one JSON object and exits:

| Exit | Result |
|---|---|
| 0 | UNCHANGED |
| 1 | CHANGED (adds `added_lines` max 20, `removed_lines` max 10, plus true `*_total` counts) |
| 2 | BASELINE (stored by this run) |
| 3 | REFUSED (SSRF wall) |
| 4 | ERROR (fetch/extraction failure, HTTP not 200, or text below the floor: HTML < 100 chars, PDF empty) |

`show` exits 4 when the URL has no record.

A baseline is only ever stored from an HTTP 200 whose text clears the floor. REFUSED/ERROR bump `error_streak` and never touch the baseline. On CHANGED the baseline advances and the old snapshot is kept as `previous_snapshot`.

## Watchlist

CSV with columns `url,label,ignore` (header optional; `ignore` holds one or more regexes separated by `;`). Output is one line per watch (`<label>: UNCHANGED|BASELINE|REFUSED|ERROR (n in a row)|CHANGED` followed by `  + ` added lines), then `PAGEWATCH: <c> changed, <u> unchanged, <b> baselined, <e> errors of <n>`. Exit: 4 if any error/refused, else 1 if any changed, else 2 if any baselined, else 0.

## Normalization

Extracted text is split into lines, each stripped, empty lines and lines matching any `--ignore` regex (case-sensitive) dropped, then rejoined with `\n`. The hash is SHA-256 of that text as UTF-8. Ignore patterns apply per run only; use the same ones every time or the page will look CHANGED.

## Files and environment

- State: `pagewatch-state.json` beside the script (`--state` or `PAGEWATCH_STATE`). Writes are atomic.
- Log: `pagewatch-log.csv` beside the script (`--log` or `PAGEWATCH_LOG`), one line per check: `timestamp_iso,label,url,result,hash,added_total`. Log failures only warn on stderr.
- Label: `--label`, then the watchlist row, then `PAGEWATCH_LABEL`, then `manual`.
- If HTTPS checks fail with `CERTIFICATE_VERIFY_FAILED`, Python has no CA roots; point `SSL_CERT_FILE` at a CA bundle (e.g. certifi's `cacert.pem`).

See `PAGEWATCH-BENCHMARK.md` for test results and the deviations/interpretations I flagged.
