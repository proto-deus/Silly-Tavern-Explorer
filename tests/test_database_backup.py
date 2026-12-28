from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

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
def png_with_card_local(tmp_path: Path, card_data_v2: dict) -> Path:
    from PIL import Image
    from src.card_parser import write_chara_card_dual
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    png_path = tmp_path / 'source_card.png'
    img.save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    return png_path


def _count_rows(db_path: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute('SELECT COUNT(*) FROM characters').fetchone()[0]
    finally:
        conn.close()


class TestBackup:
    def test_backup_creates_file_on_first_run(self, db: LibraryDatabase):
        bak_path = Path(db.db_path + '.bak')
        assert bak_path.exists()

    def test_backup_skipped_when_unchanged(self, db: LibraryDatabase):
        bak_path = Path(db.db_path + '.bak')
        old_mtime = bak_path.stat().st_mtime

        LibraryDatabase(db.db_path)

        new_mtime = bak_path.stat().st_mtime
        assert new_mtime == old_mtime

    def test_backup_rotates_after_change(
        self, db: LibraryDatabase, png_with_card_local: Path,
    ):
        db.import_card(png_with_card_local)

        bak_path = Path(db.db_path + '.bak')
        bak2_path = Path(db.db_path + '.bak2')

        assert bak_path.exists()
        assert not bak2_path.exists()

        LibraryDatabase(db.db_path)

        assert bak2_path.exists()
        assert _count_rows(str(bak2_path)) == 0
        assert _count_rows(str(bak_path)) == 1

    def test_manual_backup(self, db: LibraryDatabase):
        bak_path = db.backup()
        assert bak_path.exists()
        assert bak_path.name.endswith('.bak')

    def test_manual_backup_after_import(
        self, db: LibraryDatabase, png_with_card_local: Path,
    ):
        db.import_card(png_with_card_local)
        bak_path = db.backup()
        assert bak_path.exists()
        assert _count_rows(str(bak_path)) == 1
