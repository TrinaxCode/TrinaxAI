"""Networked agent: web tools, network-enabled commands, the approval gate and the sandbox profiles."""

from __future__ import annotations

import os
import socket
from pathlib import Path
from typing import Any

import pytest

from trinaxai_agent import web
from trinaxai_agent.engine import AgentEngine, default_system_prompt
from trinaxai_cli.agent import tools as agent_tools
from trinaxai_cli.agent.tools import DEFAULT_TOOLS, Tool, build_tool_map

TOOLS = build_tool_map()


@pytest.fixture(autouse=True)
def _clean_network_state(monkeypatch):
    monkeypatch.delenv("TRINAXAI_AGENT_NETWORK", raising=False)
    monkeypatch.delenv("TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS", raising=False)
    web.set_default_search_provider(None)
    yield
    web.set_default_search_provider(None)


# ------------------------------------------------------------------------------------ policy


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        (None, "ask"),
        ("", "ask"),
        ("ask", "ask"),
        (" ASK ", "ask"),
        ("off", "off"),
        ("OFF", "off"),
        ("0", "off"),
        ("false", "off"),
        ("disabled", "off"),
        ("on", "off"),  # an unknown value never widens access
        ("yes", "off"),
        ("garbage", "off"),
    ],
)
def test_network_mode_defaults_to_ask_and_fails_closed(monkeypatch, value: str | None, mode: str) -> None:
    if value is not None:
        monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", value)
    assert agent_tools.network_mode() == mode


# ----------------------------------------------------------------------- command detection


@pytest.mark.parametrize(
    "command",
    [
        "npm install",
        "npm install left-pad",
        "npm i",
        "npm ci",
        "npm --prefix web install",
        "pnpm add react",
        "pnpm install --frozen-lockfile",
        "yarn add lodash",
        "yarn",
        "bun install",
        "bun add zod",
        "npx create-vite@latest app",
        "pip install requests",
        "pip3 install -r requirements.txt",
        "python -m pip install flask",
        "python3.11 -m pip download pytest",
        ".venv/bin/pip install -e .",
        "uv pip install requests",
        "uv add httpx",
        "uv sync",
        "pipx install ruff",
        "brew install jq",
        "cargo add serde",
        "cargo install ripgrep",
        "go get github.com/x/y",
        "go install golang.org/x/tools/gopls@latest",
        "go mod tidy",
        "go mod download",
        "git -c user.name=x pull",
        "uv pip sync requirements.txt",
        "yarn upgrade",
        "gem install rails",
        "bundle install",
        "composer install",
        "curl -sI https://example.com",
        "/usr/bin/curl https://example.com",
        "wget https://example.com/file.tgz",
        "git clone https://github.com/a/b.git",
        "git -C sub fetch origin",
        "git pull",
        "git push origin main",
        "gh repo view",
        "gh pr list",
        "docker pull ubuntu",
        "mkdir x && cd x && npm install",
        "echo start; curl https://example.com | tee out.txt",
        "(cd web && npm install)",
        "FOO=1 npm install",
        "env CI=1 npm install",
        "sudo -n pip install x",
        "time npm install",
        "timeout 60 npm install",
        "bash -c 'curl https://example.com'",
        'sh -c "cd a && npm install"',
        "eval 'wget https://example.com'",
        "echo $(curl https://example.com)",
        "make\nnpm install",
        "npm install 'unbalanced",
    ],
)
def test_commands_that_clearly_need_the_network_are_detected(command: str) -> None:
    assert agent_tools.command_needs_network(command) is True


@pytest.mark.parametrize(
    "command",
    [
        "",
        "ls -la",
        "pytest -q",
        "npm test",
        "npm run build",
        "npm init -y",
        "pip --version",
        "pip list",
        "python -m pytest",
        "python script.py",
        "uv run pytest",
        "cargo build",
        "go build ./...",
        "go test ./...",
        "go mod verify",
        "go version",
        "git --version",
        "uv pip list",
        "uv --version",
        "yarn --version",
        "uv",
        "git status",
        "git log --oneline",
        "git commit -m 'curl is a tool'",
        "git add . && git diff",
        "echo curl",
        "echo 'npm install'",
        "grep -r curl .",
        "cat install.sh",
        "docker --version",
        "make install",
        "brew list",
        "bash -c 'echo hi'",
        "sh script.sh",
        "xargs",
        "env",
        "FOO=1",
        "./curl-like.sh",
    ],
)
def test_ordinary_commands_are_not_treated_as_network_commands(command: str) -> None:
    assert agent_tools.command_needs_network(command) is False


def test_run_command_wants_network_from_the_flag_or_detection() -> None:
    uses = agent_tools.run_command_uses_network
    assert uses({"command": "echo hi"}) is False
    assert uses({"command": "echo hi", "network": True}) is True
    assert uses({"command": "echo hi", "network": "true"}) is True
    assert uses({"command": "echo hi", "network": "no"}) is False
    assert uses({"command": "npm install"}) is True
    assert uses({"command": "npm install", "network": False}) is True  # detection wins over the model's flag
    assert uses({}) is False


def test_tool_uses_network_covers_web_tools_and_network_commands_only() -> None:
    assert agent_tools.tool_uses_network(TOOLS["web_search"], {"query": "x"}) is True
    assert agent_tools.tool_uses_network(TOOLS["web_fetch"], {"url": "https://example.com"}) is True
    assert agent_tools.tool_uses_network(TOOLS["run_command"], {"command": "npm install"}) is True
    assert agent_tools.tool_uses_network(TOOLS["run_command"], {"command": "ls"}) is False
    assert agent_tools.tool_uses_network(TOOLS["read_file"], {"path": "a"}) is False
    assert agent_tools.tool_uses_network(TOOLS["git"], {"args": ["push"]}) is False  # git has its own gate
    legacy = Tool("legacy", "d", {}, lambda *_a, **_k: "", dangerous=True)
    assert agent_tools.tool_uses_network(legacy, {}) is False


def test_web_tools_are_registered_as_approval_gated_network_tools() -> None:
    names = [tool.name for tool in DEFAULT_TOOLS]
    assert names.count("web_search") == 1 and names.count("web_fetch") == 1
    for name in ("web_search", "web_fetch"):
        assert TOOLS[name].dangerous is True and TOOLS[name].external is True and TOOLS[name].network is True
    assert TOOLS["web_search"].parameters["required"] == ["query"]
    assert TOOLS["web_fetch"].parameters["required"] == ["url"]
    # run_command advertises the optional flag and says what network access means
    assert TOOLS["run_command"].parameters["properties"]["network"]["type"] == "boolean"
    assert "approval" in TOOLS["run_command"].description.lower()
    assert "network=false" not in TOOLS["run_command"].description


# ------------------------------------------------------------------------------ web_search


def test_web_search_uses_the_injected_provider(tmp_path: Path) -> None:
    calls: list[tuple[str, int]] = []

    def provider(query: str, limit: int) -> Any:
        calls.append((query, limit))
        return ([{"title": "Release notes", "url": "https://example.test/r", "snippet": "v2"}], "searx")

    tool = agent_tools.with_search_provider(TOOLS["web_search"], provider)
    result = tool.handler(tmp_path, query=" latest release ", max_results=3)
    assert calls == [("latest release", 3)]
    assert "provider=searx" in result and "Release notes" in result and "https://example.test/r" in result
    assert agent_tools.normalize_tool_result("web_search", result, external=True) == result
    # the same tool object is not mutated: other agents keep their own provider
    assert TOOLS["web_search"].handler(tmp_path, query="x").startswith("[tool_status=degraded;")


@pytest.mark.parametrize(("asked", "used"), [(None, 5), (0, 5), ("7", 7), (99, 10), (-4, 1), ("many", 5)])
def test_web_search_clamps_the_number_of_results(tmp_path: Path, asked: Any, used: int) -> None:
    seen: list[int] = []
    tool = agent_tools.with_search_provider(TOOLS["web_search"], lambda q, n: seen.append(n) or [])
    kwargs = {} if asked is None else {"max_results": asked}
    assert "content=none" in tool.handler(tmp_path, query="q", **kwargs)
    assert seen == [used]


def test_web_search_without_a_provider_is_a_clear_failure(tmp_path: Path) -> None:
    result = TOOLS["web_search"].handler(tmp_path, query="anything")
    assert result.startswith("[tool_status=degraded;") and "tool=web_search" in result
    assert "no web search provider" in result.lower()


def test_web_search_falls_back_to_the_registered_default_provider(tmp_path: Path) -> None:
    web.set_default_search_provider(lambda q, n: [{"title": "Default", "url": "https://d.test", "snippet": ""}])
    assert "Default" in TOOLS["web_search"].handler(tmp_path, query="q")
    assert web.default_search_provider() is not None


def test_web_search_reports_provider_errors_and_empty_queries(tmp_path: Path) -> None:
    def broken(query: str, limit: int) -> Any:
        raise RuntimeError("provider exploded")

    tool = agent_tools.with_search_provider(TOOLS["web_search"], broken)
    assert tool.handler(tmp_path, query="q").startswith("[tool_status=degraded;")
    assert "must not be empty" in tool.handler(tmp_path, query="   ")


def test_web_search_is_refused_when_the_network_policy_is_off(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    tool = agent_tools.with_search_provider(TOOLS["web_search"], lambda q, n: pytest.fail("must not search"))
    result = tool.handler(tmp_path, query="q")
    assert "TRINAXAI_AGENT_NETWORK" in result and result.startswith("[tool_status=degraded;")
    assert "TRINAXAI_AGENT_NETWORK" in (TOOLS["web_search"].precheck({"query": "q"}) or "")


# ------------------------------------------------------------------------------- web_fetch


def test_web_fetch_returns_page_text(monkeypatch, tmp_path: Path) -> None:
    seen: list[tuple[str, int]] = []

    def fake_fetch(url: str, *, max_chars: int) -> dict[str, Any]:
        seen.append((url, max_chars))
        return {"url": url, "content_type": "text/html", "text": "Readable page", "truncated": False}

    monkeypatch.setattr(web, "fetch_url", fake_fetch)
    result = TOOLS["web_fetch"].handler(tmp_path, url=" https://example.com/doc ", max_chars="5000")
    assert seen == [("https://example.com/doc", 5000)]
    assert "Fetched: https://example.com/doc" in result and "Readable page" in result
    monkeypatch.setattr(web, "fetch_url", fake_fetch)
    TOOLS["web_fetch"].handler(tmp_path, url="https://example.com/doc", max_chars="lots")
    assert seen[-1][1] == web.FETCH_DEFAULT_CHARS


def test_web_fetch_reports_guard_failures_without_crashing(monkeypatch, tmp_path: Path) -> None:
    def blocked(url: str, *, max_chars: int) -> dict[str, Any]:
        raise web.WebFetchError("local and private network addresses are blocked")

    monkeypatch.setattr(web, "fetch_url", blocked)
    result = TOOLS["web_fetch"].handler(tmp_path, url="http://127.0.0.1/")
    assert result.startswith("[tool_status=degraded;") and "blocked" in result
    assert "must not be empty" in TOOLS["web_fetch"].handler(tmp_path, url="  ")


def test_web_fetch_precheck_rejects_what_can_never_work(monkeypatch) -> None:
    check = TOOLS["web_fetch"].precheck
    assert check({"url": "https://example.com"}) is None
    assert "http" in (check({"url": "file:///etc/passwd"}) or "")
    assert "http" in (check({"url": ""}) or "")
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    assert "TRINAXAI_AGENT_NETWORK" in (check({"url": "https://example.com"}) or "")


def test_web_fetch_is_refused_when_the_network_policy_is_off(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    monkeypatch.setattr(web, "fetch_url", lambda *a, **k: pytest.fail("must not fetch"))
    assert "TRINAXAI_AGENT_NETWORK" in TOOLS["web_fetch"].handler(tmp_path, url="https://example.com")


# ----------------------------------------------------------------- approval flow (engine)


def _engine(tmp_path: Path, confirm: Any) -> AgentEngine:
    return AgentEngine(model="m", workspace_root=tmp_path, on_confirm=confirm)


def _call(name: str, **arguments: Any) -> dict[str, Any]:
    return {"function": {"name": name, "arguments": arguments}}


def test_network_actions_ask_for_approval_and_stop_when_denied(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(web, "fetch_url", lambda *a, **k: pytest.fail("denied calls must not run"))
    asked: list[tuple[str, bool]] = []

    def deny(tool: Tool, args: dict[str, Any]) -> bool:
        asked.append((tool.name, agent_tools.tool_uses_network(tool, args)))
        return False

    engine = _engine(tmp_path, deny)
    for call in (
        _call("web_fetch", url="https://example.com"),
        _call("web_search", query="pytest docs"),
        _call("run_command", command="npm install left-pad"),
    ):
        assert "denied by user" in engine._execute_call(call)
        engine._last_call_key = None
    assert asked == [("web_fetch", True), ("web_search", True), ("run_command", True)]


def test_yolo_runs_network_actions_without_asking(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        web,
        "fetch_url",
        lambda url, *, max_chars: {"url": url, "content_type": "text/plain", "text": "ok", "truncated": False},
    )
    engine = _engine(tmp_path, None)  # no confirm callback: what --yolo does on the host
    assert "Fetched: https://example.com" in engine._execute_call(_call("web_fetch", url="https://example.com"))


def test_network_off_refuses_before_any_prompt(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    engine = _engine(tmp_path, lambda *_: pytest.fail("the user must not be asked about a refused action"))
    for call in (
        _call("web_fetch", url="https://example.com"),
        _call("web_search", query="q"),
        _call("run_command", command="curl https://example.com"),
        _call("run_command", command="echo hi", network=True),
    ):
        result = engine._execute_call(call)
        assert "TRINAXAI_AGENT_NETWORK" in result, result
        engine._last_call_key = None


def test_ordinary_commands_keep_asking_and_stay_offline(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")  # the old behaviour is unaffected by the policy
    seen: dict[str, Any] = {}

    def fake_run(root: Path, command: str, **kwargs: Any) -> str:
        seen.update(kwargs)
        return "[exit 0; sandboxed, network=off]\nok"

    tool = Tool(**{**TOOLS["run_command"].__dict__, "handler": fake_run})
    engine = AgentEngine(model="m", workspace_root=tmp_path, tools=(tool,), on_confirm=lambda t, a: True)
    assert "network=off" in engine._execute_call(_call("run_command", command="ls"))


# ------------------------------------------------------------------- run_command handler


class _Recorder:
    def __init__(self) -> None:
        self.networks: list[bool] = []


def _fake_sandbox(monkeypatch, recorder: _Recorder) -> None:
    from contextlib import contextmanager

    @contextmanager
    def sandbox(root: Path, command: str, network: bool = False):
        recorder.networks.append(network)
        yield ["sandbox", "net" if network else "offline"]

    monkeypatch.setattr(agent_tools, "_command_sandbox", sandbox)
    monkeypatch.setattr(agent_tools, "_run_process", lambda argv, **_kw: (0, " ".join(argv) + "\n", ""))
    monkeypatch.setattr(agent_tools, "_git_guard_snapshot", lambda root: None)


def test_run_command_without_network_keeps_the_offline_sandbox(monkeypatch, tmp_path: Path) -> None:
    recorder = _Recorder()
    _fake_sandbox(monkeypatch, recorder)
    result = agent_tools._run_command(tmp_path, "echo hi")
    assert recorder.networks == [False]
    assert result.startswith("[exit 0; sandboxed, network=off]") and "offline" in result


def test_run_command_runs_with_network_when_the_command_or_the_flag_asks(monkeypatch, tmp_path: Path) -> None:
    recorder = _Recorder()
    _fake_sandbox(monkeypatch, recorder)
    detected = agent_tools._run_command(tmp_path, "npm install left-pad")
    flagged = agent_tools._run_command(tmp_path, "python fetch.py", network=True)
    assert recorder.networks == [True, True]
    assert detected.startswith("[exit 0; sandboxed, network=on]") and "net" in detected
    assert flagged.startswith("[exit 0; sandboxed, network=on]")


def test_run_command_refuses_network_from_a_paired_device(monkeypatch, tmp_path: Path) -> None:
    recorder = _Recorder()
    _fake_sandbox(monkeypatch, recorder)
    result = agent_tools._run_command(tmp_path, "npm install left-pad", allow_network=False)
    assert "computer that hosts TrinaxAI" in result and recorder.networks == []
    # a command that needs no network still runs for that device
    assert agent_tools._run_command(tmp_path, "ls", allow_network=False).startswith("[exit 0")


def test_run_command_refuses_network_when_the_policy_is_off(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TRINAXAI_AGENT_NETWORK", "off")
    recorder = _Recorder()
    _fake_sandbox(monkeypatch, recorder)
    result = agent_tools._run_command(tmp_path, "curl https://example.com")
    assert "TRINAXAI_AGENT_NETWORK" in result and recorder.networks == []


def test_unsandboxed_opt_in_still_reports_itself(monkeypatch, tmp_path: Path) -> None:
    from contextlib import contextmanager

    @contextmanager
    def no_sandbox(root: Path, command: str, network: bool = False):
        yield None

    monkeypatch.setattr(agent_tools, "_command_sandbox", no_sandbox)
    monkeypatch.setenv("TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS", "1")
    monkeypatch.setattr(agent_tools, "_run_process", lambda argv, **_kw: (0, "ok\n", ""))
    assert agent_tools._run_command(tmp_path, "npm install").startswith("[exit 0; UNSANDBOXED opt-in]")


# --------------------------------------------------------------------------- bubblewrap


@pytest.fixture
def fake_bwrap(monkeypatch):
    if os.name != "posix":
        pytest.skip("the Linux bubblewrap sandbox only exists on POSIX hosts")
    monkeypatch.setattr(agent_tools.shutil, "which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda path: True if str(path) == "/proc/self/ns/user" else real_exists(path))


def test_bubblewrap_has_no_network_by_default(fake_bwrap, tmp_path: Path) -> None:
    argv = agent_tools._bubblewrap_argv(tmp_path, "true")
    assert argv is not None
    assert "--unshare-all" in argv and "--share-net" not in argv
    assert "PIP_NO_INDEX" in argv and "npm_config_offline" in argv
    assert not any(str(item).startswith("/etc/resolv") for item in argv)


def test_bubblewrap_shares_the_network_when_asked(fake_bwrap, monkeypatch, tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    for name in ("resolv.conf", "hosts", "nsswitch.conf"):
        (etc / name).write_text("x", encoding="utf-8")
    (etc / "ssl").mkdir()
    monkeypatch.setattr(
        agent_tools,
        "_BWRAP_NETWORK_ETC",
        tuple(str(etc / n) for n in ("resolv.conf", "hosts", "nsswitch.conf", "ssl", "missing")),
    )
    argv = agent_tools._bubblewrap_argv(tmp_path, "npm install", network=True)
    assert argv is not None
    assert argv.index("--unshare-all") < argv.index("--share-net") < argv.index("--clearenv")
    for name in ("resolv.conf", "hosts", "nsswitch.conf", "ssl"):
        path = str(etc / name)
        index = argv.index(path)
        assert argv[index - 1] == "--ro-bind" and argv[index + 1] == path
    assert str(etc / "missing") not in argv
    # package managers must be allowed to reach their registries
    assert "PIP_NO_INDEX" not in argv and "npm_config_offline" not in argv
    assert argv[-3:] == ["/bin/sh", "-lc", "npm install"]


# ---------------------------------------------------------------------------- Seatbelt


def _profile(argv: list[str]) -> str:
    return argv[argv.index("-p") + 1]


def _environment(argv: list[str]) -> list[str]:
    return argv[2 : argv.index("/usr/bin/sandbox-exec")]


def test_seatbelt_profile_denies_the_network_by_default(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(agent_tools, "_seatbelt_usable", lambda: True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    argv = agent_tools._seatbelt_argv(tmp_path / "ws", "true", scratch)
    assert argv is not None
    assert "(deny network*)" in _profile(argv) and "network-outbound" not in _profile(argv)
    assert "PIP_NO_INDEX=1" in _environment(argv) and "npm_config_offline=true" in _environment(argv)


def test_seatbelt_profile_opens_the_network_but_not_loopback_when_asked(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(agent_tools, "_seatbelt_usable", lambda: True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    argv = agent_tools._seatbelt_argv(tmp_path / "ws", "npm install", scratch, network=True)
    assert argv is not None
    profile = _profile(argv)
    # the base still denies everything; the network rules come after it so they take precedence
    assert profile.index("(deny network*)") < profile.index("(allow network-outbound")
    assert "localhost:*" in profile and profile.index("(allow network-outbound") < profile.rindex("localhost:*")
    assert profile.count("(allow file-write*") == 1  # writes stay confined to the workspace and scratch
    assert argv[-3:] == ["/bin/sh", "-c", "npm install"]
    environment = _environment(argv)
    assert not any(item.startswith(("PIP_NO_INDEX=", "npm_config_offline=")) for item in environment)
    assert f"HOME={scratch.resolve() / 'home'}" in environment  # caches stay in the per-command scratch


def test_command_sandbox_passes_the_network_flag_only_when_set(monkeypatch, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(agent_tools, "_bubblewrap_argv", lambda *a, **k: seen.append({"bwrap": k}) or ["bwrap"])
    with agent_tools._command_sandbox(tmp_path, "true") as argv:
        assert argv == ["bwrap"]
    with agent_tools._command_sandbox(tmp_path, "true", network=True) as argv:
        assert argv == ["bwrap"]
    assert seen == [{"bwrap": {}}, {"bwrap": {"network": True}}]

    monkeypatch.setattr(agent_tools, "_bubblewrap_argv", lambda *a, **k: None)
    monkeypatch.setattr(agent_tools, "_seatbelt_usable", lambda: True)
    monkeypatch.setattr(agent_tools, "_seatbelt_argv", lambda *a, **k: seen.append({"seatbelt": k}) or ["sandbox-exec"])
    with agent_tools._command_sandbox(tmp_path, "true"):
        pass
    with agent_tools._command_sandbox(tmp_path, "true", network=True):
        pass
    assert seen[2:] == [{"seatbelt": {}}, {"seatbelt": {"network": True}}]


# ------------------------------------------------------------------ real Seatbelt (macOS only)

needs_macos_sandbox = pytest.mark.skipif(
    not agent_tools._seatbelt_usable(), reason="the macOS Seatbelt sandbox is not available on this host"
)


@needs_macos_sandbox
def test_real_seatbelt_network_profile_stays_confined(tmp_path: Path) -> None:
    """With network allowed the filesystem confinement and the loopback block must still hold."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    workspace = tmp_path / "ws"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    try:
        escape = agent_tools._run_command(
            workspace, f"echo leaked > {outside}/x.txt; echo rc=$?; ls {Path.home()} 2>&1", network=True
        )
        assert "network=on" in escape and "rc=1" in escape and not (outside / "x.txt").exists()
        assert "Operation not permitted" in escape
        python = agent_tools.shutil.which("python3")
        if python:
            reach = agent_tools._run_command(
                workspace,
                f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {port}), timeout=3)\"; echo rc=$?",
                network=True,
            )
            assert "rc=0" not in reach, f"the host's loopback services must stay unreachable: {reach}"
        # The networkless sandbox (what every non-network command still gets) cannot reach the internet.
        with agent_tools._command_sandbox(workspace.resolve(), "curl -sS --max-time 5 https://example.com") as argv:
            code, _out, _err = agent_tools._run_process(argv, cwd=workspace.resolve(), kill_group=True)
        assert code != 0
    finally:
        listener.close()


# -------------------------------------------------------------------------------- prompt


def test_system_prompt_tells_the_model_about_network_access(tmp_path: Path) -> None:
    prompt = default_system_prompt(tmp_path)
    lowered = prompt.lower()
    assert "no network or credentials" not in lowered
    for needle in ("without network access by default", "web_search", "web_fetch", "network=true", "approval"):
        assert needle in lowered
