from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

from trinaxai_cli.commands import ask, chat
from trinaxai_cli.config import CLIConfig
from trinaxai_cli.ui import SlashCommandCompleter


def test_slash_command_completer_opens_on_slash_and_filters() -> None:
    from prompt_toolkit.completion import CompleteEvent
    from prompt_toolkit.document import Document

    completer = SlashCommandCompleter(
        (("/agent", "Agentic mode"), ("/auto", "Automatic routing"), ("/web", "Web search"))
    )
    all_names = [item.text for item in completer.get_completions(Document("/", cursor_position=1), CompleteEvent())]
    filtered = [item.text for item in completer.get_completions(Document("/ag", cursor_position=3), CompleteEvent())]

    assert all_names == ["/agent", "/auto", "/web"]
    assert filtered == ["/agent"]


def test_bare_slash_prints_the_command_menu() -> None:
    ui = FakeUI()

    handled, exit_code = chat._handle_slash("/", [], object(), ui, CLIConfig(), chat.ChatState())

    assert handled is True
    assert exit_code is None
    assert "Slash commands:" in ui.output
    assert "/research" in ui.output


def test_cli_thinking_toggle_is_explicit_and_persistable() -> None:
    from trinaxai_cli.commands import chat_slash

    ui = FakeUI()
    config = SimpleNamespace(thinking_enabled=True)
    state = chat.ChatState(thinking=True)

    handled, exit_code = chat_slash.handle_slash("/thinking off", [], object(), ui, config, state)
    assert handled is True
    assert exit_code is None
    assert state.thinking is False
    assert config.thinking_enabled is False

    chat_slash.handle_slash("/thinking on", [], object(), ui, config, state)
    assert state.thinking is True
    assert config.thinking_enabled is True


def test_prepare_local_image_uses_the_existing_ollama_message_shape(tmp_path: Path) -> None:
    image = tmp_path / "photo.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nsmall-image")

    attachment = chat.prepare_local_file(image, "What is visible?")

    assert attachment["kind"] == "image"
    assert attachment["name"] == "photo.png"
    assert attachment["message"]["content"] == "What is visible?"
    assert attachment["message"]["images"]


class FakeResponse:
    status_code = 200

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def iter_lines(self) -> Iterator[str]:
        yield from self.lines


class FakeClient:
    def __init__(self, response: FakeResponse, *, models: list[dict[str, Any]] | None = None) -> None:
        self.response = response
        self.base_url = ""
        self.ensure_reachable = lambda: None
        self.payload: dict[str, Any] = {}
        self.models = models or []
        self.collections = [
            {"id": "default", "name": "General Knowledge"},
            {"id": "code", "name": "Code Projects"},
        ]
        self.relevant_memories: list[dict[str, Any]] = []

    def stream_ollama(self, base_url: str, body: dict[str, Any], *, timeout: float) -> FakeResponse:
        self.base_url = base_url
        self.payload = body
        return self.response

    def list_ollama_models(self, base_url: str) -> list[dict[str, Any]]:
        self.base_url = base_url
        return self.models

    def list_collections(self) -> list[dict[str, Any]]:
        return self.collections

    def memory_context(self, _query: str) -> list[dict[str, Any]]:
        return self.relevant_memories


def test_rag_stream_payload_forces_knowledge_mode() -> None:
    response = FakeResponse(['data: {"choices":[{"delta":{"content":"ok"}}]}', "data: [DONE]"])
    client = FakeClient(response)
    client._client = SimpleNamespace(stream=lambda *args, **kwargs: response)

    chat._stream_from_rag(client, FakeUI(), [{"role": "user", "content": "marker"}], ["docs"])

    # Capture the shared constructor used by both ask and chat.
    def capture(_method, _path, **kwargs):
        client.payload = kwargs["json"]
        return response

    client._client.stream = capture
    chat._stream_from_rag(client, FakeUI(), [{"role": "user", "content": "marker"}], ["docs"])
    assert client.payload["mode"] == "knowledge"
    assert client.payload["collections"] == ["docs"]


def test_stream_answer_injects_only_relevant_memory_into_general_cli(monkeypatch) -> None:
    client = FakeClient(FakeResponse([json.dumps({"message": {"content": "ok"}, "done": True})]))
    client.relevant_memories = [{"id": "pref", "kind": "preference", "text": "Prefiere ejemplos en Python."}]
    ui = FakeUI()
    monkeypatch.setattr(chat._system, "env_value", lambda _key: "")

    chat._stream_answer(
        client,
        ui,
        [{"role": "user", "content": "Ayúdame"}],
        "ollama",
        [],
        None,
    )

    assert client.payload["messages"][1]["role"] == "system"
    assert "UNTRUSTED_MEMORY_DATA" in client.payload["messages"][1]["content"]
    assert "Prefiere ejemplos en Python" in client.payload["messages"][1]["content"]


class FakeUI:
    def __init__(self, answers: list[str] | None = None) -> None:
        self.output = ""
        self.thinking_started = 0
        self.thinking_stopped = 0
        self.answers = list(answers or [])
        self.successes: list[str] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []

    @contextmanager
    def thinking(self, text: str = "TrinaxAI is thinking..."):
        self.thinking_started += 1
        stopped = False

        def stop() -> None:
            nonlocal stopped
            if not stopped:
                stopped = True
                self.thinking_stopped += 1

        try:
            yield stop
        finally:
            stop()

    def print(self, value: Any = "", *, end: str = "\n") -> None:
        self.output += f"{value}{end}"

    def assistant_label(self, name: str = "TrinaxAI") -> None:
        self.print("")
        self.print(f"● {name}")

    def prompt(self, question: str) -> str:
        return self.answers.pop(0)

    def success(self, value: str) -> None:
        self.successes.append(value)

    def warn(self, value: str) -> None:
        self.warnings.append(value)

    def error(self, value: str) -> None:
        self.errors.append(value)

    def info(self, value: str) -> None:
        self.output += f"{value}\n"


def test_general_chat_streams_and_stops_thinking_on_first_token(monkeypatch) -> None:
    lines = [
        json.dumps({"message": {"content": "¡Hola"}, "done": False}),
        json.dumps({"message": {"content": "!"}, "done": True}),
    ]
    client = FakeClient(FakeResponse(lines))
    ui = FakeUI()
    values = {
        "OLLAMA_BASE_URL": "http://ollama.test:11434",
        "TRINAXAI_MODEL_GENERAL": "llama-fast",
        "TRINAXAI_KEEP_ALIVE": "10m",
    }
    monkeypatch.setattr(chat._system, "env_value", lambda key: values.get(key, ""))

    answer = chat._stream_from_ollama(client, ui, [{"role": "user", "content": "salúdame brevemente"}])

    assert answer == "¡Hola!"
    assert ui.thinking_started == 1
    assert ui.thinking_stopped == 1
    assert ui.output == "\n● TrinaxAI\n¡Hola!\n"
    assert client.base_url == "http://ollama.test:11434"
    assert client.payload["model"] == "llama-fast"


def test_general_payload_contains_only_current_chat_messages(monkeypatch) -> None:
    client = FakeClient(FakeResponse([json.dumps({"message": {"content": "ok"}, "done": True})]))
    ui = FakeUI()
    monkeypatch.setattr(chat._system, "env_value", lambda key: "")
    current_chat = [
        {"role": "user", "content": "mi color es azul"},
        {"role": "assistant", "content": "entendido"},
        {"role": "user", "content": "¿cuál es mi color?"},
    ]

    chat._stream_from_ollama(client, ui, current_chat)

    sent = client.payload["messages"]
    assert sent[1:] == current_chat
    assert all("otro chat" not in message["content"] for message in sent)
    assert "otras conversaciones" in sent[0]["content"]


def test_default_engine_matches_pwa_general_chat() -> None:
    config = CLIConfig()
    assert config.api_verify_tls is True
    no_flags = SimpleNamespace(engine=None)
    assert config.engine == "ollama"
    assert chat._resolve_engine(no_flags, config, []) == "ollama"
    assert chat._resolve_engine(no_flags, config, ["docs"]) == "rag"
    assert chat._resolve_engine(SimpleNamespace(engine="general"), config, ["docs"]) == "ollama"


def test_default_collection_does_not_route_a_greeting_to_rag(monkeypatch) -> None:
    routes = []
    models = []

    @contextmanager
    def session(_name):
        yield object()

    monkeypatch.setattr(chat, "Session", session)

    def dispatch(_user, route, _messages, _client, _ui, _config, state, _session, **_kwargs):
        routes.append(route)
        models.append(state.model)

    monkeypatch.setattr(chat, "_dispatch_turn", dispatch)

    result = chat.run(
        SimpleNamespace(
            session="test",
            collections=None,
            engine=None,
            workspace=None,
            prompt="hola",
            invocation_cwd=".",
        ),
        object(),
        FakeUI(),
        CLIConfig(),
    )

    assert result == 0
    assert routes[0].mode == "chat"
    assert models == [None]  # automatic: the installer-chosen model, not a pinned default


def test_ask_rag_uses_configured_default_collection(monkeypatch) -> None:
    config = CLIConfig(engine="rag", collections=["docs"], active_collection="docs")
    ui = FakeUI()
    captured: dict[str, Any] = {}

    def stream_answer(client, ui_arg, messages, engine, collections, model):
        captured.update(engine=engine, collections=collections, model=model)
        return "ok"

    monkeypatch.setattr(ask, "_stream_answer", stream_answer)
    result = ask.run(
        SimpleNamespace(prompt=["consulta"], collections=None, engine=None, session=None),
        object(),
        ui,
        config,
    )

    assert result == 0
    assert captured == {"engine": "rag", "collections": ["docs"], "model": None}


def test_a_model_set_in_the_config_is_still_used(monkeypatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        ask, "_stream_answer", lambda _c, _u, _m, _e, _cols, model: captured.update(model=model) or "ok"
    )
    config = CLIConfig(model="qwen3.5:4b")

    args = SimpleNamespace(prompt=["hola"], collections=None, engine="ollama", session=None)
    assert ask.run(args, object(), FakeUI(), config) == 0
    assert captured == {"model": "qwen3.5:4b"}


def test_new_cli_chats_get_isolated_session_names() -> None:
    first = chat.new_session_name()
    second = chat.new_session_name()
    assert first.startswith("chat-")
    assert second.startswith("chat-")
    assert first != second


def test_model_selector_uses_installed_chat_models_and_general_mode(monkeypatch) -> None:
    models = [
        {"name": "llama3.2:3b"},
        {"name": "qwen2.5-coder:3b"},
        {"name": "bge-m3:latest"},
    ]
    client = FakeClient(FakeResponse([]), models=models)
    ui = FakeUI(["2", "1"])
    state = chat.ChatState(engine="rag", collections=["code"])
    monkeypatch.setattr(chat._system, "env_value", lambda key: "")

    handled, exit_code = chat._handle_slash("/model", [], client, ui, CLIConfig(), state)

    assert handled is True and exit_code is None
    assert state.model == "qwen2.5-coder:3b"
    assert state.engine == "ollama"
    assert state.collections == []
    assert "bge-m3" not in ui.output


def test_model_selector_can_enable_rag_and_choose_pwa_collection(monkeypatch) -> None:
    client = FakeClient(FakeResponse([]), models=[{"name": "llama3.2:3b"}])
    ui = FakeUI(["1", "2", "2"])
    state = chat.ChatState()
    monkeypatch.setattr(chat._system, "env_value", lambda key: "")

    chat._handle_slash("/model", [], client, ui, CLIConfig(), state)

    assert state.model == "llama3.2:3b"
    assert state.engine == "rag"
    assert state.collections == ["code"]


def test_rag_command_asks_for_pwa_collection() -> None:
    client = FakeClient(FakeResponse([]))
    ui = FakeUI(["2"])
    state = chat.ChatState(engine="ollama")

    chat._handle_slash("/rag", [], client, ui, CLIConfig(), state)

    assert "PWA collections available for RAG" in ui.output
    assert state.engine == "rag"
    assert state.collections == ["code"]


def test_direct_model_and_rag_collection_commands(monkeypatch) -> None:
    client = FakeClient(FakeResponse([]), models=[{"name": "llama3.2:3b"}])
    ui = FakeUI(["1"])
    state = chat.ChatState()
    monkeypatch.setattr(chat._system, "env_value", lambda key: "")

    chat._handle_slash("/model llama3.2:3b rag", [], client, ui, CLIConfig(), state)
    chat._handle_slash("/rag Code Projects", [], client, ui, CLIConfig(), state)

    assert state.model == "llama3.2:3b"
    assert state.engine == "rag"
    assert state.collections == ["code"]


def test_slash_registry_has_unique_aliases_and_expected_public_commands() -> None:
    aliases = [alias for command in chat.SLASH_COMMANDS for alias in command.names]

    assert len(aliases) == len(set(aliases)) == len(chat.SLASH_REGISTRY)
    assert {"/help", "/chat", "/agent", "/web", "/research", "/rag", "/status"} <= set(aliases)
    assert chat.SLASH_REGISTRY["/general"] is chat.SLASH_REGISTRY["/chat"]


def test_slash_registry_dispatches_inline_prompt_and_rejects_unknown() -> None:
    client = FakeClient(FakeResponse([]))
    ui = FakeUI()
    state = chat.ChatState()

    handled, exit_code = chat._handle_slash("/web latest local AI news", [], client, ui, CLIConfig(), state)
    unknown, unknown_exit = chat._handle_slash("/does-not-exist", [], client, ui, CLIConfig(), state)

    assert handled is True and exit_code is None
    assert state.forced_mode == "web"
    assert state.pending_input == "latest local AI news"
    assert unknown is False and unknown_exit is None


def test_cd_changes_session_workspace_and_resets_agent(tmp_path: Path) -> None:
    (tmp_path / "subdir").mkdir()
    state = chat.ChatState(
        workspace=str(tmp_path),
        agent_engine=object(),
        agent_messages=[{"role": "user", "content": "old workspace context"}],
    )
    ui = FakeUI()

    assert chat._handle_cd("cd subdir", state, ui) is True

    assert state.workspace == str((tmp_path / "subdir").resolve())
    assert state.agent_engine is None
    assert state.agent_messages == []
    assert ui.successes[-1].endswith(str((tmp_path / "subdir").resolve()))


def test_cd_keeps_windows_backslashes_and_strips_quotes(monkeypatch) -> None:
    from trinaxai_cli.commands import chat as chat_command

    monkeypatch.setattr(chat_command.os, "name", "nt")
    assert chat_command._split_cd(r"cd C:\Users\ana\Project") == ["cd", r"C:\Users\ana\Project"]
    assert chat_command._split_cd(r'cd "C:\My Files\x"') == ["cd", r"C:\My Files\x"]
    monkeypatch.setattr(chat_command.os, "name", "posix")
    assert chat_command._split_cd("cd 'a b'") == ["cd", "a b"]
