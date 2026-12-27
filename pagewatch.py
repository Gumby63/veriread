#!/usr/bin/env python3
"""pagewatch - change detection for watched pages. See PAGEWATCH-SPEC.md / README-PAGEWATCH.md.

Exit codes (single-URL check): 0 UNCHANGED, 1 CHANGED, 2 BASELINE, 3 REFUSED, 4 ERROR.
Fetch, SSRF wall, proxy handling, extraction and PDF path all come from veriread.py (imported).
"""
import argparse
import collections
import contextlib
import csv
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
import time

import veriread as vr

HERE = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT_CAP = 200000
MAX_ADDED = 20
MAX_REMOVED = 10
LOG_COLUMNS = ["timestamp_iso", "label", "url", "result", "hash", "added_total"]
EXIT = {"UNCHANGED": 0, "CHANGED": 1, "BASELINE": 2, "REFUSED": 3, "ERROR": 4}


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------ normalization
def line_normalize(s):
    """Spec B: split into lines, strip each, drop empty lines, rejoin with \\n."""
    return "\n".join(ln.strip() for ln in s.splitlines() if ln.strip())


@contextlib.contextmanager
def line_preserving_extraction():
    """veriread.normalize() collapses ALL whitespace (newlines too), which would destroy the
    line structure the spec's normalization/diff needs. veriread.py is not modified; for the
    duration of one extraction we swap its module-level normalize() for a line-preserving one,
    so veriread's own extraction chain (trafilatura/readability/stdlib, pypdf/pdftotext) runs
    unchanged. See PAGEWATCH-BENCHMARK.md, 'Flagged conflicts'."""
    orig = vr.normalize
    vr.normalize = lambda s: line_normalize(s.replace("\xa0", " "))
    try:
        yield
    finally:
        vr.normalize = orig


def apply_ignores(text, patterns):
    if not patterns:
        return text
    return "\n".join(ln for ln in text.split("\n") if not any(p.search(ln) for p in patterns))


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fetch_normalized(url, patterns):
    """Returns (text, kind, status). Raises vr.Refused / vr.FetchError."""
    deadline = time.monotonic() + vr.TOTAL_TIMEOUT
    final_url, status, body, ctype = vr.fetch(url, deadline)
    if status != 200:
        raise vr.FetchError("HTTP %d (only 200 accepted)" % status)
    with line_preserving_extraction():
        if vr.is_pdf(final_url, ctype, body):
            kind = "pdf"
            raw = vr.extract_pdf(body)
        else:
            kind = "html"
            raw = vr.extract_text(vr.decode_body(body, ctype), final_url)
    # Sanity floor is judged on the extracted text before ignore patterns.
    text = line_normalize(raw)
    if kind == "pdf":
        if not text.strip():
            raise vr.FetchError("PDF extraction failure: 0 chars of text; scanned image or dead text layer?")
    elif len(text) < vr.MIN_CHARS:
        raise vr.FetchError("extraction yielded %d chars (< %d)" % (len(text), vr.MIN_CHARS))
    return line_normalize(apply_ignores(text, patterns)), kind, status


# ------------------------------------------------------------ state
def state_path(arg):
    return arg or os.environ.get("PAGEWATCH_STATE") or os.path.join(HERE, "pagewatch-state.json")


def load_state(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("state file is not a JSON object")
    return data


def save_state(path, state):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".pagewatch-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def new_record(label):
    return {"label": label, "hash": None, "previous_hash": None, "baseline_set_at": None,
            "last_checked_at": None, "last_changed_at": None, "error_streak": 0,
            "content_type": None, "snapshot": None, "previous_snapshot": None,
            "snapshot_truncated": False, "previous_snapshot_truncated": False}


def cap(text):
    return (text[:SNAPSHOT_CAP], True) if len(text) > SNAPSHOT_CAP else (text, False)


def diff_lines(old, new):
    """Multiset line diff, order preserved. Returns (added, removed)."""
    oc, nc = collections.Counter(old.split("\n")), collections.Counter(new.split("\n"))
    added, removed = [], []
    for ln in new.split("\n"):
        if oc[ln] > 0:
            oc[ln] -= 1
        else:
            added.append(ln)
    for ln in old.split("\n"):
        if nc[ln] > 0:
            nc[ln] -= 1
        else:
            removed.append(ln)
    return added, removed


# ------------------------------------------------------------ core check
def do_check(url, label, ignores, spath, force_baseline=False):
    """Returns result dict. Never raises for fetch problems; state I/O errors propagate."""
    checked_at = now_iso()
    state = load_state(spath)
    rec = state.get(url)
    base_hash = rec.get("hash") if rec else None
    out = {"url": url, "label": label, "result": None, "hash": None,
           "baseline_hash": base_hash, "checked_at": checked_at, "error_streak": 0}
    try:
        try:
            patterns = [re.compile(p) for p in ignores]
        except re.error as e:
            raise vr.FetchError("invalid --ignore regex: %s" % e)
        text, kind, _ = fetch_normalized(url, patterns)
    except (vr.Refused, vr.FetchError) as e:
        refused = isinstance(e, vr.Refused)
        out["result"] = "REFUSED" if refused else "ERROR"
        out["error"] = str(e)
        text = None
    except Exception as e:
        out["result"] = "ERROR"
        out["error"] = "unexpected %s: %s" % (type(e).__name__, e)
        text = None

    if rec is None:
        rec = new_record(label)
    if label and label != "manual" or not rec.get("label"):
        rec["label"] = label
    rec["last_checked_at"] = checked_at

    if text is None:
        # error / refused: bump streak, never touch the baseline
        rec["error_streak"] = rec.get("error_streak", 0) + 1
    else:
        h = sha(text)
        out["hash"] = h
        out["content_type"] = kind
        rec["error_streak"] = 0
        if rec.get("hash") is None or force_baseline:
            out["result"] = "BASELINE"
            rec["hash"], rec["previous_hash"] = h, None
            rec["snapshot"], rec["snapshot_truncated"] = cap(text)
            rec["previous_snapshot"], rec["previous_snapshot_truncated"] = None, False
            rec["baseline_set_at"] = checked_at
            rec["content_type"] = kind
            out["baseline_hash"] = h
        elif h == rec["hash"]:
            out["result"] = "UNCHANGED"
        else:
            out["result"] = "CHANGED"
            old = rec.get("snapshot") or ""
            added, removed = diff_lines(old, text)
            out.update(added_lines=added[:MAX_ADDED], removed_lines=removed[:MAX_REMOVED],
                       added_total=len(added), removed_total=len(removed))
            if rec.get("snapshot_truncated") or len(text) > SNAPSHOT_CAP:
                out["diff_approximate"] = True  # a stored snapshot was truncated at 200,000 chars
            rec["previous_hash"] = rec["hash"]
            rec["previous_snapshot"] = rec.get("snapshot")
            rec["previous_snapshot_truncated"] = rec.get("snapshot_truncated", False)
            rec["hash"] = h
            rec["snapshot"], rec["snapshot_truncated"] = cap(text)
            rec["last_changed_at"] = checked_at
            rec["content_type"] = kind
    out["error_streak"] = rec["error_streak"]
    state[url] = rec
    save_state(spath, state)
    return out


# ------------------------------------------------------------ logging
def log_path(arg):
    return arg or os.environ.get("PAGEWATCH_LOG") or os.path.join(HERE, "pagewatch-log.csv")


def log_row(path, out):
    """Append one CSV line. Failures go to stderr only; never affect result or exit code."""
    try:
        new = not os.path.exists(path) or os.path.getsize(path) == 0
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(LOG_COLUMNS)
            w.writerow([out["checked_at"], out["label"], out["url"], out["result"],
                        out["hash"] or "", out.get("added_total", "")])
    except Exception as e:
        print("warning: pagewatch-log write failed: %s" % e, file=sys.stderr)


def default_label(*cands):
    for c in cands:
        if c:
            return c
    return os.environ.get("PAGEWATCH_LABEL") or "manual"


# ------------------------------------------------------------ watchlist
def read_watchlist(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.reader(f) if r and any(c.strip() for c in r)]
    if rows and rows[0][0].strip().lower() == "url":
        hdr = [c.strip().lower() for c in rows[0]]
        rows = rows[1:]
    else:
        hdr = ["url", "label", "ignore"]
    out = []
    for r in rows:
        d = {hdr[i]: r[i].strip() for i in range(min(len(hdr), len(r)))}
        if d.get("url"):
            ig = [p for p in (d.get("ignore") or "").split(";") if p]
            out.append((d["url"], d.get("label") or "", ig))
    return out


def run_watchlist(path, a, spath, lpath):
    try:
        rows = read_watchlist(path)
    except OSError as e:
        print("error: cannot read watchlist: %s" % e, file=sys.stderr)
        return 4
    c = u = b = e = 0
    for url, rlabel, ig in rows:
        label = default_label(a.label, rlabel)
        out = do_check(url, label, ig, spath)
        log_row(lpath, out)
        r = out["result"]
        if r == "CHANGED":
            c += 1
            print("%s: CHANGED" % label)
            for ln in out["added_lines"]:
                print("  + " + ln)
            if out["added_total"] > len(out["added_lines"]):
                print("  + ... and %d more" % (out["added_total"] - len(out["added_lines"])))
        elif r == "UNCHANGED":
            u += 1
            print("%s: UNCHANGED" % label)
        elif r == "BASELINE":
            b += 1
            print("%s: BASELINE" % label)
        elif r == "REFUSED":
            e += 1
            print("%s: REFUSED" % label)
        else:
            e += 1
            print("%s: ERROR (%d in a row)" % (label, out["error_streak"]))
    print("PAGEWATCH: %d changed, %d unchanged, %d baselined, %d errors of %d" % (c, u, b, e, c + u + b + e))
    return 4 if e else (1 if c else (2 if b else 0))


# ------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description="Change detection for watched pages")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, url_optional=False):
        p.add_argument("url", nargs="?" if url_optional else None)
        p.add_argument("--state", default=None)

    pc = sub.add_parser("check")
    common(pc, True)
    pc.add_argument("--label")
    pc.add_argument("--ignore", action="append", default=[], metavar="REGEX")
    pc.add_argument("--watchlist", metavar="CSV")
    pc.add_argument("--log", default=None)
    pb = sub.add_parser("baseline")
    common(pb)
    pb.add_argument("--label")
    pb.add_argument("--ignore", action="append", default=[], metavar="REGEX")
    pb.add_argument("--log", default=None)
    ps = sub.add_parser("show")
    common(ps)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    spath = state_path(a.state)

    if a.cmd == "show":
        try:
            rec = load_state(spath).get(a.url)
        except (OSError, ValueError) as e:
            print("error: cannot read state: %s" % e, file=sys.stderr)
            return 4
        if rec is None:
            print("no record for %s" % a.url, file=sys.stderr)
            return 4
        view = {k: v for k, v in rec.items() if k not in ("snapshot", "previous_snapshot")}
        view["url"] = a.url
        view["snapshot_chars"] = None if rec.get("snapshot") is None else len(rec["snapshot"])
        view["previous_snapshot_chars"] = (None if rec.get("previous_snapshot") is None
                                           else len(rec["previous_snapshot"]))
        print(json.dumps(view, indent=2, ensure_ascii=False))
        return 0

    lpath = log_path(a.log)
    try:
        if a.cmd == "check" and a.watchlist:
            if a.url or a.ignore:
                ap.error("--watchlist cannot be combined with <url> or --ignore")
            return run_watchlist(a.watchlist, a, spath, lpath)
        if not a.url:
            ap.error("url required (or --watchlist)")
        label = default_label(a.label)
        out = do_check(a.url, label, a.ignore, spath, force_baseline=(a.cmd == "baseline"))
    except (OSError, ValueError) as e:  # state file unreadable/unwritable: cannot vouch for any result
        print("error: state I/O failed: %s" % e, file=sys.stderr)
        return 4
    log_row(lpath, out)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return EXIT[out["result"]]


if __name__ == "__main__":
    sys.exit(main())
