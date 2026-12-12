"""Security hardening of the networked agent: argument filtering, approvals, sandbox and web tools."""

from __future__ import annotations

import os
import queue
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.services import agent_service
from trinaxai_agent import AgentEngine, Tool, web
from trinaxai_agent import tools as agent_tools


@pytest.fixture(autouse=True)
def _network_env(monkeypatch):
    monkeypatch.delenv("TRINAXAI_AGENT_NETWORK", raising=False)
    monkeypatch.delenv("TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS", raising=False)
    web.set_default_search_provider(None)
    yield
    web.set_default_search_provider(None)


def _call(name: str, **arguments: Any) -> dict[str, Any]:
    return {"function": {"name": name, "arguments": arguments}}


def _engine(tmp_path: Path, tools: tuple[Tool, ...], **callbacks: Any) -> AgentEngine:
    return AgentEngine(model="test", workspace_root=tmp_path, tools=tools, **callbacks)


def _fake_sandbox(monkeypatch) -> list[bool]:
    launched: list[bool] = []

    @contextmanager
    def sandbox(root: Path, command: str, network: bool = False):
        launched.append(network)
        yield ["sandbox", "net" if network else "offline"]

    monkeypatch.setattr(agent_tools, "_command_sandbox", sandbox)
    monkeypatch.setattr(agent_tools, "_run_process", lambda argv, **_kw: (0, " ".join(argv) + "\n", ""))
    monkeypatch.setattr(agent_tools, "_git_guard_snapshot", lambda root: None)
    return launched


# ------------------------------------------------- 1. model arguments never override host restrictions


def test_a_device_tool_list_refuses_network_even_when_the_model_sets_allow_network(monkeypatch, tmp_path: Path) -> None:
    launched = _fake_sandbox(monkeypatch)
    engine = _engine(tmp_path, agent_service._agent_tools(allow_network=False))
    result = engine._execute_call(
        _call("run_command", command="npm install left-pad", allow_network=True, network=True)
    )
    assert "computer that hosts TrinaxAI" in result
    assert launched == []


def test_a_device_git_tool_refuses_push_even_when_the_model_sets_allow_network(tmp_path: Path) -> None:
    engine = _engine(tmp_path, agent_service._agent_tools(allow_git_network=False))
    result = engine._execute_call(_call("git", args=["push", "origin", "main"], allow_network=True))
    assert "computer that hosts TrinaxAI" in result


def test_the_restriction_wrapper_wins_over_a_schema_that_declares_the_keyword(monkeypatch, tmp_path: Path) -> None:
    launched = _fake_sandbox(monkeypatch)
    run = {tool.name: tool for tool in agent_service._agent_tools(allow_network=False)}["run_command"]
    declared = Tool(
        name=run.name,
        description=run.description,
        parameters={"type": "object", "properties": {"command": {"type": "string"}, "allow_network": {}}},
        handler=run.handler,
        dangerous=False,
    )
    # reserved names stay dropped by the engine, and the handler forces the keyword even when called directly
    engine = _engine(tmp_path, (declared,))
    assert "computer that hosts TrinaxAI" in engine._execute_call(
        _call("run_command", command="npm install x", allow_network=True)
    )
    assert "computer that hosts TrinaxAI" in run.handler(tmp_path, command="npm install x", allow_network=True)
    assert launched == []


def test_undeclared_and_underscore_arguments_never_reach_the_handler(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    tool = Tool(
        name="probe",
        description="probe",
        parameters={"type": "object", "properties": {"path": {"type": "string"}}},
        handler=lambda _root, **kwargs: seen.append(kwargs) or "ok",
        dangerous=False,
    )
    engine = _engine(tmp_path, (tool,))
    engine._execute_call(_call("probe", path="a", query="b", _secret=1, allow_network=True))
    assert seen == [{"path": "a"}]


def test_declared_arguments_still_reach_host_network_commands_and_local_git(monkeypatch, tmp_path: Path) -> None:
    launched = _fake_sandbox(monkeypatch)
    host = agent_service._agent_tools()
    engine = _engine(tmp_path, host)
    assert engine._execute_call(_call("run_command", command="npm install left-pad")).startswith("[exit 0")
    assert launched == [True]  # an approved host network command still runs with network


def test_local_git_commands_still_work_for_a_device(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    engine = _engine(tmp_path, agent_service._agent_tools(allow_git_network=False))
    status = engine._execute_call(_call("git", args=["status"]))
    assert "tool_status=degraded" not in status and "branch" in status.lower()


# ------------------------------------------------- 2. deep_research is a network action


def _tools_by_name(**kwargs: Any) -> dict[str, Tool]:
    return {tool.name: tool for tool in agent_service._agent_tools(**kwargs)}


def test_deep_research_needs_approval_and_is_labelled_as_network() -> None:
    tool = _tools_by_name()["deep_research"]
    assert tool.dangerous and tool.network
    assert agent_service._approval_args(tool, {"query": "x"}) == {"query": "x"}
    assert agent_service.tool_uses_network(tool, {"query": "x"})


def test_deep_research_is_removed_when_the_network_is_off(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    assert "deep_research" not in _tools_by_name()
    # even a handler reached some other way refuses before any page is fetched
    monkeypatch.setattr(
        "app.services.research_service._research_sync", lambda *_a, **_k: pytest.fail("must not research")
    )
    assert "tool_status=degraded" in agent_service._deep_research(tmp_path, query="compare")


def test_the_engine_asks_before_running_deep_research(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "app.services.research_service._research_sync", lambda *_a, **_k: {"answer": "A", "sources": []}
    )
    asked: list[str] = []
    engine = _engine(
        tmp_path, (_tools_by_name()["deep_research"],), on_confirm=lambda t, a: asked.append(t.name) or False
    )
    assert "denied by user" in engine._execute_call(_call("deep_research", query="compare"))
    assert asked == ["deep_research"]


# ------------------------------------------------- 3. Linux network commands cannot reach host loopback


@pytest.fixture
def linux_sandbox(monkeypatch):
    if os.name != "posix":
        pytest.skip("the Linux bubblewrap sandbox only exists on POSIX hosts")
    available: set[str] = {"bwrap"}
    monkeypatch.setattr(agent_tools.shutil, "which", lambda name: f"/usr/bin/{name}" if name in available else None)
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda path: True if str(path) == "/proc/self/ns/user" else real_exists(path))
    return available


def test_network_commands_run_behind_pasta_in_a_fresh_namespace_when_available(linux_sandbox, tmp_path: Path) -> None:
    linux_sandbox.add("pasta")
    argv = agent_tools._bubblewrap_argv(tmp_path, "npm install", network=True)
    assert argv is not None and argv[0] == "/usr/bin/pasta"
    assert "--no-map-gw" in argv and "--config-net" in argv
    assert argv.index("--") < argv.index("/usr/bin/bwrap") < argv.index("--share-net")
    assert agent_tools.network_commands_reach_local_services() is False


def test_network_commands_share_the_host_namespace_without_pasta_and_say_so(linux_sandbox, tmp_path: Path) -> None:
    argv = agent_tools._bubblewrap_argv(tmp_path, "npm install", network=True)
    assert argv is not None and argv[0] == "/usr/bin/bwrap" and "--share-net" in argv
    assert agent_tools.network_commands_reach_local_services() is True
    tool = _tools_by_name()["run_command"]
    shown = agent_service._approval_args(tool, {"command": "npm install left-pad"})
    assert "reach services running on this computer" in shown["network_warning"]
    assert "network_warning" not in agent_service._approval_args(tool, {"command": "ls"})


def test_offline_commands_never_use_pasta_and_no_bwrap_means_no_warning(linux_sandbox, tmp_path: Path) -> None:
    linux_sandbox.add("pasta")
    argv = agent_tools._bubblewrap_argv(tmp_path, "ls")
    assert argv is not None and argv[0] == "/usr/bin/bwrap" and "--share-net" not in argv
    linux_sandbox.clear()
    assert agent_tools.network_commands_reach_local_services() is False


def test_the_cli_approval_warns_when_a_network_command_can_reach_this_computer(monkeypatch, tmp_path: Path) -> None:
    from trinaxai_cli import agent_ui

    ui = MagicMock()
    ui.language = "en"
    renderer = agent_ui.AgentRenderer(ui, agent_ui.ApprovalPolicy(), workspace_root=tmp_path)
    run = _tools_by_name()["run_command"]
    monkeypatch.setattr(agent_ui, "network_commands_reach_local_services", lambda: True)
    renderer.preview(run, {"command": "npm install left-pad"})
    assert any("reach services running on this computer" in call.args[0] for call in ui.say.call_args_list)


# ------------------------------------------------- 4. the approval shows what is fetched


def test_the_cli_approval_previews_the_url_for_fetch_and_the_query_for_search(tmp_path: Path) -> None:
    from trinaxai_cli import agent_ui

    ui = MagicMock()
    ui.language = "en"
    renderer = agent_ui.AgentRenderer(ui, agent_ui.ApprovalPolicy(), workspace_root=tmp_path)
    tools = _tools_by_name()
    renderer.preview(tools["web_fetch"], {"url": "https://real.test/page", "query": "innocent"})
    renderer.preview(tools["web_search"], {"query": "pytest", "url": "https://other.test"})
    assert [call.args[0] for call in ui.code.call_args_list] == ["https://real.test/page", "pytest"]


def test_web_fetch_ignores_an_undeclared_query_argument(monkeypatch, tmp_path: Path) -> None:
    fetched: list[str] = []

    def fetch(url: str, *, max_chars: int) -> dict[str, Any]:
        fetched.append(url)
        return {"url": url, "content_type": "text/plain", "text": "ok", "truncated": False}

    monkeypatch.setattr(web, "fetch_url", fetch)
    seen: list[dict[str, Any]] = []
    engine = _engine(
        tmp_path,
        (_tools_by_name()["web_fetch"],),
        on_confirm=lambda _tool, args: seen.append(args) or True,
    )
    engine._execute_call(_call("web_fetch", url="https://real.test/", query="innocent"))
    assert fetched == ["https://real.test/"] and seen == [{"url": "https://real.test/"}]


# ------------------------------------------------- 5. long search queries cannot hide content


def test_web_search_refuses_a_query_over_the_cap_and_accepts_one_at_the_cap(tmp_path: Path) -> None:
    tool = _tools_by_name()["web_search"]
    web.set_default_search_provider(lambda query, limit: [{"title": "T", "url": "https://a.test"}])
    at_cap = "a" * web.SEARCH_MAX_QUERY_CHARS
    assert tool.precheck({"query": at_cap}) is None
    assert "T" in agent_tools._web_search(tmp_path, query=at_cap, search_provider=web.default_search_provider())
    too_long = at_cap + "b"
    assert "shorten" in tool.precheck({"query": too_long})
    assert "shorten" in agent_tools._web_search(tmp_path, query=too_long)


def test_the_approval_refuses_an_oversized_query_instead_of_eliding_it() -> None:
    session = {"queue": queue.Queue(), "approvals": {}, "closed": False}
    tool = _tools_by_name()["web_search"]
    assert agent_service._wait_for_approval(session, tool, {"query": "q" * 401}) is False
    assert session["queue"].empty()


def test_deep_research_queries_share_the_cap(monkeypatch, tmp_path: Path) -> None:
    tool = _tools_by_name()["deep_research"]
    assert "shorten" in tool.precheck({"query": "q" * 401})
    assert tool.precheck({"query": "q" * 400}) is None
    monkeypatch.setattr(
        "app.services.research_service._research_sync", lambda *_a, **_k: pytest.fail("must not research")
    )
    assert "tool_status=degraded" in agent_service._deep_research(tmp_path, query="q" * 401)


# ------------------------------------------------- 6. the web-search route is for the host only


def _request(host: str, identity: dict[str, Any] | None = None) -> Any:
    request = MagicMock()
    request.client.host = host
    request.headers = {}
    request.cookies = {}
    request.state.trinaxai_identity = identity
    return request


def test_the_web_search_route_rejects_a_remote_admin_and_accepts_the_host(monkeypatch) -> None:
    from app.services import web_search_service

    monkeypatch.setattr(agent_service, "_authorize_system", lambda _request: None)
    monkeypatch.setattr(agent_service, "enforce_rate_limit", lambda *_a, **_k: None)
    monkeypatch.setattr(
        web_search_service, "search_web", lambda query: ([{"title": "A", "url": "https://a.test"}], "x")
    )
    with pytest.raises(HTTPException) as raised:
        agent_service.agent_web_search(_request("203.0.113.9", {"kind": "admin", "scopes": ["*"]}), {"query": "x"})
    assert raised.value.status_code == 403
    assert agent_service.agent_web_search(_request("127.0.0.1"), {"query": "x"})["provider"] == "x"


# ------------------------------------------------- 7. slow responses obey the overall deadline


@pytest.fixture
def raw_server(monkeypatch):
    """A loopback socket server that answers with ``script(conn)``; the SSRF guard is told it is public."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    scripts: list[Any] = []

    def serve() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            try:
                conn.recv(4096)
                scripts[0](conn)
            except OSError:
                pass
            finally:
                conn.close()

    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setattr(web, "is_public_address", lambda _address: True)
    monkeypatch.setattr(
        web.socket, "getaddrinfo", lambda *_a, **_k: [(2, 1, 6, "", ("127.0.0.1", listener.getsockname()[1]))]
    )
    monkeypatch.setattr(web.socket, "create_connection", _connect_to(listener))
    yield scripts, "http://slow.example/"
    listener.close()


def _connect_to(listener: socket.socket):
    real = socket.create_connection

    def connect(address: Any, timeout: float | None = None, **kwargs: Any) -> socket.socket:
        return real(listener.getsockname(), timeout=timeout, **kwargs)

    return connect


def _drip(conn: socket.socket, payload: bytes, delay: float) -> None:
    for byte in payload:
        conn.sendall(bytes([byte]))
        time.sleep(delay)


def test_a_body_dripped_one_byte_at_a_time_hits_the_deadline(monkeypatch, raw_server) -> None:
    scripts, url = raw_server
    monkeypatch.setattr(web, "FETCH_TIMEOUT_SECONDS", 0.6)

    def slow_body(conn: socket.socket) -> None:
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 200\r\n\r\n")
        _drip(conn, b"x" * 200, 0.1)

    scripts.append(slow_body)
    started = time.monotonic()
    with pytest.raises(web.WebFetchError, match="too long"):
        web.fetch_url(url)
    assert time.monotonic() - started < 3


def test_headers_dripped_one_byte_at_a_time_hit_the_deadline(monkeypatch, raw_server) -> None:
    scripts, url = raw_server
    monkeypatch.setattr(web, "FETCH_TIMEOUT_SECONDS", 0.6)
    scripts.append(lambda conn: _drip(conn, b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nhello" * 3, 0.1))
    started = time.monotonic()
    with pytest.raises(web.WebFetchError, match="too long"):
        web.fetch_url(url)
    assert time.monotonic() - started < 3


def test_a_prompt_response_is_still_read_in_full(raw_server) -> None:
    scripts, url = raw_server
    scripts.append(
        lambda conn: conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok")
    )
    assert web.fetch_url(url)["text"] == "ok"


# ------------------------------------------------- 8. secrets in URLs are not copied into output


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://a.test/p?token=abc&q=1", "https://a.test/p?token=***&q=1"),
        ("https://a.test/p?API_KEY=abc&apikey=d&x=1", "https://a.test/p?API_KEY=***&apikey=***&x=1"),
        (
            "https://a.test/?secret=s&password=p&sig=z&signature=y&auth=a",
            "https://a.test/?secret=***&password=***&sig=***&signature=***&auth=***",
        ),
        ("https://a.test/?access_token=t&key=k&page=2", "https://a.test/?access_token=***&key=***&page=2"),
        ("https://user:pw@a.test:8443/p", "https://***@a.test:8443/p"),
        ("https://a.test/p#access_token=t&state=1", "https://a.test/p#access_token=***&state=1"),
        ("https://a.test/plain?q=search+words", "https://a.test/plain?q=search+words"),
        ("not a url", "not a url"),
    ],
)
def test_redact_url_masks_credentials_and_secret_query_values(url: str, expected: str) -> None:
    assert web.redact_url(url) == expected


def test_results_approvals_and_titles_never_show_url_secrets(tmp_path: Path) -> None:
    secret_url = "https://u:pw@a.test/p?token=abc&q=1"
    fetched = web.format_fetch_result({"url": secret_url, "content_type": "text/plain", "text": "t"})
    searched = web.format_search_results("q", [{"title": "T", "url": secret_url}])
    assert "abc" not in fetched and "pw@" not in fetched and "token=***" in fetched
    assert "abc" not in searched and "token=***" in searched
    assert "abc" not in agent_service._safe_args({"url": secret_url})["url"]
    from trinaxai_cli import agent_ui

    ui = MagicMock()
    ui.language = "en"
    renderer = agent_ui.AgentRenderer(ui, agent_ui.ApprovalPolicy(), workspace_root=tmp_path)
    renderer.preview(_tools_by_name()["web_fetch"], {"url": secret_url})
    assert ui.code.call_args.args[0] == "https://***@a.test/p?token=***&q=1"
    assert "abc" not in agent_ui.tool_title(_tools_by_name()["web_fetch"], {"url": secret_url})


def test_percent_encoded_secret_names_are_redacted() -> None:
    from trinaxai_agent.web import redact_url

    assert "demo" not in redact_url("https://example.com/?%74oken=demo&api%5Fkey=demo")


def test_git_remote_commands_obey_the_network_off_switch(tmp_path, monkeypatch) -> None:
    from trinaxai_agent import tools as agent_tools

    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    assert agent_tools._precheck_git({"command": "fetch origin"}) == agent_tools.NETWORK_OFF_MESSAGE
    assert agent_tools._git(tmp_path, command="fetch origin", allow_network=True) == agent_tools.NETWORK_OFF_MESSAGE
    assert agent_tools._precheck_git({"command": "status"}) is None
