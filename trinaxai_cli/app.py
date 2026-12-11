"""TrinaxAI CLI entry point.

Builds the top-level argparse tree, loads local config, constructs the
HTTP client and UI console, and dispatches to the requested subcommand.

Subcommand modules live in :mod:`trinaxai_cli.commands` and are imported
lazily by :func:`_dispatch` so that ``--help`` stays fast and partial
installs (one command's deps missing) do not break the others.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from trinaxai_cli.config import CLIConfig
from trinaxai_cli.i18n import help_text, resolve_lang, translate
from trinaxai_cli.ui import get_console

LOG = logging.getLogger("trinaxai_cli")
VERSION = "2.0.0"


# ----------------------------------------------------------------- argparse


class _LocalizedArgumentParser(argparse.ArgumentParser):
    default_language = "en"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.language = resolve_lang(kwargs.pop("language", None) or self.default_language)
        super().__init__(*args, **kwargs)

    def format_help(self) -> str:
        return help_text(super().format_help(), self.language)

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {translate(message, self.language)}\n")


def _build_parser(language: str | None = None) -> argparse.ArgumentParser:
    """Return the top-level parser with localized human-facing help."""
    detected = language
    if detected is None:
        argv = sys.argv[1:]
        for flag in ("--language", "--lang"):
            if flag in argv:
                index = argv.index(flag)
                if index + 1 < len(argv):
                    detected = argv[index + 1]
                    break
    parser = _LocalizedArgumentParser(
        language=detected,
        prog="trinaxai",
        description=(
            "TrinaxAI CLI - local-first terminal assistant. The default command opens a "
            "unified REPL that auto-routes between chat, web search, deep research, the "
            "private local coding agent and RAG."
        ),
    )
    parser.add_argument(
        "--language", "--lang", dest="language", choices=["en", "es"], help="Interface language (en or es)."
    )
    parser.add_argument("--api-url", help="RAG API base URL (overrides config).")
    parser.add_argument("--ca-file", help="CA certificate bundle for verified HTTPS.")
    parser.add_argument("--install-root", help="Full TrinaxAI installation directory (overrides auto-discovery).")
    parser.add_argument(
        "--config",
        help="Path to config TOML (overrides $TRINAXAI_CONFIG and XDG search).",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colour output.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Verbose (DEBUG) logging.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"TrinaxAI CLI {VERSION}",
        help="Print TrinaxAI CLI version.",
    )

    _LocalizedArgumentParser.default_language = parser.language
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=_LocalizedArgumentParser)

    # Flat (no sub-subcommands) commands
    chat_p = sub.add_parser("chat", help="Unified REPL (chat | web | research | agent | RAG) or single prompt.")
    chat_p.add_argument("--prompt", help="Run a single prompt and exit.")
    chat_p.add_argument("--file", help="Attach one local image or text/document file to the prompt.")
    chat_p.add_argument("--session", help="Session name. A unique name is created when omitted.")
    chat_p.add_argument("--collections", help="Comma-separated collection ids.")
    chat_p.add_argument(
        "--engine",
        choices=["general", "ollama", "rag"],
        help="Chat engine. General uses Ollama without indexed-document context.",
    )
    chat_p.add_argument("--workspace", help="Agent workspace root for /agent turns (default: current dir).")
    chat_p.add_argument(
        "--classic",
        action="store_true",
        help="Use the classic line-based REPL instead of the full-screen TUI.",
    )
    chat_thinking = chat_p.add_mutually_exclusive_group()
    chat_thinking.add_argument(
        "--thinking", dest="thinking", action="store_true", help="Allow efficient reasoning on demanding turns."
    )
    chat_thinking.add_argument(
        "--no-thinking", dest="thinking", action="store_false", help="Disable provider reasoning for this chat."
    )
    chat_p.set_defaults(thinking=None)

    ask_p = sub.add_parser("ask", help="Ask one question and exit.")
    ask_p.add_argument("prompt", nargs="*", help="Question to send, or omit it to read UTF-8 text from stdin.")
    ask_p.add_argument("--file", help="Analyze one local image or document.")
    ask_p.add_argument("--session", help="Session name. A unique name is created when omitted.")
    ask_p.add_argument("--collections", help="Comma-separated collection ids.")
    ask_p.add_argument("--engine", choices=["general", "ollama", "rag"])
    ask_thinking = ask_p.add_mutually_exclusive_group()
    ask_thinking.add_argument(
        "--thinking", dest="thinking", action="store_true", help="Allow efficient reasoning on demanding turns."
    )
    ask_thinking.add_argument(
        "--no-thinking", dest="thinking", action="store_false", help="Disable provider reasoning for this request."
    )
    ask_p.set_defaults(thinking=None)

    agent_p = sub.add_parser(
        "agent",
        help="Agentic assistant: read, write and run code in a workspace.",
    )
    agent_p.add_argument("task", nargs="*", help="Task to run non-interactively (or pipe it on stdin).")
    agent_p.add_argument("-p", "--prompt", help="Run a single task and exit.")
    agent_p.add_argument("--workspace", help="Directory the agent operates in (default: current dir).")
    agent_p.add_argument("--model", help="Ollama model to use (default: the tool-calling coder model).")
    agent_p.add_argument("--session", help="Session name. A unique name is created when omitted.")
    agent_p.add_argument("--max-steps", dest="max_steps", type=int, help="Max tool-use iterations (default: 25).")
    agent_p.add_argument(
        "--yolo",
        action="store_true",
        help="Auto-approve every action without confirmation (dangerous).",
    )
    agent_p.add_argument(
        "--permission-mode",
        dest="permission_mode",
        choices=("default", "accept-edits", "plan", "yolo"),
        default="default",
        help="default asks before changes; accept-edits auto-approves file edits; plan blocks changes.",
    )
    agent_p.add_argument(
        "--output-format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="With a task: print only the answer (text) or a JSON result object (json).",
    )
    agent_p.add_argument(
        "-c",
        "--continue",
        dest="continue_last",
        action="store_true",
        help="Resume the most recent agent session.",
    )
    agent_p.add_argument("-r", "--resume", metavar="SESSION", help="Resume a named agent session.")
    agent_p.add_argument(
        "--classic",
        action="store_true",
        help="Use the classic line-based REPL instead of the full-screen TUI.",
    )

    idx_p = sub.add_parser("index", help="Index a folder into the local RAG store.")
    idx_p.add_argument("path", nargs="?", help="Folder to index, for example: trinaxai index .")
    idx_p.add_argument("--folder", help="Folder to index (legacy alias).")
    idx_p.add_argument("--collection", default="default", help="Collection id.")
    idx_p.add_argument("--append", action="store_true", help="Append-only (don't remove deleted files).")

    browse_p = sub.add_parser("browse", help="Browse collections, files and chunks.")
    browse_sub = browse_p.add_subparsers(dest="browse_command", metavar="ACTION")
    browse_sub.add_parser("list-collections", help="List all collections.")
    blf = browse_sub.add_parser("list-files", help="List files in a collection.")
    blf.add_argument("--collection", default="default")
    blf.add_argument("--source-id", help="Filter by source id.")
    bsc = browse_sub.add_parser("show-chunks", help="Show chunks for a file.")
    bsc.add_argument("--collection", default="default")
    bsc.add_argument("--file", required=True)
    bsc.add_argument("--source-id", help="Select a source when file paths are duplicated.")
    bsc.add_argument("--limit", type=int, default=50)

    res_p = sub.add_parser("research", help="Multi-pass deep research query.")
    res_p.add_argument("topic", nargs="*", help="What to research (or use --query).")
    res_p.add_argument("--query", help="What to research.")
    res_p.add_argument("--session", help="Persist the research turn in a named session for later export.")
    res_p.add_argument("--collections", help="Comma-separated collection ids.")
    res_p.add_argument("--depth", type=int, default=2, choices=[1, 2, 3])
    res_p.add_argument(
        "--web",
        action="store_true",
        help="Ground the research on web search (sends the question to the configured search provider).",
    )
    research_thinking = res_p.add_mutually_exclusive_group()
    research_thinking.add_argument(
        "--thinking", dest="thinking", action="store_true", help="Allow efficient reasoning during research."
    )
    research_thinking.add_argument(
        "--no-thinking", dest="thinking", action="store_false", help="Disable provider reasoning during research."
    )
    res_p.set_defaults(thinking=None)

    sub.add_parser("status", help="Show local service status.")
    sub.add_parser("start", help="Start TrinaxAI local services.")
    stop_p = sub.add_parser("stop", help="Stop all TrinaxAI services, including the PWA.")
    stop_scope = stop_p.add_mutually_exclusive_group()
    stop_scope.add_argument(
        "--ai-only",
        action="store_true",
        help="Stop only the AI services and keep the PWA available.",
    )
    stop_scope.add_argument(
        "--all",
        action="store_true",
        help="Stop all services including the PWA (default; kept for compatibility).",
    )
    stop_p.add_argument(
        "--recovery",
        action="store_true",
        help="Keep the local loopback recovery page running after stopping.",
    )
    stop_p.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    restart_p = sub.add_parser("restart", help="Restart TrinaxAI local services.")
    restart_p.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    network_p = sub.add_parser("network", help="Show, refresh or turn off local-network access.")
    network_sub = network_p.add_subparsers(dest="network_command", metavar="ACTION")
    network_refresh = network_sub.add_parser("refresh", help="Renew HTTPS and allow the current LAN.")
    network_refresh.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    network_refresh.add_argument("--no-restart", action="store_true", help="Update files without restarting services.")
    network_off = network_sub.add_parser(
        "off", help="Keep TrinaxAI on this computer only (undo allowing other devices)."
    )
    network_off.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    network_off.add_argument("--no-restart", action="store_true", help="Update files without restarting services.")
    sub.add_parser("models", help="List installed and recommended local models.")
    pair_p = sub.add_parser("pair", help="Pair and manage trusted LAN devices.")
    pair_sub = pair_p.add_subparsers(dest="pair_command", metavar="ACTION")
    pair_start = pair_sub.add_parser("start", help="Generate a short, one-time pairing code.")
    pair_start.add_argument(
        "--scopes",
        default="chat,read_private",
        help=(
            "Comma-separated permissions: chat, read_private, web, index, agent, modify. "
            "index/agent/modify let that device change the host; system and agent auto-approve stay host-only."
        ),
    )
    pair_start.add_argument("--ttl", type=int, default=300, help="Code lifetime in seconds (60-900).")
    pair_start.add_argument("--device-ttl-days", type=int, help="Optional device credential lifetime.")
    pair_start.add_argument("--pwa-url", help="PWA origin used in the displayed pairing link.")
    pair_sub.add_parser("list", help="List paired and revoked devices.")
    pair_set = pair_sub.add_parser("set", help="Replace the permissions of one paired device.")
    pair_set.add_argument("device_id", help="Device id shown by 'trinaxai pair list'.")
    pair_set.add_argument(
        "--scopes",
        required=True,
        help="Comma-separated permissions: chat, read_private, web, index, agent, modify.",
    )
    pair_revoke = pair_sub.add_parser("revoke", help="Revoke one paired device.")
    pair_revoke.add_argument("device_id", help="Device id shown by 'trinaxai pair list'.")
    sub.add_parser("config", help="Show active CLI and environment configuration.")
    doctor_p = sub.add_parser("doctor", help="Run local health checks.")
    doctor_p.add_argument(
        "--strict",
        action="store_true",
        help="Return a non-zero exit code when any critical health check fails.",
    )
    doctor_p.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of a human table.",
    )
    sub.add_parser("version", help="Print TrinaxAI CLI version.")
    sub.add_parser("help", help="Show TrinaxAI CLI help.")
    update_p = sub.add_parser("update", help="Update code, dependencies and the PWA.")
    update_p.add_argument("-y", "--yes", action="store_true", help="Use safe non-interactive defaults.")
    update_p.add_argument("--no-backup", action="store_true")
    update_p.add_argument("--no-pull", action="store_true")
    update_p.add_argument("--models", action="store_true", help="Update configured Ollama models.")
    update_p.add_argument("--no-models", action="store_true")
    update_p.add_argument("--restart", action="store_true")
    update_p.add_argument("--no-restart", action="store_true")
    update_p.add_argument("--dry-run", action="store_true", help="Show what would change; modify nothing.")

    uninstall_p = sub.add_parser("uninstall", help="Guided, safe TrinaxAI uninstaller.")
    uninstall_p.add_argument("-y", "--yes", action="store_true", help="Confirm and use safe defaults.")
    uninstall_p.add_argument("--purge", action="store_true", help="Also remove data, models, certs and Ollama.")
    uninstall_p.add_argument("--remove-data", action="store_true")
    uninstall_p.add_argument("--remove-models", action="store_true")
    uninstall_p.add_argument("--remove-ollama", action="store_true")
    uninstall_p.add_argument("--keep-env", action="store_true")
    uninstall_p.add_argument("--remove-env", action="store_true", help="Also remove the generated .env.")
    uninstall_p.add_argument("--remove-certs", action="store_true", help="Also remove generated HTTPS certificates.")
    uninstall_p.add_argument("--remove-app", action="store_true", help="Also remove the managed application files.")
    uninstall_p.add_argument("--dry-run", action="store_true", help="Show what would be removed; delete nothing.")
    # Keep the reserved command parseable for compatibility, but do not
    # advertise an integration that does not exist yet.
    sub.add_parser("mcp", help=argparse.SUPPRESS)
    exp_p = sub.add_parser("export", help="Export a saved session.")
    exp_p.add_argument("--session", default="default")
    exp_p.add_argument(
        "--format",
        default="md",
        choices=["md", "markdown", "pdf", "doc", "docx", "word"],
        help="Export format: md, pdf, or Word (docx).",
    )
    exp_p.add_argument("--output", help="Output file path.")

    obs_p = sub.add_parser("obsidian", help="Import an Obsidian vault into a collection.")
    obs_p.add_argument("--vault", required=True, help="Path to the Obsidian vault root.")
    obs_p.add_argument("--collection", default="obsidian", help="Target collection id.")

    # watch (start | stop | status)
    watch_p = sub.add_parser("watch", help="File watcher daemon control.")
    watch_sub = watch_p.add_subparsers(dest="watch_command", metavar="ACTION")
    ws = watch_sub.add_parser("start", help="Start the watcher.")
    ws.add_argument("--paths", nargs="+", help="Directories to watch.")
    ws.add_argument("--collection", help="Restrict to a single collection path.")
    watch_sub.add_parser("stop", help="Stop the watcher.")
    watch_sub.add_parser("status", help="Show watcher status.")

    # memory (list | add | forget | refresh | summary)
    mem_p = sub.add_parser("memory", help="Memory store management.")
    mem_sub = mem_p.add_subparsers(dest="memory_command", metavar="ACTION")
    mem_sub.add_parser("list", help="List memories.")
    ma = mem_sub.add_parser("add", help="Add a memory.")
    ma.add_argument("--text", help="Memory text (else prompted).")
    ma.add_argument("--tags", help="Comma-separated tags.")
    mf = mem_sub.add_parser("forget", help="Forget a memory by id (prefix ok).")
    mf.add_argument("memory_id_positional", nargs="?", help="Memory id or prefix.")
    mf.add_argument("--memory-id", dest="memory_id", help="Memory id or prefix.")
    mem_sub.add_parser("refresh", help="Refresh the memory index.")
    mem_sub.add_parser("summary", help="Show the current summary.")

    # collections (list | create | delete | use)
    col_p = sub.add_parser("collections", help="Collection management.")
    col_sub = col_p.add_subparsers(dest="collections_command", metavar="ACTION")
    col_sub.add_parser("list", help="List collections.")
    cc = col_sub.add_parser("create", help="Create a collection.")
    cc.add_argument("--name", help="Collection name.")
    cd = col_sub.add_parser("delete", help="Delete a collection.")
    cd.add_argument("--collection-id", dest="collection_id", help="Collection id.")
    cd.add_argument("--name", help="Exact collection name (must be unique).")
    cu = col_sub.add_parser("use", help="Switch the active collection.")
    cu.add_argument("--collection-id", dest="collection_id", help="Collection id.")

    _LocalizedArgumentParser.default_language = "en"
    return parser


# ------------------------------------------------------------- dispatcher


def _dispatch(name: str, args: Any, client: Any, ui: Any, config: CLIConfig) -> int:
    """Lazy-import ``trinaxai_cli.commands.<name>`` and call its ``run``."""
    module_name = f"trinaxai_cli.commands.{name}"
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        ui.failure(f"Command '{name}'", exc)
        return 1
    run_fn = getattr(module, "run", None)
    if run_fn is None:
        ui.error(f"command '{name}' not yet implemented (no run() function).")
        return 1
    try:
        result = run_fn(args, client, ui, config)
    except KeyboardInterrupt:
        ui.warn("interrupted.")
        return 130
    except SystemExit as exc:
        # Subcommands are allowed to SystemExit directly.
        return int(exc.code) if exc.code is not None else 0
    except Exception:  # noqa: BLE001 - top-level safety net
        if LOG.isEnabledFor(logging.DEBUG):
            LOG.exception("command %s raised an exception", name)
        ui.error(f"TrinaxAI could not complete '{name}'. Other commands remain available; try again or use --verbose.")
        return 1
    try:
        return int(result)
    except (TypeError, ValueError):
        return 0 if result is None else 1


# ------------------------------------------------------------------ main


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point.  Returns the process exit code."""
    invocation_cwd = str(Path.cwd().resolve())
    parser = _build_parser()
    args = parser.parse_args(argv)
    # Preserve where the person invoked TrinaxAI before config/imports or an
    # installation wrapper can change process context.
    args.invocation_cwd = invocation_cwd
    # ``trinaxai agent`` accepts a piped task (``echo "fix it" | trinaxai agent``).
    args.read_stdin = not sys.stdin.isatty()

    if args.install_root:
        os.environ["TRINAXAI_HOME"] = str(Path(args.install_root).expanduser())

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    # 1. Load config (CLI flag > $TRINAXAI_CONFIG > XDG; falls back to defaults).
    config_path = Path(args.config).expanduser() if args.config else None
    if config_path is None:
        config_path = CLIConfig.find_config()
    config = CLIConfig.load(config_path) if config_path else CLIConfig.load()

    # 2. Resolve effective api_url and verified TLS trust.
    api_url = args.api_url or config.api["base_url"]
    verify_tls: str | None = None
    ca_file_value = args.ca_file or os.getenv("TRINAXAI_CA_FILE", "").strip()
    if ca_file_value:
        ca_file = Path(ca_file_value).expanduser().resolve()
        if not ca_file.is_file():
            parser.error(f"CA file not found: {ca_file}")
        verify_tls = str(ca_file)
    elif not bool(config.api.get("verify_tls", True)):
        parser.error("api.verify_tls=false is not supported; use --ca-file or TRINAXAI_CA_FILE")

    # 3. Resolve the interface language and build the localized console.
    effective_lang = resolve_lang(getattr(args, "language", None), config.language)
    config.language = effective_lang
    no_color = bool(args.no_color) or (str(config.ui.get("color", "auto")) == "never")
    ui = get_console(no_color=no_color, language=effective_lang)

    # 4. Dispatch local commands without opening an HTTP client.
    name = args.command or "chat"
    if name in {"config", "help", "mcp", "version"}:
        return _dispatch(name, args, None, ui, config)

    # 5. Build the HTTP client only for commands that need it.
    from trinaxai_cli.client import TrinaxAPIClient

    client = TrinaxAPIClient(base_url=api_url, verify_tls=verify_tls, language=effective_lang)
    try:
        return _dispatch(name, args, client, ui, config)
    finally:
        client.close()
