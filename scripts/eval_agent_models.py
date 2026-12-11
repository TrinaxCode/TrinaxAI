#!/usr/bin/env python3
"""Evaluate local Ollama models on TrinaxAI agent tool-calling and direct Q&A."""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import httpx

# Keep the script runnable directly from a clean repository checkout.
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from trinaxai_agent.tools import DEFAULT_TOOLS, Tool

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_TASKS_PATH = Path(__file__).resolve().parent / "eval_tasks" / "agent_tasks.json"
DEFAULT_OUT_DIR = Path("storage/eval_agent_models")
DEFAULT_REPEAT = 2
DEFAULT_TIMEOUT_SECONDS = 120.0

OVERALL_WEIGHTS: dict[str, float] = {
    "tool_call_accuracy_pct": 0.35,
    "args_accuracy_pct": 0.35,
    "no_tool_precision_pct": 0.15,
    "answer_accuracy_pct": 0.15,
}

DEFAULT_SYSTEM_PROMPT = (
    "You are TrinaxAI, a local-first coding and knowledge assistant. "
    "Answer directly when no tool is needed. When the user asks to inspect, search, "
    "create, or edit workspace files, run a sandboxed command, or run git, call the "
    "appropriate native tool with arguments matching its JSON schema.\n\n"
    "Rules:\n"
    "- Never call a tool for plain general-knowledge, arithmetic, or formatting questions.\n"
    "- For git commands (status, diff, log, commit, branch, etc.), always use the `git` tool "
    "with `args` as a list of strings, not `run_command`.\n"
    "- Before editing a file whose current contents were not yet shown, call `read_file` first.\n"
    "- All file paths are relative to the workspace root.\n"
    "- Reply in the user's language and strictly follow any explicit output format instructions."
)


def build_ollama_tools(tools: Sequence[Tool] = DEFAULT_TOOLS) -> list[dict[str, Any]]:
    """Build the Ollama ``tools`` payload from the registered agent tools."""
    return [tool.schema() for tool in tools]


def build_tool_schemas_map(tools: Sequence[Tool] = DEFAULT_TOOLS) -> dict[str, dict[str, Any]]:
    """Return a mapping of tool name to its JSON Schema ``parameters`` dict."""
    return {tool.name: dict(tool.parameters) for tool in tools}


def load_tasks(path: Path) -> list[dict[str, Any]]:
    """Load evaluation tasks from a JSON file (either ``{"tasks": [...]}`` or a list)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        tasks = raw.get("tasks")
        if not isinstance(tasks, list):
            raise ValueError(f"Task file {path} must contain a 'tasks' list")
        return [dict(item) for item in tasks]
    if isinstance(raw, list):
        return [dict(item) for item in raw]
    raise ValueError(f"Task file {path} must be a JSON object or array")


def extract_ollama_metrics(response_data: dict[str, Any]) -> dict[str, float | int | None]:
    """Extract load time and evaluation tokens/s from an Ollama ``/api/chat`` response."""
    load_ns = response_data.get("load_duration")
    eval_count = response_data.get("eval_count")
    eval_ns = response_data.get("eval_duration")
    total_ns = response_data.get("total_duration")

    load_time_s = (float(load_ns) / 1e9) if isinstance(load_ns, (int, float)) and load_ns >= 0 else None
    ollama_total_s = (float(total_ns) / 1e9) if isinstance(total_ns, (int, float)) and total_ns >= 0 else None

    eval_tokens_per_sec: float | None = None
    eval_duration_s: float | None = None
    if (
        isinstance(eval_count, int)
        and not isinstance(eval_count, bool)
        and eval_count > 0
        and isinstance(eval_ns, (int, float))
        and eval_ns > 0
    ):
        eval_duration_s = float(eval_ns) / 1e9
        eval_tokens_per_sec = float(eval_count) / eval_duration_s

    return {
        "load_time_s": load_time_s,
        "eval_count": eval_count if isinstance(eval_count, int) and not isinstance(eval_count, bool) else None,
        "eval_duration_s": eval_duration_s,
        "eval_tokens_per_sec": eval_tokens_per_sec,
        "ollama_total_s": ollama_total_s,
    }


def extract_tool_calls(response_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse native Ollama ``message.tool_calls`` while recording argument parse failures."""
    message = response_data.get("message")
    if not isinstance(message, dict):
        return []
    raw_calls = message.get("tool_calls")
    if not isinstance(raw_calls, list):
        return []

    parsed: list[dict[str, Any]] = []
    for call in raw_calls:
        if not isinstance(call, dict):
            continue
        function = call.get("function") if isinstance(call.get("function"), dict) else call
        name = str(function.get("name") or "").strip()
        raw_args = function.get("arguments")
        parse_error: str | None = None
        args: dict[str, Any] = {}
        if raw_args is None:
            args = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        elif isinstance(raw_args, str):
            stripped = raw_args.strip()
            if stripped:
                try:
                    decoded = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    parse_error = f"invalid JSON arguments: {exc.msg}"
                else:
                    if isinstance(decoded, dict):
                        args = decoded
                    else:
                        parse_error = "arguments JSON must decode to an object"
            else:
                args = {}
        else:
            parse_error = f"arguments must be an object, got {type(raw_args).__name__}"

        parsed.append({"name": name, "arguments": args, "parse_error": parse_error, "raw": call})
    return parsed


def _check_json_type(value: Any, schema: dict[str, Any], field_name: str) -> list[str]:
    expected_type = schema.get("type")
    if expected_type is None:
        return []
    if expected_type == "string":
        if not isinstance(value, str):
            return [f"argument '{field_name}' expected string, got {type(value).__name__}"]
        return []
    if expected_type == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return [f"argument '{field_name}' expected integer, got {type(value).__name__}"]
        return []
    if expected_type == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return [f"argument '{field_name}' expected number, got {type(value).__name__}"]
        return []
    if expected_type == "boolean":
        if not isinstance(value, bool):
            return [f"argument '{field_name}' expected boolean, got {type(value).__name__}"]
        return []
    if expected_type == "object":
        if not isinstance(value, dict):
            return [f"argument '{field_name}' expected object, got {type(value).__name__}"]
        return []
    if expected_type == "array":
        if not isinstance(value, list):
            return [f"argument '{field_name}' expected array, got {type(value).__name__}"]
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            errors: list[str] = []
            for idx, item in enumerate(value):
                errors.extend(_check_json_type(item, item_schema, f"{field_name}[{idx}]"))
            return errors
        return []
    return []


def validate_tool_arguments(
    args: dict[str, Any],
    parameters_schema: dict[str, Any],
    *,
    parse_error: str | None = None,
) -> tuple[bool, list[str]]:
    """Validate tool call arguments against the tool's JSON Schema parameters."""
    errors: list[str] = []
    if parse_error:
        return False, [parse_error]
    if not isinstance(args, dict):
        return False, ["arguments must be a JSON object"]

    properties = parameters_schema.get("properties")
    required = parameters_schema.get("required") or []

    for req_key in required:
        if req_key not in args or args[req_key] is None:
            errors.append(f"missing required argument '{req_key}'")

    if isinstance(properties, dict):
        for key, value in args.items():
            if key not in properties:
                errors.append(f"unknown argument '{key}'")
                continue
            prop_schema = properties[key]
            if isinstance(prop_schema, dict):
                errors.extend(_check_json_type(value, prop_schema, key))

    return not errors, errors


def _match_single_expected(key: str, actual: Any, matcher: Any) -> list[str]:
    if not isinstance(matcher, dict):
        if isinstance(matcher, str):
            if not isinstance(actual, str) or actual.strip() != matcher.strip():
                return [f"argument '{key}' expected {matcher!r}, got {actual!r}"]
            return []
        if actual != matcher or (isinstance(matcher, bool) != isinstance(actual, bool)):
            return [f"argument '{key}' expected {matcher!r}, got {actual!r}"]
        return []

    errors: list[str] = []
    case_sensitive = bool(matcher.get("case_sensitive", True))

    if "equals" in matcher:
        expected_val = matcher["equals"]
        if actual != expected_val or (isinstance(expected_val, bool) != isinstance(actual, bool)):
            errors.append(f"argument '{key}' expected {expected_val!r}, got {actual!r}")

    if "contains" in matcher:
        needle = str(matcher["contains"])
        if not isinstance(actual, str):
            errors.append(f"argument '{key}' expected string containing {needle!r}, got {actual!r}")
        else:
            haystack = actual if case_sensitive else actual.casefold()
            target = needle if case_sensitive else needle.casefold()
            if target not in haystack:
                errors.append(f"argument '{key}' expected to contain {needle!r}, got {actual!r}")

    if "contains_all" in matcher:
        needles = [str(item) for item in matcher["contains_all"]]
        if not isinstance(actual, str):
            errors.append(f"argument '{key}' expected string containing {needles!r}, got {actual!r}")
        else:
            haystack = actual if case_sensitive else actual.casefold()
            for needle in needles:
                target = needle if case_sensitive else needle.casefold()
                if target not in haystack:
                    errors.append(f"argument '{key}' missing substring {needle!r} in {actual!r}")

    if "regex" in matcher:
        pattern = str(matcher["regex"])
        if not isinstance(actual, str) or re.search(pattern, actual) is None:
            errors.append(f"argument '{key}' did not match regex {pattern!r}: {actual!r}")

    if "one_of" in matcher:
        candidates = matcher["one_of"]
        matched = actual in candidates
        if not matched and isinstance(actual, str):
            matched = actual.strip() in candidates
        if not matched:
            errors.append(f"argument '{key}' expected one of {candidates!r}, got {actual!r}")

    if "list_contains" in matcher:
        item = matcher["list_contains"]
        if not isinstance(actual, list) or item not in actual:
            errors.append(f"argument '{key}' expected list containing {item!r}, got {actual!r}")

    if "list_contains_all" in matcher:
        items = list(matcher["list_contains_all"])
        if not isinstance(actual, list) or any(item not in actual for item in items):
            errors.append(f"argument '{key}' expected list containing all of {items!r}, got {actual!r}")

    if "list_prefix" in matcher:
        prefix = list(matcher["list_prefix"])
        if not isinstance(actual, list) or actual[: len(prefix)] != prefix:
            errors.append(f"argument '{key}' expected list starting with {prefix!r}, got {actual!r}")

    if matcher.get("non_empty"):
        if isinstance(actual, str):
            if not actual.strip():
                errors.append(f"argument '{key}' expected non-empty string")
        elif isinstance(actual, (list, dict)):
            if not actual:
                errors.append(f"argument '{key}' expected non-empty value")
        elif actual is None:
            errors.append(f"argument '{key}' expected non-empty value")

    return errors


def match_expected_arguments(args: dict[str, Any], expected_args: dict[str, Any]) -> tuple[bool, list[str]]:
    """Check whether tool arguments match the task's expected key/value assertions."""
    errors: list[str] = []
    for key, matcher in expected_args.items():
        optional = isinstance(matcher, dict) and bool(matcher.get("optional", False))
        if key not in args:
            if not optional:
                errors.append(f"missing expected argument '{key}'")
            continue
        errors.extend(_match_single_expected(key, args[key], matcher))
    return not errors, errors


def check_answer(content: str, answer_check: dict[str, Any]) -> tuple[bool, list[str]]:
    """Evaluate a direct non-tool assistant response against an ``answer_check`` spec."""
    check_type = str(answer_check.get("type") or "").strip().lower()
    text = (content or "").strip()
    errors: list[str] = []

    if check_type == "exact":
        expected = str(answer_check.get("expected", "")).strip()
        case_sensitive = bool(answer_check.get("case_sensitive", False))
        lhs = text if case_sensitive else text.casefold()
        rhs = expected if case_sensitive else expected.casefold()
        if lhs != rhs:
            errors.append(f"expected exact answer {expected!r}, got {text!r}")
        return not errors, errors

    if check_type == "regex":
        pattern = str(answer_check.get("pattern") or "")
        if not text or re.search(pattern, text) is None:
            errors.append(f"answer did not match regex {pattern!r}")
        forbid = answer_check.get("forbid_pattern")
        if forbid and re.search(str(forbid), text) is not None:
            errors.append(f"answer matched forbidden regex {forbid!r}")
        return not errors, errors

    if check_type == "json":
        if not text:
            return False, ["empty response; expected JSON"]
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            return False, [f"response is not valid JSON-only output: {exc.msg}"]
        expected_type = answer_check.get("expected_type")
        if expected_type == "object" and not isinstance(parsed, dict):
            errors.append(f"expected JSON object, got {type(parsed).__name__}")
        elif expected_type == "array" and not isinstance(parsed, list):
            errors.append(f"expected JSON array, got {type(parsed).__name__}")
        if isinstance(parsed, dict):
            for req_key in answer_check.get("required_keys") or []:
                if req_key not in parsed:
                    errors.append(f"JSON missing required key '{req_key}'")
            for exp_key, exp_val in (answer_check.get("expected_values") or {}).items():
                actual_val = parsed.get(exp_key)
                if actual_val != exp_val or (isinstance(exp_val, bool) != isinstance(actual_val, bool)):
                    errors.append(f"JSON key '{exp_key}' expected {exp_val!r}, got {actual_val!r}")
        return not errors, errors

    return False, [f"unsupported answer_check type: {check_type!r}"]


def _expected_tool_names(turn_spec: dict[str, Any]) -> list[str]:
    names: list[str] = []
    if turn_spec.get("expected_tool"):
        names.append(str(turn_spec["expected_tool"]))
    for extra in turn_spec.get("expected_tools") or []:
        name = str(extra)
        if name not in names:
            names.append(name)
    return names


def score_turn(
    turn_spec: dict[str, Any],
    response_data: dict[str, Any],
    tool_schemas: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Score a single Ollama ``/api/chat`` response against a turn specification."""
    expect_tool = bool(turn_spec.get("expect_tool", False))
    message = response_data.get("message") if isinstance(response_data.get("message"), dict) else {}
    content = str(message.get("content") or "")
    tool_calls = extract_tool_calls(response_data)
    metrics = extract_ollama_metrics(response_data)
    produced = bool(tool_calls)

    result: dict[str, Any] = {
        "expect_tool": expect_tool,
        "tool_call_produced": produced,
        "tool_calls_count": len(tool_calls),
        "actual_tool": tool_calls[0]["name"] if produced else None,
        "actual_args": tool_calls[0]["arguments"] if produced else None,
        "assistant_content": content,
        "tool_name_correct": None,
        "schema_valid": None,
        "expected_args_matched": None,
        "args_accurate": None,
        "no_tool_correct": None,
        "answer_checked": False,
        "answer_correct": None,
        "skipped_prior_failure": False,
        "errors": [],
        **metrics,
    }

    if expect_tool:
        expected_names = _expected_tool_names(turn_spec)
        expected_args = dict(turn_spec.get("expected_args") or {})
        if not produced:
            result["tool_name_correct"] = False
            result["schema_valid"] = False
            result["expected_args_matched"] = False
            result["args_accurate"] = False
            result["errors"] = [f"expected tool call ({', '.join(expected_names)}), but model produced none"]
            return result

        first_call = tool_calls[0]
        call_name = first_call["name"]
        call_args = first_call["arguments"]
        parse_error = first_call["parse_error"]

        name_ok = call_name in expected_names if expected_names else bool(call_name)
        result["tool_name_correct"] = name_ok

        errors: list[str] = []
        if not name_ok:
            errors.append(f"expected tool {expected_names!r}, got {call_name!r}")

        schema = tool_schemas.get(call_name)
        if schema is None:
            schema_ok = False
            errors.append(f"unknown tool '{call_name}' not in registered tool schemas")
        else:
            schema_ok, schema_errors = validate_tool_arguments(call_args, schema, parse_error=parse_error)
            errors.extend(schema_errors)
        result["schema_valid"] = schema_ok

        if name_ok and not parse_error:
            args_ok, match_errors = match_expected_arguments(call_args, expected_args)
            errors.extend(match_errors)
        else:
            args_ok = False
        result["expected_args_matched"] = args_ok
        result["args_accurate"] = bool(name_ok and schema_ok and args_ok)
        result["errors"] = errors
        return result

    # No tool expected on this turn.
    no_tool_ok = not produced
    result["no_tool_correct"] = no_tool_ok
    errors = []
    if produced:
        errors.append(f"unexpected tool call '{tool_calls[0]['name']}' when no tool was expected")

    answer_check = turn_spec.get("answer_check")
    if isinstance(answer_check, dict):
        result["answer_checked"] = True
        if no_tool_ok:
            ans_ok, ans_errors = check_answer(content, answer_check)
            result["answer_correct"] = ans_ok
            errors.extend(ans_errors)
        else:
            result["answer_correct"] = False

    result["errors"] = errors
    return result


def _failed_turn_record(
    turn_spec: dict[str, Any], *, reason: str, skipped_prior_failure: bool = False
) -> dict[str, Any]:
    expect_tool = bool(turn_spec.get("expect_tool", False))
    has_answer_check = not expect_tool and isinstance(turn_spec.get("answer_check"), dict)
    return {
        "expect_tool": expect_tool,
        "tool_call_produced": False,
        "tool_calls_count": 0,
        "actual_tool": None,
        "actual_args": None,
        "assistant_content": "",
        "tool_name_correct": False if expect_tool else None,
        "schema_valid": False if expect_tool else None,
        "expected_args_matched": False if expect_tool else None,
        "args_accurate": False if expect_tool else None,
        "no_tool_correct": False if not expect_tool else None,
        "answer_checked": has_answer_check,
        "answer_correct": False if has_answer_check else None,
        "skipped_prior_failure": skipped_prior_failure,
        "errors": [reason],
        "load_time_s": None,
        "eval_count": None,
        "eval_duration_s": None,
        "eval_tokens_per_sec": None,
        "ollama_total_s": None,
    }


def post_ollama_chat(
    client: httpx.Client,
    host: str,
    payload: dict[str, Any],
    timeout: float,
) -> tuple[dict[str, Any], float]:
    """Send a single non-streaming ``/api/chat`` request and return ``(json_data, latency_s)``."""
    url = f"{host.rstrip('/')}/api/chat"
    started = time.perf_counter()
    response = client.post(url, json=payload, timeout=timeout)
    latency_s = time.perf_counter() - started
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Ollama response body must be a JSON object")
    if data.get("error"):
        raise RuntimeError(str(data["error"]))
    return data, latency_s


def run_single_task(
    *,
    client: httpx.Client,
    host: str,
    model: str,
    task: dict[str, Any],
    repeat_index: int,
    ollama_tools: list[dict[str, Any]],
    tool_schemas: dict[str, dict[str, Any]],
    system_prompt: str,
    timeout: float,
    think: bool = False,
) -> dict[str, Any]:
    """Execute one task (single-turn or multi-turn) for one model and repeat index."""
    effective_system = str(task.get("system_prompt") or system_prompt)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": effective_system},
        {"role": "user", "content": str(task["prompt"])},
    ]

    turn_specs: list[dict[str, Any]] = [task]
    follow_ups = list(task.get("follow_up_turns") or [])
    turn_specs.extend(follow_ups)

    turn_results: list[dict[str, Any]] = []
    total_latency_s = 0.0
    error_message: str | None = None

    for idx, turn_spec in enumerate(turn_specs):
        if idx > 0:
            prev_result = turn_results[-1]
            if not prev_result["tool_call_produced"]:
                turn_results.append(
                    _failed_turn_record(
                        turn_spec,
                        reason="skipped follow-up turn because prior turn produced no tool call",
                        skipped_prior_failure=True,
                    )
                )
                continue
            tool_result_text = str(turn_spec.get("tool_result") or "")
            messages.append({"role": "tool", "content": tool_result_text})
            if turn_spec.get("user_prompt"):
                messages.append({"role": "user", "content": str(turn_spec["user_prompt"])})

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "tools": ollama_tools,
            "stream": False,
            "think": think,
            "options": {"temperature": 0.0},
        }

        try:
            data, turn_latency_s = post_ollama_chat(client, host, payload, timeout=timeout)
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            error_message = str(exc)
            turn_results.append(_failed_turn_record(turn_spec, reason=f"request failed: {exc}"))
            for remaining in turn_specs[idx + 1 :]:
                turn_results.append(
                    _failed_turn_record(
                        remaining,
                        reason="skipped follow-up turn after request error",
                        skipped_prior_failure=True,
                    )
                )
            break

        total_latency_s += turn_latency_s
        scored = score_turn(turn_spec, data, tool_schemas)
        scored["turn_index"] = idx + 1
        scored["latency_s"] = round(turn_latency_s, 4)
        turn_results.append(scored)

        assistant_msg = data.get("message") if isinstance(data.get("message"), dict) else {}
        assistant_entry: dict[str, Any] = {
            "role": "assistant",
            "content": str(assistant_msg.get("content") or ""),
        }
        if assistant_msg.get("tool_calls"):
            assistant_entry["tool_calls"] = assistant_msg["tool_calls"]
        messages.append(assistant_entry)

    for idx, item in enumerate(turn_results, start=1):
        item.setdefault("turn_index", idx)

    return {
        "model": model,
        "task_id": str(task["id"]),
        "language": str(task.get("language") or "en"),
        "category": str(task.get("category") or ("multi_turn" if follow_ups else "tool_call")),
        "repeat": repeat_index,
        "latency_s": round(total_latency_s, 4),
        "error": error_message,
        "turns": turn_results,
    }


def _pct(passed: int, total: int) -> float | None:
    if total <= 0:
        return None
    return round(100.0 * passed / total, 2)


def _compute_overall_score(row: dict[str, Any]) -> float:
    weighted_total = 0.0
    active_weight = 0.0
    for key, weight in OVERALL_WEIGHTS.items():
        value = row.get(key)
        if value is not None:
            weighted_total += float(value) * weight
            active_weight += weight
    if active_weight <= 0.0:
        return 0.0
    return round(weighted_total / active_weight, 2)


def summarize_results(records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate per-task records into per-model metrics sorted by overall score."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(str(record["model"]), []).append(record)

    summary_rows: list[dict[str, Any]] = []
    for model, model_records in grouped.items():
        all_turns = [turn for rec in model_records for turn in rec.get("turns") or []]
        tool_turns = [t for t in all_turns if t.get("expect_tool") is True]
        no_tool_turns = [t for t in all_turns if t.get("expect_tool") is False]
        answer_turns = [t for t in all_turns if t.get("answer_checked") is True]

        latencies = [float(rec["latency_s"]) for rec in model_records if rec.get("latency_s") is not None]
        tps_values = [float(t["eval_tokens_per_sec"]) for t in all_turns if t.get("eval_tokens_per_sec") is not None]
        load_times = [float(t["load_time_s"]) for t in all_turns if t.get("load_time_s") is not None]

        row: dict[str, Any] = {
            "model": model,
            "tasks_run": len(model_records),
            "turns_evaluated": len(all_turns),
            "errors": sum(1 for rec in model_records if rec.get("error")),
            "tool_call_rate_pct": _pct(sum(1 for t in tool_turns if t.get("tool_call_produced")), len(tool_turns)),
            "tool_call_accuracy_pct": _pct(sum(1 for t in tool_turns if t.get("tool_name_correct")), len(tool_turns)),
            "args_accuracy_pct": _pct(sum(1 for t in tool_turns if t.get("args_accurate")), len(tool_turns)),
            "no_tool_precision_pct": _pct(
                sum(1 for t in no_tool_turns if t.get("no_tool_correct")), len(no_tool_turns)
            ),
            "answer_accuracy_pct": _pct(sum(1 for t in answer_turns if t.get("answer_correct")), len(answer_turns)),
            "median_latency_s": round(statistics.median(latencies), 3) if latencies else None,
            "tokens_per_sec": round(statistics.median(tps_values), 2) if tps_values else None,
            "median_load_time_s": round(statistics.median(load_times), 3) if load_times else None,
            "max_load_time_s": round(max(load_times), 3) if load_times else None,
        }
        row["overall_score"] = _compute_overall_score(row)
        summary_rows.append(row)

    summary_rows.sort(
        key=lambda r: (
            -float(r["overall_score"]),
            -float(r["args_accuracy_pct"] if r["args_accuracy_pct"] is not None else -1.0),
            -float(r["tool_call_accuracy_pct"] if r["tool_call_accuracy_pct"] is not None else -1.0),
            float(r["median_latency_s"]) if r["median_latency_s"] is not None else float("inf"),
            str(r["model"]),
        )
    )
    return summary_rows


def _fmt_metric(value: float | None, decimals: int = 1, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value:.{decimals}f}{suffix}"


def render_summary_markdown(
    summary_rows: Sequence[dict[str, Any]],
    *,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Render the sorted model evaluation summary as a Markdown table."""
    lines = [
        "# Local Model Evaluation Summary",
        "",
    ]
    if metadata:
        parts = []
        if metadata.get("timestamp_utc"):
            parts.append(f"Date (UTC): `{metadata['timestamp_utc']}`")
        if metadata.get("host"):
            parts.append(f"Host: `{metadata['host']}`")
        if metadata.get("tasks_count") is not None:
            parts.append(f"Tasks: `{metadata['tasks_count']}`")
        if metadata.get("repeat") is not None:
            parts.append(f"Repeats: `{metadata['repeat']}`")
        if parts:
            lines.append(" · ".join(parts))
            lines.append("")

    lines.extend(
        [
            "| Model | Tool-call acc % | Args acc % | No-tool prec % | Answer acc % | Median latency (s) | Tokens/s | Overall score |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in summary_rows:
        lines.append(
            "| `{model}` | {tool_acc} | {args_acc} | {no_tool} | {ans_acc} | {lat} | {tps} | **{overall}** |".format(
                model=row["model"],
                tool_acc=_fmt_metric(row.get("tool_call_accuracy_pct"), 1, "%"),
                args_acc=_fmt_metric(row.get("args_accuracy_pct"), 1, "%"),
                no_tool=_fmt_metric(row.get("no_tool_precision_pct"), 1, "%"),
                ans_acc=_fmt_metric(row.get("answer_accuracy_pct"), 1, "%"),
                lat=_fmt_metric(row.get("median_latency_s"), 2),
                tps=_fmt_metric(row.get("tokens_per_sec"), 1),
                overall=_fmt_metric(row.get("overall_score"), 2),
            )
        )

    lines.extend(
        [
            "",
            "Overall score weights: 35% tool-call accuracy, 35% argument accuracy, "
            "15% no-tool precision, 15% direct answer accuracy (renormalized over active categories).",
            "",
        ]
    )
    return "\n".join(lines)


def evaluate_models(
    *,
    models: Sequence[str],
    tasks: Sequence[dict[str, Any]],
    host: str = DEFAULT_HOST,
    repeat: int = DEFAULT_REPEAT,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    tools: Sequence[Tool] = DEFAULT_TOOLS,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    think: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Run the evaluation suite across ``models`` and return structured results and summary."""
    ollama_tools = build_ollama_tools(tools)
    tool_schemas = build_tool_schemas_map(tools)
    records: list[dict[str, Any]] = []

    client_kwargs: dict[str, Any] = {}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        for model in models:
            for repeat_index in range(1, repeat + 1):
                for task in tasks:
                    record = run_single_task(
                        client=client,
                        host=host,
                        model=model,
                        task=task,
                        repeat_index=repeat_index,
                        ollama_tools=ollama_tools,
                        tool_schemas=tool_schemas,
                        system_prompt=system_prompt,
                        timeout=timeout,
                        think=think,
                    )
                    records.append(record)

    summary = summarize_results(records)
    metadata = {
        "schema_version": 1,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "host": host.rstrip("/"),
        "models": list(models),
        "tasks_count": len(tasks),
        "repeat": repeat,
        "timeout": timeout,
        "think": think,
        "registered_tools": [tool.name for tool in tools],
    }
    return {
        "metadata": metadata,
        "summary": summary,
        "results": records,
    }


def _parse_models_csv(raw: str) -> list[str]:
    models = [item.strip() for item in raw.split(",") if item.strip()]
    if not models:
        raise argparse.ArgumentTypeError("--models must contain at least one model name")
    return models


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse and validate CLI arguments for the local model evaluation harness."""
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate local Ollama models on TrinaxAI agent tool-calling, argument schema "
            "validity, no-tool precision, direct answer quality, and inference speed."
        )
    )
    parser.add_argument(
        "--models",
        required=True,
        type=_parse_models_csv,
        help="Comma-separated Ollama model names (for example: qwen3.5:4b,gemma4:e4b).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("OLLAMA_HOST", DEFAULT_HOST),
        help=f"Ollama base URL (default: {DEFAULT_HOST}).",
    )
    parser.add_argument(
        "--tasks",
        type=Path,
        default=DEFAULT_TASKS_PATH,
        help=f"Path to evaluation tasks JSON file (default: {DEFAULT_TASKS_PATH}).",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=DEFAULT_REPEAT,
        help=f"Number of repetitions per task and model (default: {DEFAULT_REPEAT}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Per-request HTTP timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS}).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"Output directory for results.json and summary.md (default: {DEFAULT_OUT_DIR}).",
    )
    parser.add_argument(
        "--think",
        action="store_true",
        default=False,
        help="Enable Ollama thinking mode during evaluation (default: disabled to match AgentEngine).",
    )
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be >= 1")
    if args.timeout <= 0:
        parser.error("--timeout must be > 0")
    args.host = str(args.host).strip().rstrip("/")
    if not args.host.startswith(("http://", "https://")):
        parser.error("--host must start with http:// or https://")
    return args


def write_outputs(out_dir: Path, payload: dict[str, Any]) -> tuple[Path, Path]:
    """Write ``results.json`` and ``summary.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.json"
    summary_path = out_dir / "summary.md"
    results_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary_md = render_summary_markdown(payload["summary"], metadata=payload.get("metadata"))
    summary_path.write_text(summary_md, encoding="utf-8")
    return results_path, summary_path


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    tasks = load_tasks(args.tasks)
    payload = evaluate_models(
        models=args.models,
        tasks=tasks,
        host=args.host,
        repeat=args.repeat,
        timeout=args.timeout,
        think=args.think,
        transport=transport,
    )
    results_path, summary_path = write_outputs(args.out, payload)
    print(render_summary_markdown(payload["summary"], metadata=payload.get("metadata")))
    print(f"Wrote {results_path} and {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
