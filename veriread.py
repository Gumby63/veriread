#!/usr/bin/env python3
"""veriread - verified excerpt reader. See README.md.

Exit codes: 0 found, 2 marker not found, 3 refused by safety wall, 4 fetch/extraction error,
5 REFERENCE STALE (check not run: the reference itself is outside its review window).
"""
import argparse
import csv
import datetime
import io
import os
import shutil
import subprocess
import tempfile
import threading
import gzip
import html.parser
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

USER_AGENT = "veriread/0.1 (read-only excerpt verifier)"
MAX_REDIRECTS = 5
TOTAL_TIMEOUT = 20.0
MAX_BYTES = 10 * 1024 * 1024
MIN_CHARS = 100


class Refused(Exception):
    pass


class FetchError(Exception):
    pass


class Truncated(FetchError):
    """Stream ended before the framing said it should (honest exit-4 error)."""


# ---------------------------------------------------------------- safety wall
def _addr_ok(ip):
    return not (ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast
                or ip.is_reserved or ip.is_unspecified
                or (ip.version == 6 and ip.ipv4_mapped is not None
                    and not _addr_ok(ip.ipv4_mapped)))


def resolve_checked(host, port, deadline):
    """Resolve host; refuse if ANY address is disallowed. Returns list of (family, ip_str)."""
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        infos = [(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, str(ip))]
    except ValueError:
        try:
            raw = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise FetchError("DNS resolution failed for %s: %s" % (host, e))
        infos = [(r[0], r[4][0]) for r in raw]
    if not infos:
        raise FetchError("no addresses for %s" % host)
    for _, a in infos:
        a = a.split("%")[0]
        if not _addr_ok(ipaddress.ip_address(a)):
            raise Refused("address %s for host %s is loopback/private/link-local/multicast/reserved" % (a, host))
    return infos


def _remaining(deadline):
    r = deadline - time.monotonic()
    if r <= 0:
        raise FetchError("total timeout of %ds exceeded" % TOTAL_TIMEOUT)
    return r


def _connect_pinned(scheme, host, port, infos, deadline):
    """Connect to a vetted IP (no second DNS lookup, defeating rebinding)."""
    last = None
    for fam, ip in infos:
        try:
            s = socket.socket(fam, socket.SOCK_STREAM)
            s.settimeout(_remaining(deadline))
            s.connect((ip, port))
            if scheme == "https":
                ctx = ssl.create_default_context()
                s = ctx.wrap_socket(s, server_hostname=host)
            return s
        except FetchError:
            raise
        except (OSError, ssl.SSLError) as e:
            last = e
    raise FetchError("connection failed: %s" % last)


def literal_ip(host):
    """Return an ip_address if host is a literal IP (incl. legacy inet_aton forms like 0x7f.1), else None."""
    h = host.strip("[]").split("%")[0]
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        pass
    if re.fullmatch(r"[0-9a-fA-FxX.]+", h):
        try:
            return ipaddress.ip_address(socket.inet_ntoa(socket.inet_aton(h)))
        except (OSError, ValueError):
            pass
    return None


def proxy_for(scheme, host):
    """Proxy URL from env (HTTPS_PROXY/https_proxy/HTTP_PROXY/http_proxy), or None. Honors NO_PROXY."""
    proxies = urllib.request.getproxies()
    p = proxies.get(scheme)
    if not p:
        return None
    try:
        if urllib.request.proxy_bypass(host):
            return None
    except Exception:
        pass
    return p


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _read_capped(resp, deadline, sock=None):
    """Read the whole body per its framing; a short body is an error, never silently accepted.
    Errors carry diagnostics (framing, encoding, bytes, elapsed) so a truncation can be pinned down."""
    try:
        expected = int(resp.getheader("Content-Length")) if resp.getheader("Content-Length") else None
    except (TypeError, ValueError):
        expected = None
    t0 = time.monotonic()
    if getattr(resp, "chunked", False):
        framing = "chunked"
    elif expected is not None:
        framing = "content-length=%d" % expected
    else:
        framing = "close-delimited"
    enc = resp.getheader("Content-Encoding") or "none"

    def diag(n, why):
        return "%s (framing=%s, content-encoding=%s, got %d bytes in %.1fs)" % (
            why, framing, enc, n, time.monotonic() - t0)

    chunks, total = [], 0
    while True:
        _remaining(deadline)
        if sock is not None:
            sock.settimeout(_remaining(deadline))
        try:
            c = resp.read(65536)
        except http.client.IncompleteRead as e:
            raise Truncated("response truncated: " + diag(total + len(e.partial), "connection ended early"))
        except socket.timeout:
            raise FetchError("read timed out: " + diag(total, "no data before timeout"))
        except ssl.SSLError as e:
            raise Truncated("response truncated: " + diag(total, "TLS error mid-body: %s" % e))
        except (OSError, http.client.HTTPException) as e:
            raise FetchError("read failed: " + diag(total, "%s: %s" % (type(e).__name__, e)))
        if not c:
            break
        chunks.append(c)
        total += len(c)
        if total > MAX_BYTES:
            raise FetchError("response larger than %d bytes" % MAX_BYTES)
    if expected is not None and total != expected:
        raise Truncated("response truncated: " + diag(total, "short body, expected %d" % expected))
    return b"".join(chunks)


def _decode_content(body, enc):
    enc = (enc or "").lower()
    try:
        if enc == "gzip":
            body = gzip.decompress(body)
        elif enc == "deflate":
            try:
                body = zlib.decompress(body)
            except zlib.error:
                body = zlib.decompress(body, -15)
    except (OSError, zlib.error, EOFError) as e:
        raise FetchError("content decoding failed: %s" % e)
    return body


def fetch_via_proxy(url, proxy, deadline):
    """One hop through the proxy. Returns ('redirect', location) or ('ok', status, body, ctype)."""
    handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    opener = urllib.request.build_opener(handler, _NoRedirect)
    req = urllib.request.Request(url, method="GET", headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        "Accept-Encoding": "identity"})
    try:
        resp = opener.open(req, timeout=_remaining(deadline))
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            loc = e.headers.get("Location")
            if not loc:
                raise FetchError("redirect without Location (HTTP %d)" % e.code)
            return ("redirect", loc)
        raise FetchError("HTTP %d from %s" % (e.code, url))
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise FetchError("request via proxy failed: %s" % getattr(e, "reason", e))
    try:
        body = _read_capped(resp, deadline)
        body = _decode_content(body, resp.headers.get("Content-Encoding"))
        return ("ok", resp.status, body, resp.headers.get("Content-Type") or "")
    finally:
        resp.close()


# ---------------------------------------------------------------- requests/urllib3 transport (primary)
try:
    import requests as _requests
    import urllib3 as _urllib3
    import urllib3.util.connection as _u3conn
except ImportError:  # fall back to the stdlib transports below
    _requests = _urllib3 = _u3conn = None

_pin = threading.local()
_pin_installed = False


def _install_pin():
    """Make urllib3 connect to the already-vetted IPs for hosts in _pin.map (no second DNS lookup).
    TLS/SNI still use the hostname; only the TCP connect target changes."""
    global _pin_installed
    if _pin_installed:
        return
    orig = _u3conn.create_connection

    def pinned(address, *a, **k):
        pins = getattr(_pin, "map", None)
        host, port = address[0], address[1]
        if pins and host.lower() in pins:
            last = None
            for _fam, ip in pins[host.lower()]:
                try:
                    return orig((ip.split("%")[0], port), *a, **k)
                except OSError as e:
                    last = e
            raise last
        return orig(address, *a, **k)

    _u3conn.create_connection = pinned
    _pin_installed = True


def use_requests():
    return _requests is not None and os.environ.get("VERIREAD_TRANSPORT", "").lower() != "urllib"


class _RawBody(object):
    """Adapts a urllib3 response to what _read_capped expects. Reads via raw.stream(), which uses
    urllib3's own chunked parser (the transport that completes where http.client's was cut)."""

    def __init__(self, raw):
        self.raw = raw
        self.chunked = bool(getattr(raw, "chunked", False))
        self._it = raw.stream(65536, decode_content=False)

    def getheader(self, name, default=None):
        return self.raw.headers.get(name, default)

    def read(self, n=None):
        try:
            return next(self._it, b"")
        except _urllib3.exceptions.ReadTimeoutError as e:
            raise socket.timeout(str(e))
        except _urllib3.exceptions.SSLError as e:
            raise ssl.SSLError(str(e))
        except _urllib3.exceptions.ProtocolError as e:
            raise http.client.IncompleteRead(b"")  # connection ended/garbled before framing completed
        except _urllib3.exceptions.HTTPError as e:
            raise OSError(str(e))


def _verify_arg():
    for k in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_FILE"):
        if os.environ.get(k):
            return os.environ[k]
    return True


def fetch_via_requests(url, proxy, host, infos, deadline):
    """One hop via requests/urllib3. Redirects disabled (caller re-checks every hop). Fresh Session,
    trust_env off: no cookies, no netrc/Authorization. Returns ('redirect', loc) or ('ok', status, body, ctype)."""
    _install_pin()
    sess = _requests.Session()
    sess.trust_env = False
    sess.headers.clear()
    sess.headers.update({"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    _pin.map = {host.lower(): infos} if infos else None
    resp = None
    try:
        try:
            resp = sess.get(url, allow_redirects=False, stream=True, timeout=_remaining(deadline),
                            proxies={"http": proxy, "https": proxy} if proxy else {},
                            verify=_verify_arg())
        except _requests.exceptions.RequestException as e:
            raise FetchError("request failed: %s" % e)
        finally:
            _pin.map = None
        status = resp.status_code
        if status in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location")
            if not loc:
                raise FetchError("redirect without Location (HTTP %d)" % status)
            return ("redirect", loc)
        if status >= 400:
            raise FetchError("HTTP %d from %s" % (status, url))
        rb = _RawBody(resp.raw)
        body = _read_capped(rb, deadline)
        body = _decode_content(body, resp.headers.get("Content-Encoding"))
        return ("ok", status, body, resp.headers.get("Content-Type") or "")
    finally:
        if resp is not None:
            resp.close()
        sess.close()


def fetch(url, deadline):
    """GET with manual redirects; full address check on every hop."""
    for hop in range(MAX_REDIRECTS + 1):
        p = urllib.parse.urlsplit(url)
        if p.scheme not in ("http", "https"):
            raise Refused("scheme %r not allowed (http/https only)" % p.scheme)
        host = p.hostname
        if not host:
            raise Refused("URL has no host")
        if p.username or p.password:
            raise Refused("credentials in URL not allowed")
        try:
            port = p.port or (443 if p.scheme == "https" else 80)
        except ValueError:
            raise Refused("invalid port")
        lit = literal_ip(host)
        if lit is not None and not _addr_ok(lit):
            raise Refused("literal address %s is loopback/private/link-local/multicast/reserved" % host)
        proxy = proxy_for(p.scheme, host)
        if use_requests():
            infos = None if proxy else resolve_checked(host, port, deadline)
            try:
                r = fetch_via_requests(url, proxy, host, infos, deadline)
            except Truncated as first:
                if not proxy:
                    raise
                # proxy path: one fresh-connection retry (idempotent GET); then report both honestly
                try:
                    r = fetch_via_requests(url, proxy, host, infos, deadline)
                except Truncated as second:
                    raise Truncated("%s; retry on a fresh connection also failed: %s" % (first, second))
            if r[0] == "redirect":
                if hop == MAX_REDIRECTS:
                    raise FetchError("too many redirects (> %d)" % MAX_REDIRECTS)
                url = urllib.parse.urljoin(url, r[1])
                continue
            return url, r[1], r[2], r[3]
        if proxy:
            # Proxy resolves hostnames remotely; local pre-resolution is skipped (literal IPs checked above).
            try:
                r = fetch_via_proxy(url, proxy, deadline)
            except Truncated as first:
                # one fresh-connection retry (idempotent GET); if it truncates again, say so honestly
                try:
                    r = fetch_via_proxy(url, proxy, deadline)
                except Truncated as second:
                    raise Truncated("%s; retry on a fresh connection also failed: %s" % (first, second))
            if r[0] == "redirect":
                if hop == MAX_REDIRECTS:
                    raise FetchError("too many redirects (> %d)" % MAX_REDIRECTS)
                url = urllib.parse.urljoin(url, r[1])
                continue
            return url, r[1], r[2], r[3]
        infos = resolve_checked(host, port, deadline)
        sock = _connect_pinned(p.scheme, host, port, infos, deadline)
        try:
            path = p.path or "/"
            if p.query:
                path += "?" + p.query
            hosthdr = host if ":" not in host else "[%s]" % host
            if p.port:
                hosthdr += ":%d" % p.port
            req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: %s\r\n"
                   "Accept: text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5\r\n"
                   "Accept-Encoding: identity\r\nConnection: close\r\n\r\n"
                   % (path, hosthdr, USER_AGENT))
            sock.settimeout(_remaining(deadline))
            sock.sendall(req.encode("ascii", "ignore"))
            resp = http.client.HTTPResponse(sock, method="GET")
            resp.begin()
            status = resp.status
            if status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc:
                    raise FetchError("redirect without Location (HTTP %d)" % status)
                if hop == MAX_REDIRECTS:
                    raise FetchError("too many redirects (> %d)" % MAX_REDIRECTS)
                url = urllib.parse.urljoin(url, loc)
                continue
            if status >= 400:
                raise FetchError("HTTP %d from %s" % (status, url))
            body = _read_capped(resp, deadline, sock)
            body = _decode_content(body, resp.getheader("Content-Encoding"))
            return url, status, body, resp.getheader("Content-Type") or ""
        except (OSError, http.client.HTTPException) as e:
            raise FetchError("request failed: %s" % e)
        finally:
            sock.close()
    raise FetchError("too many redirects")


def decode_body(body, ctype):
    m = re.search(r"charset=([\w\-]+)", ctype, re.I)
    cands = [m.group(1)] if m else []
    if not m:
        m2 = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", body[:4096], re.I)
        if m2:
            cands.append(m2.group(1).decode("ascii", "ignore"))
    cands.append("utf-8")
    for c in cands:
        try:
            return body.decode(c)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", "replace")


# ---------------------------------------------------------------- extraction
class _Fallback(html.parser.HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "header", "noscript", "template", "svg", "aside", "form"}
    BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "th",
             "table", "section", "article", "main", "blockquote", "pre", "dd", "dt", "dl", "figcaption"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.depth = max(0, self.depth - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.depth == 0:
            self.parts.append(data)


def extract_text(page_html, url):
    text = None
    try:
        import trafilatura
        text = trafilatura.extract(page_html, url=url, include_comments=False, include_tables=True,
                                   favor_recall=True)
    except ImportError:
        try:
            from readability import Document
            summ = Document(page_html).summary()
            p = _Fallback()
            p.feed(summ)
            text = "".join(p.parts)
        except ImportError:
            pass
    except Exception:
        text = None
    if not text or len(normalize(text)) < MIN_CHARS:
        try:
            p = _Fallback()
            p.feed(page_html)
            p.close()
            fb = "".join(p.parts)
            if not text or len(normalize(fb)) > len(normalize(text)):
                text = fb
        except Exception:
            pass
    return normalize(text or "")


def normalize(s):
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- main
def est_tokens(n):
    return int(round(n / 4))


# ---------------------------------------------------------------- PDF
def is_pdf(url, ctype, body):
    path = urllib.parse.urlsplit(url).path.lower()
    return "application/pdf" in ctype.lower() or path.endswith(".pdf")


def extract_pdf(body):
    """Chain: pypdf if importable, else pdftotext on PATH (plain, no -layout), else error."""
    try:
        import pypdf
    except ImportError:
        pypdf = None
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(io.BytesIO(body))
            return normalize(" ".join((pg.extract_text() or "") for pg in reader.pages))
        except Exception as e:
            raise FetchError("pypdf extraction failed: %s" % e)
    exe = shutil.which("pdftotext")
    if exe:
        fd, path = tempfile.mkstemp(suffix=".pdf")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(body)
            r = subprocess.run([exe, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=15)
            if r.returncode != 0:
                raise FetchError("pdftotext failed (exit %d): %s" % (
                    r.returncode, r.stderr.decode("utf-8", "replace").strip()[:200]))
            return normalize(r.stdout.decode("utf-8", "replace"))
        except subprocess.TimeoutExpired:
            raise FetchError("pdftotext timed out")
        except OSError as e:
            raise FetchError("pdftotext could not run: %s" % e)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    raise FetchError("no PDF extractor available (need pypdf or pdftotext on PATH)")


def run(url, marker, window, ignore_case, absent=None):
    deadline = time.monotonic() + TOTAL_TIMEOUT
    final_url, status, body, ctype = fetch(url, deadline)
    fetched_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if is_pdf(final_url, ctype, body):
        kind = "pdf"
        text = extract_pdf(body)
        if len(text) < 1:  # PDF floor: at least 1 non-whitespace char (text is already stripped)
            raise FetchError("PDF extraction failure: 0 chars of text; scanned image or dead text layer?")
    else:
        kind = "html"
        text = extract_text(decode_body(body, ctype), final_url)
        if len(text) < MIN_CHARS:
            raise FetchError("extraction yielded %d chars (< %d)" % (len(text), MIN_CHARS))
    # marker is whitespace-normalized the same way as the text, else multi-space markers never match
    nm = normalize(marker)
    if not nm:
        raise FetchError("empty marker")
    def find(m):
        hay, needle = (text.lower(), m.lower()) if ignore_case else (text, m)
        return hay.find(needle)

    def around(off, m):
        return text[max(0, off - window):min(len(text), off + len(m) + window)]

    off = find(nm)
    na = normalize(absent) if absent is not None else None
    aoff = find(na) if na is not None else None  # evaluated only here, i.e. after a successful read
    if off < 0:
        out = {"found": False, "url": final_url, "full_text_chars": len(text)}
        if na is not None:
            out.update({"fail_reason": "marker_absent", "absent_marker": absent, "absent_found": aoff >= 0})
        return 2, out
    excerpt = around(off, nm)
    out = {
        "url": final_url,
        "marker": marker,
        "found": True,
        "content_type": kind,
        "excerpt": excerpt,
        "marker_offset": off,
        "full_text_chars": len(text),
        "full_text_est_tokens": est_tokens(len(text)),
        "excerpt_est_tokens": est_tokens(len(excerpt)),
        "http_status": status,
        "fetched_at": fetched_at,
    }
    if na is None:
        return 0, out
    out["absent_marker"] = absent
    out["absent_found"] = aoff >= 0
    if aoff >= 0:
        out["fail_reason"] = "absent_marker_present"
        out["absent_offset"] = aoff
        out["absent_excerpt"] = around(aoff, na)
        return 2, out
    return 0, out


# ---------------------------------------------------------------- reference freshness (v4)
def _blank_ref(confirmed=None, window_days=None):
    return {"confirmed": confirmed or "", "window_days": window_days,
            "age_days": None, "stale": False, "reason": ""}


def _parse_ref_time(s):
    """Parse an ISO date (YYYY-MM-DD) or datetime into an aware UTC datetime."""
    s = s.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return datetime.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise FetchError("unparseable --ref-confirmed value: %r (want YYYY-MM-DD or ISO 8601)" % s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def eval_reference(ref_confirmed, ref_window_days):
    """Judge the reference (the marker/claim being scored) BEFORE any read happens.

    The reference is the yardstick the caller brought; it can itself be stale.
    Returns a dict: confirmed (str, as given), window_days (float|None),
    age_days (float|None), stale (bool), reason (str). With neither input the
    reference carries no freshness discipline and is never stale (v1-v3 behavior).
    A window with no confirmation, or an age beyond the window, is REFERENCE STALE.
    """
    info = _blank_ref(ref_confirmed, ref_window_days)
    if ref_window_days is not None and ref_window_days < 0:
        raise FetchError("--ref-window-days must be >= 0")
    if ref_confirmed is None and ref_window_days is None:
        return info
    now = datetime.datetime.now(datetime.timezone.utc)
    if ref_confirmed is not None:
        ct = _parse_ref_time(ref_confirmed)
        if ct > now:
            raise FetchError("--ref-confirmed is in the future: %s" % ref_confirmed)
        info["age_days"] = (now - ct).total_seconds() / 86400.0
    if ref_window_days is not None:
        if ref_confirmed is None:
            info["stale"] = True
            info["reason"] = ("reference never confirmed; nothing inside its %g-day review window"
                              % ref_window_days)
        elif info["age_days"] > ref_window_days:
            info["stale"] = True
            info["reason"] = ("reference age %.1f days exceeds its %g-day review window"
                              % (info["age_days"], ref_window_days))
    return info


def check(url, marker, window, ignore_case, absent=None, ref_confirmed=None, ref_window_days=None):
    """Returns (exit_code, output_dict_or_None, error_text, ref_info)."""
    ref = _blank_ref(ref_confirmed, ref_window_days)
    try:
        if window < 0:
            raise FetchError("--window must be >= 0")
        if absent is not None and not normalize(absent):
            raise FetchError("empty absent marker")
        ref = eval_reference(ref_confirmed, ref_window_days)
        if ref["stale"]:
            # REFERENCE STALE: the check is NOT run. No fetch happens, so this
            # state can never be mistaken for a pass, a fail, or a read error.
            out = {
                "url": url,
                "marker": marker,
                "checked": False,
                "verdict": "REFERENCE STALE",
                "reason": ref["reason"],
                "ref_confirmed": ref["confirmed"] or None,
                "ref_window_days": ref["window_days"],
                "ref_age_days": (round(ref["age_days"], 1) if ref["age_days"] is not None else None),
            }
            return 5, out, "", ref
        code, out = run(url, marker, window, ignore_case, absent)
        if out is not None and (ref_confirmed is not None or ref_window_days is not None):
            out["ref_confirmed"] = ref["confirmed"] or None
            out["ref_window_days"] = ref["window_days"]
            out["ref_age_days"] = (round(ref["age_days"], 1) if ref["age_days"] is not None else None)
        return code, out, "", ref
    except Refused as e:
        return 3, None, "refused: %s" % e, ref
    except FetchError as e:
        return 4, None, "error: %s" % e, ref
    except Exception as e:  # never let an unexpected failure look like success
        return 4, None, "error: unexpected %s: %s" % (type(e).__name__, e), ref


# ---------------------------------------------------------------- logging
LOG_COLUMNS = ["timestamp", "label", "url", "marker", "exit_code",
               "full_text_est_tokens", "excerpt_est_tokens", "absent_marker",
               "ref_confirmed", "ref_window_days", "ref_age_days"]
OLD_LOG_HEADERS = {
    ",".join(LOG_COLUMNS[:7]),  # v2 header (before absent_marker)
    ",".join(LOG_COLUMNS[:8]),  # v3 header (before the v4 reference columns)
}


def log_path():
    return os.environ.get("VERIREAD_LOG") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                           "trial-log.csv")


def log_row(label, url, marker, code, out, absent=None, ref=None):
    """Append one CSV line. Failures go to stderr only; never affect exit code or stdout."""
    try:
        ft = out.get("full_text_est_tokens", "") if out else ""
        et = out.get("excerpt_est_tokens", "") if out else ""
        ref = ref or {}
        rc = ref.get("confirmed", "") or ""
        rw = ref.get("window_days")
        rw = ("%g" % rw) if rw is not None else ""
        ra = ref.get("age_days")
        ra = ("%.1f" % ra) if ra is not None else ""
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        path = log_path()
        new = not os.path.exists(path) or os.path.getsize(path) == 0
        if not new:  # upgrade a pre-v4 header in place; old rows simply lack the new final columns
            with open(path, newline="", encoding="utf-8") as f:
                lines = f.read().split("\n", 1)
            if lines[0].rstrip("\r") in OLD_LOG_HEADERS:
                rest = lines[1] if len(lines) > 1 else ""
                with open(path, "w", newline="", encoding="utf-8") as f:
                    f.write(",".join(LOG_COLUMNS) + "\r\n" + rest)
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(LOG_COLUMNS)
            w.writerow([ts, label, url, marker, code, ft, et, absent if absent is not None else "",
                        rc, rw, ra])
    except Exception as e:
        print("warning: trial-log write failed: %s" % e, file=sys.stderr)


# ---------------------------------------------------------------- claims
def run_claims(path, window, ignore_case, label):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [r for r in csv.reader(f) if r and any(c.strip() for c in r)]
    except OSError as e:
        print("error: cannot read claims file: %s" % e, file=sys.stderr)
        return 4
    if rows and rows[0][0].strip().lower() == "url":
        rows = rows[1:]
    p = f = e = s = 0
    for r in rows:
        url = r[0].strip()
        marker = r[1] if len(r) > 1 else ""
        note = r[2].strip() if len(r) > 2 else ""
        absent = r[3] if len(r) > 3 and r[3].strip() else None
        ref_confirmed = r[4].strip() if len(r) > 4 and r[4].strip() else None
        ref_window = None
        bad_window = False
        if len(r) > 5 and r[5].strip():
            try:
                ref_window = float(r[5].strip())
            except ValueError:
                bad_window = True
        if len(r) < 2 or not marker.strip():
            code, out, err, ref = 4, None, "error: claim row needs url and marker", _blank_ref()
        elif bad_window:
            code, out, err, ref = (4, None, "error: bad ref_window_days value: %r" % r[5].strip(),
                                   _blank_ref())
        else:
            code, out, err, ref = check(url, marker, window, ignore_case, absent,
                                        ref_confirmed, ref_window)
        log_row(label, url, marker, code, out, absent, ref)
        if code == 0:
            verdict = "PASS"
            p += 1
        elif code == 2:
            verdict = "FAIL"
            f += 1
        elif code == 5:  # REFERENCE STALE: check not run, never a PASS or a FAIL
            verdict = "STALE"
            s += 1
        else:  # 3 or 4: could not read it, never reported as FAIL
            verdict = "ERROR"
            e += 1
        extra = note
        if verdict == "ERROR":
            extra += " [%s]" % err
        elif verdict == "FAIL":
            extra += " " + ((out or {}).get("fail_reason") or "marker_absent")
        elif verdict == "STALE":
            extra += " " + ((out or {}).get("reason") or "reference stale")
        print("%-5s  %s  %s  %s" % (verdict, url, marker, extra.strip()))
    n = p + f + e + s
    summary = "CLAIMS: %d pass, %d fail, %d error" % (p, f, e)
    if s:
        summary += ", %d stale" % s
    print(summary + " of %d" % n)
    return 4 if e else (5 if s else (2 if f else 0))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Verified excerpt reader")
    ap.add_argument("url", nargs="?")
    ap.add_argument("marker", nargs="?")
    ap.add_argument("--window", type=int, default=400)
    ap.add_argument("--ignore-case", action="store_true")
    ap.add_argument("--label", default=None)
    ap.add_argument("--claims", metavar="CLAIMS_CSV")
    ap.add_argument("--absent", default=None, metavar="MARKER",
                    help="second marker that must NOT be on the page")
    ap.add_argument("--ref-confirmed", default=None, metavar="ISO_DATE",
                    help="when the reference (the marker/claim) was last confirmed against reality")
    ap.add_argument("--ref-window-days", type=float, default=None, metavar="N",
                    help="reference review window in days; a reference older than this is "
                         "REFERENCE STALE (exit 5, check not run)")
    a = ap.parse_args(argv)
    label = a.label or os.environ.get("VERIREAD_LABEL") or "manual"
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if a.claims:
        if a.url or a.marker or a.absent is not None or a.ref_confirmed is not None \
                or a.ref_window_days is not None:
            ap.error("--claims cannot be combined with <url> <marker>, --absent or --ref-* "
                     "(use the claims-file columns)")
        return run_claims(a.claims, a.window, a.ignore_case, label)
    if a.url is None or a.marker is None:
        ap.error("url and marker are required (or use --claims)")
    code, out, err, ref = check(a.url, a.marker, a.window, a.ignore_case, a.absent,
                                a.ref_confirmed, a.ref_window_days)
    log_row(label, a.url, a.marker, code, out, a.absent, ref)
    if err:
        print(err, file=sys.stderr)
        return code
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
