"""Tests for the local voice fallback services.

Tests para los servicios de voz locales (fallback del modo llamada).
"""

from __future__ import annotations

import builtins
import io
import os
import struct
import subprocess
import sys
import threading
import types
import wave
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import config
from app.services import voice_service


@pytest.fixture(autouse=True)
def _faster_whisper_backend(monkeypatch):
    # These tests pin the faster-whisper path; tests/test_voice_backends.py covers MLX selection.
    monkeypatch.setenv("TRINAXAI_VOICE_STT_BACKEND", "faster-whisper")
    monkeypatch.setattr(voice_service, "_stt_loader", None)


class TestVoiceService:
    """Unit tests for voice_service helpers."""

    def test_stt_available_is_boolean(self):
        # The result depends on whether faster-whisper is installed.
        assert isinstance(voice_service.stt_available(), bool)

    def test_backend_availability_detects_installed_modules(self, monkeypatch):
        real_import = builtins.__import__
        available = {"faster_whisper", "pyttsx3", "piper", "TTS.api"}

        def fake_import(name, *args, **kwargs):
            if name in available:
                return types.SimpleNamespace(WhisperModel=object, TTS=object)
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        monkeypatch.setattr(voice_service, "_macos_say_available", lambda: False)

        assert voice_service.stt_available() is True
        assert voice_service.tts_available_backends() == ["pyttsx3", "piper", "coqui"]

    def test_tts_available_backends_is_list(self):
        assert isinstance(voice_service.tts_available_backends(), list)

    def test_tts_preferred_is_optional_string(self):
        preferred = voice_service.tts_preferred()
        assert preferred is None or isinstance(preferred, str)

    def test_suffix_from_filename(self):
        assert voice_service._suffix_from_filename("audio.webm") == ".webm"
        assert voice_service._suffix_from_filename("audio.mp4") == ".mp4"
        assert voice_service._suffix_from_filename(None) == ".webm"

    def test_transcribe_bytes_empty(self):
        with pytest.raises(ValueError, match="Empty"):
            voice_service.transcribe_bytes(b"", None, "es")

    def test_temp_audio_limits_suffix_and_cleanup(self, tmp_path, monkeypatch):
        monkeypatch.setattr(voice_service.tempfile, "tempdir", str(tmp_path))
        monkeypatch.setattr(config, "VOICE_MAX_AUDIO_BYTES", 3)

        with pytest.raises(ValueError, match="too large"):
            voice_service._write_temp_audio(b"1234", "../../unsafe.exe")

        path = voice_service._write_temp_audio(b"123", "../../unsafe.exe")
        assert path.endswith(".webm")
        assert os.path.isfile(path)
        voice_service._cleanup_temp(path)
        voice_service._cleanup_temp(path)
        assert not os.path.exists(path)

    def test_transcribe_requires_installed_backend(self, monkeypatch):
        monkeypatch.setattr(voice_service, "stt_available", lambda: False)

        with pytest.raises(RuntimeError, match="not installed"):
            voice_service.transcribe_bytes(b"audio", "clip.wav", "")

    def test_load_stt_uses_configuration_and_caches(self, tmp_path, monkeypatch):
        calls: list[dict] = []

        class WhisperModel:
            def __init__(self, model, **kwargs):
                calls.append({"model": model, **kwargs})

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "faster_whisper":
                return types.SimpleNamespace(WhisperModel=WhisperModel)
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        monkeypatch.setattr(voice_service, "_stt_model", None)
        monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path))
        monkeypatch.setattr(config, "VOICE_STT_MODEL", "tiny")
        monkeypatch.setenv("TRINAXAI_VOICE_DEVICE", "cpu")
        monkeypatch.setenv("TRINAXAI_VOICE_COMPUTE_TYPE", "int8")

        first = voice_service._load_stt()
        second = voice_service._load_stt()

        assert first is second
        assert calls == [
            {
                "model": "tiny",
                "device": "cpu",
                "compute_type": "int8",
                "download_root": str(tmp_path / "whisper"),
            }
        ]

    def test_load_stt_is_singleton_under_concurrency(self, monkeypatch):
        first_started = threading.Event()
        release_first = threading.Event()
        second_started = threading.Event()
        calls: list[object] = []

        class WhisperModel:
            def __init__(self, *_args, **_kwargs):
                calls.append(self)
                if len(calls) == 1:
                    first_started.set()
                    assert release_first.wait(timeout=2)
                else:
                    second_started.set()

        monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
        monkeypatch.setattr(voice_service, "_stt_model", None)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(voice_service._load_stt) for _ in range(2)]
            assert first_started.wait(timeout=2)
            assert not second_started.wait(timeout=0.2)
            release_first.set()
            models = [future.result() for future in futures]

        assert len(calls) == 1
        assert models[0] is models[1]

    @patch.object(voice_service, "stt_available", return_value=True)
    @patch.object(voice_service, "_load_stt")
    def test_transcribe_bytes_success(self, mock_load_stt, _mock_stt_available):
        mock_model = MagicMock()
        mock_model.transcribe = MagicMock(
            return_value=([SimpleNamespace(text=" hola "), SimpleNamespace(text="mundo ")], object())
        )
        mock_load_stt.return_value = mock_model

        text = voice_service.transcribe_bytes(b"fake audio", "test.webm", "es")
        assert text == "hola mundo"
        mock_model.transcribe.assert_called_once()

    @patch.object(voice_service, "tts_preferred")
    @patch.object(voice_service, "_tts_pyttsx3")
    def test_synthesize_pyttsx3(self, mock_tts, mock_preferred):
        mock_preferred.return_value = "pyttsx3"
        mock_tts.return_value = (b"fake wav", "audio/wav")

        audio, content_type = voice_service.synthesize("hola", "es")
        assert audio == b"fake wav"
        assert content_type == "audio/wav"

    @pytest.mark.parametrize("backend", ["piper", "coqui"])
    def test_synthesize_dispatches_optional_backends(self, backend, monkeypatch):
        monkeypatch.setattr(voice_service, "tts_preferred", lambda: backend)
        monkeypatch.setattr(
            voice_service, f"_tts_{backend}", lambda text, lang: (f"{text}:{lang}".encode(), "audio/wav")
        )

        assert voice_service.synthesize("hello", "en") == (b"hello:en", "audio/wav")

    def test_tts_preference_honors_config_then_quality_order(self, monkeypatch):
        monkeypatch.setattr(voice_service, "tts_available_backends", lambda: ["pyttsx3", "piper"])
        monkeypatch.setattr(config, "VOICE_TTS_ENGINE", "pyttsx3")
        assert voice_service.tts_preferred() == "pyttsx3"

        monkeypatch.setattr(config, "VOICE_TTS_ENGINE", "missing")
        assert voice_service.tts_preferred() == "piper"

        monkeypatch.setattr(voice_service, "tts_available_backends", lambda: [])
        assert voice_service.tts_preferred() is None

    def test_voice_selection_matches_language(self):
        engine = SimpleNamespace(
            getProperty=lambda _name: [
                SimpleNamespace(id="voice-fr", languages=["fr"]),
                SimpleNamespace(id="voice-es", languages=[b"es"]),
            ]
        )

        assert voice_service._pick_pyttsx3_voice(engine, "es-MX") == "voice-es"
        assert voice_service._pick_pyttsx3_voice(SimpleNamespace(getProperty=lambda _name: []), "en") is None

    def test_piper_requires_a_model_and_synthesizes_bounded_text(self, tmp_path, monkeypatch):
        module = types.SimpleNamespace(PiperVoice=None)
        monkeypatch.setitem(sys.modules, "piper", module)
        monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path))
        monkeypatch.delenv("TRINAXAI_PIPER_MODEL", raising=False)

        with pytest.raises(RuntimeError, match="model not found"):
            voice_service._tts_piper("hello", "en")

        models = tmp_path / "piper"
        models.mkdir()
        (models / "en_US-test.onnx").write_bytes(b"model")
        spoken: list[str] = []

        def synthesize_wav(text, wav_file):
            spoken.append(text)
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(16000)
            wav_file.writeframes(b"\0\0")

        module.PiperVoice = SimpleNamespace(load=lambda _path: SimpleNamespace(synthesize_wav=synthesize_wav))
        monkeypatch.setattr(config, "VOICE_TTS_MAX_CHARS", 4)

        audio, mime = voice_service._tts_piper("hello", "en")
        assert spoken == ["hell"] and mime == "audio/wav" and audio[:4] == b"RIFF"

    def test_pyttsx3_writes_audio_and_stops_engine(self, monkeypatch):
        stopped: list[bool] = []

        class Engine:
            def getProperty(self, _name):
                return [SimpleNamespace(id="en-voice", languages=["en"])]

            def setProperty(self, _name, _value):
                return None

            def save_to_file(self, text, path):
                self.text = text
                self.path = path

            def runAndWait(self):
                with open(self.path, "wb") as stream:
                    stream.write(self.text.encode())

            def stop(self):
                stopped.append(True)

        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setitem(sys.modules, "pyttsx3", types.SimpleNamespace(init=Engine))
        monkeypatch.setattr(config, "VOICE_TTS_MAX_CHARS", 4)

        assert voice_service._tts_pyttsx3("hello", "en") == (b"hell", "audio/wav")
        assert stopped == [True]

    def test_coqui_writes_audio_and_cleans_temp_file(self, monkeypatch):
        class TTS:
            def __init__(self, model):
                self.model = model

            def tts_to_file(self, *, text, file_path):
                with open(file_path, "wb") as stream:
                    stream.write(text.encode())

        package = types.ModuleType("TTS")
        api = types.ModuleType("TTS.api")
        api.TTS = TTS
        monkeypatch.setitem(sys.modules, "TTS", package)
        monkeypatch.setitem(sys.modules, "TTS.api", api)
        monkeypatch.setattr(config, "VOICE_TTS_MAX_CHARS", 3)
        monkeypatch.setenv("TRINAXAI_COQUI_MODEL", "test-model")

        assert voice_service._tts_coqui("hello", "en") == (b"hel", "audio/wav")

    def test_synthesize_no_backend(self):
        with patch.object(voice_service, "tts_preferred", return_value=None):
            with pytest.raises(RuntimeError, match="No local TTS"):
                voice_service.synthesize("hola", "es")


class TestVoiceRoutes:
    """Tests for the FastAPI voice endpoints."""

    @pytest.fixture(scope="module")
    def client(self):
        # Import app once; do not reload modules to avoid numpy issues.
        from fastapi.testclient import TestClient

        from rag_api import app

        yield TestClient(app, client=("127.0.0.1", 50000))

    def test_capabilities(self, client):
        response = client.get("/v1/voice/capabilities")
        assert response.status_code == 200
        data = response.json()
        assert "stt" in data
        assert "tts" in data
        assert isinstance(data["stt"]["available"], bool)
        assert isinstance(data["tts"]["available"], bool)

    def test_stt_empty(self, client):
        response = client.post(
            "/v1/voice/stt",
            data={"lang": "es"},
            files={"file": ("empty.wav", b"", "audio/wav")},
        )
        assert response.status_code == 400

    def test_stt_rejects_oversized_audio(self, client, monkeypatch):
        import app.routes.voice as voice_routes

        monkeypatch.setattr(voice_routes.config, "VOICE_MAX_AUDIO_BYTES", 4)
        response = client.post(
            "/v1/voice/stt",
            data={"lang": "es"},
            files={"file": ("large.wav", b"12345", "audio/wav")},
        )
        assert response.status_code == 413

    def test_stt_with_audio(self, client, monkeypatch):
        # Without Whisper installed the endpoint returns 501 (hermetic: never downloads a model).
        monkeypatch.setattr(voice_service, "_module_installed", lambda _name: False)
        fake_wav = io.BytesIO(b"RIFF\x00\x00\x00\x00WAVE")
        response = client.post(
            "/v1/voice/stt",
            data={"lang": "es"},
            files={"file": ("test.wav", fake_wav, "audio/wav")},
        )
        assert response.status_code == 501

    def test_stt_returns_transcription(self, client, monkeypatch):
        import app.routes.voice as voice_routes

        monkeypatch.setattr(voice_routes, "transcribe_bytes", lambda *_args: "hola")
        response = client.post(
            "/v1/voice/stt",
            data={"lang": "es"},
            files={"file": ("test.wav", b"RIFFaudio", "audio/wav")},
        )

        assert response.status_code == 200
        assert response.json() == {"text": "hola"}

    def test_tts(self, client):
        response = client.post(
            "/v1/voice/tts",
            json={"text": "hola", "lang": "es"},
        )
        # 200 if a TTS backend is installed, 501 otherwise.
        assert response.status_code in (200, 501)

    def test_voice_routes_hide_backend_errors(self, client, monkeypatch):
        import app.routes.voice as voice_routes

        monkeypatch.setattr(
            voice_routes,
            "transcribe_bytes",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("/private/model/path failed")),
        )
        stt = client.post(
            "/v1/voice/stt",
            data={"lang": "es"},
            files={"file": ("test.wav", b"RIFFaudio", "audio/wav")},
        )
        monkeypatch.setattr(
            voice_routes,
            "synthesize",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("/private/voice/path failed")),
        )
        tts = client.post("/v1/voice/tts", json={"text": "hello", "lang": "en"})

        assert stt.status_code == 501
        assert stt.json()["detail"]["recovery"]
        assert "/private" not in stt.text
        assert tts.status_code == 501
        assert tts.json()["detail"]["recovery"]
        assert "/private" not in tts.text

        monkeypatch.setattr(
            voice_routes,
            "transcribe_bytes",
            lambda *_args: (_ for _ in ()).throw(ValueError("bad audio")),
        )
        stt_value_error = client.post(
            "/v1/voice/stt",
            data={"lang": "en"},
            files={"file": ("test.wav", b"RIFFaudio", "audio/wav")},
        )
        assert stt_value_error.status_code == 400

        monkeypatch.setattr(voice_routes, "transcribe_bytes", lambda *_args: "recognized")
        stt_success = client.post(
            "/v1/voice/stt",
            data={"lang": "en"},
            files={"file": ("test.wav", b"RIFFaudio", "audio/wav")},
        )
        assert stt_success.status_code == 200
        assert stt_success.json() == {"text": "recognized"}

        monkeypatch.setattr(voice_routes, "synthesize", lambda *_args: (b"audio", "audio/wav"))
        tts_success = client.post("/v1/voice/tts", json={"text": "hello", "lang": "en"})
        assert tts_success.status_code == 200
        assert tts_success.content == b"audio"

    def test_tts_route_returns_501_on_empty_audio_payload(self, client, monkeypatch):
        monkeypatch.setattr(voice_service, "tts_preferred", lambda: "pyttsx3")
        monkeypatch.setattr(
            voice_service,
            "_tts_pyttsx3",
            lambda _text, _lang: (_make_padded_empty_aifc(), "audio/wav"),
        )
        response = client.post("/v1/voice/tts", json={"text": "hola", "lang": "es"})
        assert response.status_code == 501

    def test_tts_route_returns_wav_on_macos_from_threadpool(self, client, monkeypatch):
        valid_wav = _make_wav_bytes(b"\x01\x02\x03\x04")

        def fake_run(cmd, **_kwargs):
            if "?" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=_SAMPLE_SAY_VOICES.encode("utf-8"), stderr=b"")
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "wb") as stream:
                stream.write(valid_wav)
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setattr(voice_service, "tts_preferred", lambda: "pyttsx3")
        monkeypatch.setattr(subprocess, "run", fake_run)

        response = client.post("/v1/voice/tts", json={"text": "hola", "lang": "es"})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("audio/wav")
        assert response.content == valid_wav


def test_pyttsx3_voice_match_uses_language_token_not_substring() -> None:
    from types import SimpleNamespace

    from app.services.voice_service import _pick_pyttsx3_voice

    english = SimpleNamespace(id=r"HKEY\Speech\Voices\Tokens\TTS_MS_EN-US_ZIRA", languages=[])
    spanish = SimpleNamespace(id=r"HKEY\Speech\Voices\Tokens\TTS_MS_ES-ES_HELENA", languages=[])
    engine = SimpleNamespace(getProperty=lambda _name: [english, spanish])
    assert _pick_pyttsx3_voice(engine, "es") == spanish.id
    assert _pick_pyttsx3_voice(engine, "en") == english.id
    assert _pick_pyttsx3_voice(engine, "fr") is None


def test_temp_audio_is_removed_when_the_write_fails(monkeypatch) -> None:
    removed: list[str] = []

    class Broken:
        name = "/tmp/broken.webm"

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def write(self, _data):
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(voice_service.tempfile, "NamedTemporaryFile", lambda **_kw: Broken())
    monkeypatch.setattr(voice_service, "_cleanup_temp", removed.append)
    with pytest.raises(OSError):
        voice_service._write_temp_audio(b"audio", "a.webm")
    assert removed == ["/tmp/broken.webm"]


def test_stt_is_unavailable_without_faster_whisper(monkeypatch) -> None:
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "faster_whisper":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert voice_service.stt_available() is False


def test_pyttsx3_voice_skips_macos_novelty_voices_and_prefers_natural_ones() -> None:
    from types import SimpleNamespace

    from app.services.voice_service import _pick_pyttsx3_voice

    def voice(name: str, language: str) -> SimpleNamespace:
        return SimpleNamespace(id=f"com.apple.speech.synthesis.voice.{name}", name=name, languages=[language])

    # Alphabetical order, as the system lists them: the first English match is a joke voice.
    voices = [
        voice("Albert", "en_US"),
        voice("Bad News", "en_US"),
        voice("Daniel", "en_GB"),
        voice("Samantha", "en_US"),
        voice("Zarvox", "en_US"),
        voice("Eddy", "es_ES"),
        voice("Monica", "es_ES"),
        voice("Trinoids", "es_ES"),
    ]
    engine = SimpleNamespace(getProperty=lambda _name: voices)
    # Preferred names win, in the order of the preference list (Samantha before Daniel).
    assert _pick_pyttsx3_voice(engine, "en") == "com.apple.speech.synthesis.voice.Samantha"
    assert _pick_pyttsx3_voice(engine, "es") == "com.apple.speech.synthesis.voice.Monica"

    only_novelty = SimpleNamespace(getProperty=lambda _name: [voice("Albert", "en_US"), voice("Zarvox", "en_US")])
    assert _pick_pyttsx3_voice(only_novelty, "en") == "com.apple.speech.synthesis.voice.Albert"  # better than none

    unknown = [voice("Albert", "en_US"), voice("Moira", "en_IE"), voice("Tessa", "en_ZA")]
    assert _pick_pyttsx3_voice(SimpleNamespace(getProperty=lambda _name: unknown), "en").endswith(".Moira")


def _make_wav_bytes(frames: bytes, *, sample_rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        if frames:
            wav_file.writeframes(frames)
    return buf.getvalue()


def _make_padded_empty_wav(total_size: int = 4096) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, 1, 22050, 44100, 2, 16)
    fmt_chunk = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    data_chunk = b"data" + struct.pack("<I", 0)
    fllr_len = total_size - (12 + len(fmt_chunk) + 8 + len(data_chunk))
    fllr_chunk = b"FLLR" + struct.pack("<I", fllr_len) + (b"\x00" * fllr_len)
    body = b"WAVE" + fmt_chunk + fllr_chunk + data_chunk
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _make_padded_empty_aifc(total_size: int = 4096) -> bytes:
    fver_chunk = b"FVER" + struct.pack(">I", 4) + struct.pack(">I", 0xA2805140)
    # COMM: numChannels(2) + numSampleFrames(4)=0 + sampleSize(2) + sampleRate(10) + compType(4) + pstring(2)
    comm_data = struct.pack(">hIh", 1, 0, 16) + (b"\x00" * 10) + b"NONE\x00\x00"
    comm_chunk = b"COMM" + struct.pack(">I", len(comm_data)) + comm_data
    ssnd_chunk = b"SSND" + struct.pack(">I", 8) + struct.pack(">II", 0, 0)
    fllr_len = total_size - (12 + len(fver_chunk) + len(comm_chunk) + 8 + len(ssnd_chunk))
    fllr_chunk = b"FLLR" + struct.pack(">I", fllr_len) + (b"\x00" * fllr_len)
    body = b"AIFC" + fver_chunk + comm_chunk + fllr_chunk + ssnd_chunk
    return b"FORM" + struct.pack(">I", len(body)) + body


_SAMPLE_SAY_VOICES = "\n".join(
    [
        "Albert              en_US    # I have a frog in my throat.",
        "Bad News            en_US    # I sure like being inside this fancy computer",
        "Daniel              en_GB    # Hello, my name is Daniel.",
        "Eddy (English (US)) en_US    # Hello! My name is Eddy.",
        "Eddy (Spanish (Mexico)) es_MX    # ¡Hola! Me llamo Eddy.",
        "Mónica              es_ES    # Hola, me llamo Mónica y soy una voz española.",
        "Paulina             es_MX    # Hola, me llamo Paulina y soy una voz española.",
        "Samantha            en_US    # Hello, my name is Samantha.",
        "Zarvox              en_US    # That looks like a peaceful planet.",
    ]
)


def test_macos_say_synthesizes_wav_from_worker_thread_and_respects_limits(monkeypatch, tmp_path) -> None:
    calls: list[tuple[list[str], dict]] = []
    out_paths: list[str] = []
    valid_wav = _make_wav_bytes(b"\x01\x02\x03\x04")

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if "-v" in cmd and "?" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=_SAMPLE_SAY_VOICES.encode("utf-8"), stderr=b"")
        out_path = cmd[cmd.index("-o") + 1]
        out_paths.append(out_path)
        with open(out_path, "wb") as stream:
            stream.write(valid_wav)
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(voice_service, "tts_preferred", lambda: "pyttsx3")
    monkeypatch.setattr(voice_service.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(config, "VOICE_TTS_MAX_CHARS", 10)
    monkeypatch.setattr(subprocess, "run", fake_run)

    result: list[tuple[bytes, str]] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            result.append(voice_service.synthesize("Hola mundo largo de prueba", "es"))
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=5)

    assert not errors
    assert len(result) == 1
    audio, content_type = result[0]
    assert content_type == "audio/wav"
    assert audio == valid_wav
    assert audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"
    assert len(calls) == 2

    list_cmd, list_kwargs = calls[0]
    assert os.path.isabs(list_cmd[0]) and list_cmd[0].endswith("/say")
    assert list_cmd[1:] == ["-v", "?"]
    assert list_kwargs.get("timeout", 0) > 0
    assert not list_kwargs.get("shell", False)

    say_cmd, say_kwargs = calls[1]
    assert isinstance(say_cmd, list)
    assert os.path.isabs(say_cmd[0]) and say_cmd[0].endswith("/say")
    assert say_cmd[say_cmd.index("-v") + 1] == "Paulina"
    assert say_cmd[say_cmd.index("-r") + 1] == "175"
    assert "--data-format=LEI16@22050" in say_cmd
    assert say_cmd[say_cmd.index("-f") + 1] == "-"
    assert say_cmd[say_cmd.index("-o") + 1].endswith(".wav")
    assert say_kwargs.get("timeout", 0) > 0
    assert not say_kwargs.get("shell", False)
    assert say_kwargs["input"] == b"Hola mundo"
    assert len(out_paths) == 1 and not os.path.exists(out_paths[0])


def test_macos_say_passes_option_like_and_shell_text_via_stdin_only(monkeypatch) -> None:
    adversarial = "-v Zarvox --help $(whoami); rm -rf /"
    captured: list[tuple[list[str], dict]] = []
    valid_wav = _make_wav_bytes(b"\x10\x20")

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        if "?" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=_SAMPLE_SAY_VOICES.encode("utf-8"), stderr=b"")
        out_path = cmd[cmd.index("-o") + 1]
        with open(out_path, "wb") as stream:
            stream.write(valid_wav)
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", fake_run)

    audio, content_type = voice_service._tts_pyttsx3(adversarial, "en")
    assert content_type == "audio/wav"
    assert audio == valid_wav

    say_cmd, say_kwargs = captured[-1]
    assert all(adversarial not in part for part in say_cmd)
    assert "Zarvox" not in say_cmd
    assert say_cmd[say_cmd.index("-v") + 1] == "Samantha"
    assert say_cmd[say_cmd.index("-f") + 1] == "-"
    assert not say_kwargs.get("shell", False)
    assert say_kwargs["input"] == adversarial.encode("utf-8")


def test_macos_say_voice_selection_handles_spaces_parentheses_novelty_and_fallback(monkeypatch) -> None:
    valid_wav = _make_wav_bytes(b"\x01\x02")

    def run_with_voice_table(voice_table: str, lang: str) -> list[str]:
        synth_cmds: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            if "?" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=voice_table.encode("utf-8"), stderr=b"")
            synth_cmds.append(cmd)
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "wb") as stream:
                stream.write(valid_wav)
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setattr(subprocess, "run", fake_run)
        voice_service._tts_pyttsx3("hello", lang)
        assert len(synth_cmds) == 1
        return synth_cmds[0]

    # Accented preferred voice wins over novelty and ordinary voices, keeping original name.
    table_monica = "\n".join(
        [
            "Trinoids            es_ES    # Hola",
            "Eddy (Spanish (Mexico)) es_MX    # ¡Hola! Me llamo Eddy.",
            "Mónica              es_ES    # Hola, me llamo Mónica.",
        ]
    )
    cmd = run_with_voice_table(table_monica, "es")
    assert cmd[cmd.index("-v") + 1] == "Mónica"

    # Voice with spaces and nested parentheses beats novelty voices.
    table_parens = "\n".join(
        [
            "Albert              es_ES    # Hola",
            "Bad News            es_MX    # Hola",
            "Eddy (Spanish (Mexico)) es_MX    # ¡Hola! Me llamo Eddy.",
        ]
    )
    cmd = run_with_voice_table(table_parens, "es")
    assert cmd[cmd.index("-v") + 1] == "Eddy (Spanish (Mexico))"

    # Only novelty voices: pick first matching novelty voice rather than none.
    table_novelty_only = "\n".join(
        [
            "Bad News            en_US    # Hi",
            "Zarvox              en_US    # Hi",
        ]
    )
    cmd = run_with_voice_table(table_novelty_only, "en")
    assert cmd[cmd.index("-v") + 1] == "Bad News"

    # No matching language: omit -v to fall back to the system default voice.
    cmd = run_with_voice_table(_SAMPLE_SAY_VOICES, "ja")
    assert "-v" not in cmd


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_non_macos_keeps_pyttsx3_behaviour(platform: str, monkeypatch) -> None:
    properties: list[tuple[str, object]] = []
    valid_wav = _make_wav_bytes(b"\x01\x02")

    class Engine:
        def getProperty(self, _name):
            return [SimpleNamespace(id="es-voice", languages=["es"])]

        def setProperty(self, name, value):
            properties.append((name, value))

        def save_to_file(self, _text, path):
            self.path = path

        def runAndWait(self):
            with open(self.path, "wb") as stream:
                stream.write(valid_wav)

        def stop(self):
            return None

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "pyttsx3", types.SimpleNamespace(init=Engine))
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("say called")))

    audio, content_type = voice_service._tts_pyttsx3("hola", "es")
    assert audio == valid_wav
    assert content_type == "audio/wav"
    assert ("rate", 175) in properties
    assert ("voice", "es-voice") in properties


@pytest.mark.parametrize("first_chunk", [0, 20, 60])
def test_pyttsx3_waits_for_a_file_written_after_run_and_wait_returns(first_chunk: int, monkeypatch) -> None:
    """The espeak driver can return from runAndWait() before its file is complete."""
    valid_wav = _make_wav_bytes(b"\x01\x02" * 100)
    stopped_with: list[int] = []
    writers: list[threading.Timer] = []

    class LateEngine:
        def getProperty(self, _name):
            return []

        def setProperty(self, _name, _value):
            return None

        def save_to_file(self, _text, path):
            self.path = path

        def runAndWait(self):
            with open(self.path, "wb") as stream:
                stream.write(valid_wav[:first_chunk])

            def finish():
                with open(self.path, "wb") as stream:
                    stream.write(valid_wav)

            writers.append(threading.Timer(0.2, finish))
            writers[-1].start()

        def stop(self):
            stopped_with.append(os.path.getsize(self.path) if os.path.exists(self.path) else -1)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "pyttsx3", types.SimpleNamespace(init=LateEngine))

    try:
        assert voice_service._tts_pyttsx3("hola", "es") == (valid_wav, "audio/wav")
    finally:
        writers[-1].join()
    assert len(stopped_with) == 1


def test_macos_say_raises_runtime_error_on_failure_timeout_and_empty_audio(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(voice_service.tempfile, "tempdir", str(tmp_path))

    # Non-zero exit code
    def fail_run(cmd, **_kwargs):
        if "?" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"Audio error")

    monkeypatch.setattr(subprocess, "run", fail_run)
    with pytest.raises(RuntimeError):
        voice_service._tts_pyttsx3("hola", "es")
    assert list(tmp_path.iterdir()) == []

    # Timeout
    def timeout_run(cmd, **_kwargs):
        if "?" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        raise subprocess.TimeoutExpired(cmd, timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout_run)
    with pytest.raises(RuntimeError):
        voice_service._tts_pyttsx3("hola", "es")
    assert list(tmp_path.iterdir()) == []

    # Missing binary / OSError
    def missing_run(_cmd, **_kwargs):
        raise FileNotFoundError("/usr/bin/say")

    monkeypatch.setattr(subprocess, "run", missing_run)
    with pytest.raises(RuntimeError):
        voice_service._tts_pyttsx3("hola", "es")
    assert list(tmp_path.iterdir()) == []

    # Exit 0 but wrote 4096-byte empty WAV / AIFF-C / 0 bytes
    for bad_payload in (b"", _make_wav_bytes(b""), _make_padded_empty_wav(), _make_padded_empty_aifc()):

        def bad_audio_run(cmd, _payload=bad_payload, **_kwargs):
            if "?" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "wb") as stream:
                stream.write(_payload)
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        monkeypatch.setattr(subprocess, "run", bad_audio_run)
        with pytest.raises(RuntimeError):
            voice_service._tts_pyttsx3("hola", "es")
        assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "empty_payload",
    [
        b"",
        _make_wav_bytes(b""),
        _make_padded_empty_wav(),
        _make_padded_empty_aifc(),
    ],
    ids=["zero-bytes", "empty-wav-header", "padded-empty-wav", "padded-empty-aifc"],
)
def test_empty_or_header_only_audio_raises_runtime_error_across_backends(
    empty_payload: bytes, tmp_path, monkeypatch
) -> None:
    # 1. pyttsx3 on Linux
    stopped: list[bool] = []

    class EmptyEngine:
        def getProperty(self, _name):
            return []

        def setProperty(self, _name, _value):
            return None

        def save_to_file(self, _text, path):
            self.path = path

        def runAndWait(self):
            with open(self.path, "wb") as stream:
                stream.write(empty_payload)

        def stop(self):
            stopped.append(True)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(voice_service, "_TTS_FILE_TIMEOUT", 0.1)
    monkeypatch.setitem(sys.modules, "pyttsx3", types.SimpleNamespace(init=EmptyEngine))
    with pytest.raises(RuntimeError):
        voice_service._tts_pyttsx3("hello", "en")
    assert stopped == [True]

    # 2. coqui
    class EmptyCoqui:
        def __init__(self, _model):
            return None

        def tts_to_file(self, *, text, file_path):
            del text
            with open(file_path, "wb") as stream:
                stream.write(empty_payload)

    package = types.ModuleType("TTS")
    api = types.ModuleType("TTS.api")
    api.TTS = EmptyCoqui
    monkeypatch.setitem(sys.modules, "TTS", package)
    monkeypatch.setitem(sys.modules, "TTS.api", api)
    monkeypatch.setenv("TRINAXAI_COQUI_MODEL", "test-model")
    with pytest.raises(RuntimeError):
        voice_service._tts_coqui("hello", "en")

    # 3. synthesize() wrapper rejects empty audio from any backend
    monkeypatch.setattr(voice_service, "tts_preferred", lambda: "pyttsx3")
    monkeypatch.setattr(voice_service, "_tts_pyttsx3", lambda _text, _lang: (empty_payload, "audio/wav"))
    with pytest.raises(RuntimeError):
        voice_service.synthesize("hello", "en")


def test_piper_raises_runtime_error_when_zero_frames_written(tmp_path, monkeypatch) -> None:
    models = tmp_path / "piper"
    models.mkdir()
    (models / "en_US-test.onnx").write_bytes(b"model")

    def write_header_only(_text, wav_file):
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)

    module = types.SimpleNamespace(
        PiperVoice=SimpleNamespace(load=lambda _path: SimpleNamespace(synthesize_wav=write_header_only))
    )
    monkeypatch.setitem(sys.modules, "piper", module)
    monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path))
    monkeypatch.delenv("TRINAXAI_PIPER_MODEL", raising=False)

    with pytest.raises(RuntimeError):
        voice_service._tts_piper("hello", "en")
