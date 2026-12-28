"""Tests for the gallery_images table: CRUD, order, cascade, migration."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src import gallery_store
from src.database import LibraryDatabase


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
def card_png(tmp_path: Path, card_data_v2: dict) -> Path:
    from src.card_parser import write_chara_card_dual
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'source_card.png'
    img.save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    return png_path


@pytest.fixture
def char_id(db: LibraryDatabase, card_png: Path) -> int:
    new_id = db.import_card(card_png)
    assert new_id is not None
    return new_id


@pytest.fixture
def image_file(tmp_path: Path) -> Path:
    path = tmp_path / 'gallery_src.png'
    Image.new('RGBA', (4, 4), (200, 10, 10, 255)).save(path, 'PNG')
    return path


class TestGalleryCrud:
    def test_add_and_list(self, db: LibraryDatabase, char_id: int, image_file: Path):
        meta = gallery_store.import_gallery_image(char_id, image_file)
        row_id = db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])
        rows = db.list_gallery_images(char_id)
        assert len(rows) == 1
        assert rows[0]['id'] == row_id
        assert rows[0]['file_name'] == meta['file_name']
        assert rows[0]['caption'] == ''

    def test_new_images_append_at_the_end(self, db: LibraryDatabase, char_id: int):
        first = db.add_gallery_image(char_id, 'a.png', 'h1')
        second = db.add_gallery_image(char_id, 'b.png', 'h2')
        rows = db.list_gallery_images(char_id)
        assert [r['id'] for r in rows] == [first, second]
        assert rows[1]['sort_order'] > rows[0]['sort_order']

    def test_unsafe_file_names_are_rejected(self, db: LibraryDatabase, char_id: int):
        """Regression: Path(file_name).name let '..' through, and such a row
        resolved to the gallery folder's parent."""
        for bad in ('..', '.', ''):
            with pytest.raises(ValueError):
                db.add_gallery_image(char_id, bad)
        # A directory part is stripped to the basename, not stored verbatim.
        row_id = db.add_gallery_image(char_id, 'a/b.png')
        assert db.get_gallery_image(row_id)['file_name'] == 'b.png'

    def test_caption_round_trip(self, db: LibraryDatabase, char_id: int):
        row_id = db.add_gallery_image(char_id, 'a.png')
        db.set_gallery_caption(row_id, 'My caption')
        assert db.get_gallery_image(row_id)['caption'] == 'My caption'

    def test_set_gallery_order_persists(self, db: LibraryDatabase, char_id: int):
        ids = [db.add_gallery_image(char_id, f'{n}.png') for n in range(3)]
        db.set_gallery_order(char_id, list(reversed(ids)))
        rows = db.list_gallery_images(char_id)
        assert [r['id'] for r in rows] == list(reversed(ids))

    def test_set_gallery_order_ignores_other_characters(
        self, db: LibraryDatabase, char_id: int,
    ):
        mine = db.add_gallery_image(char_id, 'a.png')
        other = db.add_gallery_image(char_id + 1, 'b.png')
        db.set_gallery_order(char_id, [other, mine])
        rows = db.list_gallery_images(char_id)
        assert [r['id'] for r in rows] == [mine]

    def test_find_gallery_by_hash(self, db: LibraryDatabase, char_id: int):
        row_id = db.add_gallery_image(char_id, 'a.png', 'hash-1')
        found = db.find_gallery_by_hash(char_id, 'hash-1')
        assert found is not None and found['id'] == row_id
        assert db.find_gallery_by_hash(char_id, 'nope') is None

    def test_delete_gallery_image_returns_the_row(
        self, db: LibraryDatabase, char_id: int,
    ):
        row_id = db.add_gallery_image(char_id, 'a.png')
        assert db.delete_gallery_image(row_id)['file_name'] == 'a.png'
        assert db.get_gallery_image(row_id) is None
        assert db.delete_gallery_image(row_id) is None

    def test_list_all_gallery_images_spans_characters(
        self, db: LibraryDatabase, char_id: int,
    ):
        db.add_gallery_image(char_id, 'a.png')
        db.add_gallery_image(char_id + 1, 'b.png')
        assert len(db.list_all_gallery_images()) == 2


class TestGalleryCascade:
    def test_remove_card_drops_rows_and_files(
        self, db: LibraryDatabase, char_id: int, image_file: Path,
    ):
        meta = gallery_store.import_gallery_image(char_id, image_file)
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])
        assert gallery_store.gallery_image_path(char_id, meta['file_name']).is_file()
        raw_dir = gallery_store._base_data_dir() / 'gallery' / str(char_id)

        db.remove_card(char_id)

        assert db.list_gallery_images(char_id) == []
        # Checked without get_gallery_dir(): it would recreate the folder.
        assert not raw_dir.exists()

    def test_remove_card_keeps_files_when_delete_files_is_false(
        self, db: LibraryDatabase, char_id: int, image_file: Path,
    ):
        meta = gallery_store.import_gallery_image(char_id, image_file)
        db.add_gallery_image(char_id, meta['file_name'], meta['content_hash'])
        db.remove_card(char_id, delete_files=False, record_tombstone=False,
                       delete_sessions=False)
        assert gallery_store.gallery_image_path(char_id, meta['file_name']).is_file()

    def test_migrate_gallery_images_repoints_rows(
        self, db: LibraryDatabase, char_id: int,
    ):
        db.add_gallery_image(char_id, 'a.png', 'h1')
        db.migrate_gallery_images(char_id, char_id + 5)
        assert db.list_gallery_images(char_id) == []
        assert len(db.list_gallery_images(char_id + 5)) == 1


class TestSchemaVersion:
    def test_schema_version_is_current(self, db: LibraryDatabase):
        with db._conn() as conn:
            row = conn.execute('PRAGMA user_version').fetchone()
        assert row[0] == 3

    def test_gallery_table_exists_for_an_existing_database(self, tmp_path: Path):
        """Opening an older DB creates the table without data loss."""
        db_path = tmp_path / 'library.db'
        with patch('src.database._get_data_dir', return_value=tmp_path), \
             patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
             patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
            (tmp_path / 'library').mkdir(exist_ok=True)
            first = LibraryDatabase(db_path)
            first.add_gallery_image(1, 'a.png', 'h')
            del first
            reopened = LibraryDatabase(db_path)
            assert len(reopened.list_gallery_images(1)) == 1
