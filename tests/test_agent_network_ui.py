"""Network approvals in the CLI renderer, the backend stream and the CLI client."""

from __future__ import annotations

import queue
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException

from app.services import agent_service
from trinaxai_agent import Tool, build_tool_map, web
from trinaxai_cli import agent_ui
from trinaxai_cli.agent_ui import AgentRenderer, ApprovalPolicy, summarize_result, tool_title

TOOLS = build_tool_map()
SEARCH = TOOLS["web_search"]
FETCH = TOOLS["web_fetch"]
RUN = TOOLS["run_command"]


@pytest.fixture(autouse=True)
def _network_env(monkeypatch):
    monkeypatch.delenv("TRINAXAI_AGENT_NETWORK", raising=False)
    monkeypatch.setattr(agent_service, "network_commands_reach_local_services", lambda: False)  # host-independent
    monkeypatch.setattr(agent_ui, "network_commands_reach_local_services", lambda: False)
    web.set_default_search_provider(None)
    yield
    web.set_default_search_provider(None)


def _renderer(tmp_path: Path, language: str = "en", **kwargs: Any):
    ui = MagicMock()
    ui.language = language
    policy = kwargs.pop("policy", ApprovalPolicy())
    return ui, policy, AgentRenderer(ui, policy, workspace_root=tmp_path, **kwargs)


# ----------------------------------------------------------------------------- CLI approvals


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        (SEARCH, {"query": "pytest fixtures"}),
        (FETCH, {"url": "https://docs.pytest.org"}),
        (RUN, {"command": "npm install left-pad"}),
        (RUN, {"command": "echo hi", "network": True}),
    ],
)
def test_network_approvals_are_labelled_and_never_remembered(tmp_path: Path, tool: Tool, args: dict[str, Any]) -> None:
    ui, policy, renderer = _renderer(tmp_path)
    ui.choose.return_value = "yes"
    assert renderer.on_confirm(tool, args) is True
    title, options = ui.choose.call_args.args[0], ui.choose.call_args.args[1]
    assert "network access" in title and tool.name in title
    assert [key for key, _ in options] == ["yes", "no"]  # no "don't ask again": each network action is asked
    notes = [call.args[0] for call in ui.say.call_args_list]
    assert any("uses the network" in note for note in notes)
    assert policy.rule_for(tool, args) is None and policy.remember(tool, args) is None
    assert policy.allowed == set()


def test_spanish_users_get_a_spanish_network_label(tmp_path: Path) -> None:
    ui, _policy, renderer = _renderer(tmp_path, language="es")
    ui.choose.return_value = "no"
    assert renderer.on_confirm(FETCH, {"url": "https://example.com"}) is False
    assert "acceso a la red" in ui.choose.call_args.args[0]
    assert any("usa la red" in call.args[0] for call in ui.say.call_args_list)
    assert agent_ui.network_label("es") == "acceso a la red" and agent_ui.network_note("fr") == agent_ui.network_note(
        "en"
    )


def test_ordinary_commands_keep_the_old_prompt(tmp_path: Path) -> None:
    ui, policy, renderer = _renderer(tmp_path)
    ui.choose.return_value = "always"
    assert renderer.on_confirm(RUN, {"command": "ls -la"}) is True
    title, options = ui.choose.call_args.args[0], ui.choose.call_args.args[1]
    assert "network" not in title and [key for key, _ in options] == ["yes", "always", "no"]
    assert policy.allowed == {"run_command:ls"}
    assert not any("uses the network" in call.args[0] for call in ui.say.call_args_list)


def test_tools_without_a_preview_still_get_the_plain_prompt(tmp_path: Path) -> None:
    ui, _policy, renderer = _renderer(tmp_path)
    ui.choose.return_value = "yes"
    assert renderer.on_confirm(Tool("custom", "d", {}, lambda *_a, **_k: "ok", True), {"x": 1}) is True
    assert "network" not in ui.choose.call_args.args[0]
    ui.code.assert_not_called()


def test_policy_modes_for_network_actions() -> None:
    args = {"command": "pip install requests"}
    yolo = ApprovalPolicy(mode=agent_ui.MODE_YOLO)
    assert yolo.auto_decision(RUN, args) is True and yolo.auto_decision(FETCH, {"url": "https://x.test"}) is True
    plan = ApprovalPolicy(mode=agent_ui.MODE_PLAN)
    assert plan.auto_decision(SEARCH, {"query": "q"}) is False
    accept_edits = ApprovalPolicy(mode=agent_ui.MODE_ACCEPT_EDITS)
    assert (
        accept_edits.auto_decision(RUN, args) is None
        and accept_edits.auto_decision(FETCH, {"url": "https://x.test"}) is None
    )
    default = ApprovalPolicy()
    default.allowed.add("web_search")  # even a stale rule cannot auto-approve a network action
    assert default.auto_decision(SEARCH, {"query": "q"}) is None


def test_tool_titles_and_results_for_web_tools() -> None:
    assert tool_title(FETCH, {"url": "https://example.com/a"}) == "web_fetch(https://example.com/a)"
    assert tool_title(SEARCH, {"query": "x"}) == "web_search(x)"
    listing = web.format_search_results(
        "q", [{"title": f"Result {n}", "url": f"https://r{n}.test", "snippet": "s"} for n in range(1, 8)], "brave"
    )
    lines, failed = summarize_result(SEARCH, listing)
    assert failed is False and lines[0] == "Result 1 — https://r1.test" and len(lines) == 6 and lines[-1] == "… +2 more"
    assert summarize_result(SEARCH, web.format_search_results("q", []))[0] == ["no results"]
    assert summarize_result(SEARCH, "plain text from another provider")[0] == ["plain text from another provider"]
    page = web.format_fetch_result({"url": "https://example.com", "content_type": "text/html", "text": "hello"})
    assert summarize_result(FETCH, page)[0] == [f"https://example.com ({len(page)} chars)"]
    assert summarize_result(FETCH, "odd output")[0] == ["odd output"]


# ----------------------------------------------------------------------- backend stream


def test_backend_marks_network_approvals(monkeypatch) -> None:
    monkeypatch.setattr(agent_service, "_APPROVAL_TIMEOUT_SECONDS", 0)  # nobody answers: time out at once
    for tool, args, network in ((RUN, {"command": "npm install"}, True), (RUN, {"command": "ls"}, False)):
        session = {"queue": queue.Queue(), "approvals": {}, "closed": False}
        assert agent_service._wait_for_approval(session, tool, args) is False
        event = session["queue"].get()
        assert event["type"] == "approval_request" and event["network"] is network


def test_approval_args_carry_an_authoritative_network_marker() -> None:
    assert agent_service._approval_args(RUN, {"command": "npm install"}) == {
        "command": "npm install",
        "network": "true",
    }
    assert agent_service._approval_args(RUN, {"command": "ls", "network": "false"}) == {"command": "ls"}
    assert agent_service._approval_args(RUN, {"command": "echo hi", "network": True})["network"] == "true"
    assert agent_service._approval_args(FETCH, {"url": "https://x.test"}) == {"url": "https://x.test"}


def test_backend_refuses_oversized_web_fetch_urls() -> None:
    session = {"queue": queue.Queue(), "approvals": {}, "closed": False}
    assert agent_service._wait_for_approval(session, FETCH, {"url": "https://x.test/" + "a" * 20_000}) is False
    assert session["queue"].empty()


def test_backend_tool_set_for_the_host_a_device_and_the_off_policy(monkeypatch) -> None:
    names = lambda tools: {tool.name for tool in tools}  # noqa: E731
    host = agent_service._agent_tools()
    assert {"web_search", "web_fetch", "run_command"} <= names(host)
    assert [tool.name for tool in host].count("web_search") == 1
    web_tool = {tool.name: tool for tool in host}["web_search"]
    assert web_tool.dangerous and web_tool.network  # asks for approval like any network action

    device = agent_service._agent_tools(allow_network=False)
    assert "web_fetch" not in names(device) and {"web_search", "run_command"} <= names(device)
    command = {tool.name: tool for tool in device}["run_command"]
    assert "computer that hosts TrinaxAI" in command.handler(Path("."), command="npm install left-pad")

    assert {"web_search", "web_fetch"}.isdisjoint(names(agent_service._agent_tools(web_search=False)))
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    assert {"web_search", "web_fetch"}.isdisjoint(names(agent_service._agent_tools()))


def test_backend_web_search_goes_through_the_configured_provider_chain(monkeypatch) -> None:
    from app.services import web_search_service as chain

    monkeypatch.setattr(
        chain,
        "search_web",
        lambda query: ([{"title": f"T{n}", "url": f"https://t{n}.test"} for n in range(9)], "searx"),
    )
    results, provider = agent_service._search_provider("q", 3)
    assert provider == "searx" and len(results) == 3
    text = agent_service._web_search(Path("."), query="q", max_results=2)
    assert "provider=searx" in text and "T1" in text and "T2" not in text


# ---------------------------------------------------------------- backend web-search route


def _request(host: str = "127.0.0.1", identity: dict[str, Any] | None = None) -> Any:
    request = MagicMock()
    request.client.host = host
    request.headers = {}
    request.cookies = {}
    request.state.trinaxai_identity = identity
    return request


@pytest.fixture
def route(monkeypatch):
    monkeypatch.setattr(agent_service, "_authorize_system", lambda _request: None)
    monkeypatch.setattr(agent_service, "enforce_rate_limit", lambda *_a, **_k: None)
    from app.services import web_search_service as chain

    monkeypatch.setattr(
        chain, "search_web", lambda query: ([{"title": "A", "url": "https://a.test", "snippet": query}], "duckduckgo")
    )
    return chain


def test_web_search_route_returns_provider_results(route) -> None:
    out = agent_service.agent_web_search(_request(), {"query": "  hello   world ", "max_results": 3})
    assert out == {
        "results": [{"title": "A", "url": "https://a.test", "snippet": "hello world"}],
        "provider": "duckduckgo",
    }
    assert agent_service.agent_web_search(_request(), {"query": "x", "max_results": "bad"})["provider"] == "duckduckgo"


@pytest.mark.parametrize(("payload", "status"), [({}, 422), ({"query": "   "}, 422)])
def test_web_search_route_rejects_empty_queries(route, payload: dict[str, Any], status: int) -> None:
    with pytest.raises(HTTPException) as raised:
        agent_service.agent_web_search(_request(), payload)
    assert raised.value.status_code == status


def test_web_search_route_is_host_only_and_respects_the_policy(route, monkeypatch) -> None:
    with pytest.raises(HTTPException) as raised:
        agent_service.agent_web_search(
            _request(identity={"kind": "device", "id": "d1", "scopes": ["web"]}), {"query": "x"}
        )
    assert raised.value.status_code == 403
    token_request = _request()
    token_request.headers = {"X-TrinaxAI-Device-Token": "txd_a_b"}
    with pytest.raises(HTTPException) as raised:
        agent_service.agent_web_search(token_request, {"query": "x"})
    assert raised.value.status_code == 403
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    with pytest.raises(HTTPException) as raised:
        agent_service.agent_web_search(_request(), {"query": "x"})
    assert raised.value.status_code == 403 and "TRINAXAI_AGENT_NETWORK" in raised.value.detail


def test_web_search_route_reports_provider_failures(route) -> None:
    def broken(_query: str) -> Any:
        raise route.WebSearchError("provider down")

    route.search_web = broken
    with pytest.raises(HTTPException) as raised:
        agent_service.agent_web_search(_request(), {"query": "x"})
    assert raised.value.status_code == 502 and "provider down" in raised.value.detail


def test_web_search_route_is_registered() -> None:
    from app.routes import ROUTERS

    assert "/v1/agent/web-search" in {r.path for router in ROUTERS for r in router.routes}


# ------------------------------------------------------------------------------ CLI client


def _client(handler) -> Any:
    from trinaxai_cli.client import TrinaxAPIClient

    client = TrinaxAPIClient("https://localhost:3333")
    client._client = httpx.Client(base_url="https://localhost:3333", transport=httpx.MockTransport(handler))
    return client


def test_client_searches_through_the_backend_and_registers_as_the_default_provider() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen.append({"path": request.url.path, "body": json.loads(request.content)})
        return httpx.Response(
            200,
            json={"results": [{"title": "A", "url": "https://a.test", "snippet": "s"}, "junk"], "provider": "brave"},
        )

    client = _client(handler)
    assert web.default_search_provider() == client.web_search_results
    results, provider = client.web_search_results("pytest", 4)
    assert (results, provider) == ([{"title": "A", "url": "https://a.test", "snippet": "s"}], "brave")
    assert seen == [{"path": "/v1/agent/web-search", "body": {"query": "pytest", "max_results": 4}}]
    # the in-process agent's web_search tool now works with no injected provider
    out = SEARCH.handler(Path("."), query="pytest")
    assert "provider=brave" in out and "https://a.test" in out


def test_client_rejects_a_malformed_search_response() -> None:
    from trinaxai_cli.client import TrinaxAPIError

    client = _client(lambda request: httpx.Response(200, json={"unexpected": True}))
    with pytest.raises(TrinaxAPIError):
        client.web_search_results("x")
    degraded = SEARCH.handler(Path("."), query="x")
    assert degraded.startswith("[tool_status=degraded;")
