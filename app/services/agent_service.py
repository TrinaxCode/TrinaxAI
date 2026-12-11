"""Agentic assistant service — file/shell tool-use over a workspace via SSE.

Wraps :class:`trinaxai_agent.AgentEngine` behind an HTTP/SSE API so the PWA
can drive the same agent the CLI uses. Two endpoints cooperate:

* ``POST /v1/agent`` opens an ``text/event-stream``. The engine runs on a worker
  thread and pushes events (``tool_start``, ``tool_result``, ``token``,
  ``approval_request``, ``done``, ``error``) onto a queue that the SSE generator
  drains to the browser.
* ``POST /v1/agent/approve`` resolves a pending dangerous action. When the engine
  hits a dangerous tool it emits ``approval_request`` and blocks on a
  ``threading.Event``; this endpoint sets the decision and unblocks it.

Sessions live in an in-memory registry keyed by a per-stream id. They are
short-lived (one turn) and cleaned up when the stream ends. Requested workspace
paths must be inside an operator-registered root. File tools enforce that root;
terminal commands run in the OS sandbox from ``agent.tools`` and fail closed
when the platform cannot provide it. Dangerous tools still require interactive
approval over HTTP unless the separately gated localhost-only yolo policy is on.
"""

from __future__ import annotations

# ruff: noqa: F405
import dataclasses
import queue
import shlex
import shutil
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import Body

from app.schemas import AgentCancelRequest
from app.security.admin_auth import _device_token, authorize_scope, proxy_secret_file
from app.security.device_auth import credential_files
from trinaxai.errors import ErrorCategory, classify_error
from trinaxai_agent import (  # noqa: E402
    DEFAULT_TOOLS,
    AgentEngine,
    Tool,
    build_tool_map,
    format_tool_failure,
    network_mode,
    tool_uses_network,
    with_search_provider,
)
from trinaxai_agent.engine import AgentCancelled  # noqa: E402
from trinaxai_agent.git_tool import READ as _GIT_READ  # noqa: E402
from trinaxai_agent.git_tool import git_input, git_risk  # noqa: E402
from trinaxai_agent.tools import (  # noqa: E402
    NETWORK_HOST_REACH_NOTE,
    NETWORK_OFF_MESSAGE,
    _command_sandbox_available,
    network_commands_reach_local_services,
    restrict_handler,
)
from trinaxai_agent.web import SEARCH_MAX_QUERY_CHARS, redact_url  # noqa: E402

from .app_state_service import _read_app_state
from .shared_runtime import (
    LOG,
    AgentApprovalRequest,
    AgentRequest,
    HTTPException,
    Request,
    ResearchRequest,
    StreamingResponse,
    _authorize_system,
    _client_host,
    _collection_scope,
    _inference_process_lock,
    _is_local_client,
    _model_slots,
    _public_rel_path,
    _read_collections_unlocked,
    _retriever_for_collections,
    config,
    enforce_rate_limit,
    json,
    os,
    state,
    time,
)

# Pending agent streams. Each entry owns a queue (engine → SSE) and a dict of
# in-flight approval events (approval_id → {"event", "approved"}).
_SESSIONS: dict[str, dict] = {}
_SESSIONS_LOCK = threading.Lock()

# How long the engine waits for a browser approval before auto-denying, so a
# closed tab never wedges a worker thread forever.
_APPROVAL_TIMEOUT_SECONDS = 300
_AGENT_MAX_SECONDS = config._env_float("TRINAXAI_AGENT_TIMEOUT", 600.0, minimum=30.0, maximum=3600.0)
_AGENT_STALL_SECONDS = config._env_float("TRINAXAI_AGENT_STALL_TIMEOUT", 120.0, minimum=15.0, maximum=600.0)
_AGENT_WORKSPACE_KEY = "tc-agent-workspace"
_AGENT_STATUS_INTERVAL_SECONDS = 3.0
_AGENT_EVENT_RESULT_CHARS = 2500
_AGENT_QUEUE_MAXSIZE = config._env_int("TRINAXAI_AGENT_QUEUE_MAXSIZE", 128, minimum=4, maximum=4096)
_AGENT_QUEUE_PUT_TIMEOUT_SECONDS = config._env_float(
    "TRINAXAI_AGENT_QUEUE_PUT_TIMEOUT", 0.25, minimum=0.01, maximum=5.0
)


def shutdown_runtime() -> None:
    """Cancel active agent sessions before the API process exits."""
    with _SESSIONS_LOCK:
        session_ids = list(_SESSIONS)
    for session_id in session_ids:
        _drop_session(session_id)


@contextmanager
def _agent_inference_slot():
    """Reserve inference only around each Ollama call, not tool approval waits."""
    with _model_slots:
        with _inference_process_lock():
            yield


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _sse_done() -> str:
    return "data: [DONE]\n\n"


def _configured_workspace_roots(*, include_home: bool = False) -> tuple[Path, ...]:
    """Return canonical roots the HTTP agent is allowed to enter.

    ``TRINAXAI_AGENT_WORKSPACE_ROOTS`` is a platform-path-separator-delimited
    allowlist.  When omitted, the configured indexing roots are used, with the
    repository itself as a safe fallback, and ``include_home`` (the host's own
    session, never a paired device) also opens the user's home directory so a
    project can live anywhere the user keeps their work.  Filesystem roots are
    never accepted as agent roots.
    """
    configured = os.getenv("TRINAXAI_AGENT_WORKSPACE_ROOTS", "").strip()
    if configured:
        candidates = [item.strip() for item in configured.split(os.pathsep) if item.strip()]
    else:
        candidates = [str(item) for item in getattr(config, "PROJECTS_DIRS", ())]
        candidates.append(str(config.BASE_DIR))
        if include_home:
            candidates.append(str(Path.home()))

    roots: list[Path] = []
    for candidate in candidates:
        try:
            root = Path(candidate).expanduser().resolve()
        except OSError:
            continue
        if not root.is_dir() or root == Path(root.anchor):
            continue
        if root not in roots:
            roots.append(root)
    if not roots:
        fallback = Path(config.BASE_DIR).resolve()
        if fallback.is_dir() and fallback != Path(fallback.anchor):
            roots.append(fallback)
    return tuple(roots)


def _workspace_is_allowed(path: Path, roots: tuple[Path, ...] | None = None) -> bool:
    allowed_roots = roots or _configured_workspace_roots()
    return any(path == root or root in path.parents for root in allowed_roots)


def _is_broad_workspace(path: Path) -> bool:
    path = path.resolve()
    home = Path.home().resolve()
    documents = (home / "Documents").resolve()
    return path in {home, documents}


def _default_workspace(roots: tuple[Path, ...]) -> Path:
    base = Path(config.BASE_DIR).expanduser().resolve()
    if _workspace_is_allowed(base, roots) and not _is_broad_workspace(base):
        return base
    candidates = [root for root in roots if not _is_broad_workspace(root)]
    if candidates:
        return min(candidates, key=lambda root: (len(root.parts), str(root)))
    raise HTTPException(
        status_code=503,
        detail="No narrow agent project root is configured; choose a project folder explicitly.",
    )


def _protected_state_paths() -> tuple[Path, ...]:
    """TrinaxAI's own install, index and credential locations.

    They hold ``.env``, the device registry and the HMAC secrets, so a paired
    device must never read or write them through the Agent, whatever roots the
    host configured for itself.
    """
    candidates: list[Any] = [config.BASE_DIR, config.PERSIST_DIR, config.LOCAL_SOURCES_DIR]
    candidates += [file.parent for file in (*credential_files(), proxy_secret_file())]
    paths: list[Path] = []
    for candidate in candidates:
        try:
            resolved = Path(candidate).expanduser().resolve()
        except (OSError, RuntimeError, TypeError):
            continue
        if resolved not in paths:
            paths.append(resolved)
    return tuple(paths)


def _is_device_request(request: Request) -> bool:
    identity = getattr(getattr(request, "state", None), "trinaxai_identity", None)
    return isinstance(identity, dict) and identity.get("kind") == "device"


def _inside_protected(path: Path) -> bool:
    return any(path == protected or protected in path.parents for protected in _protected_state_paths())


def _contains_protected(path: Path) -> bool:
    return any(path in protected.parents for protected in _protected_state_paths())


def _device_safe_default(roots: tuple[Path, ...]) -> Path:
    candidates = [
        root
        for root in roots
        if not _is_broad_workspace(root) and not _inside_protected(root) and not _contains_protected(root)
    ]
    if candidates:
        return min(candidates, key=lambda root: (len(root.parts), str(root)))
    raise HTTPException(
        status_code=403,
        detail="No project folder is available to this device. Ask the host to set TRINAXAI_AGENT_WORKSPACE_ROOTS.",
    )


def _device_browse_home(roots: tuple[Path, ...]) -> Path:
    """Where a device's folder picker starts: a safe root, else a root it can only navigate."""
    try:
        return _device_safe_default(roots)
    except HTTPException:
        navigable = [root for root in roots if not _is_broad_workspace(root) and not _inside_protected(root)]
        if navigable:
            return min(navigable, key=lambda root: (len(root.parts), str(root)))
        raise


def _confine_device_workspace(workspace: Path, request: Request, *, explicit: bool) -> Path:
    """Keep a paired device's workspace disjoint from TrinaxAI's own files."""
    if not _is_device_request(request):
        return workspace
    if not _inside_protected(workspace) and not _contains_protected(workspace):
        return workspace
    if not explicit:
        return _device_safe_default(_configured_workspace_roots())
    raise HTTPException(
        status_code=403,
        detail="This device cannot use a workspace that contains TrinaxAI's own files. Pick a project folder.",
    )


def _workspace_roots_for(request: Request) -> tuple[Path, ...]:
    """Roots this caller may enter: the host also gets its home folder, a paired device never does."""
    return _configured_workspace_roots(include_home=not _is_device_request(request))


def _resolve_workspace(requested: str | None, roots: tuple[Path, ...] | None = None) -> Path:
    """Resolve a requested workspace without defaulting to a broad user folder."""
    roots = roots if roots is not None else _configured_workspace_roots()
    if not roots:
        raise HTTPException(status_code=503, detail="No agent workspace root is configured.")
    explicit = bool((requested or "").strip())
    candidate = (requested or "").strip()
    if not candidate:
        try:
            with state.app_state_lock:
                candidate = _read_app_state().get(_AGENT_WORKSPACE_KEY, "").strip()
        except Exception:
            candidate = ""
        explicit = False
    if not candidate:
        return _default_workspace(roots)
    path = Path(candidate).expanduser()
    if not path.is_dir():
        if not explicit:
            return _default_workspace(roots)
        raise HTTPException(status_code=400, detail=f"Workspace is not a directory: {path}")
    try:
        resolved = path.resolve()
    except OSError as exc:
        if not explicit:
            return _default_workspace(roots)
        raise HTTPException(status_code=400, detail=f"Invalid workspace: {path}") from exc
    if not _workspace_is_allowed(resolved, roots):
        if not explicit:
            return _default_workspace(roots)
        raise HTTPException(
            status_code=403,
            detail="Workspace is outside TRINAXAI_AGENT_WORKSPACE_ROOTS.",
        )
    if not explicit and _is_broad_workspace(resolved):
        return _default_workspace(roots)
    return resolved


def _http_yolo_enabled() -> bool:
    return os.getenv("TRINAXAI_AGENT_HTTP_YOLO", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _authorize_http_yolo(req: AgentRequest, request: Request) -> None:
    if not req.yolo:
        return
    if _is_device_request(request) or _device_token(request):
        raise HTTPException(
            status_code=403,
            detail="HTTP yolo mode is not available to paired device credentials.",
        )
    authorize_scope(request, "agent_yolo")
    if not _http_yolo_enabled():
        raise HTTPException(
            status_code=403,
            detail="HTTP yolo mode is disabled. Dangerous tools require explicit approval.",
        )
    if not _is_local_client(_client_host(request)):
        raise HTTPException(
            status_code=403,
            detail="HTTP yolo mode is restricted to the real localhost transport.",
        )


def _resolve_model(requested: str | None, messages: list[dict] | None = None) -> str:
    """Resolve an explicit model or use TrinaxAI's shared multimodel router."""
    selected = (requested or "").strip()
    if (not selected or selected.lower() == "auto") and messages:
        try:
            selected = config.route_model_for_messages(messages)
        except Exception:  # noqa: BLE001 - preserve the safe configured fallback
            LOG.debug("Agent model auto-routing failed; using the profile code model", exc_info=True)
    if not selected:
        selected = config.MODEL_CODE
    if selected.lower().startswith("qwen2.5-coder:"):
        fallback = config.MODEL_GENERAL
        LOG.info("Agent router replaced incompatible model %s with %s", selected, fallback)
        return fallback
    return selected


def _agent_num_ctx() -> int:
    """Context window for the agent.

    Tool use accumulates file reads and command output, so the agent needs a
    roomier window than plain chat or it silently overflows and small models
    degrade into one-word junk. We take the larger of the configured RAG window
    and a sane floor, capped so CPU-only boxes stay responsive.
    """
    configured = int(getattr(config, "NUM_CTX", 8192) or 8192)
    # Env override wins for power users who know their RAM budget.
    try:
        override = int(os.getenv("TRINAXAI_AGENT_NUM_CTX", "0") or "0")
    except ValueError:
        override = 0
    if override > 0:
        return max(2048, min(override, 131072))
    # The default system prompt plus tool schemas fit in 4K. Starting every
    # small-model turn at 8K roughly doubles prompt evaluation cost on CPU;
    # history trimming already protects longer sessions from overflow.
    return max(4096, min(configured, 16384))


def _identity_key(request: Request) -> tuple[str, str]:
    identity = getattr(request.state, "trinaxai_identity", {}) or {}
    kind = str(identity.get("kind") or "unknown")
    identifier = str(identity.get("id") or kind)
    return kind, identifier


def _register_session(identity_key: tuple[str, str] = ("local", "local")) -> tuple[str, dict]:
    session_id = uuid.uuid4().hex
    session = {
        "queue": queue.Queue(maxsize=_AGENT_QUEUE_MAXSIZE),
        "queue_lock": threading.Lock(),
        "session_id": session_id,
        "terminal_event": None,
        "sentinel_queued": False,
        "queue_backpressure": False,
        "approvals": {},
        "approvals_lock": threading.Lock(),
        "closed": False,
        "cancelled": threading.Event(),
        "identity_key": identity_key,
        "started_at": time.monotonic(),
        "last_activity": time.monotonic(),
        "current_tool": None,
        "inference_active": False,
        "steps": 0,
    }
    with _SESSIONS_LOCK:
        _SESSIONS[session_id] = session
    return session_id, session


def _approval_lock(session: dict):
    """Return the lock protecting a session's approval registry.

    The fallback keeps small direct unit-test sessions compatible with the
    runtime registry while all real sessions create the lock up front.
    """
    return session.setdefault("approvals_lock", threading.Lock())


def _queue_lock(session: dict):
    return session.setdefault("queue_lock", threading.Lock())


def _cancel_session(session: dict, *, close: bool = False) -> None:
    with _approval_lock(session):
        if close:
            session["closed"] = True
        cancelled = session.get("cancelled")
        if cancelled is not None:
            cancelled.set()
        for pending in tuple(session.get("approvals", {}).values()):
            pending["approved"] = False
            pending["event"].set()
    engine = session.get("engine")
    if engine is not None:
        engine.cancel()


def _remove_session(session: dict) -> None:
    session_id = session.get("session_id")
    if not session_id:
        return
    with _SESSIONS_LOCK:
        if _SESSIONS.get(session_id) is session:
            _SESSIONS.pop(session_id, None)


def _drop_session(session_id: str) -> None:
    with _SESSIONS_LOCK:
        session = _SESSIONS.pop(session_id, None)
    if session:
        _cancel_session(session, close=True)


def _is_terminal_event(event: object) -> bool:
    return isinstance(event, dict) and event.get("type") in {"done", "error"}


def _discard_queued(q: object) -> object | None:
    """Drop buffered events, retaining a queued terminal event when present."""
    # ponytail: overflow drops progress to reserve a terminal event; durable
    # replay needs a broker or per-client store, outside this in-memory stream.
    retained = None
    get_nowait = getattr(q, "get_nowait", None)
    if get_nowait is None:
        return retained
    while True:
        try:
            item = get_nowait()
        except queue.Empty:
            break
        if retained is None and _is_terminal_event(item):
            retained = item
        task_done = getattr(q, "task_done", None)
        if task_done is not None:
            task_done()
    return retained


def _queue_terminal(session: dict, event: object) -> bool:
    """Enqueue a terminal event with priority over buffered progress events."""
    q = session["queue"]
    with _queue_lock(session):
        if event is None:
            if session.get("sentinel_queued"):
                return False
            try:
                q.put_nowait(None)
            except (AttributeError, queue.Full):
                retained = _discard_queued(q)
                if retained is not None:
                    try:
                        q.put_nowait(retained)
                    except (AttributeError, queue.Full):
                        q.put(retained)
                try:
                    q.put_nowait(None)
                except AttributeError:
                    q.put(None)
                except queue.Full:
                    # A tiny test queue may have room for the terminal event
                    # but not a second sentinel. The stream exits on terminal
                    # events, so keeping the terminal is the safe choice.
                    return True
            session["sentinel_queued"] = True
            return True

        if session.get("terminal_event") is not None:
            return False
        if session.get("closed") and not session.get("queue_backpressure"):
            return False
        retained = None
        try:
            q.put_nowait(event)
        except (AttributeError, queue.Full):
            retained = _discard_queued(q)
            if retained is not None:
                event = retained
            try:
                q.put_nowait(event)
            except AttributeError:
                q.put(event)
        session["terminal_event"] = event
        return True


def _queue_backpressure_event() -> dict:
    info = classify_error(
        "Agent SSE event queue is full; the client is not consuming the stream.",
        category=ErrorCategory.RESOURCE_EXHAUSTED,
    )
    return {
        "type": "error",
        "error": format_tool_failure("agent", "The SSE client stopped consuming events."),
        **info.to_client_dict(),
        "recoverable": True,
        "finish_reason": "error",
        "completion_status": "error",
    }


def _queue_event(session: dict, event: object, *, terminal: bool = False) -> bool:
    if terminal:
        return _queue_terminal(session, event)
    cancelled = session.get("cancelled")
    if session.get("closed") or (cancelled is not None and cancelled.is_set()):
        return False
    q = session["queue"]
    try:
        with _queue_lock(session):
            q.put(event, timeout=_AGENT_QUEUE_PUT_TIMEOUT_SECONDS)
        return True
    except (AttributeError, TypeError):
        # Small direct unit-test sessions may use a queue-compatible stub.
        q.put(event)
        return True
    except queue.Full:
        session["queue_backpressure"] = True
        _cancel_session(session, close=True)
        _remove_session(session)
        _queue_terminal(session, _queue_backpressure_event())
        return False


_SAFE_ARG_MAX_CHARS = 1200
_SAFE_ARG_HEAD_CHARS = 800
_SAFE_ARG_TAIL_CHARS = 400
_SAFE_COMMAND_MAX_CHARS = 16_384
_SAFE_COMMAND_KEYS = frozenset({"command", "args", "url"})


def _arg_text(value: object) -> str:
    return shlex.join(str(item) for item in value) if isinstance(value, (list, tuple)) else str(value)


def _truncate_preserving_ends(text: str, *, head: int, tail: int) -> str:
    omitted = len(text) - head - tail
    return f"{text[:head]}…({omitted} chars truncated)…{text[-tail:]}"


def _approval_args(tool: Tool, args: dict) -> dict:
    """Arguments shown in an approval prompt, with an authoritative ``network`` marker.

    Clients that only render ``args`` (the PWA) still learn that the action reaches the internet, and
    a model-supplied ``network`` value can never hide or fake that.
    """
    shown = _safe_args(args)
    shown.pop("network", None)
    if tool.name == "run_command" and tool_uses_network(tool, args):
        shown["network"] = "true"
    shown.pop("network_warning", None)
    if tool_uses_network(tool, args) and network_commands_reach_local_services():
        shown["network_warning"] = NETWORK_HOST_REACH_NOTE
    return shown


def _wait_for_approval(session: dict, tool: Tool, args: dict) -> bool:
    if tool.name in {"run_command", "git", "web_fetch"} and any(
        len(_arg_text(args[key])) > _SAFE_COMMAND_MAX_CHARS for key in _SAFE_COMMAND_KEYS if key in args
    ):
        LOG.warning("Refused HTTP approval for oversized %s payload", tool.name)
        return False
    # An approver must be able to read the whole query: nothing is elided, so a long one is refused.
    if tool.name in {"web_search", "deep_research"} and len(_arg_text(args.get("query", ""))) > SEARCH_MAX_QUERY_CHARS:
        LOG.warning("Refused HTTP approval for oversized %s query", tool.name)
        return False
    approval_id = uuid.uuid4().hex
    event = threading.Event()
    pending: dict[str, Any] = {"event": event, "approved": False}
    with _approval_lock(session):
        cancelled = session.get("cancelled")
        if session.get("closed") or (cancelled is not None and cancelled.is_set()):
            return False
        session["approvals"][approval_id] = pending
    if not _queue_event(
        session,
        {
            "type": "approval_request",
            "approval_id": approval_id,
            "tool": tool.name,
            "args": _approval_args(tool, args),
            "network": tool_uses_network(tool, args),
        },
    ):
        with _approval_lock(session):
            session["approvals"].pop(approval_id, None)
            pending["approved"] = False
            pending["event"].set()
        return False
    granted = event.wait(timeout=_APPROVAL_TIMEOUT_SECONDS)
    with _approval_lock(session):
        session["approvals"].pop(approval_id, None)
    if not granted:
        _queue_event(session, {"type": "approval_timeout", "approval_id": approval_id})
        return False
    return bool(pending["approved"])


def _safe_args(args: dict) -> dict:
    """Format tool arguments for SSE without hiding dangerous command tails."""
    out: dict = {}
    for key, value in args.items():
        text = _arg_text(value)
        if key == "url":
            text = redact_url(text)
        if key in _SAFE_COMMAND_KEYS:
            if len(text) <= _SAFE_COMMAND_MAX_CHARS:
                out[key] = text
            else:
                half = _SAFE_COMMAND_MAX_CHARS // 2
                out[key] = _truncate_preserving_ends(text, head=half, tail=half)
        elif len(text) <= _SAFE_ARG_MAX_CHARS:
            out[key] = text
        else:
            out[key] = _truncate_preserving_ends(text, head=_SAFE_ARG_HEAD_CHARS, tail=_SAFE_ARG_TAIL_CHARS)
    return out


def _touch_session(session: dict, *, current_tool: str | None = None, step: bool = False) -> None:
    session["last_activity"] = time.monotonic()
    session["current_tool"] = current_tool
    if step:
        session["steps"] = int(session.get("steps", 0)) + 1


def _search_knowledge(_workspace_root, query: str = "", collection_id: str = "", **_kwargs) -> str:
    """Query indexed knowledge, optionally scoped to one collection."""
    q = (query or "").strip()
    if not q:
        return format_tool_failure("search_knowledge", "The query must not be empty.")
    requested = [collection_id] if (collection_id or "").strip() else None
    normalized, scope_error = _collection_scope(requested)
    if scope_error == "collection_not_found":
        return format_tool_failure("search_knowledge", f"Collection not found: {normalized[0]}")
    if scope_error == "collection_empty":
        return format_tool_failure("search_knowledge", f"Collection contains no indexed documents: {normalized[0]}")
    if state.fusion_retriever is None:
        return format_tool_failure(
            "search_knowledge", "No indexed knowledge base is available; documents must be indexed first."
        )
    try:
        retriever = state.fusion_retriever if not normalized else _retriever_for_collections(normalized)
        if retriever is None:
            return format_tool_failure("search_knowledge", "The selected collection has no indexed retriever.")
        nodes = retriever.retrieve(q)[: config.SIMILARITY_TOP_K]
    except Exception as exc:  # noqa: BLE001 - retrieval failure is reported to the model
        return format_tool_failure("search_knowledge", exc)
    if not nodes:
        return f"No indexed passages match: {q}"
    lines = []
    for index, node in enumerate(nodes, start=1):
        meta = getattr(node, "metadata", {}) or {}
        rel = _public_rel_path(meta)
        text = node.get_content() if hasattr(node, "get_content") else str(node)
        snippet = text.strip().replace("\n", " ")
        if len(snippet) > 600:
            snippet = snippet[:600] + "…"
        lines.append(f"[{index}] {rel}\n{snippet}")
    return "\n\n".join(lines)


_SEARCH_KNOWLEDGE_TOOL = Tool(
    name="search_knowledge",
    description=(
        "Search TrinaxAI's indexed knowledge base (documents indexed via RAG) for passages "
        "relevant to a query. Use this to consult indexed documents outside the workspace."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to search for in the indexed knowledge base."},
            "collection_id": {"type": "string", "description": "Optional collection identifier to search exclusively."},
        },
        "required": ["query"],
    },
    handler=_search_knowledge,
    dangerous=False,
)


def _search_memory(_workspace_root, query: str = "", **_kwargs) -> str:
    """Return relevant user-managed memories for the model to evaluate."""
    from .memory_service import memory_context_for_query

    q = (query or "").strip()
    if not q:
        return format_tool_failure("search_memory", "The query must not be empty.")
    return memory_context_for_query(q) or f"No relevant memories match: {q}"


_SEARCH_MEMORY_TOOL = Tool(
    name="search_memory",
    description=(
        "Search the user's saved TrinaxAI memories for relevant preferences, facts, "
        "decisions, or notes. Use only when prior user-specific context may affect the answer."
    ),
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "The context to look up in memory."}},
        "required": ["query"],
    },
    handler=_search_memory,
    dangerous=False,
)


def _list_collections(_workspace_root, **_kwargs) -> str:
    """List available indexed knowledge collections."""
    with state.collections_lock:
        collections = _read_collections_unlocked()
    return json.dumps(collections, ensure_ascii=False)


_LIST_COLLECTIONS_TOOL = Tool(
    name="list_collections",
    description=(
        "List the user's indexed TrinaxAI knowledge collections and their identifiers. "
        "Use when collection scope is needed before document search."
    ),
    parameters={"type": "object", "properties": {}},
    handler=_list_collections,
    dangerous=False,
)


def _search_provider(query: str, limit: int) -> tuple[list[dict[str, str]], str]:
    """The agent's search provider: TrinaxAI's configured chain (Brave, SearXNG, DuckDuckGo, Bing)."""
    from .web_search_service import search_web

    results, provider = search_web(query)
    return results[:limit], provider


_WEB_TOOL_NAMES = frozenset({"web_search", "web_fetch"})
_AGENT_TOOLS = build_tool_map()
# ``web_search`` is the agent package's tool (network kind, asks for approval) searching through the
# backend's provider chain; ``web_fetch`` needs no provider.
_WEB_SEARCH_TOOL = with_search_provider(_AGENT_TOOLS["web_search"], _search_provider)
_WEB_FETCH_TOOL = _AGENT_TOOLS["web_fetch"]


def _web_search(_workspace_root, query: str = "", **_kwargs) -> str:
    """Search the public web (via TrinaxAI's configured provider) and return titled snippets with URLs."""
    if not (query or "").strip():
        return format_tool_failure("web_search", "The query must not be empty.", external=True)
    return _WEB_SEARCH_TOOL.handler(_workspace_root, query=query, **_kwargs)


def _deep_research(_workspace_root, query: str = "", **_kwargs) -> str:
    """Run TrinaxAI's cited multi-pass web research for the agent."""
    from .research_service import _research_sync

    q = (query or "").strip()
    if not q:
        return format_tool_failure("deep_research", "The query must not be empty.", external=True)
    if network_mode() == "off":
        return format_tool_failure("deep_research", NETWORK_OFF_MESSAGE, external=True)
    if len(query or "") > SEARCH_MAX_QUERY_CHARS:
        return format_tool_failure("deep_research", "The query is too long; shorten it.", external=True)
    result = _research_sync(
        ResearchRequest(
            query=q,
            search_query=q,
            web_search=True,
            include_local=False,
            depth=3,
        )
    )
    if result.get("error_code") and not result.get("answer"):
        return format_tool_failure(
            "deep_research",
            result.get("error_detail") or result.get("error_code") or "Research is temporarily unavailable.",
            external=True,
        )
    sources = [
        f"[{index}] {source.get('title') or source.get('file')}\n{source.get('url') or ''}"
        for index, source in enumerate(result.get("sources") or [], start=1)
    ]
    if not sources:
        return f"[tool_status=degraded; source=external; content=none]\n{result.get('answer') or ''}"
    return f"[tool_status=success; source=external]\n{result.get('answer') or ''}\n\nSOURCES\n" + "\n".join(sources)


def _precheck_query(arguments: dict) -> str | None:
    query = str(arguments.get("query") or "")
    if not query.strip():
        return "The query must not be empty."
    if len(query) > SEARCH_MAX_QUERY_CHARS:
        return f"The query is longer than {SEARCH_MAX_QUERY_CHARS} characters; shorten it."
    return NETWORK_OFF_MESSAGE if network_mode() == "off" else None


_DEEP_RESEARCH_TOOL = Tool(
    name="deep_research",
    description=(
        "Perform multi-pass web research and return a synthesized answer with cited sources. "
        "Use for comparisons, detailed reports, or questions requiring several perspectives."
    ),
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "The research question."}},
        "required": ["query"],
    },
    handler=_deep_research,
    precheck=_precheck_query,
    # It fetches several pages, so it is a network action: it needs approval and follows the network policy.
    dangerous=True,
    external=True,
    network=True,
)


def _agent_tools(
    web_search: bool = True,
    knowledge_search: bool = True,
    deep_research: bool = True,
    available_names: set[str] | frozenset[str] | None = None,
    allow_git_network: bool = True,
    allow_network: bool = True,
) -> tuple[Tool, ...]:
    """Build the registered tool list; flags and capabilities only restrict it.

    ``git push/pull/fetch`` use the host user's own credentials, so a request
    that does not come from the host itself gets a ``git`` tool that refuses them.
    Fetching pages and commands that need the network follow the same host-only rule: another device
    gets no ``web_fetch`` and its ``run_command`` stays networkless. It keeps ``web_search`` (approval required).
    ``TRINAXAI_AGENT_NETWORK=off`` removes the web tools for everyone.
    """

    def restrict(tool: Tool) -> Tool:
        if tool.name == "git" and not allow_git_network:
            return dataclasses.replace(tool, handler=restrict_handler(tool.handler, allow_network=False))
        if tool.name == "run_command" and not allow_network:
            return dataclasses.replace(tool, handler=restrict_handler(tool.handler, allow_network=False))
        return tool

    base = tuple(restrict(tool) for tool in DEFAULT_TOOLS if tool.name not in _WEB_TOOL_NAMES)
    tools = (
        *base,
        _SEARCH_MEMORY_TOOL,
        _LIST_COLLECTIONS_TOOL,
    )
    if web_search and network_mode() != "off":
        # A paired device with the ``web`` scope keeps web search, as before; it now asks for approval.
        tools = (*tools, _WEB_SEARCH_TOOL)
        if allow_network:
            tools = (*tools, _WEB_FETCH_TOOL)
    if deep_research and network_mode() != "off":
        tools = (*tools, _DEEP_RESEARCH_TOOL)
    if knowledge_search:
        tools = (*tools, _SEARCH_KNOWLEDGE_TOOL)
    if available_names is not None:
        tools = tuple(tool for tool in tools if tool.name in available_names)
    return tools


def _request_scopes(request: Request) -> frozenset[str] | None:
    """Read the scope already established by the shared request authorizer."""
    identity = getattr(getattr(request, "state", None), "trinaxai_identity", None)
    if not isinstance(identity, dict):
        return None
    scopes = identity.get("scopes")
    if not isinstance(scopes, (list, tuple, set, frozenset)):
        return frozenset()
    normalized = frozenset(str(scope).strip() for scope in scopes if str(scope).strip())
    return None if "*" in normalized else normalized


def _available_agent_tool_names(
    req: AgentRequest,
    request: Request,
    workspace: Path | None = None,
) -> frozenset[str]:
    """Intersect requested flags with live services and the authenticated scopes."""
    scopes = _request_scopes(request)
    privileged = scopes is None
    can_private = privileged or (scopes is not None and "read_private" in scopes)
    can_web = privileged or (scopes is not None and "web" in scopes)
    provider = str(getattr(config, "WEB_SEARCH_PROVIDER", "auto") or "auto").strip().lower()
    web_available = provider in {"auto", "brave", "searxng", "duckduckgo", "bing-rss"}
    index_available = state.fusion_retriever is not None

    names = {tool.name for tool in DEFAULT_TOOLS if tool.name not in _WEB_TOOL_NAMES}
    if can_private:
        names.update({"search_memory"})
        if index_available and req.knowledge_search:
            names.update({"search_knowledge", "list_collections"})
    if can_web and web_available and req.web_search:
        names.update(_WEB_TOOL_NAMES)
        if req.deep_research:
            names.add("deep_research")
    if workspace is not None and not _command_sandbox_available():
        names.discard("run_command")
    if shutil.which("git") is None:
        names.discard("git")
    return frozenset(names)


def _run_engine_worker(
    session: dict,
    req: AgentRequest,
    workspace: Path,
    model: str,
    tools: tuple[Tool, ...] | None = None,
) -> None:
    messages = [dict(m) for m in req.messages]

    def on_tool_start(tool: Tool, args: dict) -> None:
        _touch_session(session, current_tool=tool.name, step=True)
        _queue_event(
            session,
            {
                "type": "tool_start",
                "tool": tool.name,
                "dangerous": tool.dangerous,
                "network": tool_uses_network(tool, args),
                "args": _safe_args(args),
            },
        )

    def on_tool_result(tool: Tool, result: str) -> None:
        _touch_session(session, current_tool=None)
        _queue_event(session, {"type": "tool_result", "tool": tool.name, "result": result[:_AGENT_EVENT_RESULT_CHARS]})

    def on_token(text: str) -> None:
        _touch_session(session, current_tool=None)
        _queue_event(session, {"type": "token", "content": text})

    def on_confirm(tool: Tool, args: dict) -> bool:
        if session.get("closed"):
            return False
        if tool.name == "git" and git_risk(git_input(args)) == _GIT_READ:
            return True  # status, diff, log ...: nothing changes, so there is nothing to approve
        return _wait_for_approval(session, tool, args)

    @contextmanager
    def inference_guard():
        session["inference_active"] = True
        _touch_session(session, current_tool="model")
        try:
            with _agent_inference_slot():
                yield
        finally:
            session["inference_active"] = False
            _touch_session(session, current_tool=None)

    engine = AgentEngine(
        model=model,
        verifier_model=getattr(config, "MODEL_DEEP", None) or getattr(config, "MODEL_CODE", None),
        workspace_root=workspace,
        ollama_url=getattr(config, "OLLAMA_BASE_URL", "http://localhost:11434"),
        max_steps=int(req.max_steps or 25),
        num_ctx=_agent_num_ctx(),
        tools=tools
        or _agent_tools(
            web_search=req.web_search,
            knowledge_search=req.knowledge_search,
            deep_research=req.deep_research,
        ),
        on_tool_start=on_tool_start,
        on_tool_result=on_tool_result,
        on_token=on_token,
        on_confirm=None if req.yolo else on_confirm,
        inference_guard=inference_guard,
        should_cancel=session["cancelled"].is_set,
    )
    session["engine"] = engine
    try:
        answer = engine.run(messages)
        completion_status = getattr(engine, "completion_status", "complete")
        _queue_event(
            session,
            {
                "type": "done",
                "answer": answer,
                "finish_reason": "stop",
                "completion_status": completion_status,
            },
            terminal=True,
        )
    except AgentCancelled:
        LOG.info("Agent worker cancelled after client disconnect")
        _queue_event(
            session,
            {"type": "done", "answer": "", "finish_reason": "cancelled", "completion_status": "cancelled"},
            terminal=True,
        )
    except Exception as exc:  # noqa: BLE001 - report failures to the client
        info = classify_error(exc, status_code=500)
        LOG.error(
            "agent worker failure category=%s code=%s exception_type=%s",
            info.category.value,
            info.code,
            type(exc).__name__,
        )
        _queue_event(
            session,
            {
                "type": "error",
                "error": format_tool_failure("agent", f"{info.definition.message} {info.definition.recovery}"),
                **info.to_client_dict(),
                "recoverable": info.retryable,
                "finish_reason": "error",
                "completion_status": "error",
            },
            terminal=True,
        )
    finally:
        _queue_event(session, None, terminal=True)  # sentinel: no more events


def _agent_event_stream(
    session_id: str,
    session: dict,
    req: AgentRequest,
    workspace: Path,
    model: str,
    tools: tuple[Tool, ...] | None = None,
):
    q: queue.Queue = session["queue"]
    _queue_event(session, {"type": "start", "session_id": session_id, "workspace": str(workspace), "model": model})
    worker = threading.Thread(target=_run_engine_worker, args=(session, req, workspace, model, tools), daemon=True)
    worker.start()
    last_status = 0.0
    try:
        while True:
            try:
                event = q.get(timeout=1.0)
            except queue.Empty:
                if session.get("closed"):
                    break
                now = time.monotonic()
                elapsed = now - session["started_at"]
                idle = now - session["last_activity"]
                timeout = elapsed >= _AGENT_MAX_SECONDS
                with _approval_lock(session):
                    has_pending_approval = bool(session["approvals"])
                stalled = (
                    idle >= _AGENT_STALL_SECONDS and not has_pending_approval and not session.get("inference_active")
                )
                if timeout or stalled:
                    session["cancelled"].set()
                    engine = session.get("engine")
                    if engine is not None:
                        engine.cancel()
                    reason = (
                        f"Agent execution timed out after {int(elapsed)} seconds."
                        if timeout
                        else f"Agent stalled: no tokens or tool activity for {int(idle)} seconds."
                    )
                    info = classify_error(reason, category=ErrorCategory.TOOL_TIMEOUT)
                    yield _sse(
                        {
                            "type": "error",
                            "error": format_tool_failure(
                                "agent", f"{info.definition.message} {info.definition.recovery}"
                            ),
                            **info.to_client_dict(),
                            "recoverable": True,
                            "finish_reason": "error",
                            "completion_status": "error",
                        }
                    )
                    break
                if now - last_status >= _AGENT_STATUS_INTERVAL_SECONDS:
                    last_status = now
                    yield _sse(
                        {
                            "type": "status",
                            "state": "running",
                            "elapsed_seconds": int(elapsed),
                            "idle_seconds": int(idle),
                            "current_tool": session.get("current_tool"),
                            "steps": int(session.get("steps", 0)),
                            "last_activity": time.time() - idle,
                        }
                    )
                continue
            if event is None:
                break
            yield _sse(event)
            if _is_terminal_event(event):
                break
    finally:
        _drop_session(session_id)
        worker.join(timeout=2)
    yield _sse_done()


async def agent(req: AgentRequest, request: Request):
    """Open an SSE stream that runs the agent for one turn."""
    _authorize_system(request)
    _authorize_http_yolo(req, request)
    enforce_rate_limit(request, bucket="chat")
    workspace = _confine_device_workspace(
        _resolve_workspace(req.workspace, _workspace_roots_for(request)),
        request,
        explicit=bool((req.workspace or "").strip()),
    )
    model = _resolve_model(req.model, req.messages)
    tools = _agent_tools(
        web_search=req.web_search,
        knowledge_search=req.knowledge_search,
        deep_research=req.deep_research,
        available_names=_available_agent_tool_names(req, request, workspace),
        allow_git_network=_is_local_client(_client_host(request)),
        allow_network=_is_local_client(_client_host(request)) and not _is_device_request(request),
    )
    session_id, session = _register_session(_identity_key(request))
    return StreamingResponse(
        _agent_event_stream(session_id, session, req, workspace, model, tools),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def agent_approve(req: AgentApprovalRequest, request: Request):
    """Resolve a pending dangerous action for a running agent stream."""
    _authorize_system(request)
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(req.session_id)
    if session is not None and session["identity_key"] == _identity_key(request):
        with _approval_lock(session):
            cancelled = session.get("cancelled")
            pending = session["approvals"].get(req.approval_id)
            if pending is not None and not session.get("closed") and not (cancelled is not None and cancelled.is_set()):
                pending["approved"] = bool(req.approved)
                pending["event"].set()
                return {"ok": True, "approved": bool(req.approved)}
    raise HTTPException(status_code=404, detail="No pending approval with that id (it may have timed out).")


def agent_web_search(request: Request, payload: dict[str, Any] = Body(...)):
    """Web search for the CLI agent, through the same provider chain as the browser agent (host only)."""
    _authorize_system(request)
    if _is_device_request(request) or _device_token(request) or not _is_local_client(_client_host(request)):
        raise HTTPException(status_code=403, detail="Agent web search is only available from the host computer.")
    if network_mode() == "off":
        raise HTTPException(status_code=403, detail="Agent network access is turned off (TRINAXAI_AGENT_NETWORK=off).")
    enforce_rate_limit(request, bucket="chat")
    query = " ".join(str(payload.get("query") or "").split())
    if not query:
        raise HTTPException(status_code=422, detail="The query must not be empty.")
    try:
        limit = max(1, min(int(payload.get("max_results") or 5), 10))
    except (TypeError, ValueError):
        limit = 5
    from .web_search_service import WebSearchError

    try:
        results, provider = _search_provider(query, limit)
    except WebSearchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"results": results, "provider": provider}


async def agent_cancel(req: AgentCancelRequest, request: Request):
    """Cancel Ollama, approvals and tools for one running browser session."""
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(req.session_id)
    if session is None or session["identity_key"] != _identity_key(request):
        raise HTTPException(status_code=404, detail="Agent session is no longer running.")
    with _approval_lock(session):
        session["cancelled"].set()
        pending_approvals = tuple(session["approvals"].values())
        for pending in pending_approvals:
            pending["approved"] = False
            pending["event"].set()
    engine = session.get("engine")
    if engine is not None:
        engine.cancel()
    return {"ok": True, "cancelled": True}


def _browse_start_dir(path: str | None, roots: tuple[Path, ...] | None = None) -> Path:
    return _resolve_workspace(path, roots)


async def agent_browse(request: Request):
    """List sub-directories of a host path so the PWA can offer a folder picker.

    Read-only and directory-only: never lists files and never returns their
    contents. Used solely to choose the agent's workspace root.
    """
    _authorize_system(request)
    roots = _workspace_roots_for(request)
    resolved = _browse_start_dir(request.query_params.get("path"), roots)
    device = _is_device_request(request)
    if device and _inside_protected(resolved):
        if (request.query_params.get("path") or "").strip():
            raise HTTPException(status_code=403, detail="This folder holds TrinaxAI's own files.")
        resolved = _device_browse_home(roots)
    # The outermost matching root, so the picker can climb from a project up to the folder that holds it.
    enclosing_root = min(
        (root for root in roots if resolved == root or root in resolved.parents),
        key=lambda root: len(root.parts),
    )
    entries = []
    try:
        for child in sorted(resolved.iterdir(), key=lambda p: p.name.lower()):
            if child.name.startswith(".") or not child.is_dir():
                continue
            try:
                safe_child = child.resolve()
            except OSError:
                continue
            if not _workspace_is_allowed(safe_child, roots):
                continue
            if device and _inside_protected(safe_child):
                continue
            try:
                readable = os.access(safe_child, os.R_OK)
            except OSError:
                readable = False
            entries.append({"name": child.name, "path": str(safe_child), "readable": readable})
    except PermissionError:
        raise HTTPException(status_code=403, detail=f"Permission denied: {resolved}") from None
    parent = str(resolved.parent) if resolved != enclosing_root else None
    home = _device_browse_home(roots) if device else _default_workspace(roots)
    return {"path": str(resolved), "parent": parent, "home": str(home), "directories": entries}


__all__ = [name for name in globals() if not name.startswith("__")]
