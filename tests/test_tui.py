from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

from trinaxai_agent import Tool
from trinaxai_agent.engine import AgentCancelled
from trinaxai_cli.agent_ui import MODE_ACCEPT_EDITS, MODE_DEFAULT, MODE_PLAN, MODE_YOLO, ApprovalPolicy
from trinaxai_cli.app import _build_parser
from trinaxai_cli.commands import agent as agent_cmd
from trinaxai_cli.commands import agent_repl, chat, chat_slash
from trinaxai_cli.commands.chat_state import ChatState
from trinaxai_cli.config import CLIConfig
from trinaxai_cli.session import Session


class _FakeTTY:
    def __init__(self, tty: bool = True, broken: bool = False) -> None:
        self._tty = tty
        self._broken = broken

    def isatty(self) -> bool:
        if self._broken:
            raise OSError("bad fd")
        return self._tty


class _FakeStreamResponse:
    status_code = 200

    def __init__(self, lines: list[str], *, delay: float = 0.0) -> None:
        self.lines = lines
        self.delay = delay
        self.closed = False

    def __enter__(self) -> "_FakeStreamResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def iter_lines(self) -> Iterator[str]:
        for line in self.lines:
            if self.closed:
                break
            if self.delay:
                time.sleep(self.delay)
            yield line


class _FakeChatClient:
    def __init__(self, response: _FakeStreamResponse) -> None:
        self.response = response
        self.payloads: list[dict[str, Any]] = []
        self.collections = [{"id": "default", "name": "Default"}]
        self.models = [{"name": "qwen3.5:4b"}]

    def ensure_reachable(self) -> None:
        return None

    def stream_ollama(self, _base_url: str, body: dict[str, Any], *, timeout: float = 900.0) -> _FakeStreamResponse:
        self.payloads.append(body)
        return self.response

    def memory_context(self, _query: str) -> list[dict[str, Any]]:
        return []

    def list_collections(self) -> list[dict[str, Any]]:
        return self.collections

    def list_ollama_models(self, _base_url: str) -> list[dict[str, Any]]:
        return self.models

    def list_memories(self) -> list[dict[str, Any]]:
        return []

    def watch_status(self) -> dict[str, Any]:
        return {"running": False, "watching": []}


class _FakeAgentEngine:
    def __init__(
        self,
        workspace: Path,
        *,
        policy: ApprovalPolicy | None = None,
        behavior: Any = None,
    ) -> None:
        self.model = "qwen3.5:4b"
        self.workspace_root = workspace
        self.num_ctx = 8192
        self.usage = {"prompt": 10, "completion": 20, "requests": 1}
        self.completion_status = "complete"
        self.policy = policy or ApprovalPolicy()
        self.todos = SimpleNamespace(items=[])
        self.project_files: list[str] = []
        self.tools = (
            Tool(
                name="read_file",
                description="Read a file.",
                parameters={"type": "object", "properties": {}},
                handler=lambda *_a, **_kw: "ok",
                dangerous=False,
            ),
            Tool(
                name="write_file",
                description="Write a file.",
                parameters={"type": "object", "properties": {}},
                handler=lambda *_a, **_kw: "ok",
                dangerous=True,
            ),
        )
        self.on_tool_start: Any = None
        self.on_tool_result: Any = None
        self.on_token: Any = None
        self.on_confirm: Any = None
        self.should_cancel: Any = None
        self.cancelled = False
        self._behavior = behavior

    def cancel(self) -> None:
        self.cancelled = True

    def estimate_context_tokens(self, messages: list[dict[str, Any]]) -> int:
        return sum(len(str(m.get("content") or "")) for m in messages) // 4

    def run(self, messages: list[dict[str, Any]]) -> str:
        if self._behavior is not None:
            return self._behavior(self, messages)
        if self.on_token:
            self.on_token("Agent **done**.")
        messages.append({"role": "assistant", "content": "Agent **done**."})
        return "Agent **done**."


# ------------------------------------------------------------ entry & classic


def test_should_use_tui_requires_tty_non_dumb_and_no_classic() -> None:
    from trinaxai_cli.tui import should_use_tui

    args = SimpleNamespace(classic=False)
    assert should_use_tui(args, stdin=_FakeTTY(True), stdout=_FakeTTY(True), environ={"TERM": "xterm-256color"}) is True
    assert should_use_tui(args, stdin=_FakeTTY(False), stdout=_FakeTTY(True), environ={"TERM": "xterm"}) is False
    assert should_use_tui(args, stdin=_FakeTTY(True), stdout=_FakeTTY(False), environ={"TERM": "xterm"}) is False
    assert should_use_tui(args, stdin=_FakeTTY(True), stdout=_FakeTTY(True), environ={"TERM": "dumb"}) is False
    assert should_use_tui(args, stdin=_FakeTTY(broken=True), stdout=_FakeTTY(True), environ={"TERM": "xterm"}) is False
    assert (
        should_use_tui(
            SimpleNamespace(classic=True), stdin=_FakeTTY(True), stdout=_FakeTTY(True), environ={"TERM": "xterm"}
        )
        is False
    )


def test_parser_exposes_classic_flag_on_chat_and_agent_and_keeps_no_args_default() -> None:
    parser = _build_parser("en")
    default_args = parser.parse_args([])
    assert default_args.command is None

    chat_args = parser.parse_args(["chat", "--classic"])
    agent_args = parser.parse_args(["agent", "--classic"])
    assert chat_args.classic is True
    assert agent_args.classic is True
    assert parser.parse_args(["chat"]).classic is False
    assert parser.parse_args(["agent"]).classic is False

    chat_help_es = _build_parser("es")._subparsers._group_actions[0].choices["chat"].format_help()
    agent_help_es = _build_parser("es")._subparsers._group_actions[0].choices["agent"].format_help()
    assert "--classic" in chat_help_es
    assert "--classic" in agent_help_es
    assert "REPL clásico" in chat_help_es
    assert "REPL clásico" in agent_help_es


def test_chat_classic_and_non_tty_paths_are_unchanged(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    tui_calls: list[Any] = []
    monkeypatch.setattr("trinaxai_cli.tui.run_chat_tui", lambda *a, **kw: tui_calls.append((a, kw)) or 0)

    class ClassicUI:
        language = "en"

        def __init__(self) -> None:
            self.infos: list[str] = []

        def clear(self) -> None:
            pass

        def set_title(self, _t: str) -> None:
            pass

        def reset_title(self) -> None:
            pass

        def banner(self) -> None:
            pass

        def panel(self, *_a: Any, **_kw: Any) -> None:
            pass

        def print(self, *_a: Any, **_kw: Any) -> None:
            pass

        def info(self, msg: str) -> None:
            self.infos.append(msg)

        def chat_prompt(self, *_a: Any, **_kw: Any) -> str:
            return "/exit"

    # 1. --classic forces classic REPL even on a real TTY
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdin", _FakeTTY(True))
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdout", _FakeTTY(True))
    monkeypatch.setenv("TERM", "xterm-256color")
    ui_classic = ClassicUI()
    args_classic = SimpleNamespace(
        prompt=None,
        file=None,
        session="s-classic",
        collections=None,
        engine=None,
        workspace=str(tmp_path),
        thinking=None,
        classic=True,
        invocation_cwd=str(tmp_path),
    )
    assert chat.run(args_classic, _FakeChatClient(_FakeStreamResponse([])), ui_classic, CLIConfig()) == 0
    assert tui_calls == []
    assert any("bye." in line for line in ui_classic.infos)

    # 2. non-TTY keeps classic REPL unchanged
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdin", _FakeTTY(False))
    ui_nontty = ClassicUI()
    args_nontty = SimpleNamespace(**{**vars(args_classic), "classic": False, "session": "s-nontty"})
    assert chat.run(args_nontty, _FakeChatClient(_FakeStreamResponse([])), ui_nontty, CLIConfig()) == 0
    assert tui_calls == []
    assert any("bye." in line for line in ui_nontty.infos)

    # 3. TTY + no --classic invokes TUI
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdin", _FakeTTY(True))
    assert chat.run(args_nontty, _FakeChatClient(_FakeStreamResponse([])), ClassicUI(), CLIConfig()) == 0
    assert len(tui_calls) == 1


def test_agent_tui_entry_honors_classic_and_tty(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    tui_calls: list[Any] = []
    repl_calls: list[Any] = []
    monkeypatch.setattr("trinaxai_cli.tui.run_agent_tui", lambda *a, **kw: tui_calls.append(a) or 0)
    monkeypatch.setattr(agent_repl, "run_repl", lambda *a, **kw: repl_calls.append(a) or 0)
    monkeypatch.setattr(agent_cmd, "_build_engine", lambda *_a, **_kw: _FakeAgentEngine(tmp_path))

    ui = SimpleNamespace(language="en", failure=lambda *_a: None)
    base = dict(
        task=[],
        prompt=None,
        workspace=str(tmp_path),
        model=None,
        session="a-1",
        max_steps=5,
        yolo=False,
        permission_mode="default",
        output_format="text",
        continue_last=False,
        resume=None,
        read_stdin=False,
        invocation_cwd=str(tmp_path),
    )

    monkeypatch.setattr("trinaxai_cli.tui.sys.stdin", _FakeTTY(True))
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdout", _FakeTTY(True))
    monkeypatch.setenv("TERM", "xterm-256color")

    # --classic -> classic repl
    assert agent_cmd.run(SimpleNamespace(**base, classic=True), None, ui, CLIConfig()) == 0
    assert len(repl_calls) == 1 and len(tui_calls) == 0

    # non-TTY -> classic repl
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdout", _FakeTTY(False))
    assert agent_cmd.run(SimpleNamespace(**base, classic=False), None, ui, CLIConfig()) == 0
    assert len(repl_calls) == 2 and len(tui_calls) == 0

    # TTY + no --classic -> TUI
    monkeypatch.setattr("trinaxai_cli.tui.sys.stdout", _FakeTTY(True))
    assert agent_cmd.run(SimpleNamespace(**base, classic=False), None, ui, CLIConfig()) == 0
    assert len(tui_calls) == 1


# ------------------------------------------------------------ TUI pilot tests


def test_tui_chat_streams_message_into_transcript(tmp_path: Path) -> None:
    from trinaxai_cli.tui.app import TrinaxTUIApp
    from trinaxai_cli.tui.widgets import MessageBubble

    lines = [
        json.dumps({"message": {"content": "Hello "}, "done": False}),
        json.dumps({"message": {"content": "**TrinaxAI**!"}, "done": True}),
    ]
    client = _FakeChatClient(_FakeStreamResponse(lines))
    state = ChatState(engine="ollama", model="qwen3.5:4b", workspace=str(tmp_path))

    async def scenario() -> None:
        with Session("chat-stream", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="chat",
                client=client,
                config=CLIConfig(),
                session=session,
                session_name="chat-stream",
                messages=[],
                chat_state=state,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                composer = app.query_one("#composer")
                composer.text = "Say hello"
                await pilot.press("enter")
                for _ in range(40):
                    await pilot.pause(0.02)
                    if not app.is_running_turn and len(app.messages) >= 2:
                        break
                assert len(app.messages) == 2
                assert app.messages[0]["content"] == "Say hello"
                assert "Hello **TrinaxAI**!" in app.messages[1]["content"]
                bubbles = list(app.query(MessageBubble))
                assert any("Hello **TrinaxAI**!" in b.content_text for b in bubbles)

    asyncio.run(scenario())


def test_tui_tool_call_block_renders_and_expands(tmp_path: Path) -> None:
    from trinaxai_cli.tui.app import TrinaxTUIApp
    from trinaxai_cli.tui.widgets import ToolCallBlock

    def run_with_tools(engine: _FakeAgentEngine, messages: list[dict[str, Any]]) -> str:
        read_tool = engine.tools[0]
        unknown_tool = Tool(
            name="web_fetch",
            description="Fetch URL.",
            parameters={"type": "object", "properties": {}},
            handler=lambda *_a, **_kw: "ok",
            dangerous=False,
            external=True,
        )
        engine.on_tool_start(read_tool, {"path": "app.py"})
        engine.on_tool_result(read_tool, "lines=1-2/2\nprint('hi')\nprint('bye')")
        engine.on_tool_start(unknown_tool, {"url": "https://example.com"})
        engine.on_tool_result(unknown_tool, "Title: Example\nBody line 2")
        engine.on_token("Checked both.")
        messages.append({"role": "assistant", "content": "Checked both."})
        return "Checked both."

    engine = _FakeAgentEngine(tmp_path, behavior=run_with_tools)

    async def scenario() -> None:
        with Session("agent-tools", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="agent",
                client=None,
                config=CLIConfig(),
                session=session,
                session_name="agent-tools",
                messages=[],
                engine=engine,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                app.query_one("#composer").text = "inspect"
                await pilot.press("enter")
                for _ in range(40):
                    await pilot.pause(0.02)
                    if not app.is_running_turn and len(list(app.query(ToolCallBlock))) >= 2:
                        break
                blocks = list(app.query(ToolCallBlock))
                assert len(blocks) == 2
                assert "● read_file(app.py)" in blocks[0].header_text
                assert "⎿ Read 2 lines" in blocks[0].preview_text
                assert blocks[0].is_expanded is False
                blocks[0].toggle_expanded()
                await pilot.pause(0.02)
                assert blocks[0].is_expanded is True
                assert "print('hi')" in blocks[0].raw_result
                # Unknown/new tool renders generically
                assert "web_fetch" in blocks[1].header_text
                assert "https://example.com" in blocks[1].header_text

    asyncio.run(scenario())


def test_tui_approval_modal_returns_allow_session_reject_and_custom_kind(tmp_path: Path) -> None:
    from textual.app import App

    from trinaxai_cli.tui.modals import ApprovalModal

    edit_tool = Tool(
        name="write_file",
        description="Write file.",
        parameters={"type": "object", "properties": {}},
        handler=lambda *_a, **_kw: "ok",
        dangerous=True,
    )
    network_tool = SimpleNamespace(
        name="web_fetch",
        description="Fetch a web page.",
        dangerous=True,
        external=True,
        approval_kind="network",
    )

    class HostApp(App[None]):
        pass

    async def scenario() -> None:
        policy = ApprovalPolicy(mode=MODE_DEFAULT)
        results: list[str] = []

        app = HostApp()
        async with app.run_test(size=(100, 30)) as pilot:
            # 1. Allow once (y)
            app.push_screen(
                ApprovalModal(edit_tool, {"path": "a.py", "content": "x = 1\n"}, policy, workspace_root=tmp_path),
                callback=results.append,
            )
            await pilot.pause(0.05)
            await pilot.press("y")
            await pilot.pause(0.05)
            assert results[-1] == "yes"
            assert policy.mode == MODE_DEFAULT

            # 2. Allow for session (a) on edit tool -> policy.remember sets accept-edits
            app.push_screen(
                ApprovalModal(edit_tool, {"path": "a.py", "content": "x = 2\n"}, policy, workspace_root=tmp_path),
                callback=results.append,
            )
            await pilot.pause(0.05)
            await pilot.press("a")
            await pilot.pause(0.05)
            assert results[-1] == "always"
            policy.remember(edit_tool, {"path": "a.py", "content": "x = 2\n"})
            assert policy.mode == MODE_ACCEPT_EDITS

            # 3. Custom approval kind ("network") + reject via Esc
            app.push_screen(
                ApprovalModal(network_tool, {"url": "https://example.com"}, policy, workspace_root=tmp_path),
                callback=results.append,
            )
            await pilot.pause(0.05)
            modal = app.screen
            assert isinstance(modal, ApprovalModal)
            assert "network" in modal.kind_label.lower()
            await pilot.press("escape")
            await pilot.pause(0.05)
            assert results[-1] == "no"

    asyncio.run(scenario())


def test_tui_shift_tab_cycles_modes_with_policy_rules(tmp_path: Path) -> None:
    from trinaxai_cli.tui.app import TrinaxTUIApp

    engine = _FakeAgentEngine(tmp_path, policy=ApprovalPolicy(mode=MODE_DEFAULT))

    async def scenario() -> None:
        with Session("agent-modes", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="agent",
                client=None,
                config=CLIConfig(),
                session=session,
                session_name="agent-modes",
                messages=[],
                engine=engine,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                assert app.policy.mode == MODE_DEFAULT
                await pilot.press("shift+tab")
                await pilot.pause(0.02)
                assert app.policy.mode == MODE_ACCEPT_EDITS
                await pilot.press("shift+tab")
                await pilot.pause(0.02)
                assert app.policy.mode == MODE_PLAN
                await pilot.press("shift+tab")
                await pilot.pause(0.02)
                # Matches agent_repl / ApprovalPolicy: never lands on yolo via Shift+Tab
                assert app.policy.mode == MODE_DEFAULT

                # Starting in yolo, Shift+Tab steps back to default
                app.policy.mode = MODE_YOLO
                await pilot.press("shift+tab")
                await pilot.pause(0.02)
                assert app.policy.mode == MODE_DEFAULT

    asyncio.run(scenario())


def test_tui_slash_palette_lists_existing_commands_and_filters(tmp_path: Path) -> None:
    from trinaxai_cli.tui.app import TrinaxTUIApp

    async def scenario() -> None:
        with Session("chat-slash", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="chat",
                client=_FakeChatClient(_FakeStreamResponse([])),
                config=CLIConfig(),
                session=session,
                session_name="chat-slash",
                messages=[],
                chat_state=ChatState(workspace=str(tmp_path)),
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                composer = app.query_one("#composer")
                composer.text = "/"
                await pilot.pause(0.05)
                palette = app.query_one("#completion-list")
                assert palette.display is True
                displayed = [str(opt.prompt) for opt in palette._options]
                # Every canonical slash command from chat_slash.SLASH_COMMANDS is listed
                for cmd in chat_slash.SLASH_COMMANDS:
                    assert any(cmd.canonical_name in item for item in displayed)

                composer.text = "/yo"
                await pilot.pause(0.05)
                filtered = [str(opt.prompt) for opt in palette._options]
                assert len(filtered) == 1 and "/yolo" in filtered[0]

    asyncio.run(scenario())


def test_tui_at_completion_lists_workspace_files_and_respects_gitignore(tmp_path: Path) -> None:
    from trinaxai_cli.tui.app import TrinaxTUIApp

    (tmp_path / ".gitignore").write_text("ignored.log\nsecret_dir/\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("print(1)\n", encoding="utf-8")
    (tmp_path / "ignored.log").write_text("skip\n", encoding="utf-8")
    (tmp_path / "secret_dir").mkdir()
    (tmp_path / "secret_dir" / "key.txt").write_text("skip\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "helper.py").write_text("x = 1\n", encoding="utf-8")

    engine = _FakeAgentEngine(tmp_path)

    async def scenario() -> None:
        with Session("agent-at", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="agent",
                client=None,
                config=CLIConfig(),
                session=session,
                session_name="agent-at",
                messages=[],
                engine=engine,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                composer = app.query_one("#composer")
                composer.text = "check @hel"
                composer.move_cursor((0, len("check @hel")))
                await pilot.pause(0.05)
                palette = app.query_one("#completion-list")
                assert palette.display is True
                displayed = [str(opt.prompt) for opt in palette._options]
                assert any("src/helper.py" in item for item in displayed)
                assert all("ignored.log" not in item for item in displayed)
                assert all("secret_dir" not in item for item in displayed)

                await pilot.press("tab")
                await pilot.pause(0.05)
                assert "@src/helper.py" in composer.text

    asyncio.run(scenario())


def test_tui_cancel_aborts_running_turn_and_double_ctrl_c_quits(tmp_path: Path) -> None:
    from trinaxai_cli.tui.app import TrinaxTUIApp

    started = threading.Event()

    def slow_run(engine: _FakeAgentEngine, _messages: list[dict[str, Any]]) -> str:
        started.set()
        for _ in range(100):
            if engine.should_cancel is not None and engine.should_cancel():
                raise AgentCancelled("cancelled")
            time.sleep(0.01)
        return "too late"

    engine = _FakeAgentEngine(tmp_path, behavior=slow_run)

    async def scenario() -> None:
        with Session("agent-cancel", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="agent",
                client=None,
                config=CLIConfig(),
                session=session,
                session_name="agent-cancel",
                messages=[],
                engine=engine,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                app.query_one("#composer").text = "slow task"
                await pilot.press("enter")
                assert await asyncio.to_thread(started.wait, 2.0)
                await pilot.press("escape")
                for _ in range(40):
                    await pilot.pause(0.02)
                    if not app.is_running_turn:
                        break
                assert engine.cancelled is True
                assert app.messages == []

                # Idle Ctrl+C once stays alive; twice exits
                await pilot.press("ctrl+c")
                await pilot.pause(0.02)
                assert app.is_running is True
                await pilot.press("ctrl+c")
                await pilot.pause(0.05)
                assert app.return_code == 0

    asyncio.run(scenario())


def test_header_shows_a_home_workspace_with_a_tilde(tmp_path, monkeypatch) -> None:
    from pathlib import Path
    from types import SimpleNamespace

    from trinaxai_cli.tui.app import TrinaxTUIApp

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    project = tmp_path / "Lighthouse"
    project.mkdir()
    app = SimpleNamespace(_workspace_path=lambda: project.resolve())
    assert TrinaxTUIApp._workspace_label(app) == "~/Lighthouse"
    app = SimpleNamespace(_workspace_path=lambda: Path("/opt").resolve())
    assert TrinaxTUIApp._workspace_label(app) == str(Path("/opt").resolve())
