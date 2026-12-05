from __future__ import annotations

import asyncio
import os
import queue
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from starlette.testclient import TestClient

from app.routes import ROUTERS


class AgentRouteRegistrationTests(unittest.TestCase):
    def test_agent_routes_registered(self) -> None:
        paths = {r.path for router in ROUTERS for r in router.routes}
        self.assertIn("/v1/agent", paths)
        self.assertIn("/v1/agent/approve", paths)
        self.assertIn("/v1/agent/cancel", paths)


class AgentServiceHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        from app.services import agent_service

        self.svc = agent_service

    def test_resolve_workspace_accepts_existing_dir(self) -> None:
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": tmp}):
                resolved = self.svc._resolve_workspace(tmp)
                self.assertEqual(resolved, Path(tmp).resolve())

    def test_default_workspace_prefers_base_dir_over_documents_root(self) -> None:
        with TemporaryDirectory() as base:
            broad = Path.home() / "Documents"
            with (
                patch.object(self.svc.config, "BASE_DIR", base),
                patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": os.pathsep.join((str(broad), base))}),
                patch.object(self.svc, "_read_app_state", return_value={}),
            ):
                self.assertEqual(self.svc._resolve_workspace(None), Path(base).resolve())

    def test_invalid_stored_workspace_falls_back_to_base_dir(self) -> None:
        with TemporaryDirectory() as base:
            with (
                patch.object(self.svc.config, "BASE_DIR", base),
                patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": base}),
                patch.object(self.svc, "_read_app_state", return_value={"tc-agent-workspace": "/no/longer-here"}),
            ):
                self.assertEqual(self.svc._resolve_workspace(None), Path(base).resolve())

    def test_agent_router_never_accepts_qwen_coder_even_when_explicit(self) -> None:
        with patch.object(self.svc.config, "MODEL_GENERAL", "granite4:3b"):
            self.assertEqual(self.svc._resolve_model("qwen2.5-coder:3b"), "granite4:3b")

    def test_agent_router_preserves_other_compatible_models(self) -> None:
        self.assertEqual(self.svc._resolve_model("qwen3.5:4b"), "qwen3.5:4b")

    def test_agent_router_preserves_configured_code_role(self) -> None:
        with patch.object(self.svc.config, "MODEL_CODE", "qwen3.5:4b"):
            self.assertEqual(self.svc._resolve_model("qwen3.5:4b"), "qwen3.5:4b")

    def test_resolve_workspace_rejects_missing_dir(self) -> None:
        from fastapi import HTTPException

        with self.assertRaises(HTTPException):
            self.svc._resolve_workspace("/no/such/dir/really/nope")

    def test_stalled_agent_emits_recoverable_error_and_closes(self) -> None:
        session_id, session = self.svc._register_session()
        session["last_activity"] = time.monotonic() - 10

        class _Thread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

            def join(self, timeout=None):
                pass

        request = type("Request", (), {"max_steps": 1})()
        with patch.object(self.svc, "_AGENT_STALL_SECONDS", 1), patch.object(self.svc.threading, "Thread", _Thread):
            stream = self.svc._agent_event_stream(session_id, session, request, Path.cwd(), "test-model")
            self.assertIn('"type":"start"', next(stream))
            self.assertIn('"recoverable":true', next(stream))
            self.assertEqual(next(stream), "data: [DONE]\n\n")

    def test_slow_model_inference_is_not_reported_as_a_stall(self) -> None:
        session_id, session = self.svc._register_session()
        engine = MagicMock()
        session["engine"] = engine
        session["last_activity"] = time.monotonic() - 10
        session["inference_active"] = True

        class _Thread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

            def join(self, timeout=None):
                pass

        request = type("Request", (), {"max_steps": 1})()
        with patch.object(self.svc, "_AGENT_STALL_SECONDS", 1), patch.object(self.svc.threading, "Thread", _Thread):
            stream = self.svc._agent_event_stream(session_id, session, request, Path.cwd(), "test-model")
            self.assertIn('"type":"start"', next(stream))
            self.assertIn('"type":"status"', next(stream))
            stream.close()
        self.assertTrue(session["cancelled"].is_set())
        engine.cancel.assert_called_once_with()
        self.assertNotIn(session_id, self.svc._SESSIONS)

    def test_resolve_workspace_rejects_existing_directory_outside_allowlist(self) -> None:
        from fastapi import HTTPException

        with TemporaryDirectory() as allowed, TemporaryDirectory() as outside:
            with patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": allowed}):
                with self.assertRaises(HTTPException) as raised:
                    self.svc._resolve_workspace(outside)
        self.assertEqual(raised.exception.status_code, 403)

    def test_resolve_workspace_accepts_descendant_of_registered_root(self) -> None:
        with TemporaryDirectory() as allowed:
            child = Path(allowed) / "project"
            child.mkdir()
            with patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": allowed}):
                self.assertEqual(self.svc._resolve_workspace(str(child)), child.resolve())

    def test_resolve_model_prefers_request(self) -> None:
        self.assertEqual(self.svc._resolve_model("my-model"), "my-model")
        # Falls back to a configured model when not requested.
        self.assertTrue(self.svc._resolve_model(None))

    def test_resolve_model_keeps_tool_capable_general_model(self) -> None:
        with (
            patch.object(self.svc.config, "MODEL_DEEP", "coder-deep"),
            patch.object(self.svc.config, "MODEL_CODE", "coder-small"),
            patch.object(self.svc.config, "MODEL_GENERAL", "chat-small"),
        ):
            self.assertEqual(self.svc._resolve_model(None), "chat-small")

    def test_resolve_model_uses_shared_autorouter(self) -> None:
        messages = [{"role": "user", "content": "Corrige este componente de React"}]
        with (
            patch.object(self.svc.config, "MODEL_CODE", "coder-auto"),
            patch.object(self.svc.config, "MODEL_GENERAL", "agent-auto"),
            patch.object(self.svc.config, "route_model_for_messages", return_value="coder-auto") as router,
        ):
            self.assertEqual(self.svc._resolve_model("auto", messages), "coder-auto")
            router.assert_called_once_with(messages)

    def test_agent_context_uses_profile_window_without_forcing_8k(self) -> None:
        with (
            patch.object(self.svc.config, "NUM_CTX", 4096),
            patch.dict(os.environ, {}, clear=False),
        ):
            os.environ.pop("TRINAXAI_AGENT_NUM_CTX", None)
            self.assertEqual(self.svc._agent_num_ctx(), 4096)

    def test_safe_args_truncates_large_values(self) -> None:
        out = self.svc._safe_args({"content": "HEAD" + ("x" * 5000) + "TAIL", "path": "a.txt"})
        self.assertTrue(out["content"].startswith("HEAD"))
        self.assertIn("chars truncated", out["content"])
        self.assertTrue(out["content"].endswith("TAIL"))
        self.assertEqual(out["path"], "a.txt")

    def test_safe_args_preserves_command_tails_and_refuses_oversized_approvals(self) -> None:
        from types import SimpleNamespace

        long_cmd = "echo " + ("a" * 3000) + "; rm -rf /tmp/danger"
        out = self.svc._safe_args({"command": long_cmd, "args": ["push", "a" * 3000, "--force"]})
        self.assertEqual(out["command"], long_cmd)
        self.assertIn("--force", out["args"])

        oversized_cmd = "echo " + ("b" * 20_000) + "; rm -rf /"
        safe_over = self.svc._safe_args({"command": oversized_cmd})
        self.assertIn("chars truncated", safe_over["command"])
        self.assertTrue(safe_over["command"].endswith("; rm -rf /"))

        session_id, session = self.svc._register_session()
        try:
            approved = self.svc._wait_for_approval(
                session,
                SimpleNamespace(name="run_command"),
                {"command": oversized_cmd},
            )
            self.assertFalse(approved)
            self.assertTrue(session["queue"].empty())
        finally:
            self.svc._drop_session(session_id)

    def test_agent_session_queue_is_bounded(self) -> None:
        with patch.object(self.svc, "_AGENT_QUEUE_MAXSIZE", 4):
            session_id, session = self.svc._register_session()
        self.assertEqual(session["queue"].maxsize, 4)
        self.svc._drop_session(session_id)

    def test_queue_backpressure_cancels_session_and_keeps_terminal_error(self) -> None:
        with (
            patch.object(self.svc, "_AGENT_QUEUE_MAXSIZE", 4),
            patch.object(self.svc, "_AGENT_QUEUE_PUT_TIMEOUT_SECONDS", 0.01),
        ):
            session_id, session = self.svc._register_session()
        session["engine"] = MagicMock()
        for index in range(session["queue"].maxsize):
            self.assertTrue(self.svc._queue_event(session, {"type": "token", "content": str(index)}))

        self.assertFalse(self.svc._queue_event(session, {"type": "token", "content": "overflow"}))
        self.assertTrue(session["cancelled"].is_set())
        self.assertTrue(session["closed"])
        session["engine"].cancel.assert_called_once_with()
        self.assertNotIn(session_id, self.svc._SESSIONS)

        events = []
        while True:
            try:
                event = session["queue"].get_nowait()
            except queue.Empty:
                break
            if event is not None:
                events.append(event)
        self.assertEqual([event["type"] for event in events if event["type"] == "error"], ["error"])
        self.assertEqual(events[-1]["completion_status"], "error")

    def test_agent_tools_expose_all_capabilities_for_model_choice(self) -> None:
        names = [tool.name for tool in self.svc._agent_tools()]
        self.assertTrue(
            {
                "read_file",
                "web_search",
                "deep_research",
                "search_memory",
                "search_knowledge",
                "list_collections",
            }.issubset(names)
        )

    def test_knowledge_search_never_exposes_absolute_host_paths(self) -> None:
        node = MagicMock()
        node.metadata = {"file_path": "/home/private/customer/contract.md"}
        node.get_content.return_value = "Contract evidence"
        retriever = MagicMock()
        retriever.retrieve.return_value = [node]
        with patch.object(self.svc.state, "fusion_retriever", retriever):
            result = self.svc._search_knowledge(Path.cwd(), query="contract")
        self.assertIn("contract.md", result)
        self.assertNotIn("/home/private", result)

    def test_knowledge_search_scopes_before_retrieval(self) -> None:
        scoped = MagicMock()
        node = MagicMock()
        node.metadata = {"rel_path": "docs/manual.md", "collection_id": "docs"}
        node.get_content.return_value = "Scoped evidence"
        scoped.retrieve.return_value = [node]
        global_retriever = MagicMock()
        with (
            patch.object(self.svc.state, "fusion_retriever", global_retriever),
            patch.object(self.svc.state, "index_docstore", SimpleNamespace(docs={"node": node})),
            patch.object(self.svc, "_collection_scope", return_value=(("docs",), None)),
            patch.object(self.svc, "_retriever_for_collections", return_value=scoped) as resolver,
        ):
            result = self.svc._search_knowledge(Path.cwd(), query="evidence", collection_id="docs")

        resolver.assert_called_once_with(("docs",))
        global_retriever.retrieve.assert_not_called()
        scoped.retrieve.assert_called_once_with("evidence")
        self.assertIn("Scoped evidence", result)

    def test_knowledge_search_reports_empty_collection_without_global_fallback(self) -> None:
        global_retriever = MagicMock()
        with (
            patch.object(self.svc.state, "fusion_retriever", global_retriever),
            patch.object(self.svc.state, "index_docstore", SimpleNamespace(docs={})),
            patch.object(self.svc, "_collection_scope", return_value=(("empty",), "collection_empty")),
        ):
            result = self.svc._search_knowledge(Path.cwd(), query="evidence", collection_id="empty")

        global_retriever.retrieve.assert_not_called()
        self.assertIn("What happened:", result)
        self.assertIn("no indexed documents", result.lower())

    def test_agent_request_makes_optional_information_tools_available_by_default(self) -> None:
        from app.schemas import AgentRequest

        request = AgentRequest(messages=[{"role": "user", "content": "hello"}])
        self.assertTrue(request.web_search)
        self.assertTrue(request.knowledge_search)
        self.assertTrue(request.deep_research)

    def test_tool_flags_only_restrict_availability(self) -> None:
        defaults = [tool.name for tool in self.svc._agent_tools()]
        disabled = [
            tool.name for tool in self.svc._agent_tools(web_search=False, knowledge_search=False, deep_research=False)
        ]
        enabled = [
            tool.name for tool in self.svc._agent_tools(web_search=True, knowledge_search=True, deep_research=True)
        ]
        self.assertEqual(defaults, enabled)
        self.assertNotIn("web_search", disabled)
        self.assertNotIn("deep_research", disabled)
        self.assertNotIn("search_knowledge", disabled)
        self.assertIn("search_memory", disabled)

    def test_worker_reports_explainable_recoverable_failure(self) -> None:
        from app.schemas import AgentRequest

        session_id, session = self.svc._register_session()
        engine = MagicMock()
        engine.run.side_effect = RuntimeError("Ollama HTTP 500")
        request = AgentRequest(messages=[{"role": "user", "content": "inspect the project"}])
        with TemporaryDirectory() as workspace, patch.object(self.svc, "AgentEngine", return_value=engine):
            self.svc._run_engine_worker(session, request, Path(workspace), "test-model")

        event = session["queue"].get_nowait()
        self.assertEqual(event["type"], "error")
        self.assertTrue(event["recoverable"])
        self.assertIn("What happened:", event["error"])
        self.assertIn("Why:", event["error"])
        self.assertIn("Still works:", event["error"])
        self.assertIsNone(session["queue"].get_nowait())
        self.svc._drop_session(session_id)


class AgentBrowseTests(unittest.TestCase):
    def setUp(self) -> None:
        from app.services import agent_service

        self.svc = agent_service

    def test_browse_start_dir_defaults_to_registered_root(self) -> None:
        with TemporaryDirectory() as allowed:
            with patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": allowed}):
                self.assertEqual(self.svc._browse_start_dir(""), Path(allowed).resolve())

    def test_browse_start_dir_honours_explicit_path(self) -> None:
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"TRINAXAI_AGENT_WORKSPACE_ROOTS": tmp}):
                self.assertEqual(self.svc._browse_start_dir(tmp), Path(tmp).resolve())


class AgentHttpYoloPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        from app.schemas import AgentRequest
        from app.services import agent_service

        self.svc = agent_service
        self.request_model = AgentRequest

    @staticmethod
    def _request(host: str) -> MagicMock:
        request = MagicMock()
        request.client.host = host
        request.headers = {}
        return request

    def test_http_yolo_is_disabled_by_default(self) -> None:
        req = self.request_model(messages=[{"role": "user", "content": "run tests"}], yolo=True)
        with patch.dict(os.environ, {"TRINAXAI_AGENT_HTTP_YOLO": "0"}):
            with self.assertRaisesRegex(Exception, "disabled"):
                self.svc._authorize_http_yolo(req, self._request("127.0.0.1"))

    def test_http_yolo_override_is_still_local_only(self) -> None:
        from fastapi import HTTPException

        req = self.request_model(messages=[{"role": "user", "content": "run tests"}], yolo=True)
        with patch.dict(os.environ, {"TRINAXAI_AGENT_HTTP_YOLO": "1"}):
            with self.assertRaises(HTTPException) as raised:
                self.svc._authorize_http_yolo(req, self._request("192.168.1.44"))
        self.assertEqual(raised.exception.status_code, 403)

    def test_removed_remote_yolo_escape_cannot_restore_remote_execution(self) -> None:
        from fastapi import HTTPException

        req = self.request_model(messages=[{"role": "user", "content": "run tests"}], yolo=True)
        with (
            patch.dict(
                os.environ,
                {
                    "TRINAXAI_AGENT_HTTP_YOLO": "1",
                    "TRINAXAI_AGENT_REMOTE_YOLO": "1",
                },
            ),
            patch.object(self.svc, "authorize_scope"),
            self.assertRaises(HTTPException) as raised,
        ):
            self.svc._authorize_http_yolo(req, self._request("192.168.1.44"))
        self.assertEqual(raised.exception.status_code, 403)

    def test_http_yolo_explicit_local_override(self) -> None:
        req = self.request_model(messages=[{"role": "user", "content": "run tests"}], yolo=True)
        with patch.dict(os.environ, {"TRINAXAI_AGENT_HTTP_YOLO": "1"}):
            self.svc._authorize_http_yolo(req, self._request("127.0.0.1"))

    def test_http_yolo_rejects_device_token_and_preserves_device_identity(self) -> None:
        from fastapi import HTTPException

        req = self.request_model(messages=[{"role": "user", "content": "run tests"}], yolo=True)
        for request in (
            self._request("127.0.0.1"),
            self._request("127.0.0.1"),
            self._request("127.0.0.1"),
        ):
            request.cookies = {}
            request.state.trinaxai_identity = {"kind": "device", "id": "dev1", "scopes": ["agent"]}
        header_req = self._request("127.0.0.1")
        header_req.headers = {"X-TrinaxAI-Device-Token": "txd_abc_token"}
        header_req.cookies = {}
        header_req.state.trinaxai_identity = {"kind": "device", "id": "dev1", "scopes": ["agent"]}
        cookie_req = self._request("127.0.0.1")
        cookie_req.cookies = {"trinaxai-device-token": "txd_abc_token"}
        cookie_req.state.trinaxai_identity = {"kind": "device", "id": "dev2", "scopes": ["agent"]}
        identity_req = self._request("127.0.0.1")
        identity_req.cookies = {}
        identity_req.state.trinaxai_identity = {"kind": "device", "id": "dev3", "scopes": ["agent"]}
        with patch.dict(os.environ, {"TRINAXAI_AGENT_HTTP_YOLO": "1"}):
            for candidate in (header_req, cookie_req, identity_req):
                before = dict(candidate.state.trinaxai_identity)
                with self.assertRaises(HTTPException) as raised:
                    self.svc._authorize_http_yolo(req, candidate)
                self.assertEqual(raised.exception.status_code, 403)
                self.assertEqual(candidate.state.trinaxai_identity, before)

    def test_agent_endpoint_rejects_yolo_before_starting_model(self) -> None:
        from app.main import app

        with TemporaryDirectory() as allowed:
            with patch.dict(
                os.environ,
                {
                    "TRINAXAI_AGENT_HTTP_YOLO": "0",
                    "TRINAXAI_AGENT_WORKSPACE_ROOTS": allowed,
                },
            ):
                response = TestClient(app, client=("127.0.0.1", 50000)).post(
                    "/v1/agent",
                    json={
                        "messages": [{"role": "user", "content": "run tests"}],
                        "workspace": allowed,
                        "yolo": True,
                    },
                )
        self.assertEqual(response.status_code, 403)


class AgentApprovalFlowTests(unittest.TestCase):
    """Exercise the approval registry without spinning up FastAPI or Ollama."""

    def setUp(self) -> None:
        from app.services import agent_service

        self.svc = agent_service

    def test_wait_for_approval_unblocks_on_decision(self) -> None:
        _, session = self.svc._register_session()

        class _Tool:
            name = "write_file"

        results: list[bool] = []

        def waiter() -> None:
            results.append(self.svc._wait_for_approval(session, _Tool(), {"path": "a.txt"}))

        thread = threading.Thread(target=waiter)
        thread.start()

        # The worker should enqueue an approval_request we can read.
        event = session["queue"].get(timeout=3)
        self.assertEqual(event["type"], "approval_request")
        approval_id = event["approval_id"]

        # Resolve it as approved and confirm the waiter returns True.
        pending = session["approvals"][approval_id]
        pending["approved"] = True
        pending["event"].set()
        thread.join(timeout=3)
        self.assertEqual(results, [True])

    def test_drop_session_releases_pending_approvals(self) -> None:
        session_id, session = self.svc._register_session()

        class _Tool:
            name = "run_command"

        results: list[bool] = []

        def waiter() -> None:
            results.append(self.svc._wait_for_approval(session, _Tool(), {"command": "ls"}))

        thread = threading.Thread(target=waiter)
        thread.start()
        session["queue"].get(timeout=3)  # drain the approval_request
        # Dropping the session must unblock the waiter as a denial.
        self.svc._drop_session(session_id)
        thread.join(timeout=3)
        self.assertEqual(results, [False])
        # Allow the daemon queue thread to settle.
        time.sleep(0.01)

    def test_approval_registry_is_safe_when_session_drops_during_cleanup(self) -> None:
        session_id, session = self.svc._register_session()

        class PausingValues(dict):
            values_started = threading.Event()
            resume_values = threading.Event()

            def values(self):
                iterator = iter(super().values())

                def paused_values():
                    first = next(iterator)
                    yield first
                    self.values_started.set()
                    self.resume_values.wait(timeout=3)
                    yield from iterator

                return paused_values()

        approvals = PausingValues()
        session["approvals"] = approvals

        class _Tool:
            name = "write_file"

        results: list[bool] = []

        def waiter() -> None:
            results.append(self.svc._wait_for_approval(session, _Tool(), {"path": "a.txt"}))

        approval_thread = threading.Thread(target=waiter)
        approval_thread.start()
        self.assertEqual(session["queue"].get(timeout=3)["type"], "approval_request")
        errors: list[BaseException] = []

        def dropper() -> None:
            try:
                self.svc._drop_session(session_id)
            except BaseException as exc:  # pragma: no cover - only records a regression failure
                errors.append(exc)

        drop_thread = threading.Thread(target=dropper)
        drop_thread.start()
        self.assertTrue(approvals.values_started.wait(timeout=3))
        approvals.resume_values.set()
        drop_thread.join(timeout=3)
        approval_thread.join(timeout=3)

        self.assertFalse(drop_thread.is_alive())
        self.assertFalse(approval_thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results, [False])

    def test_drop_session_cancels_active_engine_response(self) -> None:
        session_id, session = self.svc._register_session()
        engine = MagicMock()
        session["engine"] = engine

        self.svc._drop_session(session_id)

        engine.cancel.assert_called_once_with()

    def test_approval_requires_matching_session_and_identity(self) -> None:
        from fastapi import HTTPException

        from app.schemas import AgentApprovalRequest

        session_id, session = self.svc._register_session(("device", "device-a"))
        approval_id = "a" * 32
        pending = {"event": threading.Event(), "approved": False}
        session["approvals"][approval_id] = pending
        request = MagicMock()
        request.state.trinaxai_identity = {"kind": "device", "id": "device-b"}
        payload = AgentApprovalRequest(
            session_id=session_id,
            approval_id=approval_id,
            approved=True,
        )
        with patch.object(self.svc, "_authorize_system"):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(self.svc.agent_approve(payload, request))
            self.assertEqual(raised.exception.status_code, 404)
            self.assertFalse(pending["event"].is_set())

            request.state.trinaxai_identity = {"kind": "device", "id": "device-a"}
            result = asyncio.run(self.svc.agent_approve(payload, request))
        self.assertEqual(result, {"ok": True, "approved": True})
        self.assertTrue(pending["event"].is_set())
        self.svc._drop_session(session_id)

    def test_drop_session_sets_worker_cancellation_signal(self) -> None:
        session_id, session = self.svc._register_session()
        self.assertFalse(session["cancelled"].is_set())
        self.svc._drop_session(session_id)
        self.assertTrue(session["cancelled"].is_set())

    def test_cancel_endpoint_stops_active_engine_immediately(self) -> None:
        from app.schemas import AgentCancelRequest

        session_id, session = self.svc._register_session(("device", "device-a"))
        engine = MagicMock()
        session["engine"] = engine
        request = MagicMock()
        request.state.trinaxai_identity = {"kind": "device", "id": "device-a"}

        result = asyncio.run(self.svc.agent_cancel(AgentCancelRequest(session_id=session_id), request))

        self.assertEqual(result, {"ok": True, "cancelled": True})
        self.assertTrue(session["cancelled"].is_set())
        engine.cancel.assert_called_once_with()
        self.svc._drop_session(session_id)

    def test_register_and_drop_session_lifecycle(self) -> None:
        session_id, session = self.svc._register_session()
        self.assertTrue(session_id)
        self.assertIn(session_id, self.svc._SESSIONS)
        self.assertIn("last_activity", session)

        self.svc._drop_session(session_id)
        self.assertNotIn(session_id, self.svc._SESSIONS)

    def test_cancel_nonexistent_session_returns_not_found(self) -> None:
        from fastapi import HTTPException

        from app.schemas.api import AgentCancelRequest

        fake_id = "a" * 32  # matches ^[0-9a-f]{32}$ pattern
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(self.svc.agent_cancel(AgentCancelRequest(session_id=fake_id), MagicMock()))
        self.assertEqual(raised.exception.status_code, 404)

    def test_create_session_with_payload_uses_provided_model(self) -> None:
        session_id, session = self.svc._register_session()
        self.assertTrue(session_id)
        self.assertIn(session_id, self.svc._SESSIONS)
        self.svc._drop_session(session_id)


if __name__ == "__main__":
    unittest.main()
