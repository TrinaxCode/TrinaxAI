"""Modal dialogs for approvals, session resume and keyboard help."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from trinaxai_agent.git_tool import NETWORK, git_display, git_input, git_risk
from trinaxai_cli.agent_ui import EDIT_TOOLS, ApprovalPolicy, build_diff, tool_title
from trinaxai_cli.i18n import text as i18n_text
from trinaxai_cli.tui.completion import SlashEntry
from trinaxai_cli.tui.widgets import DiffView


def describe_approval_kind(
    tool: Any,
    args: dict[str, Any],
    policy: Any = None,
    explicit_kind: str | None = None,
) -> str:
    """Derive a human-readable risk/kind label generically for any tool."""
    if explicit_kind:
        return str(explicit_kind)
    for attr in ("kind_for", "approval_kind_for"):
        fn = getattr(policy, attr, None)
        if callable(fn):
            kind = fn(tool, args)
            if kind:
                return str(kind)
    for attr in ("approval_kind", "kind", "risk_kind"):
        val = getattr(tool, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    name = str(getattr(tool, "name", "") or "")
    if name in EDIT_TOOLS:
        return "edit"
    if name == "run_command":
        return "shell"
    if name == "git":
        return "git (network)" if git_risk(git_input(args)) == NETWORK else "git"
    if getattr(tool, "external", False):
        return "network"
    return name or "action"


def build_approval_preview(
    tool: Any,
    args: dict[str, Any],
    workspace_root: Path | None = None,
) -> tuple[str, bool]:
    """Return ``(preview_text, is_diff)`` for known and arbitrary future tools."""
    name = str(getattr(tool, "name", "") or "")
    if name in EDIT_TOOLS:
        return build_diff(workspace_root, tool, args), True
    if name == "run_command":
        return str(args.get("command", "")), False
    if name == "git":
        return git_display(args), False
    if not args:
        return tool_title(tool, args), False
    lines = [f"{k}: {v}" for k, v in args.items()]
    return "\n".join(lines)[:1200], False


class ApprovalModal(ModalScreen[str]):
    """Modal approval prompt returning ``'yes'``, ``'always'``, or ``'no'``."""

    BINDINGS = [
        Binding("y", "allow_once", "Allow once", show=False),
        Binding("a", "allow_session", "Allow session", show=False),
        Binding("n", "reject", "Reject", show=False),
        Binding("escape", "reject", "Reject", show=False),
    ]

    def __init__(
        self,
        tool: Any,
        args: dict[str, Any],
        policy: ApprovalPolicy,
        *,
        workspace_root: Path | None = None,
        language: str = "en",
        kind_label: str | None = None,
        no_color: bool = False,
    ) -> None:
        super().__init__()
        self.tool = tool
        self.tool_args = args
        self.policy = policy
        self.workspace_root = workspace_root
        self.language = language
        self.no_color = no_color
        self.kind_label = describe_approval_kind(tool, args, policy, explicit_kind=kind_label)
        self.remember_rule = policy.rule_for(tool, args)
        self._preview_text, self._is_diff = build_approval_preview(tool, args, workspace_root)

    def compose(self) -> Any:
        lang = self.language
        title = i18n_text("perm_title", lang, action=tool_title(self.tool, self.tool_args))
        kind_line = i18n_text("tui_approval_kind", lang, kind=self.kind_label)
        hint = i18n_text("tui_approval_hint" if self.remember_rule else "tui_approval_hint_once", lang)
        with Vertical(classes="modal-card"):
            yield Static(title, classes="modal-title")
            yield Static(kind_line, classes="modal-kind", markup=False)
            with VerticalScroll(classes="modal-preview"):
                if self._is_diff:
                    yield DiffView(self._preview_text, no_color=self.no_color)
                else:
                    yield Static(self._preview_text, markup=False)
            with Horizontal(classes="modal-actions"):
                yield Button(i18n_text("tui_approval_allow_once", lang), id="btn-yes", variant="primary")
                if self.remember_rule:
                    yield Button(i18n_text("tui_approval_allow_session", lang), id="btn-always", variant="success")
                yield Button(i18n_text("tui_approval_reject", lang), id="btn-no", variant="error")
            yield Static(hint, classes="modal-hint")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id
        if btn_id == "btn-yes":
            self.action_allow_once()
        elif btn_id == "btn-always":
            self.action_allow_session()
        else:
            self.action_reject()

    def action_allow_once(self) -> None:
        self.dismiss("yes")

    def action_allow_session(self) -> None:
        if self.remember_rule:
            self.dismiss("always")

    def action_reject(self) -> None:
        self.dismiss("no")


class ResumeModal(ModalScreen[str | None]):
    """Modal picker listing recent saved sessions from :class:`Session`."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(self, sessions: list[dict[str, Any]], *, language: str = "en") -> None:
        super().__init__()
        self._sessions = sessions
        self._language = language

    def compose(self) -> Any:
        lang = self._language
        with Vertical(classes="modal-card"):
            yield Static(i18n_text("tui_resume_title", lang), classes="modal-title")
            if not self._sessions:
                yield Static(i18n_text("tui_resume_empty", lang))
            else:
                options = [
                    Option(
                        f"{item['name']}  ({i18n_text('tui_resume_turns', lang, turns=item['turns'])})  "
                        f"{item.get('preview', '')}".strip(),
                        id=str(item["name"]),
                    )
                    for item in self._sessions
                ]
                yield OptionList(*options, id="resume-list")
            yield Static(i18n_text("tui_resume_hint", lang), classes="modal-hint")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(str(event.option.id) if event.option.id else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class HelpModal(ModalScreen[None]):
    """Keyboard shortcuts and slash-command reference modal."""

    BINDINGS = [
        Binding("escape", "close_help", "Close", show=False),
        Binding("enter", "close_help", "Close", show=False),
        Binding("q", "close_help", "Close", show=False),
        Binding("f1", "close_help", "Close", show=False),
    ]

    def __init__(self, slash_entries: list[SlashEntry], *, language: str = "en") -> None:
        super().__init__()
        self._entries = slash_entries
        self._language = language

    def compose(self) -> Any:
        lang = self._language
        cmd_lines = "\n".join(f"  {entry.name:<14} {entry.summary}" for entry in self._entries)
        with Vertical(classes="modal-card"):
            yield Static(i18n_text("tui_help_title", lang), classes="modal-title")
            with VerticalScroll(classes="modal-preview"):
                yield Static(i18n_text("tui_help_shortcuts", lang))
                yield Static("")
                yield Static(cmd_lines, markup=False)
            yield Static(i18n_text("tui_help_close", lang), classes="modal-hint")

    def action_close_help(self) -> None:
        self.dismiss(None)
