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


def main():
    if "--v2" in sys.argv:
        main_v2()
    else:
        main_v1()


if __name__ == "__main__":
    main()
