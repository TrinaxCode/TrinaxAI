# Local Model Evaluation Harness

<p align="center"><sub><strong>English</strong> · <a href="MODEL_EVALUATION.es.md">Español</a></sub></p>
<p align="center"><sub><a href="https://www.trinaxai.app/">Website</a> · <a href="README.md">Documentation</a> · <a href="MODEL_BENCHMARK.md">Model Benchmark</a> · <a href="../README.md">Home</a></sub></p>

`scripts/eval_agent_models.py` measures how reliably local Ollama models perform as the TrinaxAI agent and direct-chat model. It sends real agent tool schemas imported directly from `trinaxai_agent/tools.py` to Ollama's `/api/chat` endpoint (`stream: false`, `temperature: 0.0`) and scores tool selection, argument schema validity, multi-turn follow-through, abstention on plain Q&A, short answer accuracy, latency, load time, and evaluation throughput (`tokens/s`).

Local measurements establish evidence for hardware-constrained profiles (`8gb`, `16gb`, `32gb`, `64gb`). For larger models that exceed local hardware memory, combine these local results with public coding and tool-calling benchmarks when selecting top-tier profile recommendations.

## Prerequisites

- A running Ollama instance (default `http://127.0.0.1:11434`).
- The candidate models pulled locally (`ollama pull <model>`).
- The project Python environment (`.venv/bin/python`, which includes `httpx`).

## Usage

Run the harness against one or more comma-separated Ollama models:

```bash
.venv/bin/python scripts/eval_agent_models.py \
  --models qwen3.5:4b,gemma4:e4b \
  --repeat 2 \
  --timeout 120 \
  --out storage/eval_agent_models
```

### CLI Options

| Flag | Default | Description |
|---|---|---|
| `--models` | required | Comma-separated list of Ollama model names to evaluate. |
| `--host` | `http://127.0.0.1:11434` (or `OLLAMA_HOST`) | Base URL of the Ollama server. |
| `--tasks` | `scripts/eval_tasks/agent_tasks.json` | Path to a JSON task suite file. |
| `--repeat` | `2` | Number of repetitions per task and model (`>= 1`). |
| `--timeout` | `120.0` | Per-request HTTP timeout in seconds (`> 0`). |
| `--out` | `storage/eval_agent_models` | Output directory for `results.json` and `summary.md`. |
| `--think` | `false` | Enable Ollama thinking mode (disabled by default to match `AgentEngine`). |

## Bundled Task Suite

The bundled suite at `scripts/eval_tasks/agent_tasks.json` contains 22 bilingual tasks (English and Spanish) covering:

- **Every registered core agent tool**: `read_file`, `write_file`, `edit_file`, `list_dir`, `glob`, `grep`, `run_command`, and `git`.
- **Multi-turn tool flows**: two-step `read_file` -> `edit_file` tasks in both English and Spanish where the harness feeds a simulated tool result back as a `role: "tool"` message and verifies the follow-up edit call.
- **No-tool plain Q&A with answer checks**: 5 direct questions (English and Spanish arithmetic, Spanish explanation to a Spanish prompt, strict JSON-only output, and a short API concept question) that verify the model avoids unnecessary tool calls and follows explicit formatting constraints.

Because the harness imports `DEFAULT_TOOLS` dynamically from `trinaxai_agent/tools.py`, any newly registered agent tools are automatically included in the Ollama `tools` payload.

### Custom Task Format

Custom JSON files passed to `--tasks` contain a `"tasks"` array. Each task defines its initial prompt, whether a tool call is expected, expected tool/arguments or an `answer_check`, and optional `follow_up_turns`:

```json
{
  "schema_version": 1,
  "tasks": [
    {
      "id": "custom-multi-turn",
      "language": "en",
      "category": "multi_turn",
      "prompt": "Read `config.py` and change `DEBUG = True` to `DEBUG = False`.",
      "expect_tool": true,
      "expected_tool": "read_file",
      "expected_args": { "path": { "contains": "config.py" } },
      "follow_up_turns": [
        {
          "tool_result": "1: DEBUG = True\n",
          "expect_tool": true,
          "expected_tool": "edit_file",
          "expected_args": {
            "path": { "contains": "config.py" },
            "old": { "contains": "DEBUG = True" },
            "new": { "contains": "DEBUG = False" }
          }
        }
      ]
    }
  ]
}
```

## Scoring and Outputs

Each run writes two files to `--out`:

- `<out>/results.json`: full metadata, sorted per-model summary, and detailed per-task/per-repeat/per-turn records (including raw tool calls, schema validation errors, wall-clock latency, Ollama `load_duration`, and `eval_count` / `eval_duration` throughput).
- `<out>/summary.md`: a Markdown comparison table sorted descending by overall score.

### Metrics

| Metric | Definition |
|---|---|
| **Tool-call acc %** | Percentage of tool-expected turns where a native tool call was produced with the expected tool name. |
| **Args acc %** | Percentage of tool-expected turns where the tool name matched, arguments satisfied the tool's JSON Schema (required keys, types, no unknown keys), and key values matched task assertions. |
| **No-tool prec %** | Percentage of plain Q&A turns where the model produced no tool call. |
| **Answer acc %** | Percentage of answer-checked no-tool turns that passed both no-tool precision and the `exact`, `regex`, or `json` answer check. |
| **Median latency (s)** | Median wall-clock seconds per task run. |
| **Tokens/s** | Median generation throughput computed from Ollama's `eval_count / (eval_duration / 1e9)`. |
| **Overall score** | Weighted composite: `35%` tool-call accuracy + `35%` argument accuracy + `15%` no-tool precision + `15%` answer accuracy (renormalized over active categories when a custom suite omits a category). |

## Running the Unit Tests

The scoring functions, multi-turn message flow, summary sorting, and CLI parser are unit-tested with mocked HTTP (`httpx.MockTransport`) without requiring a live Ollama server:

```bash
.venv/bin/python -m pytest -q tests/test_eval_agent_models.py
```

[Spanish version](MODEL_EVALUATION.es.md) · [Documentation index](README.md)
