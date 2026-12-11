"""``trinaxai doctor`` reports the voice backends and how to repair them."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from trinaxai_cli.commands import doctor


def _probe_result(monkeypatch, payload, returncode=0):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append({"cmd": cmd, **kwargs})
        if isinstance(payload, BaseException):
            raise payload
        return subprocess.CompletedProcess(cmd, returncode, stdout=payload, stderr="")

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    return calls


def test_voice_row_reports_both_backends(monkeypatch, tmp_path):
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    calls = _probe_result(monkeypatch, "loading\n" + json.dumps({"stt": "mlx-whisper", "tts": "say", "fix": "x"}))

    assert doctor._voice_check(tmp_path) == (True, "STT mlx-whisper, TTS say")
    # The probe runs with the installation's own interpreter, in the installation directory.
    assert calls[0]["cmd"][0] == str(python)
    assert calls[0]["cwd"] == str(tmp_path)
    assert calls[0]["timeout"] > 0


def test_voice_row_names_what_is_missing_and_the_fix(monkeypatch, tmp_path):
    _probe_result(monkeypatch, json.dumps({"stt": None, "tts": "say", "fix": "trinaxai update"}))
    monkeypatch.setattr(doctor._system, "load_dotenv_values", lambda: {})

    ok, detail = doctor._voice_check(tmp_path)

    assert ok is False
    assert detail == "STT missing, TTS say; fix: trinaxai update (or trinaxai setup, then choose repair)"


def test_voice_row_explains_an_opt_out(monkeypatch, tmp_path):
    _probe_result(monkeypatch, json.dumps({"stt": None, "tts": None, "fix": "trinaxai update"}))
    monkeypatch.setattr(doctor._system, "load_dotenv_values", lambda: {"TRINAXAI_INSTALL_VOICE": "0"})

    ok, detail = doctor._voice_check(tmp_path)

    assert ok is False
    assert detail.startswith("STT missing, TTS missing; voice was skipped at install (--no-voice)")
    assert "TRINAXAI_INSTALL_VOICE=1 trinaxai update" in detail


@pytest.mark.parametrize(
    ("payload", "returncode"),
    [("not json", 0), ("", 1), (subprocess.TimeoutExpired("python", 30), 0), (OSError("no python"), 0)],
)
def test_voice_row_survives_a_broken_probe(monkeypatch, tmp_path, payload, returncode):
    _probe_result(monkeypatch, payload, returncode)

    ok, detail = doctor._voice_check(tmp_path)

    assert ok is False
    assert detail == "cannot determine the voice backends; fix: trinaxai update"


def test_voice_row_without_an_installation(monkeypatch):
    calls = _probe_result(monkeypatch, "{}")

    assert doctor._voice_check(None) == (False, "installation not found; fix: trinaxai setup")
    assert calls == []


def test_voice_probe_python_falls_back_to_the_current_interpreter(tmp_path):
    assert doctor._installation_python(tmp_path) == sys.executable
    windows = tmp_path / ".venv" / "Scripts" / "python.exe"
    windows.parent.mkdir(parents=True)
    windows.write_text("", encoding="utf-8")
    assert doctor._installation_python(tmp_path) == str(windows)


def test_doctor_lists_voice_as_a_non_critical_row(monkeypatch, capsys):
    monkeypatch.setattr(doctor._system, "project_root", lambda: None)
    monkeypatch.setattr(doctor._system, "service_manager", lambda: Path("missing"))
    monkeypatch.setattr(doctor._system, "env_value", lambda _key: "")
    monkeypatch.setattr(doctor, "_find_ollama", lambda: None)
    monkeypatch.setattr(doctor, "_ollama_api_ok", lambda _url: False)
    monkeypatch.setattr(doctor, "_voice_check", lambda _root: (False, "STT missing, TTS say; fix: trinaxai update"))
    client = SimpleNamespace(
        base_url="http://127.0.0.1:3333",
        health=lambda: {"indexed": True, "projects": [], "collections": []},
        stats=lambda: {},
        memory_summary=lambda: {},
    )

    doctor.run(SimpleNamespace(json=True, strict=False), client, SimpleNamespace(), None)
    checks = json.loads(capsys.readouterr().out)["checks"]
    voice = next(check for check in checks if check["check"] == "Voice")

    assert voice == {
        "check": "Voice",
        "ok": False,
        "critical": False,
        "detail": "STT missing, TTS say; fix: trinaxai update",
        "status": "WARN",
    }
