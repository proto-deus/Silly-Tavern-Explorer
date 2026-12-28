"""Card filename obfuscation under the vault.

While the vault is enabled, card files must not carry readable names: the
contents are encrypted, but a file named ``Aria Vale_1a2b3c4d.png`` still
hands the character list to anyone browsing the folder.  The vault pass
renames card files to opaque hex ids (the database keeps the mapping), and
disabling encryption renames them back to the readable convention.  These
tests drive the real database over a temp data dir.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from src import vault
from src.card_models import CharacterCard
from src.database import (
    LibraryDatabase,
    card_file_stem,
    filename_matches_name,
    is_obfuscated_filename,
)

_PASSWORD = 'test-password-1'
_OPAQUE_STEM = re.compile(r'[0-9a-f]{16}')


def _enable_vault() -> None:
    assert vault.get_vault().enable(_PASSWORD) is None


@pytest.fixture
def db() -> LibraryDatabase:
    return LibraryDatabase()


def _make_png(path: Path) -> Path:
    from PIL import Image

    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(path, 'PNG')
    return path


def _add_card(db: LibraryDatabase, name: str = 'Aria Vale') -> int:
    """Insert a card whose source file is a plain (no card data) PNG."""
    png = _make_png(Path(db.db_path).parent / f'source-{name}.png')
    card = CharacterCard(name=name, creator='TestSuite')
    card.source_path = str(png)
    return db.add_card(card)


def _source(db: LibraryDatabase, char_id: int) -> str:
    return db.get_by_id(char_id)['source_path']


def _force_source(db: LibraryDatabase, char_id: int, path: Path) -> None:
    with db._conn() as conn:
        conn.execute(
            'UPDATE characters SET source_path = ? WHERE id = ?',
            (str(path), char_id),
        )
        conn.commit()


class TestNamingPolicy:
    def test_readable_without_vault(self, db):
        char_id = _add_card(db)
        path = _source(db, char_id)
        assert not is_obfuscated_filename(path)
        assert filename_matches_name(path, 'Aria Vale')

    def test_opaque_with_vault(self, db):
        _enable_vault()
        char_id = _add_card(db)
        path = _source(db, char_id)
        # The name is gone from the file system...
        assert is_obfuscated_filename(path)
        assert 'Aria' not in path
        # ...and the content is sealed.
        assert vault.is_file_encrypted(path)

    def test_card_file_stem_follows_the_vault_state(self, db):
        stem = card_file_stem('Aria Vale')
        assert stem.startswith('Aria Vale_')
        _enable_vault()
        assert _OPAQUE_STEM.fullmatch(card_file_stem('Aria Vale'))

    def test_opaque_name_counts_as_conforming_while_vault_on(self, db):
        _enable_vault()
        char_id = _add_card(db)
        path = _source(db, char_id)
        assert filename_matches_name(path, 'Aria Vale')
        vault.get_vault().finish_disable()
        # With the vault off, the same name no longer conforms: a fix pass
        # must make it readable again.
        assert not filename_matches_name(path, 'Aria Vale')


class TestObfuscatePass:
    def test_renames_readable_files_and_updates_rows(self, db):
        first = _add_card(db, 'Aria Vale')
        second = _add_card(db, 'Zed Quill')
        old_paths = [Path(_source(db, first)), Path(_source(db, second))]

        renamed, failed = db.obfuscate_card_filenames()

        assert (renamed, failed) == (2, 0)
        for char_id, old in ((first, old_paths[0]), (second, old_paths[1])):
            new = Path(_source(db, char_id))
            assert is_obfuscated_filename(new)
            assert 'Aria' not in new.name and 'Quill' not in new.name
            assert not old.exists()
            assert new.exists()

    def test_second_run_is_a_no_op(self, db):
        _add_card(db)
        assert db.obfuscate_card_filenames()[0] == 1
        assert db.obfuscate_card_filenames() == (0, 0)

    def test_cancelled_pass_stops_early_and_rows_stay_consistent(self, db):
        first = _add_card(db)
        _add_card(db)
        seen: list[int] = []

        def cancel_after_first() -> bool:
            seen.append(1)
            return len(seen) > 1

        db.obfuscate_card_filenames(cancelled=cancel_after_first)

        # Exactly one card was renamed; both rows must point at files that
        # actually exist (each row is updated right after its own move).
        assert is_obfuscated_filename(_source(db, first))
        for char_id in (first, first + 1):
            assert Path(_source(db, char_id)).exists()


class TestRestorePass:
    def test_round_trip_back_to_readable_names(self, db):
        first = _add_card(db, 'Aria Vale')
        second = _add_card(db, 'Zed Quill')
        db.obfuscate_card_filenames()

        # The disable flow runs the restore while the envelope still
        # exists; the pass itself must not depend on the vault state.
        renamed, failed = db.restore_card_filenames()

        assert (renamed, failed) == (2, 0)
        for char_id, name in ((first, 'Aria Vale'), (second, 'Zed Quill')):
            path = Path(_source(db, char_id))
            assert filename_matches_name(path, name)
            assert name in path.name
            assert path.exists()

    def test_second_restore_run_is_a_no_op(self, db):
        _add_card(db)
        db.obfuscate_card_filenames()
        assert db.restore_card_filenames()[0] == 1
        assert db.restore_card_filenames() == (0, 0)

    def test_ghost_card_does_not_fail_the_pass(self, db):
        char_id = _add_card(db)
        db.obfuscate_card_filenames()
        # Simulate a lost file: the row points at a name that is gone.
        Path(_source(db, char_id)).unlink()

        assert db.restore_card_filenames() == (0, 0)
        assert db.get_by_id(char_id) is not None


class TestRenameBehaviourUnderVault:
    def test_name_change_keeps_the_opaque_file(self, db):
        _enable_vault()
        char_id = _add_card(db)
        before = _source(db, char_id)

        card = CharacterCard(name='Aria Vale II', creator='TestSuite')
        db.update_card(char_id, card, rename_file_on_name_change=True)

        assert _source(db, char_id) == before
        assert db.get_by_id(char_id)['name'] == 'Aria Vale II'

    def test_fix_rename_obfuscates_instead_of_readability(self, db):
        """A nonconforming file is fixed to opaque while the vault is on."""
        _enable_vault()
        char_id = _add_card(db)
        # Force a "readable but wrong" name, as a pre-enable leftover.
        old = Path(_source(db, char_id))
        staged = old.parent / 'Mystery Card_bad1.png'
        os.rename(old, staged)
        _force_source(db, char_id, staged)

        assert db.rename_card_files(char_id) is True

        new = Path(_source(db, char_id))
        assert is_obfuscated_filename(new)
        assert new.exists()

    def test_fix_rename_restores_readability_without_vault(self, db):
        char_id = _add_card(db)
        good = Path(_source(db, char_id))
        # Simulate a file renamed before the convention existed.
        staged = good.parent / 'renamed_loose.png'
        good.rename(staged)
        _force_source(db, char_id, staged)

        assert db.rename_card_files(char_id) is True

        assert filename_matches_name(_source(db, char_id), 'Aria Vale')


class TestVaultHelpers:
    def test_obfuscate_and_restore_helpers(self, db):
        char_id = _add_card(db, 'Aria Vale')

        _enable_vault()
        renamed, failed = vault.obfuscate_filenames()
        assert (renamed, failed) == (1, 0)
        assert is_obfuscated_filename(_source(db, char_id))

        restored, failed = vault.restore_filenames()
        assert (restored, failed) == (1, 0)
        path = _source(db, char_id)
        assert filename_matches_name(path, 'Aria Vale')
        assert 'Aria Vale' in path
