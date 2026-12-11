"""Pure recording tests: no services, browser, or encoder required."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "record"))

from record import CLIPS, build_tape, ffmpeg_args, write_manifest  # noqa: E402


def test_clip_registry():
    assert set(CLIPS) == {
        "chat-rag",
        "index",
        "agent-approval",
        "agent-web",
        "pair",
        "voice-call",
        "tui",
        "cli-research",
        "cli-agent",
        "cli-doctor",
    }
    assert all(set(clip.prompts) == {"en", "es"} for clip in CLIPS.values())
    assert {name for name, clip in CLIPS.items() if clip.terminal} == {
        "tui",
        "cli-research",
        "cli-agent",
        "cli-doctor",
    }


def test_ffmpeg_arguments(tmp_path):
    source = tmp_path / "raw.webm"
    mp4 = ffmpeg_args(source, tmp_path / "demo.mp4", 1.5)
    assert mp4[mp4.index("-t") + 1] == "30"
    assert "faststart" in mp4 and "libx264" in mp4 and "yuv420p" in mp4
    assert "setpts=PTS/1.5" in mp4[mp4.index("-vf") + 1]
    assert "libvpx-vp9" in ffmpeg_args(source, tmp_path / "demo.webm", 1)
    assert "libwebp_anim" in ffmpeg_args(source, tmp_path / "demo.webp", 1)
    assert "-frames:v" in ffmpeg_args(source, tmp_path / "demo.jpg", 1)


def test_manifest_merges_languages_and_clips(tmp_path):
    first = {"duration": 9.75, "files": {"mp4": "en/pair.mp4"}}
    second = {"duration": 8, "files": {"mp4": "es/pair.mp4"}}
    write_manifest(tmp_path, "pair", "en", first)
    write_manifest(tmp_path, "pair", "es", second)
    write_manifest(tmp_path, "index", "en", first)
    assert json.loads((tmp_path / "manifest.json").read_text()) == {
        "pair": {"en": first, "es": second},
        "index": {"en": first},
    }


def test_tape_generation(tmp_path):
    tape = build_tape("tui", "es", tmp_path / "raw.mp4")
    assert "Set Width 1280" in tape and "Set Height 720" in tape
    assert "Shift+Tab" in tape and 'Type "/"' in tape and 'Type "@"' in tape
    assert "Proyecto Faro" in tape
    assert "trinaxai --lang es chat" in tape
    assert "trinaxai --lang en doctor" in build_tape("cli-doctor", "en", tmp_path / "raw.mp4")
