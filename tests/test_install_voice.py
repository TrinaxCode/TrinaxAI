"""Installers and updaters install the voice dependencies by default, with hashes and an opt-out."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL_SH = (ROOT / "install.sh").read_text(encoding="utf-8")
UPDATE_SH = (ROOT / "update.sh").read_text(encoding="utf-8")
INSTALL_PS1 = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
UPDATE_PS1 = (ROOT / "update.ps1").read_text(encoding="utf-8-sig")
VOICE_LOCK = (ROOT / "requirements-voice.lock").read_text(encoding="utf-8")
BASE_LOCK = (ROOT / "requirements.lock").read_text(encoding="utf-8")


def _bash(script: str, *args: str, env: dict[str, str] | None = None, cwd: Path = ROOT) -> str:
    if os.name == "nt":
        pytest.skip("the POSIX installers are exercised on Linux and macOS")
    environment = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(cwd), "NO_COLOR": "1"}
    environment.update(env or {})
    result = subprocess.run(
        ["bash", str(ROOT / script), *args],
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _function(source: str, name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", source, re.S | re.M)
    assert match, f"{name} is missing"
    return match.group(0)


def _run_function(source: str, name: str, body: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    script = tmp_path / "harness.sh"
    script.write_text(
        "set -euo pipefail\n"
        'print_ok() { echo "OK $*"; }\nprint_warn() { echo "WARN $*"; }\nprint_info() { echo "INFO $*"; }\n'
        'tr_text() { echo "$1"; }\n' + _function(source, name) + body,
        encoding="utf-8",
    )
    (tmp_path / "requirements-voice.lock").write_text("faster-whisper==1 --hash=sha256:00\n", encoding="utf-8")
    if os.name == "nt":
        pytest.skip("the POSIX installers are exercised on Linux and macOS")
    return subprocess.run(["bash", str(script)], cwd=tmp_path, capture_output=True, text=True, timeout=30, check=False)


# ── install.sh ──


def test_install_plan_includes_voice_by_default():
    assert "Install voice (speech-to-text, call mode): Yes" in _bash("install.sh", "--dry-run", "--language", "en")


@pytest.mark.parametrize(
    ("args", "env"),
    [(("--no-voice",), {}), ((), {"TRINAXAI_INSTALL_VOICE": "0"})],
)
def test_install_plan_honors_the_voice_opt_out(args, env):
    output = _bash("install.sh", "--dry-run", "--language", "en", *args, env=env)
    assert "Install voice (speech-to-text, call mode): No" in output


def test_install_plan_is_localized_and_help_documents_the_flag():
    assert "Instalar voz (dictado y modo llamada): Sí" in _bash("install.sh", "--dry-run", "--language", "es")
    assert "--no-voice" in _bash("install.sh", "--help", "--language", "en")


def test_install_voice_step_installs_the_hashed_lock_and_never_fails_the_setup(tmp_path):
    failing = _run_function(
        INSTALL_SH,
        "install_voice_dependencies",
        'python() { echo "python $*"; return 1; }\nINSTALL_VOICE=1\ninstall_voice_dependencies\necho done\n',
        tmp_path,
    )
    assert failing.returncode == 0, failing.stderr
    assert "python -m pip install --require-hashes --no-deps -r requirements-voice.lock" in failing.stdout
    assert "WARN Voice dependencies could not be installed" in failing.stdout
    assert failing.stdout.rstrip().endswith("done")

    skipped = _run_function(
        INSTALL_SH,
        "install_voice_dependencies",
        'python() { echo "python $*"; }\nINSTALL_VOICE=0\ninstall_voice_dependencies\n',
        tmp_path,
    )
    assert "python" not in skipped.stdout
    assert "INFO Voice dependencies skipped" in skipped.stdout


def test_install_persists_the_voice_choice_and_forwards_it_to_windows():
    assert "TRINAXAI_INSTALL_VOICE=$INSTALL_VOICE" in INSTALL_SH
    assert "set_env_file_value TRINAXAI_INSTALL_VOICE" in INSTALL_SH
    assert INSTALL_SH.count('[ "$INSTALL_VOICE" = "1" ] || PS_ARGS+=("-NoVoice")') == 2
    assert "install_voice_dependencies\n" in INSTALL_SH.split("# ── 4. PWA Frontend ──")[0]


# ── update.sh ──


def test_update_dry_run_adds_voice_unless_the_install_opted_out(tmp_path):
    (tmp_path / ".env").write_text("TRINAXAI_PWA_HOST=127.0.0.1\n", encoding="utf-8")
    output = _bash("update.sh", "--dry-run", "--language", "en", env={"TRINAXAI_UPDATE_ROOT": str(tmp_path)})
    assert "Would install the voice dependencies (speech-to-text, call mode)" in output

    (tmp_path / ".env").write_text("TRINAXAI_INSTALL_VOICE=0\n", encoding="utf-8")
    output = _bash("update.sh", "--dry-run", "--language", "en", env={"TRINAXAI_UPDATE_ROOT": str(tmp_path)})
    assert "Voice dependencies skipped (TRINAXAI_INSTALL_VOICE=0)" in output

    output = _bash(
        "update.sh",
        "--dry-run",
        "--language",
        "en",
        env={"TRINAXAI_UPDATE_ROOT": str(tmp_path), "TRINAXAI_INSTALL_VOICE": "1"},
    )
    assert "Would install the voice dependencies" in output


def test_update_voice_step_is_non_fatal_and_respects_the_opt_out(tmp_path):
    body = (
        'PYTHON_CMD=(fakepython)\nfakepython() { echo "python $*"; return 1; }\n'
        'env_value() { echo "${FAKE_ENV_VOICE:-}"; }\n'
        "update_voice_dependencies\necho done\n"
    )
    failing = _run_function(UPDATE_SH, "update_voice_dependencies", body, tmp_path)
    assert failing.returncode == 0, failing.stderr
    assert "python -m pip install --require-hashes --no-deps -r requirements-voice.lock" in failing.stdout
    assert "WARN Voice dependencies could not be installed" in failing.stdout
    assert failing.stdout.rstrip().endswith("done")

    opted_out = _run_function(UPDATE_SH, "update_voice_dependencies", "FAKE_ENV_VOICE=0\n" + body, tmp_path)
    assert "python" not in opted_out.stdout
    assert "INFO Voice dependencies skipped" in opted_out.stdout


def test_update_runs_the_voice_step_after_the_locked_install():
    python_step = UPDATE_SH.split('print_step "Python Dependencies"', 2)[2]
    assert python_step.index("requirements.lock") < python_step.index("update_voice_dependencies\n")


# ── PowerShell ──


def test_windows_installer_has_the_opt_out_and_a_non_fatal_hashed_voice_install():
    assert "[switch]$NoVoice" in INSTALL_PS1
    assert 'if ($NoVoice) { $Forward += "-NoVoice" }' in INSTALL_PS1
    assert '"--require-hashes", "--no-deps", "-r", "requirements-voice.lock"' in INSTALL_PS1
    assert 'Set-EnvFileValue ".env" "TRINAXAI_INSTALL_VOICE"' in INSTALL_PS1
    assert "Install voice (speech-to-text, call mode)" in INSTALL_PS1


def test_windows_updater_adds_voice_unless_opted_out():
    assert '"--require-hashes", "--no-deps", "-r", "requirements-voice.lock"' in UPDATE_PS1
    assert "TRINAXAI_INSTALL_VOICE" in UPDATE_PS1
    assert "Voice dependencies could not be installed" in UPDATE_PS1


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="pwsh is not installed")
def test_windows_installer_dry_run_parses():  # pragma: no cover - needs PowerShell
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(ROOT / "install.ps1"), "-DryRun", "-NoVoice"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ── The lock ──


def _pins(text: str) -> dict[str, set[str]]:
    pins: dict[str, set[str]] = {}
    for match in re.finditer(r"^([a-z0-9._-]+)==([^ ;\\\n]+)", text, re.M):
        pins.setdefault(match.group(1), set()).add(match.group(2))
    return pins


def test_voice_lock_is_fully_hashed_and_consistent_with_the_base_lock():
    requirements = re.findall(r"^[a-z0-9._-]+==.*?(?=^[a-z0-9._-]+==|\Z)", VOICE_LOCK, re.S | re.M)
    assert requirements
    assert all("--hash=sha256:" in requirement for requirement in requirements)

    voice, base = _pins(VOICE_LOCK), _pins(BASE_LOCK)
    assert "faster-whisper" in voice and "mlx-whisper" in voice
    assert "torch" not in voice
    for name in set(voice) & set(base):
        assert voice[name] <= base[name], f"{name} differs from requirements.lock"


def test_voice_lock_markers_keep_mlx_on_apple_silicon_and_pyttsx3_off_macos():
    assert re.search(r"^mlx-whisper==\S+ ; platform_machine == 'arm64' and sys_platform == 'darwin'", VOICE_LOCK, re.M)
    assert re.search(r"^pyttsx3==\S+ ; sys_platform != 'darwin'", VOICE_LOCK, re.M)


def test_voice_requirements_document_how_the_lock_is_generated():
    source = (ROOT / "requirements-voice.txt").read_text(encoding="utf-8")
    assert "uv pip compile requirements-voice.txt" in source
    assert "--constraint requirements.lock" in source
    assert "--no-emit-package torch" in source
