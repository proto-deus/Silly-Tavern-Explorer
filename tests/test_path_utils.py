from __future__ import annotations

from pathlib import Path

from src.path_utils import get_containing_folder


class TestGetContainingFolder:
    def test_returns_parent_for_existing_file(self, tmp_path: Path):
        f = tmp_path / 'card.png'
        f.write_bytes(b'\x89PNG')
        result = get_containing_folder(str(f))
        assert result == tmp_path

    def test_returns_none_for_missing_file(self, tmp_path: Path):
        result = get_containing_folder(str(tmp_path / 'nonexistent.png'))
        assert result is None

    def test_returns_none_for_empty_path(self):
        assert get_containing_folder('') is None

    def test_returns_none_for_none(self):
        assert get_containing_folder(None) is None

    def test_accepts_path_object(self, tmp_path: Path):
        f = tmp_path / 'card.png'
        f.write_bytes(b'\x89PNG')
        result = get_containing_folder(f)
        assert result == tmp_path
