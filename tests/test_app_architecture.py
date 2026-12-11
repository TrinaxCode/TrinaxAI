"""Regression guards for the modular FastAPI architecture."""

from __future__ import annotations

from starlette.testclient import TestClient

import rag_api
from app.main import app
from app.security.observability import SecurityObservabilityMiddleware
from app.services.engine_state import EngineState, state

EXPECTED_OPERATIONS = {
    ("GET", "/v1/voice/capabilities"),
    ("POST", "/v1/voice/stt"),
    ("POST", "/v1/voice/tts"),
    ("POST", "/v1/chat/completions"),
    ("POST", "/v1/agent"),
    ("POST", "/v1/agent/approve"),
    ("POST", "/v1/agent/cancel"),
    ("POST", "/v1/agent/web-search"),
    ("GET", "/v1/agent/browse"),
    ("GET", "/v1/sources"),
    ("GET", "/v1/sources/{collection}/{file}/chunks"),
    ("DELETE", "/v1/sources/{collection}/{file}"),
    ("DELETE", "/v1/sources/{collection}"),
    ("POST", "/v1/research"),
    ("POST", "/v1/research/preflight"),
    ("GET", "/v1/settings/web-search"),
    ("PUT", "/v1/settings/web-search"),
    ("DELETE", "/v1/settings/web-search"),
    ("POST", "/v1/settings/web-search/test"),
    ("DELETE", "/v1/settings/web-search/credentials/{provider}"),
    ("POST", "/v1/watch/start"),
    ("POST", "/v1/watch/stop"),
    ("GET", "/v1/watch/status"),
    ("GET", "/v1/memory"),
    ("POST", "/v1/memory"),
    ("DELETE", "/v1/memory/{memory_id}"),
    ("PATCH", "/v1/memory/{memory_id}"),
    ("POST", "/v1/memory/refresh"),
    ("POST", "/v1/memory/context"),
    ("GET", "/v1/memory/summary"),
    ("POST", "/v1/pairing/start"),
    ("POST", "/v1/pairing/claim"),
    ("POST", "/v1/pairing/new-device"),
    ("GET", "/v1/pairing/devices"),
    ("PATCH", "/v1/pairing/devices/{device_id}"),
    ("DELETE", "/v1/pairing/devices/{device_id}"),
    ("GET", "/v1/pairing/me"),
    ("DELETE", "/v1/pairing/me"),
    ("POST", "/v1/usage"),
    ("GET", "/v1/stats"),
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/resources"),
    ("GET", "/app-state"),
    ("PUT", "/app-state"),
    ("DELETE", "/app-state"),
    ("POST", "/attachments"),
    ("GET", "/attachments/{attachment_id}"),
    ("POST", "/attachments/{attachment_id}/open"),
    ("DELETE", "/attachments/{attachment_id}"),
    ("POST", "/documents/extract"),
    ("GET", "/collections"),
    ("POST", "/collections"),
    ("PATCH", "/collections/{collection_id}"),
    ("DELETE", "/collections/{collection_id}"),
    ("POST", "/system/shutdown"),
    ("POST", "/system/startup"),
    ("POST", "/system/stop-all"),
    ("POST", "/system/reload"),
    ("POST", "/system/index-upload"),
    ("DELETE", "/system/index-imports"),
    ("GET", "/system/index-jobs/{job_id}"),
    ("POST", "/system/index-jobs/{job_id}/cancel"),
    ("POST", "/system/index-jobs/{job_id}/retry"),
    ("POST", "/system/self-test"),
}


def test_canonical_and_compatibility_apps_are_identical() -> None:
    assert rag_api.app is app


def test_openapi_operation_contract_has_no_missing_or_duplicate_routes() -> None:
    operations = {
        (method.upper(), path) for path, definition in app.openapi()["paths"].items() for method in definition
    }
    assert operations == EXPECTED_OPERATIONS


def test_engine_state_instances_do_not_share_mutable_defaults() -> None:
    first = EngineState()
    second = EngineState()
    first.known_projects.append("first")
    first.retrieval_cache[("query",)] = (1.0, [])
    assert second.known_projects == []
    assert second.retrieval_cache == {}
    assert first.engine_lock is not second.engine_lock


def test_legacy_state_alias_points_to_canonical_state(monkeypatch) -> None:
    marker = object()
    monkeypatch.setattr(rag_api, "_fusion_retriever", marker)
    assert state.fusion_retriever is marker
    assert rag_api._fusion_retriever is marker


class _StaticASGIApp:
    async def __call__(self, scope, receive, send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def test_security_middleware_and_cors_fallbacks(monkeypatch) -> None:
    import app.main as app_main

    client = TestClient(
        SecurityObservabilityMiddleware(_StaticASGIApp()),
        base_url="https://localhost",
    )
    response = client.get("/app-state", headers={"X-Request-ID": "bad id"})
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Request-ID"]

    monkeypatch.setenv("TRINAXAI_CORS_ORIGINS", "*")
    assert app_main._cors_origins() == ["*"]
    monkeypatch.setenv("TRINAXAI_CORS_ORIGINS", "   ")
    assert app_main._cors_origins()


def test_legacy_facade_handles_unknown_attribute_mutations() -> None:
    import app.api_runtime as facade

    name = "_test_facade_attribute"
    facade.__setattr__(name, "value")
    try:
        assert getattr(facade, name) == "value"
    finally:
        facade.__delattr__(name)


def test_facade_delete_after_override_restores_the_real_attribute() -> None:
    """pytest >= 9.2 undoes ``monkeypatch.setattr`` on a proxy module with ``delattr``.

    The legacy facades must restore what they overrode instead of deleting the
    real service attribute (or the engine state field behind an alias).
    """
    import rag_api
    from app.services import memory_service

    original_load = memory_service._memory_load
    rag_api._memory_load = lambda: {"memories": []}
    assert memory_service._memory_load is not original_load
    del rag_api._memory_load
    assert memory_service._memory_load is original_load
    assert rag_api._memory_load is original_load

    original_lock = state.index_jobs_lock
    rag_api._index_jobs_lock = object()
    assert state.index_jobs_lock is not original_lock
    del rag_api._index_jobs_lock
    assert state.index_jobs_lock is original_lock
    assert rag_api._index_jobs_lock is original_lock


def test_facade_setattr_back_to_the_original_leaves_nothing_to_restore() -> None:
    import rag_api
    from app.services import memory_service

    original_load = memory_service._memory_load
    rag_api._memory_load = lambda: {}
    rag_api._memory_load = original_load  # what pytest < 9.2 does on undo
    assert memory_service._memory_load is original_load
    # An explicit delete is now a real delete again, not a stale restore.
    del rag_api._memory_load
    assert not hasattr(memory_service, "_memory_load")
    memory_service._memory_load = original_load


def test_facade_override_with_the_same_value_is_still_restored_by_delete() -> None:
    import rag_api
    from app.security import admin_auth

    original = admin_auth.ALLOW_LAN_SYSTEM
    rag_api.ALLOW_LAN_SYSTEM = original  # e.g. monkeypatch.setattr(rag_api, "ALLOW_LAN_SYSTEM", False)
    del rag_api.ALLOW_LAN_SYSTEM
    assert admin_auth.ALLOW_LAN_SYSTEM is original


def test_facade_delete_removes_an_attribute_the_override_created() -> None:
    import app.api_runtime as facade
    from app.services import memory_service

    name = "_test_facade_created_attribute"
    assert not hasattr(memory_service, name)
    facade._NAME_MODULES[name] = (memory_service,)
    try:
        facade.__setattr__(name, "temporary")
        assert getattr(memory_service, name) == "temporary"
        facade.__delattr__(name)
        assert not hasattr(memory_service, name)
        # Deleting again, with nothing recorded and nothing set, is a harmless no-op.
        facade.__delattr__(name)
    finally:
        facade._NAME_MODULES.pop(name, None)
        facade._ORIGINALS.pop(name, None)
        memory_service.__dict__.pop(name, None)
