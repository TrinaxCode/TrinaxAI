"""Sandboxed tools for the TrinaxAI agentic engine.

Every tool operates relative to a ``workspace_root`` and refuses to touch
anything outside it — the sandbox is enforced by :func:`_resolve_in_workspace`,
which resolves symlinks and rejects paths that escape the root (``..``, absolute
paths pointing elsewhere, symlinks out of the tree).

A tool is described by a :class:`Tool` dataclass:

* ``name`` / ``description`` / ``parameters`` build the JSON schema handed to
  Ollama's ``tools`` field so the model can call it natively.
* ``dangerous`` marks side-effecting tools (write / edit / shell). The engine
  asks for confirmation before running those; read-only tools run freely.
* ``handler`` receives ``(workspace_root, **kwargs)`` and returns a string that
  is fed back to the model as the tool result.

Handlers never raise for expected failures (missing file, bad path, command
error). They return a short, human-readable error string instead so the model
can recover on the next turn.
"""

from __future__ import annotations

import ast
import contextlib
import fnmatch
import functools
import importlib
import importlib.util
import inspect
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Generator, NamedTuple, Sequence

from trinaxai_agent import web as web_helpers
from trinaxai_agent.extract import extract_document_text, is_document
from trinaxai_agent.git_tool import (
    NETWORK,
    GitUsageError,
    classify_git,
    git_argv,
    git_env,
    git_input,
    hooks_enabled,
)

# Cap tool output so a huge file or noisy command cannot blow the model's
# context window. Handlers truncate and append a clear marker when they hit it.
MAX_OUTPUT_CHARS = 8_000
MAX_FILE_BYTES = 2_000_000
RUN_TIMEOUT_SECONDS = 120
_UNSANDBOXED_COMMAND_ENV = "TRINAXAI_AGENT_ALLOW_UNSANDBOXED_COMMANDS"
MAX_ROOT_ENTRIES = 200
MAX_LIST_ENTRIES = 200
MAX_GLOB_MATCHES = 200
MAX_GREP_MATCHES = 100
MAX_GREP_FILES = 2_000
MAX_RECURSIVE_DEPTH = 8
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}
_DEGRADED_TOOL_MARKER = "[tool_status=degraded;"

# Importing arbitrary modules merely to inspect them can itself have side
# effects. Keep automatic API evidence to common, side-effect-free stdlib
# modules. This list can grow deliberately as review coverage expands.
_SAFE_STDLIB_INTROSPECTION = {
    "collections",
    "csv",
    "dataclasses",
    "datetime",
    "functools",
    "itertools",
    "json",
    "math",
    "pathlib",
    "random",
    "re",
    "statistics",
    "string",
    "turtle",
    "typing",
}


class SandboxError(ValueError):
    """Raised when a tool argument points outside the workspace root."""


def _resolve_in_workspace(workspace_root: Path, rel: str) -> Path:
    """Resolve ``rel`` against the workspace and ensure it stays inside it.

    Accepts paths relative to the root or absolute paths that already live under
    it. Rejects everything else (``..`` escapes, symlinks out of the tree,
    absolute paths elsewhere) with :class:`SandboxError`.
    """
    root = workspace_root.resolve()
    raw = (rel or "").strip()
    if not raw:
        raise SandboxError("empty path")
    candidate = Path(raw)
    if not candidate.is_absolute():
        # Models and clients sometimes echo the workspace name even though the
        # tool contract already makes paths relative to it ("TrinaxAI/foo.py").
        # Treat that single redundant prefix as the root itself, not as a
        # child directory. This also handles Windows' case-insensitive names.
        parts = candidate.parts
        if parts and parts[0].casefold() == root.name.casefold():
            # Prefer a real child named like the workspace over the legacy
            # model-prefix convention.  Otherwise ``workspace/file`` could
            # never address ``<workspace>/workspace/file``.  If that child
            # does not exist, retain the convenient legacy interpretation.
            written = root / candidate
            if not written.exists() and not (root / parts[0]).is_dir():
                candidate = Path(*parts[1:]) or Path(".")
        candidate = root / candidate
    # ``resolve`` collapses ``..`` and follows symlinks so we compare real paths.
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise SandboxError(f"path '{rel}' is outside the workspace root ({root}); access denied")
    return resolved


def _rel(workspace_root: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(workspace_root.resolve())) or "."
    except ValueError:
        return str(path)


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more chars]"


def _external_failure_reason(detail: object) -> tuple[str, str]:
    """Classify common provider failures without exposing raw diagnostics."""
    text = str(detail).casefold()
    response = getattr(detail, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        match = re.search(r"\b(?:http|status)[\s:/-]*(\d{3})\b|\b(?:401|403|429|5\d{2})\b", text)
        status = int(match.group(1) or match.group(0)) if match else None
    if status == 429 or re.search(r"rate[- ]limit", text) or "too many requests" in text:
        reason, message = "rate_limit", "The external provider is rate-limiting requests right now."
    elif status in {401, 403} or any(term in text for term in ("unauthorized", "forbidden", "api key", "credential")):
        reason, message = "authentication_failure", "The external provider rejected authentication."
    elif "timeout" in type(detail).__name__.casefold() or any(term in text for term in ("timeout", "timed out")):
        reason, message = "timeout", "The external provider didn't respond in time."
    elif any(
        term in text
        for term in ("dns", "name or service not known", "nodename nor servname", "name resolution", "getaddrinfo")
    ):
        reason, message = "dns_failure", "I couldn't resolve the external provider's address (DNS failure)."
    elif any(
        term in text
        for term in ("network is unreachable", "no route to host", "no internet", "internet is unavailable")
    ):
        reason, message = "no_internet", "I couldn't access the internet right now."
    elif status is not None and status >= 500:
        reason, message = "api_unavailable", "The external API is temporarily unavailable."
    elif any(
        term in text for term in ("connection refused", "connect error", "provider offline", "offline")
    ) or isinstance(detail, (urllib.error.URLError, ConnectionError)):
        reason, message = "provider_offline", "The external provider appears to be offline or unreachable."
    else:
        reason, message = "api_unavailable", "The external API is temporarily unavailable."
    return reason, message


def external_failure_message(detail: object) -> str:
    """Return the safe, human-readable reason for an external failure."""
    return _external_failure_reason(detail)[1]


def format_tool_failure(tool_name: str, detail: object, *, external: bool = False) -> str:
    """Return a user/model-readable degraded result instead of a bare error."""
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", tool_name or "unknown")
    if external:
        reason, message = _external_failure_reason(detail)
        return (
            f"{_DEGRADED_TOOL_MARKER} tool={safe_name}; source=external; reason={reason}]\n"
            f"What happened: {message}\n"
            f"Why: The external tool was unavailable because of {reason.replace('_', ' ')}.\n"
            "Still works: local workspace files, indexed documents, and general model knowledge remain available.\n"
            "Next: continue with local/model knowledge, label it clearly, and do not invent or cite external results."
        )
    reason = str(detail).strip()
    if reason.lower().startswith("error:"):
        reason = reason[6:].strip()
    # Tool errors may echo request headers or JSON payloads. Keep the error
    # useful while never feeding credentials back into a model or UI.
    reason = re.sub(
        r"(?i)(authorization\s*[:=]\s*bearer\s+)([^\s,;]+)",
        r"\1[redacted]",
        reason,
    )
    reason = re.sub(
        r"(?i)(\b(?:api[_-]?key|token|password|secret)\b[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)",
        r"\1[redacted]",
        reason,
    )
    reason = _truncate(reason or "The tool returned no usable result.", 600)
    return (
        f"{_DEGRADED_TOOL_MARKER} tool={safe_name}]\n"
        f"What happened: {safe_name} could not complete this request.\n"
        f"Why: {reason}\n"
        "Still works: local workspace tools remain available — read_file, list_dir, glob, and grep. "
        "Other tools may still work when their own dependency is available.\n"
        "Next: continue with the available local tools and clearly mark conclusions that depend on this unavailable capability."
    )


def is_degraded_tool_result(result: object) -> bool:
    return str(result or "").startswith(_DEGRADED_TOOL_MARKER)


def normalize_tool_result(tool_name: str, result: object, *, external: bool = False) -> str:
    """Convert legacy ``error:`` results and failed commands to the shared format."""
    text = str(result or "")
    if is_degraded_tool_result(text):
        return text
    if text.startswith("error:") or re.match(r"^\[exit [1-9][0-9]*;", text):
        return format_tool_failure(tool_name, text, external=external)
    return text


def _workspace_scope_error(workspace_root: Path) -> str | None:
    """Reject an accidentally broad workspace before recursive inspection."""
    try:
        entries = [child for child in workspace_root.iterdir() if child.name not in _SKIP_DIRS]
    except OSError as exc:
        return f"error: cannot inspect workspace root: {exc}"
    if len(entries) > MAX_ROOT_ENTRIES:
        return (
            f"error: workspace root is too broad ({len(entries)} top-level entries). "
            "Pick a project folder instead of a general Documents/home directory."
        )
    return None


def _depth(path: Path, root: Path) -> int:
    return len(path.relative_to(root).parts)


def _compact_doc(obj: Any, limit: int = 700) -> str:
    doc = " ".join((inspect.getdoc(obj) or "").split())
    return doc if len(doc) <= limit else doc[: limit - 1].rstrip() + "…"


def _static_turtle_api() -> tuple[set[str], dict[tuple[str, str], tuple[str, str]]]:
    """Read turtle's local source when its optional Tk dependency is absent.

    ``turtle`` is part of the standard library, but importing it can fail on a
    headless Python installation because ``_tkinter`` is optional. Reading and
    parsing the installed stdlib source keeps review evidence available without
    importing user code or opening a GUI.
    """
    try:
        spec = importlib.util.find_spec("turtle")
        origin = getattr(spec, "origin", None)
        if not origin or not origin.endswith(".py"):
            return set(), {}
        tree = ast.parse(Path(origin).read_text(encoding="utf-8"), filename=origin)
    except (ImportError, OSError, SyntaxError, ValueError):
        return set(), {}

    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    methods: dict[tuple[str, str], tuple[str, str]] = {}

    def inherited_methods(
        class_name: str, seen: set[str] | None = None
    ) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
        visited = set(seen or ())
        if class_name in visited:
            return {}
        visited.add(class_name)
        node = classes.get(class_name)
        if node is None:
            return {}
        found = {item.name: item for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for base in node.bases:
            if isinstance(base, ast.Name):
                for name, method in inherited_methods(base.id, visited).items():
                    found.setdefault(name, method)
        return found

    for class_name in classes:
        for method_name, node in inherited_methods(class_name).items():
            try:
                signature = f"({ast.unparse(node.args)})"
            except Exception:  # noqa: BLE001 - static metadata is best-effort
                signature = "(signature unavailable)"
            doc = " ".join((ast.get_docstring(node) or "").split())
            if len(doc) > 700:
                doc = doc[:699].rstrip() + "…"
            methods[(class_name, method_name)] = (signature, doc)
    return set(classes), methods


def _python_stdlib_facts(source: str) -> list[str]:
    """Return verified call signatures/docs without executing user code.

    The AST is used to infer simple bindings such as ``t = turtle.Turtle()``.
    We then inspect only allowlisted standard-library objects. This gives the
    model concrete API semantics for claims that source text alone cannot prove
    (for example whether ``goto`` accepts a tuple or draws while moving).
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    modules: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_level = alias.name.split(".", 1)[0]
                if top_level in _SAFE_STDLIB_INTROSPECTION:
                    modules[alias.asname or top_level] = top_level

    static_classes: set[str] = set()
    static_methods: dict[tuple[str, str], tuple[str, str]] = {}
    if "turtle" in modules.values():
        static_classes, static_methods = _static_turtle_api()

    loaded: dict[str, Any] = {}

    def load(module_name: str) -> Any | None:
        if module_name not in loaded:
            try:
                loaded[module_name] = importlib.import_module(module_name)
            except Exception:  # noqa: BLE001 - metadata is best-effort
                loaded[module_name] = None
        return loaded[module_name]

    instances: dict[str, tuple[str, str]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = node.value
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and isinstance(value.func.value, ast.Name)
        ):
            continue
        instance_module_name = modules.get(value.func.value.id)
        module = load(instance_module_name) if instance_module_name else None
        class_name = value.func.attr
        class_available = module is not None and inspect.isclass(getattr(module, class_name, None))
        if instance_module_name is None or not class_available and class_name not in static_classes:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                instances[target.id] = (instance_module_name, class_name)

    facts: list[str] = []
    seen: set[str] = set()
    constructed_modules = {module_name for module_name, _ in instances.values()}
    for ast_node in ast.walk(tree):
        if not isinstance(ast_node, ast.Call) or not isinstance(ast_node.func, ast.Attribute):
            continue
        owner = ast_node.func.value
        call_module_name: str | None = None
        label: str | None = None
        obj: Any = None
        if isinstance(owner, ast.Name) and owner.id in instances:
            call_module_name, class_name = instances[owner.id]
            module = load(call_module_name)
            cls = getattr(module, class_name, None) if module else None
            obj = getattr(cls, ast_node.func.attr, None) if cls else None
            label = f"{call_module_name}.{class_name}.{ast_node.func.attr}"
        elif isinstance(owner, ast.Name) and owner.id in modules:
            call_module_name = modules[owner.id]
            # Module-level evidence is most valuable when it belongs to the
            # same API as an inferred instance; skip noisy math/json helpers.
            if call_module_name not in constructed_modules:
                continue
            module = load(call_module_name)
            obj = getattr(module, ast_node.func.attr, None) if module else None
            label = f"{call_module_name}.{ast_node.func.attr}"
        if label is None or label in seen:
            continue
        static_info = None
        if obj is None and call_module_name == "turtle":
            static_info = static_methods.get((class_name, ast_node.func.attr))
            if static_info is None:
                continue
        if obj is None and static_info is None:
            continue
        seen.add(label)
        if static_info is not None:
            signature, doc = static_info
        else:
            try:
                signature = str(inspect.signature(obj))
            except (TypeError, ValueError):
                signature = "(signature unavailable)"
            doc = _compact_doc(obj)
        call_text = ast.get_source_segment(source, ast_node) or label
        call_text = " ".join(call_text.split())
        fact = (
            f"- line {ast_node.lineno}: {call_text} -> verified {label}{signature}; {doc or 'no local documentation'}"
        )
        facts.append(fact)
        if len(facts) >= 12:
            break
    return facts


# --------------------------------------------------------------------- handlers


def _read_file(workspace_root: Path, path: str, offset: int = 0, limit: int = 0, **_: Any) -> str:
    target = _resolve_in_workspace(workspace_root, path)
    if not target.is_file():
        return f"error: file not found: {path}"
    # Rich documents (PDF, Word, Excel, …) are extracted to text rather than read
    # as raw bytes, so the agent can read the same file types TrinaxAI indexes.
    if is_document(target):
        try:
            text = extract_document_text(target)
        except ImportError as exc:
            return f"error: cannot read {path}: missing parser dependency ({exc})"
        except Exception as exc:  # noqa: BLE001 - report any parse failure to the model
            return f"error: cannot extract text from {path}: {exc}"
        return _truncate(text) or "(no extractable text)"
    try:
        if target.stat().st_size > MAX_FILE_BYTES:
            return f"error: file too large to read ({target.stat().st_size} bytes): {path}"
        source = target.read_text(encoding="utf-8", errors="replace")
        lines = source.splitlines()
    except OSError as exc:
        return f"error: cannot read {path}: {exc}"
    if not offset and not limit and len(source) > 8_000:
        return (
            f"[read_file path={_rel(workspace_root, target)}; partial; lines=0-0/{len(lines)}]\n"
            "File is too long for one reliable tool result. Use grep for exact identifiers "
            "or call read_file again with offset and limit. Do not answer from unread lines."
        )
    start = max(0, int(offset or 0))
    end = start + int(limit) if limit else len(lines)
    selected = lines[start:end]
    numbered = "\n".join(f"{start + i + 1}\t{line}" for i, line in enumerate(selected))
    first_line = start + 1 if selected else 0
    last_line = start + len(selected)
    complete = start == 0 and end >= len(lines)
    scope = "complete" if complete else "partial"
    details = [
        f"read_file path={_rel(workspace_root, target)}",
        scope,
        f"lines={first_line}-{last_line}/{len(lines)}",
    ]
    api_facts: list[str] = []
    # Parsing is safe (the source is never executed) and gives small models a
    # hard fact they cannot replace with a guessed syntax diagnosis. This is
    # especially useful in reviews where valid continuations or constructors
    # are otherwise frequently misreported as errors.
    if target.suffix.lower() == ".py":
        try:
            ast.parse(source, filename=str(target))
        except SyntaxError as exc:
            details.append(f"syntax=invalid at line {exc.lineno}: {exc.msg}")
        else:
            details.append("syntax=valid")
            api_facts = _python_stdlib_facts(source)
    header = "[" + "; ".join(details) + "]"
    footer = f"[end read_file: {scope}]"
    body = numbered or "(empty file)"
    facts_block = ""
    if api_facts:
        facts_block = "\n[verified local stdlib API evidence]\n" + "\n".join(api_facts)
    return _truncate(f"{header}\n{body}{facts_block}\n{footer}")


def _is_git_component(part: str) -> bool:
    """True for every spelling of ``.git`` that git itself treats as the git directory.

    Covers case-insensitive volumes, Unicode ignorable characters (HFS+), trailing
    dots/spaces and 8.3 short names (NTFS) and alternate data streams.
    """
    cleaned = "".join(ch for ch in part if unicodedata.category(ch) != "Cf").casefold()
    cleaned = cleaned.rstrip(". ")
    cleaned = cleaned.split(":", 1)[0].rstrip(". ")
    return cleaned == ".git" or (cleaned.startswith("git~") and cleaned[4:].isdigit())


def _resolve_for_write(workspace_root: Path, path: str) -> Path:
    """Resolve a write target and refuse git metadata.

    ``.git/config`` can name programs (``core.fsmonitor``, filter drivers) that
    git runs for the *user* the next time they inspect the repository, so the
    Agent may not write there even though it may write everywhere else.
    """
    target = _resolve_in_workspace(workspace_root, path)
    root = workspace_root.resolve()
    if target == root:
        raise SandboxError(f"path '{path}' is the workspace root directory; specify a file path inside it")
    relative = target.relative_to(root)
    if any(_is_git_component(part) for part in relative.parts):
        raise SandboxError(f"path '{path}' is git metadata; the Agent may not modify it")
    # Spelling checks cannot see hard links or odd mounts; compare identities too.
    git_dir = root / ".git"
    if git_dir.exists():
        for candidate in (target, *target.parents):
            if candidate == root or root not in candidate.parents:
                break
            try:
                if candidate.exists() and os.path.samefile(candidate, git_dir):
                    raise SandboxError(f"path '{path}' is git metadata; the Agent may not modify it")
            except OSError:
                continue
    return target


def _write_file(workspace_root: Path, path: str, content: str = "", **_: Any) -> str:
    target = _resolve_for_write(workspace_root, path)
    if target.is_dir():
        return f"error: cannot write {path}: path is a directory"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        _atomic_write_text(target, content)
    except OSError as exc:
        return f"error: cannot write {path}: {exc}"
    verb = "overwrote" if existed else "created"
    return f"{verb} {_rel(workspace_root, target)} ({len(content)} chars)"


def _edit_file(workspace_root: Path, path: str, old: str = "", new: str = "", **_: Any) -> str:
    target = _resolve_for_write(workspace_root, path)
    if not target.is_file():
        return f"error: file not found: {path}"
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"error: cannot read {path}: {exc}"
    if old == "":
        return "error: 'old' must not be empty; use write_file to create a file"
    count = text.count(old)
    if count == 0:
        return f"error: 'old' string not found in {path}; read the file first"
    if count > 1:
        return f"error: 'old' matches {count} times in {path}; add more context to make it unique"
    try:
        _atomic_write_text(target, text.replace(old, new, 1))
    except OSError as exc:
        return f"error: cannot write {path}: {exc}"
    return f"edited {_rel(workspace_root, target)} (1 replacement)"


def _atomic_write_text(target: Path, content: str) -> None:
    """Replace a file only after its complete content is durable on disk."""
    descriptor, temporary_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if target.exists():
            os.chmod(temporary, target.stat().st_mode)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _list_dir(workspace_root: Path, path: str = ".", **_: Any) -> str:
    target = _resolve_in_workspace(workspace_root, path or ".")
    if not target.is_dir():
        return f"error: not a directory: {path}"
    if target == workspace_root:
        scope_error = _workspace_scope_error(workspace_root)
        if scope_error:
            return scope_error
    try:
        # Do not even disclose symlink entries: their targets may live outside
        # the workspace, and read/write tools deliberately reject those paths.
        children = [child for child in target.iterdir() if child.name not in _SKIP_DIRS and not child.is_symlink()]
    except OSError as exc:
        return f"error: cannot list directory: {exc}"
    children.sort(key=lambda p: (p.is_file(), p.name.lower()))
    truncated = len(children) > MAX_LIST_ENTRIES
    entries = [f"{child.name}/" if child.is_dir() else child.name for child in children[:MAX_LIST_ENTRIES]]
    if truncated:
        entries.append(f"... [truncated: {len(children) - MAX_LIST_ENTRIES} more entries]")
    listing = "\n".join(entries) if entries else "(empty directory)"
    return _truncate(listing)


def _glob(workspace_root: Path, pattern: str, **_: Any) -> str:
    root = workspace_root.resolve()
    normalized = (pattern or "").strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    parts = normalized.split("/")
    if not normalized or normalized.startswith("/") or ".." in parts or (parts and ":" in parts[0]):
        raise SandboxError(f"glob pattern '{pattern}' is outside the workspace root ({root}); access denied")
    scope_error = _workspace_scope_error(root)
    if scope_error:
        return scope_error
    matches: list[str] = []
    if "**" not in normalized:
        try:
            candidates = root.glob(normalized)
            for full in candidates:
                try:
                    resolved = full.resolve()
                except OSError:
                    continue
                if (
                    full.is_file()
                    and not full.is_symlink()
                    and (resolved == root or root in resolved.parents)
                    and not any(part in _SKIP_DIRS for part in full.relative_to(root).parts)
                ):
                    matches.append(str(full.relative_to(root)))
                    if len(matches) > MAX_GLOB_MATCHES:
                        break
        except OSError as exc:
            return f"error: glob failed: {exc}"
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            current = Path(dirpath)
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not (current / d).is_symlink()]
            if _depth(current, root) >= MAX_RECURSIVE_DEPTH:
                dirnames[:] = []
            for name in filenames:
                full = current / name
                if full.is_symlink():
                    continue
                rel = full.relative_to(root).as_posix()
                if fnmatch.fnmatch(rel, normalized):
                    matches.append(rel)
                    if len(matches) > MAX_GLOB_MATCHES:
                        break
            if len(matches) > MAX_GLOB_MATCHES:
                break
    if not matches:
        return f"no files match: {pattern}"
    matches.sort()
    truncated = len(matches) > MAX_GLOB_MATCHES
    output = matches[:MAX_GLOB_MATCHES]
    if truncated:
        output.append(f"... [truncated: more than {MAX_GLOB_MATCHES} matches]")
    return _truncate("\n".join(output))


def _grep(workspace_root: Path, pattern: str, path: str = ".", **_: Any) -> str:
    base = _resolve_in_workspace(workspace_root, path or ".")
    skip = {".git", "node_modules", "__pycache__", ".venv"}
    if base == workspace_root:
        scope_error = _workspace_scope_error(workspace_root)
        if scope_error:
            return scope_error
    results: list[str] = []
    files: list[Path] = [base] if base.is_file() else []
    if base.is_dir():
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in skip]
            files.extend(Path(dirpath) / n for n in filenames)
            if len(files) > MAX_GREP_FILES:
                return (
                    f"error: search scope is too broad (more than {MAX_GREP_FILES} files). "
                    "Narrow the path before using grep."
                )
    for file in files:
        try:
            if file.is_symlink():
                continue
            if file.stat().st_size > MAX_FILE_BYTES:
                continue
            for lineno, line in enumerate(file.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
                if pattern in line:
                    results.append(f"{_rel(workspace_root, file)}:{lineno}:{line.strip()[:200]}")
                    if len(results) >= MAX_GREP_MATCHES:
                        break
        except OSError:
            continue
        if len(results) >= MAX_GREP_MATCHES:
            break
    if not results:
        return f"no matches for: {pattern}"
    output = results
    if len(results) >= MAX_GREP_MATCHES:
        output.append(f"... [truncated: reached {MAX_GREP_MATCHES} matches]")
    return _truncate("\n".join(output))


def _is_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


# ------------------------------------------------------------------- network policy

NETWORK_ENV = "TRINAXAI_AGENT_NETWORK"
NETWORK_ASK = "ask"
NETWORK_OFF = "off"
NETWORK_OFF_MESSAGE = (
    f"network access is turned off for the agent ({NETWORK_ENV}=off). "
    f"The user can set {NETWORK_ENV}=ask to allow web search, page fetches and network commands with approval."
)
NETWORK_HOST_ONLY_MESSAGE = (
    "commands that need the network can only run from the computer that hosts TrinaxAI, not from a paired device."
)


def network_mode() -> str:
    """``ask`` (default: every network action needs approval) or ``off`` (all refused).

    Anything other than an empty value or ``ask`` counts as ``off``: a typo must never widen access.
    """
    value = os.getenv(NETWORK_ENV, "").strip().lower()
    return NETWORK_ASK if value in {"", NETWORK_ASK} else NETWORK_OFF


def _as_flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_WRAPPERS = frozenset(
    {"sudo", "env", "command", "exec", "time", "nohup", "nice", "timeout", "builtin", "xargs", "setsid"}
)
_FETCH_PROGRAMS = frozenset({"curl", "wget", "gh", "aria2c", "npx", "bunx", "pnpx", "uvx"})
_PIP_NETWORK = frozenset({"install", "download", "wheel", "index"})
_NETWORK_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "npm": frozenset(
        {
            "install",
            "i",
            "ci",
            "add",
            "update",
            "upgrade",
            "outdated",
            "audit",
            "view",
            "info",
            "search",
            "publish",
            "create",
            "exec",
            "login",
        }
    ),
    "pnpm": frozenset(
        {"install", "i", "add", "update", "up", "upgrade", "dlx", "create", "outdated", "audit", "publish", "fetch"}
    ),
    "yarn": frozenset({"install", "add", "up", "upgrade", "dlx", "create", "outdated", "audit", "publish"}),
    "bun": frozenset({"install", "i", "add", "update", "create", "x", "outdated", "publish"}),
    "pip": _PIP_NETWORK,
    "pipx": frozenset({"install", "upgrade", "upgrade-all", "run", "inject", "reinstall-all"}),
    "poetry": frozenset({"install", "add", "update", "lock", "publish"}),
    "brew": frozenset({"install", "reinstall", "upgrade", "update", "fetch", "tap", "search", "info"}),
    "cargo": frozenset({"add", "install", "fetch", "update", "publish", "search"}),
    "gem": frozenset({"install", "update", "fetch", "search"}),
    "bundle": frozenset({"install", "update", "add"}),
    "composer": frozenset({"install", "require", "update", "create-project"}),
    "docker": frozenset({"pull", "push", "login", "search"}),
    "podman": frozenset({"pull", "push", "login", "search"}),
    "git": frozenset({"clone", "fetch", "pull", "push", "ls-remote"}),
}
_DURATION = re.compile(r"[0-9.]+[smhd]?$")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_MAX_SHELL_DEPTH = 3


def _command_segments(command: str) -> list[list[str]]:
    """Split a shell command line into simple commands (``;``, ``&&``, ``|``, ``(...)`` ...)."""
    source = command.replace("\n", " ; ")
    try:
        lexer = shlex.shlex(source, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes: still look at every word rather than miss a network call
        return [part.split() for part in re.split(r"[;&|()\n]+", command) if part.strip()]
    segments: list[list[str]] = [[]]
    for token in tokens:
        if all(char in "();<>|&" for char in token):
            segments.append([])
        else:
            segments[-1].append(token)
    return [segment for segment in segments if segment]


def _strip_wrappers(words: list[str]) -> list[str]:
    """Drop leading ``VAR=value``, ``sudo``, ``env``, ``timeout 60`` ... so the real program comes first."""
    while words:
        head = os.path.basename(words[0])
        if _ASSIGNMENT.match(words[0]):
            words = words[1:]
        elif head in _WRAPPERS:
            words = words[1:]
            while words and (words[0].startswith("-") or (head == "env" and _ASSIGNMENT.match(words[0]))):
                words = words[1:]
            if head in {"timeout", "nice"} and words and _DURATION.match(words[0]):
                words = words[1:]
        else:
            break
    return words


def _subcommands(words: list[str], limit: int = 2) -> list[str]:
    """The first ``limit`` words that are not options (an option's value may take the first slot)."""
    return [word for word in words if not word.startswith("-")][:limit]


def _git_subcommand(words: list[str]) -> str:
    index = 0
    while index < len(words):
        word = words[index]
        if word in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}:
            index += 2
        elif word.startswith("-"):
            index += 1
        else:
            return word
    return ""


def _segment_needs_network(words: list[str], depth: int) -> bool:
    words = _strip_wrappers(words)
    if not words:
        return False
    program = os.path.basename(words[0]).lower()
    rest = words[1:]
    if program == "eval":
        return command_needs_network(" ".join(rest), _depth=depth + 1)
    if program in _SHELLS:
        for index, word in enumerate(rest):
            if word.startswith("-") and not word.startswith("--") and "c" in word and index + 1 < len(rest):
                return command_needs_network(rest[index + 1], _depth=depth + 1)
        return False
    if re.fullmatch(r"python[0-9.]*", program):
        if "-m" in rest and rest.index("-m") + 1 < len(rest) and rest[rest.index("-m") + 1] in {"pip", "pipx", "uv"}:
            module = rest.index("-m") + 1
            return _segment_needs_network([rest[module], *rest[module + 1 :]], depth)
        return False
    if re.fullmatch(r"pip[0-9.]*", program):
        program = "pip"
    if program in _FETCH_PROGRAMS:
        return True
    if program == "git":
        return _git_subcommand(rest) in _NETWORK_SUBCOMMANDS["git"]
    if program == "yarn" and not rest:
        return True  # a bare ``yarn`` installs
    subs = _subcommands(rest)
    if program == "uv":
        if subs[:1] == ["pip"]:
            return subs[1:2] != [] and subs[1] in _PIP_NETWORK | {"sync", "compile"}
        return subs[:1] != [] and subs[0] in {"add", "sync", "lock", "tool", "python"}
    if program == "go":
        if subs[:1] == ["mod"]:
            return subs[1:2] != [] and subs[1] in {"download", "tidy"}
        return subs[:1] != [] and subs[0] in {"get", "install"}
    allowed = _NETWORK_SUBCOMMANDS.get(program, frozenset())
    return any(sub in allowed for sub in subs)


def command_needs_network(command: str, *, _depth: int = 0) -> bool:
    """True when a shell command line clearly needs the network (installs, downloads, remotes).

    This only decides what the approval prompt says and whether the command gets network access
    once approved. It is never a security boundary: a command it misses simply runs in the
    networkless sandbox, where the network call fails.
    """
    if _depth > _MAX_SHELL_DEPTH or not command or not command.strip():
        return False
    return any(_segment_needs_network(segment, _depth) for segment in _command_segments(command))


def run_command_uses_network(arguments: dict[str, Any]) -> bool:
    """Whether a ``run_command`` call asks for, or evidently needs, network access."""
    return _as_flag(arguments.get("network")) or command_needs_network(str(arguments.get("command") or ""))


_GIT_SENSITIVE_NAMES = ("config", "config.worktree", "hooks")


def _git_protected_paths(root: Path) -> tuple[Path, ...]:
    """The parts of the workspace's ``.git`` that can run programs and must stay read-only.

    ``.git/config``, ``.git/config.worktree`` (aliases, ``core.fsmonitor``,
    filter drivers), ``.git/hooks`` and submodule equivalents under
    ``.git/modules`` make git run programs for the *user* the next time they use
    the repository, outside the command sandbox. The file tools already refuse
    to write git metadata; without protecting these a shell command could still
    plant them. Everything else in ``.git`` (objects, refs, index) stays
    writable, so ``git add`` and ``git commit`` work when the user asks for
    them. A ``.git`` file (worktree pointer) is protected as a whole; a symlink
    is skipped because its target is not part of the sandbox anyway.
    Repositories nested deeper than the workspace root are not covered.
    """
    git_path = root / ".git"
    if git_path.is_symlink() or not git_path.exists():
        return ()
    if not git_path.is_dir():
        return (git_path,)
    protected: list[Path] = []
    for name in _GIT_SENSITIVE_NAMES:
        target = git_path / name
        if target.exists() and not target.is_symlink():
            protected.append(target)
    modules_dir = git_path / "modules"
    if modules_dir.is_dir() and not modules_dir.is_symlink():
        for dirpath, dirnames, _filenames in os.walk(modules_dir):
            current = Path(dirpath)
            dirnames[:] = [d for d in sorted(dirnames) if not (current / d).is_symlink()]
            for name in _GIT_SENSITIVE_NAMES:
                target = current / name
                if target.exists() and not target.is_symlink():
                    protected.append(target)
    return tuple(protected)


def _git_metadata_mounts(root: Path) -> tuple[str, ...]:
    """Bubblewrap arguments that mount :func:`_git_protected_paths` read-only."""
    mounts: list[str] = []
    for target in _git_protected_paths(root):
        mounts.extend(("--ro-bind", str(target), str(target)))
    return tuple(mounts)


def _git_identity_values(root: Path) -> dict[str, str]:
    """The user's git name and email as ``GIT_AUTHOR_*``/``GIT_COMMITTER_*`` variables.

    The sandbox has a private ``$HOME``, so the user's global git identity is
    invisible and ``git commit`` would stop with "Author identity unknown". Only
    the two effective values (repository setting first, then global) are read
    on the host and forwarded; the rest of the user's git configuration stays
    outside the sandbox. ``git config`` only reads files; it never runs hooks.
    """
    if not (root / ".git").exists():
        return {}
    values: dict[str, str] = {}
    for key in ("user.name", "user.email"):
        try:
            result = subprocess.run(
                ["git", "config", "--get", key],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return {}
        value = result.stdout.strip() if result.returncode == 0 else ""
        if value:
            values[key] = value
    env: dict[str, str] = {}
    for key, role in (("user.name", "NAME"), ("user.email", "EMAIL")):
        if key in values:
            for who in ("AUTHOR", "COMMITTER"):
                env[f"GIT_{who}_{role}"] = values[key]
    return env


def _git_identity_env(root: Path) -> tuple[str, ...]:
    """:func:`_git_identity_values` as bubblewrap ``--setenv`` pairs."""
    pairs: list[str] = []
    for name, value in _git_identity_values(root).items():
        pairs.extend(("--setenv", name, value))
    return tuple(pairs)


# Read-only files a sandboxed command needs to resolve names and verify TLS once it may use the network.
_BWRAP_NETWORK_ETC = (
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/nsswitch.conf",
    "/etc/host.conf",
    "/etc/ssl",
    "/etc/ca-certificates",
    "/etc/pki",
)


# A user-space network stack that gives a fresh network namespace outbound access (NAT) without exposing
# the host's own loopback services. ``pasta`` (from passt) is the supported one.
_NETWORK_NAMESPACE_TOOL = "pasta"
_PASTA_ISOLATION_FLAGS = (
    "--config-net",
    "--no-map-gw",  # the gateway address must not lead to the host's loopback
    "-t",
    "none",
    "-u",
    "none",
    "-T",
    "none",
    "-U",
    "none",
)
NETWORK_HOST_REACH_NOTE = "This command can also reach services running on this computer (such as TrinaxAI itself)."


def _isolated_network_launcher() -> list[str] | None:
    """The argv prefix that gives a command a private network namespace with outbound NAT only."""
    pasta = shutil.which(_NETWORK_NAMESPACE_TOOL)
    return [pasta, *_PASTA_ISOLATION_FLAGS, "--"] if pasta else None


def network_commands_reach_local_services() -> bool:
    """True when an approved network command could talk to services on this computer.

    That is the case on Linux when bubblewrap has to share the host's network namespace because no
    user-space network stack is installed. Seatbelt never allows loopback; with ``pasta`` the command
    gets a fresh namespace.
    """
    if _bubblewrap_argv(Path.cwd(), ":") is None:
        return False
    return _isolated_network_launcher() is None


def _bubblewrap_argv(workspace_root: Path, command: str, network: bool = False) -> list[str] | None:
    """Build a Linux sandbox for a shell command (networkless unless ``network`` is set).

    The namespace contains only the workspace, a private ``/tmp``/``$HOME`` and
    read-only operating-system runtime directories.  In particular, the host's
    home directories and ``/etc`` are not mounted (only ``/etc/alternatives``, whose
    symlinks point into ``/usr``).  Returning ``None`` means the
    host cannot provide the isolation TrinaxAI promises, so callers must fail
    closed unless the user explicitly opts into the legacy unsafe behaviour.

    With ``network`` the command gets outbound access and the resolver and certificate files are
    mounted read-only; the filesystem confinement is unchanged. When ``pasta`` is installed the
    command runs in a fresh network namespace behind it (outbound NAT, no access to the host's
    loopback services); otherwise bubblewrap shares the host's network namespace and the command can
    also reach local services, which the approval says.
    """
    if os.name != "posix" or not Path("/proc/self/ns/user").exists():
        return None
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return None

    root = workspace_root.resolve()
    launcher = (_isolated_network_launcher() or []) if network else []
    argv = [
        *launcher,
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        *(("--share-net",) if network else ()),
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
    ]
    # Most modern distributions merge these directories into /usr. Preserve
    # that layout without exposing any additional host path.
    for raw in ("/bin", "/sbin", "/lib", "/lib64"):
        path = Path(raw)
        if path.is_symlink():
            argv.extend(("--symlink", os.readlink(path), raw))
        elif path.exists():
            argv.extend(("--ro-bind", raw, raw))

    # Debian and Ubuntu point tools such as python3, cc and awk at /etc/alternatives. Without that
    # one directory of symlinks into /usr they dangle inside the sandbox ("python3: not found").
    if Path("/etc/alternatives").is_dir():
        argv.extend(("--ro-bind", "/etc/alternatives", "/etc/alternatives"))
    if network:
        for etc_path in _BWRAP_NETWORK_ETC:
            if Path(etc_path).exists():
                argv.extend(("--ro-bind", etc_path, etc_path))

    path_value = ":".join(
        (
            str(root / ".venv" / "bin"),
            str(root / "node_modules" / ".bin"),
            str(root / "chat-pwa" / "node_modules" / ".bin"),
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
        )
    )
    # These temporary paths are private inside the bubblewrap namespace.
    argv.extend(
        (
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",  # nosec B108
            "--dir",
            "/home",
            "--dir",
            "/tmp/trinaxai-home",  # nosec B108
            "--bind",
            str(root),
            str(root),
            *_git_metadata_mounts(root),
            "--chdir",
            str(root),
            "--setenv",
            "HOME",
            "/tmp/trinaxai-home",  # nosec B108
            "--setenv",
            "TMPDIR",
            "/tmp",  # nosec B108
            "--setenv",
            "PATH",
            path_value,
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "PYTHONNOUSERSITE",
            "1",
            *_git_identity_env(root),
            *(() if network else ("--setenv", "PIP_NO_INDEX", "1", "--setenv", "npm_config_offline", "true")),
            "/bin/sh",
            "-lc",
            command,
        )
    )
    return argv


class _GitGuardError(Exception):
    """The protected git metadata cannot be guarded, so the command must not run."""


# (kind, payload, permission bits, link count). ``kind`` is "dir", "file" or "link".
_GuardEntry = tuple[str, "bytes | str | None", int, int]


class _GuardedPath(NamedTuple):
    """What was protected at one path, and which directory held it (device, inode)."""

    entries: dict[str, _GuardEntry]
    parent: tuple[int, int]


class _GitGuardSnapshot(NamedTuple):
    """State of protected git metadata captured before a sandboxed command runs."""

    root: Path
    root_identity: tuple[int, int]
    git_dir_existed: bool
    git_dir_identity: tuple[int, int] | None
    guarded: dict[Path, _GuardedPath]
    preexisting_links: frozenset[Path]


def _remove_untrusted_entry(path: Path) -> None:
    """Remove a command-planted file, symlink or directory without following symlinks."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(info.st_mode):
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _purge_untrusted_git_dir(git_dir: Path, *, keep: set[Path] | None = None) -> list[str]:
    """Remove newly planted config/hooks inside a real (non-symlink) ``.git`` directory."""
    removed: list[str] = []
    kept = keep or set()
    for name in _GIT_SENSITIVE_NAMES:
        candidate = git_dir / name
        if candidate not in kept and (candidate.exists() or candidate.is_symlink()):
            _remove_untrusted_entry(candidate)
            removed.append(str(candidate))
    modules_dir = git_dir / "modules"
    if modules_dir.is_dir() and not modules_dir.is_symlink():
        for dirpath, dirnames, _filenames in os.walk(modules_dir):
            current = Path(dirpath)
            dirnames[:] = [d for d in sorted(dirnames) if not (current / d).is_symlink()]
            for name in _GIT_SENSITIVE_NAMES:
                candidate = current / name
                if candidate not in kept and (candidate.exists() or candidate.is_symlink()):
                    _remove_untrusted_entry(candidate)
                    removed.append(str(candidate))
    return removed


def _directory_identity(path: Path) -> tuple[int, int]:
    """(device, inode) of a real directory; refuses a symlink or anything else."""
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(f"{path} is not a real directory")
    return info.st_dev, info.st_ino


def _scan_guarded(target: Path) -> dict[str, _GuardEntry]:
    """Describe ``target`` (a file, or a directory tree) without following symlinks."""
    entries: dict[str, _GuardEntry] = {}
    budget = 2_000_000

    def describe(path: Path, rel: str) -> None:
        nonlocal budget
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return
        mode = stat.S_IMODE(info.st_mode)
        if stat.S_ISLNK(info.st_mode):
            entries[rel] = ("link", os.readlink(path), mode, info.st_nlink)
        elif stat.S_ISDIR(info.st_mode):
            entries[rel] = ("dir", None, mode, info.st_nlink)
            for child in sorted(os.listdir(path)):
                describe(path / child, f"{rel}/{child}" if rel else child)
        elif stat.S_ISREG(info.st_mode):
            budget -= info.st_size
            if budget < 0:
                raise _GitGuardError(f"{target} is too large to protect")
            entries[rel] = ("file", path.read_bytes(), mode, info.st_nlink)
        else:
            raise _GitGuardError(f"{path} is not a regular file or directory")

    describe(target, "")
    return entries


def _git_guard_snapshot(root: Path) -> _GitGuardSnapshot:
    """Remember ``.git`` and its sensitive metadata before a sandboxed command runs.

    Seatbelt denies writes to those paths by *name* (bypassable via hard links),
    and Linux bubblewrap allows renaming ``.git`` or creating a fresh ``.git``
    when none existed. Capturing both existing files and the presence/identity of
    ``.git`` lets :func:`_git_guard_restore` restore tampering or purge newly
    planted untrusted config/hooks before git ever executes them.
    """
    resolved_root = root.resolve()
    root_identity = _directory_identity(resolved_root)
    git_path = resolved_root / ".git"
    git_exists = git_path.exists() or git_path.is_symlink()
    git_dir_identity = _directory_identity(git_path) if git_path.is_dir() and not git_path.is_symlink() else None
    guarded: dict[Path, _GuardedPath] = {}
    for target in _git_protected_paths(resolved_root):
        entries = _scan_guarded(target)
        for rel, (kind, _payload, _mode, links) in entries.items():
            if kind == "file" and links > 1:
                raise _GitGuardError(
                    f"{target / rel if rel else target} has extra hard links; remove them before running commands"
                )
        guarded[target] = _GuardedPath(entries, _directory_identity(target.parent))
    preexisting_links: set[Path] = set()
    if git_dir_identity is not None:
        for name in _GIT_SENSITIVE_NAMES:
            candidate = git_path / name
            if candidate.is_symlink():
                preexisting_links.add(candidate)
    return _GitGuardSnapshot(
        root=resolved_root,
        root_identity=root_identity,
        git_dir_existed=git_exists,
        git_dir_identity=git_dir_identity,
        guarded=guarded,
        preexisting_links=frozenset(preexisting_links),
    )


def _write_guarded(path: Path, entry: _GuardEntry) -> None:
    """Recreate one protected entry on the host, never through a name the command could pre-plant.

    ``.git`` is writable inside the sandbox, so the command may leave symlinks or files next to the
    protected paths. The parent must therefore be a real directory, and files are written through a
    random, exclusively created temporary name (``mkstemp``) and renamed over the target.
    """
    kind, payload, mode, _links = entry
    if os.path.islink(path.parent) or not os.path.isdir(path.parent):
        raise OSError(f"{path.parent} is not a real directory")
    if kind == "dir":
        path.mkdir(exist_ok=True)
        if os.chmod in os.supports_follow_symlinks:
            os.chmod(path, mode, follow_symlinks=False)
        else:  # Windows: no lchmod semantics; ``path`` was just made a real directory under a verified parent
            os.chmod(path, mode)
        return
    if kind == "link":
        os.symlink(str(payload), path)
        return
    # A fresh inode: any hard link made during the command keeps only the old one.
    fd, temp = tempfile.mkstemp(prefix=".trinaxai-restore-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload if isinstance(payload, bytes) else b"")
            if sys.platform != "win32":  # POSIX modes; the git guard only runs under the POSIX sandboxes
                os.fchmod(handle.fileno(), mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError(f"{path} could not be restored as a regular file")


def _git_guard_restore(snapshot: _GitGuardSnapshot) -> list[str]:
    """Put back any protected git metadata a command changed, and purge newly planted config/hooks.

    Nothing is written through a symlink or into a replaced directory; any untrusted
    ``.git/config``, ``.git/config.worktree``, ``.git/hooks`` or symlink planted by
    the command is removed without following symlinks outside the workspace.
    """
    if _directory_identity(snapshot.root) != snapshot.root_identity:
        raise OSError(f"{snapshot.root} was replaced while the command ran")
    git_path = snapshot.root / ".git"
    restored: list[str] = []

    if not snapshot.git_dir_existed:
        if git_path.is_symlink() or (git_path.exists() and not git_path.is_dir()):
            _remove_untrusted_entry(git_path)
            return [str(git_path)]
        if git_path.is_dir():
            return _purge_untrusted_git_dir(git_path)
        return []

    if snapshot.git_dir_identity is not None:
        if git_path.is_symlink():
            # Unlink the planted symlink itself without ever touching its target.
            git_path.unlink(missing_ok=True)
            raise OSError(f"{git_path} is not a real directory")
        if git_path.exists() and not git_path.is_dir():
            _remove_untrusted_entry(git_path)
            raise OSError(f"{git_path} was replaced while the command ran")
        if _directory_identity(git_path) != snapshot.git_dir_identity:
            # A sandboxed command renamed .git and created a fresh .git/ directory.
            # Purge any planted config/hooks before reporting that .git was replaced.
            _purge_untrusted_git_dir(git_path)
            raise OSError(f"{git_path} was replaced while the command ran")

    for target, guarded in snapshot.guarded.items():
        expected = guarded.entries
        try:
            current = _scan_guarded(target)
        except (OSError, _GitGuardError):
            current = {}
        unchanged = current.keys() == expected.keys() and all(
            current[rel][:3] == expected[rel][:3] and (current[rel][0] != "file" or current[rel][3] == 1)
            for rel in expected
        )
        if unchanged:
            continue
        if _directory_identity(target.parent) != guarded.parent:
            raise OSError(f"{target.parent} was replaced while the command ran")
        if "" in expected and expected[""][0] == "dir":
            if target.is_symlink() or target.is_file():
                target.unlink()
            else:
                shutil.rmtree(target, ignore_errors=True)
            for rel in sorted(expected, key=lambda item: item.count("/")):
                _write_guarded(target / rel if rel else target, expected[rel])
        else:
            if target.is_symlink():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            _write_guarded(target, expected[""])
        restored.append(str(target))

    if snapshot.git_dir_identity is not None:
        restored.extend(
            _purge_untrusted_git_dir(git_path, keep=set(snapshot.guarded) | set(snapshot.preexisting_links))
        )
    return restored


def _sandbox_leftover_pids(ps_output: str, marker: str, own_pid: int) -> list[int]:
    """Processes in a ``ps -axwwE -o pid=,command=`` listing whose command or environment names ``marker``."""
    pids: list[int] = []
    for line in ps_output.splitlines():
        pid_text, _, rest = line.strip().partition(" ")
        if pid_text.isdigit() and int(pid_text) != own_pid and marker in rest:
            pids.append(int(pid_text))
    return pids


def _kill_sandbox_leftovers(marker: str) -> None:
    """Best-effort: kill processes a finished macOS command left behind.

    Seatbelt has no PID namespace and the process-group kill misses a daemon that calls
    ``setsid``. Every sandboxed command runs with a per-command scratch directory in its
    ``TMPDIR`` and ``HOME``, so processes that still carry that unique path are its leftovers.
    A daemon that also scrubs its environment is not found; it stays confined by the profile
    (no network, writes only to the workspace) but is not cleaned up.
    """
    if sys.platform != "darwin" or os.name != "posix":
        return
    for _ in range(3):
        try:
            listing = subprocess.run(
                ["/bin/ps", "-axwwE", "-o", "pid=,command="],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return
        pids = _sandbox_leftover_pids(listing, marker, os.getpid())
        if not pids:
            return
        for pid in pids:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        time.sleep(0.1)


_SEATBELT_EXEC = "/usr/bin/sandbox-exec"

# macOS Seatbelt profile (SBPL). Everything is denied unless listed; the workspace and the
# per-command scratch directory are the only writable places. Paths come in through
# ``-D name=value`` parameters, never by splicing text into the profile, so a workspace
# path cannot break out of it.
_SEATBELT_PROFILE_BASE = """\
(version 1)
(deny default)
(deny network*)
(allow process-exec*)
(allow process-fork)
(allow signal (target same-sandbox))
(allow process-info* (target self))
(allow sysctl-read)
(allow mach-lookup
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.system.opendirectoryd.membership"))
(allow file-read* (literal "/"))
(allow file-read-metadata
  (literal "/Library") (literal "/opt") (literal "/etc") (literal "/var") (literal "/tmp")
  (literal "/private") (literal "/private/etc") (literal "/private/var") (literal "/private/tmp"))
(allow file-read*
  (subpath "/usr") (subpath "/bin") (subpath "/sbin") (subpath "/System")
  (subpath "/Library/Developer") (subpath "/Library/Frameworks") (subpath "/Library/Apple")
  (subpath "/opt/homebrew")
  (subpath "/private/var/select") (subpath "/private/var/db/timezone")
  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/random") (literal "/dev/urandom")
  (literal "/dev/dtracehelper") (literal "/dev/autofs_nowait") (subpath "/dev/fd")
  (subpath (param "WORKSPACE")) (subpath (param "SCRATCH")))
(allow file-write*
  (subpath (param "WORKSPACE")) (subpath (param "SCRATCH")))
(allow file-write-data (literal "/dev/null") (literal "/dev/dtracehelper") (subpath "/dev/fd"))
(allow file-ioctl (literal "/dev/null") (literal "/dev/dtracehelper"))
"""


# Appended after the base profile when a command may use the network (SBPL: the last matching rule wins).
# Remote hosts, DNS and TLS trust are allowed; the host's own loopback services are not, so an approved
# command cannot call the TrinaxAI API or Ollama as if it were the user.
_SEATBELT_NETWORK_RULES = """\
(allow network-outbound (remote tcp) (remote udp))
(allow network-outbound (literal "/private/var/run/mDNSResponder"))
(allow system-socket)
(allow system-info (info-type "net.link.addr"))
(allow mach-lookup
  (global-name "com.apple.dnssd.service")
  (global-name "com.apple.SystemConfiguration.configd")
  (global-name "com.apple.SystemConfiguration.DNSConfiguration")
  (global-name "com.apple.trustd")
  (global-name "com.apple.trustd.agent")
  (global-name "com.apple.TrustEvaluationAgent")
  (global-name "com.apple.system.notification_center")
  (global-name "com.apple.networkd"))
(allow file-read*
  (literal "/private/etc/resolv.conf") (literal "/private/etc/hosts") (literal "/private/etc/services")
  (subpath "/private/etc/ssl")
  (literal "/Library/Preferences/com.apple.networkd.plist")
  (literal "/Library/Preferences/.GlobalPreferences.plist"))
(deny network-outbound (remote ip "localhost:*"))
"""


@functools.lru_cache(maxsize=1)
def _seatbelt_usable() -> bool:
    """True when this process can apply a Seatbelt profile (macOS with ``sandbox-exec``).

    Applying a profile fails when the host removed the tool or when this process already runs
    inside another sandbox, so the answer comes from a real probe instead of a platform check.
    It is cached: the situation does not change while the process lives.
    """
    if sys.platform != "darwin" or not os.access(_SEATBELT_EXEC, os.X_OK):
        return False
    try:
        probe = subprocess.run(
            [_SEATBELT_EXEC, "-p", "(version 1)(allow default)(deny network*)", "/usr/bin/true"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0


def _seatbelt_environment(root: Path, scratch: Path, network: bool = False) -> dict[str, str]:
    """The only environment a macOS sandboxed command gets (the host's is never inherited)."""
    path_parts = [
        str(root / ".venv" / "bin"),
        str(root / "node_modules" / ".bin"),
        str(root / "chat-pwa" / "node_modules" / ".bin"),
    ]
    # Homebrew, then the Command Line Tools: their binaries are the real tools. The ones in
    # /usr/bin (git, python3, make, cc) are shims that need the user's per-user cache directory,
    # which the sandbox does not expose.
    for extra in ("/opt/homebrew/bin", "/usr/local/bin", "/Library/Developer/CommandLineTools/usr/bin"):
        if Path(extra).is_dir():
            path_parts.append(extra)
    path_parts.extend(("/usr/bin", "/bin"))
    env = {
        "HOME": str(scratch / "home"),
        "TMPDIR": str(scratch),
        "PATH": ":".join(path_parts),
        "LANG": "en_US.UTF-8",
        "PYTHONNOUSERSITE": "1",
        **({} if network else {"PIP_NO_INDEX": "1", "npm_config_offline": "true"}),
        # No /etc/gitconfig or /etc/gitattributes inside the sandbox, as on Linux.
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ATTR_NOSYSTEM": "1",
    }
    sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk")
    if sdk.exists():
        env["SDKROOT"] = str(sdk)
    env.update(_git_identity_values(root))
    return env


def _seatbelt_argv(workspace_root: Path, command: str, scratch: Path, network: bool = False) -> list[str] | None:
    """Build a macOS sandbox for a shell command (the Seatbelt twin of bubblewrap; networkless unless ``network``).

    ``scratch`` is a private directory that exists only for this command (the equivalent of
    bubblewrap's private ``/tmp``): ``TMPDIR`` and ``$HOME`` point into it and the caller removes it
    afterwards. The command can write only to the workspace and ``scratch``, read only the
    workspace, ``scratch`` and the operating system's and Homebrew's runtime directories (not the
    user's home, ``/Users``, ``/Applications`` or ``/etc``), and has no network unless ``network`` is set
    (then remote hosts are reachable but the host's loopback is not). Programs cannot
    send Apple Events or reach most system services. ``.git/config`` and ``.git/hooks`` are
    read-only by path, and the ``.git`` directory itself cannot be renamed or deleted: otherwise a
    command could move it aside, edit the config under its new name and move it back.

    Two limits of Seatbelt are handled outside the profile: it protects those paths by name, not by
    inode (see :func:`_git_guard_snapshot`), and it has no PID namespace, so leftover processes are
    cleaned up by :func:`_kill_sandbox_leftovers`. Returns ``None`` where Seatbelt cannot be applied
    (callers fail closed).
    """
    if not _seatbelt_usable():
        return None
    root = workspace_root.resolve()
    scratch = scratch.resolve()
    params: dict[str, Path] = {"WORKSPACE": root, "SCRATCH": scratch}
    for index, protected in enumerate(_git_protected_paths(root)):
        params[f"GITRO{index}"] = protected
    # stat() on every parent of an allowed directory, so realpath/getcwd work without exposing the
    # contents of those parents.
    ancestors: list[Path] = []
    for base in (root, scratch):
        for parent in base.parents:
            if parent != Path("/") and parent not in ancestors:
                ancestors.append(parent)
    for index, parent in enumerate(ancestors):
        params[f"PARENT{index}"] = parent

    profile = [_SEATBELT_PROFILE_BASE]
    if network:
        profile.append(_SEATBELT_NETWORK_RULES)
    if ancestors:
        parents = " ".join(f'(literal (param "PARENT{index}"))' for index in range(len(ancestors)))
        profile.append(f"(allow file-read-metadata {parents})\n")
    protected_names = [name for name in params if name.startswith("GITRO")]
    if protected_names:
        denied = " ".join(f'(subpath (param "{name}"))' for name in protected_names)
        profile.append(f"(deny file-write* {denied})\n")
        git_dir = root / ".git"
        if git_dir.is_dir() and not git_dir.is_symlink():
            params["GITDIR"] = git_dir
            profile.append('(deny file-write-unlink (literal (param "GITDIR")))\n')

    environment = [f"{name}={value}" for name, value in _seatbelt_environment(root, scratch, network).items()]
    argv = ["/usr/bin/env", "-i", *environment, _SEATBELT_EXEC, "-p", "".join(profile)]
    for name, value in params.items():
        argv.extend(("-D", f"{name}={value}"))
    argv.extend(("/bin/sh", "-c", command))
    return argv


@contextlib.contextmanager
def _command_sandbox(root: Path, command: str, network: bool = False) -> Generator[list[str] | None, None, None]:
    """Yield the argv that runs ``command`` isolated, or ``None`` when this host cannot isolate it.

    Linux uses bubblewrap, macOS uses Seatbelt (with a private scratch directory that is deleted
    when the command is done). ``network`` lets the command reach remote hosts; nothing else widens.
    """
    extra: dict[str, Any] = {"network": True} if network else {}
    argv = _bubblewrap_argv(root, command, **extra)
    if argv is not None:
        yield argv
        return
    if not _seatbelt_usable():
        yield None
        return
    scratch = Path(tempfile.mkdtemp(prefix="trinaxai-sandbox-")).resolve()
    try:
        (scratch / "home").mkdir()
        yield _seatbelt_argv(root, command, scratch, **extra)
    finally:
        _kill_sandbox_leftovers(str(scratch))
        shutil.rmtree(scratch, ignore_errors=True)


def _command_sandbox_available() -> bool:
    """Whether the terminal tool has an OS sandbox on this host (no unsandboxed opt-in counted)."""
    return _bubblewrap_argv(Path.cwd(), ":") is not None or _seatbelt_usable()


def shell_sandbox_status() -> tuple[bool, str]:
    """Report whether the Agent's terminal tool can run, and why not if it can't."""
    if _bubblewrap_argv(Path.cwd(), ":") is not None:
        return True, "bubblewrap sandbox available (networkless)"
    if _seatbelt_usable():
        return True, "macOS Seatbelt sandbox available (networkless)"
    if _is_enabled(_UNSANDBOXED_COMMAND_ENV):
        return True, f"UNSANDBOXED opt-in via {_UNSANDBOXED_COMMAND_ENV}"
    if sys.platform == "darwin":
        return False, "terminal tool disabled: macOS 'sandbox-exec' is unavailable or blocked (file tools still work)"
    if not sys.platform.startswith("linux"):
        return (
            False,
            "terminal tool disabled: OS command sandbox exists only on Linux and macOS (file tools still work)",
        )
    return False, "terminal tool disabled: install the 'bubblewrap' package (file tools still work)"


def _run_process(
    argv: list[str], *, cwd: Path, env: dict[str, str] | None = None, kill_group: bool = False
) -> tuple[int, str, str]:
    """Run a command and reliably terminate its complete process group.

    With ``kill_group`` the group is also killed when the command ends normally, so a background
    job it started cannot outlive it."""
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "text": True,
        "errors": "replace",
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if env is not None:
        kwargs["env"] = env
    if os.name == "posix":
        kwargs["start_new_session"] = True
    elif hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    if kill_group and os.name == "posix":
        return _run_process_to_files(argv, kwargs)
    proc = subprocess.Popen(argv, **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=RUN_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        if os.name == "posix" and hasattr(os, "killpg") and hasattr(signal, "SIGKILL"):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        stdout, stderr = proc.communicate()
        raise subprocess.TimeoutExpired(argv, RUN_TIMEOUT_SECONDS, output=stdout, stderr=stderr) from None
    return proc.returncode, stdout or "", stderr or ""


# Output kept from one command; the rest is discarded so a runaway command cannot fill the disk.
_RUN_OUTPUT_READ_BYTES = 2_000_000


def _read_captured(handle: Any) -> str:
    handle.seek(0)
    return handle.read(_RUN_OUTPUT_READ_BYTES).decode("utf-8", errors="replace")


def _run_process_to_files(argv: list[str], kwargs: dict[str, Any]) -> tuple[int, str, str]:
    """Run a command whose whole process group is killed once it ends.

    Output goes to temporary files instead of pipes. With pipes ``communicate`` only returns when
    every holder of the write end has exited, so ``cmd &`` would keep the call blocked for the whole
    timeout even though the command itself finished; here the wait is on the command alone and any
    background job it left behind is killed straight after.
    """
    with tempfile.TemporaryFile() as out_file, tempfile.TemporaryFile() as err_file:
        kwargs = {**kwargs, "text": False, "stdout": out_file, "stderr": err_file}
        proc = subprocess.Popen(argv, **kwargs)
        timed_out = False
        try:
            proc.wait(timeout=RUN_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            if sys.platform != "win32":  # only reached on POSIX (see _run_process); Windows has no process groups
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.wait()
        stdout, stderr = _read_captured(out_file), _read_captured(err_file)
    if timed_out:
        raise subprocess.TimeoutExpired(argv, RUN_TIMEOUT_SECONDS, output=stdout, stderr=stderr)
    return proc.returncode, stdout, stderr


def _run_command(workspace_root: Path, command: str, network: Any = False, allow_network: bool = True, **_: Any) -> str:
    cmd = (command or "").strip()
    if not cmd:
        return "error: empty command"
    wants_network = run_command_uses_network({"command": cmd, "network": network})
    if wants_network and not allow_network:
        return f"error: {NETWORK_HOST_ONLY_MESSAGE}"
    if wants_network and network_mode() == NETWORK_OFF:
        return f"error: {NETWORK_OFF_MESSAGE}"

    root = workspace_root.resolve()
    guard: _GitGuardSnapshot | None = None
    restored: list[str] = []
    unverified = False
    try:
        with _command_sandbox(root, cmd, **({"network": True} if wants_network else {})) as argv:
            sandboxed = argv is not None
            if argv is None:
                if not _is_enabled(_UNSANDBOXED_COMMAND_ENV):
                    return (
                        "error: terminal execution is disabled because this host has no supported "
                        "sandbox. Install bubblewrap on Linux (macOS uses its built-in sandbox-exec), "
                        f"or explicitly set {_UNSANDBOXED_COMMAND_ENV}=1 to accept full user-level host access."
                    )
                # Compatibility escape hatch. It is intentionally explicit and never
                # enabled by the PWA/API. Avoid ``shell=True`` even here so process-tree
                # cleanup remains reliable.
                shell = os.environ.get("SHELL") or ("cmd.exe" if os.name == "nt" else "/bin/sh")
                flag = "/c" if os.name == "nt" else "-lc"
                argv = [shell, flag, cmd]
            else:
                try:
                    guard = _git_guard_snapshot(root)
                except _GitGuardError as exc:
                    return f"error: refusing to run: {exc}"
                except OSError as exc:
                    return f"error: cannot protect the git metadata before running: {exc}"
            try:
                returncode, stdout, stderr = _run_process(argv, cwd=root, kill_group=sandboxed)
            except subprocess.TimeoutExpired:
                return f"error: command timed out after {RUN_TIMEOUT_SECONDS}s: {cmd}"
            except OSError as exc:
                return f"error: cannot run command: {exc}"
    finally:
        # Runs once the sandbox is gone and its leftover processes are killed. A restored file is a
        # fresh inode: a process that still slipped past the kill and holds the old one (or a hard
        # link to it) writes to an inode git no longer reads, and writing by name is denied by the
        # profile, so what is restored now stays restored.
        if guard is not None:
            try:
                restored = _git_guard_restore(guard)
            except OSError:
                unverified = True
    out = stdout + (("\n[stderr]\n" + stderr) if stderr else "")
    if restored:
        out += (
            "\n[warning: the command changed protected git metadata ("
            + ", ".join(restored)
            + "); it was restored. Edit .git/config and .git/hooks yourself, outside the agent.]"
        )
    if unverified:
        out += (
            "\n[warning: the protected git metadata could not be verified or restored (.git was "
            "replaced or is unreadable). Check .git/config and .git/hooks before running git here.]"
        )
    mode = f"sandboxed, network={'on' if wants_network else 'off'}"
    status = f"[exit {returncode}; {mode if sandboxed else 'UNSANDBOXED opt-in'}]"
    return _truncate(f"{status}\n{out}".strip()) or status


# ------------------------------------------------------------------- git tool

_NO_HOOKS_DIR: str | None = None


def _no_hooks_dir() -> str:
    """An empty directory used as ``core.hooksPath`` so no hook ever runs."""
    global _NO_HOOKS_DIR
    if _NO_HOOKS_DIR is None or not os.path.isdir(_NO_HOOKS_DIR):
        _NO_HOOKS_DIR = tempfile.mkdtemp(prefix="trinaxai-no-hooks-")
    return _NO_HOOKS_DIR


def _git_run(executable: str, args: tuple[str, ...], root: Path) -> tuple[int, str, str]:
    argv = git_argv(executable, args, hooks_dir=_no_hooks_dir(), hooks=hooks_enabled())
    return _run_process(argv, cwd=root, env=git_env(dict(os.environ)))


def _git_toplevel(executable: str, root: Path) -> Path | None:
    try:
        code, out, _ = _git_run(executable, ("rev-parse", "--show-toplevel"), root)
    except (OSError, subprocess.SubprocessError):
        return None
    if code != 0 or not out.strip():
        return None
    return Path(out.strip().splitlines()[0]).resolve()


def _git_failure_hint(args: Sequence[str], returncode: int, output: str) -> str:
    """Tell the model how to recover from the one git mistake small models repeat.

    Seen with a real model in the CLI, over HTTP and in the web app: ``commit`` before
    ``add``. Without the hint the model has to guess why git said "no changes added".
    """
    if returncode == 0 or not args or args[0] != "commit":
        return ""
    lowered = output.lower()
    if "nothing to commit" in lowered and "working tree clean" in lowered:
        return "There is nothing to commit: the working tree is clean."
    if "no changes added to commit" in lowered or "changes not staged for commit" in lowered:
        return "Nothing is staged. Stage the files first with the git tool (add <file>), or use commit -a for tracked files."
    return ""


def _git(workspace_root: Path, args: Any = None, command: Any = None, allow_network: bool = True, **_: Any) -> str:
    """Run git on the host (outside the command sandbox) for one validated call."""
    try:
        parsed = classify_git(args if args is not None else command)
    except GitUsageError as exc:
        return f"error: {exc}"
    if parsed.kind == NETWORK and network_mode() == NETWORK_OFF:
        return NETWORK_OFF_MESSAGE
    if parsed.kind == NETWORK and not allow_network:
        return (
            "error: git commands that contact a remote (push, pull, fetch) can only run from the "
            "computer that hosts TrinaxAI, not from a paired device."
        )
    executable = shutil.which("git")
    if executable is None:
        return "error: git is not installed on this computer."
    root = workspace_root.resolve()
    for name in parsed.files:
        _resolve_in_workspace(root, name)
    if parsed.subcommand != "init":
        top = _git_toplevel(executable, root)
        if top is None:
            return "error: this workspace folder is not a git repository (use git init first)."
        if top != root:
            return (
                f"error: git only runs when the workspace folder is the repository root, but the repository "
                f"root is {top}. Choose that folder as the workspace."
            )
    try:
        returncode, stdout, stderr = _git_run(executable, parsed.args, root)
    except subprocess.TimeoutExpired:
        return f"error: git timed out after {RUN_TIMEOUT_SECONDS}s: git {' '.join(parsed.args)}"
    except OSError as exc:
        return f"error: cannot run git: {exc}"
    out = stdout + (("\n[stderr]\n" + stderr) if stderr else "")
    hint = _git_failure_hint(parsed.args, returncode, out)
    if hint:
        out += f"\n[hint] {hint}"
    status = f"[exit {returncode}; git on this computer, outside the sandbox]"
    return _truncate(f"{status}\n{out}".strip()) or status


# ------------------------------------------------------------------ tool table


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., str]
    dangerous: bool
    external: bool = False
    # Returns an error message when the call can never succeed. The engine reports
    # it to the model right away instead of asking the user to approve a call that
    # is certain to fail.
    precheck: Callable[[dict[str, Any]], str | None] | None = None
    # Like ``precheck`` but may look at the workspace (for example the state of a git
    # repository), so it can also spare the user a prompt for a call that is certain to fail.
    state_check: Callable[[Path, dict[str, Any]], str | None] | None = None
    # A network tool always reaches out to the internet. It needs the user's approval like any other
    # dangerous tool, and UIs label it so the user knows what they are allowing.
    network: bool = False

    def schema(self) -> dict[str, Any]:
        """Return the Ollama/OpenAI-style function schema for this tool."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def tool_uses_network(tool: Tool, arguments: dict[str, Any]) -> bool:
    """Whether this call reaches the internet: a web tool, or a command that asks for / needs network.

    ``git`` is not counted: it has its own remote gate and prompt. UIs use this to label approvals.
    """
    if getattr(tool, "network", False):
        return True
    return tool.name == "run_command" and run_command_uses_network(arguments)


# Names a model must never be able to set: they carry host-side restrictions, not tool input.
RESERVED_ARGUMENT_NAMES = frozenset({"allow_network", "allow_git_network"})


def declared_arguments(tool: Tool, arguments: dict[str, Any]) -> dict[str, Any]:
    """The model-supplied arguments the tool's schema declares, minus reserved and ``_``-prefixed names.

    A model must not reach handler keywords the host bound for it (``allow_network=False``), so every
    other key is dropped before the approval prompt, the checks and the handler see the call.
    """
    properties = (getattr(tool, "parameters", None) or {}).get("properties")
    declared = set(properties) if isinstance(properties, dict) else set()
    return {
        key: value
        for key, value in arguments.items()
        if key in declared and key not in RESERVED_ARGUMENT_NAMES and not str(key).startswith("_")
    }


def restrict_handler(handler: Callable[..., str], **forced: Any) -> Callable[..., str]:
    """Wrap ``handler`` so ``forced`` keywords win over whatever the call passes (defense in depth)."""

    @functools.wraps(handler)
    def restricted(workspace_root: Path, *args: Any, **kwargs: Any) -> str:
        return handler(workspace_root, *args, **{**kwargs, **forced})

    return restricted


def with_search_provider(tool: Tool, provider: web_helpers.SearchProvider) -> Tool:
    """A copy of the ``web_search`` tool that searches through ``provider`` (``(query, limit) -> results``)."""
    return replace(tool, handler=functools.partial(tool.handler, search_provider=provider))


def _network_refusal(arguments: dict[str, Any], *, needs_network: bool) -> str | None:
    return NETWORK_OFF_MESSAGE if needs_network and network_mode() == NETWORK_OFF else None


_QUERY_TOO_LONG = f"The query is longer than {web_helpers.SEARCH_MAX_QUERY_CHARS} characters; shorten it."


def _precheck_web_search(arguments: dict[str, Any]) -> str | None:
    refusal = _network_refusal(arguments, needs_network=True)
    if refusal:
        return refusal
    query = str(arguments.get("query") or "")
    if not query.strip():
        return "The query must not be empty."
    return _QUERY_TOO_LONG if len(query) > web_helpers.SEARCH_MAX_QUERY_CHARS else None


def _precheck_web_fetch(arguments: dict[str, Any]) -> str | None:
    refusal = _network_refusal(arguments, needs_network=True)
    if refusal:
        return refusal
    try:
        web_helpers.parse_http_url(str(arguments.get("url") or ""))
    except web_helpers.WebFetchError as exc:
        return str(exc)
    return None


def _precheck_run_command(arguments: dict[str, Any]) -> str | None:
    return _network_refusal(arguments, needs_network=run_command_uses_network(arguments))


def _precheck_git(arguments: dict[str, Any]) -> str | None:
    try:
        parsed = classify_git(git_input(arguments))
    except GitUsageError as exc:
        return str(exc)
    if parsed.kind == NETWORK and network_mode() == NETWORK_OFF:
        return NETWORK_OFF_MESSAGE
    return None


_PLAIN_COMMIT_FLAGS = frozenset({"-q", "--quiet", "-s", "--signoff", "-n", "--no-verify", "--no-gpg-sign"})
# A commit that concludes a merge, cherry-pick, revert or rebase can be valid with an empty index.
_OPERATION_MARKERS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


def _is_plain_commit(args: Sequence[str]) -> bool:
    """True only for ``commit -m <message>`` with harmless flags.

    Anything else (-a, --amend, --allow-empty, -F, pathspecs, combined short flags ...) can
    commit without a staged change, so it is left to git to judge.
    """
    if not args or args[0] != "commit":
        return False
    rest = list(args[1:])
    has_message = False
    index = 0
    while index < len(rest):
        token = rest[index]
        if token in ("-m", "--message"):
            if index + 1 >= len(rest):
                return False
            has_message = True
            index += 2
        elif token.startswith("--message="):
            has_message = True
            index += 1
        elif token in _PLAIN_COMMIT_FLAGS:
            index += 1
        else:
            return False
    return has_message


def _git_state_check(root: Path, arguments: dict[str, Any]) -> str | None:
    """Refuse a plain ``git commit`` when nothing is staged, before asking the user.

    With a real model the first commit fails for this reason in nearly every run; approving
    it only to read "no changes added to commit" wastes the user's click and a round trip.
    Any doubt (not a repository, git failing, an operation in progress) returns None and
    lets the normal flow run.
    """
    try:
        parsed = classify_git(git_input(arguments))
    except GitUsageError:
        return None  # the precheck reports usage problems
    if not _is_plain_commit(parsed.args):
        return None
    executable = shutil.which("git")
    if executable is None:
        return None
    try:
        top = _git_toplevel(executable, root)
        if top is None or top != root.resolve():
            return None
        code, out, _ = _git_run(executable, ("rev-parse", "--git-dir"), root)
        if code != 0 or not out.strip():
            return None
        git_dir = (root / out.strip().splitlines()[0]).resolve()
        if any((git_dir / marker).exists() for marker in _OPERATION_MARKERS):
            return None
        code, _, _ = _git_run(executable, ("diff", "--cached", "--quiet"), root)
    except (OSError, subprocess.SubprocessError):
        return None
    if code == 0:  # exit 1 means there are staged changes; anything else is an error to ignore
        return "nothing is staged, so this commit would fail. Stage the files first with the git tool (add <file>), or use commit -a for tracked files."
    return None


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return default if number == 0 else max(low, min(number, high))


def _web_search(
    workspace_root: Path,
    query: Any = "",
    max_results: Any = None,
    search_provider: web_helpers.SearchProvider | None = None,
    **_: Any,
) -> str:
    """Search the web through the injected provider (or the process-wide default)."""
    del workspace_root
    if network_mode() == NETWORK_OFF:
        return format_tool_failure("web_search", NETWORK_OFF_MESSAGE)
    text = " ".join(str(query or "").split())
    if not text:
        return format_tool_failure("web_search", "The query must not be empty.")
    if len(str(query)) > web_helpers.SEARCH_MAX_QUERY_CHARS:
        return format_tool_failure("web_search", _QUERY_TOO_LONG)
    provider = search_provider or web_helpers.default_search_provider()
    if provider is None:
        return format_tool_failure("web_search", "No web search provider is configured for this agent.")
    limit = _bounded_int(max_results, web_helpers.SEARCH_DEFAULT_RESULTS, 1, web_helpers.SEARCH_MAX_RESULTS)
    try:
        results, name = web_helpers.search_results(provider, text, limit)
    except Exception as exc:  # noqa: BLE001 - a provider failure must not crash the loop
        return format_tool_failure("web_search", exc)
    return web_helpers.format_search_results(text, results, name)


def _web_fetch(workspace_root: Path, url: Any = "", max_chars: Any = None, **_: Any) -> str:
    """Read one public web page as text (SSRF-guarded, bounded in time and size)."""
    del workspace_root
    if network_mode() == NETWORK_OFF:
        return format_tool_failure("web_fetch", NETWORK_OFF_MESSAGE)
    address = str(url or "").strip()
    if not address:
        return format_tool_failure("web_fetch", "The URL must not be empty.")
    limit = _bounded_int(max_chars, web_helpers.FETCH_DEFAULT_CHARS, 500, web_helpers.FETCH_MAX_CHARS)
    try:
        page = web_helpers.fetch_url(address, max_chars=limit)
    except web_helpers.WebFetchError as exc:
        return format_tool_failure("web_fetch", exc)
    return web_helpers.format_fetch_result(page)


def _string_param(desc: str) -> dict[str, Any]:
    return {"type": "string", "description": desc}


DEFAULT_TOOLS: tuple[Tool, ...] = (
    Tool(
        name="read_file",
        description=(
            "Read a file inside the workspace. Text files return line-numbered content; "
            "documents (PDF, Word .docx/.doc, PowerPoint, Excel, ODF, RTF, EPUB) return extracted text."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": _string_param("File path relative to the workspace root."),
                "offset": {"type": "integer", "description": "0-based first line to read (optional)."},
                "limit": {"type": "integer", "description": "Max number of lines to read (optional, 0 = all)."},
            },
            "required": ["path"],
        },
        handler=_read_file,
        dangerous=False,
    ),
    Tool(
        name="write_file",
        description="Create or overwrite a file with the given content. Overwrites without warning.",
        parameters={
            "type": "object",
            "properties": {
                "path": _string_param("File path relative to the workspace root."),
                "content": _string_param("Full file content to write."),
            },
            "required": ["path", "content"],
        },
        handler=_write_file,
        dangerous=True,
    ),
    Tool(
        name="edit_file",
        description="Replace an exact unique string in a file. 'old' must match once, verbatim.",
        parameters={
            "type": "object",
            "properties": {
                "path": _string_param("File path relative to the workspace root."),
                "old": _string_param("Exact existing text to replace (must be unique in the file)."),
                "new": _string_param("Replacement text."),
            },
            "required": ["path", "old", "new"],
        },
        handler=_edit_file,
        dangerous=True,
    ),
    Tool(
        name="list_dir",
        description="List the entries of a directory inside the workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": _string_param("Directory path relative to the workspace root (default: '.')."),
            },
            "required": [],
        },
        handler=_list_dir,
        dangerous=False,
    ),
    Tool(
        name="glob",
        description="Find files whose path or name matches a glob pattern (e.g. '**/*.py', 'src/*.ts').",
        parameters={
            "type": "object",
            "properties": {
                "pattern": _string_param("Glob pattern to match against relative paths and file names."),
            },
            "required": ["pattern"],
        },
        handler=_glob,
        dangerous=False,
    ),
    Tool(
        name="grep",
        description="Search for a literal substring across files in the workspace. Returns file:line:match.",
        parameters={
            "type": "object",
            "properties": {
                "pattern": _string_param("Literal substring to search for."),
                "path": _string_param("File or directory to search in (default: '.')."),
            },
            "required": ["pattern"],
        },
        handler=_grep,
        dangerous=False,
    ),
    Tool(
        name="run_command",
        description=(
            "Run a command in an OS sandbox containing only the workspace and read-only runtime binaries. "
            "By default it has no network. Commands that install packages (npm, pnpm, yarn, bun, pip, uv, "
            "brew, cargo, go, gem) or download (curl, wget, git clone/fetch/pull/push, gh, docker pull) get "
            "network access automatically; for anything else that needs the internet pass network=true. "
            "Network commands run in the same filesystem sandbox, and need the user's approval for the network access. "
            "Refuses to run if supported isolation is unavailable."
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": _string_param("Shell command to execute."),
                "network": {
                    "type": "boolean",
                    "description": "Set true when the command must reach the internet (the user is asked to approve).",
                },
            },
            "required": ["command"],
        },
        handler=_run_command,
        dangerous=True,
        precheck=_precheck_run_command,
    ),
    Tool(
        name="web_search",
        description=(
            "Search the public web and get a list of titles, URLs and snippets. Use it for current facts, "
            "documentation, error messages and package names. Needs the user's approval (network access). "
            "Follow up with web_fetch to read a result."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": _string_param("What to search for."),
                "max_results": {
                    "type": "integer",
                    "description": "How many results to return (default 5, at most 10).",
                },
            },
            "required": ["query"],
        },
        handler=_web_search,
        dangerous=True,
        external=True,
        network=True,
        precheck=_precheck_web_search,
    ),
    Tool(
        name="web_fetch",
        description=(
            "Download one public http(s) web page and return it as readable text. Local and private network "
            "addresses are refused. Needs the user's approval (network access)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "url": _string_param("The http:// or https:// address to read."),
                "max_chars": {"type": "integer", "description": "Maximum characters to return (default 20000)."},
            },
            "required": ["url"],
        },
        handler=_web_fetch,
        dangerous=True,
        external=True,
        network=True,
        precheck=_precheck_web_fetch,
    ),
    Tool(
        name="git",
        description=(
            "Run a git command on this computer with the user's own git setup, outside the command sandbox. "
            "Use it for status, diff, log, add, commit, branch, switch, merge, push, pull and fetch whenever the "
            "user asks. Pass the subcommand and its options as a list, for example "
            '["commit", "-m", "Fix the parser"]; always give commit messages with -m. '
            "Reading commands run freely; changing commands and anything that contacts a remote ask the user first. "
            "Hooks, aliases, global options (-c, -C) and options that run programs are not available."
        ),
        parameters={
            "type": "object",
            "properties": {
                "args": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Git subcommand followed by its options, e.g. ["status", "--short"].',
                },
            },
            "required": ["args"],
        },
        handler=_git,
        dangerous=True,
        precheck=_precheck_git,
        state_check=_git_state_check,
    ),
)


def build_tool_map(tools: tuple[Tool, ...] = DEFAULT_TOOLS) -> dict[str, Tool]:
    return {tool.name: tool for tool in tools}
