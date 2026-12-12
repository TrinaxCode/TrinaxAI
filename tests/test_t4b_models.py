import os
from pathlib import Path
from subprocess import run

import pytest

from trinaxai.core import model_recommendations, select_profile

TABLE = [
    ("8gb", "qwen3.5:2b", "qwen3.5:2b", "qwen3.5:2b", "qwen3-embedding:0.6b"),
    ("16gb", "gemma4:e4b", "gemma4:e4b", "qwen3.5:2b", "qwen3-embedding:4b"),
    ("32gb", "gemma4:26b", "qwen3.8:27b", "gemma4:e4b", "qwen3-embedding:8b"),
    ("64gb", "qwen4:35b-a3b", "flint-1.1:40b-a2b", "gemma4:e4b", "qwen3-embedding:8b"),
    ("128gb", "qwen3.8:27b-q8_0", "flint-1.1:40b-a2b", "gemma4:26b", "qwen3-embedding:8b"),
]


@pytest.mark.parametrize(("profile", "chat", "code", "fast", "embed"), TABLE)
def test_model_profile(profile, chat, code, fast, embed):
    models = model_recommendations({}, profile=profile)
    assert tuple(models.get(key) for key in ("general", "code", "fast", "embed")) == (chat, code, fast, embed)


@pytest.mark.parametrize(
    ("ram", "vram", "profile"),
    [
        (8, 0, "8gb"),
        (16, 0, "16gb"),
        (32, 0, "32gb"),
        (64, 0, "64gb"),
        (99, 79, "64gb"),
        (100, 0, "128gb"),
        (16, 80, "128gb"),
    ],
)
def test_hardware_thresholds(ram, vram, profile):
    hardware = {"ram": {"total_bytes": ram * 10**9}, "gpu": {"vendor": "nvidia", "vram_bytes": vram * 1024**3}}
    assert select_profile(hardware) == profile


@pytest.mark.skipif(os.name == "nt", reason="the POSIX installer is exercised on Linux and macOS")
def test_installer_accepts_workstation_profile():
    result = run(
        ["bash", "install.sh", "--profile", "128gb", "--dry-run"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "128gb" in result.stdout


def test_cloud_catalog_is_not_a_local_default():
    from trinaxai.core import CLOUD_MODEL_NOTICE, CLOUD_MODELS

    assert len(CLOUD_MODELS) == 3
    assert "data leaves this computer" in CLOUD_MODEL_NOTICE
    assert not set(CLOUD_MODELS).intersection(model for row in TABLE for model in row[1:])


def test_legacy_embedding_identity(tmp_path):
    from trinaxai.indexing.storage import embedding_identity

    (tmp_path / "docstore.json").write_text("{}")
    assert embedding_identity(tmp_path, "16gb") == ("qwen3-embedding:0.6b", 1024)
    assert embedding_identity(tmp_path, "32gb") == ("qwen3-embedding:4b", 2560)


def test_mismatch_requests_reindex(tmp_path):
    from trinaxai.indexing.storage import embedding_stale_notice

    (tmp_path / "docstore.json").write_text("{}")
    notice = embedding_stale_notice(tmp_path, "16gb", ("qwen3-embedding:4b", 2560))
    assert "stale" in notice
    assert "trinaxai index" in notice
    assert not embedding_stale_notice(tmp_path, "16gb", ("qwen3-embedding:0.6b", 1024))


def test_next_index_reembeds_all_collections_without_mixing_equal_dimensions(tmp_path, monkeypatch, capsys):
    from llama_index.core import Settings, StorageContext, VectorStoreIndex, load_index_from_storage
    from llama_index.core.embeddings.mock_embed_model import MockEmbedding
    from llama_index.core.schema import TextNode

    from trinaxai.indexing import indexer, storage

    source = tmp_path / "source"
    source.mkdir()
    source_file = source / "keep.txt"
    source_file.write_text("Keep this source.")
    persist = tmp_path / "storage"
    manifest = persist / "manifest.json"
    for key, value in {
        "PERSIST_DIR": str(persist),
        "MANIFEST_PATH": str(manifest),
        "TRINAXAI_PROFILE": "16gb",
        "EMBED_MODEL": "other-model",
        "EMBED_DIMS": 2,
    }.items():
        monkeypatch.setattr(indexer.config, key, value)

    embedder = MockEmbedding(embed_dim=2)
    monkeypatch.setattr(Settings, "_embed_model", embedder)
    monkeypatch.setattr(indexer, "ensure_embed_settings", lambda: None)
    collected = {"docs:a": {"content_hash": "a"}, "peer:b": {"content_hash": "b"}}
    monkeypatch.setattr(indexer, "read_manifest", lambda _context: collected)
    # The rebuild itself covers every collection; the usual source scan runs afterwards.
    monkeypatch.setattr(indexer, "run_incremental", lambda *_args: 0)
    old_store = storage.SQLiteVectorStore.empty(persist)
    old_store.embedding_spec = ("old-model", 2)
    original = VectorStoreIndex(
        [TextNode(id_=name, text=name, metadata={"collection_id": name}) for name in ("docs", "peer")],
        storage_context=StorageContext.from_defaults(vector_store=old_store),
        embed_model=embedder,
    )
    storage.publish_index_generation(original, collected, persist_dir=persist, manifest_path=manifest)

    with pytest.raises(RuntimeError, match="index is stale"):
        storage.SQLiteVectorStore.for_persist_dir(persist)

    assert indexer.run_index(str(source)) == 0
    assert "index is stale" in capsys.readouterr().out
    assert storage.embedding_identity(persist, "16gb") == ("other-model", 2)
    rebuilt = load_index_from_storage(storage.storage_context_for_persist_dir(persist))
    assert {node.metadata["collection_id"] for node in rebuilt.docstore.docs.values()} == {"docs", "peer"}
    assert source_file.read_text() == "Keep this source."


def test_update_migrates_generated_defaults_but_keeps_custom_code_model(tmp_path):
    from trinaxai.model_profiles import env_values, migrate_installer_defaults

    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "TRINAXAI_MODEL_GENERAL=qwen3.5:9b\n"
        "TRINAXAI_MODEL_CODE=custom:latest\n"
        "TRINAXAI_EMBED_PRESET=quality\n"
        "TRINAXAI_EMBED=qwen3-embedding:4b\n"
        "TRINAXAI_EMBED_DIMS=2560\n"
    )
    values = env_values(dotenv)
    migrate_installer_defaults(dotenv, "32gb", values)
    assert env_values(dotenv) == {
        "TRINAXAI_MODEL_GENERAL": "gemma4:26b",
        "TRINAXAI_MODEL_CODE": "custom:latest",
        "TRINAXAI_EMBED_PRESET": "large",
        "TRINAXAI_EMBED": "qwen3-embedding:8b",
        "TRINAXAI_EMBED_DIMS": "4096",
    }


def test_offline_pwa_defaults_match_canonical_profiles():
    source = (Path(__file__).resolve().parents[1] / "chat-pwa/src/lib/api_models.ts").read_text()
    for profile, *models in TABLE:
        assert f"'{profile}': [{', '.join(repr(model) for model in models)}]," in source
