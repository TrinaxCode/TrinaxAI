"""TrinaxAI agentic engine — file/shell tool-use over local Ollama models."""

from __future__ import annotations

from trinaxai_agent.engine import AgentEngine, default_system_prompt
from trinaxai_agent.tools import (
    DEFAULT_TOOLS,
    MAX_OUTPUT_CHARS,
    SandboxError,
    Tool,
    build_tool_map,
    format_tool_failure,
    is_degraded_tool_result,
    network_mode,
    normalize_tool_result,
    shell_sandbox_status,
    tool_uses_network,
    with_search_provider,
)

__all__ = [
    "AgentEngine",
    "default_system_prompt",
    "DEFAULT_TOOLS",
    "MAX_OUTPUT_CHARS",
    "SandboxError",
    "Tool",
    "build_tool_map",
    "format_tool_failure",
    "is_degraded_tool_result",
    "normalize_tool_result",
    "network_mode",
    "shell_sandbox_status",
    "tool_uses_network",
    "with_search_provider",
]
