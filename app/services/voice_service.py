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
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
from typing import Any

from trinaxai import config

LOG = logging.getLogger("trinaxai.voice_service")

# Lazy model cache / caché perezosa de modelos
_stt_model: Any | None = None
# ponytail: one process-wide lock; use per-model locks only if multiple STT models are loaded.
_stt_model_lock = threading.Lock()


def stt_available() -> bool:
    """Return True if the local Whisper backend is importable."""
    try:
        from faster_whisper import WhisperModel  # noqa: F401

        return True
    except ImportError:
        return False


def _load_stt() -> Any:
    """Load faster-whisper once and cache it."""
    global _stt_model
    if _stt_model is not None:
        return _stt_model
    with _stt_model_lock:
        if _stt_model is not None:
            return _stt_model
        from faster_whisper import WhisperModel

        model_name = config.VOICE_STT_MODEL
        device = os.getenv("TRINAXAI_VOICE_DEVICE", "auto").strip() or "auto"
        compute_type = os.getenv("TRINAXAI_VOICE_COMPUTE_TYPE", "default").strip() or "default"
        download_root = os.path.join(config.PERSIST_DIR, "whisper")
        _stt_model = WhisperModel(
            model_name,
            device=device,
            compute_type=compute_type,
            download_root=download_root,
        )
        LOG.info("faster-whisper STT loaded: %s (%s/%s)", model_name, device, compute_type)
        return _stt_model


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
        model = _load_stt()
        kwargs: dict[str, Any] = {}
        if lang:
            kwargs["language"] = lang
        segments, _info = model.transcribe(path, **kwargs)
        return " ".join(str(segment.text).strip() for segment in segments if segment.text).strip()
    finally:
        _cleanup_temp(path)


# ── TTS backends / motores de TTS ──


def tts_available_backends() -> list[str]:
    """Return the list of installed local TTS backends."""
    backends = []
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
    # Piper = best quality/weight ratio · Coqui = best quality · pyttsx3 = universal
    for b in ("piper", "coqui", "pyttsx3"):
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
    elif preferred == "pyttsx3":
        audio, content_type = _tts_pyttsx3(text, lang)
    else:
        raise RuntimeError("No local TTS backend available")
    return _require_audio_data(audio, preferred), content_type
