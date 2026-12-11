#!/usr/bin/env python3
"""Generate a Continue configuration from the installed TrinaxAI profile."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trinaxai.core import PROFILE_MODELS, detect_hardware, normalize_profile, select_profile  # noqa: E402
from trinaxai.model_profiles import env_values  # noqa: E402

CONTEXT_LENGTHS = {"8gb": 8192, "16gb": 16384, "32gb": 32768, "64gb": 32768, "128gb": 32768}


def replace_line(text: str, pattern: str, replacement: str) -> str:
    result, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError(f"Continue template marker not found: {pattern}")
    return result


def profile_models(text: str, general: str, code: str, fast: str, context: int) -> str:
    """Replace the generated Ollama entries without changing the RAG template."""
    start = text.index("  # BEGIN PROFILE MODELS")
    end = text.index("  # END PROFILE MODELS", start)
    rows = [
        (
            "Local Chat" if general != code else "Local Chat / Code",
            general,
            "[chat]" if general != code else "[chat, edit, apply]",
            context,
            4096,
        )
    ]
    if general != code:
        rows.append(("Local Code", code, "[chat, edit, apply]", context, 4096))
    rows.append(("Local Fast", fast, "[chat, autocomplete]", 8192, 256))
    rows.append(("Local Vision", general, "[chat]", context, 4096))
    blocks = ["  # BEGIN PROFILE MODELS"]
    for name, model, roles, window, tokens in rows:
        blocks.append(
            f"  - name: {name}\n    provider: ollama\n    model: {model}\n"
            f"    apiBase: http://localhost:11434\n    contextLength: {window}\n    roles: {roles}\n"
            f"    defaultCompletionOptions: {{temperature: 0.1, maxTokens: {tokens}}}\n"
            "    requestOptions: {timeout: 120000}"
        )
    return text[:start] + "\n".join(blocks) + "\n" + text[end:]


def generate(root: Path, output: Path, profile: str | None) -> None:
    values = env_values(root / ".env")
    requested = profile or values.get("TRINAXAI_PROFILE")
    selected = normalize_profile(requested) if requested else select_profile(detect_hardware())
    if not selected:
        raise ValueError(f"Unsupported TrinaxAI profile: {requested}")

    general, code, fast, embedding = PROFILE_MODELS[selected]
    context = CONTEXT_LENGTHS[selected]

    def local_override(key: str, default: str) -> str:
        value = values.get(key) or default
        return default if value.endswith(":cloud") else value

    general = local_override("TRINAXAI_MODEL_GENERAL", general)
    code = local_override("TRINAXAI_MODEL_CODE", code)
    embedding = local_override("TRINAXAI_EMBED", embedding)
    fast = local_override("TRINAXAI_MODEL_FAST", fast)
    template = (root / "continue-config.yaml").read_text(encoding="utf-8")
    template = re.sub(r"^(?:# Generated automatically for TrinaxAI profile .*?\.\n)+", "", template)
    template = profile_models(template, general, code, fast, context)
    template = replace_line(template, r"^# ACTIVE PROFILE: .*?$", f"# ACTIVE PROFILE: {selected}")
    template = replace_line(template, r"^# Active chat/code: .*?$", f"# Active chat/code: {general} / {code}")
    template = replace_line(template, r"^# Active autocomplete: .*?$", f"# Active autocomplete: {fast} (Fast)")
    template = replace_line(template, r"^# Active embeddings: .*?$", f"# Active embeddings: {embedding}")
    template = replace_line(template, r"^tabAutocompleteModel: .*?$", "tabAutocompleteModel: Local Fast")
    template = replace_line(template, r"^    contextLength: \d+$", f"    contextLength: {context}")
    template = replace_line(
        template, r"(?<=embeddingsProvider:\n  provider: ollama\n)^  model: .*?$", f"  model: {embedding}"
    )
    template = replace_line(
        template, r"^rerank:\n  provider: llm\n  model: .*?$", f"rerank:\n  provider: llm\n  model: {general}"
    )
    # Keep the generated file self-describing without changing Continue's schema.
    template = f"# Generated automatically for TrinaxAI profile {selected}.\n{template}"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Continue config from TrinaxAI profile")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--profile")
    parser.add_argument("--install-user-config", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    output = (args.output or root / "continue-config.yaml").resolve()
    generate(root, output, args.profile)
    if args.install_user_config:
        user_config = Path(
            os.environ.get("CONTINUE_CONFIG_PATH", Path.home() / ".continue" / "config.yaml")
        ).expanduser()
        if user_config.resolve() != output:
            user_config.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(output, user_config)
        print(f"Continue config generated: {user_config}")
    else:
        print(f"Continue config generated: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
