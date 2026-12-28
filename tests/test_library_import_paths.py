from __future__ import annotations

from pathlib import Path

from src.ui.library_tab import (
    _build_import_summary,
    _filter_importable_paths,
    _IMPORTABLE_EXTENSIONS,
)


class TestFilterImportablePaths:
    def test_filters_png_and_json(self, tmp_path: Path):
        a = tmp_path / 'a.png'
        b = tmp_path / 'b.txt'
        c = tmp_path / 'c.PNG'  # case-insensitive
        d = tmp_path / 'd.json'
        e = tmp_path / 'e.JSON'
        a.write_bytes(b'x')
        b.write_text('x')
        c.write_bytes(b'x')
        d.write_text('{}')
        e.write_text('{}')

        result = _filter_importable_paths([str(a), str(b), str(c), str(d), str(e)])
        assert str(a) in result
        assert str(c) in result
        assert str(d) in result
        assert str(e) in result
        assert str(b) not in result

    def test_extension_includes_png_and_json(self):
        assert '.png' in _IMPORTABLE_EXTENSIONS
        assert '.json' in _IMPORTABLE_EXTENSIONS

    def test_empty_input(self):
        assert _filter_importable_paths([]) == []

    def test_all_filtered_out(self, tmp_path: Path):
        a = tmp_path / 'a.txt'
        a.write_text('x')
        assert _filter_importable_paths([str(a)]) == []

    def test_does_not_require_file_to_exist(self):
        # The filter is purely suffix-based; existence is validated later.
        assert _filter_importable_paths(['missing.png']) == ['missing.png']


class TestBuildImportSummary:
    def test_imported_only(self):
        assert _build_import_summary(3, 0) == 'Imported 3 card(s).'

    def test_single_card(self):
        assert _build_import_summary(1, 0) == 'Imported 1 card(s).'

    def test_with_skipped(self):
        assert _build_import_summary(2, 1) == 'Imported 2 card(s). Skipped 1 duplicate(s).'

    def test_zero_imported(self):
        assert _build_import_summary(0, 0) == 'Imported 0 card(s).'

    def test_only_skipped(self):
        assert _build_import_summary(0, 4) == 'Imported 0 card(s). Skipped 4 duplicate(s).'
