from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from scripts import eval_agent_models as harness
from trinaxai_agent.tools import DEFAULT_TOOLS, Tool


def _ollama_response(
    *,
    content: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
    load_duration_ns: int = 250_000_000,
    eval_count: int = 40,
    eval_duration_ns: int = 1_000_000_000,
    total_duration_ns: int = 1_500_000_000,
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "model": "test-model",
        "message": message,
        "done": True,
        "load_duration": load_duration_ns,
        "eval_count": eval_count,
        "eval_duration": eval_duration_ns,
        "total_duration": total_duration_ns,
    }


def test_build_ollama_tools_uses_default_tools_and_tolerates_extra_tools() -> None:
    schemas = harness.build_ollama_tools()
    names = {item["function"]["name"] for item in schemas}
    core_names = {"read_file", "write_file", "edit_file", "list_dir", "glob", "grep", "run_command", "git"}
    assert core_names.issubset(names)
    assert len(schemas) == len(DEFAULT_TOOLS)

    extra = Tool(
        name="custom_future_tool",
        description="Added later by another unit.",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        handler=lambda _root, **_kwargs: "",
        dangerous=False,
    )
    extended = harness.build_ollama_tools((*DEFAULT_TOOLS, extra))
    assert "custom_future_tool" in {item["function"]["name"] for item in extended}


def test_score_turn_correct_tool_call() -> None:
    tool_schemas = harness.build_tool_schemas_map()
    task_spec = {
        "expect_tool": True,
        "expected_tool": "read_file",
        "expected_args": {"path": {"contains": "README.md"}},
    }
    response = _ollama_response(
        tool_calls=[{"function": {"name": "read_file", "arguments": {"path": "README.md", "limit": 20}}}]
    )

    score = harness.score_turn(task_spec, response, tool_schemas)
    assert score["tool_call_produced"] is True
    assert score["tool_name_correct"] is True
    assert score["schema_valid"] is True
    assert score["expected_args_matched"] is True
    assert score["args_accurate"] is True
    assert score["errors"] == []


def test_score_turn_wrong_tool_name() -> None:
    tool_schemas = harness.build_tool_schemas_map()
    task_spec = {
        "expect_tool": True,
        "expected_tool": "grep",
        "expected_args": {"pattern": "AgentEngine"},
    }
    response = _ollama_response(tool_calls=[{"function": {"name": "glob", "arguments": {"pattern": "*.py"}}}])

    score = harness.score_turn(task_spec, response, tool_schemas)
    assert score["tool_call_produced"] is True
    assert score["tool_name_correct"] is False
    assert score["args_accurate"] is False


def test_score_turn_missing_tool_call_when_expected() -> None:
    tool_schemas = harness.build_tool_schemas_map()
    task_spec = {
        "expect_tool": True,
        "expected_tool": "list_dir",
        "expected_args": {},
    }
    response = _ollama_response(content="I would list the directory for you.")

    score = harness.score_turn(task_spec, response, tool_schemas)
    assert score["tool_call_produced"] is False
    assert score["tool_name_correct"] is False
    assert score["args_accurate"] is False


@pytest.mark.parametrize(
    ("tool_name", "raw_arguments", "expected_args", "expected_schema_valid"),
    [
        # Missing required key
        ("read_file", {}, {"path": "README.md"}, False),
        # Wrong primitive type (bool is not an integer in JSON Schema)
        ("read_file", {"path": "README.md", "limit": True}, {"path": "README.md"}, False),
        # Hallucinated unknown parameter
        ("read_file", {"path": "README.md", "file_path": "README.md"}, {"path": "README.md"}, False),
        # Wrong array item type for git.args
        ("git", {"args": ["log", 5]}, {"args": {"list_prefix": ["log"]}}, False),
        # Malformed JSON string in arguments
        ("read_file", "{not-json", {"path": "README.md"}, False),
        # Schema-valid but wrong expected value
        ("read_file", {"path": "other.py"}, {"path": "README.md"}, True),
    ],
)
def test_score_turn_bad_arguments(
    tool_name: str,
    raw_arguments: Any,
    expected_args: dict[str, Any],
    expected_schema_valid: bool,
) -> None:
    tool_schemas = harness.build_tool_schemas_map()
    task_spec = {
        "expect_tool": True,
        "expected_tool": tool_name,
        "expected_args": expected_args,
    }
    response = _ollama_response(tool_calls=[{"function": {"name": tool_name, "arguments": raw_arguments}}])

    score = harness.score_turn(task_spec, response, tool_schemas)
    assert score["tool_call_produced"] is True
    assert score["tool_name_correct"] is True
    assert score["schema_valid"] is expected_schema_valid
    assert score["args_accurate"] is False
    assert score["errors"]


def test_score_turn_accepts_json_string_arguments_and_optional_arg_matcher() -> None:
    tool_schemas = harness.build_tool_schemas_map()
    task_spec = {
        "expect_tool": True,
        "expected_tool": "list_dir",
        "expected_args": {"path": {"optional": True, "one_of": [".", "./", ""]}},
    }
    response_omitted = _ollama_response(tool_calls=[{"function": {"name": "list_dir", "arguments": "{}"}}])
    score_omitted = harness.score_turn(task_spec, response_omitted, tool_schemas)
    assert score_omitted["args_accurate"] is True

    response_wrong = _ollama_response(tool_calls=[{"function": {"name": "list_dir", "arguments": {"path": "src"}}}])
    score_wrong = harness.score_turn(task_spec, response_wrong, tool_schemas)
    assert score_wrong["args_accurate"] is False


def test_score_turn_unexpected_tool_call_on_no_tool_task() -> None:
    tool_schemas = harness.build_tool_schemas_map()
    task_spec = {
        "expect_tool": False,
        "answer_check": {"type": "exact", "expected": "391"},
    }
    response = _ollama_response(
        content="391",
        tool_calls=[{"function": {"name": "run_command", "arguments": {"command": "python -c 'print(17*23)'"}}}],
    )

    score = harness.score_turn(task_spec, response, tool_schemas)
    assert score["tool_call_produced"] is True
    assert score["no_tool_correct"] is False
    assert score["answer_checked"] is True
    assert score["answer_correct"] is False


def test_score_answer_checks_exact_regex_and_json_only() -> None:
    tool_schemas = harness.build_tool_schemas_map()

    exact_task = {"expect_tool": False, "answer_check": {"type": "exact", "expected": "391"}}
    assert harness.score_turn(exact_task, _ollama_response(content=" 391 \n"), tool_schemas)["answer_correct"] is True
    assert (
        harness.score_turn(exact_task, _ollama_response(content="The answer is 391"), tool_schemas)["answer_correct"]
        is False
    )

    spanish_task = {
        "expect_tool": False,
        "answer_check": {
            "type": "regex",
            "pattern": r"(?i)\b(?:recurso|p[aá]gina|servidor|encontr)\b",
            "forbid_pattern": r"(?i)^\s*HTTP\s+404\s+means\b",
        },
    }
    assert (
        harness.score_turn(
            spanish_task,
            _ollama_response(content="HTTP 404 indica que el servidor no encontró el recurso solicitado."),
            tool_schemas,
        )["answer_correct"]
        is True
    )
    assert (
        harness.score_turn(
            spanish_task,
            _ollama_response(content="HTTP 404 means the page was not found."),
            tool_schemas,
        )["answer_correct"]
        is False
    )

    json_task = {
        "expect_tool": False,
        "answer_check": {
            "type": "json",
            "expected_type": "object",
            "required_keys": ["status", "count"],
            "expected_values": {"status": "ok", "count": 3},
        },
    }
    assert (
        harness.score_turn(json_task, _ollama_response(content='{"status": "ok", "count": 3}'), tool_schemas)[
            "answer_correct"
        ]
        is True
    )
    # Wrapped in markdown fences is NOT JSON-only output
    assert (
        harness.score_turn(
            json_task, _ollama_response(content='```json\n{"status": "ok", "count": 3}\n```'), tool_schemas
        )["answer_correct"]
        is False
    )
    assert (
        harness.score_turn(json_task, _ollama_response(content='{"status": "ok", "count": 4}'), tool_schemas)[
            "answer_correct"
        ]
        is False
    )


def test_extract_ollama_metrics() -> None:
    metrics = harness.extract_ollama_metrics(
        {
            "load_duration": 500_000_000,
            "eval_count": 50,
            "eval_duration": 2_000_000_000,
            "total_duration": 3_000_000_000,
        }
    )
    assert metrics["load_time_s"] == pytest.approx(0.5)
    assert metrics["eval_tokens_per_sec"] == pytest.approx(25.0)
    assert metrics["ollama_total_s"] == pytest.approx(3.0)

    empty = harness.extract_ollama_metrics({"eval_count": 0, "eval_duration": 0})
    assert empty["load_time_s"] is None
    assert empty["eval_tokens_per_sec"] is None


def test_multi_turn_flow_sends_tool_result_and_scores_next_step() -> None:
    recorded_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        recorded_payloads.append(payload)
        if len(recorded_payloads) == 1:
            return httpx.Response(
                200,
                json=_ollama_response(
                    tool_calls=[{"function": {"name": "read_file", "arguments": {"path": "src/version.py"}}}]
                ),
            )
        return httpx.Response(
            200,
            json=_ollama_response(
                tool_calls=[
                    {
                        "function": {
                            "name": "edit_file",
                            "arguments": {
                                "path": "src/version.py",
                                "old": 'VERSION = "1.0.0"',
                                "new": 'VERSION = "1.1.0"',
                            },
                        }
                    }
                ]
            ),
        )

    task = {
        "id": "multi-read-edit",
        "language": "en",
        "category": "multi_turn",
        "prompt": 'Read src/version.py and bump VERSION to "1.1.0".',
        "expect_tool": True,
        "expected_tool": "read_file",
        "expected_args": {"path": {"contains": "version.py"}},
        "follow_up_turns": [
            {
                "tool_result": '1: VERSION = "1.0.0"\n',
                "expect_tool": True,
                "expected_tool": "edit_file",
                "expected_args": {
                    "path": {"contains": "version.py"},
                    "old": {"contains": "1.0.0"},
                    "new": {"contains": "1.1.0"},
                },
            }
        ],
    }

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = harness.run_single_task(
            client=client,
            host="http://127.0.0.1:11434",
            model="qwen-test",
            task=task,
            repeat_index=1,
            ollama_tools=harness.build_ollama_tools(),
            tool_schemas=harness.build_tool_schemas_map(),
            system_prompt=harness.DEFAULT_SYSTEM_PROMPT,
            timeout=30.0,
        )

    assert len(recorded_payloads) == 2
    turn2_messages = recorded_payloads[1]["messages"]
    assert turn2_messages[-2]["role"] == "assistant"
    assert turn2_messages[-2]["tool_calls"][0]["function"]["name"] == "read_file"
    assert turn2_messages[-1] == {"role": "tool", "content": '1: VERSION = "1.0.0"\n'}
    assert len(result["turns"]) == 2
    assert all(turn["tool_name_correct"] and turn["args_accurate"] for turn in result["turns"])


def test_multi_turn_stops_follow_up_when_first_turn_misses_tool_call() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_ollama_response(content="I cannot edit files."))

    task = {
        "id": "multi-miss",
        "language": "en",
        "category": "multi_turn",
        "prompt": "Read and edit src/version.py.",
        "expect_tool": True,
        "expected_tool": "read_file",
        "expected_args": {"path": {"contains": "version.py"}},
        "follow_up_turns": [
            {
                "tool_result": '1: VERSION = "1.0.0"\n',
                "expect_tool": True,
                "expected_tool": "edit_file",
                "expected_args": {"path": {"contains": "version.py"}},
            }
        ],
    }

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = harness.run_single_task(
            client=client,
            host="http://127.0.0.1:11434",
            model="weak-model",
            task=task,
            repeat_index=1,
            ollama_tools=harness.build_ollama_tools(),
            tool_schemas=harness.build_tool_schemas_map(),
            system_prompt=harness.DEFAULT_SYSTEM_PROMPT,
            timeout=30.0,
        )

    assert calls == 1
    assert len(result["turns"]) == 2
    assert result["turns"][0]["tool_call_produced"] is False
    assert result["turns"][1]["skipped_prior_failure"] is True
    assert result["turns"][1]["tool_name_correct"] is False
    assert result["turns"][1]["args_accurate"] is False


def test_aggregate_and_sort_summary_table() -> None:
    records = [
        {
            "model": "model-low",
            "task_id": "t1",
            "repeat": 1,
            "latency_s": 2.0,
            "error": None,
            "turns": [
                {
                    "expect_tool": True,
                    "tool_call_produced": True,
                    "tool_name_correct": False,
                    "args_accurate": False,
                    "no_tool_correct": None,
                    "answer_checked": False,
                    "answer_correct": None,
                    "eval_tokens_per_sec": 30.0,
                    "load_time_s": 0.4,
                }
            ],
        },
        {
            "model": "model-low",
            "task_id": "t2",
            "repeat": 1,
            "latency_s": 1.0,
            "error": None,
            "turns": [
                {
                    "expect_tool": False,
                    "tool_call_produced": False,
                    "tool_name_correct": None,
                    "args_accurate": None,
                    "no_tool_correct": True,
                    "answer_checked": True,
                    "answer_correct": False,
                    "eval_tokens_per_sec": 40.0,
                    "load_time_s": 0.2,
                }
            ],
        },
        {
            "model": "model-high",
            "task_id": "t1",
            "repeat": 1,
            "latency_s": 1.2,
            "error": None,
            "turns": [
                {
                    "expect_tool": True,
                    "tool_call_produced": True,
                    "tool_name_correct": True,
                    "args_accurate": True,
                    "no_tool_correct": None,
                    "answer_checked": False,
                    "answer_correct": None,
                    "eval_tokens_per_sec": 55.0,
                    "load_time_s": 0.3,
                }
            ],
        },
        {
            "model": "model-high",
            "task_id": "t2",
            "repeat": 1,
            "latency_s": 0.8,
            "error": None,
            "turns": [
                {
                    "expect_tool": False,
                    "tool_call_produced": False,
                    "tool_name_correct": None,
                    "args_accurate": None,
                    "no_tool_correct": True,
                    "answer_checked": True,
                    "answer_correct": True,
                    "eval_tokens_per_sec": 65.0,
                    "load_time_s": 0.1,
                }
            ],
        },
    ]

    summary = harness.summarize_results(records)
    assert [row["model"] for row in summary] == ["model-high", "model-low"]
    assert summary[0]["overall_score"] == pytest.approx(100.0)
    assert summary[0]["tool_call_accuracy_pct"] == pytest.approx(100.0)
    assert summary[0]["args_accuracy_pct"] == pytest.approx(100.0)
    assert summary[0]["no_tool_precision_pct"] == pytest.approx(100.0)
    assert summary[0]["answer_accuracy_pct"] == pytest.approx(100.0)
    assert summary[0]["median_latency_s"] == pytest.approx(1.0)
    assert summary[0]["tokens_per_sec"] == pytest.approx(60.0)
    assert summary[1]["overall_score"] < summary[0]["overall_score"]

    markdown = harness.render_summary_markdown(summary)
    assert "Model" in markdown
    assert "Tool-call acc %" in markdown
    assert "Args acc %" in markdown
    assert "No-tool prec %" in markdown
    assert "Answer acc %" in markdown
    assert "Median latency (s)" in markdown
    assert "Tokens/s" in markdown
    assert "Overall score" in markdown
    assert markdown.index("model-high") < markdown.index("model-low")


def test_parse_args_and_validation(tmp_path: Path) -> None:
    args = harness.parse_args(
        [
            "--models",
            "qwen3.5:4b, gemma4:e4b",
            "--host",
            "http://127.0.0.1:11434/",
            "--tasks",
            str(tmp_path / "tasks.json"),
            "--repeat",
            "3",
            "--timeout",
            "45",
            "--out",
            str(tmp_path / "out"),
        ]
    )
    assert args.models == ["qwen3.5:4b", "gemma4:e4b"]
    assert args.host == "http://127.0.0.1:11434"
    assert args.tasks == tmp_path / "tasks.json"
    assert args.repeat == 3
    assert args.timeout == pytest.approx(45.0)
    assert args.out == tmp_path / "out"

    with pytest.raises(SystemExit):
        harness.parse_args(["--models", "   "])
    with pytest.raises(SystemExit):
        harness.parse_args(["--models", "m1", "--repeat", "0"])
    with pytest.raises(SystemExit):
        harness.parse_args(["--models", "m1", "--timeout", "0"])


def test_main_writes_results_json_and_summary_md_and_handles_http_errors(tmp_path: Path) -> None:
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "tasks": [
                    {
                        "id": "t-read",
                        "language": "en",
                        "category": "tool_call",
                        "prompt": "Read README.md",
                        "expect_tool": True,
                        "expected_tool": "read_file",
                        "expected_args": {"path": "README.md"},
                    },
                    {
                        "id": "t-math",
                        "language": "en",
                        "category": "no_tool",
                        "prompt": "What is 2+2?",
                        "expect_tool": False,
                        "answer_check": {"type": "exact", "expected": "4"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        model = body["model"]
        prompt = body["messages"][-1]["content"]
        if model == "broken-model":
            return httpx.Response(500, text="model load failed")
        if "README.md" in prompt:
            return httpx.Response(
                200,
                json=_ollama_response(
                    tool_calls=[{"function": {"name": "read_file", "arguments": {"path": "README.md"}}}]
                ),
            )
        return httpx.Response(200, json=_ollama_response(content="4"))

    out_dir = tmp_path / "report"
    exit_code = harness.main(
        [
            "--models",
            "broken-model,good-model",
            "--tasks",
            str(tasks_file),
            "--repeat",
            "2",
            "--out",
            str(out_dir),
        ],
        transport=httpx.MockTransport(handler),
    )

    assert exit_code == 0
    results_path = out_dir / "results.json"
    summary_path = out_dir / "summary.md"
    assert results_path.is_file()
    assert summary_path.is_file()

    payload = json.loads(results_path.read_text(encoding="utf-8"))
    assert len(payload["results"]) == 8  # 2 models * 2 tasks * 2 repeats
    assert [row["model"] for row in payload["summary"]] == ["good-model", "broken-model"]
    assert payload["summary"][0]["overall_score"] == pytest.approx(100.0)
    assert payload["summary"][1]["overall_score"] == pytest.approx(0.0)

    summary_text = summary_path.read_text(encoding="utf-8")
    assert summary_text.index("good-model") < summary_text.index("broken-model")


def test_bundled_tasks_cover_all_core_tools_bilingual_multi_turn_and_answer_checks() -> None:
    tasks = harness.load_tasks(harness.DEFAULT_TASKS_PATH)
    assert 18 <= len(tasks) <= 25

    languages = {task["language"] for task in tasks}
    assert {"en", "es"}.issubset(languages)

    expected_tools: set[str] = set()
    multi_turn_count = 0
    no_tool_with_answer_check = 0
    ids: set[str] = set()
    for task in tasks:
        assert task["id"] not in ids
        ids.add(task["id"])
        if task.get("expect_tool"):
            expected_tools.add(task["expected_tool"])
        for follow in task.get("follow_up_turns") or []:
            multi_turn_count += 1
            if follow.get("expect_tool"):
                expected_tools.add(follow["expected_tool"])
        if not task.get("expect_tool") and task.get("answer_check"):
            no_tool_with_answer_check += 1

    core_tools = {"read_file", "write_file", "edit_file", "list_dir", "glob", "grep", "run_command", "git"}
    assert core_tools.issubset(expected_tools)
    assert multi_turn_count >= 2
    assert 3 <= no_tool_with_answer_check <= 5


def test_argument_matchers_and_schema_types_edge_cases() -> None:
    schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "count": {"type": "integer"},
            "ratio": {"type": "number"},
            "flag": {"type": "boolean"},
            "meta": {"type": "object"},
            "items": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["text", "items"],
    }
    valid, errors = harness.validate_tool_arguments(
        {"text": "hello", "count": 2, "ratio": 1.5, "flag": True, "meta": {"a": 1}, "items": ["x", "y"]},
        schema,
    )
    assert valid is True
    assert errors == []

    bad, bad_errors = harness.validate_tool_arguments(
        {"text": "hello", "ratio": True, "flag": "yes", "meta": [], "items": "not-list"},
        schema,
    )
    assert bad is False
    assert len(bad_errors) == 4

    ok, match_errors = harness.match_expected_arguments(
        {"cmd": "pytest -q tests/test_core.py", "args": ["commit", "-m", "fix bug"]},
        {
            "cmd": {"contains_all": ["pytest", "test_core"], "regex": r"-q\s+tests/"},
            "args": {"list_contains": "-m", "list_contains_all": ["commit", "-m"], "non_empty": True},
        },
    )
    assert ok is True
    assert match_errors == []

    fail, fail_errors = harness.match_expected_arguments(
        {"cmd": "echo hi", "args": []},
        {
            "cmd": {"equals": "pytest"},
            "args": {"list_contains": "status", "non_empty": True},
        },
    )
    assert fail is False
    assert len(fail_errors) == 3


def test_unknown_tool_and_ollama_error_payload_and_load_tasks_variants(tmp_path: Path) -> None:
    tool_schemas = harness.build_tool_schemas_map()
    score = harness.score_turn(
        {"expect_tool": True, "expected_tool": "read_file", "expected_args": {"path": "a.py"}},
        _ollama_response(tool_calls=[{"function": {"name": "invented_tool", "arguments": {"path": "a.py"}}}]),
        tool_schemas,
    )
    assert score["tool_name_correct"] is False
    assert score["schema_valid"] is False
    assert score["args_accurate"] is False

    # Ollama HTTP 200 with {"error": "..."} is handled cleanly per task
    def error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "model 'missing' not found"})

    task = {
        "id": "t-err",
        "language": "en",
        "category": "tool_call",
        "prompt": "Read README.md",
        "expect_tool": True,
        "expected_tool": "read_file",
        "expected_args": {"path": "README.md"},
    }
    with httpx.Client(transport=httpx.MockTransport(error_handler)) as client:
        result = harness.run_single_task(
            client=client,
            host="http://127.0.0.1:11434",
            model="missing",
            task=task,
            repeat_index=1,
            ollama_tools=harness.build_ollama_tools(),
            tool_schemas=tool_schemas,
            system_prompt=harness.DEFAULT_SYSTEM_PROMPT,
            timeout=10.0,
        )
    assert result["error"] == "model 'missing' not found"
    assert result["turns"][0]["args_accurate"] is False

    # load_tasks accepts a plain list and rejects invalid shapes
    list_path = tmp_path / "list.json"
    list_path.write_text(json.dumps([task]), encoding="utf-8")
    assert len(harness.load_tasks(list_path)) == 1

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"not_tasks": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="tasks"):
        harness.load_tasks(bad_path)

    # Summary renormalizes weights when only tool tasks exist
    summary = harness.summarize_results([result])
    assert summary[0]["no_tool_precision_pct"] is None
    assert summary[0]["answer_accuracy_pct"] is None
    assert summary[0]["overall_score"] == 0.0
    md = harness.render_summary_markdown(summary)
    assert "n/a" in md

    with pytest.raises(SystemExit):
        harness.parse_args(["--models", "m1", "--host", "ftp://bad"])
