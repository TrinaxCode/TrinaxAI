from __future__ import annotations

from typing import Any

from trinaxai_cli.commands import _system
from trinaxai_cli.i18n import text


def run(args: Any, client: Any, ui: Any, config: Any) -> int:
    ai_only = bool(getattr(args, "ai_only", False))
    action = "stop-ai" if ai_only else "stop-all"
    language = getattr(ui, "language", "en")
    target = text("stop_ai_target" if ai_only else "stop_all_target", language)
    if not getattr(args, "yes", False) and not ui.confirm(text("stop_confirm", language, target=target), default=False):
        ui.info(text("cancelled", language))
        return 0
    ui.info(text("stopping", language, target=target))
    if not ai_only and not getattr(args, "recovery", False):
        return _system.run_service_action(action, ui, timeout=180, extra_args=["--no-recovery"])
    return _system.run_service_action(action, ui, timeout=180)
