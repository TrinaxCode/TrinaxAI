"""Thread-safe bridges connecting CLI slash handlers and AgentEngine to the TUI."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from trinaxai_agent.engine import AgentCancelled
from trinaxai_cli.agent_ui import EDIT_TOOLS, ApprovalPolicy, build_diff
from trinaxai_cli.i18n import text as i18n_text
from trinaxai_cli.i18n import translate


class _NoOpLive:
    def stop(self) -> None:
        return None


class TUIConsoleBridge:
    """Minimal Console-compatible surface that routes CLI output into the TUI transcript."""

    def __init__(self, app: Any, *, language: str = "en") -> None:
        self._app = app
        self.language = language
        self._color_enabled = not getattr(app, "no_color", False)

    def _run_on_ui(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        self._app.post_ui_call(fn, *args, **kwargs)

    def _check_cancel(self) -> None:
        if self._app.is_cancelled():
            raise AgentCancelled("Cancelled by user.")

    def assistant_label(self) -> None:
        self._check_cancel()
        self._run_on_ui(self._app.ensure_assistant_bubble)

    def print(self, message: Any = "", *, end: str = "\n", **_kwargs: Any) -> None:
        self._check_cancel()
        rendered = str(message)
        if end == "":
            if rendered:
                self._run_on_ui(self._app.append_assistant_chunk, rendered)
            return
        if rendered.strip():
            self._run_on_ui(self._app.append_notice, rendered, "info")

    def say(self, message: Any = "", *, style: str | None = None) -> None:
        rendered = str(message)
        if not rendered.strip():
            return
        level = "error" if style == "red" else "warn" if style == "yellow" else "info"
        self._run_on_ui(self._app.append_notice, rendered, level)

    def stream(self, chunk: str) -> None:
        self._check_cancel()
        if chunk:
            self._run_on_ui(self._app.append_assistant_chunk, chunk)

    def info(self, message: str) -> None:
        self._run_on_ui(self._app.append_notice, translate(message, self.language), "info")

    def success(self, message: str) -> None:
        self._run_on_ui(self._app.append_notice, translate(message, self.language), "info")

    def warn(self, message: str) -> None:
        self._run_on_ui(self._app.append_notice, translate(message, self.language), "warn")

    def error(self, message: str) -> None:
        self._run_on_ui(self._app.append_notice, translate(message, self.language), "error")

    def failure(self, action: str, exc: BaseException) -> None:
        detail = str(exc).strip() or type(exc).__name__
        self._run_on_ui(self._app.append_notice, f"{translate(action, self.language)}: {detail}", "error")

    def panel(self, body: str, *, title: str = "") -> None:
        heading = f"**{title}**\n\n" if title else ""
        self._run_on_ui(self._app.append_notice, f"{heading}{body}", "info")

    def markdown(self, body: str) -> None:
        self._run_on_ui(self._app.append_assistant_chunk, body)

    def code(self, body: str, lexer: str = "text") -> None:
        if lexer == "diff":
            self._run_on_ui(self._app.append_diff_block, body)
        else:
            self._run_on_ui(self._app.append_assistant_chunk, f"\n```{lexer}\n{body}\n```\n")

    @contextmanager
    def thinking(self) -> Iterator[Callable[[], None]]:
        self._run_on_ui(self._app.set_status_running, True)
        yield lambda: None

    @contextmanager
    def spinner(self, _label: str = "") -> Iterator[None]:
        self._run_on_ui(self._app.set_status_running, True)
        yield

    def live_status(self, _label: str = "") -> _NoOpLive:
        return _NoOpLive()

    def clear(self) -> None:
        self._run_on_ui(self._app.clear_transcript)

    def set_title(self, _title: str = "TrinaxAI") -> None:
        return None

    def reset_title(self) -> None:
        return None

    def banner(self) -> None:
        return None

    def prompt(self, _label: str = "") -> str:
        return ""

    def choose(self, _title: str, _options: list[tuple[str, str]], default: int = 0) -> str | None:
        return None


class TUIAgentBridge:
    """Routes :class:`AgentEngine` tool, token, cancel and approval hooks into the TUI."""

    def __init__(
        self,
        app: Any,
        policy: ApprovalPolicy,
        *,
        workspace_root: Path | None = None,
        language: str = "en",
    ) -> None:
        self._app = app
        self.policy = policy
        self.workspace_root = workspace_root
        self.language = language
        self._pending_diff: str = ""
        self._active_approval_event: threading.Event | None = None
        self.streamed_this_turn: bool = False

    def attach(self, engine: Any) -> None:
        engine.on_tool_start = self.on_tool_start
        engine.on_tool_result = self.on_tool_result
        engine.on_token = self.on_token
        engine.on_confirm = self.on_confirm
        engine.should_cancel = self._app.is_cancelled
        engine.policy = self.policy

    def abort_pending_approval(self) -> None:
        event = self._active_approval_event
        if event is not None:
            event.set()

    def on_tool_start(self, tool: Any, args: dict[str, Any]) -> None:
        self._pending_diff = ""
        if getattr(tool, "name", "") in EDIT_TOOLS:
            self._pending_diff = build_diff(self.workspace_root, tool, args)
        self._app.post_ui_call(self._app.start_tool_block, tool, args)

    def on_tool_result(self, tool: Any, result: str) -> None:
        diff_text, self._pending_diff = self._pending_diff, ""
        self._app.post_ui_call(self._app.finish_tool_block, tool, result, diff_text)

    def on_token(self, chunk: str) -> None:
        if chunk:
            self.streamed_this_turn = True
            self._app.post_ui_call(self._app.append_assistant_chunk, chunk)

    def on_confirm(self, tool: Any, args: dict[str, Any]) -> bool:
        auto = self.policy.auto_decision(tool, args)
        if auto is True:
            return True
        if auto is False:
            self._app.post_ui_call(
                self._app.append_notice,
                "  ⎿ " + i18n_text("perm_plan_blocked", self.language),
                "warn",
            )
            return False
        event = threading.Event()
        holder: list[str] = ["no"]
        self._active_approval_event = event

        def _on_choice(choice: str) -> None:
            holder[0] = choice
            event.set()

        self._app.post_ui_call(
            self._app.open_approval_modal,
            tool,
            args,
            self.policy,
            self.workspace_root,
            _on_choice,
        )
        event.wait()
        self._active_approval_event = None
        if self._app.is_cancelled():
            raise AgentCancelled("Cancelled during approval.")
        choice = holder[0]
        if choice == "always":
            self.policy.remember(tool, args)
            self._app.post_ui_call(self._app.refresh_chrome)
            return True
        return choice == "yes"
