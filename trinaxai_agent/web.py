"""Network helpers for the agent's web tools: a guarded page reader and result formatting.

``web_fetch`` reads one public web page. Every URL it touches, including each redirect
target, is resolved first and refused when any address it resolves to is loopback,
private, link-local, multicast, reserved or unspecified (SSRF guard). The connection
then goes to one of those already-checked addresses, so a second DNS answer cannot move
the request to an internal host (DNS rebinding). Downloads are bounded in time, size
and number of redirects.

``web_search`` has no provider of its own: callers inject one (the backend passes its
search provider chain; the CLI passes a client-backed function). This module only
formats what the provider returns.

Nothing here imports the backend (``app.*``) so the agent package stays usable on its own.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from html.parser import HTMLParser
from typing import Any, Callable, Iterator
from urllib.parse import quote, unquote_plus, urljoin, urlsplit, urlunsplit

WEB_SEARCH = "web_search"
WEB_FETCH = "web_fetch"
WEB_TOOL_NAMES = frozenset({WEB_SEARCH, WEB_FETCH})

FETCH_TIMEOUT_SECONDS = 15.0
FETCH_MAX_BYTES = 2_000_000
FETCH_MAX_REDIRECTS = 5
FETCH_DEFAULT_CHARS = 20_000
FETCH_MAX_CHARS = 100_000
SEARCH_DEFAULT_RESULTS = 5
SEARCH_MAX_RESULTS = 10
# A search query is shown to the approver in full, so it must stay short enough to read at a glance.
SEARCH_MAX_QUERY_CHARS = 400
_READ_CHUNK_BYTES = 8 * 1024
_SNIPPET_CHARS = 600
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_TEXT_TYPES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "text/plain",
        "text/markdown",
        "text/csv",
        "text/xml",
        "application/xml",
        "application/json",
        "application/ld+json",
        "application/rss+xml",
        "application/atom+xml",
    }
)
_HEADERS = {
    "User-Agent": "TrinaxAI-Agent/1.0 (+https://www.trinaxai.app/)",
    "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5",
    "Accept-Encoding": "identity",
    "Connection": "close",
}

# A search provider takes ``(query, max_results)`` and returns a list of
# ``{"title", "url", "snippet"}`` dicts, or ``(results, provider_name)``.
SearchProvider = Callable[[str, int], Any]

_default_search_provider: SearchProvider | None = None


def set_default_search_provider(provider: SearchProvider | None) -> None:
    """Register the provider ``web_search`` uses when none was injected (the CLI sets one per process)."""
    global _default_search_provider
    _default_search_provider = provider


def default_search_provider() -> SearchProvider | None:
    return _default_search_provider


_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "key",
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "pwd",
        "sig",
        "signature",
        "auth",
        "authorization",
        "access_token",
        "id_token",
        "refresh_token",
        "session",
        "sessionid",
    }
)
_SENSITIVE_KEY_SUFFIXES = ("_token", "_secret", "_key", "_password", "_signature")
_REDACTED = "***"


def _is_sensitive_key(raw_key: str) -> bool:
    key = unquote_plus(raw_key).strip().casefold().replace("-", "_")
    return key in _SENSITIVE_QUERY_KEYS or key.endswith(_SENSITIVE_KEY_SUFFIXES)


def _redact_parameters(text: str) -> str:
    parts = []
    for part in text.split("&"):
        name, separator, _value = part.partition("=")
        parts.append(f"{name}={_REDACTED}" if separator and _is_sensitive_key(name) else part)
    return "&".join(parts)


def redact_url(url: str) -> str:
    """``url`` with credentials and the values of secret-looking query parameters masked.

    Used wherever a URL is shown (results, approvals, logs): the request itself keeps the real value.
    """
    text = str(url or "")
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    if not parts.scheme and not parts.netloc:
        return text
    netloc = parts.netloc
    if "@" in netloc:
        netloc = f"{_REDACTED}@{netloc.rsplit('@', 1)[1]}"
    fragment = _redact_parameters(parts.fragment) if "=" in parts.fragment else parts.fragment
    return urlunsplit((parts.scheme, netloc, parts.path, _redact_parameters(parts.query), fragment))


class WebFetchError(ValueError):
    """A short, safe explanation of why a page was not read."""


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 one carries (mapped, NAT64 or 6to4), so it is judged as that IPv4 address."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.sixtofour


def is_public_address(address: str) -> bool:
    """True only for globally routable unicast addresses (IPv4-mapped IPv6 is unwrapped)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            ip = embedded
    return bool(ip.is_global) and not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def parse_http_url(url: str) -> tuple[str, str, int, str]:
    """Validate the shape of ``url`` (no DNS) and return ``(scheme, hostname, port, request_target)``.

    Raises :class:`WebFetchError` for anything that is not a plain http(s) URL on a non-local host name.
    """
    try:
        parsed = urlsplit(str(url or "").strip())
        port = parsed.port
    except ValueError as exc:
        raise WebFetchError("invalid URL") from exc
    scheme = parsed.scheme.casefold()
    if scheme not in {"http", "https"}:
        raise WebFetchError("only http:// and https:// URLs can be fetched")
    if not parsed.hostname:
        raise WebFetchError("the URL has no host name")
    if parsed.username is not None or parsed.password is not None:
        raise WebFetchError("URLs with credentials are not allowed")
    try:
        hostname = parsed.hostname.rstrip(".").encode("idna").decode("ascii").casefold()
    except (UnicodeError, ValueError) as exc:
        raise WebFetchError("invalid host name") from exc
    if not hostname or hostname == "localhost" or hostname.endswith(".localhost"):
        raise WebFetchError("local and private network addresses are blocked")
    port = port or (443 if scheme == "https" else 80)
    target = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    if parsed.query:
        target += "?" + quote(parsed.query, safe="=&;%:+,/?@!$'()*-._~")
    return scheme, hostname, port, target


def resolve_public_target(url: str) -> tuple[str, str, int, str, list[str]]:
    """Validate ``url`` and return ``(scheme, hostname, port, request_target, addresses)``.

    Raises :class:`WebFetchError` for anything that is not a public http(s) URL.
    """
    scheme, hostname, port, target = parse_http_url(url)
    try:
        rows = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebFetchError(f"could not resolve {hostname}") from exc
    addresses = list(dict.fromkeys(str(row[4][0]).split("%", 1)[0] for row in rows))
    # A mixed public/private answer is refused rather than filtered: that is the usual
    # DNS-rebinding trick.
    if not addresses or any(not is_public_address(address) for address in addresses):
        raise WebFetchError("local and private network addresses are blocked")
    return scheme, hostname, port, target, addresses


def _host_header(hostname: str, port: int, scheme: str) -> str:
    host = f"[{hostname}]" if ":" in hostname else hostname
    return host if port == (443 if scheme == "https" else 80) else f"{host}:{port}"


@contextlib.contextmanager
def _watchdog(conn: socket.socket, deadline: float) -> Iterator[threading.Event]:
    """Shut the connection down at ``deadline`` so a blocked read cannot outlast the overall budget."""
    expired = threading.Event()

    def abort() -> None:
        expired.set()
        with contextlib.suppress(OSError):
            conn.shutdown(socket.SHUT_RDWR)

    timer = threading.Timer(max(0.0, deadline - time.monotonic()), abort)
    timer.daemon = True
    timer.start()
    try:
        yield expired
    finally:
        timer.cancel()


def _open_pinned(
    scheme: str, hostname: str, port: int, target: str, addresses: list[str], deadline: float
) -> tuple[http.client.HTTPResponse, socket.socket]:
    """Connect to one of the validated ``addresses`` (never re-resolving) and send a GET."""
    last_error: BaseException | None = None
    for address in addresses:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WebFetchError("the page took too long to answer")
        raw: socket.socket | None = None
        try:
            raw = socket.create_connection((address, port), timeout=remaining)
            conn: socket.socket = raw
            if scheme == "https":
                context = ssl.create_default_context()
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                conn = context.wrap_socket(raw, server_hostname=hostname)
            conn.settimeout(max(0.1, deadline - time.monotonic()))
            headers = {**_HEADERS, "Host": _host_header(hostname, port, scheme)}
            request = [f"GET {target} HTTP/1.1", *(f"{key}: {value}" for key, value in headers.items())]
            conn.sendall(("\r\n".join(request) + "\r\n\r\n").encode("ascii"))
            response = http.client.HTTPResponse(conn)
            # The status line and headers are read by http.client with a fresh timeout per recv, so a
            # server that drips them one byte at a time is cut off by the watchdog at the deadline.
            with _watchdog(conn, deadline) as expired:
                try:
                    response.begin()
                except (OSError, http.client.HTTPException):
                    if expired.is_set():
                        raise WebFetchError("the page took too long to answer") from None
                    raise
            return response, conn
        except WebFetchError:
            if raw is not None:
                raw.close()
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            last_error = exc
            if raw is not None:
                raw.close()
    raise WebFetchError(f"could not connect to {hostname}") from last_error


def _read_limited(response: http.client.HTTPResponse, conn: socket.socket, deadline: float) -> bytes:
    declared = response.headers.get("Content-Length")
    if declared and declared.strip().isdigit() and int(declared) > FETCH_MAX_BYTES:
        raise WebFetchError(f"the page is larger than {FETCH_MAX_BYTES // 1_000_000} MB")
    body = bytearray()
    with _watchdog(conn, deadline) as expired:
        while len(body) <= FETCH_MAX_BYTES:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or expired.is_set():
                raise WebFetchError("the page took too long to download")
            # The budget left, not the full timeout, bounds every wait for the next bytes.
            conn.settimeout(max(0.1, remaining))
            try:
                chunk = response.read1(min(_READ_CHUNK_BYTES, FETCH_MAX_BYTES + 1 - len(body)))
            except OSError:
                if expired.is_set() or time.monotonic() >= deadline:
                    raise WebFetchError("the page took too long to download") from None
                raise
            if expired.is_set():  # the watchdog's shutdown looks like an end of stream
                raise WebFetchError("the page took too long to download")
            if not chunk:
                break
            body.extend(chunk)
    if len(body) > FETCH_MAX_BYTES:
        raise WebFetchError(f"the page is larger than {FETCH_MAX_BYTES // 1_000_000} MB")
    return bytes(body)


class _FallbackHTMLText(HTMLParser):
    """Used only when the shared indexer helper is not installed (CLI-only wheel)."""

    _SKIP = frozenset({"script", "style", "noscript", "svg", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self._SKIP:
            self._skip += 1
        elif tag in {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "pre"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.parts.append(data.strip())


def html_to_text(markup: str) -> str:
    """Readable text from HTML, reusing the indexer's extractor when it is available."""
    try:
        from trinaxai.indexing.documents import _html_to_text
    except ImportError:  # pragma: no cover - the CLI-only wheel ships without the indexer
        parser = _FallbackHTMLText()
        parser.feed(markup)
        parser.close()
        lines = (" ".join(line.split()) for line in " ".join(parser.parts).splitlines())
        return "\n".join(line for line in lines if line).strip()
    return _html_to_text(markup)


def fetch_url(url: str, *, max_chars: int = FETCH_DEFAULT_CHARS) -> dict[str, Any]:
    """GET one public page and return ``{"url", "content_type", "text", "truncated"}``."""
    limit = max(500, min(int(max_chars or FETCH_DEFAULT_CHARS), FETCH_MAX_CHARS))
    current = str(url or "").strip()
    deadline = time.monotonic() + FETCH_TIMEOUT_SECONDS
    seen: set[str] = set()
    for hop in range(FETCH_MAX_REDIRECTS + 1):
        if current in seen:
            raise WebFetchError("the page redirects in a loop")
        seen.add(current)
        scheme, hostname, port, target, addresses = resolve_public_target(current)
        response, conn = _open_pinned(scheme, hostname, port, target, addresses, deadline)
        try:
            if response.status in _REDIRECT_STATUSES:
                location = response.headers.get("Location")
                if not location:
                    raise WebFetchError(f"HTTP {response.status} without a Location header")
                if hop >= FETCH_MAX_REDIRECTS:
                    raise WebFetchError("too many redirects")
                following = urljoin(current, location)
                if scheme == "https" and urlsplit(following).scheme.casefold() != "https":
                    raise WebFetchError("a redirect from HTTPS to plain HTTP was blocked")
                current = following
                continue
            if not 200 <= response.status < 300:
                raise WebFetchError(f"the server answered HTTP {response.status}")
            content_type = (response.headers.get("Content-Type") or "text/plain").casefold()
            media_type = content_type.split(";", 1)[0].strip()
            if media_type not in _TEXT_TYPES and not media_type.startswith("text/"):
                raise WebFetchError(f"the page is not text ({media_type or 'unknown type'})")
            encoding = (response.headers.get("Content-Encoding") or "identity").casefold().strip()
            if encoding not in {"", "identity"}:
                raise WebFetchError("compressed responses are not supported")
            body = _read_limited(response, conn, deadline)
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            raise WebFetchError("the connection failed while reading the page") from exc
        finally:
            response.close()
            conn.close()
        match = re.search(r"charset\s*=\s*[\"']?([a-z0-9._-]+)", content_type)
        try:
            decoded = body.decode(match.group(1) if match else "utf-8", errors="replace")
        except LookupError:
            decoded = body.decode("utf-8", errors="replace")
        text = html_to_text(decoded) if media_type in {"text/html", "application/xhtml+xml"} else decoded.strip()
        return {
            "url": current,
            "content_type": media_type,
            "text": text[:limit],
            "truncated": len(text) > limit,
        }
    raise WebFetchError("too many redirects")  # pragma: no cover - the loop always returns or raises


def search_results(provider: SearchProvider, query: str, max_results: int) -> tuple[list[dict[str, str]], str]:
    """Call ``provider`` and normalize its answer to ``(results, provider_name)``."""
    raw = provider(query, max_results)
    name = ""
    if isinstance(raw, tuple) and len(raw) == 2:
        raw, name = raw
    results = [dict(item) for item in (raw or []) if isinstance(item, dict)]
    return results[:max_results], str(name or "")


def format_search_results(query: str, results: list[dict[str, str]], provider: str = "") -> str:
    """The model-facing text for a web search (same markers the backend always used)."""
    if not results:
        return (
            "[tool_status=success; source=external; content=none]\n"
            f"The external web search returned no results for: {query}\n"
            "No external evidence was retrieved. Continue with local/model knowledge and say so explicitly."
        )
    header = "[tool_status=success; source=external" + (f"; provider={provider}]" if provider else "]")
    lines = [header, f"Web results for: {query}"]
    for index, item in enumerate(results, start=1):
        title = str(item.get("title") or "").strip() or "(untitled)"
        link = redact_url(str(item.get("url") or "").strip())
        snippet = str(item.get("snippet") or "").strip().replace("\n", " ")
        if len(snippet) > _SNIPPET_CHARS:
            snippet = snippet[:_SNIPPET_CHARS] + "…"
        lines.append(f"[{index}] {title}\n{link}\n{snippet}")
    return "\n\n".join(lines)


def format_fetch_result(page: dict[str, Any]) -> str:
    note = "\n[content truncated; ask for a larger max_chars or a more specific page]" if page.get("truncated") else ""
    return (
        f"[tool_status=success; source=external; content_type={page.get('content_type', '')}]\n"
        f"Fetched: {redact_url(page.get('url', ''))}\n\n{page.get('text', '')}{note}"
    )
