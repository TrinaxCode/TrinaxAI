#!/usr/bin/env python3
"""Record reproducible product demos against an isolated loopback installation."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MODEL = "qwen3.5:4b"
EMBED = "qwen3-embedding:0.6b"
OLLAMA = "http://127.0.0.1:11434"
OUTPUTS = {"mp4": ".mp4", "webm": ".webm", "poster": ".poster.jpg", "webp": ".webp"}
LIMITS = {"mp4": 4_000_000, "webm": 4_000_000, "webp": 3_000_000}
HTTP = build_opener(ProxyHandler({}))


@dataclass(frozen=True)
class Clip:
    prompts: dict[str, str]
    terminal: bool = False


def clip(en: str = "", es: str = "", *, terminal: bool = False) -> Clip:
    return Clip({"en": en, "es": es}, terminal)


CLIPS = {
    "chat-rag": clip(
        "Where are the Project Lighthouse field kits stored? Cite the source.",
        "¿Dónde se guardan los kits de campo del Proyecto Faro? Cita la fuente.",
    ),
    "index": clip(),
    "agent-approval": clip(
        "Read field-guide.md, then use run_command with exactly: wc -l field-guide.md. Report the line count.",
        "Lee field-guide.md; luego usa run_command con exactamente: wc -l field-guide.md. Indica el total de líneas.",
    ),
    "agent-web": clip(
        "Use web_search to find the official Python documentation. Summarize one result and include its URL.",
        "Usa web_search para buscar la documentación oficial de Python. Resume un resultado e incluye su URL.",
    ),
    "pair": clip(),
    "voice-call": clip(
        "What is a lighthouse? Answer in one short sentence.",
        "¿Qué es un faro? Responde en una frase corta.",
    ),
    "tui": clip(
        "Use run_command with exactly: wc -l field-guide.md. Do not call read_file. Then summarize Project Lighthouse in one sentence.",
        "Usa run_command con exactamente: wc -l field-guide.md. No llames a read_file. Luego resume el Proyecto Faro en una frase.",
        terminal=True,
    ),
    "cli-research": clip(
        "Where are the Project Lighthouse field kits stored?",
        "¿Dónde se guardan los kits de campo del Proyecto Faro?",
        terminal=True,
    ),
    "cli-agent": clip(
        "Use write_file to replace only checklist.txt with exactly: Field kits checked.",
        "Usa write_file para reemplazar solo checklist.txt con exactamente: Kits de campo revisados.",
        terminal=True,
    ),
    "cli-doctor": clip(terminal=True),
}

FETCH_PROMPTS = {
    "en": "Use web_fetch to read exactly https://example.com and summarize the page in one sentence.",
    "es": "Usa web_fetch para leer exactamente https://example.com y resume la página en una frase.",
}
PYTHON_FETCH_PROMPTS = {
    "en": "Use web_fetch to read exactly https://docs.python.org/3/ and summarize the page in one sentence.",
    "es": "Usa web_fetch para leer exactamente https://docs.python.org/3/ y resume la página en una frase.",
}
_VOICE_SNAPSHOT: Path | None = None


class Skip(RuntimeError):
    """A scenario prerequisite is missing."""


def vhs_double(value: str) -> str:
    """Quote one VHS double-quoted token."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_tape(name: str, lang: str, output: Path) -> str:
    if not CLIPS[name].terminal:
        raise ValueError(f"{name} is not a terminal clip")
    prompt = CLIPS[name].prompts[lang]
    template = (HERE / "tapes" / f"{name}.tape").read_text()
    # VHS string tokens support backticks; our static prompts contain none.
    research = f"trinaxai --lang {lang} research --depth 1 --no-thinking --session recording {shlex.quote(prompt)}"
    fields = {
        "output": f'Output "{output}"',
        "lang": lang,
        "prompt": f"`{prompt}`",
        "argument": f"`{shlex.quote(prompt)}`",
        "command": vhs_double(research),
    }
    theme = (HERE / "tapes" / "theme.tape").read_text()
    if name == "tui":
        # The full-screen interface has fewer columns to fill, so a larger font keeps it legible when scaled down.
        theme = theme.replace("Set FontSize 20", "Set FontSize 26")
    return fields["output"] + "\n" + theme + template.format(**fields)


def atempo_chain(speed: float) -> str:
    """Split a speed-up into atempo factors that stay inside 0.5–2.0."""
    remaining = max(speed, 0.5)
    factors: list[float] = []
    while remaining > 2:
        factors.append(2.0)
        remaining /= 2
    factors.append(remaining)
    return ",".join(f"atempo={factor:.6g}" for factor in factors)


def ffmpeg_args(source: Path, target: Path, speed: float, quality: int = 0, audio: Path | None = None) -> list[str]:
    ext = target.suffix
    filters = f"setpts=PTS/{speed:.8g},scale=1280:720:flags=lanczos,fps=24"
    options = {
        ".mp4": [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            str(23 + quality),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "faststart",
        ],
        ".webm": [
            "-c:v",
            "libvpx-vp9",
            "-deadline",
            "good",
            "-cpu-used",
            "4",
            "-b:v",
            "0",
            "-crf",
            str(32 + quality),
            "-pix_fmt",
            "yuv420p",
        ],
        ".webp": ["-c:v", "libwebp_anim", "-quality", str(max(20, 72 - quality * 3)), "-loop", "0"],
        ".jpg": ["-frames:v", "1", "-q:v", "3", "-update", "1"],
    }
    if ext == ".webp":
        filters += ",scale=960:-2,fps=12"
    inputs = ["-i", str(source)]
    audio_args = ["-an"]
    if audio is not None and ext in {".mp4", ".webm"}:
        codec = "aac" if ext == ".mp4" else "libopus"
        bitrate = "96k" if ext == ".mp4" else "64k"
        inputs = ["-i", str(source), "-i", str(audio)]
        audio_args = ["-filter:a", atempo_chain(speed), "-c:a", codec, "-b:a", bitrate, "-shortest"]
    return [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        *audio_args,
        "-vf",
        filters,
        "-t",
        "30",
        *options[ext],
        str(target),
    ]


def write_manifest(out: Path, name: str, lang: str, entry: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text()) if path.exists() else {}
    manifest.setdefault(name, {})[lang] = entry
    pending = out / ".manifest.json.tmp"
    pending.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    pending.replace(path)


def run(args, **kwargs):
    return subprocess.run(args, check=True, timeout=kwargs.pop("timeout", 300), **kwargs)


def duration(path: Path) -> float:
    result = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def webp_encoder() -> bool:
    result = run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    if re.search(r"\blibwebp_anim\b", result.stdout):
        return True
    try:
        from PIL import features
    except ImportError as exc:
        raise Skip("FFmpeg lacks libwebp_anim; install Pillow with WebP support") from exc
    if not features.check("webp"):
        raise Skip("neither FFmpeg nor Pillow has animated WebP support")
    return False


def pillow_webp(source: Path, target: Path, frames: Path, speed: float, quality: int) -> None:
    from PIL import Image

    if not frames.exists():
        frames.mkdir()
        run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(source),
                "-vf",
                f"setpts=PTS/{speed:.8g},scale=800:450,fps=8",
                "-t",
                "30",
                str(frames / "%04d.png"),
            ]
        )
    first, *rest = sorted(frames.glob("*.png"))

    def next_frames():
        for frame in rest:
            with Image.open(frame) as image:
                yield image.copy()

    with Image.open(first) as image:
        image.save(
            target,
            save_all=True,
            append_images=next_frames(),
            duration=125,
            loop=0,
            quality=max(20, 72 - quality * 3),
            method=4,
        )


def shorten_freezes(source: Path, scratch: Path) -> Path:
    """Keep the start and the end of each long, visually static pause.

    The head shows what the pause is waiting on. The tail shows how it resolved,
    which a small text change (an approved edit, a cited answer) often does not
    split into its own freeze.
    """
    probe = run(
        ["ffmpeg", "-nostdin", "-i", str(source), "-vf", "freezedetect=n=-40dB:d=3", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    spans = re.findall(r"freeze_(start|end): ([\d.]+)", probe.stderr)
    end_of_clip = duration(source)
    keep = []
    cursor = 0.0
    start = None
    for event, value in [*spans, ("end", str(end_of_clip))]:
        if event == "start":
            start = float(value)
        elif start is not None:
            end = float(value)
            head_end = min(end, start + 1.25)
            keep.append((cursor, head_end))
            tail_start = max(head_end, end - 1.25)
            if tail_start > head_end:
                keep.append((tail_start, end))
            cursor = end
            start = None
    if not keep:
        return source
    if cursor < end_of_clip:
        keep.append((cursor, end_of_clip))
    # Tiny transition segments can contain no decoded frames; omit them.
    keep = [(a, b) for a, b in keep if b - a >= 0.08]
    parts = [f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]" for i, (a, b) in enumerate(keep)]
    graph = ";".join(parts + ["".join(f"[v{i}]" for i in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=0[out]"])
    trimmed = scratch / "trimmed.mp4"
    run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-filter_complex",
            graph,
            "-map",
            "[out]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            str(trimmed),
        ]
    )
    return trimmed


def codec_available(name: str) -> bool:
    result = run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    return re.search(rf"\b{re.escape(name)}\b", result.stdout) is not None


def encode(source: Path, scratch: Path, name: str, lang: str, out: Path, audio: Path | None = None) -> dict:
    native_webp = webp_encoder()
    source = shorten_freezes(source, scratch)
    speed = max(1, duration(source) / 29.5)
    reply = audio if audio is not None and audio.is_file() and audio.stat().st_size > 44 else None
    voiced = {".mp4": False, ".webm": False}
    if reply is not None:
        voiced[".mp4"] = codec_available("aac")
        voiced[".webm"] = codec_available("libopus")
        missing = [ext for ext, ready in voiced.items() if not ready]
        if missing:
            print(f"  reply audio skipped for {', '.join(missing)}: encoder missing", flush=True)
    rendered = {}
    for kind, suffix in OUTPUTS.items():
        target = scratch / f"{name}{suffix}"
        encoder_source = source
        if kind == "poster":
            # Pick a resolved view near the end, rather than the initial blank page.
            encoder_source = scratch / "poster-frame.png"
            run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-ss",
                    str(duration(source) * 0.85),
                    "-i",
                    str(source),
                    "-frames:v",
                    "1",
                    "-update",
                    "1",
                    str(encoder_source),
                ]
            )
        for quality in (0, 6, 12, 18):
            if kind == "webp" and not native_webp:
                pillow_webp(encoder_source, target, scratch / "webp-frames", speed, quality)
            else:
                clip_audio = reply if voiced.get(target.suffix) else None
                run(ffmpeg_args(encoder_source, target, speed, quality, clip_audio))
            if target.stat().st_size <= LIMITS.get(kind, float("inf")):
                break
        else:
            raise RuntimeError(f"{target.name} exceeds its size budget")
        rendered[kind] = target
    seconds = duration(rendered["mp4"])
    if not 0 < seconds <= 30 or not 0 < duration(rendered["webm"]) <= 30:
        raise RuntimeError("Encoded video is outside the duration budget")
    (out / lang).mkdir(parents=True, exist_ok=True)
    files = {}
    for kind, target in rendered.items():
        relative = Path(lang) / target.name
        shutil.copyfile(target, out / relative)
        files[kind] = relative.as_posix()
        print(f"  {relative}: {target.stat().st_size:,} bytes", flush=True)
    print(f"  duration: {seconds:.3f}s", flush=True)
    return {
        "files": files,
        "duration": seconds,
        "recorded_date": date.today().isoformat(),
        "version": re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M)[1],
    }


def scratch_dir() -> Path:
    base = Path(os.environ.get("TMPDIR", "/tmp"))
    return Path(
        run(["mktemp", "-d", str(base / "trinaxai-record.XXXXXXXX")], capture_output=True, text=True).stdout.strip()
    ).resolve()


def local_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def installation(scratch: Path, terminal: bool, lang: str) -> tuple[Path, Path, dict[str, str]]:
    home = scratch / "home"
    root = scratch / "app-source"
    # Under HOME, so the terminal interface shows it as ~/Lighthouse instead of a temporary path.
    demo = home / "Lighthouse"
    node_modules = ROOT / "chat-pwa" / "node_modules"
    for folder in (home, root, demo, scratch / "storage", scratch / "bin", scratch / "tmp"):
        folder.mkdir()
    ignored = shutil.ignore_patterns(
        "__pycache__",
        ".env*",
        "*.pyc",
        "node_modules",
        "dist",
        "server-dist",
        "coverage",
        ".e2e-*",
        ".vite*",
    )
    for name in ("app", "trinaxai", "trinaxai_agent", "trinaxai_cli", "chat-pwa"):
        shutil.copytree(ROOT / name, root / name, ignore=ignored)
    for source in ROOT.glob("*.py"):
        shutil.copyfile(source, root / source.name)
    shutil.copyfile(ROOT / "pyproject.toml", root / "pyproject.toml")
    if not terminal:
        if not (node_modules / "playwright").is_dir():
            raise Skip("Playwright is not installed in chat-pwa/node_modules")
        # Vite embeds the actual product help pages in the PWA bundle.
        (root / "docs").mkdir()
        for doc in (*ROOT.glob("README*.md"), *ROOT.glob("TESTING*.md"), *(ROOT / "docs").glob("*.md")):
            shutil.copyfile(doc, root / doc.relative_to(ROOT))
        dependencies = root / "chat-pwa" / "node_modules"
        dependencies.mkdir()
        for package in node_modules.iterdir():
            if not package.name.startswith(".") or package.name == ".bin":
                (dependencies / package.name).symlink_to(package)
    (demo / "field-guide.md").write_text(
        "# Project Lighthouse / Proyecto Faro\n\n"
        "The Project Lighthouse field kits are stored in the Blue Harbor warehouse, shelf B-12.\n"
        "Los kits de campo del Proyecto Faro se guardan en el almacén Puerto Azul, estante B-12.\n"
    )
    (demo / "checklist.txt").write_text("Field kits: pending inspection.\n")
    rag, pwa = local_port(), local_port()
    while pwa == rag:
        pwa = local_port()
    api, frontend = f"http://127.0.0.1:{rag}", f"http://127.0.0.1:{pwa}"
    cfg = scratch / "cli.toml"
    cfg.write_text(f'[api]\nbase_url = "{api}"\n[defaults]\nmodel = "{MODEL}"\nthinking = false\n')
    allowed = ("PATH", "LANG", "LC_ALL", "TERM", "COLORTERM")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(
        HOME=str(home),
        TMPDIR=str(scratch / "tmp"),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_CACHE_HOME=str(home / ".cache"),
        XDG_DATA_HOME=str(home / ".local/share"),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=str(root),
        PYTHONUTF8="1",
        HF_HUB_OFFLINE="1",
        PATH=f"{scratch / 'bin'}:{env.get('PATH', os.defpath)}",
        TRINAXAI_HOME=str(root),
        TRINAXAI_PERSIST_DIR=str(scratch / "storage"),
        TRINAXAI_INDEX_DIR=str(demo),
        TRINAXAI_AGENT_WORKSPACE_ROOTS=str(demo),
        TRINAXAI_INFERENCE_LOCK_FILE=str(scratch / "inference.lock"),
        TRINAXAI_CONFIG=str(cfg),
        TRINAXAI_PYTHON=sys.executable,
        TRINAXAI_PROXY_SECRET=secrets.token_hex(32),
        TRINAXAI_CORS_ORIGINS=frontend,
        TRINAXAI_RAG_TARGET=api,
        OLLAMA_BASE_URL=OLLAMA,
        TRINAXAI_OLLAMA_TARGET=OLLAMA,
        TRINAXAI_EMBED=EMBED,
        TRINAXAI_EMBED_DIMS="1024",
        TRINAXAI_LLM=MODEL,
        TRINAXAI_LLM_HEAVY=MODEL,
        TRINAXAI_MODEL_GENERAL=MODEL,
        TRINAXAI_MODEL_CODE=MODEL,
        TRINAXAI_MODEL_DEEP=MODEL,
        TRINAXAI_MODEL_FAST=MODEL,
        TRINAXAI_PWA_HOST="127.0.0.1",
        TRINAXAI_PWA_PORT=str(pwa),
        TRINAXAI_PORT=str(rag),
        TRINAXAI_AGENT_NETWORK="off",
        TRINAXAI_WEB_SEARCH_PROVIDER="off",
        TRINAXAI_PWA_DIST=str(scratch / "pwa-dist"),
        RECORD_URL=frontend,
        RECORD_API=api,
        RECORD_WORKSPACE=str(demo),
        RECORD_LANG=lang,
        RECORD_MODEL=MODEL,
        PLAYWRIGHT_BROWSERS_PATH=os.environ.get(
            "PLAYWRIGHT_BROWSERS_PATH",
            str(Path.home() / ("Library/Caches/ms-playwright" if sys.platform == "darwin" else ".cache/ms-playwright")),
        ),
    )
    shim = scratch / "bin" / "trinaxai"
    shim.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m trinaxai_cli "$@"\n')
    shim.chmod(0o755)
    return root, demo, env


@contextmanager
def service(args: list[str], cwd: Path, env: dict[str, str], url: str, log: Path):
    with log.open("w") as stream:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    with HTTP.open(url, timeout=1):
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError(f"Service did not start: {log}")
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def require_models(*models: str) -> None:
    try:
        with HTTP.open(f"{OLLAMA}/api/tags", timeout=4) as response:
            available = {item["name"] for item in json.load(response)["models"]}
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Cannot reach local Ollama at {OLLAMA}: {exc}") from exc
    if missing := set(models) - available:
        raise Skip(f"local Ollama is missing: {', '.join(sorted(missing))}")


def warm_ollama() -> None:
    """Load the chat model before a clip. A failure only leaves the first turn cold."""
    payload = json.dumps(
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": "ping"}],
            "stream": False,
            "think": False,
            "keep_alive": "30m",
            "options": {"num_ctx": 8192, "temperature": 0, "num_predict": 1},
        }
    ).encode()
    request = Request(
        f"{OLLAMA}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with HTTP.open(request, timeout=180) as response:
            response.read()
    except (URLError, TimeoutError, OSError):
        return


def duckduckgo_available() -> bool:
    """Probe the default search host twice. Uses the system proxy, not the loopback opener."""
    request = Request(
        "https://html.duckduckgo.com/html/?q=official+Python+documentation",
        headers={
            "Accept": "text/html",
            "User-Agent": "Mozilla/5.0 (compatible; TrinaxAI/1.0; local web search)",
        },
    )
    for attempt in (1, 2):
        try:
            with urlopen(request, timeout=20) as response:
                body = response.read(200_000).decode("utf-8", "replace").lower()
                status = getattr(response, "status", 200)
        except (URLError, TimeoutError, OSError):
            status, body = 0, ""
        if status == 200 and "anomaly.js" not in body and "bots use duckduckgo" not in body:
            return True
        if attempt == 1:
            time.sleep(2)
    return False


def configure_agent_web(env: dict[str, str], lang: str, prompt: str) -> str:
    forced_fetch = os.environ.get("RECORD_WEB") == "0"
    blocked = not forced_fetch and not duckduckgo_available()
    mode = "fetch" if forced_fetch or blocked else "search"
    if forced_fetch:
        print("agent-web: RECORD_WEB=0, recording web_fetch of https://example.com", flush=True)
    elif blocked:
        print("agent-web: DuckDuckGo blocked after 2 probes; recording web_fetch of https://example.com", flush=True)
    else:
        print("agent-web: DuckDuckGo probe succeeded; recording web_search", flush=True)
    env.update(
        TRINAXAI_AGENT_NETWORK="ask",
        TRINAXAI_WEB_SEARCH_PROVIDER="duckduckgo",
        RECORD_WEB_MODE=mode,
        RECORD_FETCH_PROMPT=FETCH_PROMPTS[lang],
        RECORD_PYTHON_FETCH=PYTHON_FETCH_PROMPTS[lang],
    )
    return FETCH_PROMPTS[lang] if mode == "fetch" else prompt


def prepare_voice(scratch: Path, env: dict[str, str], lang: str, prompt: str) -> None:
    global _VOICE_SNAPSHOT
    if not shutil.which("say"):
        raise Skip("macOS say is required for the fake microphone")
    override = os.environ.get("RECORD_STT_MODEL", "").strip()
    if override:
        source = Path(override)
        if not source.is_dir():
            raise Skip("RECORD_STT_MODEL is not a directory")
        model_copy = scratch / "stt-model"
        shutil.copytree(source.resolve(), model_copy)
        env.update(TRINAXAI_VOICE_STT_BACKEND="faster-whisper", TRINAXAI_VOICE_STT_MODEL=str(model_copy))
    elif _VOICE_SNAPSHOT is not None and _VOICE_SNAPSHOT.is_dir():
        print(f"voice: reusing mlx snapshot {_VOICE_SNAPSHOT}", flush=True)
        env.update(TRINAXAI_VOICE_STT_BACKEND="auto", TRINAXAI_VOICE_MLX_MODEL=str(_VOICE_SNAPSHOT))
    else:
        import importlib

        try:
            importlib.import_module("mlx_whisper")
            from huggingface_hub import snapshot_download
        except ImportError as exc:
            raise Skip("mlx-whisper is not installed and RECORD_STT_MODEL is unset") from exc
        cache = scratch / "whisper-download"
        cache.mkdir()
        print(
            "voice: the isolated install cannot see a user Hugging Face cache; "
            "downloading mlx-community/whisper-small-mlx into scratch",
            flush=True,
        )
        saved_offline = env.pop("HF_HUB_OFFLINE", None)
        try:
            snapshot = Path(snapshot_download(repo_id="mlx-community/whisper-small-mlx", cache_dir=str(cache)))
        except Exception as exc:
            raise Skip(f"could not download mlx-community/whisper-small-mlx: {exc}") from exc
        finally:
            if saved_offline is not None:
                env["HF_HUB_OFFLINE"] = saved_offline
        if not snapshot.is_dir():
            raise Skip(f"mlx snapshot is not a directory: {snapshot}")
        _VOICE_SNAPSHOT = snapshot
        print(f"voice: mlx snapshot {snapshot}", flush=True)
        env.update(TRINAXAI_VOICE_STT_BACKEND="auto", TRINAXAI_VOICE_MLX_MODEL=str(snapshot))
    speech, mic = scratch / "speech.wav", scratch / "mic.wav"
    # Leading and trailing silence lets the voice-activity detector segment the looping sample.
    run(
        [
            "say",
            "-o",
            str(speech),
            "--data-format=LEI16@16000",
            "-v",
            "Monica" if lang == "es" else "Samantha",
            prompt,
        ],
        env=env,
    )
    run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(speech),
            "-af",
            "adelay=1000,apad=pad_dur=4",
            "-ac",
            "1",
            str(mic),
        ],
        env=env,
    )
    env["RECORD_MIC"] = str(mic)


def warm_stt(api: str, wav: Path, lang: str) -> None:
    boundary = "----trinaxairecord"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="lang"\r\n\r\n{lang}\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="mic.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    ).encode()
    request = Request(
        f"{api}/v1/voice/stt",
        data=head + wav.read_bytes() + f"\r\n--{boundary}--\r\n".encode(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    print("voice: warming speech recognition", flush=True)
    try:
        with HTTP.open(request, timeout=300) as response:
            payload = json.load(response)
    except URLError as exc:
        detail = b""
        read = getattr(exc, "read", None)
        if callable(read):
            detail = read()
        raise RuntimeError(f"STT warmup failed: {exc} {detail[:300]!r}") from exc
    text = str(payload.get("text") or "").strip()
    print(f"voice: warmup transcript: {text}", flush=True)
    if not text:
        raise RuntimeError("STT warmup returned an empty transcript")


def assistant_saved(env: dict[str, str]) -> bool:
    session = Path(env["XDG_DATA_HOME"]) / "trinaxai/sessions/recording.jsonl"
    if not session.is_file():
        return False
    for line in session.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("role") == "assistant" and row.get("content"):
            return True
    return False


def record_terminal(name: str, lang: str, scratch: Path, demo: Path, env: dict[str, str]) -> Path:
    raw = scratch / "terminal.mp4"
    tape = scratch / f"{name}.tape"
    tape.write_text(build_tape(name, lang, raw))
    timeout = {"tui": 600, "cli-research": 600, "cli-agent": 600}.get(name, 180)
    attempts = 2 if name == "tui" else 1
    for attempt in range(attempts):
        run(["vhs", str(tape)], cwd=demo, env=env, timeout=timeout)
        if name == "cli-agent" and "pending inspection" in (demo / "checklist.txt").read_text():
            raise RuntimeError("Agent did not edit the demo checklist")
        if name not in {"tui", "cli-research"} or assistant_saved(env):
            return raw
        if attempt + 1 == attempts:
            raise RuntimeError("The terminal scenario did not persist an assistant reply")
        print("  tui produced no assistant reply; retrying once", flush=True)
    raise RuntimeError("The terminal scenario did not persist an assistant reply")


def capture(name: str, lang: str, scratch: Path) -> Path:
    scenario = CLIPS[name]
    required = ["ffmpeg", "ffprobe", *(["vhs"] if scenario.terminal else ["node", "npm"])]
    if missing := [cmd for cmd in required if shutil.which(cmd) is None]:
        raise Skip(f"missing executable(s): {', '.join(missing)}")
    webp_encoder()
    if name not in {"pair", "cli-doctor", "index"}:
        require_models(MODEL, *([EMBED] if name == "chat-rag" else []))
    if name == "index":
        require_models(EMBED)
    root, demo, env = installation(scratch, scenario.terminal, lang)
    prompt = scenario.prompts[lang]
    env.update(RECORD_CLIP=name, RECORD_PROMPT=prompt, RECORD_SCRATCH=str(scratch))
    if name == "agent-web":
        env["RECORD_PROMPT"] = configure_agent_web(env, lang, prompt)
    if name == "voice-call":
        prepare_voice(scratch, env, lang, prompt)
    if name == "tui":
        # A sibling named with the literal "@" token. Tab still prefers field-guide.md.
        # If the model reads the token as a path, the read succeeds and does not emit
        # the degraded marker that Textual treats as markup.
        (demo / "@field-guide.md").write_text((demo / "field-guide.md").read_text())
    with ExitStack() as stack:
        api = env["RECORD_API"]
        stack.enter_context(
            service(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    api.rsplit(":", 1)[1],
                ],
                root,
                env,
                f"{api}/health",
                scratch / "backend.log",
            )
        )
        if name not in {"pair", "cli-doctor", "index"}:
            warm_ollama()
        if name == "voice-call":
            warm_stt(api, Path(env["RECORD_MIC"]), lang)
        if name == "cli-research":
            run(
                [sys.executable, "-m", "trinaxai_cli", "--lang", lang, "index", str(demo)],
                cwd=demo,
                env=env,
                timeout=600,
            )
        if scenario.terminal:
            return record_terminal(name, lang, scratch, demo, env)
        pwa = root / "chat-pwa"
        with (scratch / "pwa-build.log").open("w") as log:
            run(
                ["node", "node_modules/vite/bin/vite.js", "build", "--outDir", env["TRINAXAI_PWA_DIST"]],
                cwd=pwa,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            run(["npm", "run", "build:server"], cwd=pwa, env=env, stdout=log, stderr=subprocess.STDOUT)
        stack.enter_context(service(["node", "server.mjs"], pwa, env, env["RECORD_URL"], scratch / "gateway.log"))
        runner = scratch / "browser.cjs"
        shutil.copyfile(HERE / "browser.cjs", runner)
        env["RECORD_PLAYWRIGHT"] = str(pwa / "node_modules" / "playwright")
        raw = scratch / "browser.webm"
        browser_timeout = {"agent-web": 900, "voice-call": 600}.get(name, 300)
        result = subprocess.run(["node", str(runner)], cwd=pwa, env=env, timeout=browser_timeout)
        if result.returncode == 77:
            raise Skip("scenario prerequisite unavailable (see browser diagnostic)")
        result.check_returncode()
        note = scratch / "web-result.txt"
        if note.is_file():
            print(note.read_text().strip(), flush=True)
        return raw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--clip", choices=CLIPS, help="Record one named scenario.")
    group.add_argument("--all", action="store_true", help="Attempt every scenario, even if one fails.")
    parser.add_argument("--lang", choices=("en", "es"), default="en")
    parser.add_argument("--out", type=Path, default=ROOT / "docs/assets/media")
    args = parser.parse_args(argv)
    failures, skipped = [], []
    for name in CLIPS if args.all else (args.clip,):
        scratch = None
        try:
            scratch = scratch_dir()
            print(f"{name} ({args.lang}) — scratch: {scratch}", flush=True)
            raw = capture(name, args.lang, scratch)
            reply = scratch / "reply.wav"
            write_manifest(
                args.out,
                name,
                args.lang,
                encode(raw, scratch, name, args.lang, args.out, reply if reply.is_file() else None),
            )
        except Skip as exc:
            print(f"SKIP {name}: {exc}", flush=True)
            skipped.append(name)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"FAIL {name}: {exc}", file=sys.stderr, flush=True)
            failures.append(name)
    return 1 if failures else 77 if skipped and not args.all else 0


if __name__ == "__main__":
    sys.exit(main())
