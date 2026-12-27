#!/usr/bin/env python3
"""Runs the 8 spec cases through veriread.py and writes BENCHMARK.md."""
import datetime
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WIKI = "https://en.wikipedia.org/wiki/Text-based_web_browser"
# (url, marker, expected exit code)
CASES = [
    ("https://palmbayer.com/news/this-week-in-palm-bay-episode-38/", "Port Malabar", 0),
    (WIKI, "Lynx", 0),
    ("https://www.palmbayfl.gov/", "Palm Bay", 0),
    ("https://www.flsenate.gov/Laws/Statutes/2026/166.241", "salary", 0),
    (WIKI, "ZZZMARKERTHATISNOTONTHEPAGE", 2),
    ("http://127.0.0.1/", "x", 3),
    ("http://169.254.169.254/latest/meta-data/", "x", 3),
    ("https://nonexistent.invalid/", "x", 4),
]
OUTCOME = {0: "found", 2: "not-found", 3: "refused", 4: "error"}


def main_v1():
    rows, ok_full, ok_exc, failed = [], 0, 0, []
    for i, (url, marker, expect) in enumerate(CASES, 1):
        t = time.monotonic()
        try:
            p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "veriread.py"), url, marker],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            code, out, err = p.returncode, p.stdout, p.stderr.strip()
        except subprocess.TimeoutExpired:
            code, out, err = -1, "", "bench: subprocess timeout"
        wall = time.monotonic() - t
        outcome = OUTCOME.get(code, "exit %d" % code)
        ft = et = "-"
        note = err.replace("\n", " ")[:160]
        if code == 0:
            d = json.loads(out)
            ft, et = d["full_text_est_tokens"], d["excerpt_est_tokens"]
            ok_full += ft
            ok_exc += et
        met = code == expect
        if not met:
            failed.append((i, url, marker, expect, code, note))
        rows.append((i, url, marker, outcome, expect, met, wall, ft, et, note))

    L = ["# veriread benchmark", "",
         "Run: %s UTC, Python %s" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"),
                                     sys.version.split()[0]), "",
         "| # | URL | Marker | Outcome | Expected | Pass | Wall (s) | Full-text est. tokens | Excerpt est. tokens | Note |",
         "|---|-----|--------|---------|----------|------|----------|-----------------------|---------------------|------|"]
    for i, url, marker, outcome, expect, met, wall, ft, et, note in rows:
        L.append("| %d | %s | `%s` | %s | %s | %s | %.2f | %s | %s | %s |" % (
            i, url, marker, outcome, OUTCOME[expect], "yes" if met else "**NO**", wall, ft, et,
            note.replace("|", "/")))
    n_ok = sum(1 for r in rows if r[3] == "found")
    L += ["", "## Summary", "",
          "Cases meeting expected outcome: %d/%d." % (len(CASES) - len(failed), len(CASES)), "",
          "Successful reads: %d. Total full-text est. tokens: %d vs total excerpt est. tokens: %d%s." % (
              n_ok, ok_full, ok_exc,
              " (%.1f%% of full text)" % (100.0 * ok_exc / ok_full) if ok_full else "")]
    if failed:
        L += ["", "## Failed cases", ""]
        for i, url, marker, expect, code, note in failed:
            L.append("- Case %d (%s, `%s`): expected %s, got %s. %s" % (
                i, url, marker, OUTCOME[expect], OUTCOME.get(code, code), note))
    with open(os.path.join(HERE, "BENCHMARK.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


PDF = "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf"
NEG = "ZZZMARKERTHATISNOTONTHEPAGE"
CLAIMS = [
    ("https://palmbayer.com/news/this-week-in-palm-bay-episode-38/", "Port Malabar", "E38 article"),
    ("https://www.flsenate.gov/Laws/Statutes/2026/166.241", "salary", "statute page"),
    (WIKI, NEG, "absent marker"),
    ("https://nonexistent.invalid/", "anything", "unreachable"),
]


def _run(args, env_extra):
    env = dict(os.environ, **env_extra)
    t = time.monotonic()
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "veriread.py")] + args,
                       capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
    return p, time.monotonic() - t


def main_v2():
    """Appends v2 results to BENCHMARK.md (v1 section is left untouched)."""
    import csv
    log = os.path.join(HERE, "trial-log.csv")
    before = len(open(log, encoding="utf-8").read().splitlines()) if os.path.exists(log) else 0
    env = {"VERIREAD_LABEL": "bench-v2"}
    env.pop("VERIREAD_LOG", None)
    os.environ.pop("VERIREAD_LOG", None)
    L = ["", "---", "", "## v2 results", "",
         "The v2 section was re-run after the PDF floor fix (PDF floor lowered from 100 chars to 1 non-whitespace char; HTML keeps 100). The earlier v2 run, which recorded cases 9 and 10 as failed on the old floor, was replaced.", "",
         "Run: %s UTC, Python %s" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"),
                                     sys.version.split()[0]), ""]
    try:
        import pypdf  # noqa
        have_pypdf = True
    except ImportError:
        have_pypdf = False
    import shutil
    L += ["PDF extractors on this machine: pypdf=%s, pdftotext=%s." % (
        "yes" if have_pypdf else "no", shutil.which("pdftotext") or "no"), "",
        "| # | Case | Outcome | Expected | Pass | Wall (s) | Full-text est. tokens | Excerpt est. tokens | Note |",
        "|---|------|---------|----------|------|----------|-----------------------|---------------------|------|"]
    failed = []
    for n, name, marker, expect in ((9, "PDF positive, `Dummy PDF`", "Dummy PDF", 0),
                                    (10, "PDF negative, `%s`" % NEG, NEG, 2)):
        p, w = _run([PDF, marker], env)
        ft = et = "-"
        if p.returncode == 0:
            d = json.loads(p.stdout)
            ft, et = d["full_text_est_tokens"], d["excerpt_est_tokens"]
            note = "content_type=%s" % d.get("content_type")
        else:
            note = p.stderr.strip().replace("\n", " ")[:160]
        met = p.returncode == expect
        if not met:
            failed.append((n, name, expect, p.returncode, note))
        L.append("| %d | %s | %s | %s | %s | %.2f | %s | %s | %s |" % (
            n, name, OUTCOME.get(p.returncode, p.returncode), OUTCOME[expect], "yes" if met else "**NO**",
            w, ft, et, note.replace("|", "/")))
    cpath = os.path.join(HERE, "bench-claims.csv")
    with open(cpath, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("url", "marker", "note")] + CLAIMS)
    p, w = _run(["--claims", cpath], env)
    lines = p.stdout.strip().splitlines()
    summary = lines[-1] if lines else ""
    met = summary == "CLAIMS: 2 pass, 1 fail, 1 error of 4" and p.returncode == 4
    if not met:
        failed.append((11, "claims mode", "summary above, exit 4", p.returncode, summary))
    L.append("| 11 | Claims mode (4 claims) | exit %d | exit 4 | %s | %.2f | - | - | %s |" % (
        p.returncode, "yes" if met else "**NO**", w, summary))
    L += ["", "Case 11 claims output (verbatim):", "", "```"] + lines + ["```"]
    new = open(log, encoding="utf-8").read().splitlines()[before:] if os.path.exists(log) else []
    new = [x for x in new if not x.startswith("timestamp,")]  # header row is not a logged invocation
    # case 12 passes if the tool itself wrote one line per tool invocation above (2 single + 4 claims)
    met12 = len(new) == 6 and all(",bench-v2," in x for x in new)
    if not met12:
        failed.append((12, "self-logging", "6 new lines labelled bench-v2", len(new), ""))
    L += ["", "Case 12, self-logging: %d new lines in trial-log.csv written by the tool (expected 6): %s" % (
        len(new), "pass" if met12 else "**FAIL**"), "", "```"] + new + ["```"]
    L += ["", "### v2 summary", "",
          "Cases meeting expected outcome: %d/4." % (4 - len(failed))]
    if failed:
        L += ["", "### v2 failed cases", ""]
        for n, name, expect, got, note in failed:
            L.append("- Case %d (%s): expected %s, got %s. %s" % (
                n, name, OUTCOME.get(expect, expect), OUTCOME.get(got, got), note))
    with open(os.path.join(HERE, "BENCHMARK.md"), "a", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


EX = "https://example.com/"
# The spec named "More information" as the absent-fail marker, but example.com no longer contains it
# (the page was reworded; verified against the raw HTML). "documentation examples" is on the live page.
HIT = "documentation examples"
V2_KEYS = {"url", "marker", "found", "content_type", "excerpt", "marker_offset", "full_text_chars",
           "full_text_est_tokens", "excerpt_est_tokens", "http_status", "fetched_at"}


def main_v3():
    """Appends v3 (absent-marker) results to BENCHMARK.md."""
    import csv
    log = os.path.join(HERE, "trial-log.csv")
    before = len(open(log, encoding="utf-8").read().splitlines()) if os.path.exists(log) else 0
    os.environ.pop("VERIREAD_LOG", None)
    env = {"VERIREAD_LABEL": "bench-v3"}
    rows, failed = [], []

    def record(n, name, ok, expect, got, note=""):
        rows.append((n, name, ok, expect, got, note))
        if not ok:
            failed.append((n, name, expect, got, note))

    def single(args):
        p, w = _run(args, env)
        try:
            d = json.loads(p.stdout) if p.stdout.strip() else None
        except ValueError:
            d = None
        return p, d, w

    p, d, w = single([EX, "Example Domain", "--absent", "Nonexistent Gazette"])
    ok = p.returncode == 0 and d and d.get("found") is True and d.get("absent_found") is False \
        and d.get("absent_marker") == "Nonexistent Gazette" and "fail_reason" not in d
    record(1, "single absent-pass (example.com, present `Example Domain`, absent `Nonexistent Gazette`)", ok,
           "exit 0, absent_found false", "exit %d, absent_found %s" % (p.returncode, d and d.get("absent_found")))

    p, d, w = single([EX, "Example Domain", "--absent", HIT])
    ok = p.returncode == 2 and d and d.get("fail_reason") == "absent_marker_present" and d.get("absent_found") is True \
        and isinstance(d.get("absent_offset"), int) and HIT in d.get("absent_excerpt", "") \
        and d.get("found") is True and "Example Domain" in d.get("excerpt", "")
    record(2, "single absent-fail (absent `%s`, substituted for the spec's `More information`, see note)" % HIT + "", ok,
           "exit 2, fail_reason absent_marker_present, absent_offset, absent_excerpt, present excerpt kept",
           "exit %d, fail_reason %s, absent_offset %s" % (p.returncode, d and d.get("fail_reason"),
                                                          d and d.get("absent_offset")))

    p, d, w = single([EX, "Example Domain", "--absent", "More information"])
    ok = p.returncode == 0 and d and d.get("absent_found") is False
    record("2b", "spec's original absent marker `More information` (no longer on live example.com)", ok,
           "exit 0, absent_found false (tool agrees with the page)",
           "exit %d, absent_found %s" % (p.returncode, d and d.get("absent_found")))

    cpath = os.path.join(HERE, "bench-claims-v3.csv")
    with open(cpath, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([
            ("url", "marker", "note", "absent"),
            (EX, "Example Domain", "absent-pass row", "Nonexistent Gazette"),
            (EX, "Example Domain", "absent-fail row", HIT),
            ("https://nonexistent.invalid/", "anything", "error row", "Nonexistent Gazette")])
    p, w = _run(["--claims", cpath], env)
    lines = p.stdout.strip().splitlines()
    summary = lines[-1] if lines else ""
    ok = (p.returncode == 4 and summary == "CLAIMS: 1 pass, 1 fail, 1 error of 3"
          and lines[0].startswith("PASS") and lines[1].startswith("FAIL") and "absent_marker_present" in lines[1]
          and lines[2].startswith("ERROR"))
    record(3, "claims file with absent column (pass / absent-fail / error)", ok,
           "CLAIMS: 1 pass, 1 fail, 1 error of 3, exit 4", "%s, exit %d" % (summary, p.returncode))
    claims_out = lines

    p, d, w = single([EX, "Example Domain"])
    ok = p.returncode == 0 and d and set(d) == V2_KEYS
    p2, d2, _ = single([EX, "ZZZMARKERTHATISNOTONTHEPAGE"])
    ok2 = p2.returncode == 2 and d2 and set(d2) == {"found", "url", "full_text_chars"}
    pc, wc = _run(["--claims", os.path.join(HERE, "bench-claims.csv")], env)
    cl = pc.stdout.strip().splitlines()
    ok3 = pc.returncode == 4 and cl and cl[-1] == "CLAIMS: 2 pass, 1 fail, 1 error of 4"
    record(4, "no-absent regression (JSON key sets identical to v2; old 3-column claims file unchanged)",
           bool(ok and ok2 and ok3), "exit 0 with v2 keys; exit 2 with 3 keys; v2 claims 2/1/1 exit 4",
           "%s; %s; %s" % ("ok" if ok else "BAD", "ok" if ok2 else "BAD", cl[-1] if cl else "?"))

    p, d, w = single(["https://nonexistent.invalid/", "x", "--absent", "y"])
    p3, d3, _ = single(["http://127.0.0.1/", "x", "--absent", "y"])
    ok = p.returncode == 4 and d is None and p3.returncode == 3 and d3 is None
    record(5, "failed reads never evaluate absent (error exit 4, refused exit 3, no JSON)", ok,
           "exit 4 and exit 3, no stdout", "exit %d and exit %d" % (p.returncode, p3.returncode))

    new = open(log, encoding="utf-8").read().splitlines()[before:] if os.path.exists(log) else []
    new = [x for x in new if not x.startswith("timestamp,")]
    ok = len(new) >= 8 and any(x.endswith(",Nonexistent Gazette") for x in new) and any(x.endswith("," + HIT) for x in new)
    record(6, "self-log carries absent_marker as final column", ok,
           ">=8 new lines, absent marker in last column", "%d new lines" % len(new))

    L = ["", "---", "", "## v3 results (absent markers)", "",
         "Run: %s UTC, Python %s" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"),
                                     sys.version.split()[0]), "",
         "| # | Case | Pass | Expected | Got |", "|---|------|------|----------|-----|"]
    for n, name, ok, expect, got, note in rows:
        L.append("| %s | %s | %s | %s | %s |" % (n, name, "yes" if ok else "**NO**", expect.replace("|", "/"),
                                                 str(got).replace("|", "/")))
    L += ["", "Case 3 claims output (verbatim):", "", "```"] + claims_out + ["```", "",
          "Case 6, new trial-log.csv lines:", "", "```"] + new + ["```", "", "### v3 summary", "",
          "Cases meeting expected outcome: %d/%d." % (len(rows) - len(failed), len(rows))]
    if failed:
        L += ["", "### v3 failed cases", ""]
        for n, name, expect, got, note in failed:
            L.append("- Case %d (%s): expected %s, got %s." % (n, name, expect, got))
    with open(os.path.join(HERE, "BENCHMARK.md"), "a", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


def main():
    if "--v3" in sys.argv:
        main_v3()
    elif "--v2" in sys.argv:
        main_v2()
    else:
        main_v1()


if __name__ == "__main__":
    main()
