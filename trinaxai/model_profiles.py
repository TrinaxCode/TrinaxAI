"""Dependency-free profile model selection for install and update scripts."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from trinaxai.core import (
    EMBEDDING_DEFAULTS,
    PROFILE_MODELS,
    detect_hardware,
    normalize_profile,
    select_profile,
)

_MODEL_KEYS = ("TRINAXAI_MODEL_GENERAL", "TRINAXAI_MODEL_CODE", "TRINAXAI_MODEL_FAST", "TRINAXAI_EMBED")
_LEGACY_MODELS = {
    "8gb": ("qwen3.5:2b", "qwen3.5:2b", "qwen3.5:2b", "qwen3-embedding:0.6b"),
    "16gb": ("qwen3.5:4b", "qwen3.5:4b", "qwen3.5:2b", "qwen3-embedding:0.6b"),
    "32gb": ("qwen3.5:9b", "qwen3.5:9b", "qwen3.5:4b", "qwen3-embedding:4b"),
    "64gb": ("qwen3.5:35b", "qwen3-coder:30b", "qwen3.5:4b", "qwen3-embedding:4b"),
}
_ASSIGNMENT = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*)=(.*?)\s*$")


def env_values(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    return {
        match[1]: match[2].strip().strip('"').strip("'")
        for line in path.read_text(encoding="utf-8").splitlines()
        if (match := _ASSIGNMENT.fullmatch(line))
    }


def migrate_installer_defaults(path: Path, profile: str, values: dict[str, str]) -> None:
    """Update old installer defaults without replacing a distinct custom value."""
    old = _LEGACY_MODELS.get(profile)
    if not old or not path.is_file():
        return
    if path.is_symlink():
        raise ValueError("Refusing to migrate a symbolic-link environment file")
    new = PROFILE_MODELS[profile]
    # System setup can run this helper with Python 3.9 (before zip(strict=...)).
    previous = {key: old[index] for index, key in enumerate(_MODEL_KEYS)}
    current = {key: new[index] for index, key in enumerate(_MODEL_KEYS)}
    previous.update(TRINAXAI_MODEL_DEEP=old[0], VITE_TRINAXAI_VISION_MODEL=old[0])
    current.update(TRINAXAI_MODEL_DEEP=new[0], VITE_TRINAXAI_VISION_MODEL=new[0])
    if values.get("TRINAXAI_EMBED") == old[3]:
        for keys, model in ((previous, old[3]), (current, new[3])):
            preset, dims = EMBEDDING_DEFAULTS[model]
            keys.update(TRINAXAI_EMBED_PRESET=preset, TRINAXAI_EMBED_DIMS=str(dims))
    replacements = {
        key: current[key] for key, value in previous.items() if values.get(key) == value and current[key] != value
    }
    if not replacements:
        return
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    payload = "".join(
        f"{match[1]}={replacements[match[1]]}\n"
        if (match := _ASSIGNMENT.fullmatch(line.rstrip("\r\n"))) and match[1] in replacements
        else line
        for line in lines
    )
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(payload)
    try:
        temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    values.update(replacements)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=tuple(PROFILE_MODELS))
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--migrate-defaults", action="store_true")
    args = parser.parse_args()
    values = env_values(args.env_file)
    profile = args.profile or normalize_profile(os.getenv("TRINAXAI_PROFILE") or values.get("TRINAXAI_PROFILE"))
    profile = profile or select_profile(detect_hardware())
    if args.migrate_defaults:
        migrate_installer_defaults(args.env_file, profile, values)
    defaults = PROFILE_MODELS[profile]
    selected = []
    for index, key in enumerate(_MODEL_KEYS):
        override = os.getenv(key) or values.get(key)
        if key == "TRINAXAI_EMBED" and not override:
            preset = os.getenv("TRINAXAI_EMBED_PRESET") or values.get("TRINAXAI_EMBED_PRESET")
            if preset == "max":
                preset = "quality"
            if preset:
                overrides = {label: model for model, (label, _dims) in EMBEDDING_DEFAULTS.items()}
                overrides.update(lite="nomic-embed-text", fast="all-minilm")
                override = overrides.get(preset)
        selected.append(override if override and not override.lower().endswith(":cloud") else defaults[index])
    deep = os.getenv("TRINAXAI_MODEL_DEEP") or values.get("TRINAXAI_MODEL_DEEP")
    if deep and not deep.lower().endswith(":cloud"):
        selected.append(deep)
    for model in dict.fromkeys(selected):
        print(model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
