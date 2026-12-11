"""TrinaxAI — local voice services (STT + TTS).

Servicios de voz locales para el fallback del modo llamada. Se cargan de forma
perezosa (lazy) para no ralentizar el arranque de la API cuando no se usan.

Local voice services for the call-mode fallback. They are loaded lazily so the
API startup is not slowed down when voice is not used.
"""

from __future__ import annotations

import io
import logging
import os
import platform
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

from trinaxai import config

LOG = logging.getLogger("trinaxai.voice_service")

# Lazy model cache / caché perezosa de modelos
_stt_model: Any | None = None
# ponytail: one process-wide lock; use per-model locks only if multiple STT models are loaded.
_stt_model_lock = threading.Lock()
_stt_loader: _SttLoader | None = None
_stt_loader_lock = threading.Lock()

# The command that installs or repairs the voice dependencies of an installation.
VOICE_FIX_COMMAND = "trinaxai update"
_DEFAULT_LOAD_TIMEOUT = 45.0
_MLX_SAMPLE_RATE = 16000
# Whisper model names (as used by faster-whisper) mapped to their MLX conversions.
_MLX_REPOS = {
    "tiny": "mlx-community/whisper-tiny-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
    "turbo": "mlx-community/whisper-large-v3-turbo",
}
# Multilingual defaults sized to the hardware profile (download size: 145 MB, 480 MB, 1.6 GB).
_MLX_PROFILE_MODELS = {"8gb": "base", "16gb": "small", "32gb": "large-v3-turbo", "64gb": "large-v3-turbo"}


class SttModelLoadingError(RuntimeError):
    """The speech model is still downloading or loading; the request may be retried shortly."""


def _module_installed(name: str) -> bool:
    """Return True if *name* imports (``__import__`` so tests can simulate installed modules)."""
    try:
        __import__(name)
    except (ImportError, OSError):
        return False
    return True


def _apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def stt_backend() -> str | None:
    """Return the speech-to-text backend in use: ``mlx-whisper``, ``faster-whisper`` or None.

    MLX runs Whisper on the Apple Silicon GPU; it is preferred there when importable (it decodes
    audio with faster-whisper's PyAV decoder, so both must be installed). Every other platform, and
    ``TRINAXAI_VOICE_STT_BACKEND=faster-whisper``, uses faster-whisper.
    """
    requested = os.getenv("TRINAXAI_VOICE_STT_BACKEND", "auto").strip().lower() or "auto"
    faster_whisper = _module_installed("faster_whisper")
    if requested != "faster-whisper" and faster_whisper and _apple_silicon() and _module_installed("mlx_whisper"):
        return "mlx-whisper"
    return "faster-whisper" if faster_whisper else None


def stt_available() -> bool:
    """Return True if a local Whisper backend is importable."""
    return stt_backend() is not None


def mlx_model_repo() -> str:
    """Hugging Face repo (or local path) of the MLX Whisper model to use."""
    override = os.getenv("TRINAXAI_VOICE_MLX_MODEL", "").strip()
    if override:
        return override
    profile_model = _MLX_PROFILE_MODELS.get(str(getattr(config, "TRINAXAI_PROFILE", "")).lower(), "small")
    name = config.VOICE_STT_MODEL.strip() if os.getenv("TRINAXAI_VOICE_STT_MODEL", "").strip() else profile_model
    if "/" in name:
        return name
    return _MLX_REPOS.get(name.lower(), _MLX_REPOS[profile_model])


class _MlxWhisperModel:
    """faster-whisper-shaped adapter around ``mlx_whisper.transcribe``.

    MLX arrays belong to the thread that created them, so every transcription runs on one
    dedicated worker thread.
    """

    def __init__(self, repo: str) -> None:
        if os.path.isdir(repo):
            self.path = repo
        else:
            from huggingface_hub import snapshot_download

            self.path = snapshot_download(repo_id=repo, cache_dir=os.path.join(config.PERSIST_DIR, "whisper-mlx"))
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="trinaxai-mlx-whisper")

    def transcribe(self, path: str, language: str | None = None) -> tuple[list[Any], dict[str, Any]]:
        return self._worker.submit(self._transcribe, path, language).result()

    def _transcribe(self, path: str, language: str | None) -> tuple[list[Any], dict[str, Any]]:
        import mlx_whisper
        from faster_whisper.audio import decode_audio

        options: dict[str, Any] = {"path_or_hf_repo": self.path, "verbose": None}
        if language:
            options["language"] = language
        result = mlx_whisper.transcribe(decode_audio(path, sampling_rate=_MLX_SAMPLE_RATE), **options)
        return [SimpleNamespace(text=str(result.get("text") or ""))], result


def _load_stt() -> Any:
    """Load the speech-to-text model once and cache it."""
    global _stt_model
    if _stt_model is not None:
        return _stt_model
    with _stt_model_lock:
        if _stt_model is not None:
            return _stt_model
        if stt_backend() == "mlx-whisper":
            repo = mlx_model_repo()
            _stt_model = _MlxWhisperModel(repo)
            LOG.info("mlx-whisper STT loaded: %s", repo)
            return _stt_model
        from faster_whisper import WhisperModel

        # Apple Silicon has no CUDA: CTranslate2 runs on the CPU, where int8 is the fast choice.
        default_device, default_compute = ("cpu", "int8") if _apple_silicon() else ("auto", "default")
        model_name = config.VOICE_STT_MODEL
        device = os.getenv("TRINAXAI_VOICE_DEVICE", default_device).strip() or default_device
        compute_type = os.getenv("TRINAXAI_VOICE_COMPUTE_TYPE", default_compute).strip() or default_compute
        download_root = os.path.join(config.PERSIST_DIR, "whisper")
        _stt_model = WhisperModel(
            model_name,
            device=device,
            compute_type=compute_type,
            download_root=download_root,
        )
        LOG.info("faster-whisper STT loaded: %s (%s/%s)", model_name, device, compute_type)
        return _stt_model


class _SttLoader(threading.Thread):
    """Loads (and on first use downloads) the model without tying it to one request."""

    def __init__(self) -> None:
        super().__init__(name="trinaxai-stt-load", daemon=True)
        self.model: Any | None = None
        self.error: BaseException | None = None

    def run(self) -> None:
        try:
            self.model = _load_stt()
        except Exception as exc:  # noqa: BLE001 - reported to the waiting request
            self.error = exc


def _stt_load_timeout() -> float:
    raw = os.getenv("TRINAXAI_VOICE_LOAD_TIMEOUT", "").strip()
    try:
        value = float(raw) if raw else _DEFAULT_LOAD_TIMEOUT
    except ValueError:
        value = _DEFAULT_LOAD_TIMEOUT
    return max(0.1, min(value, 600.0))


def _get_stt_model() -> Any:
    """Return the model, waiting a bounded time for a first-use download or load.

    A download that outlasts the wait keeps running in the background, so a later request finds
    the model ready; a failed load is retried by the next request.
    """
    global _stt_loader
    if _stt_model is not None:
        return _stt_model
    with _stt_loader_lock:
        loader = _stt_loader
        if loader is None or (not loader.is_alive() and loader.model is None):
            loader = _SttLoader()
            _stt_loader = loader
            loader.start()
    loader.join(_stt_load_timeout())
    if loader.is_alive():
        raise SttModelLoadingError("The speech recognition model is still downloading or loading")
    if loader.model is None:
        raise RuntimeError("The speech recognition model could not be loaded") from loader.error
    return loader.model


def _suffix_from_filename(filename: str | None) -> str:
    """Pick a safe temp suffix from the uploaded filename."""
    if filename:
        ext = os.path.splitext(filename)[1].lower()
        if ext in {".webm", ".mp3", ".mp4", ".m4a", ".ogg", ".wav", ".flac"}:
            return ext
    return ".webm"


def _write_temp_audio(data: bytes, filename: str | None) -> str:
    """Write uploaded audio to a temp file and return its path."""
    if not data:
        raise ValueError("Empty audio payload")
    if len(data) > config.VOICE_MAX_AUDIO_BYTES:
        raise ValueError(f"Audio too large: {len(data)} bytes")
    suffix = _suffix_from_filename(filename)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        try:
            tmp.write(data)
        except OSError:
            _cleanup_temp(tmp.name)
            raise
        return tmp.name


def _cleanup_temp(path: str) -> None:
    """Remove a temp file, ignoring errors."""
    try:
        os.remove(path)
    except OSError:
        pass


def transcribe_bytes(data: bytes, filename: str | None, lang: str) -> str:
    """Transcribe audio bytes to text using local Whisper.

    Args:
        data: Raw audio bytes from the client.
        filename: Optional original filename for extension guessing.
        lang: Language hint (e.g. 'es', 'en'). Whisper accepts it for the
            'language' argument. Pass empty string to let it auto-detect.

    Returns:
        Transcribed text, stripped.
    """
    if not data:
        raise ValueError("Empty audio payload")
    if not stt_available():
        raise RuntimeError("Whisper STT is not installed")
    path = _write_temp_audio(data, filename)
    try:
        model = _get_stt_model()
        kwargs: dict[str, Any] = {}
        if lang:
            kwargs["language"] = lang
        segments, _info = model.transcribe(path, **kwargs)
        return " ".join(str(segment.text).strip() for segment in segments if segment.text).strip()
    finally:
        _cleanup_temp(path)


# ── TTS backends / motores de TTS ──


def _macos_say_available() -> bool:
    """Return True on macOS when the built-in ``say`` synthesizer is present."""
    return sys.platform == "darwin" and os.path.isfile(_MACOS_SAY_BIN) and os.access(_MACOS_SAY_BIN, os.X_OK)


def tts_available_backends() -> list[str]:
    """Return the list of installed local TTS backends."""
    backends = []
    if _macos_say_available():
        backends.append("say")
    try:
        import pyttsx3  # noqa: F401

        backends.append("pyttsx3")
    except ImportError:
        pass
    try:
        import piper  # noqa: F401  (the piper-tts distribution installs the `piper` module)

        backends.append("piper")
    except ImportError:
        pass
    try:
        from TTS.api import TTS  # noqa: F401

        backends.append("coqui")
    except ImportError:
        pass
    return backends


def tts_preferred() -> str | None:
    """Pick the preferred backend according to the config and availability."""
    available = tts_available_backends()
    requested = config.VOICE_TTS_ENGINE
    if requested and requested in available:
        return requested
    # Piper = best quality/weight ratio · Coqui = best quality · say = macOS built-in · pyttsx3 = universal
    for b in ("piper", "coqui", "say", "pyttsx3"):
        if b in available:
            return b
    return None


# macOS ships joke voices ("Albert", "Zarvox", "Bubbles"...) next to the real ones, and the first
# voice that matches a language alphabetically is often one of them.
_NOVELTY_VOICES = frozenset(
    {
        "albert",
        "bad news",
        "bahh",
        "bells",
        "boing",
        "bubbles",
        "cellos",
        "fred",
        "good news",
        "jester",
        "junior",
        "kathy",
        "organ",
        "ralph",
        "superstar",
        "trinoids",
        "whisper",
        "wobble",
        "zarvox",
    }
)
_PREFERRED_VOICES = ("samantha", "alex", "daniel", "karen", "paulina", "monica", "jorge", "juan", "diego")
_TTS_RATE = 175
_TTS_FILE_TIMEOUT = 10.0
_MACOS_SAY_BIN = "/usr/bin/say"
_MACOS_SAY_TIMEOUT = 30
_MACOS_SAY_VOICES_TIMEOUT = 10
_SAY_VOICE_LINE_RE = re.compile(r"^(?P<name>.+?)\s+(?P<locale>[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]+)*)$")


def _voice_name(voice: Any) -> str:
    name = str(getattr(voice, "name", "") or "").strip().lower()
    if name:
        return name
    return str(getattr(voice, "id", "")).rsplit(".", 1)[-1].lower()


def _normalize_voice_name(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return folded.split("(", 1)[0].strip().lower()


def _voice_rank(name: str) -> int:
    normalized = _normalize_voice_name(name)
    if normalized in _NOVELTY_VOICES:
        return len(_PREFERRED_VOICES) + 1
    # Listed names first, in the order of the list; any other voice sits between.
    return _PREFERRED_VOICES.index(normalized) if normalized in _PREFERRED_VOICES else len(_PREFERRED_VOICES)


def _wav_has_audio_data(data: bytes) -> bool:
    """Return True if a RIFF/WAVE payload contains at least one byte of audio data."""
    offset = 12
    total = len(data)
    while offset + 8 <= total:
        chunk_id = data[offset : offset + 4]
        chunk_size = struct.unpack_from("<I", data, offset + 4)[0]
        payload_start = offset + 8
        if chunk_id == b"data":
            available = max(0, total - payload_start)
            return min(chunk_size, available) > 0
        offset = payload_start + chunk_size + (chunk_size & 1)
    return False


def _aiff_has_audio_data(data: bytes) -> bool:
    """Return True if an AIFF/AIFF-C payload contains at least one frame and audio byte."""
    offset = 12
    total = len(data)
    num_frames: int | None = None
    has_ssnd_audio = False
    while offset + 8 <= total:
        chunk_id = data[offset : offset + 4]
        chunk_size = struct.unpack_from(">I", data, offset + 4)[0]
        payload_start = offset + 8
        available = max(0, total - payload_start)
        effective_size = min(chunk_size, available)
        if chunk_id == b"COMM" and effective_size >= 6:
            num_frames = struct.unpack_from(">I", data, payload_start + 2)[0]
        elif chunk_id == b"SSND" and effective_size > 8:
            # SSND begins with 8 bytes (offset + blockSize) before the sound data.
            has_ssnd_audio = True
        offset = payload_start + chunk_size + (chunk_size & 1)
    if not has_ssnd_audio:
        return False
    return num_frames is None or num_frames > 0


def _has_audio_data(data: bytes) -> bool:
    """Return True if *data* contains actual audio payload, not just empty bytes or a header."""
    if not data:
        return False
    if data[:4] == b"RIFF":
        if len(data) < 12:
            return False
        if data[8:12] == b"WAVE":
            return _wav_has_audio_data(data)
    if data[:4] == b"FORM":
        if len(data) < 12:
            return False
        if data[8:12] in (b"AIFF", b"AIFC"):
            return _aiff_has_audio_data(data)
    return True


def _require_audio_data(data: bytes, backend: str) -> bytes:
    """Raise RuntimeError if *data* contains no audio payload."""
    if not _has_audio_data(data):
        raise RuntimeError(f"TTS backend '{backend}' produced no audio data")
    return data


def _read_finished_audio(path: str) -> bytes:
    """Read *path* once it is fully written.

    pyttsx3's espeak driver can return from ``runAndWait()`` before its file exists
    or is complete, so wait until the length declared in the RIFF header is on disk.
    """
    deadline = time.monotonic() + _TTS_FILE_TIMEOUT
    while True:
        with open(path, "rb") as stream:
            audio = stream.read()
        finished = bool(audio) and (audio[:4] != b"RIFF" or len(audio) >= 8 + int.from_bytes(audio[4:8], "little"))
        if finished or time.monotonic() >= deadline:
            return audio
        time.sleep(0.05)


def _pick_pyttsx3_voice(engine: Any, lang: str) -> str | None:
    """Choose a voice matching the requested language, preferring natural ones.

    Among the voices for the language, known good voices come first (in the order of
    ``_PREFERRED_VOICES``), joke voices last, and the engine's own order breaks ties (so engines without such voices behave as before).
    """
    voices = engine.getProperty("voices")
    if not voices:
        return None
    base = lang.lower()[:2]
    matches = []
    for v in voices:
        voice_id = getattr(v, "id", "").lower()
        voice_languages = getattr(v, "languages", []) or []
        voice_languages = [str(language).lower() for language in voice_languages]
        # Match the language code as a whole token: a bare substring hits "voices"/"synthesis" for "es".
        if re.search(rf"(?<![a-z]){re.escape(base)}(?![a-z])", voice_id) or any(
            re.match(rf"\W*{re.escape(base)}(?![a-z])", language) for language in voice_languages
        ):
            matches.append(v)
    if not matches:
        return None

    return str(min(matches, key=lambda v: _voice_rank(_voice_name(v))).id)  # min() keeps the first of equals


def _parse_macos_voices(output: str) -> list[tuple[str, str]]:
    """Parse ``say -v '?'`` output lines into ``(name, locale)`` pairs."""
    voices: list[tuple[str, str]] = []
    for line in output.splitlines():
        if "#" not in line:
            continue
        head = line.split("#", 1)[0].strip()
        match = _SAY_VOICE_LINE_RE.match(head)
        if match:
            voices.append((match.group("name").strip(), match.group("locale")))
    return voices


def _pick_macos_voice(lang: str) -> str | None:
    """Choose a macOS ``say`` voice matching *lang* using the pyttsx3 preference rules."""
    base = lang.strip().lower()[:2]
    if not base:
        return None
    try:
        result = subprocess.run(
            [_MACOS_SAY_BIN, "-v", "?"],
            capture_output=True,
            timeout=_MACOS_SAY_VOICES_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        LOG.warning("Failed to list macOS say voices: %s", exc)
        return None
    if result.returncode != 0:
        LOG.warning("macOS say -v '?' exited with code %s", result.returncode)
        return None

    raw_stdout = result.stdout
    output = raw_stdout.decode("utf-8", errors="replace") if isinstance(raw_stdout, bytes) else (raw_stdout or "")
    matches = [
        name for name, locale in _parse_macos_voices(output) if re.match(rf"{re.escape(base)}(?![a-z])", locale.lower())
    ]
    if not matches:
        return None
    return min(matches, key=_voice_rank)  # min() keeps the first of equals


def _tts_macos_say(text: str, lang: str) -> tuple[bytes, str]:
    """Synthesize speech on macOS using ``/usr/bin/say`` in a subprocess and return WAV bytes."""
    if len(text) > config.VOICE_TTS_MAX_CHARS:
        text = text[: config.VOICE_TTS_MAX_CHARS]

    voice = _pick_macos_voice(lang)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name

    cmd = [_MACOS_SAY_BIN]
    if voice:
        cmd.extend(["-v", voice])
    cmd.extend(["-r", str(_TTS_RATE), "-o", out_path, "--data-format=LEI16@22050", "-f", "-"])

    try:
        try:
            result = subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=_MACOS_SAY_TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"macOS say timed out after {_MACOS_SAY_TIMEOUT}s") from exc
        except OSError as exc:
            raise RuntimeError(f"macOS say failed to execute: {exc}") from exc

        if result.returncode != 0:
            raw_stderr = result.stderr
            stderr = (
                raw_stderr.decode("utf-8", errors="replace").strip()
                if isinstance(raw_stderr, bytes)
                else str(raw_stderr or "").strip()
            )
            detail = f": {stderr}" if stderr else ""
            raise RuntimeError(f"macOS say exited with code {result.returncode}{detail}")

        try:
            with open(out_path, "rb") as f:
                audio = f.read()
        except OSError as exc:
            raise RuntimeError(f"macOS say failed to read audio file: {exc}") from exc
    finally:
        _cleanup_temp(out_path)

    if not (len(audio) >= 12 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE" and _wav_has_audio_data(audio)):
        raise RuntimeError("macOS say produced no valid WAV audio data")
    return audio, "audio/wav"


def _tts_pyttsx3(text: str, lang: str) -> tuple[bytes, str]:
    """Synthesize speech with pyttsx3 (or macOS ``say`` on Darwin) and return WAV bytes."""
    if sys.platform == "darwin":
        return _tts_macos_say(text, lang)

    import pyttsx3

    if len(text) > config.VOICE_TTS_MAX_CHARS:
        text = text[: config.VOICE_TTS_MAX_CHARS]

    engine = pyttsx3.init()
    engine.setProperty("rate", _TTS_RATE)
    voice_id = _pick_pyttsx3_voice(engine, lang)
    if voice_id:
        engine.setProperty("voice", voice_id)

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name
    try:
        engine.save_to_file(text, out_path)
        engine.runAndWait()
        audio = _read_finished_audio(out_path)
    finally:
        _cleanup_temp(out_path)
        engine.stop()
    return _require_audio_data(audio, "pyttsx3"), "audio/wav"


def _find_piper_model(model_dir: str, lang: str) -> str | None:
    """First ``<lang>*.onnx`` voice under *model_dir* (Piper ships voices as .onnx + .onnx.json)."""
    base = lang.lower()[:2]
    for name in sorted(os.listdir(model_dir)) if os.path.isdir(model_dir) else []:
        if name.lower().startswith(base) and name.endswith(".onnx"):
            return os.path.join(model_dir, name)
    return None


def _tts_piper(text: str, lang: str) -> tuple[bytes, str]:
    """Synthesize speech with Piper (lightweight ONNX TTS)."""
    from piper import PiperVoice

    if len(text) > config.VOICE_TTS_MAX_CHARS:
        text = text[: config.VOICE_TTS_MAX_CHARS]

    # Piper voice models live in storage/piper or are configured via env.
    model_dir = os.path.join(config.PERSIST_DIR, "piper")
    model_path = os.getenv("TRINAXAI_PIPER_MODEL") or _find_piper_model(model_dir, lang)
    if not model_path or not os.path.exists(model_path):
        raise RuntimeError(f"Piper model not found for language {lang}")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        PiperVoice.load(model_path).synthesize_wav(text, wav_file)
    return _require_audio_data(buffer.getvalue(), "piper"), "audio/wav"


def _tts_coqui(text: str, lang: str) -> tuple[bytes, str]:
    """Synthesize speech with Coqui TTS (heavier, higher quality)."""
    from TTS.api import TTS

    if len(text) > config.VOICE_TTS_MAX_CHARS:
        text = text[: config.VOICE_TTS_MAX_CHARS]

    model_name = os.getenv("TRINAXAI_COQUI_MODEL") or (
        "tts_models/es/mai/tacotron2-DDC" if lang.lower().startswith("es") else "tts_models/en/ljspeech/tacotron2-DDC"
    )
    tts = TTS(model_name)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name
    try:
        tts.tts_to_file(text=text, file_path=out_path)
        with open(out_path, "rb") as f:
            audio = f.read()
    finally:
        _cleanup_temp(out_path)
    return _require_audio_data(audio, "coqui"), "audio/wav"


def synthesize(text: str, lang: str = "es") -> tuple[bytes, str]:
    """Synthesize text to audio using the preferred local backend.

    Args:
        text: Text to speak.
        lang: Target language (e.g. 'es', 'en').

    Returns:
        Tuple of (audio bytes, content type).
    """
    preferred = tts_preferred()
    if preferred == "piper":
        audio, content_type = _tts_piper(text, lang)
    elif preferred == "coqui":
        audio, content_type = _tts_coqui(text, lang)
    elif preferred == "say":
        audio, content_type = _tts_macos_say(text, lang)
    elif preferred == "pyttsx3":
        audio, content_type = _tts_pyttsx3(text, lang)
    else:
        raise RuntimeError("No local TTS backend available")
    return _require_audio_data(audio, preferred), content_type


def voice_status() -> dict[str, str | None]:
    """Active STT and TTS backends (None when missing) and the command that repairs them."""
    return {"stt": stt_backend(), "tts": tts_preferred(), "fix": VOICE_FIX_COMMAND}
