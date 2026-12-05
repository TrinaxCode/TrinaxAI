from __future__ import annotations

import socket
from types import SimpleNamespace

import pytest

import config
from app.services import web_search_service as web
from app.services import web_search_settings_service as settings


class _Response:
    def __init__(self, payload=None, *, text="", content=b"") -> None:
        self._payload = payload or {}
        self.text = text
        self.content = content
        self.status_code = 200

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload


def test_result_validation_authority_and_ranking() -> None:
    assert web._safe_result("bad", "file:///etc/passwd", "secret") is None
    assert web._safe_result("", "https://example.com/path", "  useful  ") == {
        "title": "example.com",
        "url": "https://example.com/path",
        "snippet": "useful",
    }
    ranked = web._rank_results(
        [
            {"title": "Blog", "url": "https://example.com", "snippet": "one"},
            {"title": "Agency", "url": "https://agency.gov", "snippet": "two"},
        ],
        "query",
    )
    assert [row["authority"] for row in ranked] == ["primary", "secondary"]
    assert web._source_authority("https://service.gob.mx") == "primary"


def test_result_ranking_drops_distinctive_topic_distractors() -> None:
    ranked = web._rank_results(
        [
            {
                "title": "Ensayo triaxial de suelos",
                "url": "https://example.com/ensayo-triaxial",
                "snippet": "Procedimiento de laboratorio.",
            },
            {
                "title": "TrinaxAI local assistant",
                "url": "https://trinaxcode.example/trinaxai",
                "snippet": "Local-first AI assistant.",
            },
        ],
        "TrinaxAI",
    )

    assert [row["title"] for row in ranked] == ["TrinaxAI local assistant"]


def test_result_ranking_keeps_provider_results_when_no_topic_matches() -> None:
    results = [
        {"title": "First result", "url": "https://example.com/one", "snippet": "A synonym."},
        {"title": "Second result", "url": "https://example.com/two", "snippet": "Another synonym."},
    ]

    assert web._rank_results(results, "unmatched topic") == [
        {**results[0], "authority": "secondary"},
        {**results[1], "authority": "secondary"},
    ]


@pytest.mark.parametrize(
    ("url", "authority"),
    [
        ("https://python.org/downloads/", "primary"),
        ("https://docs.python.org/3/", "primary"),
        ("https://python.org.example.test/", "secondary"),
        ("https://example.org/python.org/", "secondary"),
    ],
)
def test_source_authority_allows_known_publishers_not_lookalikes(url: str, authority: str) -> None:
    assert web._source_authority(url) == authority


def test_public_address_and_target_normalization(monkeypatch) -> None:
    assert not web._is_public_address("not-an-ip")
    assert not web._is_public_address("::ffff:127.0.0.1")
    assert web._is_public_address("93.184.216.34")
    monkeypatch.setattr(
        web.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )

    target = web._validated_target("https://Example.COM/a path?q=hello world")

    assert target[:4] == ("https", "example.com", 443, "/a%20path?q=hello%20world")
    assert target[4] == ["93.184.216.34"]
    assert web._host_header("2001:4860:4860::8888", 443, "https") == "[2001:4860:4860::8888]"

    monkeypatch.setattr(
        web.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("dns")),
    )
    with pytest.raises(web.PageFetchError, match="DNS resolution failed"):
        web._validated_target("https://example.com")


def test_limited_body_checks_headers_timeout_and_size(monkeypatch) -> None:
    connection = SimpleNamespace(settimeout=lambda _value: None)
    oversized = SimpleNamespace(
        headers={"Content-Length": "100"},
        read=lambda _size: b"",
    )
    with pytest.raises(web.PageFetchError, match="download limit"):
        web._read_limited_body(oversized, connection, 10, web.time.monotonic() + 1)

    invalid_header = SimpleNamespace(
        headers={"Content-Length": "invalid"},
        read=lambda _size: b"ok",
    )
    calls = 0

    def read_once(_size):
        nonlocal calls
        calls += 1
        return b"ok" if calls == 1 else b""

    invalid_header.read = read_once
    assert web._read_limited_body(invalid_header, connection, 10, web.time.monotonic() + 1) == b"ok"

    monkeypatch.setattr(web.time, "monotonic", lambda: 10)
    with pytest.raises(web.PageFetchError, match="timed out"):
        web._read_limited_body(
            SimpleNamespace(headers={}, read=lambda _size: b""),
            connection,
            10,
            9,
        )


def test_canonical_url_stays_on_secure_origin() -> None:
    assert web._same_host_canonical("https://example.com/article", "/canonical") == "https://example.com/canonical"
    assert web._same_host_canonical("https://example.com/article", "http://example.com/insecure") is None
    assert web._same_host_canonical("https://example.com/article", "https://other.example/article") is None
    assert web._same_host_canonical("https://example.com", "") is None


def test_page_reader_rejects_status_media_encoding_and_short_text(monkeypatch) -> None:
    monkeypatch.setattr(
        web,
        "_validated_target",
        lambda _url: ("https", "example.com", 443, "/", ["93.184.216.34"]),
    )

    class Page:
        def __init__(self, status, headers):
            self.status = status
            self.headers = headers

        def close(self):
            return None

    connection = SimpleNamespace(close=lambda: None)

    for page, message in [
        (Page(500, {"Content-Type": "text/html"}), "HTTP 500"),
        (Page(200, {"Content-Type": "application/json"}), "not readable"),
        (
            Page(
                200,
                {"Content-Type": "text/html", "Content-Encoding": "gzip"},
            ),
            "compressed response is unsupported",
        ),
    ]:
        monkeypatch.setattr(web, "_open_pinned_response", lambda *_args, page=page, **_kwargs: (page, connection))
        with pytest.raises(web.PageFetchError, match=message):
            web.fetch_web_page("https://example.com")

    short = Page(200, {"Content-Type": "text/plain; charset=unknown-charset"})
    monkeypatch.setattr(
        web,
        "_open_pinned_response",
        lambda *_args, **_kwargs: (short, connection),
    )
    monkeypatch.setattr(web, "_read_limited_body", lambda *_args: b"too short")
    with pytest.raises(web.PageFetchError, match="enough readable text"):
        web.fetch_web_page("https://example.com")


def test_unexpected_page_failure_keeps_a_safe_snippet(monkeypatch) -> None:
    monkeypatch.setattr(
        web,
        "fetch_web_page",
        lambda _url: (_ for _ in ()).throw(RuntimeError("private diagnostic")),
    )

    results = web.read_web_results(
        [
            {
                "title": "Result",
                "url": "https://example.com",
                "snippet": "Safe snippet",
            }
        ]
    )

    assert results[0]["content"] == "Safe snippet"
    assert results[0]["fetch_error"] == "page fetch failed"
    assert "private diagnostic" not in str(results[0])


class _PinnedResponse:
    def __init__(self, payload: object = None, status: int = 200) -> None:
        import json

        self.status = status
        self.headers: dict[str, str] = {}
        self._body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        self._offset = 0
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            chunk = self._body[self._offset :]
            self._offset = len(self._body)
            return chunk
        chunk = self._body[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk

    def close(self) -> None:
        self.closed = True


class _PinnedConnection:
    def __init__(self) -> None:
        self.timeout: float | None = None
        self.closed = False

    def settimeout(self, value: float) -> None:
        self.timeout = value

    def close(self) -> None:
        self.closed = True


def test_brave_and_searxng_normalize_provider_results(monkeypatch) -> None:
    monkeypatch.setattr(config, "WEB_SEARCH_BRAVE_API_KEY", "")
    with pytest.raises(web.WebSearchError, match="requires"):
        web._search_brave("query", 2)
    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "")
    with pytest.raises(web.WebSearchError, match="requires"):
        web._search_searxng("query", 2)

    monkeypatch.setattr(config, "WEB_SEARCH_BRAVE_API_KEY", "key")
    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "https://search.example")
    monkeypatch.setattr(
        web.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr(
        web.httpx,
        "get",
        lambda *_args, **_kwargs: _Response(
            {
                "web": {
                    "results": [
                        {
                            "title": "Brave",
                            "url": "https://example.com/brave",
                            "description": "Description",
                            "extra_snippets": ["Extra"],
                        }
                    ]
                }
            }
        ),
    )
    pinned_calls: list[tuple] = []

    def fake_open_pinned(scheme, hostname, port, path, addresses, deadline, *, headers=None):
        pinned_calls.append((scheme, hostname, port, path, addresses, headers))
        return (
            _PinnedResponse(
                {
                    "results": [
                        {
                            "title": "SearX",
                            "url": "https://example.com/searx",
                            "content": "Content",
                        }
                    ]
                }
            ),
            _PinnedConnection(),
        )

    monkeypatch.setattr(web, "_open_pinned_response", fake_open_pinned)

    assert web._search_brave("query", 2)[0]["snippet"] == "Description Extra"
    assert web._search_searxng("query", 2)[0]["title"] == "SearX"
    assert pinned_calls[0][:5] == (
        "https",
        "search.example",
        443,
        "/search?q=query&format=json&safesearch=1",
        ["93.184.216.34"],
    )


def test_searxng_provider_rejects_private_targets_and_redirects(monkeypatch) -> None:
    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "http://127.0.0.1")
    with pytest.raises(web.WebSearchError, match="not public"):
        web._search_searxng("query", 1)

    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "https://search.example")
    monkeypatch.setattr(
        web.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr(
        web,
        "_open_pinned_response",
        lambda *_args, **_kwargs: (_PinnedResponse(status=302), _PinnedConnection()),
    )
    with pytest.raises(web.WebSearchError, match="redirect"):
        web._search_searxng("query", 1)


def test_searxng_accepts_only_documented_loopback_endpoint(monkeypatch) -> None:
    monkeypatch.setattr(
        web.socket,
        "getaddrinfo",
        lambda _host, port, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))],
    )
    assert web._validated_provider_url("http://127.0.0.1:8080") == "http://127.0.0.1:8080"
    assert settings._validate_searxng_url("http://127.0.0.1:8080/") == "http://127.0.0.1:8080"
    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "http://127.0.0.1:8080")
    requested: dict[str, object] = {}

    def fake_open_pinned(scheme, hostname, port, path, addresses, deadline, *, headers=None):
        requested.update(scheme=scheme, hostname=hostname, port=port, path=path, addresses=addresses)
        return _PinnedResponse({"results": []}), _PinnedConnection()

    monkeypatch.setattr(web, "_open_pinned_response", fake_open_pinned)
    assert web._search_searxng("query", 1) == []
    assert requested == {
        "scheme": "http",
        "hostname": "127.0.0.1",
        "port": 8080,
        "path": "/search?q=query&format=json&safesearch=1",
        "addresses": ["127.0.0.1"],
    }

    for url in ("http://127.0.0.1", "http://127.0.0.1:8081", "http://10.0.0.7:8080"):
        with pytest.raises(web.PageFetchError):
            web._validated_provider_url(url)


def test_searxng_pins_public_ip_against_dns_rebinding(monkeypatch) -> None:
    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "https://rebind.example")
    lookups = 0

    def flaky_dns(*_args, **_kwargs):
        nonlocal lookups
        lookups += 1
        if lookups == 1:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]

    monkeypatch.setattr(web.socket, "getaddrinfo", flaky_dns)
    connected: list[tuple[str, int]] = []
    sni_hosts: list[str] = []
    sent_payloads: list[bytes] = []

    class FakeSocket:
        def settimeout(self, _value):
            return None

        def sendall(self, data: bytes):
            sent_payloads.append(data)

        def close(self):
            return None

    class FakeTLSContext:
        minimum_version = None

        def wrap_socket(self, sock, *, server_hostname: str):
            sni_hosts.append(server_hostname)
            return sock

    class FakeHTTPResponse:
        def __init__(self, _sock):
            self.status = 200
            self.headers: dict[str, str] = {}
            self._body = b'{"results":[{"title":"Pinned","url":"https://example.com/p","content":"Safe"}]}'
            self._done = False

        def begin(self):
            return None

        def read(self, _size: int = -1) -> bytes:
            if self._done:
                return b""
            self._done = True
            return self._body

        def close(self):
            return None

    monkeypatch.setattr(
        web.socket,
        "create_connection",
        lambda address, timeout=None: connected.append(address) or FakeSocket(),
    )
    monkeypatch.setattr(web.ssl, "create_default_context", lambda: FakeTLSContext())
    monkeypatch.setattr(web.http.client, "HTTPResponse", FakeHTTPResponse)

    results = web._search_searxng("query", 1)
    assert results[0]["title"] == "Pinned"
    assert lookups == 1
    assert connected == [("93.184.216.34", 443)]
    assert sni_hosts == ["rebind.example"]
    assert b"Host: rebind.example\r\n" in sent_payloads[0]


def test_searxng_loopback_dns_rebinding_stays_blocked(monkeypatch) -> None:
    monkeypatch.setattr(config, "WEB_SEARCH_SEARXNG_URL", "http://localhost:8080")
    monkeypatch.setattr(
        web.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8080)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 8080)),
        ],
    )

    with pytest.raises(web.WebSearchError, match="not public"):
        web._search_searxng("query", 1)


def test_duckduckgo_instant_flattens_topics(monkeypatch) -> None:
    monkeypatch.setattr(
        web.httpx,
        "get",
        lambda *_args, **_kwargs: _Response(
            {
                "Heading": "Topic",
                "AbstractURL": "https://example.com/topic",
                "AbstractText": "Abstract",
                "RelatedTopics": [
                    {
                        "Topics": [
                            {
                                "Text": "Related - detail",
                                "FirstURL": "https://example.com/related",
                            }
                        ]
                    }
                ],
            }
        ),
    )

    results = web._search_duckduckgo_instant("query", 2)

    assert [row["title"] for row in results] == ["Topic", "Related"]


@pytest.mark.parametrize(
    ("query", "provider", "message"),
    [
        ("", None, "empty"),
        ("query", "disabled", "disabled"),
        ("query", "unknown", "Unknown"),
    ],
)
def test_search_rejects_invalid_requests(monkeypatch, query, provider, message) -> None:
    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", provider or "auto")
    with pytest.raises(web.WebSearchError, match=message):
        web.search_web(query, provider=provider)


def test_search_uses_instant_fallback_and_reports_total_failure(monkeypatch) -> None:
    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", "duckduckgo")
    monkeypatch.setattr(
        web,
        "_search_duckduckgo",
        lambda *_args: (_ for _ in ()).throw(web.WebSearchError("blocked")),
    )
    monkeypatch.setattr(
        web,
        "_search_duckduckgo_instant",
        lambda *_args: [
            {
                "title": "Fallback",
                "url": "https://example.com",
                "snippet": "answer",
            }
        ],
    )

    results, provider = web.search_web("unique fallback query")
    assert provider == "duckduckgo-instant"
    assert results[0]["title"] == "Fallback"

    monkeypatch.setattr(
        web,
        "_search_duckduckgo_instant",
        lambda *_args: (_ for _ in ()).throw(ValueError("bad response")),
    )
    with pytest.raises(web.WebSearchError, match="All configured"):
        web.search_web("another unique failed query")


@pytest.mark.parametrize(
    ("query", "result"),
    [
        (
            "What about Python?",
            {
                "title": "Welcome to Python.org",
                "url": "https://www.python.org/",
                "snippet": "The official home of the Python Programming Language.",
            },
        ),
        (
            "¿Cuál es la última versión estable de Python?",
            {
                "title": "Última versión estable de Python 3.13",
                "url": "https://example.org/python-313",
                "snippet": "Resumen oficial de la versión estable más reciente.",
            },
        ),
        (
            "¿Cuál es la última versión estable de Python?",
            {
                "title": "Download Python | Python.org",
                "url": "https://www.python.org/downloads/",
                "snippet": "Download the latest version of Python 3.13.",
            },
        ),
        (
            "¿Qué es Rust?",
            {
                "title": "Rust Programming Language",
                "url": "https://www.rust-lang.org/",
                "snippet": "A language empowering everyone to build reliable software.",
            },
        ),
        (
            "Qu'est-ce que FastAPI ?",
            {
                "title": "FastAPI",
                "url": "https://fastapi.tiangolo.com/",
                "snippet": "FastAPI framework, high performance, easy to learn.",
            },
        ),
        (
            "Was ist FastAPI?",
            {
                "title": "FastAPI",
                "url": "https://fastapi.tiangolo.com/",
                "snippet": "FastAPI framework, high performance, easy to learn.",
            },
        ),
        (
            "¿Cómo funciona Docker?",
            {
                "title": "Docker Overview",
                "url": "https://docs.docker.com/get-started/overview/",
                "snippet": "Docker is an open platform for developing and running applications.",
            },
        ),
        (
            "Python の最新バージョンは何ですか",
            {
                "title": "Python 3.13 最新バージョン",
                "url": "https://www.python.org/downloads/",
                "snippet": "Python 3.13 の最新バージョンをダウンロード。",
            },
        ),
    ],
)
def test_bing_rss_accepts_followup_and_non_english_queries_with_question_words(
    monkeypatch,
    query: str,
    result: dict[str, str],
) -> None:
    web._SEARCH_CACHE.clear()
    monkeypatch.setattr(config, "WEB_SEARCH_CACHE_SECONDS", 0)
    monkeypatch.setattr(web, "_search_bing_rss", lambda _query, _limit: [result])

    results, provider = web.search_web(query, provider="bing-rss")

    assert provider == "bing-rss"
    assert [row["url"] for row in results] == [result["url"]]


def test_bing_rss_rejects_unrelated_results_for_non_english_queries(monkeypatch) -> None:
    web._SEARCH_CACHE.clear()
    monkeypatch.setattr(config, "WEB_SEARCH_CACHE_SECONDS", 0)
    monkeypatch.setattr(
        web,
        "_search_bing_rss",
        lambda _query, _limit: [
            {
                "title": "WhatsApp Web",
                "url": "https://web.whatsapp.com/",
                "snippet": "Envía mensajes desde tu navegador.",
            }
        ],
    )

    with pytest.raises(web.WebSearchError, match="bing-rss: no results"):
        web.search_web("¿Cuál es la última versión estable de Python?", provider="bing-rss")


@pytest.mark.parametrize("provider_name", ["brave", "searxng", "duckduckgo"])
def test_non_bing_providers_keep_existing_fallback_ranking_behavior(monkeypatch, provider_name: str) -> None:
    web._SEARCH_CACHE.clear()
    monkeypatch.setattr(config, "WEB_SEARCH_CACHE_SECONDS", 0)
    synonym_result = [
        {
            "title": "Synonym guide",
            "url": "https://example.com/synonym",
            "snippet": "Helpful overview without exact query tokens.",
        }
    ]
    monkeypatch.setattr(web, f"_search_{provider_name}", lambda _query, _limit: synonym_result)

    results, provider = web.search_web("latest stable Python release", provider=provider_name)

    assert provider == provider_name
    assert [row["url"] for row in results] == ["https://example.com/synonym"]
