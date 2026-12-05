"""Regression tests verifying deterministic SQLite connection closure in SQLiteVectorStore."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from llama_index.core.schema import TextNode
from llama_index.core.vector_stores.types import VectorStoreQuery, VectorStoreQueryMode

from trinaxai.indexing import storage


class _TrackedConnection:
    """Proxy around a real sqlite3.Connection that records ``close()`` calls."""

    def __init__(self, inner: sqlite3.Connection) -> None:
        self._inner = inner
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self._inner.close()

    def __enter__(self):
        self._inner.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._inner.__exit__(exc_type, exc, tb)

    def backup(self, target, *args, **kwargs):
        raw_target = target._inner if isinstance(target, _TrackedConnection) else target
        return self._inner.backup(raw_target, *args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


def test_sqlite_vector_store_closes_every_connection_deterministically(tmp_path: Path, monkeypatch) -> None:
    opened: list[_TrackedConnection] = []
    real_connect = sqlite3.connect

    def tracked_connect(*args, **kwargs):
        conn = _TrackedConnection(real_connect(*args, **kwargs))
        opened.append(conn)
        return conn

    monkeypatch.setattr(storage.sqlite3, "connect", tracked_connect)

    store = storage.SQLiteVectorStore.empty(tmp_path / "gen1")
    store.add(
        [
            TextNode(id_="a", text="alpha", embedding=[1.0, 0.0]),
            TextNode(id_="b", text="beta", embedding=[0.0, 1.0]),
        ]
    )
    # 1. _write_snapshot from in-memory entries
    store.persist(str(tmp_path / "gen1" / "vectors.sqlite3"))
    assert opened and all(conn.closed for conn in opened)

    # 2. _validate_snapshot on open
    reloaded = storage.SQLiteVectorStore.for_persist_dir(tmp_path / "gen1")
    assert all(conn.closed for conn in opened)

    # 3. _write_snapshot via backup (self._entries is None)
    reloaded.persist(str(tmp_path / "gen2" / "vectors.sqlite3"))
    assert all(conn.closed for conn in opened)

    # 4. DEFAULT query + MMR query
    assert reloaded.query(VectorStoreQuery(query_embedding=[1.0, 0.0], similarity_top_k=1)).ids == ["a"]
    assert reloaded.query(
        VectorStoreQuery(
            query_embedding=[1.0, 0.0],
            similarity_top_k=2,
            mode=VectorStoreQueryMode.MMR,
            mmr_threshold=0.5,
        )
    ).ids == ["a", "b"]
    assert all(conn.closed for conn in opened)

    # 5. _read_snapshot via mutation
    reloaded.delete("nonexistent")
    assert len(opened) >= 6
    assert all(conn.closed for conn in opened)
