"""Tests for the file-name migration (rename-on-name-change retro-fit).

Covers the pure ``filename_matches_name`` check, the
``LibraryDatabase.rename_card_files`` method used by the migration, and an
end-to-end run of ``scripts/fix_card_filenames.py`` (dry run + --apply)
against an isolated ``ST_EXPLORER_HOME``.
"""
from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.card_models import CharacterCard
from src.database import LibraryDatabase, filename_matches_name, sanitize_filename

SCRIPT_PATH = Path(__file__).resolve().parents[1] / 'scripts' / 'fix_card_filenames.py'


@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    db_path = tmp_path / 'test_library.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


@pytest.fixture
def png_with_card_local(tmp_path: Path) -> Path:
    from PIL import Image
    from src.card_parser import write_chara_card_dual

    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'source_card.png'
    img.save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': 'Test Hero',
        'data': {'name': 'Test Hero', 'description': 'Migration test card.'},
    })
    return png_path


class TestFilenameMatchesName:
    def test_exact_stem_without_suffix(self):
        assert filename_matches_name('lib/Aria.png', 'Aria')

    def test_with_uuid_suffix(self):
        assert filename_matches_name('lib/Aria_abc12345.png', 'Aria')

    def test_different_name(self):
        assert not filename_matches_name('lib/Aria_abc12345.png', 'Aria Vale')

    def test_bad_suffix_length(self):
        assert not filename_matches_name('lib/Aria_abc123.png', 'Aria')

    def test_bad_suffix_characters(self):
        assert not filename_matches_name('lib/Aria_notahex!.png', 'Aria')

    def test_sanitized_name_characters(self):
        # ':' is sanitized to '_' on both sides.
        assert filename_matches_name('lib/A_ B_abc12345.png', 'A: B')

    def test_inner_underscores_do_not_match_partial_prefix(self):
        # Name 'Aria' vs file 'Aria_Vale_abc12345.png' — the extra middle
        # part means the file reflects a different name.
        assert not filename_matches_name('lib/Aria_Vale_abc12345.png', 'Aria')

    def test_empty_source(self):
        assert not filename_matches_name('', 'Aria')

    def test_case_sensitive_stem_comparison(self):
        assert not filename_matches_name('lib/aria_abc12345.png', 'ARIA')


class TestRenameCardFiles:
    def test_renames_file_and_updates_db(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        old_path = Path(entry['source_path'])
        old_thumb = Path(entry['thumbnail_path'])
        old_suffix = old_path.stem.rsplit('_', 1)[1]
        assert re.fullmatch(r'[0-9a-f]{8}', old_suffix)

        # Simulate a name change made before rename-on-save existed.
        with sqlite3.connect(db.db_path) as conn:
            conn.execute('UPDATE characters SET name = ? WHERE id = ?', ('Renamed Hero', char_id))

        assert db.rename_card_files(char_id) is True

        updated = db.get_by_id(char_id)
        new_path = Path(updated['source_path'])
        assert new_path.name == f'Renamed Hero_{old_suffix}{new_path.suffix}'
        assert not old_path.exists()
        assert new_path.exists()
        assert updated['id'] == char_id
        assert updated['name'] == 'Renamed Hero'

        new_thumb = Path(updated['thumbnail_path'])
        assert new_thumb.name == f'{new_path.stem}_thumb.png'
        assert not old_thumb.exists()
        assert new_thumb.exists()

    def test_noop_when_conforming(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        entry = db.get_by_id(char_id)
        assert db.rename_card_files(char_id) is False
        assert db.get_by_id(char_id)['source_path'] == entry['source_path']
        assert Path(entry['source_path']).exists()

    def test_noop_when_file_missing(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        with sqlite3.connect(db.db_path) as conn:
            conn.execute('UPDATE characters SET name = ? WHERE id = ?', ('Renamed Hero', char_id))
        source = db.get_by_id(char_id)['source_path']
        Path(source).unlink()
        assert db.rename_card_files(char_id) is False
        assert db.get_by_id(char_id)['source_path'] == source

    def test_noop_for_unknown_id(self, db: LibraryDatabase):
        assert db.rename_card_files(99999) is False

    def test_preserves_st_link(self, db: LibraryDatabase, png_with_card_local: Path):
        char_id = db.import_card(png_with_card_local)
        db.link_to_st(char_id, 'Test Hero.png')
        with sqlite3.connect(db.db_path) as conn:
            conn.execute('UPDATE characters SET name = ? WHERE id = ?', ('Renamed Hero', char_id))
        assert db.rename_card_files(char_id) is True
        updated = db.get_by_id(char_id)
        assert updated['st_avatar_url'] == 'Test Hero.png'
        assert db.find_by_st_avatar_url('Test Hero.png')['id'] == char_id


def _script_env() -> dict:
    env = dict(os.environ)
    env['QT_QPA_PLATFORM'] = 'offscreen'
    return env


def _make_card_png(path: Path, name: str) -> None:
    from PIL import Image
    from src.card_parser import write_chara_card_dual

    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(path, 'PNG')
    write_chara_card_dual(path, path, {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': name,
        'data': {'name': name, 'description': f'{name} for script e2e.'},
    })


class TestScriptEndToEnd:
    # The migration script is kept out of the repository (it is a local
    # maintenance utility); these end-to-end tests run wherever the script
    # exists and skip cleanly where it does not (CI).
    pytestmark = pytest.mark.skipif(
        not SCRIPT_PATH.exists(),
        reason='scripts/fix_card_filenames.py is not present (local-only utility)',
    )

    @pytest.fixture
    def real_home(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """A dedicated ST_EXPLORER_HOME inherited by subprocesses."""
        home = tmp_path / 'st_home'
        home.mkdir()
        monkeypatch.setenv('ST_EXPLORER_HOME', str(home))
        return home

    def _setup_library(self, home: Path, png_with_card_local: Path) -> dict[int, Path]:
        db = LibraryDatabase(home / 'library.db')
        ids = [db.import_card(png_with_card_local) for _ in range(3)]
        # Simulate renames made before the feature: DB name changes only.
        new_names = {ids[0]: 'Renamed One', ids[1]: 'Other: Name'}
        with sqlite3.connect(home / 'library.db') as conn:
            for char_id, name in new_names.items():
                conn.execute('UPDATE characters SET name = ? WHERE id = ?', (name, char_id))
        return {cid: new_names.get(cid, 'Test Hero') for cid in ids}

    def test_dry_run_changes_nothing(self, real_home: Path, png_with_card_local: Path):
        self._setup_library(real_home, png_with_card_local)
        before = sorted(p.name for p in (real_home / 'library').iterdir())

        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            capture_output=True, text=True, env=_script_env(), timeout=120,
        )

        assert result.returncode == 0, result.stderr
        assert '2 to rename' in result.stdout
        assert '1 already conforming' in result.stdout
        assert 'Dry run only' in result.stdout
        after = sorted(p.name for p in (real_home / 'library').iterdir())
        assert after == before

    def test_apply_renames_per_rule(self, real_home: Path, png_with_card_local: Path):
        names = self._setup_library(real_home, png_with_card_local)

        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), '--apply'],
            capture_output=True, text=True, env=_script_env(), timeout=120,
        )

        assert result.returncode == 0, result.stderr
        assert 'Renamed 2 card(s); 0 problem(s).' in result.stdout
        assert (real_home / 'library.db.pre-fix-names.bak').exists()

        db = LibraryDatabase(real_home / 'library.db')
        rows = {row['id']: row for row in db.get_all()}
        assert len(rows) == 3
        for char_id, name in names.items():
            row = rows[char_id]
            assert row['name'] == name
            expected_prefix = f'{sanitize_filename(name)}_'
            new_path = Path(row['source_path'])
            assert new_path.parent == real_home / 'library'
            assert new_path.stem.startswith(expected_prefix)
            suffix = new_path.stem[len(expected_prefix):]
            assert re.fullmatch(r'[0-9a-f]{8}', suffix)
            assert new_path.exists()
            thumb = Path(row['thumbnail_path'])
            assert thumb.name == f'{new_path.stem}_thumb.png'
            assert thumb.exists()

        # Old names are gone from the library directory.
        lib_names = {p.name for p in (real_home / 'library').iterdir()}
        assert 'Test Hero' not in lib_names

    def test_apply_is_idempotent(self, real_home: Path, png_with_card_local: Path):
        self._setup_library(real_home, png_with_card_local)
        first = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), '--apply'],
            capture_output=True, text=True, env=_script_env(), timeout=120,
        )
        assert first.returncode == 0, first.stderr

        second = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), '--apply'],
            capture_output=True, text=True, env=_script_env(), timeout=120,
        )
        assert second.returncode == 0, second.stderr
        assert '0 to rename' in second.stdout
