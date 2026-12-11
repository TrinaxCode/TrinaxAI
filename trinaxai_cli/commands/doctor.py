"""``trinaxai doctor`` — quick local health check."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any

from trinaxai.core import normalize_http_base_url
from trinaxai_cli.commands import _system
from trinaxai_cli.processes import run_process_group


def _process_command(pid: int | None) -> str:
    """Best-effort command line lookup without mutating the inspected process."""
    if not pid or pid <= 0:
        return ""
    proc_path = f"/proc/{pid}/cmdline"
    try:
        with open(proc_path, "rb") as stream:
            return stream.read(64 * 1024).replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        pass
    if os.name == "nt":
        return ""
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _frontend_mode_from_command(command: str) -> str | None:
    normalized = " ".join(command.lower().split())
    # ``npm run preview`` and ``npm run serve`` are the same script (chat-pwa/package.json), so
    # a unit written by an older installer that still calls ``preview`` is serving, not drifting.
    if "node server.mjs" in normalized or "chat-pwa/server.mjs" in normalized:
        return "serve"
    if "npm run preview" in normalized or "npm run serve" in normalized:
        return "serve"
    if "vite preview" in normalized:
        return "preview"
    if ("vite" in normalized and "--host" in normalized) or "npm run dev" in normalized:
        return "dev"
    return None


def _safe_backend_command(command: str) -> bool | None:
    normalized = " ".join(command.lower().split())
    if not normalized:
        return None
    try:
        tokens = shlex.split(normalized)
    except ValueError:
        tokens = normalized.split()
    for index, token in enumerate(tokens):
        if token == "--host" and index + 1 < len(tokens):
            host = tokens[index + 1]
        elif token.startswith("--host="):
            host = token.partition("=")[2]
        else:
            continue
        # This is a validation check, not a bind operation.
        if host == "0.0.0.0" or host in {"::", "[::]"}:  # nosec B104
            return False
        if host == "localhost" or host.startswith("127.") or host in {"::1", "[::1]"}:
            return True
    return None


def _find_ollama() -> str | None:
    candidates = [
        shutil.which("ollama"),
        "/usr/local/bin/ollama",
        "/usr/bin/ollama",
        "/snap/bin/ollama",
        "/opt/homebrew/bin/ollama",
        os.path.expanduser("~/bin/ollama"),
        os.path.expanduser("~/.ollama/bin/ollama"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _ollama_api_ok(base_url: str = "http://127.0.0.1:11434") -> bool:
    base_url = normalize_http_base_url(base_url)
    if not base_url:
        return False
    try:
        # base_url is restricted to HTTP(S) with a host above.
        with urllib.request.urlopen(f"{base_url}/api/tags", timeout=3) as response:  # nosec B310
            return 200 <= int(response.status) < 300
    except (OSError, urllib.error.URLError, ValueError):
        return False


# Runs inside the installation's own interpreter: the CLI may live in another environment.
_VOICE_PROBE = "import json\nfrom app.services.voice_service import voice_status\nprint(json.dumps(voice_status()))"
_VOICE_PROBE_TIMEOUT = 30
_VOICE_REPAIR = "trinaxai setup, then choose repair"


def _installation_python(root: Any) -> str:
    for candidate in (root / ".venv" / "bin" / "python", root / ".venv" / "Scripts" / "python.exe"):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def _voice_check(root: Any) -> tuple[bool, str]:
    """Report the speech-to-text and text-to-speech backends, and the command that repairs them."""
    if root is None:
        return False, "installation not found; fix: trinaxai setup"
    try:
        result = subprocess.run(
            [_installation_python(root), "-c", _VOICE_PROBE],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=_VOICE_PROBE_TIMEOUT,
            check=False,
        )
        lines = (result.stdout or "").strip().splitlines() if result.returncode == 0 else []
        status = json.loads(lines[-1]) if lines else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        status = None
    if not isinstance(status, dict):
        return False, "cannot determine the voice backends; fix: trinaxai update"
    stt = status.get("stt") or "missing"
    tts = status.get("tts") or "missing"
    detail = f"STT {stt}, TTS {tts}"
    if stt != "missing" and tts != "missing":
        return True, detail
    if _system.load_dotenv_values().get("TRINAXAI_INSTALL_VOICE") == "0":
        return (
            False,
            f"{detail}; voice was skipped at install (--no-voice); fix: TRINAXAI_INSTALL_VOICE=1 trinaxai update",
        )
    return False, f"{detail}; fix: {status.get('fix') or 'trinaxai update'} (or {_VOICE_REPAIR})"


def run(args: Any, client: Any, ui: Any, config: Any) -> int:
    checks: list[dict[str, Any]] = []
    json_output = bool(getattr(args, "json", False))
    # A health check probes a possibly-dead backend on purpose, and issues
    # several GETs that _send retries once each. At the shared 30s timeout a
    # single unreachable endpoint can outlast the whole diagnosis, so shorten
    # it here: _send reads self.timeout per request.
    try:
        client_timeout = float(getattr(client, "timeout", 0) or 0)
    except (TypeError, ValueError):
        client_timeout = 0.0
    if client_timeout > 5.0:
        client.timeout = 5.0

    def add(
        name: str,
        ok: bool,
        detail: str,
        *,
        critical: bool = False,
        status: str | None = None,
    ) -> None:
        check = {"check": name, "ok": ok, "critical": critical, "detail": detail}
        if status is not None:
            check["status"] = status
        checks.append(check)

    from trinaxai.indexing.storage import configured_embedding_notice

    try:
        if notice := configured_embedding_notice():
            add("Document index", False, notice, status="stale")
    except (OSError, RuntimeError) as exc:
        add("Document index", False, str(exc))

    add("Python package", True, "CLI import works", critical=True)
    root = _system.project_root()
    add("Install root", root is not None, str(root) if root else "set TRINAXAI_HOME or reinstall", critical=True)
    add("Service manager", _system.service_manager().is_file(), str(_system.service_manager()), critical=True)
    ollama_path = _find_ollama()
    ollama_api = _ollama_api_ok(_system.env_value("OLLAMA_BASE_URL") or "http://127.0.0.1:11434")
    add(
        "Ollama command",
        bool(ollama_path or ollama_api),
        ollama_path or ("running API detected" if ollama_api else "install/start Ollama"),
        critical=True,
    )

    try:
        if root is None:
            raise FileNotFoundError("full TrinaxAI installation not found")
        status = run_process_group(
            [
                sys.executable,
                str(_system.service_manager()),
                "status",
                "--base-dir",
                str(root),
                "--json",
            ],
            capture_output=True,
            text=True,
            # A health check must answer quickly: a slow service_manager is
            # itself the diagnosis. 30s outlived every caller's own timeout,
            # so the outer one fired first and the degraded path never ran.
            timeout=10,
            check=False,
        )
        service_items = json.loads(status.stdout or "[]") if status.returncode == 0 else []
        services_ok = bool(service_items) and all(bool(item.get("running")) for item in service_items)
        detail = (
            ", ".join(
                f"{item.get('display_name') or item.get('name')}={'running' if item.get('running') else 'stopped'}"
                for item in service_items
            )
            or (status.stderr or "no service status").strip()
        )
        add("Services", services_ok, detail[:220], critical=True)

        by_name = {str(item.get("name")): item for item in service_items}
        frontend = by_name.get("trinaxai-frontend", {})
        frontend_command = _process_command(frontend.get("pid"))
        actual_mode = _frontend_mode_from_command(frontend_command)
        expected_mode = (_system.load_dotenv_values().get("TRINAXAI_FRONTEND_MODE") or "serve").lower()
        if frontend.get("running"):
            mode_ok = actual_mode is None or actual_mode == expected_mode
            add(
                "Frontend mode",
                mode_ok,
                f"expected={expected_mode}, actual={actual_mode or 'unavailable'}",
                critical=True,
            )

        backend = by_name.get("rag_api", {})
        backend_command = _process_command(backend.get("pid"))
        safe_bind = _safe_backend_command(backend_command)
        if backend.get("running"):
            add(
                "Backend bind",
                safe_bind is not False,
                "loopback or enforced" if safe_bind is not False else "unsafe non-loopback listener",
                critical=True,
            )
    except Exception as exc:
        add("Services", False, str(exc), critical=True)

    voice_ok, voice_detail = _voice_check(root)
    add("Voice", voice_ok, voice_detail, status="OK" if voice_ok else "WARN")

    try:
        from trinaxai_agent.tools import shell_sandbox_status

        sandbox_ok, sandbox_detail = shell_sandbox_status()
        add("Agent shell sandbox", sandbox_ok, sandbox_detail, status="OK" if sandbox_ok else "INFO")
    except Exception as exc:  # noqa: BLE001 - diagnostics must never abort the doctor
        add("Agent shell sandbox", False, f"cannot determine: {exc}", status="INFO")

    try:
        health = client.health()
        indexed = bool(health.get("indexed"))
        projects = health.get("projects", []) or []
        collections = health.get("collections", []) or []
        add("RAG API", True, client.base_url, critical=True)
        add(
            "Index built",
            indexed,
            "ready" if indexed else "run: trinaxai index .",
            # A fresh install is healthy but intentionally has no user files
            # yet. Keep the machine-readable `ok` value honest while avoiding
            # a misleading red failure in the human diagnostic table.
            status="OK" if indexed else "INFO",
        )
        add("Projects", True, str(len(projects)))
        add("Collections", True, ", ".join(c.get("id", "") for c in collections[:5]) or "none")
        try:
            stats = client.stats()
            add(
                "Usage stats",
                True,
                f"messages={stats.get('messages_total', 0)} tokens={stats.get('tokens_estimated', 0)}",
            )
        except Exception:
            pass
        try:
            mem = client.memory_summary()
            if mem.get("summary") and not json_output:
                ui.panel(mem.get("summary", ""), title="Memory summary")
        except Exception:
            pass
    except Exception as exc:
        # The unreachable-service error already says how to start it; do not repeat the hint.
        says_what_to_do = bool(getattr(exc, "recovery_included", False))
        add("RAG API", False, str(exc) if says_what_to_do else f"{exc}; run: trinaxai start", critical=True)

    healthy = all(check["ok"] for check in checks if check["critical"])
    if json_output:
        # Rich may hard-wrap long strings, which would corrupt JSON inside
        # quoted values. Machine output bypasses presentation formatting.
        sys.stdout.write(
            json.dumps({"healthy": healthy, "checks": checks}, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
    else:
        rows = [
            [check["check"], check.get("status") or ("OK" if check["ok"] else "FAIL"), check["detail"]]
            for check in checks
        ]
        ui.table(["check", "status", "detail"], rows, title="TrinaxAI doctor")
    if bool(getattr(args, "strict", False)):
        return 0 if healthy else 1
    # Human diagnostics remain non-fatal for compatibility; scripts should use
    # --strict (and usually --json) for a deterministic health gate.
    core_ok = all(
        check["ok"] for check in checks if check["check"] in {"Python package", "Install root", "Service manager"}
    )
    return 0 if core_ok else 1
