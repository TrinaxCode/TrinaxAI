from __future__ import annotations

from typing import Any

from trinaxai.core import (
    CLOUD_MODEL_NOTICE,
    CLOUD_MODELS,
    detect_hardware,
    normalize_profile,
    profile_model_names,
    select_profile,
)
from trinaxai_cli.commands import _system


def _format_size(value: Any) -> str:
    """Ollama reports sizes in bytes; show them the way people read them."""
    try:
        size = float(value)
    except (TypeError, ValueError):
        return str(value or "")
    if size <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def run(args: Any, client: Any, ui: Any, config: Any) -> int:
    base = _system.env_value("OLLAMA_BASE_URL") or "http://localhost:11434"
    rows: list[list[str]] = []
    installed: set[str] = set()
    try:
        for model in client.list_ollama_models(base):
            name = str(model.get("name", ""))
            if name:
                installed.add(name)
                detail = CLOUD_MODEL_NOTICE if name.endswith(":cloud") else _format_size(model.get("size"))
                rows.append([name, "installed", detail])
    except Exception as exc:
        ui.failure("Model listing", exc)
        ui.info("Start TrinaxAI with: trinaxai start")

    profile = normalize_profile(_system.env_value("TRINAXAI_PROFILE")) or select_profile(detect_hardware())
    for name in profile_model_names(profile):
        if name not in installed:
            rows.append([name, "recommended", f"ollama pull {name}"])
    for name in CLOUD_MODELS:
        if name not in installed:
            rows.append([name, "opt-in", CLOUD_MODEL_NOTICE])
    ui.table(["model", "status", "detail"], rows, title="TrinaxAI models")
    return 0
