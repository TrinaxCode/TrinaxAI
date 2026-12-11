"""Slash-command palette and fuzzy @file completion helpers for the TUI."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from trinaxai_cli.commands import agent_repl, chat_slash
from trinaxai_cli.i18n import normalize_lang, translate

_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
    }
)


@dataclass(frozen=True)
class SlashEntry:
    """One slash command derived from the existing CLI command registries."""

    name: str
    summary: str
    aliases: tuple[str, ...] = ()


def get_slash_entries(kind: str, language: str = "en") -> list[SlashEntry]:
    """Build slash-palette items directly from existing slash definitions."""
    lang = normalize_lang(language)
    if kind == "agent":
        return [
            SlashEntry(
                name=names[0],
                summary=summary_es if lang == "es" else summary_en,
                aliases=names,
            )
            for names, summary_en, summary_es, _fn in agent_repl.COMMANDS
        ]
    return [
        SlashEntry(
            name=command.canonical_name,
            summary=translate(command.summary, lang),
            aliases=command.names,
        )
        for command in chat_slash.SLASH_COMMANDS
    ]


def filter_slash_entries(entries: list[SlashEntry], query: str) -> list[SlashEntry]:
    """Filter slash entries by prefix or substring across name and aliases."""
    needle = query.strip().casefold()
    if not needle or needle == "/":
        return list(entries)
    prefix_matches: list[SlashEntry] = []
    other_matches: list[SlashEntry] = []
    for entry in entries:
        names = (entry.name.casefold(), *(a.casefold() for a in entry.aliases))
        if any(name.startswith(needle) for name in names):
            prefix_matches.append(entry)
        elif needle.lstrip("/") in entry.name.casefold() or needle.lstrip("/") in entry.summary.casefold():
            other_matches.append(entry)
    return prefix_matches + other_matches


def _load_gitignore_patterns(workspace: Path) -> list[str]:
    gitignore = workspace / ".gitignore"
    if not gitignore.is_file():
        return []
    patterns: list[str] = []
    try:
        raw = gitignore.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("!"):
            continue
        patterns.append(stripped)
    return patterns


def _matches_gitignore(rel_posix: str, is_dir: bool, patterns: list[str]) -> bool:
    name = rel_posix.rsplit("/", 1)[-1]
    for pattern in patterns:
        dir_only = pattern.endswith("/")
        cleaned = pattern.rstrip("/")
        if dir_only and not is_dir:
            continue
        if "/" in cleaned:
            if fnmatch.fnmatch(rel_posix, cleaned.lstrip("/")):
                return True
        elif fnmatch.fnmatch(name, cleaned) or fnmatch.fnmatch(rel_posix, cleaned):
            return True
    return False


def _git_ls_files(workspace: Path, limit: int) -> list[str] | None:
    if not (workspace / ".git").exists():
        return None
    try:
        proc = subprocess.run(  # noqa: S603 - fixed read-only git ls-files
            ["git", "-C", str(workspace), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()][:limit]


def list_workspace_files(workspace: Path, limit: int = 400) -> list[str]:
    """List workspace-relative POSIX paths, respecting .gitignore when cheap."""
    root = workspace.expanduser().resolve()
    if not root.is_dir():
        return []
    git_files = _git_ls_files(root, limit)
    if git_files is not None:
        return sorted(git_files)

    patterns = _load_gitignore_patterns(root)
    results: list[str] = []
    for current, dirs, files in os.walk(root):
        rel_dir = Path(current).relative_to(root)
        kept_dirs: list[str] = []
        for directory in sorted(dirs):
            if directory in _IGNORED_DIRS:
                continue
            rel_posix = (rel_dir / directory).as_posix() if rel_dir != Path(".") else directory
            if _matches_gitignore(rel_posix, True, patterns):
                continue
            kept_dirs.append(directory)
        dirs[:] = kept_dirs
        for filename in sorted(files):
            rel_posix = (rel_dir / filename).as_posix() if rel_dir != Path(".") else filename
            if _matches_gitignore(rel_posix, False, patterns):
                continue
            results.append(rel_posix)
            if len(results) >= limit:
                return results
    return results


def _fuzzy_score(path: str, query: str) -> int | None:
    """Lower score is better; returns None when query is not a subsequence."""
    target = path.casefold()
    needle = query.casefold()
    if not needle:
        return len(path)
    basename = target.rsplit("/", 1)[-1]
    if basename.startswith(needle):
        return len(path)
    if needle in basename:
        return 100 + len(path)
    if needle in target:
        return 200 + len(path)
    pos = 0
    for ch in needle:
        found = target.find(ch, pos)
        if found == -1:
            return None
        pos = found + 1
    return 400 + pos + len(path)


def fuzzy_filter_files(files: list[str], query: str, limit: int = 12) -> list[str]:
    """Rank workspace files matching ``query`` fuzzily."""
    scored: list[tuple[int, str]] = []
    for path in files:
        score = _fuzzy_score(path, query)
        if score is not None:
            scored.append((score, path))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [path for _, path in scored[:limit]]


def extract_at_query(value: str, cursor_offset: int) -> tuple[int, int, str] | None:
    """Return ``(start, end, query)`` if cursor is inside an ``@path`` token."""
    pos = max(0, min(cursor_offset, len(value)))
    prefix = value[:pos]
    at_idx = prefix.rfind("@")
    if at_idx == -1:
        return None
    if at_idx > 0 and not prefix[at_idx - 1].isspace():
        return None
    token = prefix[at_idx + 1 :]
    if any(ch.isspace() for ch in token):
        return None
    return at_idx, pos, token
