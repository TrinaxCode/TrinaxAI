"""Full-screen Textual TUI entry helpers for ``trinaxai chat`` and ``trinaxai agent``."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Any

from trinaxai_cli.commands.chat_state import ChatState
from trinaxai_cli.session import Session
from trinaxai_cli.tui.theme import is_no_color


def _stream_is_tty(stream: Any) -> bool:
    try:
        return bool(stream is not None and stream.isatty())
    except Exception:
        return False


def should_use_tui(
    args: Any,
    *,
    stdin: Any = None,
    stdout: Any = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Return True when the full-screen Textual TUI should be launched."""
    if bool(getattr(args, "classic", False)):
        return False
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    if not (_stream_is_tty(in_stream) and _stream_is_tty(out_stream)):
        return False
    env = os.environ if environ is None else environ
    return (env.get("TERM") or "").strip().lower() != "dumb"


def run_chat_tui(
    args: Any,
    client: Any,
    ui: Any,
    config: Any,
    state: ChatState,
    session: Session,
    session_name: str,
    messages: list[dict[str, Any]],
) -> int:  # pragma: no cover - interactive terminal mainloop glue
    from trinaxai_cli.tui.app import TrinaxTUIApp

    app = TrinaxTUIApp(
        kind="chat",
        client=client,
        config=config,
        session=session,
        session_name=session_name,
        messages=messages,
        chat_state=state,
        args=args,
        language=str(getattr(ui, "language", "en")),
        no_color=is_no_color(ui),
    )
    result = app.run()
    return int(result) if result is not None else 0


def run_agent_tui(
    args: Any,
    client: Any,
    ui: Any,
    config: Any,
    engine: Any,
    session: Session,
    session_name: str,
    messages: list[dict[str, Any]],
    *,
    resumed: bool = False,
) -> int:  # pragma: no cover - interactive terminal mainloop glue
    from trinaxai_cli.tui.app import TrinaxTUIApp

    app = TrinaxTUIApp(
        kind="agent",
        client=client,
        config=config,
        session=session,
        session_name=session_name,
        messages=messages,
        engine=engine,
        args=args,
        language=str(getattr(ui, "language", "en")),
        no_color=is_no_color(ui),
        resumed=resumed,
    )
    result = app.run()
    return int(result) if result is not None else 0


__all__ = ["run_agent_tui", "run_chat_tui", "should_use_tui"]
