"""Per-character settings (card_settings): CRUD, cascade, migration, merge."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src.database import LibraryDatabase
from src.settings_manager import VN_OVERRIDE_KEYS, merge_vn_overrides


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
def char_id(db: LibraryDatabase, tmp_path: Path, card_data_v2: dict) -> int:
    from src.card_parser import write_chara_card_dual
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'source_card.png'
    img.save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    new_id = db.import_card(png_path)
    assert new_id is not None
    return new_id


class TestCardSettingsCrud:
    def test_missing_returns_empty_dict(self, db: LibraryDatabase, char_id: int):
        assert db.get_card_settings(char_id) == {}

    def test_roundtrip(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover', 'backdrop_file': 'a.png'})
        assert db.get_card_settings(char_id) == {
            'vn_image_fit': 'cover', 'backdrop_file': 'a.png',
        }

    def test_upsert_replaces_the_blob(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        db.set_card_settings(char_id, {'vn_image_fit': 'stretch'})
        assert db.get_card_settings(char_id) == {'vn_image_fit': 'stretch'}

    def test_delete(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        db.delete_card_settings(char_id)
        assert db.get_card_settings(char_id) == {}

    def test_corrupt_blob_degrades_to_empty(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        with db._conn() as conn:
            conn.execute(
                'UPDATE card_settings SET settings_json = ? WHERE character_id = ?',
                ('{not json', char_id),
            )
            conn.commit()
        assert db.get_card_settings(char_id) == {}


class TestCardSettingsCascade:
    def test_remove_card_drops_the_row(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        db.remove_card(char_id, delete_files=False, record_tombstone=False,
                       delete_sessions=False)
        assert db.get_card_settings(char_id) == {}

    def test_preserve_related_keeps_the_row(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        db.remove_card(char_id, delete_files=False, record_tombstone=False,
                       delete_sessions=False, preserve_related=True)
        assert db.get_card_settings(char_id) == {'vn_image_fit': 'cover'}


class TestMigrateCardSettings:
    def test_moves_settings_to_the_new_row(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'backdrop_file': 'a.png'})
        db.migrate_card_settings(char_id, char_id + 5)
        assert db.get_card_settings(char_id) == {}
        assert db.get_card_settings(char_id + 5) == {'backdrop_file': 'a.png'}

    def test_existing_target_settings_win(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'backdrop_file': 'old.png'})
        db.set_card_settings(char_id + 5, {'backdrop_file': 'new.png'})
        db.migrate_card_settings(char_id, char_id + 5)
        assert db.get_card_settings(char_id + 5) == {'backdrop_file': 'new.png'}

    def test_same_id_is_a_noop(self, db: LibraryDatabase, char_id: int):
        db.set_card_settings(char_id, {'vn_image_fit': 'cover'})
        db.migrate_card_settings(char_id, char_id)
        assert db.get_card_settings(char_id) == {'vn_image_fit': 'cover'}


class TestMergeVnOverrides:
    GLOBALS = {
        'vn_image_fit': 'contain',
        'vn_advance_on_reply': False,
        'backdrop_file': None,  # never global; may still arrive via overrides
    }

    def test_none_overrides_returns_a_copy(self):
        result = merge_vn_overrides(self.GLOBALS, None)
        assert result == self.GLOBALS
        assert result is not self.GLOBALS

    def test_override_wins(self):
        result = merge_vn_overrides(self.GLOBALS, {'vn_image_fit': 'cover'})
        assert result['vn_image_fit'] == 'cover'
        assert result['vn_advance_on_reply'] is False

    def test_none_value_keeps_the_global(self):
        result = merge_vn_overrides(self.GLOBALS, {'vn_image_fit': None})
        assert result['vn_image_fit'] == 'contain'

    def test_unknown_keys_are_ignored(self):
        result = merge_vn_overrides(self.GLOBALS, {'evil': 1, 'vn_no_such': 2})
        assert 'evil' not in result and 'vn_no_such' not in result

    def test_backdrop_file_rides_along(self):
        result = merge_vn_overrides(self.GLOBALS, {'backdrop_file': 'a.png'})
        assert result['backdrop_file'] == 'a.png'

    def test_override_keys_share_the_global_names(self):
        # The merge is a plain dict update only because the key names match.
        assert 'backdrop_file' in VN_OVERRIDE_KEYS
        assert 'vn_image_fit' in VN_OVERRIDE_KEYS
