from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from trinaxai_cli.commands import obsidian


def test_import_hint_indexes_into_the_imported_collection(monkeypatch, tmp_path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "note.md").write_text("# Note", encoding="utf-8")
    install = tmp_path / "Application Support"
    monkeypatch.setattr(obsidian, "find_install_root", lambda: install)
    ui = MagicMock()

    assert obsidian.run(SimpleNamespace(vault=str(vault), collection="notes"), MagicMock(), ui, None) == 0

    destination = install / "local_sources" / "collections" / "notes"
    ui.info.assert_called_once_with(
        f'Run `trinaxai index --folder "{destination}" --collection notes` to build the index.'
    )
