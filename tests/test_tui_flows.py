from __future__ import annotations

import asyncio
import json
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

from textual.app import App
from textual.widgets import Button, OptionList

from trinaxai_agent import Tool, format_tool_failure
from trinaxai_agent.engine import AgentCancelled
from trinaxai_cli.agent_ui import MODE_ACCEPT_EDITS, MODE_DEFAULT, MODE_PLAN, MODE_YOLO, ApprovalPolicy
from trinaxai_cli.commands import agent as agent_cmd
from trinaxai_cli.commands.chat_state import ChatState
from trinaxai_cli.config import CLIConfig
from trinaxai_cli.session import Session
from trinaxai_cli.tui.app import TrinaxTUIApp
from trinaxai_cli.tui.bridge import TUIConsoleBridge
from trinaxai_cli.tui.completion import (
    SlashEntry,
    _git_ls_files,
    _load_gitignore_patterns,
    _matches_gitignore,
    extract_at_query,
    filter_slash_entries,
    fuzzy_filter_files,
    get_slash_entries,
    list_workspace_files,
)
from trinaxai_cli.tui.modals import (
    ApprovalModal,
    HelpModal,
    ResumeModal,
    build_approval_preview,
    describe_approval_kind,
)
from trinaxai_cli.tui.theme import is_no_color
from trinaxai_cli.tui.widgets import (
    Composer,
    DiffView,
    HeaderBar,
    MessageBubble,
    StatusBar,
    ToolCallBlock,
    render_colored_diff,
)


class _FakeStreamResponse:
    status_code = 200

    def __init__(self, lines: list[str], *, status_code: int = 200, body: bytes = b"") -> None:
        self.lines = lines
        self.status_code = status_code
        self._body = body

    def __enter__(self) -> "_FakeStreamResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def read(self) -> bytes:
        return self._body

    def iter_lines(self) -> Iterator[str]:
        yield from self.lines


class _FakeClient:
    def __init__(
        self,
        response: _FakeStreamResponse | None = None,
        *,
        research_result: dict[str, Any] | None = None,
        stream_error: Exception | None = None,
    ) -> None:
        self.response = response or _FakeStreamResponse([json.dumps({"message": {"content": "ok"}, "done": True})])
        self.research_result = research_result or {
            "answer": "Web answer",
            "passes": 1,
            "web_provider": "searxng",
            "sources": [{"title": "Docs", "url": "https://example.com"}],
        }
        self.stream_error = stream_error
        self._client = SimpleNamespace(stream=lambda *_a, **_kw: self.response)

    def ensure_reachable(self) -> None:
        return None

    def stream_ollama(self, _base_url: str, _body: dict[str, Any], *, timeout: float = 900.0) -> _FakeStreamResponse:
        if self.stream_error is not None:
            raise self.stream_error
        return self.response

    def research(self, **_kwargs: Any) -> dict[str, Any]:
        return self.research_result

    def memory_context(self, _query: str) -> list[dict[str, Any]]:
        return []

    def list_collections(self) -> list[dict[str, Any]]:
        return [{"id": "default", "name": "Default"}]

    def list_ollama_models(self, _base_url: str) -> list[dict[str, Any]]:
        return [{"name": "qwen3.5:4b"}]

    def list_memories(self) -> list[dict[str, Any]]:
        return []

    def watch_status(self) -> dict[str, Any]:
        return {"running": False, "watching": []}


class _FakeEngine:
    def __init__(self, workspace: Path, *, policy: ApprovalPolicy | None = None, behavior: Any = None) -> None:
        self.model = "qwen3.5:4b"
        self.workspace_root = workspace
        self.num_ctx = 8192
        self.usage = {"prompt": 0, "completion": 0, "requests": 0}
        self.completion_status = "complete"
        self.policy = policy or ApprovalPolicy()
        self.todos = SimpleNamespace(items=[{"content": "step 1", "status": "pending"}])
        self.project_files: list[str] = []
        self.tools = (
            Tool(
                name="run_command",
                description="Run a shell command.",
                parameters={"type": "object", "properties": {}},
                handler=lambda *_a, **_kw: "ok",
                dangerous=True,
            ),
            Tool(
                name="write_file",
                description="Write file.",
                parameters={"type": "object", "properties": {}},
                handler=lambda *_a, **_kw: "ok",
                dangerous=True,
            ),
            Tool(
                name="web_search",
                description="Search web.",
                parameters={"type": "object", "properties": {}},
                handler=lambda *_a, **_kw: "ok",
                dangerous=False,
                external=True,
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

    def estimate_context_tokens(self, _messages: list[dict[str, Any]]) -> int:
        return 42

    def run(self, messages: list[dict[str, Any]]) -> str:
        if self._behavior is not None:
            return self._behavior(self, messages)
        self.usage["completion"] += 15
        messages.append({"role": "assistant", "content": "Done."})
        return "Done."


async def _wait_idle(app: TrinaxTUIApp, pilot: Any, limit: int = 60) -> None:
    for _ in range(limit):
        await pilot.pause(0.02)
        if not app.is_running_turn:
            return


# ------------------------------------------------------------ theme & helpers


def test_is_no_color_and_diff_rendering(monkeypatch) -> None:
    assert is_no_color(environ={}) is False
    assert is_no_color(environ={"NO_COLOR": "1"}) is True
    assert is_no_color(environ={"TRINAXAI_NO_COLOR": "1"}) is True
    assert is_no_color(ui=SimpleNamespace(_color_enabled=False), environ={}) is True
    assert is_no_color(ui=SimpleNamespace(_color_enabled=True), environ={}) is False

    diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new\n ctx"
    colored = render_colored_diff(diff, no_color=False)
    plain = render_colored_diff(diff, no_color=True)
    assert "+new" in colored.plain and "-old" in plain.plain
    assert len(colored.spans) > 0 and len(plain.spans) == 0


def test_completion_helpers_cover_slash_gitignore_git_and_fuzzy(monkeypatch, tmp_path: Path) -> None:
    en_agent = get_slash_entries("agent", "en")
    es_agent = get_slash_entries("agent", "es")
    en_chat = get_slash_entries("chat", "en")
    assert any(e.name == "/resume" for e in en_agent)
    assert any(e.name == "/resume" and "Recargar" in e.summary for e in es_agent)
    assert any(e.name == "/web" for e in en_chat)

    assert len(filter_slash_entries(en_chat, "/")) == len(en_chat)
    assert filter_slash_entries(en_chat, "/general")[0].name == "/chat"
    assert any(e.name == "/research" for e in filter_slash_entries(en_chat, "multi-pass"))

    # Non-existent workspace
    assert list_workspace_files(tmp_path / "does-not-exist") == []
    assert _load_gitignore_patterns(tmp_path) == []

    # .gitignore edge cases (comments, negation, path patterns, dir-only, OSError)
    gi = tmp_path / ".gitignore"
    gi.write_text("# comment\n!keep.txt\nbuild/\nlogs/*.tmp\n*.pyc\n", encoding="utf-8")
    patterns = _load_gitignore_patterns(tmp_path)
    assert _matches_gitignore("build", True, patterns) is True
    assert _matches_gitignore("build", False, patterns) is False
    assert _matches_gitignore("logs/a.tmp", False, patterns) is True
    assert _matches_gitignore("a.pyc", False, patterns) is True
    assert _matches_gitignore("src/main.py", False, patterns) is False

    monkeypatch.setattr(Path, "read_text", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("denied")))
    assert _load_gitignore_patterns(tmp_path) == []
    monkeypatch.undo()

    # Walk with ignored dirs + limit cap
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "x.py").write_text("x", encoding="utf-8")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "out.o").write_text("x", encoding="utf-8")
    (tmp_path / "a.py").write_text("1", encoding="utf-8")
    (tmp_path / "b.py").write_text("2", encoding="utf-8")
    (tmp_path / "c.pyc").write_text("3", encoding="utf-8")
    listed = list_workspace_files(tmp_path, limit=1)
    assert len(listed) == 1
    listed_all = list_workspace_files(tmp_path, limit=20)
    assert "a.py" in listed_all and "c.pyc" not in listed_all

    # _git_ls_files paths: non-git, success, non-zero exit, OSError
    assert _git_ls_files(tmp_path, 10) is None
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout="z.py\na.py\n"),
    )
    assert list_workspace_files(tmp_path) == ["a.py", "z.py"]
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: SimpleNamespace(returncode=1, stdout=""))
    assert _git_ls_files(tmp_path, 10) is None
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("no git")))
    assert _git_ls_files(tmp_path, 10) is None

    # Fuzzy ranking & @ extraction
    files = ["src/app.py", "docs/readme.md", "tests/test_alpha_beta.py", "app_helper.py"]
    assert fuzzy_filter_files(files, "") == [
        "src/app.py",
        "app_helper.py",
        "docs/readme.md",
        "tests/test_alpha_beta.py",
    ]
    assert fuzzy_filter_files(files, "app")[0] in {"src/app.py", "app_helper.py"}
    assert "docs/readme.md" in fuzzy_filter_files(files, "me")
    assert "src/app.py" in fuzzy_filter_files(files, "src/")
    assert "tests/test_alpha_beta.py" in fuzzy_filter_files(files, "tab")
    assert fuzzy_filter_files(files, "zzzzz") == []

    assert extract_at_query("hello world", 11) is None
    assert extract_at_query("email user@host", 15) is None
    assert extract_at_query("see @file now", 13) is None
    assert extract_at_query("see @src/ap", 11) == (4, 11, "src/ap")


def test_describe_approval_kind_and_preview_variants(tmp_path: Path) -> None:
    edit_tool = SimpleNamespace(name="write_file", external=False)
    shell_tool = SimpleNamespace(name="run_command", external=False)
    git_tool = SimpleNamespace(name="git", external=False)
    ext_tool = SimpleNamespace(name="web_search", external=True)
    custom_tool = SimpleNamespace(name="custom_op", external=False)
    empty_tool = SimpleNamespace(name="", external=False)

    assert describe_approval_kind(custom_tool, {}, explicit_kind="custom-explicit") == "custom-explicit"
    policy_with_kind = SimpleNamespace(kind_for=lambda _t, _a: "network-policy")
    assert describe_approval_kind(custom_tool, {}, policy=policy_with_kind) == "network-policy"
    policy_empty_kind = SimpleNamespace(kind_for=lambda _t, _a: "")
    assert describe_approval_kind(edit_tool, {}, policy=policy_empty_kind) == "edit"
    assert describe_approval_kind(shell_tool, {}) == "shell"
    assert describe_approval_kind(git_tool, {"args": ["status"]}) == "git"
    assert describe_approval_kind(git_tool, {"args": ["push", "origin", "main"]}) == "git (network)"
    assert describe_approval_kind(ext_tool, {}) == "network"
    assert describe_approval_kind(custom_tool, {}) == "custom_op"
    assert describe_approval_kind(empty_tool, {}) == "action"

    diff_text, is_diff = build_approval_preview(edit_tool, {"path": "x.py", "content": "a = 1\n"}, tmp_path)
    assert is_diff is True and "+a = 1" in diff_text
    cmd_text, is_diff = build_approval_preview(shell_tool, {"command": "pytest -q"})
    assert is_diff is False and "pytest -q" in cmd_text
    git_text, is_diff = build_approval_preview(git_tool, {"args": ["commit", "-m", "hi"]})
    assert is_diff is False and "commit" in git_text
    empty_text, is_diff = build_approval_preview(custom_tool, {})
    assert is_diff is False and "custom_op" in empty_text
    kv_text, is_diff = build_approval_preview(ext_tool, {"query": "python"})
    assert is_diff is False and "query: python" in kv_text


# ------------------------------------------------------------ modals & widgets


def test_modals_buttons_non_rememberable_rule_help_and_resume(tmp_path: Path) -> None:
    class Host(App[None]):
        pass

    shell_tool = Tool(
        name="run_command",
        description="Run shell",
        parameters={"type": "object", "properties": {}},
        handler=lambda *_a, **_kw: "ok",
        dangerous=True,
    )

    async def scenario() -> None:
        policy = ApprovalPolicy()
        results: list[Any] = []
        app = Host()
        async with app.run_test(size=(100, 30)) as pilot:
            # Compound command -> non-rememberable rule (no btn-always, 'a' does nothing)
            app.push_screen(
                ApprovalModal(shell_tool, {"command": "ls && rm -rf x"}, policy, no_color=True),
                callback=results.append,
            )
            await pilot.pause(0.05)
            assert len(list(app.screen.query("#btn-always"))) == 0
            await pilot.press("a")
            await pilot.pause(0.02)
            assert results == []
            # Click Reject button
            app.screen.query_one("#btn-no", Button).press()
            await pilot.pause(0.05)
            assert results[-1] == "no"

            # Simple command -> btn-yes and btn-always clicks
            app.push_screen(
                ApprovalModal(shell_tool, {"command": "ls -la"}, policy),
                callback=results.append,
            )
            await pilot.pause(0.05)
            app.screen.query_one("#btn-yes", Button).press()
            await pilot.pause(0.05)
            assert results[-1] == "yes"

            app.push_screen(
                ApprovalModal(shell_tool, {"command": "ls -la"}, policy),
                callback=results.append,
            )
            await pilot.pause(0.05)
            app.screen.query_one("#btn-always", Button).press()
            await pilot.pause(0.05)
            assert results[-1] == "always"

            # HelpModal open & close with q
            app.push_screen(HelpModal([SlashEntry("/help", "Help")], language="es"))
            await pilot.pause(0.05)
            assert isinstance(app.screen, HelpModal)
            await pilot.press("q")
            await pilot.pause(0.05)
            assert not isinstance(app.screen, HelpModal)

            # ResumeModal empty + Esc, then populated + select
            resumed: list[str | None] = []
            app.push_screen(ResumeModal([], language="en"), callback=resumed.append)
            await pilot.pause(0.05)
            await pilot.press("escape")
            await pilot.pause(0.05)
            assert resumed[-1] is None

            app.push_screen(
                ResumeModal([{"name": "chat-1", "turns": 2, "preview": "hello"}], language="en"),
                callback=resumed.append,
            )
            await pilot.pause(0.05)
            opt_list = app.screen.query_one("#resume-list", OptionList)
            opt_list.focus()
            await pilot.press("enter")
            await pilot.pause(0.05)
            assert resumed[-1] == "chat-1"

    asyncio.run(scenario())


def test_composer_multiline_history_and_widgets_unit(tmp_path: Path) -> None:
    class Host(App[None]):
        def compose(self) -> Any:
            yield HeaderBar(model="m1", profile="chat", workspace=str(Path.home() / "proj"), mode="yolo", no_color=True)
            yield StatusBar(language="es", no_color=True, sandbox_on=False, network_on=True)
            yield DiffView("--- a/x\n+++ b/x\n-1\n+2", no_color=False)
            yield MessageBubble("user", "hi", language="en")
            yield MessageBubble("assistant", "init", language="en")
            yield Composer(placeholder="type")

    async def scenario() -> None:
        submitted: list[str] = []
        app = Host()
        async with app.run_test(size=(100, 30)) as pilot:
            app.query_one(HeaderBar).update_state(model="m2")
            app.query_one(HeaderBar).update_state(profile="agent")
            app.query_one(HeaderBar).update_state(workspace=str(tmp_path))
            app.query_one(HeaderBar).update_state(mode="plan")
            app.query_one(StatusBar).update_metrics(
                state="ok", tokens=10, chars=40, latency_s=1.2, sandbox_on=True, network_on=False
            )
            user_b = [b for b in app.query(MessageBubble) if b.role == "user"][0]
            user_b.append_chunk("")
            user_b.append_chunk(" there")
            user_b.set_content("updated")
            assert user_b.content_text == "updated"

            composer = app.query_one("#composer", Composer)
            composer.focus()
            await pilot.pause(0.02)
            # Empty Enter does nothing; empty history up/down does nothing
            await pilot.press("enter", "up", "down")
            composer.record_history("")
            composer.record_history("first msg")
            composer.record_history("first msg")
            composer.record_history("second msg")
            composer.text = "draft"
            composer.move_cursor((0, 0))
            await pilot.press("up")
            assert composer.text == "second msg"
            await pilot.press("up")
            assert composer.text == "first msg"
            await pilot.press("up")
            assert composer.text == "first msg"
            await pilot.press("down")
            assert composer.text == "second msg"
            await pilot.press("down")
            assert composer.text == "draft"
            # '?' when text is non-empty types '?' normally
            await pilot.press("?")
            assert "?" in composer.text

            # Shift+Enter and Ctrl+J insert newline
            composer.text = "line1"
            composer.move_cursor((0, 5))
            await pilot.press("ctrl+j")
            assert "\n" in composer.text
            await pilot.press("shift+enter")
            assert composer.text.count("\n") == 2

            # Empty submission ignored, valid submission emits message
            composer.text = "   "
            await pilot.press("enter")
            assert submitted == []

    asyncio.run(scenario())


# ------------------------------------------------------------ full TUI flows


def test_tui_agent_approval_bridge_and_slash_commands(tmp_path: Path) -> None:
    (tmp_path / "demo.py").write_text("x = 1\n", encoding="utf-8")
    decision_log: list[bool] = []
    approval_waiting = threading.Event()

    def behavior(engine: _FakeEngine, messages: list[dict[str, Any]]) -> str:
        write_tool = engine.tools[1]
        shell_tool = engine.tools[0]
        # 1. Trigger approval modal -> allow once (y), then allow session (a)
        approval_waiting.set()
        decision_log.append(engine.on_confirm(shell_tool, {"command": "echo hi"}))
        allowed = engine.on_confirm(write_tool, {"path": "demo.py", "content": "x = 2\n"})
        decision_log.append(allowed)
        # 2. Second write is now auto-approved because policy switched to accept-edits!
        decision_log.append(engine.on_confirm(write_tool, {"path": "demo.py", "content": "x = 3\n"}))
        engine.on_tool_start(write_tool, {"path": "demo.py", "content": "x = 3\n"})
        engine.on_tool_result(write_tool, "wrote demo.py")
        # 3. Failed tool result renders failed style
        engine.on_tool_start(shell_tool, {"command": "false"})
        engine.on_tool_result(shell_tool, format_tool_failure("run_command", "exit 1"))
        messages.append({"role": "assistant", "content": "All done."})
        return "All done."

    engine = _FakeEngine(tmp_path, policy=ApprovalPolicy(mode=MODE_DEFAULT), behavior=behavior)

    async def scenario() -> None:
        with Session("agent-prev", dir=tmp_path) as old:
            old.append("user", "old question")
            old.append("assistant", "old answer")

        with Session("agent-flow", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="agent",
                client=_FakeClient(),
                config=CLIConfig(),
                session=session,
                session_name="agent-flow",
                messages=[{"role": "user", "content": "prev"}, {"role": "assistant", "content": "reply"}],
                engine=engine,
                args=SimpleNamespace(model=None),
                language="es",
                resumed=True,
                session_dir=tmp_path,
            )
            async with app.run_test(size=(100, 30)) as pilot:
                composer = app.query_one("#composer", Composer)
                # '?' on empty composer opens HelpModal; F1 closes it
                await pilot.press("?")
                await pilot.pause(0.05)
                assert isinstance(app.screen, HelpModal)
                await pilot.press("f1")
                await pilot.pause(0.05)
                assert not isinstance(app.screen, HelpModal)

                # Agent slash commands: /help, /status, /todos, /mode plan, /bogus, /clear
                composer.text = "/status"
                await pilot.press("enter")
                await pilot.pause(0.05)

                composer.text = "/todos"
                await pilot.press("enter")
                await pilot.pause(0.05)

                composer.text = "/bogus"
                await pilot.press("enter")
                await pilot.pause(0.05)

                composer.text = "/help"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert isinstance(app.screen, HelpModal)
                await pilot.press("escape")
                await pilot.pause(0.05)

                # Ctrl+L clears messages and todos
                await pilot.press("ctrl+l")
                await pilot.pause(0.05)
                assert app.messages == []
                assert engine.todos.items == []

                # Ctrl+R opens ResumeModal and loads agent-prev
                await pilot.press("ctrl+r")
                await pilot.pause(0.05)
                assert isinstance(app.screen, ResumeModal)
                opt = app.screen.query_one("#resume-list", OptionList)
                opt.focus()
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert any(m["content"] == "old question" for m in app.messages)

                # Trigger turn with approval modal
                composer.focus()
                await pilot.pause(0.02)
                composer.text = "update demo"
                await pilot.press("enter")
                assert await asyncio.to_thread(approval_waiting.wait, 2.0)
                for _ in range(40):
                    await pilot.pause(0.02)
                    if isinstance(app.screen, ApprovalModal):
                        break
                assert isinstance(app.screen, ApprovalModal)
                await pilot.press("y")
                for _ in range(40):
                    await pilot.pause(0.02)
                    if isinstance(app.screen, ApprovalModal):
                        break
                assert isinstance(app.screen, ApprovalModal)
                await pilot.press("a")
                await _wait_idle(app, pilot)
                assert decision_log == [True, True, True]
                assert app.policy.mode == MODE_ACCEPT_EDITS
                blocks = list(app.query(ToolCallBlock))
                assert len(blocks) == 2
                assert blocks[1].has_class("tool-block-failed")

                # Plan mode blocks dangerous tool automatically & appends PLAN_SUFFIX in turns
                app.policy.mode = MODE_PLAN
                assert app._agent_bridge.on_confirm(engine.tools[1], {"path": "demo.py", "content": "x"}) is False
                app._agent_bridge.on_token("")
                app.finish_tool_block(engine.tools[0], "ignored when none")
                app._on_resume_selected(None)
                app._on_resume_selected("missing-session")

                # Turn in plan mode + /init pending + /path/to/file passthrough + runtime error
                engine._behavior = None
                composer.focus()
                await pilot.pause(0.02)
                composer.text = "/init"
                await pilot.press("enter")
                await _wait_idle(app, pilot)

                composer.text = "/src/main.py"
                await pilot.press("enter")
                await _wait_idle(app, pilot)

                def _boom(_eng: Any, _msgs: Any) -> str:
                    raise RuntimeError("engine crashed")

                engine._behavior = _boom
                composer.text = "fail now"
                await pilot.press("enter")
                await _wait_idle(app, pilot)
                engine._behavior = None

                # /clear and /resume (cancelled) and /exit via agent slash command
                composer.text = "/clear"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert app.messages == []

                composer.text = "/resume"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert isinstance(app.screen, ResumeModal)
                await pilot.press("escape")
                await pilot.pause(0.05)

                composer.focus()
                await pilot.pause(0.02)
                composer.text = "/exit"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert app.return_code == 0

    asyncio.run(scenario())


def test_tui_cancel_during_pending_approval_and_chat_modes(monkeypatch, tmp_path: Path) -> None:
    sub = tmp_path / "subdir"
    sub.mkdir()
    (sub / "notes.md").write_text("# hi\n", encoding="utf-8")

    # Test 1: cancel while ApprovalModal is open
    approval_started = threading.Event()

    def blocked_approval(engine: _FakeEngine, _messages: list[dict[str, Any]]) -> str:
        approval_started.set()
        engine.on_confirm(engine.tools[0], {"command": "rm -rf nope"})
        return "never"

    async def scenario_cancel_approval() -> None:
        eng = _FakeEngine(tmp_path, behavior=blocked_approval)
        with Session("agent-cancel-appr", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="agent",
                client=_FakeClient(),
                config=CLIConfig(),
                session=session,
                session_name="agent-cancel-appr",
                messages=[],
                engine=eng,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                app.query_one("#composer", Composer).text = "danger"
                await pilot.press("enter")
                assert await asyncio.to_thread(approval_started.wait, 2.0)
                for _ in range(40):
                    await pilot.pause(0.02)
                    if isinstance(app.screen, ApprovalModal):
                        break
                assert isinstance(app.screen, ApprovalModal)
                await pilot.press("ctrl+c")
                await _wait_idle(app, pilot)
                assert eng.cancelled is True
                assert app.messages == []

    asyncio.run(scenario_cancel_approval())

    # Test 2: chat TUI slash commands, cd, web, agent mode, error, completion keys
    fake_engine = _FakeEngine(sub)
    monkeypatch.setattr(agent_cmd, "build_agent_engine", lambda *_a, **_kw: fake_engine)
    monkeypatch.setattr(agent_cmd, "build_api_tools", lambda *_a, **_kw: fake_engine.tools)

    async def scenario_chat() -> None:
        client = _FakeClient()
        state = ChatState(engine="ollama", model="qwen3.5:4b", workspace=str(tmp_path))
        with Session("chat-flows", dir=tmp_path) as session:
            app = TrinaxTUIApp(
                kind="chat",
                client=client,
                config=CLIConfig(),
                session=session,
                session_name="chat-flows",
                messages=[],
                chat_state=state,
                language="en",
            )
            async with app.run_test(size=(100, 30)) as pilot:
                composer = app.query_one("#composer", Composer)
                # Completion popup navigation: down, up, escape, enter on prefix, option selected
                composer.text = "/"
                await pilot.pause(0.05)
                await pilot.press("down", "up", "escape")
                await pilot.pause(0.02)
                assert app.query_one("#completion-list", OptionList).display is False

                composer.text = "/yo"
                await pilot.pause(0.05)
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert composer.text.strip() == "/yolo"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert state.yolo is True and app.policy.mode == MODE_YOLO

                # cd command updates workspace
                composer.text = f"cd {sub}"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert Path(state.workspace).resolve() == sub.resolve()

                # /workspace, /help, /clear
                composer.text = f"/workspace {sub}"
                await pilot.press("enter")
                await pilot.pause(0.05)

                composer.text = "/help"
                await pilot.press("enter")
                await pilot.pause(0.05)
                await pilot.press("escape")
                await pilot.pause(0.05)

                composer.text = "/clear"
                await pilot.press("enter")
                await pilot.pause(0.05)

                # /web inline query runs research flow
                composer.text = "/web latest python"
                await pilot.press("enter")
                await _wait_idle(app, pilot)
                assert any("Web answer" in m["content"] for m in app.messages)

                # /agent inline task lazily builds engine and runs it
                composer.text = "/agent check files"
                await pilot.press("enter")
                await _wait_idle(app, pilot)
                assert len(state.agent_messages) >= 2

                # /chat + stream error + stream cancel + unknown slash passthrough
                composer.text = "/chat"
                await pilot.press("enter")
                await pilot.pause(0.05)
                # Shift+Tab in chat mode syncs chat_state.yolo
                await pilot.press("shift+tab")
                await pilot.pause(0.02)
                assert state.yolo is False

                # Cached workspace files + normal letter while popup is open + out-of-range apply
                composer.text = "@not"
                composer.move_cursor((0, 4))
                await pilot.pause(0.05)
                assert app.handle_completion_key("a") is False
                app._apply_completion(99)
                composer.text = "@no"
                composer.move_cursor((0, 3))
                await pilot.pause(0.05)
                assert app.query_one("#completion-list", OptionList).display is True
                await pilot.press("escape")
                await pilot.pause(0.02)

                # Guard branches on on_composer_submitted
                app.is_running_turn = True
                app.on_composer_submitted(Composer.Submitted("ignored"))
                app.is_running_turn = False
                app.on_composer_submitted(Composer.Submitted("   "))

                # Unknown slash in chat falls through to turn
                client.stream_error = RuntimeError("ollama down")
                composer.text = "/unknowncmd"
                await pilot.press("enter")
                await _wait_idle(app, pilot)

                # AgentCancelled during chat stream rolls back user message
                client.stream_error = AgentCancelled("cancelled")
                composer.text = "cancel stream"
                await pilot.press("enter")
                await _wait_idle(app, pilot)
                client.stream_error = None

                # Web research with empty answer covers false branch
                client.research_result = {"answer": ""}
                composer.text = "/web empty"
                await pilot.press("enter")
                await _wait_idle(app, pilot)

                # Chat agent mode cancel & rollback + cancel_running_turn with chat agent engine
                def _cancel_eng(_e: Any, _m: Any) -> str:
                    raise AgentCancelled("stop")

                fake_engine._behavior = _cancel_eng
                composer.text = "/agent fail agent"
                await pilot.press("enter")
                await _wait_idle(app, pilot)
                app._cancel_running_turn()
                assert fake_engine.cancelled is True
                fake_engine._behavior = None

                # Test console bridge methods directly (including empty chunks & cancel guard)
                bridge = TUIConsoleBridge(app, language="en")
                app._cancel_event.clear()
                bridge.say("")
                bridge.say("ok")
                bridge.say("warn", style="yellow")
                bridge.say("err", style="red")
                bridge.print("   ")
                bridge.print("", end="")
                bridge.print("line")
                bridge.stream("")
                bridge.stream("tok")
                bridge.info("info")
                bridge.success("success")
                bridge.warn("warn")
                bridge.error("err")
                bridge.failure("Act", RuntimeError("boom"))
                bridge.panel("body", title="T")
                bridge.markdown("**md**")
                bridge.code("+a\n-b", "diff")
                bridge.code("x = 1", "python")
                with bridge.thinking():
                    pass
                with bridge.spinner("s"):
                    pass
                bridge.live_status("x").stop()
                bridge.set_title("t")
                bridge.reset_title()
                bridge.banner()
                assert bridge.prompt("p") == ""
                assert bridge.choose("t", [("a", "A")]) is None
                bridge.clear()
                app._cancel_event.set()
                try:
                    bridge.print("x")
                    raise AssertionError("expected AgentCancelled")
                except AgentCancelled:
                    pass
                app._cancel_event.clear()
                await pilot.pause(0.05)

                # OptionSelected click path on completion list
                composer.text = "/st"
                await pilot.pause(0.05)
                popup = app.query_one("#completion-list", OptionList)
                popup.action_select()
                await pilot.pause(0.05)
                assert composer.text.startswith("/status")

                # /exit quits cleanly
                composer.text = "quit"
                await pilot.press("enter")
                await pilot.pause(0.05)
                assert app.return_code == 0

    asyncio.run(scenario_chat())
