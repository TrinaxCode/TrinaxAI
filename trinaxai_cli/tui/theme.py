"""TrinaxAI brand dark theme, NO_COLOR fallback and TCSS stylesheet for the TUI."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from textual.theme import Theme

from trinaxai_cli.branding import BRAND_BLUE, USER_ACCENT

# TrinaxAI brand palette (#006bbd / #4493F8 from README badges + branding.py).
BRAND_PRIMARY = "#006bbd"
BRAND_ACCENT = "#4493F8"
BRAND_SURFACE = "#0f172a"
BRAND_BACKGROUND = "#0b1120"
BRAND_PANEL = "#162033"

BRAND_DARK_THEME = Theme(
    name="trinaxai-dark",
    primary=BRAND_PRIMARY,
    secondary=BRAND_BLUE,
    accent=BRAND_ACCENT,
    foreground="#e2e8f0",
    background=BRAND_BACKGROUND,
    surface=BRAND_SURFACE,
    panel=BRAND_PANEL,
    success=USER_ACCENT,
    warning="#f59e0b",
    error="#f87171",
    dark=True,
)

BRAND_MONO_THEME = Theme(
    name="trinaxai-mono",
    primary="ansi_default",
    secondary="ansi_default",
    accent="ansi_default",
    foreground="ansi_default",
    background="ansi_default",
    surface="ansi_default",
    panel="ansi_default",
    dark=True,
    ansi=True,
)


def is_no_color(ui: Any = None, environ: Mapping[str, str] | None = None) -> bool:
    """Return True when ANSI colour output is disabled by flag, console or env."""
    env = os.environ if environ is None else environ
    if env.get("NO_COLOR") or env.get("TRINAXAI_NO_COLOR"):
        return True
    return ui is not None and getattr(ui, "_color_enabled", True) is False


APP_CSS = """
Screen {
    layout: vertical;
    background: $background;
    color: $foreground;
}

#header-bar {
    height: auto;
    min-height: 1;
    padding: 0 2;
    background: $surface;
    border-bottom: solid $primary;
    color: $foreground;
}

#transcript {
    height: 1fr;
    padding: 1 2;
    background: $background;
    scrollbar-gutter: stable;
}

.msg-bubble {
    height: auto;
    margin: 0 0 1 0;
    padding: 0 1;
}

.msg-user {
    border-left: heavy $success;
    background: $surface;
}

.msg-assistant {
    border-left: heavy $accent;
}

.msg-notice {
    color: $text-muted;
    margin: 0 0 1 0;
    padding: 0 1;
}

.msg-warn {
    color: $warning;
}

.msg-error {
    color: $error;
}

.msg-role {
    text-style: bold;
    margin-bottom: 0;
}

.msg-role-user {
    color: $success;
}

.msg-role-assistant {
    color: $accent;
}

.tool-block {
    height: auto;
    margin: 0 0 1 1;
    padding: 0 1;
    border-left: solid $primary;
    background: $surface;
}

.tool-block-failed {
    border-left: solid $error;
}

.tool-header {
    text-style: bold;
}

.tool-preview {
    color: $text-muted;
}

.tool-preview-failed {
    color: $error;
}

.tool-details {
    margin: 0;
    padding: 0;
    border: none;
    background: transparent;
}

.diff-view {
    height: auto;
    padding: 0 1;
    background: $panel;
}

#completion-list {
    height: auto;
    max-height: 10;
    margin: 0 2;
    border: round $accent;
    background: $surface;
    display: none;
}

#composer-box {
    height: auto;
    min-height: 3;
    max-height: 8;
    margin: 0 2;
    border: round $primary;
    background: $surface;
    padding: 0 1;
}

#composer-box:focus-within {
    border: round $accent;
}

#composer {
    height: auto;
    min-height: 1;
    max-height: 6;
    border: none;
    background: transparent;
}

#status-bar {
    height: 1;
    padding: 0 2;
    background: $panel;
    color: $text-muted;
}

ApprovalModal, ResumeModal, HelpModal {
    align: center middle;
}

.modal-card {
    width: 84;
    max-width: 92%;
    height: auto;
    max-height: 85%;
    padding: 1 2;
    border: round $accent;
    background: $surface;
}

.modal-title {
    text-style: bold;
    color: $accent;
    margin-bottom: 1;
}

.modal-kind {
    color: $warning;
    text-style: bold;
    margin-bottom: 1;
}

.modal-preview {
    height: auto;
    max-height: 16;
    margin-bottom: 1;
    padding: 0 1;
    background: $panel;
}

.modal-actions {
    height: auto;
    margin-top: 1;
    align-horizontal: left;
}

.modal-actions Button {
    margin-right: 1;
}

.modal-hint {
    color: $text-muted;
    margin-top: 1;
}

#resume-list {
    height: auto;
    max-height: 16;
    margin-bottom: 1;
}
"""
