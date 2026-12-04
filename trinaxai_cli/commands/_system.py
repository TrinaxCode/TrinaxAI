from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from trinaxai.core import normalize_http_base_url
from trinaxai_cli.i18n import translate
from trinaxai_cli.processes import run_process_group
from trinaxai_cli.runtime import find_install_root


def project_root() -> Path | None:
    return find_install_root()


def service_manager() -> Path:
    root = project_root()
    return root / "service_manager.py" if root else Path("service_manager.py")


def run_service_action(
    action: str,
    ui: Any,
    *,
    timeout: int = 120,
    extra_args: list[str] | None = None,
) -> int:
    root = project_root()
    script = service_manager()
    if root is None or not script.is_file():
        ui.error("Cannot locate the TrinaxAI installation. Set TRINAXAI_HOME or run the installer again.")
        return 1
    try:
        cmd = [sys.executable, str(script), action, "--base-dir", str(root), *(extra_args or ())]
        proc = run_process_group(
            cmd,
            cwd=str(root),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        ui.error(f"Timed out while running service action: {action}")
        return 1
    except OSError as exc:
        ui.failure("Service manager", exc)
        return 1

    output = (proc.stdout or "").strip()
    error = (proc.stderr or "").strip()
    language = getattr(ui, "language", "en")
    if output:
        ui.print("\n".join(translate(line, language) for line in output.splitlines()))
    if proc.returncode != 0:
        ui.error(
            "\n".join(translate(line, language) for line in error.splitlines())
            if error
            else translate(f"service action failed: {action}", language)
        )
        return proc.returncode or 1
    if error:
        ui.warn("\n".join(translate(line, language) for line in error.splitlines()))
    return 0


def load_dotenv_values() -> dict[str, str]:
    root = project_root()
    if root is None:
        return {}
    env_path = root / ".env"
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def masked(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def service_state() -> dict[str, Any]:
    root = project_root()
    if root is None:
        return {}
    path = root / "storage" / "service_state.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def env_value(key: str) -> str:
    value = os.environ.get(key) or load_dotenv_values().get(key, "")
    return normalize_http_base_url(value) if key == "OLLAMA_BASE_URL" else value
