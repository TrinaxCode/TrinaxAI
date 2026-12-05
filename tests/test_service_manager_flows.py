from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import service_manager as sm


def _completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr, args=[])


def _stop_sleep(_seconds):
    raise StopIteration


def test_systemctl_uses_passwordless_fallback_and_check(monkeypatch) -> None:
    calls = []
    responses = iter([_completed(1, stderr="denied"), _completed(0)])
    monkeypatch.setattr(sm.subprocess, "run", lambda command, **_kwargs: calls.append(command) or next(responses))
    monkeypatch.setattr(sm.shutil, "which", lambda name: "/usr/bin/sudo" if name == "sudo" else None)

    assert sm._run_systemctl(["start", "rag_api.service"]).returncode == 0
    assert calls[1][:3] == ["sudo", "-n", sm._SYSTEMCTL]

    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed(1, stderr="failed"))
    monkeypatch.setattr(sm.shutil, "which", lambda _name: None)
    with pytest.raises(subprocess.CalledProcessError):
        sm._run_systemctl(["start", "missing.service"], check=True)


def test_systemctl_status_query_does_not_try_sudo(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(sm.subprocess, "run", lambda command, **_kwargs: calls.append(command) or _completed(3))
    monkeypatch.setattr(sm.shutil, "which", lambda name: "/usr/bin/sudo" if name == "sudo" else None)

    assert sm._run_systemctl(["is-active", "trinaxai-frontend.service"]).returncode == 3
    assert calls == [[sm._SYSTEMCTL, "is-active", "trinaxai-frontend.service"]]


def test_systemd_backend_start_stop_status_and_direct_fallback(monkeypatch) -> None:
    backend = sm._SystemdBackend()
    monkeypatch.setattr(sm, "_systemd_units", lambda _name: ["primary.service", "legacy.service"])
    responses = iter([_completed(1), _completed(0)])
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: next(responses))
    assert backend.start("rag_api", command=["python"]).detail.endswith("(legacy.service)")

    responses = iter([_completed(0), _completed(1)])
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(sm, "_stop_by_name", lambda name: sm.ProcessState(name, False, detail="processes stopped"))
    stopped = backend.stop("rag_api")
    assert "primary.service" in stopped.detail and "processes stopped" in stopped.detail

    responses = iter([_completed(0), _completed(0, stdout="123\n")])
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: next(responses))
    assert backend.status("rag_api").pid == 123

    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(sm, "_start_direct", lambda name, **_kwargs: sm.ProcessState(name, True, pid=5))
    assert backend.start("rag_api", command=["python"]).pid == 5


def test_launchctl_backend_loads_existing_plist_and_falls_back(monkeypatch, tmp_path: Path) -> None:
    label = "com.trinaxai.rag_api"
    plist = tmp_path / "Library" / "LaunchAgents" / f"{label}.plist"
    plist.parent.mkdir(parents=True)
    plist.write_text("", encoding="utf-8")
    monkeypatch.setattr(sm.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed())
    # `stop` also looks for leftover processes: never let it see this machine's real ones.
    monkeypatch.setattr(sm, "_process_table", lambda: [])
    backend = sm._LaunchctlBackend()

    assert backend.start("rag_api", command=["python"]).running is True
    assert backend.status("rag_api").running is True
    assert backend.stop("rag_api").running is False

    plist.unlink()
    monkeypatch.setattr(sm, "_start_direct", lambda name, **_kwargs: sm.ProcessState(name, True, pid=9))
    assert backend.start("rag_api", command=["python"]).pid == 9


def test_direct_process_status_stop_and_start_failure_are_safe(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(sm, "_process_table", lambda: [sm._Proc(321, ("/x/.venv/bin/python", "rag_api.py"))])
    monkeypatch.setattr(sm, "_in_install", lambda _proc: True)
    monkeypatch.setattr(sm, "_ancestors", lambda: set())
    assert sm._pgrep_status("rag_api").pid == 321

    signals = []
    monkeypatch.setattr(sm, "_signal_process", lambda pid, sig: signals.append((pid, sig)))
    monkeypatch.setattr(sm, "_process_alive", lambda _pid: True)
    monkeypatch.setattr(sm.time, "sleep", lambda _seconds: None)
    assert sm._stop_by_name("rag_api").running is False
    assert signals == [(321, sm.signal.SIGTERM), (321, sm._SIGKILL)]

    log = tmp_path / "service.log"
    monkeypatch.setattr(sm.subprocess, "Popen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("denied")))
    result = sm._start_direct("rag_api", command=["python"], log_file=str(log))
    assert result.running is False and "denied" in result.detail


@pytest.mark.parametrize(
    ("system", "systemctl", "backend_type"),
    [
        ("Linux", "/usr/bin/systemctl", sm._SystemdBackend),
        ("Linux", None, sm._DirectBackend),
        ("Darwin", None, sm._LaunchctlBackend),
        ("Windows", None, sm._DirectBackend),
    ],
)
def test_backend_detection(monkeypatch, system: str, systemctl: str | None, backend_type: type) -> None:
    monkeypatch.setattr(sm.platform, "system", lambda: system)
    monkeypatch.setattr(sm.shutil, "which", lambda name: systemctl if name == "systemctl" else None)
    assert isinstance(sm._detect_backend(), backend_type)


def test_service_specs_cover_posix_and_windows_production(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(sm.shutil, "which", lambda name: f"/usr/bin/{name}")
    specs = sm._service_specs(str(tmp_path))
    assert specs["trinaxai-frontend"]["command"] == ["/usr/bin/npm", "run", "serve"]
    assert specs["ollama"]["command"][0] == "/usr/bin/ollama"

    monkeypatch.setattr(sm.sys, "platform", "win32")
    monkeypatch.setattr(sm, "_known_windows_executable", lambda name: f"C:/{name}.exe")
    specs = sm._service_specs(str(tmp_path))
    assert specs["trinaxai-frontend"]["command"][-1].endswith("server.mjs")


def test_start_named_reports_health_ready_pending_and_early_exit(monkeypatch, tmp_path: Path) -> None:
    backend = SimpleNamespace(
        status=lambda _name: sm.ProcessState("rag_api", False),
        start=lambda name, **_kwargs: sm.ProcessState(name, True, pid=10, detail="started"),
    )
    monkeypatch.setattr(sm, "_backend", backend)
    monkeypatch.setattr(sm, "_service_specs", lambda _base: {"rag_api": {"command": ["python"], "env": {}}})
    monkeypatch.setattr(sm, "_rag_health_url", lambda *_args: "http://127.0.0.1:3333/health")
    monkeypatch.setattr(sm, "_wait_for_http", lambda *_args, **_kwargs: True)
    assert "health ok" in sm._start_named(str(tmp_path), "rag_api").detail

    monkeypatch.setattr(sm, "_wait_for_http", lambda *_args, **_kwargs: False)
    pending_statuses = iter([sm.ProcessState("rag_api", False), sm.ProcessState("rag_api", True, pid=11)])
    backend.status = lambda _name: next(pending_statuses)
    assert "not ready yet" in sm._start_named(str(tmp_path), "rag_api").detail
    backend.status = lambda _name: sm.ProcessState("rag_api", False)
    assert "exited before health" in sm._start_named(str(tmp_path), "rag_api").detail

    backend.status = lambda _name: sm.ProcessState("rag_api", True, pid=12, detail="existing")
    assert "already running" in sm._start_named(str(tmp_path), "rag_api").detail


def test_public_lifecycle_orders_services_and_honors_privileged_wrapper(monkeypatch, tmp_path: Path) -> None:
    started = []
    stopped = []
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: None)
    monkeypatch.setattr(sm, "_write_ai_enabled", lambda *_args: None)
    monkeypatch.setattr(sm, "_set_ai_systemd_enabled", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(sm, "_start_named", lambda _base, name: started.append(name) or sm.ProcessState(name, True))
    monkeypatch.setattr(sm, "_stop_named", lambda name: stopped.append(name) or sm.ProcessState(name, False))
    monkeypatch.setattr(sm.time, "sleep", lambda _seconds: None)

    assert [item.name for item in sm.start_all(str(tmp_path))] == sm.STARTUP_ORDER
    assert [item.name for item in sm.start_frontend(str(tmp_path))] == [sm.FRONTEND_SERVICE]
    assert [item.name for item in sm.stop_ai(str(tmp_path))] == sm.AI_SHUTDOWN_ORDER

    elevated = [sm.ProcessState("start-ai", True)]
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: elevated)
    assert sm.start_ai(str(tmp_path)) is elevated

    failed_wrapper = [sm.ProcessState("reload-network", False)]
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: failed_wrapper)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/systemctl")
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: _completed(0))
    assert sm.reload_network(str(tmp_path))[0].running is True
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: _completed(1, stderr="denied"))
    assert sm.reload_network(str(tmp_path))[0].detail == "denied"

    backend = SimpleNamespace(stop=lambda name: sm.ProcessState(name, False))
    monkeypatch.setattr(sm, "_backend", backend)
    assert [item.name for item in sm.stop_all()] == sm.FULL_SHUTDOWN_ORDER


def test_start_actions_return_failure_when_a_service_does_not_start(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sm, "start_all", lambda _base: [sm.ProcessState("rag_api", False, detail="failed")])
    monkeypatch.setattr(sm, "start_ai", lambda _base: [sm.ProcessState("ollama", False, detail="failed")])
    monkeypatch.setattr(
        sm, "start_frontend", lambda _base: [sm.ProcessState("trinaxai-frontend", False, detail="failed")]
    )

    assert sm.main(["start", "--base-dir", str(tmp_path)]) == 1
    assert sm.main(["start-ai", "--base-dir", str(tmp_path)]) == 1
    assert sm.main(["start-frontend", "--base-dir", str(tmp_path)]) == 1


def test_stop_all_returns_failure_when_a_service_or_recovery_is_not_running(monkeypatch, tmp_path: Path) -> None:
    base = ["--base-dir", str(tmp_path)]
    monkeypatch.setattr(sm, "stop_all_for_base", lambda _base, **_kwargs: [sm.ProcessState("rag_api", True)])
    assert sm.main(["stop-all", *base]) == 1

    monkeypatch.setattr(sm, "stop_all_for_base", lambda _base, **_kwargs: [sm.ProcessState("recovery", False)])
    assert sm.main(["stop-all", *base]) == 1

    monkeypatch.setattr(
        sm,
        "stop_all_for_base",
        lambda _base, **_kwargs: [sm.ProcessState("rag_api", False), sm.ProcessState("recovery", True)],
    )
    assert sm.main(["stop-all", *base]) == 0


def test_privileged_wrapper_and_systemd_enable_failures(monkeypatch, tmp_path: Path) -> None:
    wrapper = tmp_path / "wrapper"
    wrapper.write_text("", encoding="utf-8")
    wrapper.chmod(0o700)
    monkeypatch.setattr(sm, "PRIVILEGED_LIFECYCLE_WRAPPER", wrapper)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(sm.os, "access", lambda *_args: True)
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/tool")
    monkeypatch.setattr(sm, "_write_ai_enabled", lambda *_args: None)
    monkeypatch.setattr(sm, "_system_state", lambda _base: "stopping")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed(0, stdout="ok"))
    assert sm._try_privileged_wrapper(str(tmp_path), "stop-ai")[0].running is False

    assert sm._try_privileged_wrapper(str(tmp_path), "start-ai")[0].running is True
    assert sm._read_service_state(str(tmp_path))["system_state"] == "running"

    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: _completed(1, stderr="denied"))
    assert "failed" in sm._systemd_set_enabled("rag_api", False, stop_now=True)


def test_linux_and_windows_autostart_round_trip(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    monkeypatch.setattr(sm.Path, "home", lambda: home)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/systemctl")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed())
    enabled = sm.enable_autostart(str(tmp_path))
    assert enabled.running is True
    assert (home / ".config" / "systemd" / "user" / "trinaxai.service").exists()
    assert sm.disable_autostart(str(tmp_path)).running is False

    appdata = tmp_path / "AppData"
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(sm.platform, "system", lambda: "Windows")
    monkeypatch.setattr(sm, "_windows_hidden_python", lambda value: value)
    enabled = sm.enable_autostart(str(tmp_path))
    assert enabled.running is True
    assert "TrinaxAI.vbs" in enabled.detail
    assert sm.disable_autostart(str(tmp_path)).running is False


def test_linux_autostart_escapes_systemd_special_paths(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    base_dir = tmp_path / "TrinaxAI %profile"
    base_dir.mkdir()
    monkeypatch.setattr(sm.Path, "home", lambda: home)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/systemctl")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed())

    result = sm.enable_autostart(str(base_dir))

    assert result.running is True
    service = (home / ".config" / "systemd" / "user" / "trinaxai.service").read_text(encoding="utf-8")
    escaped_base_dir = str(base_dir).replace("\\", "\\x5c").replace(" ", "\\x20").replace("%", "%%")
    assert "WorkingDirectory=" + escaped_base_dir in service


def test_supervisor_restarts_wanted_services_once(monkeypatch, tmp_path: Path) -> None:
    statuses = []
    monkeypatch.setattr(sm, "_read_ai_enabled", lambda _base: False)
    monkeypatch.setattr(sm, "_reap_zombie_children", lambda: None)
    monkeypatch.setattr(
        sm,
        "_backend",
        SimpleNamespace(status=lambda name: statuses.append(name) or sm.ProcessState(name, False)),
    )
    monkeypatch.setattr(sm, "_start_named", lambda _base, name: sm.ProcessState(name, True, detail="restarted"))
    monkeypatch.setattr(sm.time, "sleep", _stop_sleep)

    with pytest.raises(StopIteration):
        sm.watch(str(tmp_path), interval=5)
    assert statuses == [sm.FRONTEND_SERVICE]


def test_supervisor_backs_off_when_a_service_keeps_failing_to_start(monkeypatch, tmp_path: Path, capsys) -> None:
    attempts: list[str] = []
    clock = {"now": 1000.0}
    sleeps = {"count": 0}

    def fake_sleep(_seconds):
        clock["now"] += 15
        sleeps["count"] += 1
        if sleeps["count"] >= 12:
            raise StopIteration

    monkeypatch.setattr(sm, "_system_state", lambda _base: "running")
    monkeypatch.setattr(sm, "_read_ai_enabled", lambda _base: False)
    monkeypatch.setattr(sm, "_reap_zombie_children", lambda: None)
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(status=lambda name: sm.ProcessState(name, False)))
    monkeypatch.setattr(
        sm,
        "_start_named",
        lambda _base, name: attempts.append(name) or sm.ProcessState(name, False, detail="denied"),
    )
    monkeypatch.setattr(sm.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(sm.time, "sleep", fake_sleep)

    with pytest.raises(StopIteration):
        sm.watch(str(tmp_path), interval=15)

    # 12 cycles of 15s with a retry delay that doubles (30s, 60s, 120s, ...):
    # far fewer attempts than one per cycle.
    assert 1 <= len(attempts) <= 4
    assert "failed to start" in capsys.readouterr().out


def test_supervisor_never_asks_for_interactive_authentication(monkeypatch, tmp_path: Path) -> None:
    commands: list[list[str]] = []
    monkeypatch.setattr(sm.subprocess, "run", lambda command, **_kwargs: commands.append(command) or _completed(0))
    monkeypatch.setattr(sm.shutil, "which", lambda _name: None)

    sm._run_systemctl(["start", "trinaxai-frontend.service"])
    assert commands[-1] == [sm._SYSTEMCTL, "start", "trinaxai-frontend.service"]

    seen: list[list[str]] = []

    def fake_sleep(_seconds):
        sm._run_systemctl(["start", "trinaxai-frontend.service"])
        sm._run_systemctl(["is-active", "trinaxai-frontend.service"])
        seen.extend(commands[-2:])
        raise StopIteration

    monkeypatch.setattr(sm, "_system_state", lambda _base: "running")
    monkeypatch.setattr(sm, "_read_ai_enabled", lambda _base: False)
    monkeypatch.setattr(sm, "_reap_zombie_children", lambda: None)
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(status=lambda name: sm.ProcessState(name, True)))
    monkeypatch.setattr(sm.time, "sleep", fake_sleep)

    with pytest.raises(StopIteration):
        sm.watch(str(tmp_path), interval=5)

    assert seen[0] == [sm._SYSTEMCTL, "--no-ask-password", "start", "trinaxai-frontend.service"]
    assert seen[1] == [sm._SYSTEMCTL, "is-active", "trinaxai-frontend.service"]
    # The flag is restored once the supervisor stops, so interactive CLI use is unchanged.
    assert sm._INTERACTIVE_AUTH is True


def test_service_manager_cli_dispatches_every_public_action(monkeypatch, tmp_path: Path, capsys) -> None:
    running = sm.ProcessState("rag_api", True, pid=3, detail="ready")
    stopped = sm.ProcessState("rag_api", False, detail="stopped")
    monkeypatch.setattr(sm, "start_all", lambda _base: [running])
    monkeypatch.setattr(sm, "start_ai", lambda _base: [running])
    monkeypatch.setattr(sm, "start_frontend", lambda _base: [running])
    monkeypatch.setattr(sm, "stop_ai", lambda _base: [stopped])
    monkeypatch.setattr(sm, "stop_all_for_base", lambda _base, **_kwargs: [stopped])
    monkeypatch.setattr(sm, "status_all", lambda: [running])
    monkeypatch.setattr(sm, "watch", lambda _base, _interval: None)
    monkeypatch.setattr(sm, "enable_autostart", lambda _base: sm.ProcessState("autostart", True, detail="enabled"))
    monkeypatch.setattr(sm, "disable_autostart", lambda _base: sm.ProcessState("autostart", False, detail="disabled"))
    base = ["--base-dir", str(tmp_path)]

    for action in ("start", "start-ai", "start-frontend", "stop", "stop-ai", "stop-all", "watch"):
        assert sm.main([action, *base]) == 0

    assert sm.main(["stop-all", "--no-recovery", *base]) == 0

    assert sm.main(["status", "--json", *base]) == 0
    payload = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert payload[0]["display_name"] == "TrinaxAI RAG API"
    assert payload[0]["running"] is True

    assert sm.main(["enable-autostart", *base]) == 0
    assert sm.main(["disable-autostart", *base]) == 0


def test_status_text_uses_stable_display_name_for_rag_api(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setattr(
        sm,
        "status_all",
        lambda: [sm.ProcessState("rag_api", True, pid=3, detail="ready")],
    )

    assert sm.main(["status", "--base-dir", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "TrinaxAI RAG API: running" in output
    assert "rag_api: running" not in output


def test_watch_restarts_full_stack_and_ollama(monkeypatch, tmp_path: Path) -> None:
    started: list[str] = []
    monkeypatch.setattr(sm, "_system_state", lambda _base: "running")
    monkeypatch.setattr(sm, "_read_ai_enabled", lambda _base: True)
    monkeypatch.setattr(sm, "_reap_zombie_children", lambda: None)
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(status=lambda name: sm.ProcessState(name, False)))
    monkeypatch.setattr(
        sm,
        "_start_named",
        lambda _base, name: started.append(name) or sm.ProcessState(name, True, detail="restarted"),
    )
    monkeypatch.setattr(sm.time, "sleep", _stop_sleep)

    with pytest.raises(StopIteration):
        sm.watch(str(tmp_path), interval=5)

    assert started == sm.STARTUP_ORDER


def test_disable_autostart_removes_darwin_launch_agent(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    plist = home / "Library" / "LaunchAgents" / "com.trinaxcode.trinaxai.plist"
    plist.parent.mkdir(parents=True)
    plist.write_text("plist", encoding="utf-8")
    monkeypatch.setattr(sm.Path, "home", lambda: home)
    monkeypatch.setattr(sm.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed())

    result = sm.disable_autostart(str(tmp_path))

    assert not plist.exists()
    assert result.detail == "disabled launch agent"


def test_direct_backend_and_windows_process_paths(monkeypatch, tmp_path: Path) -> None:
    class StartupInfo:
        dwFlags = 0
        wShowWindow = 1

    monkeypatch.setattr(sm.sys, "platform", "win32")
    monkeypatch.setattr(sm.subprocess, "STARTUPINFO", StartupInfo, raising=False)
    monkeypatch.setattr(sm.subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    monkeypatch.setattr(sm.subprocess, "CREATE_NO_WINDOW", 2, raising=False)
    assert sm._windows_no_window_kwargs()["creationflags"] == 2

    calls = []
    monkeypatch.setattr(
        sm.subprocess,
        "run",
        lambda command, **kwargs: calls.append((command, kwargs)) or _completed(stdout="4321\n"),
    )
    status = sm._pgrep_status("rag_api")
    assert status.running and status.pid == 4321
    stopped = sm._stop_by_name("rag_api")
    assert stopped.running is False
    assert any(command[0] == "powershell" for command, _kwargs in calls)

    class Process:
        pid = 77

    monkeypatch.setattr(sm.subprocess, "Popen", lambda *_args, **_kwargs: Process())
    started = sm._start_direct(
        "rag_api",
        command=["python"],
        cwd=str(tmp_path),
        env={"TEST_FLAG": "yes"},
        log_file=str(tmp_path / "rag.log"),
    )
    assert started.pid == 77

    direct = sm._DirectBackend()
    monkeypatch.setattr(sm, "_start_direct", lambda name, **_kwargs: sm.ProcessState(name, True, pid=8))
    monkeypatch.setattr(sm, "_stop_by_name", lambda name: sm.ProcessState(name, False))
    monkeypatch.setattr(sm, "_pgrep_status", lambda name: sm.ProcessState(name, True, pid=8))
    assert direct.start("rag_api", command=["python"]).pid == 8
    assert direct.stop("rag_api").running is False
    assert direct.status("rag_api").running is True


def test_process_helpers_cover_fallbacks_and_zombie_reaping(monkeypatch) -> None:
    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(
        sm,
        "_process_table",
        lambda: (_ for _ in ()).throw(subprocess.TimeoutExpired("ps", 1)),
    )
    assert sm._pgrep_status("missing").detail == "process list unavailable"
    assert sm._stop_by_name("missing").detail == "process list unavailable"

    monkeypatch.setattr(sm, "_process_table", lambda: [])
    monkeypatch.setattr(sm, "PROCESS_PATTERNS", {"custom": ["one"]})
    monkeypatch.setattr(sm.time, "sleep", lambda _seconds: None)
    assert sm._stop_by_name("custom").running is False

    waited = iter([(9, 0), (0, 0)])
    monkeypatch.setattr(sm.os, "waitpid", lambda *_args: next(waited))
    monkeypatch.setattr(sm.os, "WNOHANG", 1, raising=False)
    sm._reap_zombie_children()

    monkeypatch.setattr(sm.os, "waitpid", lambda *_args: (_ for _ in ()).throw(ChildProcessError()))
    sm._reap_zombie_children()
    monkeypatch.setattr(sm.os, "waitpid", lambda *_args: (_ for _ in ()).throw(OSError()))
    sm._reap_zombie_children()


def test_environment_https_and_rag_command_helpers(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "# comment\nEMPTY\nTRINAXAI_PORT='4444'\nTRINAXAI_HOST=0.0.0.0\n",
        encoding="utf-8",
    )
    values = sm._read_env_file(str(tmp_path))
    assert values["TRINAXAI_PORT"] == "4444"
    monkeypatch.setenv("TRINAXAI_PORT", "5555")
    assert sm._service_env(str(tmp_path))["TRINAXAI_PORT"] == "5555"
    assert sm._frontend_script({"TRINAXAI_FRONTEND_MODE": "DEV"}) == "dev"
    assert sm._frontend_script({"TRINAXAI_FRONTEND_MODE": "other"}) == "serve"

    cert_dir = tmp_path / "chat-pwa" / "certs"
    cert_dir.mkdir(parents=True)
    (cert_dir / "localhost-key.pem").write_text("key", encoding="utf-8")
    (cert_dir / "localhost.pem").write_text("cert", encoding="utf-8")
    assert sm._rag_https_files(str(tmp_path))
    command = sm._rag_command(
        "python",
        str(tmp_path),
        {"TRINAXAI_HOST": "0.0.0.0", "TRINAXAI_PORT": "4444"},
    )
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert "--ssl-keyfile" in command
    unsafe = sm._rag_command(
        "python",
        str(tmp_path),
        {"TRINAXAI_HOST": "0.0.0.0", "TRINAXAI_UNSAFE_BIND_BACKEND": "yes"},
    )
    assert unsafe[unsafe.index("--host") + 1] == "0.0.0.0"

    assert sm._wait_for_http("file:///etc/passwd", timeout_seconds=0) is False
    assert sm._wait_for_http("http://example.com", timeout_seconds=0) is False
    assert sm._rag_health_url(str(tmp_path), {"TRINAXAI_PORT": "4444"}).startswith("https://")


def test_service_state_wrapper_and_platform_autostart_edges(monkeypatch, tmp_path: Path) -> None:
    assert sm._read_ai_enabled(str(tmp_path)) is True
    sm._write_ai_enabled(str(tmp_path), False)
    assert sm._read_ai_enabled(str(tmp_path)) is False

    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/tool")
    monkeypatch.setattr(sm, "PRIVILEGED_LIFECYCLE_WRAPPER", tmp_path / "missing")
    assert sm._try_privileged_wrapper(str(tmp_path), "start-ai") is None
    assert sm._try_privileged_wrapper(str(tmp_path), "invalid") is None

    home = tmp_path / "home"
    monkeypatch.setattr(sm.Path, "home", lambda: home)
    monkeypatch.setattr(sm.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed())
    enabled = sm.enable_autostart(str(tmp_path))
    assert enabled.running is True
    plist = home / "Library" / "LaunchAgents" / "com.trinaxcode.trinaxai.plist"
    assert plist.exists()
    assert sm.disable_autostart(str(tmp_path)).running is False
    assert not plist.exists()

    monkeypatch.setattr(sm.platform, "system", lambda: "Plan9")
    assert sm.enable_autostart(str(tmp_path)).running is False
    assert sm.disable_autostart(str(tmp_path)).detail == "autostart backend unavailable"


def test_windows_executable_and_systemd_status_edges(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sm.sys, "platform", "linux")
    assert sm._windows_hidden_python("/usr/bin/python") == "/usr/bin/python"

    monkeypatch.setattr(sm.sys, "platform", "win32")
    python = tmp_path / "python.exe"
    pythonw = tmp_path / "pythonw.exe"
    pythonw.write_text("", encoding="utf-8")
    assert sm._windows_hidden_python(str(python)) == str(pythonw)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    ollama = tmp_path / "Programs" / "Ollama" / "ollama.exe"
    ollama.parent.mkdir(parents=True)
    ollama.write_text("", encoding="utf-8")
    monkeypatch.setattr(sm.shutil, "which", lambda _name: None)
    assert sm._known_windows_executable("ollama") == str(ollama)
    assert sm._known_windows_executable("unknown") is None

    backend = sm._SystemdBackend()
    monkeypatch.setattr(sm, "_systemd_units", lambda _name: ["rag.service"])
    responses = iter([_completed(0), _completed(0, stdout="not-a-pid")])
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: next(responses))
    assert backend.status("rag_api").running is True
    monkeypatch.setattr(
        sm,
        "_run_systemctl",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("systemctl", 1)),
    )
    monkeypatch.setattr(sm, "_pgrep_status", lambda name: sm.ProcessState(name, False))
    assert backend.status("rag_api").running is False


def test_recovery_supervisor_and_port_edges(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(sm.os, "name", "posix")
    storage = tmp_path / "storage"
    storage.mkdir()
    pid_file = storage / "recovery.pid"
    pid_file.write_text("0", encoding="ascii")
    assert sm._recovery_pid(str(tmp_path)) is None
    pid_file.write_text("123", encoding="ascii")
    monkeypatch.setattr(sm.os, "kill", lambda *_args: (_ for _ in ()).throw(OSError()))
    assert sm._recovery_pid(str(tmp_path)) is None
    assert not pid_file.exists()

    pid_file.write_text("123", encoding="ascii")
    monkeypatch.setattr(sm.os, "kill", lambda *_args: None)
    assert sm._recovery_pid(str(tmp_path)) == 123
    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: sm.os.getpid())
    assert sm._stop_recovery(str(tmp_path)).detail == "not running"

    recovery_values = iter((123, None))
    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: next(recovery_values))
    killed = []
    monkeypatch.setattr(sm.os, "kill", lambda pid, signal: killed.append((pid, signal)))
    monkeypatch.setattr(sm.time, "monotonic", lambda: 0.0)
    assert sm._stop_recovery(str(tmp_path)).detail == "stopped"
    assert killed == [(123, 15)]

    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: 123)
    monkeypatch.setattr(sm.os, "kill", lambda *_args: (_ for _ in ()).throw(OSError()))
    assert sm._stop_recovery(str(tmp_path)).detail == "already stopped"

    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: 77)
    assert sm._start_recovery(str(tmp_path)).detail == "already running"
    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: None)
    monkeypatch.setattr(sm.subprocess, "Popen", lambda *_args, **_kwargs: SimpleNamespace(pid=77))
    started = sm._start_recovery(str(tmp_path))
    assert started.running and started.pid == 77
    monkeypatch.setattr(sm.subprocess, "Popen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("denied")))
    assert sm._start_recovery(str(tmp_path)).running is False

    calls = []

    class StartupInfo:
        pass

    monkeypatch.setattr(sm.sys, "platform", "win32")
    monkeypatch.setattr(sm.subprocess, "CREATE_NEW_PROCESS_GROUP", 1, raising=False)
    monkeypatch.setattr(sm.subprocess, "DETACHED_PROCESS", 2, raising=False)
    monkeypatch.setattr(sm.subprocess, "Popen", lambda command, **kwargs: calls.append((command, kwargs)))
    sm._start_supervisor(str(tmp_path))
    assert calls[-1][1]["creationflags"] == 3

    class Probe:
        def settimeout(self, _value):
            return None

        def connect_ex(self, _address):
            return 1

        def close(self):
            return None

    monkeypatch.setattr(sm.socket, "socket", lambda *_args: Probe())
    assert sm._wait_port_free(timeout=1) is True


def test_service_manager_platform_failure_edges(monkeypatch, tmp_path: Path) -> None:
    base = sm._Backend()
    with pytest.raises(NotImplementedError):
        base.start("x", command=["x"])
    with pytest.raises(NotImplementedError):
        base.stop("x")
    with pytest.raises(NotImplementedError):
        base.status("x")

    monkeypatch.setattr(sm.sys, "platform", "linux")
    assert sm._windows_no_window_kwargs() == {}

    backend = sm._SystemdBackend()
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(sm, "_start_direct", lambda name, **_kwargs: sm.ProcessState(name, True, pid=3))
    assert backend.start("rag_api", command=["python"]).pid == 3
    real_stop_by_name = sm._stop_by_name
    monkeypatch.setattr(sm, "_stop_by_name", lambda name: sm.ProcessState(name, False, detail="fallback"))
    assert backend.stop("rag_api").detail == "fallback"

    monkeypatch.setattr(sm.Path, "home", lambda: tmp_path)
    plist = tmp_path / "Library" / "LaunchAgents" / "com.trinaxai.rag_api.plist"
    plist.parent.mkdir(parents=True)
    plist.write_text("", encoding="utf-8")
    launch = sm._LaunchctlBackend()
    real_pgrep_status = sm._pgrep_status
    monkeypatch.setattr(
        sm.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.CalledProcessError(1, "load"))
    )
    monkeypatch.setattr(sm, "_start_direct", lambda name, **_kwargs: sm.ProcessState(name, True, pid=4))
    assert launch.start("rag_api", command=["python"]).pid == 4
    monkeypatch.setattr(sm, "_pgrep_status", lambda name: sm.ProcessState(name, False))
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed(1))
    assert launch.status("rag_api").running is False

    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(sm, "_pgrep_status", real_pgrep_status)
    monkeypatch.setattr(sm, "_process_table", lambda: [sm._Proc(321, ("python", "rag_api.py"))])
    monkeypatch.setattr(sm, "_in_install", lambda _proc: True)
    monkeypatch.setattr(sm, "_ancestors", lambda: set())
    assert sm._pgrep_status("rag_api").pid == 321
    monkeypatch.setattr(sm, "_process_table", lambda: (_ for _ in ()).throw(FileNotFoundError("ps")))
    assert real_stop_by_name("rag_api").detail == "process list unavailable"

    monkeypatch.setattr(sm.sys, "platform", "win32")
    sm._reap_zombie_children()
    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.shutil, "which", lambda name: "/usr/bin/sudo" if name == "sudo" else None)
    wrapper = tmp_path / "wrapper"
    wrapper.write_text("", encoding="utf-8")
    wrapper.chmod(0o700)
    monkeypatch.setattr(sm, "PRIVILEGED_LIFECYCLE_WRAPPER", wrapper)
    monkeypatch.setattr(sm.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(sm.os, "access", lambda *_args: True)
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed(1, stderr="denied"))
    assert sm._try_privileged_wrapper(str(tmp_path), "stop-ai")[0].detail == "denied"
    monkeypatch.setattr(
        sm.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("sudo", 1))
    )
    assert "failed" in sm._try_privileged_wrapper(str(tmp_path), "start-ai")[0].detail
    monkeypatch.setattr(
        sm.shutil,
        "which",
        lambda name: "/usr/bin/tool" if name in {"sudo", "systemctl"} else None,
    )
    monkeypatch.setattr(
        sm, "_run_systemctl", lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired("systemctl", 1))
    )
    assert "skipped" in sm._systemd_set_enabled("rag_api", True)


def test_public_lifecycle_remaining_branches_and_text_status(monkeypatch, tmp_path: Path, capsys) -> None:
    failed = [sm.ProcessState("x", False, detail="failed")]
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: failed)
    assert sm.start_all(str(tmp_path)) is failed
    assert sm.stop_ai(str(tmp_path)) is failed

    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: None)
    monkeypatch.setattr(sm, "_set_ai_systemd_enabled", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(sm, "_wait_port_free", lambda: False)
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(stop=lambda name: sm.ProcessState(name, False)))
    result = sm.stop_all_for_base(str(tmp_path))
    assert result[-1].name == "recovery"

    monkeypatch.setattr(sm, "_wait_port_free", lambda: True)
    monkeypatch.setattr(sm, "_wait_service_stopped", lambda _name: True)
    result = sm.stop_all_for_base(str(tmp_path), start_recovery=False)
    assert all(item.name != "recovery" for item in result)

    monkeypatch.setattr(sm, "_backend", SimpleNamespace(status=lambda name: sm.ProcessState(name, False)))
    monkeypatch.setattr(sm, "_read_ai_enabled", lambda _base: True)
    monkeypatch.setattr(sm, "_reap_zombie_children", lambda: None)
    monkeypatch.setattr(sm, "_start_named", lambda _base, name: sm.ProcessState(name, True, detail="started"))
    monkeypatch.setattr(sm.time, "sleep", _stop_sleep)
    with pytest.raises(StopIteration):
        sm.watch(str(tmp_path), interval=5)

    monkeypatch.setattr(sm, "status_all", lambda: [sm.ProcessState("rag_api", False, detail="down")])
    assert sm.main(["status", "--base-dir", str(tmp_path)]) == 0
    assert "stopped" in capsys.readouterr().out


def test_systemd_backend_uses_user_bus_for_supervisor(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs):
        calls.append(args)
        if args[-2:] == ["--property=MainPID", "--value"] or "--property=MainPID" in args:
            return _completed(0, stdout="4321\n")
        return _completed(0)

    monkeypatch.setattr(sm, "_run_systemctl", fake_run)
    monkeypatch.setattr(sm, "_stop_by_name", lambda name: sm.ProcessState(name, False, detail="none"))
    backend = sm._SystemdBackend()

    started = backend.start(sm.SUPERVISOR_SERVICE, command=["python"])
    status = backend.status(sm.SUPERVISOR_SERVICE)
    stopped = backend.stop(sm.SUPERVISOR_SERVICE)

    assert started.running is True
    assert status.running is True and status.pid == 4321
    assert stopped.running is False
    assert calls == [
        ["--user", "start", "trinaxai.service"],
        ["--user", "is-active", "--quiet", "trinaxai.service"],
        ["--user", "show", "trinaxai.service", "--property=MainPID", "--value"],
        ["--user", "stop", "trinaxai.service"],
    ]


def test_privileged_wrapper_stop_all_reports_stopped_and_cleans_user_processes(monkeypatch, tmp_path: Path) -> None:
    wrapper = tmp_path / "wrapper"
    wrapper.write_text("", encoding="utf-8")
    monkeypatch.setattr(sm, "PRIVILEGED_LIFECYCLE_WRAPPER", wrapper)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(sm.os, "access", lambda *_args: True)
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/sudo")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed(0, stdout="ok"))

    elevated = sm._try_privileged_wrapper(str(tmp_path), "stop-all")
    assert elevated is not None
    assert elevated[0].running is False

    # Hybrid setup: privileged wrapper stops root system units, while a user-launched
    # PWA process is still alive and must also be stopped before port 3334 is free.
    running = {sm.SUPERVISOR_SERVICE, sm.FRONTEND_SERVICE}
    stopped_names: list[str] = []

    def fake_stop(name: str) -> sm.ProcessState:
        stopped_names.append(name)
        running.discard(name)
        return sm.ProcessState(name, False, detail="stopped")

    def fake_status(name: str) -> sm.ProcessState:
        return sm.ProcessState(name, name in running, detail="active" if name in running else "not found")

    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: elevated)
    monkeypatch.setattr(sm, "_set_ai_systemd_enabled", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(stop=fake_stop, status=fake_status))
    monkeypatch.setattr(sm, "_wait_port_free", lambda: sm.FRONTEND_SERVICE not in running)

    items = sm.stop_all_for_base(str(tmp_path), start_recovery=False)
    assert sm.SUPERVISOR_SERVICE in stopped_names
    assert sm.FRONTEND_SERVICE in stopped_names
    assert all(not item.running for item in items)


def test_stop_all_without_recovery_stops_recovery_and_watch_stays_off(monkeypatch, tmp_path: Path) -> None:
    stop_recovery_calls: list[str] = []
    start_recovery_calls: list[str] = []
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: None)
    monkeypatch.setattr(sm, "_set_ai_systemd_enabled", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(sm, "_backend", SimpleNamespace(stop=lambda name: sm.ProcessState(name, False)))
    monkeypatch.setattr(sm, "_wait_port_free", lambda: True)
    monkeypatch.setattr(
        sm, "_stop_recovery", lambda base: stop_recovery_calls.append(base) or sm.ProcessState("recovery", False)
    )
    monkeypatch.setattr(
        sm, "_start_recovery", lambda base: start_recovery_calls.append(base) or sm.ProcessState("recovery", True)
    )

    items = sm.stop_all_for_base(str(tmp_path), start_recovery=False)
    assert stop_recovery_calls == [str(tmp_path)]
    assert start_recovery_calls == []
    assert all(item.name != "recovery" for item in items)

    state = json.loads((tmp_path / "storage" / "service_state.json").read_text(encoding="utf-8"))
    assert state["system_state"] == "stopped_by_user"
    assert state["recovery_enabled"] is False

    # Even if the user supervisor wakes up later, it must not resurrect recovery_server.
    monkeypatch.setattr(sm, "_reap_zombie_children", lambda: None)
    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: None)
    monkeypatch.setattr(sm.time, "sleep", lambda _seconds: None)
    sm.watch(str(tmp_path), interval=5)
    assert start_recovery_calls == []


def test_frontend_process_patterns_match_serve_and_windows_paths(monkeypatch) -> None:
    monkeypatch.setattr(sm.sys, "platform", "linux")
    monkeypatch.setattr(sm, "_in_install", lambda _proc: True)
    monkeypatch.setattr(sm, "_ancestors", lambda: set())
    monkeypatch.setattr(
        sm,
        "_process_table",
        lambda: [
            sm._Proc(101, ("npm", "run", "serve")),
            sm._Proc(102, ("node", "/opt/trinaxai/chat-pwa/server.mjs")),
        ],
    )
    pids = [pid for pid, _pattern in sm._service_processes(sm.FRONTEND_SERVICE)]
    assert pids == [101, 102]
    assert "chat-pwa\\server.mjs" in sm.PROCESS_PATTERNS[sm.FRONTEND_SERVICE]


def test_launchctl_stop_falls_back_to_bootout_when_unload_fails(monkeypatch, tmp_path: Path) -> None:
    label = "com.trinaxcode.trinaxai"
    plist = tmp_path / "Library" / "LaunchAgents" / f"{label}.plist"
    plist.parent.mkdir(parents=True)
    plist.write_text("", encoding="utf-8")
    monkeypatch.setattr(sm.sys, "platform", "darwin")
    monkeypatch.setattr(sm.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sm.os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(sm, "_process_table", lambda: [])

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs):
        calls.append(cmd)
        return _completed(1 if "unload" in cmd else 0)

    monkeypatch.setattr(sm.subprocess, "run", fake_run)
    backend = sm._LaunchctlBackend()
    assert backend.stop(sm.SUPERVISOR_SERVICE).running is False
    assert calls == [
        [sm._LAUNCHCTL, "unload", str(plist)],
        [sm._LAUNCHCTL, "bootout", "gui/501", str(plist)],
    ]


def test_windows_stop_matches_production_pwa_and_skips_self_and_parent(monkeypatch) -> None:
    monkeypatch.setattr(sm.sys, "platform", "win32")
    monkeypatch.setattr(sm, "_windows_no_window_kwargs", lambda: {})
    monkeypatch.setattr(sm.os, "getpid", lambda: 4242)
    monkeypatch.setattr(sm.os, "getppid", lambda: 1313)
    scripts: list[str] = []

    def fake_run(cmd: list[str], **_kwargs):
        scripts.append(cmd[-1])
        return _completed(0)

    monkeypatch.setattr(sm.subprocess, "run", fake_run)
    assert sm._stop_by_name(sm.FRONTEND_SERVICE).running is False
    assert scripts
    assert "chat-pwa\\server.mjs" in scripts[0]
    assert "$_.ProcessId -ne 4242" in scripts[0]
    assert "$_.ProcessId -ne 1313" in scripts[0]


def test_start_all_and_start_ai_stop_recovery_before_privileged_wrapper(monkeypatch, tmp_path: Path) -> None:
    order: list[str] = []
    elevated_all = [sm.ProcessState("start-all", True)]
    elevated_ai = [sm.ProcessState("start-ai", True)]
    monkeypatch.setattr(
        sm, "_stop_recovery", lambda _base: order.append("stop_recovery") or sm.ProcessState("recovery", False)
    )
    monkeypatch.setattr(
        sm,
        "_try_privileged_wrapper",
        lambda _base, action: (
            order.append(f"wrapper:{action}") or (elevated_all if action == "start-all" else elevated_ai)
        ),
    )

    assert sm.start_all(str(tmp_path)) is elevated_all
    assert sm.start_ai(str(tmp_path)) is elevated_ai
    assert order == ["stop_recovery", "wrapper:start-all", "stop_recovery", "wrapper:start-ai"]


def test_privileged_stop_all_keeps_stopping_state_and_skips_non_root_systemd_disable(
    monkeypatch, tmp_path: Path
) -> None:
    wrapper = tmp_path / "wrapper"
    wrapper.write_text("", encoding="utf-8")
    monkeypatch.setattr(sm, "PRIVILEGED_LIFECYCLE_WRAPPER", wrapper)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(sm.os, "access", lambda *_args: True)
    monkeypatch.setattr(sm.shutil, "which", lambda _name: "/usr/bin/sudo")
    monkeypatch.setattr(sm.subprocess, "run", lambda *_args, **_kwargs: _completed(0, stdout="ok"))

    elevated = sm._try_privileged_wrapper(str(tmp_path), "stop-all")
    assert elevated is not None
    assert sm._read_service_state(str(tmp_path))["system_state"] == "stopping"

    disable_calls: list[bool] = []
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: elevated)
    monkeypatch.setattr(sm, "_set_ai_systemd_enabled", lambda enabled, **_k: disable_calls.append(enabled) or [])
    monkeypatch.setattr(
        sm,
        "_backend",
        SimpleNamespace(
            stop=lambda name: sm.ProcessState(name, False),
            status=lambda name: sm.ProcessState(name, False),
        ),
    )
    monkeypatch.setattr(sm, "_wait_port_free", lambda: True)

    sm.stop_all_for_base(str(tmp_path), start_recovery=False)
    assert disable_calls == []
    assert sm._read_service_state(str(tmp_path))["system_state"] == "stopped_by_user"


def test_recovery_pid_uses_process_is_alive_without_os_kill_on_windows(monkeypatch, tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    storage.mkdir()
    pid_file = storage / "recovery.pid"
    pid_file.write_text("456", encoding="ascii")
    monkeypatch.setattr(sm.sys, "platform", "win32")
    monkeypatch.setattr(sm.os, "kill", lambda *_args: (_ for _ in ()).throw(AssertionError("os.kill called")))
    monkeypatch.setattr(sm, "_process_is_alive", lambda pid: pid == 456)

    assert sm._recovery_pid(str(tmp_path)) == 456
    assert pid_file.exists()

    monkeypatch.setattr(sm, "_process_is_alive", lambda _pid: False)
    assert sm._recovery_pid(str(tmp_path)) is None
    assert not pid_file.exists()


def test_start_recovery_closes_log_handle_and_passes_service_env(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("TRINAXAI_PWA_PORT=4567\n", encoding="utf-8")
    monkeypatch.delenv("TRINAXAI_PWA_PORT", raising=False)
    monkeypatch.setattr(sm, "_recovery_pid", lambda _base: None)
    captured: list[dict[str, object]] = []

    def fake_popen(_command, **kwargs):
        captured.append(kwargs)
        return SimpleNamespace(pid=88)

    monkeypatch.setattr(sm.subprocess, "Popen", fake_popen)
    result = sm._start_recovery(str(tmp_path))
    assert result.running and result.pid == 88
    assert captured[0]["env"]["TRINAXAI_PWA_PORT"] == "4567"  # type: ignore[index]
    assert captured[0]["stdout"].closed is True  # type: ignore[attr-defined]


def test_launchctl_status_distinguishes_running_pid_from_crashed_agent(monkeypatch, tmp_path: Path) -> None:
    label = "com.trinaxai.rag_api"
    plist = tmp_path / "Library" / "LaunchAgents" / f"{label}.plist"
    plist.parent.mkdir(parents=True)
    plist.write_text("", encoding="utf-8")
    monkeypatch.setattr(sm.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sm, "_pgrep_status", lambda name: sm.ProcessState(name, False, detail="not found"))
    backend = sm._LaunchctlBackend()

    monkeypatch.setattr(
        sm.subprocess,
        "run",
        lambda *_args, **_kwargs: _completed(0, stdout='{\n\t"Label" = "com.trinaxai.rag_api";\n\t"PID" = 9876;\n};\n'),
    )
    running = backend.status("rag_api")
    assert running.running is True and running.pid == 9876

    monkeypatch.setattr(
        sm.subprocess,
        "run",
        lambda *_args, **_kwargs: _completed(
            0, stdout='{\n\t"Label" = "com.trinaxai.rag_api";\n\t"LastExitStatus" = 256;\n};\n'
        ),
    )
    assert backend.status("rag_api").running is False


def test_reload_network_falls_back_on_non_root_linux_and_preserves_external_ollama(monkeypatch, tmp_path: Path) -> None:
    stopped: list[str] = []
    monkeypatch.setattr(sm, "_try_privileged_wrapper", lambda *_args: None)
    monkeypatch.setattr(sm.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sm.shutil, "which", lambda name: "/usr/bin/systemctl" if name == "systemctl" else None)
    monkeypatch.setattr(sm, "_run_systemctl", lambda *_args, **_kwargs: _completed(1, stderr="not authorized"))
    monkeypatch.setattr(
        sm, "_backend", SimpleNamespace(stop=lambda name: stopped.append(name) or sm.ProcessState(name, False))
    )
    monkeypatch.setattr(sm, "start_all", lambda _base: [sm.ProcessState("rag_api", True)])
    monkeypatch.setattr(sm.time, "sleep", lambda _seconds: None)

    sm._write_service_state(str(tmp_path), ollama_owned=False)
    sm.reload_network(str(tmp_path))
    assert "ollama" not in stopped
    assert sm.FRONTEND_SERVICE in stopped and "rag_api" in stopped

    stopped.clear()
    sm._write_service_state(str(tmp_path), ollama_owned=True)
    sm.reload_network(str(tmp_path))
    assert "ollama" in stopped


def test_frontend_https_probe_aligns_with_server_mjs(monkeypatch, tmp_path: Path) -> None:
    cert_dir = tmp_path / "chat-pwa" / "certs"
    cert_dir.mkdir(parents=True)
    assert sm._frontend_uses_https(str(tmp_path), {"TRINAXAI_RAG_HTTPS": "0"}) is False

    pfx = cert_dir / "trinaxai-local.pfx"
    pfx.write_bytes(b"pfx")
    assert sm._frontend_uses_https(str(tmp_path), {"TRINAXAI_RAG_HTTPS": "0"}) is True
    assert sm._frontend_uses_https(str(tmp_path), {"CI": "true"}) is False

    pfx.unlink()
    (cert_dir / "localhost-key.pem").write_text("key", encoding="utf-8")
    (cert_dir / "localhost.pem").write_text("cert", encoding="utf-8")
    assert sm._frontend_uses_https(str(tmp_path), {"TRINAXAI_RAG_HTTPS": "0"}) is True

    probed_urls: list[str] = []
    monkeypatch.setattr(
        sm,
        "_backend",
        SimpleNamespace(
            status=lambda name: sm.ProcessState(name, False),
            start=lambda name, **_kwargs: sm.ProcessState(name, True, pid=5, detail="started"),
        ),
    )
    monkeypatch.setattr(
        sm,
        "_service_specs",
        lambda _base: {
            sm.FRONTEND_SERVICE: {
                "command": ["node", "server.mjs"],
                "env": {"TRINAXAI_RAG_HTTPS": "0", "TRINAXAI_PWA_PORT": "3334"},
            }
        },
    )
    monkeypatch.setattr(sm, "_wait_for_http", lambda url, **_kwargs: probed_urls.append(url) or True)
    result = sm._start_named(str(tmp_path), sm.FRONTEND_SERVICE)
    assert result.running is True
    assert probed_urls == ["https://127.0.0.1:3334/"]
