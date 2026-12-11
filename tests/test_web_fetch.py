"""web_fetch / web_search helpers: SSRF guard, bounded downloads, no real internet."""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable

import pytest

from trinaxai_agent import web


def _addrinfo(*addresses: str) -> Callable[..., list[tuple[Any, ...]]]:
    def fake(host: str, port: int, *_args: Any, **_: Any) -> list[tuple[Any, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in addresses]

    return fake


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.3.4",
        "192.168.1.9",
        "169.254.169.254",
        "224.0.0.1",
        "0.0.0.0",
        "240.0.0.1",
        "100.64.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.1.2.3",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
        "not-an-address",
    ],
)
def test_non_public_addresses_are_refused(address: str) -> None:
    assert web.is_public_address(address) is False


@pytest.mark.parametrize("address", ["93.184.216.34", "8.8.8.8", "2606:4700:4700::1111", "64:ff9b::808:808"])
def test_public_addresses_are_allowed(address: str) -> None:
    assert web.is_public_address(address) is True


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("file:///etc/passwd", "only http"),
        ("ftp://example.com/x", "only http"),
        ("gopher://example.com", "only http"),
        ("javascript:alert(1)", "only http"),
        ("", "only http"),
        ("http://", "no host"),
        ("https://user:pw@example.com/", "credentials"),
        ("http://example.com:99999/", "invalid URL"),
        ("http://localhost/", "blocked"),
        ("http://app.localhost/", "blocked"),
        ("http://[::1]/", "blocked"),
        ("http://127.0.0.1:8000/v1/agent", "blocked"),
        ("http://10.0.0.1/", "blocked"),
        ("http://169.254.169.254/latest/meta-data/", "blocked"),
        ("http://192.168.0.1/", "blocked"),
        ("http://0x7f.1/", "blocked|could not resolve"),
        ("http://2130706433/", "blocked|could not resolve"),
        ("http://。/", "invalid host name"),
    ],
)
def test_ssrf_guard_rejects_urls_before_any_connection(monkeypatch, url: str, message: str) -> None:
    def no_connection(*_: Any, **__: Any) -> None:
        raise AssertionError("no connection may be attempted")

    monkeypatch.setattr(web.socket, "create_connection", no_connection)
    with pytest.raises(web.WebFetchError, match=message):
        web.resolve_public_target(url)


def test_hostname_resolving_to_a_private_address_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("10.1.1.1"))
    with pytest.raises(web.WebFetchError, match="blocked"):
        web.resolve_public_target("https://internal.example.com/")


def test_mixed_public_and_private_answers_are_refused(monkeypatch) -> None:
    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("93.184.216.34", "127.0.0.1"))
    with pytest.raises(web.WebFetchError, match="blocked"):
        web.resolve_public_target("https://rebind.example.com/")


def test_unresolvable_host_is_a_clean_error(monkeypatch) -> None:
    def fail(*_: Any, **__: Any) -> None:
        raise socket.gaierror("nope")

    monkeypatch.setattr(web.socket, "getaddrinfo", fail)
    with pytest.raises(web.WebFetchError, match="could not resolve"):
        web.resolve_public_target("https://nowhere.example/")


def test_public_target_is_normalised(monkeypatch) -> None:
    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("93.184.216.34", "93.184.216.34"))
    scheme, host, port, target, addresses = web.resolve_public_target("HTTPS://Example.COM./a b/ü?q=a b&x=1#frag")
    assert (scheme, host, port) == ("https", "example.com", 443)
    assert target == "/a%20b/%C3%BC?q=a%20b&x=1"
    assert addresses == ["93.184.216.34"]
    _, _, port, target, _ = web.resolve_public_target("http://example.com:8080")
    assert (port, target) == (8080, "/")


def test_host_header_brackets_ipv6_and_hides_default_ports() -> None:
    assert web._host_header("example.com", 443, "https") == "example.com"
    assert web._host_header("example.com", 8443, "https") == "example.com:8443"
    assert web._host_header("::1", 80, "http") == "[::1]"


# --------------------------------------------------------------------------- a real local HTTP server


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        status, headers, body = self.routes.get(self.path, (404, {}, b"missing"))
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if "Content-Length" not in headers:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        return


@pytest.fixture
def server(monkeypatch):
    """A loopback server the guard is told to treat as public (the only way to test real HTTP offline)."""
    _Handler.routes = {}
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(web, "is_public_address", lambda _address: True)
    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("127.0.0.1"))
    yield f"http://pages.example:{httpd.server_address[1]}", _Handler.routes
    httpd.shutdown()
    httpd.server_close()


def test_fetch_converts_html_to_readable_text(server) -> None:
    base, routes = server
    routes["/"] = (
        200,
        {"Content-Type": "text/html; charset=utf-8"},
        b"<html><head><style>p{}</style><script>evil()</script></head><body><h1>Hello</h1><p>World \xc3\xa9</p></body></html>",
    )
    page = web.fetch_url(base + "/")
    assert page["content_type"] == "text/html"
    assert "Hello" in page["text"] and "World é" in page["text"]
    assert "evil" not in page["text"] and page["truncated"] is False
    assert page["url"] == base + "/"
    assert web.format_fetch_result(page).startswith("[tool_status=success; source=external; content_type=text/html]")


def test_fetch_returns_plain_text_and_truncates(server) -> None:
    base, routes = server
    routes["/t"] = (200, {"Content-Type": "text/plain"}, b"x" * 2000)
    page = web.fetch_url(base + "/t", max_chars=600)
    assert len(page["text"]) == 600 and page["truncated"] is True
    assert "truncated" in web.format_fetch_result(page)
    # the cap itself is bounded and a nonsense limit falls back to the default
    assert len(web.fetch_url(base + "/t", max_chars=0)["text"]) == 2000
    assert len(web.fetch_url(base + "/t", max_chars=10**9)["text"]) == 2000


def test_fetch_follows_redirects_and_resolves_relative_locations(server) -> None:
    base, routes = server
    routes["/a"] = (302, {"Location": "/b"}, b"")
    routes["/b"] = (301, {"Location": base + "/c"}, b"")
    routes["/c"] = (200, {"Content-Type": "text/plain"}, b"done")
    page = web.fetch_url(base + "/a")
    assert page["text"] == "done" and page["url"] == base + "/c"


def test_redirect_to_a_private_host_is_blocked(monkeypatch, server) -> None:
    base, routes = server
    routes["/go"] = (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b"")
    # After the first hop the guard is real again: only the first host is trusted.
    calls: list[str] = []

    def public_only_for_pages(address: str) -> bool:
        calls.append(address)
        return address == "127.0.0.1"

    monkeypatch.setattr(web, "is_public_address", public_only_for_pages)

    def resolver(host: str, port: int, *_args: Any, **_: Any) -> list[tuple[Any, ...]]:
        address = "127.0.0.1" if host == "pages.example" else host
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(web.socket, "getaddrinfo", resolver)
    with pytest.raises(web.WebFetchError, match="blocked"):
        web.fetch_url(base + "/go")
    assert "169.254.169.254" in calls


def test_redirect_loops_and_chains_are_limited(server) -> None:
    base, routes = server
    routes["/loop"] = (302, {"Location": base + "/loop"}, b"")
    with pytest.raises(web.WebFetchError, match="loop"):
        web.fetch_url(base + "/loop")
    for index in range(web.FETCH_MAX_REDIRECTS + 2):
        routes[f"/h{index}"] = (302, {"Location": f"{base}/h{index + 1}"}, b"")
    with pytest.raises(web.WebFetchError, match="too many redirects"):
        web.fetch_url(base + "/h0")
    routes["/nolocation"] = (302, {}, b"")
    with pytest.raises(web.WebFetchError, match="without a Location"):
        web.fetch_url(base + "/nolocation")


def test_https_to_http_downgrade_is_blocked(monkeypatch) -> None:
    class Response:
        status = 302
        headers = {"Location": "http://example.com/plain"}

        def close(self) -> None:
            pass

    class Conn:
        def close(self) -> None:
            pass

    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("93.184.216.34"))
    monkeypatch.setattr(web, "_open_pinned", lambda *_a, **_k: (Response(), Conn()))
    with pytest.raises(web.WebFetchError, match="HTTPS to plain HTTP"):
        web.fetch_url("https://example.com/")


@pytest.mark.parametrize(
    ("status", "headers", "body", "message"),
    [
        (404, {"Content-Type": "text/html"}, b"nope", "HTTP 404"),
        (200, {"Content-Type": "image/png"}, b"\x89PNG", "not text"),
        (200, {"Content-Type": "application/octet-stream"}, b"..", "not text"),
        (200, {"Content-Type": "text/plain", "Content-Encoding": "gzip"}, b"..", "compressed"),
        (200, {"Content-Type": "text/plain", "Content-Length": str(web.FETCH_MAX_BYTES + 1)}, b"", "larger than"),
    ],
)
def test_fetch_rejects_unsuitable_responses(server, status, headers, body, message) -> None:
    base, routes = server
    routes["/r"] = (status, headers, body)
    with pytest.raises(web.WebFetchError, match=message):
        web.fetch_url(base + "/r")


def test_fetch_stops_reading_an_oversized_body(monkeypatch, server) -> None:
    base, routes = server
    monkeypatch.setattr(web, "FETCH_MAX_BYTES", 1000)
    routes["/big"] = (200, {"Content-Type": "text/plain", "Content-Length": "5000"}, b"y" * 5000)
    with pytest.raises(web.WebFetchError, match="larger than"):
        web.fetch_url(base + "/big")
    # a server that lies about Content-Length (chunk larger than the cap) is caught by the read loop
    routes["/lie"] = (200, {"Content-Type": "text/plain", "Content-Length": "10"}, b"z" * 10)
    monkeypatch.setattr(web, "FETCH_MAX_BYTES", 5)
    with pytest.raises(web.WebFetchError, match="larger than"):
        web.fetch_url(base + "/lie")


def test_fetch_honours_the_deadline(monkeypatch, server) -> None:
    base, routes = server
    routes["/slow"] = (200, {"Content-Type": "text/plain"}, b"ok")
    monkeypatch.setattr(web, "FETCH_TIMEOUT_SECONDS", -1.0)
    with pytest.raises(web.WebFetchError, match="too long"):
        web.fetch_url(base + "/slow")


def test_read_loop_reports_a_deadline_that_passes_mid_download(monkeypatch) -> None:
    class Response:
        headers: dict[str, str] = {}

        def read1(self, _size: int) -> bytes:
            return b"x"

    class Conn:
        def settimeout(self, _value: float) -> None:
            pass

    clock = iter([0.0, 0.0, 5.0])
    monkeypatch.setattr(web.time, "monotonic", lambda: next(clock))
    with pytest.raises(web.WebFetchError, match="too long to download"):
        web._read_limited(Response(), Conn(), deadline=1.0)  # type: ignore[arg-type]


def test_connection_failures_are_clean_errors(monkeypatch) -> None:
    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("93.184.216.34"))

    def refused(*_: Any, **__: Any) -> None:
        raise ConnectionRefusedError("no")

    monkeypatch.setattr(web.socket, "create_connection", refused)
    with pytest.raises(web.WebFetchError, match="could not connect"):
        web.fetch_url("http://example.com/")


def test_tls_is_verified_with_the_original_host_name(monkeypatch, server) -> None:
    base, routes = server
    routes["/s"] = (200, {"Content-Type": "text/plain"}, b"secure")
    seen: dict[str, Any] = {}

    class Context:
        minimum_version = None

        def wrap_socket(self, raw: socket.socket, server_hostname: str) -> socket.socket:
            seen["hostname"] = server_hostname
            return raw

    monkeypatch.setattr(web.ssl, "create_default_context", lambda: Context())
    scheme, host, port, target, addresses = web.resolve_public_target(base + "/s")
    response, conn = web._open_pinned("https", host, port, target, addresses, web.time.monotonic() + 5)
    try:
        assert response.status == 200
    finally:
        response.close()
        conn.close()
    assert seen["hostname"] == "pages.example"


def test_a_failing_tls_handshake_is_a_clean_error(monkeypatch) -> None:
    class Context:
        minimum_version = None

        def wrap_socket(self, raw: socket.socket, server_hostname: str) -> socket.socket:
            raise web.ssl.SSLError("bad certificate")

    monkeypatch.setattr(web.ssl, "create_default_context", lambda: Context())
    monkeypatch.setattr(web.socket, "create_connection", lambda *_a, **_k: socket.socket())
    with pytest.raises(web.WebFetchError, match="could not connect"):
        web._open_pinned("https", "example.com", 443, "/", ["93.184.216.34"], web.time.monotonic() + 5)


def test_a_connection_that_drops_while_reading_is_a_clean_error(monkeypatch) -> None:
    class Response:
        status = 200
        headers = {"Content-Type": "text/plain"}

        def close(self) -> None:
            pass

    class Conn:
        def close(self) -> None:
            pass

    def boom(*_: Any, **__: Any) -> bytes:
        raise ConnectionResetError("reset")

    monkeypatch.setattr(web.socket, "getaddrinfo", _addrinfo("93.184.216.34"))
    monkeypatch.setattr(web, "_open_pinned", lambda *_a, **_k: (Response(), Conn()))
    monkeypatch.setattr(web, "_read_limited", boom)
    with pytest.raises(web.WebFetchError, match="connection failed"):
        web.fetch_url("http://example.com/")


def test_unknown_charset_falls_back_to_utf8(server) -> None:
    base, routes = server
    routes["/cs"] = (200, {"Content-Type": "text/plain; charset=nonsense-9"}, "café".encode())
    assert web.fetch_url(base + "/cs")["text"] == "café"


def test_fallback_html_parser_extracts_text() -> None:
    parser = web._FallbackHTMLText()
    parser.feed("<div>A<script>x</script></div><p>B</p><style>.a{}</style>")
    assert " ".join(parser.parts).split() == ["A", "B"]


# ---------------------------------------------------------------------------------- search formatting


def test_search_results_accept_plain_lists_and_provider_tuples() -> None:
    rows = [{"title": "A", "url": "https://a.test", "snippet": "s"}, "junk", {"title": "B"}]
    assert web.search_results(lambda q, n: rows, "q", 1) == ([rows[0]], "")
    results, provider = web.search_results(lambda q, n: (rows, "brave"), "q", 5)
    assert provider == "brave" and len(results) == 2
    assert web.search_results(lambda q, n: None, "q", 5) == ([], "")


def test_format_search_results_lists_title_url_and_snippet() -> None:
    text = web.format_search_results(
        "q",
        [{"title": "", "url": "https://a.test", "snippet": "x" * 700}, {"title": "T", "url": "https://b.test"}],
        "brave",
    )
    assert text.startswith("[tool_status=success; source=external; provider=brave]")
    assert "[1] (untitled)\nhttps://a.test\n" in text and "…" in text and "[2] T\nhttps://b.test" in text
    assert "provider=" not in web.format_search_results("q", [{"title": "T"}]).splitlines()[0]
    assert "content=none" in web.format_search_results("q", [])


def test_read_loop_stops_at_the_size_cap_without_a_content_length(monkeypatch) -> None:
    class Endless:
        headers: dict[str, str] = {}

        def read1(self, size: int) -> bytes:
            return b"x" * size

    class Conn:
        def settimeout(self, _value: float) -> None:
            pass

    monkeypatch.setattr(web, "FETCH_MAX_BYTES", 100_000)
    with pytest.raises(web.WebFetchError, match="larger than"):
        web._read_limited(Endless(), Conn(), deadline=web.time.monotonic() + 30)  # type: ignore[arg-type]


def test_an_exhausted_deadline_stops_before_connecting(monkeypatch) -> None:
    monkeypatch.setattr(web.socket, "create_connection", lambda *_a, **_k: pytest.fail("must not connect"))
    with pytest.raises(web.WebFetchError, match="too long"):
        web._open_pinned("http", "example.com", 80, "/", ["93.184.216.34"], web.time.monotonic() - 1)
