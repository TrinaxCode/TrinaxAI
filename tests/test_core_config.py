from __future__ import annotations

import sys

import pytest

import trinaxai_core
from trinaxai_core import (
    VALID_PROFILES,
    normalize_http_base_url,
    sanitize_collection_id,
    source_id_for_root,
)


def test_valid_profiles_are_one_immutable_source_of_truth() -> None:
    import config

    assert isinstance(VALID_PROFILES, frozenset)
    assert config.VALID_PROFILES is VALID_PROFILES
    assert "16gb" in VALID_PROFILES


def test_sanitize_collection_id_rejects_path_traversal_shapes() -> None:
    assert sanitize_collection_id("../../etc/passwd") == "etc-passwd"
    assert sanitize_collection_id("My Project / Docs!") == "my-project-docs"
    assert sanitize_collection_id("") == "collection"


def test_http_base_url_validation_rejects_unsafe_and_malformed_schemes() -> None:
    assert normalize_http_base_url("https://ollama.example:11434/") == "https://ollama.example:11434"
    assert normalize_http_base_url("file:///tmp/socket", "http://localhost:11434") == "http://localhost:11434"
    assert normalize_http_base_url("http://localhost:bad", "fallback") == "fallback"
    assert normalize_http_base_url("http://localhost:11434/api", "fallback") == "fallback"
    assert normalize_http_base_url("http://user:secret@localhost:11434", "fallback") == "fallback"
    assert normalize_http_base_url("http://bad host:11434", "fallback") == "fallback"


def test_source_id_is_stable_and_explicit_ids_are_sanitized(tmp_path) -> None:
    generated = source_id_for_root(str(tmp_path))
    assert generated == source_id_for_root(str(tmp_path))
    assert source_id_for_root(str(tmp_path), explicit_id=" Team Docs! ") == "team-docs"


def test_process_is_alive_handles_os_error_variants(monkeypatch) -> None:
    monkeypatch.setattr(trinaxai_core.os, "name", "posix")
    monkeypatch.setattr(trinaxai_core.sys, "platform", "linux")
    assert trinaxai_core._process_is_alive(0) is False
    monkeypatch.setattr(trinaxai_core.os, "kill", lambda *_args: (_ for _ in ()).throw(ProcessLookupError()))
    assert trinaxai_core._process_is_alive(123) is False
    monkeypatch.setattr(trinaxai_core.os, "kill", lambda *_args: (_ for _ in ()).throw(PermissionError()))
    assert trinaxai_core._process_is_alive(123) is True
    monkeypatch.setattr(trinaxai_core.os, "kill", lambda *_args: (_ for _ in ()).throw(OSError()))
    assert trinaxai_core._process_is_alive(123) is False


def test_process_is_alive_windows_probe(monkeypatch) -> None:
    import ctypes as real_ctypes

    class _Fn:
        def __init__(self, impl):
            self._impl = impl
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self._impl(*args)

    class Kernel:
        def __init__(self, handle: int, exit_code: int = 259, exit_ok: int = 1) -> None:
            self.handle = handle
            self.exit_code = exit_code
            self.exit_ok = exit_ok
            self.closed = False
            self.OpenProcess = _Fn(self._open)
            self.GetExitCodeProcess = _Fn(self._get_exit_code)
            self.CloseHandle = _Fn(self._close)

        def _open(self, *_args):
            return self.handle

        def _get_exit_code(self, _handle, code_ptr):
            if not self.exit_ok:
                return 0
            code_ptr._obj.value = self.exit_code
            return 1

        def _close(self, *_args):
            self.closed = True
            return 1

    fake_kernel = Kernel(1, exit_code=259, exit_ok=1)
    last_error = {"code": 0}
    fake_ctypes = type(
        "FakeCtypes",
        (),
        {
            "WinDLL": staticmethod(lambda _name, use_last_error=False: fake_kernel),
            "get_last_error": staticmethod(lambda: last_error["code"]),
            "c_uint32": real_ctypes.c_uint32,
            "c_int": real_ctypes.c_int,
            "c_void_p": real_ctypes.c_void_p,
            "c_ulong": real_ctypes.c_ulong,
            "POINTER": staticmethod(real_ctypes.POINTER),
            "byref": staticmethod(real_ctypes.byref),
        },
    )
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    monkeypatch.setattr(trinaxai_core.os, "name", "nt")
    monkeypatch.setattr(trinaxai_core.sys, "platform", "win32")
    monkeypatch.setattr(
        trinaxai_core.os,
        "kill",
        lambda *_args: (_ for _ in ()).throw(AssertionError("os.kill must never run on Windows")),
    )

    assert trinaxai_core._process_is_alive(123) is True
    assert fake_kernel.closed is True

    fake_kernel.closed = False
    fake_kernel.exit_code = 0
    assert trinaxai_core._process_is_alive(123) is False
    assert fake_kernel.closed is True

    fake_kernel.closed = False
    fake_kernel.exit_ok = 0
    assert trinaxai_core._process_is_alive(123) is False
    assert fake_kernel.closed is True

    fake_kernel.handle = 0
    last_error["code"] = 5  # ERROR_ACCESS_DENIED -> elevated live process
    assert trinaxai_core._process_is_alive(123) is True

    last_error["code"] = 87  # ERROR_INVALID_PARAMETER -> dead PID
    assert trinaxai_core._process_is_alive(123) is False


def test_process_is_alive_windows_falls_back_when_probe_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(trinaxai_core.os, "name", "nt")
    monkeypatch.setattr(trinaxai_core.sys, "platform", "win32")
    monkeypatch.setattr(
        trinaxai_core.os,
        "kill",
        lambda *_args: (_ for _ in ()).throw(AssertionError("os.kill must never run on Windows")),
    )
    monkeypatch.setitem(sys.modules, "ctypes", type("UnavailableCtypes", (), {}))
    assert trinaxai_core._process_is_alive(123) is False

    failing_ctypes = type(
        "FailingCtypes",
        (),
        {"WinDLL": staticmethod(lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("kernel32")))},
    )
    monkeypatch.setitem(sys.modules, "ctypes", failing_ctypes)
    assert trinaxai_core._process_is_alive(123) is False


def test_process_lock_reclaims_stale_and_respects_live_owner(tmp_path, monkeypatch) -> None:
    stale = tmp_path / "stale.lock"
    stale.mkdir()
    (stale / "owner.json").write_text('{"pid": 0}', encoding="utf-8")
    with trinaxai_core.exclusive_process_lock(stale, timeout=0.01):
        assert (stale / "owner.json").exists()

    foreign = tmp_path / "foreign.lock"
    foreign.mkdir()
    (foreign / "owner.json").write_text('{"pid": 999}', encoding="utf-8")
    monkeypatch.setattr(trinaxai_core, "_process_is_alive", lambda _pid: True)
    with pytest.raises(TimeoutError):
        with trinaxai_core.exclusive_process_lock(foreign, timeout=0.01, poll_interval=0.01):
            pass

    malformed = tmp_path / "malformed.lock"
    malformed.mkdir()
    (malformed / "owner.json").write_text("not json", encoding="utf-8")
    old = trinaxai_core.time.time() - (25 * 60 * 60)
    trinaxai_core.os.utime(malformed, (old, old))
    with trinaxai_core.exclusive_process_lock(malformed, timeout=0.01):
        assert (malformed / "owner.json").exists()

    failed_once = tmp_path / "failed-once.lock"
    failed_once.mkdir()
    (failed_once / "owner.json").write_text('{"pid": 0}', encoding="utf-8")
    original_rmtree = trinaxai_core.shutil.rmtree
    attempts = {"count": 0}

    def flaky_rmtree(path):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise OSError("busy")
        original_rmtree(path)

    monkeypatch.setattr(trinaxai_core.shutil, "rmtree", flaky_rmtree)
    monkeypatch.setattr(trinaxai_core, "_process_is_alive", lambda _pid: False)
    with trinaxai_core.exclusive_process_lock(failed_once, timeout=0.01):
        assert attempts["count"] >= 1

    stat_unavailable = tmp_path / "stat-unavailable.lock"
    stat_unavailable.mkdir()
    (stat_unavailable / "owner.json").write_text("broken", encoding="utf-8")
    original_stat = trinaxai_core.Path.stat

    def unavailable_stat(path, *args, **kwargs):
        if path == stat_unavailable:
            raise OSError("metadata unavailable")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(trinaxai_core.Path, "stat", unavailable_stat)
    with pytest.raises(TimeoutError):
        with trinaxai_core.exclusive_process_lock(stat_unavailable, timeout=0.01, poll_interval=0.01):
            pass


def test_process_lock_tolerates_corrupt_owner_during_cleanup(tmp_path) -> None:
    lock = tmp_path / "corrupt-owner.lock"
    with trinaxai_core.exclusive_process_lock(lock):
        (lock / "owner.json").write_text("broken", encoding="utf-8")
    assert lock.exists()
    trinaxai_core.shutil.rmtree(lock)


def test_positive_number_helpers_clamp_and_fallback() -> None:
    assert trinaxai_core._positive_int("9", 1, minimum=2, maximum=5) == 5
    assert trinaxai_core._positive_int("bad", 7) == 7
    assert trinaxai_core._positive_float("-1.5", 2.0, minimum=0.5) == 0.5
    assert trinaxai_core._positive_float("bad", 2.0) == 2.0


def test_process_lock_restores_live_lock_on_stale_reclaim_toctou(tmp_path, monkeypatch) -> None:
    lock = tmp_path / "raced.lock"
    lock.mkdir()
    (lock / "owner.json").write_text('{"pid": 111}', encoding="utf-8")
    live_payload = '{"pid": 999, "created_at": 1, "token": "live"}'
    original_replace = trinaxai_core.os.replace
    injected = {"done": False}

    def racing_replace(src, dst):
        if src == lock and not injected["done"]:
            injected["done"] = True
            # Another waiter already reclaimed the stale lock and installed a live owner.
            (lock / "owner.json").write_text(live_payload, encoding="utf-8")
        return original_replace(src, dst)

    monkeypatch.setattr(trinaxai_core, "_process_is_alive", lambda pid: pid == 999)
    monkeypatch.setattr(trinaxai_core.os, "replace", racing_replace)
    with pytest.raises(TimeoutError):
        with trinaxai_core.exclusive_process_lock(lock, timeout=0.02, poll_interval=0.01):
            pass

    assert lock.exists()
    assert (lock / "owner.json").read_text(encoding="utf-8") == live_payload
    trinaxai_core.shutil.rmtree(lock)


def test_process_lock_claimed_stale_edge_cases(tmp_path, monkeypatch) -> None:
    real_replace = trinaxai_core.os.replace

    # Corrupt-owner stale dir replaced with live owner is NOT considered stale.
    claimed = tmp_path / "claimed-live"
    claimed.mkdir()
    (claimed / "owner.json").write_text('{"pid": 999}', encoding="utf-8")
    monkeypatch.setattr(trinaxai_core, "_process_is_alive", lambda pid: pid == 999)
    assert trinaxai_core._claimed_is_still_stale(claimed, None) is False

    # Corrupt-owner stale dir whose owner.json has a dead PID still checks mtime > 24h.
    (claimed / "owner.json").write_text('{"pid": 0}', encoding="utf-8")
    assert trinaxai_core._claimed_is_still_stale(claimed, None) is False

    # Missing stat on claimed dir returns False safely.
    assert trinaxai_core._claimed_is_still_stale(tmp_path / "missing-dir", None) is False

    # Replace failure after deadline raises TimeoutError instead of looping forever.
    stale = tmp_path / "deadline.lock"
    stale.mkdir()
    (stale / "owner.json").write_text('{"pid": 0}', encoding="utf-8")
    monkeypatch.setattr(trinaxai_core.os, "replace", lambda *_args: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(TimeoutError):
        with trinaxai_core.exclusive_process_lock(stale, timeout=0.0, poll_interval=0.01):
            pass

    # Failed restore after TOCTOU does not crash and still times out cleanly.
    raced_restore = tmp_path / "restore-fail.lock"
    raced_restore.mkdir()
    (raced_restore / "owner.json").write_text('{"pid": 0}', encoding="utf-8")
    calls = {"n": 0}

    def fail_restore(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            (raced_restore / "owner.json").write_text('{"pid": 999}', encoding="utf-8")
            return real_replace(src, dst)
        raise OSError("target already exists")

    monkeypatch.setattr(trinaxai_core.os, "replace", fail_restore)
    with pytest.raises(TimeoutError):
        with trinaxai_core.exclusive_process_lock(raced_restore, timeout=0.0, poll_interval=0.01):
            pass
    assert calls["n"] == 2

    # Cleanup does not remove the lock directory if owner token changed.
    monkeypatch.setattr(trinaxai_core.os, "replace", real_replace)
    hijacked = tmp_path / "hijacked.lock"
    with trinaxai_core.exclusive_process_lock(hijacked):
        (hijacked / "owner.json").write_text('{"pid": 999, "token": "other"}', encoding="utf-8")
    assert hijacked.exists()
    trinaxai_core.shutil.rmtree(hijacked)


def test_migrate_profile_env_keeps_0600_mode_on_posix(tmp_path) -> None:
    import os

    dotenv = tmp_path / ".env"
    dotenv.write_text("TRINAXAI_ADMIN_TOKEN=secret\nTRINAXAI_PROFILE=max\n", encoding="utf-8")
    dotenv.chmod(0o600)
    assert trinaxai_core.migrate_profile_env(dotenv) is True
    assert "TRINAXAI_PROFILE=32gb" in dotenv.read_text(encoding="utf-8")
    if os.name == "posix":
        assert dotenv.stat().st_mode & 0o777 == 0o600
