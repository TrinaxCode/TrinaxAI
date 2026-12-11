from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_config_8gb_profile_uses_light_defaults(tmp_path: Path) -> None:
    (tmp_path / "dotenv.py").write_text(
        "def load_dotenv(*args, **kwargs):\n    return False\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)]),
        "TRINAXAI_PROFILE": "8gb",
    }
    env.pop("TRINAXAI_MODEL_GENERAL", None)
    env.pop("TRINAXAI_MODEL_CODE", None)
    env.pop("TRINAXAI_MODEL_DEEP", None)
    env.pop("TRINAXAI_MODEL_FAST", None)
    env.pop("TRINAXAI_EMBED_PRESET", None)
    env.pop("TRINAXAI_EMBED", None)
    env.pop("TRINAXAI_EMBED_BATCH", None)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json, config; "
                "print(json.dumps({"
                "'general': config.MODEL_GENERAL, "
                "'code': config.MODEL_CODE, "
                "'deep': config.MODEL_DEEP, "
                "'fast': config.MODEL_FAST, "
                "'embed_preset': config.EMBED_PRESET, "
                "'embed': config.EMBED_MODEL, "
                "'batch': config.EMBED_BATCH_SIZE"
                "}))"
            ),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout)

    assert data["general"] == "qwen3.5:2b"
    assert data["code"] == "qwen3.5:2b"
    assert data["deep"] == "qwen3.5:2b"
    assert data["fast"] == "qwen3.5:2b"
    assert data["embed_preset"] == "balanced"
    assert data["embed"] == "qwen3-embedding:0.6b"
    assert data["batch"] == 1


def test_all_profile_model_roles_match_the_release_matrix(tmp_path: Path) -> None:
    (tmp_path / "dotenv.py").write_text("def load_dotenv(*args, **kwargs):\n    return False\n", encoding="utf-8")
    expected = {
        "8gb": ["qwen3.5:2b", "qwen3.5:2b", "qwen3.5:2b", "qwen3.5:2b", "qwen3-embedding:0.6b", 1024],
        "16gb": ["gemma4:e4b", "gemma4:e4b", "gemma4:e4b", "qwen3.5:2b", "qwen3-embedding:4b", 2560],
        "32gb": ["gemma4:26b", "qwen3.8:27b", "gemma4:26b", "gemma4:e4b", "qwen3-embedding:8b", 4096],
        "64gb": ["qwen4:35b-a3b", "flint-1.1:40b-a2b", "qwen4:35b-a3b", "gemma4:e4b", "qwen3-embedding:8b", 4096],
        "128gb": [
            "qwen3.5:122b-a10b",
            "flint-1.1:40b-a2b",
            "qwen3.5:122b-a10b",
            "gemma4:26b",
            "qwen3-embedding:8b",
            4096,
        ],
    }
    for profile, models in expected.items():
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)]), "TRINAXAI_PROFILE": profile}
        for name in (
            "TRINAXAI_MODEL_GENERAL",
            "TRINAXAI_MODEL_CODE",
            "TRINAXAI_MODEL_DEEP",
            "TRINAXAI_MODEL_FAST",
            "TRINAXAI_EMBED_PRESET",
            "TRINAXAI_EMBED",
            "TRINAXAI_EMBED_DIMS",
        ):
            env.pop(name, None)
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json, config; print(json.dumps([config.MODEL_GENERAL, config.MODEL_CODE, config.MODEL_DEEP, config.MODEL_FAST, config.EMBED_MODEL, config.EMBED_DIMS]))",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(result.stdout) == models


def test_legacy_environment_profile_is_migrated_to_a_canonical_profile(tmp_path: Path) -> None:
    (tmp_path / "dotenv.py").write_text(
        "def load_dotenv(*args, **kwargs):\n    return False\n",
        encoding="utf-8",
    )
    legacy = bytes((109, 97, 120)).decode("ascii")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)]), "TRINAXAI_PROFILE": legacy}
    for name in (
        "TRINAXAI_MODEL_GENERAL",
        "TRINAXAI_MODEL_CODE",
        "TRINAXAI_MODEL_DEEP",
        "TRINAXAI_MODEL_FAST",
        "TRINAXAI_EMBED_PRESET",
        "TRINAXAI_EMBED",
        "TRINAXAI_EMBED_DIMS",
    ):
        env.pop(name, None)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json, config; print(json.dumps([config.TRINAXAI_PROFILE, config.PROFILE_MIGRATED, config.MODEL_GENERAL]))",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == ["32gb", True, "gemma4:26b"]


def test_legacy_small_environment_profile_is_migrated_to_8gb(tmp_path: Path) -> None:
    (tmp_path / "dotenv.py").write_text(
        "def load_dotenv(*args, **kwargs):\n    return False\n",
        encoding="utf-8",
    )
    legacy = bytes((108, 111, 119)).decode("ascii")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)]), "TRINAXAI_PROFILE": legacy}
    for name in (
        "TRINAXAI_MODEL_GENERAL",
        "TRINAXAI_MODEL_CODE",
        "TRINAXAI_MODEL_DEEP",
        "TRINAXAI_MODEL_FAST",
        "TRINAXAI_EMBED_PRESET",
        "TRINAXAI_EMBED",
        "TRINAXAI_EMBED_DIMS",
    ):
        env.pop(name, None)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json, config; print(json.dumps([config.TRINAXAI_PROFILE, config.PROFILE_MIGRATED, config.MODEL_GENERAL]))",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == ["8gb", True, "qwen3.5:2b"]


def test_detected_profile_drives_recommendations_and_explicit_override_caps_them(tmp_path: Path) -> None:
    hardware = {
        "cpu": {"model": "Test CPU", "cores": 8},
        "ram": {"total_bytes": 8 * 10**9},
        "gpu": {"vendor": "nvidia", "name": "Test GPU", "vram_bytes": 12 * 1024**3, "unified_memory": False},
        "gpus": [{"vendor": "nvidia", "name": "Test GPU", "vram_bytes": 12 * 1024**3, "unified_memory": False}],
    }
    (tmp_path / "dotenv.py").write_text("def load_dotenv(*args, **kwargs):\n    return False\n", encoding="utf-8")
    (tmp_path / "sitecustomize.py").write_text(
        f"import trinaxai_core\ntrinaxai_core.detect_hardware = lambda: {hardware!r}\n",
        encoding="utf-8",
    )
    base_env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)]),
        "TRINAXAI_PERSIST_DIR": str(tmp_path / "storage"),
    }
    for name in ("TRINAXAI_MODEL_GENERAL", "TRINAXAI_MODEL_CODE", "TRINAXAI_MODEL_DEEP", "TRINAXAI_MODEL_FAST"):
        base_env.pop(name, None)
    command = [
        sys.executable,
        "-c",
        "import json, config; print(json.dumps([config.DETECTED_PROFILE, config.TRINAXAI_PROFILE, config.MODEL_RECOMMENDATIONS['general']]))",
    ]

    detected_env = {**base_env}
    detected_env.pop("TRINAXAI_PROFILE", None)
    detected = subprocess.run(command, cwd=ROOT, env=detected_env, capture_output=True, text=True, check=True)
    overridden = subprocess.run(
        command,
        cwd=ROOT,
        env={**base_env, "TRINAXAI_PROFILE": "8gb"},
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(detected.stdout) == ["32gb", "32gb", "gemma4:26b"]
    assert json.loads(overridden.stdout) == ["32gb", "8gb", "qwen3.5:2b"]


def test_default_thread_count_never_exceeds_the_cpus_available(monkeypatch) -> None:
    import os

    from trinaxai import config

    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0, 1, 2, 3}, raising=False)
    assert config._default_num_thread() == 4  # 8 threads on 4 cores measured 5x slower
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(32)), raising=False)
    assert config._default_num_thread() == 8  # still capped
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(), raising=False)
    assert config._default_num_thread() == 1

    def unsupported(_pid):
        raise AttributeError

    monkeypatch.setattr(os, "sched_getaffinity", unsupported, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    assert config._default_num_thread() == 2
    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert config._default_num_thread() == 8
