"""Audio payload checks, macOS ``say`` helpers and model-name resolution for the voice service."""

from __future__ import annotations

import struct
import subprocess
import types

import pytest

import config
from app.services import voice_service


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.setattr(voice_service, "_stt_model", None)
    monkeypatch.setattr(voice_service, "_stt_loader", None)
    for key in ("TRINAXAI_VOICE_MLX_MODEL", "TRINAXAI_VOICE_STT_MODEL", "TRINAXAI_VOICE_LOAD_TIMEOUT"):
        monkeypatch.delenv(key, raising=False)


def _wav(payload: bytes) -> bytes:
    body = (
        b"WAVE" + b"fmt " + struct.pack("<I", 16) + b"\x00" * 16 + b"data" + struct.pack("<I", len(payload)) + payload
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _aiff(frames: int, sound: bytes, kind: bytes = b"AIFF") -> bytes:
    comm = b"COMM" + struct.pack(">I", 18) + struct.pack(">hIh", 1, frames, 16) + b"\x00" * 10
    ssnd = b"SSND" + struct.pack(">I", 8 + len(sound)) + b"\x00" * 8 + sound
    return b"FORM" + struct.pack(">I", 4 + len(comm) + len(ssnd)) + kind + comm + ssnd


def test_wav_without_a_data_chunk_has_no_audio() -> None:
    header_only = b"RIFF" + struct.pack("<I", 4) + b"WAVE" + b"LIST" + struct.pack("<I", 2) + b"ab"

    assert voice_service._has_audio_data(header_only) is False
    assert voice_service._has_audio_data(_wav(b"\x01\x02")) is True
    assert voice_service._has_audio_data(_wav(b"")) is False
    assert voice_service._has_audio_data(b"RIFF\x00\x00") is False


def test_aiff_needs_frames_and_sound_data() -> None:
    assert voice_service._has_audio_data(_aiff(1, b"\x01\x02")) is True
    assert voice_service._has_audio_data(_aiff(1, b"\x01\x02", b"AIFC")) is True
    assert voice_service._has_audio_data(_aiff(0, b"\x01\x02")) is False
    no_sound = b"FORM" + struct.pack(">I", 4) + b"AIFF" + b"MARK" + struct.pack(">I", 0)
    assert voice_service._has_audio_data(no_sound) is False
    assert voice_service._has_audio_data(b"FORM\x00") is False
    assert voice_service._has_audio_data(b"") is False
    assert voice_service._has_audio_data(b"OggS-anything") is True
    assert voice_service._has_audio_data(b"FORM\x00\x00\x00\x04XXXX") is True


def test_write_temp_audio_rejects_empty_payloads() -> None:
    with pytest.raises(ValueError, match="Empty audio"):
        voice_service._write_temp_audio(b"", "a.wav")


def test_mlx_model_repo_resolution(monkeypatch) -> None:
    monkeypatch.setattr(config, "TRINAXAI_PROFILE", "8gb", raising=False)
    assert voice_service.mlx_model_repo() == voice_service._MLX_REPOS[voice_service._MLX_PROFILE_MODELS["8gb"]]
    monkeypatch.setenv("TRINAXAI_VOICE_STT_MODEL", "org/custom-whisper")
    monkeypatch.setattr(config, "VOICE_STT_MODEL", "org/custom-whisper")
    assert voice_service.mlx_model_repo() == "org/custom-whisper"
    monkeypatch.setenv("TRINAXAI_VOICE_STT_MODEL", "unknown-size")
    monkeypatch.setattr(config, "VOICE_STT_MODEL", "unknown-size")
    assert voice_service.mlx_model_repo() in voice_service._MLX_REPOS.values()
    monkeypatch.setenv("TRINAXAI_VOICE_MLX_MODEL", " mine/model ")
    assert voice_service.mlx_model_repo() == "mine/model"


def test_mlx_adapter_uses_a_local_folder_without_downloading(tmp_path) -> None:
    model = voice_service._MlxWhisperModel(str(tmp_path))

    assert model.path == str(tmp_path)


def test_mlx_adapter_downloads_a_repo_into_the_storage_folder(monkeypatch, tmp_path) -> None:
    calls = {}

    def snapshot_download(**kwargs):
        calls.update(kwargs)
        return "/cache/model"

    monkeypatch.setitem(
        __import__("sys").modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=snapshot_download)
    )
    monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path), raising=False)

    model = voice_service._MlxWhisperModel("org/whisper-mlx")

    assert model.path == "/cache/model"
    assert calls["repo_id"] == "org/whisper-mlx"
    assert calls["cache_dir"].endswith("whisper-mlx")


def test_load_timeout_falls_back_on_garbage(monkeypatch) -> None:
    monkeypatch.setenv("TRINAXAI_VOICE_LOAD_TIMEOUT", "soon")
    assert voice_service._stt_load_timeout() == voice_service._DEFAULT_LOAD_TIMEOUT
    monkeypatch.setenv("TRINAXAI_VOICE_LOAD_TIMEOUT", "5")
    assert voice_service._stt_load_timeout() == 5.0


def test_a_failed_loader_is_replaced_and_a_running_one_is_reused(monkeypatch) -> None:
    started = []

    class Loader:
        def __init__(self, model=None, alive=False):
            self.model, self.alive, self.error = model, alive, None

        def start(self):
            started.append(self)

        def is_alive(self):
            return self.alive

        def join(self, _timeout):
            return None

    failed = Loader()
    ready = Loader(model=object())
    monkeypatch.setattr(voice_service, "_stt_loader", failed)
    monkeypatch.setattr(voice_service, "_SttLoader", lambda: ready)

    assert voice_service._get_stt_model() is ready.model
    assert started == [ready]

    # A second request joins the loader that is already running instead of starting another.
    monkeypatch.setattr(voice_service, "_SttLoader", lambda: pytest.fail("must reuse the loader"))
    assert voice_service._get_stt_model() is ready.model
    assert started == [ready]


def _run(returncode=0, stdout=b"", stderr=b""):
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_say_voice_listing_skips_unparsable_lines_and_failures(monkeypatch) -> None:
    listing = "no hash here\nweird line # nothing\nAlex  en_US    # Most people recognize me\nMonica  es_ES  # Hola\n"
    assert voice_service._parse_macos_voices(listing) == [("Alex", "en_US"), ("Monica", "es_ES")]

    monkeypatch.setattr(voice_service.subprocess, "run", lambda *a, **k: _run(stdout=listing.encode()))
    assert voice_service._pick_macos_voice("es-MX") == "Monica"
    assert voice_service._pick_macos_voice("") is None
    assert voice_service._pick_macos_voice("zz") is None

    monkeypatch.setattr(voice_service.subprocess, "run", lambda *a, **k: _run(returncode=1))
    assert voice_service._pick_macos_voice("es") is None

    def boom(*_a, **_k):
        raise subprocess.TimeoutExpired("say", 1)

    monkeypatch.setattr(voice_service.subprocess, "run", boom)
    assert voice_service._pick_macos_voice("es") is None


def test_say_reports_an_unreadable_output_file(monkeypatch) -> None:
    monkeypatch.setattr(voice_service, "_pick_macos_voice", lambda _lang: None)
    monkeypatch.setattr(voice_service.subprocess, "run", lambda *a, **k: _run())
    monkeypatch.setattr(voice_service, "_cleanup_temp", lambda _path: None)
    real_open = open

    def fail_open(path, *args, **kwargs):
        if str(path).endswith(".wav") and args[:1] == ("rb",):
            raise OSError("gone")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", fail_open)

    with pytest.raises(RuntimeError, match="failed to read audio file"):
        voice_service._tts_macos_say("hola", "es")


def test_piper_model_lookup_skips_other_languages_and_files(tmp_path) -> None:
    (tmp_path / "en_US-x.onnx").write_bytes(b"")
    (tmp_path / "es_ES-notes.txt").write_bytes(b"")
    (tmp_path / "es_ES-y.onnx").write_bytes(b"")

    assert voice_service._find_piper_model(str(tmp_path), "es") == str(tmp_path / "es_ES-y.onnx")
    assert voice_service._find_piper_model(str(tmp_path), "fr") is None
    assert voice_service._find_piper_model(str(tmp_path / "missing"), "es") is None
