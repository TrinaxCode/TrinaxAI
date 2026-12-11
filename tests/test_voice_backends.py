"""STT/TTS backend selection, first-use model loading and the voice route errors."""

from __future__ import annotations

import threading
import types

import pytest

import config
from app.services import voice_service


@pytest.fixture(autouse=True)
def _fresh_stt_state(monkeypatch):
    monkeypatch.setattr(voice_service, "_stt_model", None)
    monkeypatch.setattr(voice_service, "_stt_loader", None)
    for key in (
        "TRINAXAI_VOICE_STT_BACKEND",
        "TRINAXAI_VOICE_MLX_MODEL",
        "TRINAXAI_VOICE_STT_MODEL",
        "TRINAXAI_VOICE_DEVICE",
        "TRINAXAI_VOICE_COMPUTE_TYPE",
        "TRINAXAI_VOICE_LOAD_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)


def _platform(monkeypatch, system: str, machine: str) -> None:
    monkeypatch.setattr(voice_service.sys, "platform", system)
    monkeypatch.setattr(voice_service.platform, "machine", lambda: machine)


def _installed(monkeypatch, *modules: str) -> None:
    monkeypatch.setattr(voice_service, "_module_installed", lambda name: name in modules)


# ── STT backend selection ──


def test_apple_silicon_prefers_mlx_whisper_when_importable(monkeypatch):
    _platform(monkeypatch, "darwin", "arm64")
    _installed(monkeypatch, "mlx_whisper", "faster_whisper")

    assert voice_service.stt_backend() == "mlx-whisper"
    assert voice_service.stt_available() is True


def test_apple_silicon_falls_back_to_faster_whisper_without_mlx(monkeypatch):
    _platform(monkeypatch, "darwin", "arm64")
    _installed(monkeypatch, "faster_whisper")

    assert voice_service.stt_backend() == "faster-whisper"


@pytest.mark.parametrize(("system", "machine"), [("linux", "x86_64"), ("win32", "AMD64"), ("darwin", "x86_64")])
def test_other_platforms_keep_faster_whisper_even_with_mlx_present(monkeypatch, system, machine):
    _platform(monkeypatch, system, machine)
    _installed(monkeypatch, "mlx_whisper", "faster_whisper")

    assert voice_service.stt_backend() == "faster-whisper"


def test_backend_can_be_forced_to_faster_whisper(monkeypatch):
    _platform(monkeypatch, "darwin", "arm64")
    _installed(monkeypatch, "mlx_whisper", "faster_whisper")
    monkeypatch.setenv("TRINAXAI_VOICE_STT_BACKEND", "faster-whisper")

    assert voice_service.stt_backend() == "faster-whisper"


def test_missing_stt_backend_raises_the_not_installed_error(monkeypatch):
    _platform(monkeypatch, "darwin", "arm64")
    _installed(monkeypatch)

    assert voice_service.stt_backend() is None
    assert voice_service.stt_available() is False
    with pytest.raises(RuntimeError, match="not installed"):
        voice_service.transcribe_bytes(b"audio", "clip.wav", "es")


# ── Model choice ──


@pytest.mark.parametrize(
    ("profile", "repo"),
    [
        ("8gb", "mlx-community/whisper-base-mlx"),
        ("16gb", "mlx-community/whisper-small-mlx"),
        ("32gb", "mlx-community/whisper-large-v3-turbo"),
        ("64gb", "mlx-community/whisper-large-v3-turbo"),
    ],
)
def test_mlx_default_model_is_sized_to_the_profile(monkeypatch, profile, repo):
    monkeypatch.setattr(config, "TRINAXAI_PROFILE", profile)

    assert voice_service.mlx_model_repo() == repo


def test_mlx_model_follows_an_explicit_stt_model_and_its_own_override(monkeypatch):
    monkeypatch.setattr(config, "TRINAXAI_PROFILE", "8gb")
    monkeypatch.setenv("TRINAXAI_VOICE_STT_MODEL", "large-v3-turbo")
    monkeypatch.setattr(config, "VOICE_STT_MODEL", "large-v3-turbo")
    assert voice_service.mlx_model_repo() == "mlx-community/whisper-large-v3-turbo"

    monkeypatch.setenv("TRINAXAI_VOICE_MLX_MODEL", "my-org/whisper-custom")
    assert voice_service.mlx_model_repo() == "my-org/whisper-custom"


def test_faster_whisper_runs_on_cpu_int8_by_default_on_apple_silicon(monkeypatch, tmp_path):
    calls: list[dict] = []

    class WhisperModel:
        def __init__(self, model, **kwargs):
            calls.append({"model": model, **kwargs})

    _platform(monkeypatch, "darwin", "arm64")
    _installed(monkeypatch, "faster_whisper")
    monkeypatch.setitem(voice_service.sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path))
    monkeypatch.setattr(config, "VOICE_STT_MODEL", "base")

    voice_service._load_stt()

    assert calls[0]["device"] == "cpu"
    assert calls[0]["compute_type"] == "int8"


def test_faster_whisper_keeps_auto_device_on_other_platforms(monkeypatch, tmp_path):
    calls: list[dict] = []

    class WhisperModel:
        def __init__(self, model, **kwargs):
            calls.append({"model": model, **kwargs})

    _platform(monkeypatch, "linux", "x86_64")
    _installed(monkeypatch, "faster_whisper")
    monkeypatch.setitem(voice_service.sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path))

    voice_service._load_stt()

    assert calls[0]["device"] == "auto"
    assert calls[0]["compute_type"] == "default"


# ── MLX transcription ──


def test_mlx_backend_downloads_once_and_transcribes_decoded_audio(monkeypatch, tmp_path):
    downloads: list[dict] = []
    transcriptions: list[dict] = []
    threads: set[int] = set()

    def snapshot_download(**kwargs):
        downloads.append(kwargs)
        return str(tmp_path / "model")

    def decode_audio(path, sampling_rate):
        return f"samples:{sampling_rate}"

    def transcribe(audio, **kwargs):
        threads.add(threading.get_ident())
        transcriptions.append({"audio": audio, **kwargs})
        return {"text": " hola mundo "}

    _platform(monkeypatch, "darwin", "arm64")
    _installed(monkeypatch, "mlx_whisper", "faster_whisper")
    monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path))
    monkeypatch.setattr(config, "TRINAXAI_PROFILE", "16gb")
    monkeypatch.setitem(
        voice_service.sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=snapshot_download)
    )
    monkeypatch.setitem(voice_service.sys.modules, "mlx_whisper", types.SimpleNamespace(transcribe=transcribe))
    monkeypatch.setitem(
        voice_service.sys.modules, "faster_whisper.audio", types.SimpleNamespace(decode_audio=decode_audio)
    )

    assert voice_service.transcribe_bytes(b"audio", "clip.webm", "es") == "hola mundo"
    assert voice_service.transcribe_bytes(b"audio", "clip.webm", "") == "hola mundo"

    assert downloads == [{"repo_id": "mlx-community/whisper-small-mlx", "cache_dir": str(tmp_path / "whisper-mlx")}]
    assert transcriptions[0] == {
        "audio": "samples:16000",
        "path_or_hf_repo": str(tmp_path / "model"),
        "language": "es",
        "verbose": None,
    }
    assert "language" not in transcriptions[1]
    # MLX arrays belong to the thread that created them: every call runs on one worker thread.
    assert len(threads) == 1


# ── First-use loading must not hang the request ──


def test_first_use_load_times_out_with_a_loading_error_and_finishes_in_background(monkeypatch):
    release = threading.Event()
    model = types.SimpleNamespace(transcribe=lambda _path, **_kwargs: ([types.SimpleNamespace(text="listo")], object()))

    def slow_load():
        assert release.wait(timeout=5)
        voice_service._stt_model = model
        return model

    _installed(monkeypatch, "faster_whisper")
    _platform(monkeypatch, "linux", "x86_64")
    monkeypatch.setattr(voice_service, "_load_stt", slow_load)
    monkeypatch.setenv("TRINAXAI_VOICE_LOAD_TIMEOUT", "0.2")

    with pytest.raises(voice_service.SttModelLoadingError):
        voice_service.transcribe_bytes(b"audio", "clip.wav", "es")
    assert issubclass(voice_service.SttModelLoadingError, RuntimeError)

    release.set()
    voice_service._stt_loader.join(timeout=5)
    assert voice_service.transcribe_bytes(b"audio", "clip.wav", "es") == "listo"


def test_a_failed_load_is_reported_and_retried_on_the_next_request(monkeypatch):
    attempts: list[int] = []
    model = types.SimpleNamespace(transcribe=lambda _path, **_kwargs: ([types.SimpleNamespace(text="ok")], object()))

    def flaky_load():
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("download interrupted")
        return model

    _installed(monkeypatch, "faster_whisper")
    _platform(monkeypatch, "linux", "x86_64")
    monkeypatch.setattr(voice_service, "_load_stt", flaky_load)

    with pytest.raises(RuntimeError, match="could not be loaded"):
        voice_service.transcribe_bytes(b"audio", "clip.wav", "es")
    assert voice_service.transcribe_bytes(b"audio", "clip.wav", "es") == "ok"
    assert len(attempts) == 2


# ── TTS on macOS does not need pyttsx3 ──


def test_macos_say_is_a_tts_backend_without_pyttsx3(monkeypatch):
    _platform(monkeypatch, "darwin", "arm64")
    monkeypatch.setattr(voice_service, "_macos_say_available", lambda: True)
    real_import = __import__

    def no_optional_tts(name, *args, **kwargs):
        if name in {"pyttsx3", "piper", "TTS.api"}:
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", no_optional_tts)

    assert voice_service.tts_available_backends() == ["say"]
    assert voice_service.tts_preferred() == "say"


def test_synthesize_with_say_uses_the_macos_backend(monkeypatch):
    monkeypatch.setattr(voice_service, "tts_preferred", lambda: "say")
    monkeypatch.setattr(voice_service, "_tts_macos_say", lambda text, lang: (b"RIFFwav:" + text.encode(), "audio/wav"))

    assert voice_service.synthesize("hola", "es") == (b"RIFFwav:hola", "audio/wav")


def test_macos_say_availability_checks_the_binary(monkeypatch):
    monkeypatch.setattr(voice_service.os.path, "isfile", lambda path: path == "/usr/bin/say")
    monkeypatch.setattr(voice_service.os, "access", lambda path, _mode: path == "/usr/bin/say")
    _platform(monkeypatch, "darwin", "arm64")
    assert voice_service._macos_say_available() is True
    _platform(monkeypatch, "linux", "x86_64")
    assert voice_service._macos_say_available() is False


def test_voice_status_reports_backends_and_the_fix(monkeypatch):
    monkeypatch.setattr(voice_service, "stt_backend", lambda: None)
    monkeypatch.setattr(voice_service, "tts_preferred", lambda: "say")

    status = voice_service.voice_status()

    assert status == {"stt": None, "tts": "say", "fix": voice_service.VOICE_FIX_COMMAND}
    assert "trinaxai update" in voice_service.VOICE_FIX_COMMAND


# ── Route errors ──


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from rag_api import app

    yield TestClient(app, client=("127.0.0.1", 50000))


def _post_audio(client):
    return client.post("/v1/voice/stt", data={"lang": "es"}, files={"file": ("a.webm", b"audio", "audio/webm")})


def test_stt_route_returns_501_when_voice_is_missing(client, monkeypatch):
    import app.routes.voice as voice_routes

    def missing(*_args):
        raise RuntimeError("Whisper STT is not installed")

    monkeypatch.setattr(voice_routes, "transcribe_bytes", missing)
    response = _post_audio(client)

    # Clients get the canonical error envelope; the PWA maps 501 to "install voice: trinaxai update".
    assert response.status_code == 501
    assert response.json()["detail"]["category"] == "unsupported_format"
    assert "not installed" not in response.text


def test_stt_route_returns_503_while_the_model_is_still_loading(client, monkeypatch):
    import app.routes.voice as voice_routes

    def loading(*_args):
        raise voice_service.SttModelLoadingError("still downloading")

    monkeypatch.setattr(voice_routes, "transcribe_bytes", loading)
    response = _post_audio(client)

    assert response.status_code == 503
    assert response.headers.get("retry-after") == "15"
    assert response.json()["detail"]["retryable"] is True


def test_capabilities_name_the_active_stt_engine(client, monkeypatch):
    import app.routes.voice as voice_routes

    monkeypatch.setattr(voice_routes, "stt_backend", lambda: "mlx-whisper")
    data = client.get("/v1/voice/capabilities").json()

    assert data["stt"] == {"available": True, "engine": "mlx-whisper", "model": "local"}
