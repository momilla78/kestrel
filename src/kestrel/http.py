"""Polite, read-only HTTP: generic user agent, robots.txt, spacing.

Few, spaced requests; robots.txt respected; a generic user agent
that never names the person searching. GET, plus POST only for job searches that
take their query as a JSON body (Workday): a search, never a form or an application.
"""
import json
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from xml.parsers import expat

USER_AGENT = "kestrel/0.1 (read-only job board reader)"
TIMEOUT_S = 20
MIN_INTERVAL_S = 2.0  # between two requests to the same host
MAX_BYTES = 20_000_000  # far above any job feed: a larger answer is refused, not read into memory

PRODUCT_TOKEN = "kestrel"  # the user-agent name matched against robots.txt groups


class Robots:
    """robots.txt as RFC 9309 reads it: the group naming our product token, else "*";
    the longest matching rule wins and Allow wins a tie (urllib's parser takes the first
    match instead, so "Disallow: /" before "Allow: /api" would wrongly block /api)."""

    def __init__(self, text: str):
        groups: dict[str, list[tuple[bool, str]]] = {}
        agents: list[str] = []
        in_rules = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            field, value = (x.strip() for x in line.split(":", 1))
            field = field.lower()
            if field == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
            elif field in ("allow", "disallow") and agents:
                in_rules = True
                if value:  # an empty Disallow allows everything: no rule
                    for a in agents:
                        groups.setdefault(a, []).append((field == "allow", value))
        self.rules = groups.get(PRODUCT_TOKEN, groups.get("*", []))

    @staticmethod
    def _matches(pattern: str, path: str) -> bool:
        """Piece by piece, leftmost first: linear, where a regex with many ".*" can take minutes."""
        to_end = pattern.endswith("$")
        first, *rest = pattern.removesuffix("$").split("*")
        if not path.startswith(first):
            return False
        at = len(first)
        for i, piece in enumerate(rest):
            if to_end and i == len(rest) - 1:
                return path.endswith(piece) and len(path) - len(piece) >= at
            at = path.find(piece, at)
            if at < 0:
                return False
            at += len(piece)
        return not to_end or at == len(path)

    def can_fetch(self, url: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if path == "/robots.txt":
            return True
        best_len, allow = -1, True
        for is_allow, pattern in self.rules:
            if self._matches(pattern, path) and (len(pattern) > best_len or (len(pattern) == best_len and is_allow)):
                best_len, allow = len(pattern), is_allow
        return allow


_robots: dict[str, Robots | None] = {}
_last_hit: dict[str, float] = {}
_host_locks: dict[str, threading.Lock] = {}
_host_locks_guard = threading.Lock()


def _host_lock(host_url: str) -> threading.Lock:
    """One lock per host: sources read in parallel (fetch.py) still reach a host one request
    at a time, spaced by min_interval, and fill its robots.txt cache once."""
    with _host_locks_guard:
        return _host_locks.setdefault(host_url, threading.Lock())


class FetchError(Exception):
    pass


def _refuse_doctype(*_) -> None:
    raise FetchError("XML with a DOCTYPE refused")


def parse_xml(company: str, data: bytes) -> ET.Element:
    """An XML feed from a job board. A DOCTYPE is refused before anything it declares is read: job
    feeds have none, and it is what entity-expansion bombs need."""
    check = expat.ParserCreate()
    check.StartDoctypeDeclHandler = _refuse_doctype
    try:
        check.Parse(data, True)
        return ET.fromstring(data)
    except (expat.ExpatError, ET.ParseError) as e:
        raise FetchError(f"{company}: feed is not valid XML ({e})") from e
    except FetchError as e:
        raise FetchError(f"{company}: {e}") from None


def _host_url(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class _SameRulesRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is a new request and obeys the same rules as the first one: https only,
    the robots.txt of the host it lands on, and that host's spacing. urllib's default handler
    would follow it anywhere, including to plain http or to a path robots.txt forbids."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise FetchError(f"redirect to non-https URL refused: {newurl}")
        host_url = _host_url(newurl)
        # A robots.txt that moves is followed (RFC 9309 §2.3.1.2) without asking robots.txt
        # about itself, which would loop.
        if urlsplit(req.full_url).path != "/robots.txt":
            robots = _robots_for(host_url)
            if robots is not None and not robots.can_fetch(newurl):
                raise FetchError(f"redirect disallowed by robots.txt: {newurl}")
        if host_url != _host_url(req.full_url):
            # Best effort: the new host's lock is not taken, so that two hosts redirecting
            # to each other cannot deadlock; the spacing still holds for this thread.
            wait = _last_hit.get(host_url, 0) + MIN_INTERVAL_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_hit[host_url] = time.monotonic()
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SameRulesRedirects)


def _read_capped(resp) -> bytes:
    payload = resp.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise FetchError(f"{resp.geturl()}: answer over {MAX_BYTES:,} bytes, refused")
    return payload


def _get(url: str, accept: str = "*/*", body: bytes | None = None) -> tuple[int, bytes]:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    try:
        with _opener.open(req, timeout=TIMEOUT_S) as resp:
            return resp.status, _read_capped(resp)
    except urllib.error.HTTPError as e:
        return e.code, b""


def _robots_for(host_url: str) -> Robots | None:
    """None means no usable robots.txt, which RFC 9309 §2.3.1.3 treats as
    'everything allowed' for any 4xx answer."""
    if host_url in _robots:
        return _robots[host_url]
    try:
        status, body = _get(host_url + "/robots.txt")
    except (urllib.error.URLError, TimeoutError) as e:
        # Unreachable robots.txt: RFC 9309 says assume complete disallow.
        raise FetchError(f"robots.txt unreachable for {host_url}: {e}") from e
    _last_hit[host_url] = time.monotonic()  # robots.txt is a request too: space the next one from it
    if 400 <= status < 500:
        parser = None
    elif status >= 500:
        raise FetchError(f"robots.txt answered {status} for {host_url}: not crawling")
    else:
        parser = Robots(body.decode("utf-8", "replace"))
    _robots[host_url] = parser
    return parser


def get_json(url: str, min_interval: float = MIN_INTERVAL_S):
    try:
        return json.loads(get_bytes(url, "application/json", min_interval=min_interval))
    except json.JSONDecodeError as e:
        raise FetchError(f"{url}: not JSON") from e


def post_json(url: str, query: dict, min_interval: float = MIN_INTERVAL_S):
    """A job search whose query is a JSON body. Same rules as a GET."""
    try:
        return json.loads(get_bytes(url, "application/json", json.dumps(query).encode(), min_interval))
    except json.JSONDecodeError as e:
        raise FetchError(f"{url}: not JSON") from e


def get_bytes(url: str, accept: str = "*/*", body: bytes | None = None,
              min_interval: float = MIN_INTERVAL_S) -> bytes:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise FetchError(f"refusing non-https URL: {url}")
    host_url = f"{parts.scheme}://{parts.netloc}"
    with _host_lock(host_url):
        robots = _robots_for(host_url)
        if robots is not None and not robots.can_fetch(url):
            raise FetchError(f"disallowed by robots.txt: {url}")

        wait = _last_hit.get(host_url, 0) + min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            status, payload = _get(url, accept, body)
        except (urllib.error.URLError, TimeoutError) as e:
            raise FetchError(f"{url}: {e}") from e
        finally:
            _last_hit[host_url] = time.monotonic()
    if status != 200:
        raise FetchError(f"{url}: HTTP {status}")
    return payload


def allowed(url: str) -> bool:
    """https and allowed by the host's robots.txt (raises FetchError when robots.txt says stop)."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        return False
    host_url = f"{parts.scheme}://{parts.netloc}"
    with _host_lock(host_url):
        robots = _robots_for(host_url)
    return robots is None or robots.can_fetch(url)
