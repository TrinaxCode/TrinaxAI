from __future__ import annotations

import json
import ssl
from pathlib import Path
from types import SimpleNamespace

import recovery_server
import service_manager as sm


def test_recovery_accepts_only_loopback_addresses() -> None:
    assert recovery_server._is_loopback("127.0.0.1")
    assert recovery_server._is_loopback("::1")
    assert not recovery_server._is_loopback("192.168.1.10")
    assert not recovery_server._is_loopback("0.0.0.0")


def test_recovery_tls_context_rejects_legacy_protocols(monkeypatch, tmp_path: Path) -> None:
    class Context:
        minimum_version = None

        def load_cert_chain(self, cert: str, key: str) -> None:
            assert cert == str(tmp_path / "cert.pem")
            assert key == str(tmp_path / "key.pem")

    context = Context()
    monkeypatch.setattr(recovery_server.ssl, "SSLContext", lambda _protocol: context)

    assert recovery_server._tls_context(tmp_path / "key.pem", tmp_path / "cert.pem") is context
    assert context.minimum_version is ssl.TLSVersion.TLSv1_2


def test_stop_all_persists_manual_stop_and_starts_recovery(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "storage").mkdir()
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: None)
    monkeypatch.setattr(sm, "_set_ai_systemd_enabled", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(sm, "_wait_port_free", lambda: True)
    monkeypatch.setattr(sm, "_start_recovery", lambda _base: sm.ProcessState("recovery", True, pid=9))
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(stop=lambda name: sm.ProcessState(name, False)))

    result = sm.stop_all_for_base(str(tmp_path))
    state = json.loads((tmp_path / "storage" / "service_state.json").read_text(encoding="utf-8"))

    assert result[-1].name == "recovery"
    assert state["ai_enabled"] is False
    assert state["system_state"] == "stopped_by_user"


def test_external_ollama_is_not_marked_as_owned(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(status=lambda _name: sm.ProcessState("ollama", True, pid=42)))
    state = sm._start_named(str(tmp_path), "ollama")
    persisted = json.loads((tmp_path / "storage" / "service_state.json").read_text(encoding="utf-8"))

    assert state.running
    assert persisted["ollama_owned"] is False


def _make_handler(path: str, *, method: str = "GET", headers: dict[str, str] | None = None, peer: str = "127.0.0.1"):
    sent: list[tuple[int, bytes, str]] = []
    server = SimpleNamespace(
        tls_enabled=False,
        server_port=3334,
        recovery_token="secret-token",
        start_normal=lambda: None,
    )
    handler = recovery_server.RecoveryHandler.__new__(recovery_server.RecoveryHandler)
    handler.path = path
    handler.command = method
    handler.headers = headers or {}
    handler.client_address = (peer, 54321)
    handler.server = server
    handler._send = lambda status, body, content_type="text/html; charset=utf-8": sent.append(
        (status, body, content_type)
    )
    return handler, sent


def test_recovery_handler_returns_404_for_api_paths_and_html_for_pages() -> None:
    for api_path in ("/api", "/api/network", "/api/network?poll=1", "/api/rag/health", "relative"):
        handler, sent = _make_handler(api_path)
        handler.do_GET()
        assert sent == [(404, b'{"ok":false}', "application/json")], api_path

    health_handler, health_sent = _make_handler("/api/recovery/health")
    health_handler.do_GET()
    assert health_sent == [(200, b'{"ok":true,"state":"stopped"}', "application/json")]

    page_handler, page_sent = _make_handler("/", headers={"Accept-Language": "es-AR"})
    page_handler.do_GET()
    assert page_sent[0][0] == 200
    assert page_sent[0][2].startswith("text/html")


def test_recovery_post_start_spawns_non_daemon_thread(monkeypatch) -> None:
    created: list[dict[str, object]] = []

    class FakeThread:
        def __init__(self, *, target, daemon):
            created.append({"target": target, "daemon": daemon, "started": False})

        def start(self) -> None:
            created[-1]["started"] = True

    monkeypatch.setattr(recovery_server.threading, "Thread", FakeThread)
    handler, sent = _make_handler(
        "/api/recovery/start",
        method="POST",
        headers={"X-Recovery-Token": "secret-token", "Origin": "http://localhost:3334"},
    )
    handler.do_POST()
    assert sent == [(202, b'{"ok":true,"state":"starting"}', "application/json")]
    assert len(created) == 1
    assert created[0]["daemon"] is False
    assert created[0]["started"] is True


def test_recovery_run_closes_all_servers_before_setting_stop_complete(monkeypatch, tmp_path: Path) -> None:
    events: list[tuple[str, str]] = []

    class FakeEvent:
        def __init__(self, label: str) -> None:
            self.label = label

        def set(self) -> None:
            events.append(("set", self.label))

    class FakeServer:
        def __init__(self, address, _handler, _root) -> None:
            self.label = address[0]
            self.recovery_token = ""
            self.tls_enabled = False
            self.shutdown_all = self.shutdown
            self.stop_complete = FakeEvent(self.label)

        def serve_forever(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

        def server_close(self) -> None:
            events.append(("close", self.label))

    monkeypatch.delenv("TRINAXAI_PWA_PORT", raising=False)
    monkeypatch.setattr(recovery_server, "RecoveryServer", FakeServer)
    monkeypatch.setattr(recovery_server, "IPv6RecoveryServer", FakeServer)
    assert recovery_server.run(str(tmp_path)) == 0
    close_indices = [idx for idx, (kind, _label) in enumerate(events) if kind == "close"]
    set_indices = [idx for idx, (kind, _label) in enumerate(events) if kind == "set"]
    assert len(close_indices) == 2
    assert len(set_indices) == 2
    assert max(close_indices) < min(set_indices)


def test_recovery_pwa_port_reads_dotenv_fallback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("TRINAXAI_PWA_PORT", raising=False)
    assert recovery_server._pwa_port(tmp_path) == 3334

    (tmp_path / ".env").write_text("# comment\nINVALID\nOTHER=1\nTRINAXAI_PWA_PORT='4455'\n", encoding="utf-8")
    assert recovery_server._pwa_port(tmp_path) == 4455

    (tmp_path / ".env").write_text("TRINAXAI_PWA_PORT=99999\n", encoding="utf-8")
    assert recovery_server._pwa_port(tmp_path) == 3334

    (tmp_path / ".env").write_text("TRINAXAI_PWA_PORT=not-a-port\n", encoding="utf-8")
    assert recovery_server._pwa_port(tmp_path) == 3334

    monkeypatch.setenv("TRINAXAI_PWA_PORT", "4321")
    assert recovery_server._pwa_port(tmp_path) == 4321
