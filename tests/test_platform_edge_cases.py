"""Edge cases of hardware detection, profile migration, OCR budgets and private-directory hardening."""

from __future__ import annotations

import os
import stat
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import document_service, runtime_context
from trinaxai import core

# ── profile migration ──


def test_profile_migration_leaves_files_without_a_legacy_profile_alone(tmp_path: Path) -> None:
    no_profile = tmp_path / "no-profile.env"
    no_profile.write_text("TRINAXAI_PORT=3333\n", encoding="utf-8")
    current = tmp_path / "current.env"
    current.write_text("TRINAXAI_PROFILE=16gb\n", encoding="utf-8")

    assert core.migrate_profile_env(no_profile) is False
    assert core.migrate_profile_env(current) is False
    assert current.read_text(encoding="utf-8") == "TRINAXAI_PROFILE=16gb\n"


# ── hardware detection ──


def _fake_drm(monkeypatch: pytest.MonkeyPatch, devices: list[SimpleNamespace]) -> None:
    class FakePath:
        def __init__(self, *_args) -> None:
            pass

        def glob(self, _pattern: str):
            return devices

    monkeypatch.setattr(core, "Path", FakePath)
    monkeypatch.setattr(core, "_command_output", lambda *_a, **_k: "")


class _Device(SimpleNamespace):
    def __lt__(self, other: object) -> bool:  # ``sorted(...)`` in the probe needs an order
        return id(self) < id(other)


def _device(files: dict[str, str]) -> SimpleNamespace:
    def joinpath(name: str):
        def read_text(*_args, **_kwargs) -> str:
            if name not in files:
                raise OSError(name)
            return files[name]

        return SimpleNamespace(read_text=read_text)

    return _Device(joinpath=joinpath)


def test_linux_gpu_probe_skips_unreadable_cards_and_files(monkeypatch: pytest.MonkeyPatch) -> None:
    unreadable_vendor = _device({})
    vendor_only = _device({"vendor": "0x10de\n"})  # no product_name, uevent or VRAM readable
    _fake_drm(monkeypatch, [unreadable_vendor, vendor_only])

    gpus = core._linux_gpus()

    assert [(gpu["vendor"], gpu["name"], gpu["vram_bytes"]) for gpu in gpus] == [("nvidia", "Nvidia GPU", None)]


def test_hardware_detection_lists_a_duplicated_gpu_once(monkeypatch: pytest.MonkeyPatch) -> None:
    gpu = {"vendor": "nvidia", "name": "RTX", "vram_bytes": 8 * 1024**3, "unified_memory": False}
    monkeypatch.setattr(core.platform, "system", lambda: "Linux")
    monkeypatch.setattr(core, "_nvidia_gpus", lambda: [dict(gpu), dict(gpu)])

    hardware = core.detect_hardware()

    assert len(hardware["gpus"]) == 1
    assert hardware["gpu"]["name"] == "RTX"


def test_a_24gb_gpu_selects_the_64gb_profile_even_with_little_ram() -> None:
    hardware = {
        "ram": {"total_bytes": 8 * 1000**3},
        "gpu": {"vendor": "nvidia", "vram_bytes": 24 * 1024**3},
        "gpus": [{"vendor": "nvidia", "vram_bytes": 24 * 1024**3}],
        "cpu": {"cores": 16},
    }
    assert core.select_profile(hardware) == "64gb"


def test_a_cpu_only_machine_with_few_cores_selects_the_8gb_profile() -> None:
    hardware = {
        "ram": {"total_bytes": 32 * 1000**3},
        "gpu": {"vendor": "none"},
        "gpus": [],
        "cpu": {"cores": 2},
    }
    assert core.select_profile(hardware) == "8gb"


# ── PDF OCR budgets ──


def _ocr_environment(monkeypatch: pytest.MonkeyPatch, page, images: list) -> None:
    monkeypatch.setitem(sys.modules, "pypdf", SimpleNamespace(PdfReader=lambda _s: SimpleNamespace(pages=[page])))
    monkeypatch.setitem(sys.modules, "pdf2image", SimpleNamespace(convert_from_bytes=lambda *_a, **_k: images))
    monkeypatch.setitem(
        sys.modules,
        "pytesseract",
        SimpleNamespace(image_to_string=lambda *_a, **_k: "Scanned production release checklist"),
    )
    monkeypatch.setattr(document_service.config, "TRINAXAI_OCR", True)


def test_pdf_ocr_closes_every_rasterized_page_image(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []
    image = SimpleNamespace(size=(100, 100), close=lambda: closed.append(True))
    page = SimpleNamespace(extract_text=lambda: "", mediabox=SimpleNamespace(width=72, height=72))
    _ocr_environment(monkeypatch, page, [image])

    assert "Scanned production release checklist" in document_service._extract_pdf_text(b"pdf")
    assert closed == [True]


def test_pdf_ocr_stops_when_the_rendered_pixels_exceed_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []
    image = SimpleNamespace(size=(10, 10), close=lambda: closed.append(True))
    page = SimpleNamespace(extract_text=lambda: "")  # no mediabox: counted as the small unknown-page size
    _ocr_environment(monkeypatch, page, [image])
    monkeypatch.setattr(document_service, "_OCR_UNKNOWN_PAGE_PIXELS", 1)
    monkeypatch.setattr(document_service, "_OCR_MAX_PIXELS", 50)

    with pytest.raises(HTTPException) as raised:
        document_service._extract_pdf_text(b"pdf")

    assert raised.value.status_code == 413
    assert closed == [True]  # the oversized image is still released


# ── private directory hardening ──

posix_only = pytest.mark.skipif(os.name != "posix", reason="needs POSIX file descriptors and modes")


class _FailingOS:
    """``os`` that fails for chosen entry names, to exercise the tolerant branches."""

    def __init__(self, *, stat_fails=(), open_fails=(), fstat_fails=()) -> None:
        self.stat_fails = set(stat_fails)
        self.open_fails = set(open_fails)
        self.fstat_fails = set(fstat_fails)
        self._names: dict[int, str] = {}

    def __getattr__(self, name: str):
        return getattr(os, name)

    def stat(self, path, *args, **kwargs):
        if path in self.stat_fails:
            raise OSError(path)
        return os.stat(path, *args, **kwargs)

    def open(self, path, *args, **kwargs):
        if path in self.open_fails:
            raise OSError(path)
        descriptor = os.open(path, *args, **kwargs)
        self._names[descriptor] = str(path)
        return descriptor

    def fstat(self, descriptor):
        if self._names.get(descriptor) in self.fstat_fails:
            raise OSError("fstat")
        return os.fstat(descriptor)


@posix_only
def test_hardening_skips_entries_that_vanish_or_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "data"
    (root / "sub").mkdir(parents=True)
    for name in ("gone", "secret", "odd", "fine"):
        (root / name).write_text("x", encoding="utf-8")
    (root / "locked").mkdir()
    (root / "sub" / "inner").write_text("x", encoding="utf-8")
    for path in (root / "fine", root / "sub" / "inner"):
        path.chmod(0o644)
    monkeypatch.setattr(
        runtime_context,
        "os",
        _FailingOS(stat_fails={"gone"}, open_fails={"secret", "locked"}, fstat_fails={"odd"}),
    )

    runtime_context.harden_persist_directory(str(root))

    assert stat.S_IMODE((root / "fine").stat().st_mode) == runtime_context.PRIVATE_FILE_MODE
    assert stat.S_IMODE((root / "sub" / "inner").stat().st_mode) == runtime_context.PRIVATE_FILE_MODE
    assert stat.S_IMODE(root.stat().st_mode) == runtime_context.PRIVATE_DIRECTORY_MODE


@posix_only
def test_hardening_refuses_a_root_that_stops_being_a_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "data"
    root.mkdir()
    fake = types.SimpleNamespace(st_mode=stat.S_IFREG | 0o600)

    class _OS(_FailingOS):
        def fstat(self, descriptor):
            return fake

    monkeypatch.setattr(runtime_context, "os", _OS())
    with pytest.raises(RuntimeError, match="must be a directory"):
        runtime_context.harden_persist_directory(str(root))
