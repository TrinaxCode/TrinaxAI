"""Reusable Textual widgets for the TrinaxAI full-screen TUI."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import events
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import Collapsible, Markdown, Static, TextArea

from trinaxai_cli.agent_ui import (
    MODE_ACCEPT_EDITS,
    MODE_DEFAULT,
    MODE_PLAN,
    MODE_YOLO,
    summarize_result,
    tool_title,
)
from trinaxai_cli.i18n import text as i18n_text
from trinaxai_cli.tui.theme import BRAND_ACCENT


def _compact_workspace(workspace: str) -> str:
    home = str(Path.home())
    resolved = str(Path(workspace).expanduser())
    if resolved.startswith(home):
        return "~" + resolved[len(home) :]
    return resolved


def _mode_badge_label(mode: str, language: str) -> tuple[str, str]:
    mapping = {
        MODE_DEFAULT: (i18n_text("tui_mode_default", language), "bold #4493F8"),
        MODE_ACCEPT_EDITS: (i18n_text("tui_mode_accept_edits", language), "bold #34d399"),
        MODE_PLAN: (i18n_text("tui_mode_plan", language), "bold #f59e0b"),
        MODE_YOLO: (i18n_text("tui_mode_yolo", language), "bold #f87171"),
        "auto": (i18n_text("tui_mode_auto", language), "bold #4493F8"),
    }
    return mapping.get(mode, (mode, "bold #4493F8"))


class HeaderBar(Static):
    """Top bar showing TrinaxAI logo text, model, profile, workspace and mode badge."""

    def __init__(
        self,
        *,
        model: str,
        profile: str,
        workspace: str,
        mode: str,
        language: str = "en",
        no_color: bool = False,
    ) -> None:
        super().__init__(id="header-bar")
        self._model = model
        self._profile = profile
        self._workspace = workspace
        self._mode = mode
        self._language = language
        self._no_color = no_color

    def on_mount(self) -> None:
        self._refresh_render()

    def update_state(
        self,
        *,
        model: str | None = None,
        profile: str | None = None,
        workspace: str | None = None,
        mode: str | None = None,
    ) -> None:
        if model is not None:
            self._model = model
        if profile is not None:
            self._profile = profile
        if workspace is not None:
            self._workspace = workspace
        if mode is not None:
            self._mode = mode
        self._refresh_render()

    def _refresh_render(self) -> None:
        line = Text()
        logo_style = "" if self._no_color else f"bold {BRAND_ACCENT}"
        dim_style = "" if self._no_color else "dim"
        badge_text, badge_style = _mode_badge_label(self._mode, self._language)
        if self._no_color:
            badge_style = ""
        line.append("◆ TRINAXAI", style=logo_style)
        line.append("  ·  ", style=dim_style)
        line.append(self._profile, style="" if self._no_color else "bold")
        line.append("  ·  ", style=dim_style)
        line.append(self._model or "auto")
        line.append("  ·  ", style=dim_style)
        line.append(_compact_workspace(self._workspace), style=dim_style)
        line.append("  ")
        line.append(f"[{badge_text}]", style=badge_style)
        self.update(line)


class StatusBar(Static):
    """Bottom status line showing usage, latency, sandbox/network state and key hints."""

    def __init__(
        self,
        *,
        language: str = "en",
        no_color: bool = False,
        sandbox_on: bool = True,
        network_on: bool = False,
    ) -> None:
        super().__init__(id="status-bar")
        self._language = language
        self._no_color = no_color
        self._sandbox_on = sandbox_on
        self._network_on = network_on
        self._state_label = i18n_text("tui_status_ready", language)
        self._tokens = 0
        self._chars = 0
        self._latency_s = 0.0

    def on_mount(self) -> None:
        self._refresh_render()

    def update_metrics(
        self,
        *,
        state: str | None = None,
        tokens: int | None = None,
        chars: int | None = None,
        latency_s: float | None = None,
        sandbox_on: bool | None = None,
        network_on: bool | None = None,
    ) -> None:
        if state is not None:
            self._state_label = state
        if tokens is not None:
            self._tokens = tokens
        if chars is not None:
            self._chars = chars
        if latency_s is not None:
            self._latency_s = latency_s
        if sandbox_on is not None:
            self._sandbox_on = sandbox_on
        if network_on is not None:
            self._network_on = network_on
        self._refresh_render()

    def _refresh_render(self) -> None:
        lang = self._language
        on = i18n_text("tui_status_on", lang)
        off = i18n_text("tui_status_off", lang)
        usage = f"{self._tokens} tok" if self._tokens > 0 else f"{self._chars} ch"
        latency = f"{self._latency_s:.1f}s" if self._latency_s > 0 else "—"
        sandbox = i18n_text("tui_status_sandbox", lang, state=on if self._sandbox_on else off)
        net = i18n_text("tui_status_net", lang, state=on if self._network_on else off)
        hints = i18n_text("tui_status_hints", lang)
        self.update(f" {self._state_label} · {usage} · {latency} · {sandbox} · {net} │ {hints}")


class DiffView(Static):
    """Unified diff widget with green/red/accent line highlighting."""

    def __init__(self, diff_text: str, *, no_color: bool = False) -> None:
        super().__init__(classes="diff-view")
        self._diff_text = diff_text
        self._no_color = no_color

    def on_mount(self) -> None:
        self.update(render_colored_diff(self._diff_text, no_color=self._no_color))


def render_colored_diff(diff_text: str, *, no_color: bool = False) -> Text:
    """Build a Rich Text renderable coloring unified diff lines."""
    rendered = Text()
    lines = diff_text.splitlines()
    for index, line in enumerate(lines):
        if index:
            rendered.append("\n")
        if no_color:
            rendered.append(line)
            continue
        if line.startswith(("+++", "---")):
            rendered.append(line, style="bold")
        elif line.startswith("@@"):
            rendered.append(line, style=f"bold {BRAND_ACCENT}")
        elif line.startswith("+"):
            rendered.append(line, style="green")
        elif line.startswith("-"):
            rendered.append(line, style="red")
        else:
            rendered.append(line, style="dim")
    return rendered


class ToolCallBlock(Vertical):
    """Collapsible tool call block: ``● tool(args)`` + ``⎿ preview`` + full output."""

    def __init__(
        self,
        tool: Any,
        args: dict[str, Any],
        *,
        language: str = "en",
        no_color: bool = False,
    ) -> None:
        super().__init__(classes="tool-block")
        self._tool = tool
        self._args = args
        self._language = language
        self._no_color = no_color
        self.header_text = f"● {tool_title(tool, args)}"
        self.preview_text = f"  ⎿ {i18n_text('tui_tool_running', language)}"
        self.raw_result = ""
        self._diff_text = ""
        self._failed = False
        self._header_widget = Static(self.header_text, classes="tool-header", markup=False)
        self._preview_widget = Static(self.preview_text, classes="tool-preview", markup=False)
        self._details_text = Static("", classes="tool-raw", markup=False)
        self._collapsible = Collapsible(
            self._details_text,
            title=i18n_text("tui_tool_expand_hint", language),
            collapsed=True,
            classes="tool-details",
        )

    def compose(self) -> Any:
        yield self._header_widget
        yield self._preview_widget
        yield self._collapsible

    @property
    def is_expanded(self) -> bool:
        return not self._collapsible.collapsed

    def toggle_expanded(self) -> bool:
        self._collapsible.collapsed = not self._collapsible.collapsed
        return self.is_expanded

    def set_result(self, tool: Any, result: str, *, diff_text: str = "") -> None:
        self.raw_result = result or ""
        self._diff_text = diff_text
        lines, failed = summarize_result(tool, self.raw_result)
        self._failed = failed
        formatted = []
        for idx, line in enumerate(lines):
            gutter = "  ⎿ " if idx == 0 else "    "
            formatted.append(f"{gutter}{line}")
        self.preview_text = "\n".join(formatted) or "  ⎿ done"
        self._preview_widget.update(self.preview_text)
        if failed:
            self.add_class("tool-block-failed")
            self._preview_widget.add_class("tool-preview-failed")
        if diff_text:
            self._details_text.update(render_colored_diff(diff_text, no_color=self._no_color))
        else:
            self._details_text.update(self.raw_result or "(empty)")


class MessageBubble(Vertical):
    """User or assistant transcript message with streaming Markdown support."""

    def __init__(self, role: str, content: str = "", *, language: str = "en") -> None:
        role_class = "msg-user" if role == "user" else "msg-assistant"
        super().__init__(classes=f"msg-bubble {role_class}")
        self.role = role
        self.content_text = content
        self._language = language
        label = i18n_text("you_label", language) if role == "user" else i18n_text("tui_assistant", language)
        label_class = "msg-role msg-role-user" if role == "user" else "msg-role msg-role-assistant"
        self._label = Static(label, classes=label_class, markup=False)
        self._body: Static | Markdown = (
            Static(content, markup=False) if role == "user" else Markdown(content or "", classes="msg-markdown")
        )

    def compose(self) -> Any:
        yield self._label
        yield self._body

    def append_chunk(self, chunk: str) -> None:
        if not chunk:
            return
        self.content_text += chunk
        self._body.update(self.content_text)

    def set_content(self, content: str) -> None:
        self.content_text = content
        self._body.update(self.content_text)


class Composer(TextArea):
    """Multi-line prompt composer: Enter sends, Shift+Enter/Ctrl+J newline, Up/Down history."""

    if TYPE_CHECKING:  # pragma: no cover
        text: str

    class Submitted(Message):
        def __init__(self, value: str) -> None:
            super().__init__()
            self.value = value

    def __init__(self, *, placeholder: str = "", history: list[str] | None = None) -> None:
        super().__init__(
            id="composer",
            placeholder=placeholder,
            soft_wrap=True,
            show_line_numbers=False,
            tab_behavior="focus",
        )
        self._history: list[str] = list(history or [])
        self._history_index: int | None = None
        self._draft: str = ""

    def record_history(self, value: str) -> None:
        cleaned = value.strip()
        if cleaned and (not self._history or self._history[-1] != cleaned):
            self._history.append(cleaned)
        self._history_index = None
        self._draft = ""

    def cursor_offset(self) -> int:
        row, col = self.cursor_location
        lines = self.text.split("\n")
        return sum(len(line) + 1 for line in lines[:row]) + col

    def _history_prev(self) -> bool:
        if not self._history:
            return False
        if self._history_index is None:
            self._draft = str(self.text)
            self._history_index = len(self._history) - 1
        elif self._history_index > 0:
            self._history_index -= 1
        self.text = self._history[self._history_index]
        lines = self.text.split("\n")
        self.move_cursor((len(lines) - 1, len(lines[-1])))
        return True

    def _history_next(self) -> bool:
        if self._history_index is None:
            return False
        if self._history_index < len(self._history) - 1:
            self._history_index += 1
            self.text = self._history[self._history_index]
        else:
            self._history_index = None
            self.text = self._draft
        lines = self.text.split("\n")
        self.move_cursor((len(lines) - 1, len(lines[-1])))
        return True

    async def _on_key(self, event: events.Key) -> None:
        app = self.app
        # Let completion popup handle navigation/acceptance first when open.
        handle_completion = getattr(app, "handle_completion_key", None)
        if callable(handle_completion) and handle_completion(event.key):
            event.prevent_default()
            event.stop()
            return
        if event.key == "question_mark" and not self.text:
            show_help = getattr(app, "action_show_help", None)
            if callable(show_help):
                event.prevent_default()
                event.stop()
                show_help()
                return
        if event.key in {"shift+enter", "ctrl+j"}:
            event.prevent_default()
            event.stop()
            self.insert("\n")
            return
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            value = self.text.strip()
            if value:
                self.record_history(value)
                self.text = ""
                self.post_message(self.Submitted(value))
            return
        if event.key == "up" and self.cursor_location[0] == 0 and self._history_prev():
            event.prevent_default()
            event.stop()
            return
        if event.key == "down":
            last_row = max(0, len(self.text.split("\n")) - 1)
            if self.cursor_location[0] == last_row and self._history_next():
                event.prevent_default()
                event.stop()
                return
        await super()._on_key(event)
