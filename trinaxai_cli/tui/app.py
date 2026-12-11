"""Full-screen Textual TUI application for ``trinaxai chat`` and ``trinaxai agent``."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.widgets import OptionList, Static, TextArea
from textual.widgets.option_list import Option

from trinaxai_agent.engine import AgentCancelled
from trinaxai_cli.agent_ui import (
    MODE_DEFAULT,
    MODE_PLAN,
    MODE_YOLO,
    ApprovalPolicy,
    expand_file_mentions,
)
from trinaxai_cli.commands import agent as agent_cmd
from trinaxai_cli.commands import agent_repl, chat, chat_slash
from trinaxai_cli.commands.chat_state import ChatState
from trinaxai_cli.i18n import normalize_lang
from trinaxai_cli.i18n import text as i18n_text
from trinaxai_cli.session import Session
from trinaxai_cli.tui.bridge import TUIAgentBridge, TUIConsoleBridge
from trinaxai_cli.tui.completion import (
    SlashEntry,
    extract_at_query,
    filter_slash_entries,
    fuzzy_filter_files,
    get_slash_entries,
    list_workspace_files,
)
from trinaxai_cli.tui.modals import ApprovalModal, HelpModal, ResumeModal
from trinaxai_cli.tui.theme import APP_CSS, BRAND_DARK_THEME, BRAND_MONO_THEME
from trinaxai_cli.tui.widgets import Composer, DiffView, HeaderBar, MessageBubble, StatusBar, ToolCallBlock

_EXIT_CONFIRM_SECONDS = 2.0


def _detect_sandbox_available(engine: Any) -> bool:
    if engine is None:
        return True
    tools = getattr(engine, "tools", ()) or ()
    return any(getattr(t, "name", "") == "run_command" for t in tools)


def _detect_network_enabled(kind: str, chat_state: ChatState | None, engine: Any) -> bool:
    if kind == "chat" and chat_state is not None:
        return bool(chat_state.web_mode or chat_state.forced_mode in {"web", "deep_research"})
    tools = getattr(engine, "tools", ()) or ()
    return any(bool(getattr(t, "external", False)) for t in tools)


class TrinaxTUIApp(App[int]):
    """Full-screen keyboard-first Textual interface for TrinaxAI chat and agent."""

    CSS = APP_CSS
    BINDINGS = [
        Binding("shift+tab", "cycle_mode", "Cycle mode", show=False, priority=True),
        Binding("ctrl+l", "clear_conversation", "Clear", show=False, priority=True),
        Binding("f1", "show_help", "Help", show=False, priority=True),
        Binding("ctrl+r", "resume_session", "Resume", show=False, priority=True),
        Binding("escape", "cancel_or_dismiss", "Cancel", show=False),
        Binding("ctrl+c", "ctrl_c", "Interrupt", show=False, priority=True),
    ]

    def __init__(
        self,
        *,
        kind: str,
        client: Any,
        config: Any,
        session: Session,
        session_name: str,
        messages: list[dict[str, Any]],
        chat_state: ChatState | None = None,
        engine: Any = None,
        args: Any = None,
        language: str = "en",
        no_color: bool = False,
        resumed: bool = False,
        session_dir: Path | str | None = None,
    ) -> None:
        super().__init__()
        self.kind = kind
        self.client = client
        self.config = config
        self.session = session
        self.session_name = session_name
        self.messages = messages
        self.chat_state = chat_state if chat_state is not None else ChatState()
        self.engine = engine
        self.args = args
        self.language = normalize_lang(language)
        self.no_color = no_color
        self._resumed = resumed
        self._session_dir = session_dir if session_dir is not None else getattr(session, "dir", None)
        self.policy: ApprovalPolicy = (
            getattr(engine, "policy", None)
            if engine is not None and getattr(engine, "policy", None) is not None
            else ApprovalPolicy(mode=MODE_YOLO if self.chat_state.yolo else MODE_DEFAULT)
        )
        self._slash_entries: list[SlashEntry] = get_slash_entries(kind, self.language)
        self._console_bridge = TUIConsoleBridge(self, language=self.language)
        self._agent_bridge = TUIAgentBridge(
            self,
            self.policy,
            workspace_root=self._workspace_path(),
            language=self.language,
        )
        if self.engine is not None:
            self._agent_bridge.attach(self.engine)
        self._repl_ctx = (
            agent_repl.ReplContext(
                args=args,
                client=client,
                ui=self._console_bridge,
                config=config,
                engine=engine,
                session=session,
                session_name=session_name,
                messages=messages,
                policy=self.policy,
                pinned_model=getattr(args, "model", None),
            )
            if kind == "agent" and engine is not None
            else None
        )
        self._thread_id: int | None = None
        self._cancel_event = threading.Event()
        self._last_ctrl_c = 0.0
        self.is_running_turn = False
        self._active_assistant: MessageBubble | None = None
        self._active_tool_block: ToolCallBlock | None = None
        self._turn_chars = 0
        self._completion_mode: str | None = None
        self._completion_values: list[str] = []
        self._completion_span: tuple[int, int] = (0, 0)
        self._cached_files: list[str] | None = None
        self._turn_thread: threading.Thread | None = None

        self.register_theme(BRAND_DARK_THEME)
        self.register_theme(BRAND_MONO_THEME)
        self.theme = "trinaxai-mono" if no_color else "trinaxai-dark"

    # -------------------------------------------------------------- layout

    def _workspace_path(self) -> Path:
        if self.kind == "agent" and self.engine is not None:
            return Path(getattr(self.engine, "workspace_root", ".")).expanduser().resolve()
        return Path(self.chat_state.workspace or ".").expanduser().resolve()

    def _workspace_label(self) -> str:
        """The workspace as the header shows it: under the home folder it starts with ``~``."""
        path = self._workspace_path()
        try:
            relative = path.relative_to(Path.home().resolve())
        except ValueError:
            return str(path)
        return "~" if relative == Path(".") else f"~/{relative.as_posix()}"

    def _current_model(self) -> str:
        if self.kind == "agent" and self.engine is not None:
            return str(getattr(self.engine, "model", "auto") or "auto")
        return str(self.chat_state.model or getattr(self.config, "model", "") or "auto")

    def _current_mode_badge(self) -> str:
        if self.kind == "agent":
            return self.policy.mode
        if self.chat_state.forced_mode:
            return (
                f"{self.chat_state.forced_mode}:{self.policy.mode}"
                if self.chat_state.forced_mode == "agent"
                else self.chat_state.forced_mode
            )
        return self.policy.mode if self.policy.mode != MODE_DEFAULT else "auto"

    def _current_profile(self) -> str:
        if self.kind == "agent":
            return i18n_text("tui_profile_agent", self.language)
        return f"{i18n_text('tui_profile_chat', self.language)}/{self.chat_state.engine}"

    def compose(self) -> ComposeResult:
        yield HeaderBar(
            model=self._current_model(),
            profile=self._current_profile(),
            workspace=self._workspace_label(),
            mode=self._current_mode_badge(),
            language=self.language,
            no_color=self.no_color,
        )
        yield VerticalScroll(id="transcript")
        yield OptionList(id="completion-list")
        with Vertical(id="composer-box"):
            yield Composer(placeholder=i18n_text("tui_composer_placeholder", self.language))
        yield StatusBar(
            language=self.language,
            no_color=self.no_color,
            sandbox_on=_detect_sandbox_available(self.engine),
            network_on=_detect_network_enabled(self.kind, self.chat_state, self.engine),
        )

    def on_mount(self) -> None:
        self._thread_id = threading.get_ident()
        welcome_key = "tui_welcome_agent" if self.kind == "agent" else "tui_welcome_chat"
        self.append_notice(i18n_text(welcome_key, self.language), "info")
        if self._resumed and self.messages:
            self._render_loaded_messages(self.messages)
            self.append_notice(
                i18n_text("tui_resumed_notice", self.language, name=self.session_name, count=len(self.messages)),
                "info",
            )
        self.query_one("#composer", Composer).focus()

    def refresh_chrome(self) -> None:
        self.query_one("#header-bar", HeaderBar).update_state(
            model=self._current_model(),
            profile=self._current_profile(),
            workspace=self._workspace_label(),
            mode=self._current_mode_badge(),
        )
        self.query_one("#status-bar", StatusBar).update_metrics(
            sandbox_on=_detect_sandbox_available(self.engine),
            network_on=_detect_network_enabled(self.kind, self.chat_state, self.engine),
        )

    # ------------------------------------------------------- thread-safe UI

    def post_ui_call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        if self._thread_id == threading.get_ident():
            fn(*args, **kwargs)
            return
        try:
            self.call_from_thread(fn, *args, **kwargs)
        except RuntimeError:  # pragma: no cover - app already shut down
            return

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def _scroll_transcript(self) -> None:
        transcript = self.query_one("#transcript", VerticalScroll)
        transcript.scroll_end(animate=False)

    def append_notice(self, message: str, level: str = "info") -> None:
        css = "msg-notice"
        if level == "warn":
            css += " msg-warn"
        elif level == "error":
            css += " msg-error"
        self.query_one("#transcript", VerticalScroll).mount(Static(message, classes=css))
        self._scroll_transcript()

    def append_diff_block(self, diff_text: str) -> None:
        self.query_one("#transcript", VerticalScroll).mount(DiffView(diff_text, no_color=self.no_color))
        self._scroll_transcript()

    def ensure_assistant_bubble(self) -> MessageBubble:
        if self._active_assistant is None:
            bubble = MessageBubble("assistant", "", language=self.language)
            self._active_assistant = bubble
            self.query_one("#transcript", VerticalScroll).mount(bubble)
        return self._active_assistant

    def append_assistant_chunk(self, chunk: str) -> None:
        bubble = self.ensure_assistant_bubble()
        bubble.append_chunk(chunk)
        self._turn_chars += len(chunk)
        self.query_one("#status-bar", StatusBar).update_metrics(
            state=i18n_text("tui_status_streaming", self.language),
            chars=self._turn_chars,
        )
        self._scroll_transcript()

    def start_tool_block(self, tool: Any, args: dict[str, Any]) -> None:
        self._active_assistant = None
        block = ToolCallBlock(tool, args, language=self.language, no_color=self.no_color)
        self._active_tool_block = block
        self.query_one("#transcript", VerticalScroll).mount(block)
        self._scroll_transcript()

    def finish_tool_block(self, tool: Any, result: str, diff_text: str = "") -> None:
        if self._active_tool_block is not None:
            self._active_tool_block.set_result(tool, result, diff_text=diff_text)
            self._active_tool_block = None
        self._scroll_transcript()

    def set_status_running(self, running: bool) -> None:
        state_key = "tui_status_running" if running else "tui_status_ready"
        self.query_one("#status-bar", StatusBar).update_metrics(state=i18n_text(state_key, self.language))

    def clear_transcript(self) -> None:
        transcript = self.query_one("#transcript", VerticalScroll)
        for child in list(transcript.children):
            child.remove()
        self._active_assistant = None
        self._active_tool_block = None

    def open_approval_modal(
        self,
        tool: Any,
        args: dict[str, Any],
        policy: ApprovalPolicy,
        workspace_root: Path | None,
        callback: Callable[[str], None],
    ) -> None:
        modal = ApprovalModal(
            tool,
            args,
            policy,
            workspace_root=workspace_root,
            language=self.language,
            no_color=self.no_color,
        )
        self.push_screen(modal, callback=callback)

    # ---------------------------------------------------- completion popup

    def _workspace_files(self) -> list[str]:
        if self._cached_files is None:
            self._cached_files = list_workspace_files(self._workspace_path())
        return self._cached_files

    def _hide_completion(self) -> None:
        popup = self.query_one("#completion-list", OptionList)
        popup.display = False
        self._completion_mode = None
        self._completion_values = []

    def _show_completion(self, mode: str, items: list[tuple[str, str]]) -> None:
        popup = self.query_one("#completion-list", OptionList)
        popup.clear_options()
        if not items:
            self._hide_completion()
            return
        self._completion_mode = mode
        self._completion_values = [value for value, _label in items]
        for index, (_value, label) in enumerate(items):
            popup.add_option(Option(label, id=f"c-{index}"))
        popup.highlighted = 0
        popup.display = True

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        composer = self.query_one("#composer", Composer)
        value = composer.text
        if value.startswith("/") and not any(ch.isspace() for ch in value):
            matches = filter_slash_entries(self._slash_entries, value)
            self._show_completion("slash", [(e.name, f"{e.name:<14} {e.summary}") for e in matches])
            return
        at_match = extract_at_query(value, composer.cursor_offset())
        if at_match is not None:
            start, end, query = at_match
            self._completion_span = (start, end)
            files = fuzzy_filter_files(self._workspace_files(), query)
            self._show_completion("file", [(path, f"@{path}") for path in files])
            return
        self._hide_completion()

    def _apply_completion(self, index: int) -> None:
        if not (0 <= index < len(self._completion_values)):
            return
        selected = self._completion_values[index]
        composer = self.query_one("#composer", Composer)
        mode = self._completion_mode
        self._hide_completion()
        if mode == "slash":
            composer.text = selected + " "
            composer.move_cursor((0, len(composer.text)))
            return
        start, end = self._completion_span
        before = composer.text[:start]
        after = composer.text[end:]
        insertion = f"@{selected} "
        composer.text = before + insertion + after
        new_pos = len(before) + len(insertion)
        lines = composer.text[:new_pos].split("\n")
        composer.move_cursor((len(lines) - 1, len(lines[-1])))

    def handle_completion_key(self, key: str) -> bool:
        popup = self.query_one("#completion-list", OptionList)
        if not popup.display:
            return False
        if key == "down":
            popup.action_cursor_down()
            return True
        if key == "up":
            popup.action_cursor_up()
            return True
        if key == "tab":
            idx = popup.highlighted if popup.highlighted is not None else 0
            self._apply_completion(idx)
            return True
        if key == "enter":
            idx = popup.highlighted if popup.highlighted is not None else 0
            composer_text = self.query_one("#composer", Composer).text.strip()
            if self._completion_mode == "slash" and composer_text in self._completion_values:
                self._hide_completion()
                return False
            self._apply_completion(idx)
            return True
        return False

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._apply_completion(event.option_index)
        self.query_one("#composer", Composer).focus()

    # ------------------------------------------------------------ actions

    def action_cycle_mode(self) -> None:
        new_mode = self.policy.cycle()
        if self.kind == "chat":
            self.chat_state.yolo = self.policy.yolo
        self.refresh_chrome()
        self.append_notice(i18n_text("tui_mode_changed", self.language, mode=new_mode), "info")

    def action_clear_conversation(self) -> None:
        self.messages.clear()
        self.chat_state.agent_messages.clear()
        todos = getattr(self.engine, "todos", None)
        if todos is not None:
            todos.items = []
        self.clear_transcript()
        self.append_notice(i18n_text("conversation_cleared", self.language), "info")

    def action_show_help(self) -> None:
        if isinstance(self.screen, HelpModal):
            self.screen.dismiss(None)
            return
        self.push_screen(HelpModal(self._slash_entries, language=self.language))

    def action_resume_session(self) -> None:
        prefix = "agent-" if self.kind == "agent" else "chat-"
        sessions = [
            item
            for item in Session.list_recent(prefix, dir=self._session_dir, limit=15)
            if item["name"] != self.session_name and item["turns"] > 0
        ]
        self.push_screen(ResumeModal(sessions, language=self.language), callback=self._on_resume_selected)

    def _on_resume_selected(self, name: str | None) -> None:
        self.query_one("#composer", Composer).focus()
        if not name:
            return
        history = [
            {"role": r["role"], "content": str(r.get("content") or "")}
            for r in Session.load(name, dir=self._session_dir)
            if r.get("role") in {"user", "assistant"} and r.get("content")
        ]
        if not history:
            return
        self.messages[:] = history
        self.clear_transcript()
        self._render_loaded_messages(history)
        self.append_notice(i18n_text("tui_resumed_notice", self.language, name=name, count=len(history)), "info")

    def _render_loaded_messages(self, history: list[dict[str, Any]]) -> None:
        transcript = self.query_one("#transcript", VerticalScroll)
        for item in history:
            role = "user" if item.get("role") == "user" else "assistant"
            transcript.mount(MessageBubble(role, str(item.get("content") or ""), language=self.language))
        self._scroll_transcript()

    def _cancel_running_turn(self) -> None:
        self._cancel_event.set()
        if self.engine is not None and callable(getattr(self.engine, "cancel", None)):
            self.engine.cancel()
        if self.chat_state.agent_engine is not None and callable(getattr(self.chat_state.agent_engine, "cancel", None)):
            self.chat_state.agent_engine.cancel()
        self._agent_bridge.abort_pending_approval()
        if isinstance(self.screen, ApprovalModal):
            self.screen.dismiss("no")

    def action_cancel_or_dismiss(self) -> None:
        popup = self.query_one("#completion-list", OptionList)
        if popup.display:
            self._hide_completion()
            return
        if self.is_running_turn:
            self._cancel_running_turn()

    def action_ctrl_c(self) -> None:
        if self.is_running_turn:
            self._cancel_running_turn()
            return
        now = time.monotonic()
        if now - self._last_ctrl_c <= _EXIT_CONFIRM_SECONDS:
            self.exit(0)
            return
        self._last_ctrl_c = now
        self.append_notice(i18n_text("tui_ctrl_c_again", self.language), "warn")

    # ------------------------------------------------------- turn handling

    def on_composer_submitted(self, event: Composer.Submitted) -> None:
        if self.is_running_turn:
            return
        self._hide_completion()
        user_text = event.value.strip()
        if not user_text:
            return
        if user_text.lower() in {"exit", "quit", "/exit", "/quit"}:
            self.exit(0)
            return

        if self.kind == "chat":
            prompt = self._handle_chat_command(user_text)
            if prompt is None:
                return
            user_text = prompt
        else:
            prompt = self._handle_agent_command(user_text)
            if prompt is None:
                return
            user_text = prompt

        self._launch_turn(user_text)

    def _handle_chat_command(self, user_text: str) -> str | None:
        if chat._handle_cd(user_text, self.chat_state, self._console_bridge):
            self._cached_files = None
            self._agent_bridge.workspace_root = self._workspace_path()
            self.refresh_chrome()
            return None
        if not user_text.startswith("/"):
            return user_text
        cmd = user_text.split(maxsplit=1)[0].casefold()
        if cmd == "/help":
            self.action_show_help()
            return None
        if cmd == "/clear":
            self.action_clear_conversation()
            return None
        handled, exit_code = chat_slash.handle_slash(
            user_text, self.messages, self.client, self._console_bridge, self.config, self.chat_state
        )
        if cmd == "/yolo":
            self.policy.mode = MODE_YOLO if self.chat_state.yolo else MODE_DEFAULT
        if cmd == "/workspace":
            self._cached_files = None
            self._agent_bridge.workspace_root = self._workspace_path()
        self.refresh_chrome()
        if exit_code is not None:
            self.exit(exit_code)
            return None
        if handled and not self.chat_state.pending_input:
            return None
        if handled and self.chat_state.pending_input:
            pending = self.chat_state.pending_input
            self.chat_state.pending_input = None
            return pending
        return user_text

    def _handle_agent_command(self, user_text: str) -> str | None:
        if not user_text.startswith("/") or self._repl_ctx is None:
            return user_text
        command, _, rest = user_text.partition(" ")
        lowered = command.casefold()
        if lowered in {"/help", "/?"}:
            self.action_show_help()
            return None
        if lowered == "/clear":
            self.action_clear_conversation()
            return None
        if lowered == "/resume" and not rest.strip():
            self.action_resume_session()
            return None
        handler = agent_repl.REGISTRY.get(lowered)
        if handler is not None:
            result = handler(rest.strip(), self._repl_ctx)
            self.refresh_chrome()
            if result is not None:
                self.exit(int(result))
                return None
            if self._repl_ctx.pending is not None:
                pending, self._repl_ctx.pending = self._repl_ctx.pending, None
                return pending
            return None
        if "/" not in command[1:]:
            self.append_notice(f"Unknown command {command}. Press F1 or type /help.", "warn")
            return None
        return user_text

    def _launch_turn(self, user_text: str) -> None:
        self._cancel_event.clear()
        self.is_running_turn = True
        self._active_assistant = None
        self._active_tool_block = None
        self._turn_chars = 0
        self._agent_bridge.streamed_this_turn = False
        self.query_one("#transcript", VerticalScroll).mount(MessageBubble("user", user_text, language=self.language))
        self._scroll_transcript()
        self.set_status_running(True)

        self._turn_thread = threading.Thread(
            target=self._execute_turn_worker,
            args=(user_text,),
            name="trinaxai-tui-turn",
            daemon=True,
        )
        self._turn_thread.start()

    def _execute_turn_worker(self, user_text: str) -> None:
        started = time.monotonic()
        cancelled = False
        tokens_used = 0
        try:
            if self.kind == "agent":
                tokens_used = self._run_agent_turn_worker(user_text)
            else:
                tokens_used = self._run_chat_turn_worker(user_text)
        except (AgentCancelled, KeyboardInterrupt):
            cancelled = True
            self.post_ui_call(self.append_notice, i18n_text("tui_turn_cancelled", self.language), "warn")
        except Exception as exc:  # noqa: BLE001 - surface runtime failures cleanly
            self.post_ui_call(self._console_bridge.failure, "TrinaxAI", exc)
        finally:
            elapsed = time.monotonic() - started
            state_key = "tui_status_cancelled" if cancelled else "tui_status_ready"

            def _finish() -> None:
                self.is_running_turn = False
                self._active_assistant = None
                self._active_tool_block = None
                self.query_one("#status-bar", StatusBar).update_metrics(
                    state=i18n_text(state_key, self.language),
                    tokens=tokens_used,
                    chars=self._turn_chars,
                    latency_s=elapsed,
                )
                self.refresh_chrome()

            self.post_ui_call(_finish)

    def _run_agent_turn_worker(self, task: str) -> int:
        engine = self.engine
        assert engine is not None
        if self._repl_ctx is not None:
            self._repl_ctx.turns += 1
        root = getattr(engine, "workspace_root", None)
        model_task = task
        if root is not None:
            model_task, _attached = expand_file_mentions(task, Path(root))
        if self.policy.mode == MODE_PLAN:
            model_task += agent_repl.PLAN_SUFFIX
        snapshot = len(self.messages)
        self.messages.append({"role": "user", "content": model_task})
        usage_before = int((getattr(engine, "usage", None) or {}).get("completion", 0))
        try:
            answer = engine.run(self.messages)
        except BaseException:
            del self.messages[snapshot:]
            raise
        self.session.append("user", task)
        self.session.append("assistant", answer)
        if answer and not self._agent_bridge.streamed_this_turn:
            self.post_ui_call(self.append_assistant_chunk, answer)
        usage_after = int((getattr(engine, "usage", None) or {}).get("completion", 0))
        return max(0, usage_after - usage_before)

    def _run_chat_turn_worker(self, user_text: str) -> int:
        route = chat._resolve_turn_mode(user_text, self.chat_state, self.config, self.messages)
        mode = route.mode
        if mode == "agent":
            return self._run_chat_agent_mode(user_text)
        if mode in {"web", "deep_research"}:
            meta: dict[str, Any] = {}
            answer = chat._run_web_or_research(
                self.client,
                self._console_bridge,
                user_text,
                self.messages,
                mode=mode,
                web_search=route.web_search,
                depth=route.depth,
                thinking=self.chat_state.thinking,
                result_meta=meta,
            )
            if answer:
                self.messages.append({"role": "user", "content": user_text})
                self.messages.append({"role": "assistant", "content": answer})
                self.session.append("user", user_text, {"mode": mode})
                self.session.append("assistant", answer, {"mode": mode, "research": meta})
            return 0
        engine = "rag" if mode == "rag" else "ollama"
        collections = self.chat_state.collections if mode == "rag" else []
        self.messages.append({"role": "user", "content": user_text})
        try:
            answer = chat._stream_answer(
                self.client,
                self._console_bridge,
                self.messages,
                engine,
                collections,
                self.chat_state.model,
                self.chat_state.thinking,
            )
        except (AgentCancelled, KeyboardInterrupt):
            self.messages.pop()
            raise
        except Exception as exc:  # noqa: BLE001
            self.messages.pop()
            chat.report_local_ai_failure(self._console_bridge, exc)
            return 0
        self.session.append("user", user_text, {"mode": mode})
        self.session.append("assistant", answer, {"mode": mode})
        self.messages.append({"role": "assistant", "content": answer})
        return 0

    def _run_chat_agent_mode(self, task: str) -> int:
        if self.chat_state.agent_engine is None:
            self._agent_bridge.workspace_root = self._workspace_path()
            self.chat_state.agent_engine = agent_cmd.build_agent_engine(
                self._console_bridge,
                workspace=self.chat_state.workspace,
                model=self.chat_state.model,
                config=self.config,
                tools=agent_cmd.build_api_tools(self.client, self.chat_state.collections),
                policy=self.policy,
            )
            self._agent_bridge.attach(self.chat_state.agent_engine)
        engine = self.chat_state.agent_engine
        snapshot = len(self.chat_state.agent_messages)
        self.chat_state.agent_messages.append({"role": "user", "content": task})
        usage_before = int((getattr(engine, "usage", None) or {}).get("completion", 0))
        try:
            answer = engine.run(self.chat_state.agent_messages)
        except BaseException:
            del self.chat_state.agent_messages[snapshot:]
            raise
        self.session.append("user", task, {"mode": "agent"})
        self.session.append("assistant", answer, {"mode": "agent"})
        if answer and not self._agent_bridge.streamed_this_turn:
            self.post_ui_call(self.append_assistant_chunk, answer)
        usage_after = int((getattr(engine, "usage", None) or {}).get("completion", 0))
        return max(0, usage_after - usage_before)
