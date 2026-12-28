from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src.database import LibraryDatabase, group_duplicate_rows, perceptual_hash
from src.ui.widgets.duplicate_scanner import (
    _format_group_label,
    _split_keep_delete,
)


# ---------------------------------------------------------------------------
# Pure-function tests (no DB, no Qt)
# ---------------------------------------------------------------------------


class TestGroupDuplicateRows:
    def test_groups_by_name_and_creator(self):
        rows = [
            {'id': 1, 'name': 'Hero', 'creator': 'Alice'},
            {'id': 2, 'name': 'Hero', 'creator': 'Alice'},
            {'id': 3, 'name': 'Other', 'creator': 'Bob'},
        ]
        groups = group_duplicate_rows(rows)
        assert len(groups) == 1
        assert [r['id'] for r in groups[0]] == [1, 2]

    def test_case_insensitive(self):
        rows = [
            {'id': 1, 'name': 'Hero', 'creator': 'Alice'},
            {'id': 2, 'name': 'HERO', 'creator': 'ALICE'},
        ]
        groups = group_duplicate_rows(rows)
        assert len(groups) == 1
        assert len(groups[0]) == 2

    def test_different_creators_not_grouped(self):
        rows = [
            {'id': 1, 'name': 'Hero', 'creator': 'Alice'},
            {'id': 2, 'name': 'Hero', 'creator': 'Bob'},
        ]
        groups = group_duplicate_rows(rows)
        assert groups == []

    def test_empty(self):
        assert group_duplicate_rows([]) == []

    def test_single_row_no_group(self):
        assert group_duplicate_rows([{'id': 1, 'name': 'Hero', 'creator': 'A'}]) == []

    def test_missing_creator_treated_as_empty(self):
        rows = [
            {'id': 1, 'name': 'Hero', 'creator': ''},
            {'id': 2, 'name': 'Hero', 'creator': None},
        ]
        groups = group_duplicate_rows(rows)
        assert len(groups) == 1
        assert len(groups[0]) == 2

    def test_preserves_order(self):
        rows = [
            {'id': 1, 'name': 'B', 'creator': 'X'},
            {'id': 2, 'name': 'A', 'creator': 'Y'},
            {'id': 3, 'name': 'B', 'creator': 'X'},
            {'id': 4, 'name': 'A', 'creator': 'Y'},
        ]
        groups = group_duplicate_rows(rows)
        assert len(groups) == 2
        assert groups[0][0]['name'] == 'B'
        assert groups[1][0]['name'] == 'A'

    def test_three_in_one_group(self):
        rows = [
            {'id': 1, 'name': 'Hero', 'creator': 'A'},
            {'id': 2, 'name': 'Hero', 'creator': 'A'},
            {'id': 3, 'name': 'Hero', 'creator': 'A'},
        ]
        groups = group_duplicate_rows(rows)
        assert len(groups) == 1
        assert len(groups[0]) == 3


class TestFormatGroupLabel:
    def test_basic(self):
        group = [
            {'name': 'Hero', 'creator': 'Alice'},
            {'name': 'Hero', 'creator': 'Alice'},
        ]
        label = _format_group_label(group)
        assert 'Hero' in label
        assert 'Alice' in label
        assert '2 copies' in label

    def test_missing_creator(self):
        group = [{'name': 'Hero', 'creator': ''}]
        label = _format_group_label(group)
        assert 'Unknown' in label


class TestSplitKeepDelete:
    def test_basic(self):
        group = [{'id': 1}, {'id': 2}, {'id': 3}]
        keep, delete = _split_keep_delete(group, 1)
        assert keep == [{'id': 2}]
        assert delete == [{'id': 1}, {'id': 3}]

    def test_keep_first(self):
        group = [{'id': 1}, {'id': 2}]
        keep, delete = _split_keep_delete(group, 0)
        assert keep == [{'id': 1}]
        assert delete == [{'id': 2}]

    def test_keep_last(self):
        group = [{'id': 1}, {'id': 2}]
        keep, delete = _split_keep_delete(group, 1)
        assert keep == [{'id': 2}]
        assert delete == [{'id': 1}]

    def test_clamps_index(self):
        group = [{'id': 1}, {'id': 2}]
        keep, delete = _split_keep_delete(group, 99)
        assert keep == [{'id': 2}]
        assert delete == [{'id': 1}]

    def test_negative_index_clamped(self):
        group = [{'id': 1}, {'id': 2}]
        keep, delete = _split_keep_delete(group, -5)
        assert keep == [{'id': 1}]
        assert delete == [{'id': 2}]

    def test_empty_group(self):
        keep, delete = _split_keep_delete([], 0)
        assert keep == []
        assert delete == []

    def test_single_element(self):
        group = [{'id': 1}]
        keep, delete = _split_keep_delete(group, 0)
        assert keep == [{'id': 1}]
        assert delete == []


# ---------------------------------------------------------------------------
# Database-level duplicate tests
# ---------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    db_path = tmp_path / 'test_dup_lib.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


def _seed_card(db: LibraryDatabase, name: str, creator: str = '', tokens: int = 0,
               spec_version: str = '2.0', source_path: str | None = None) -> int:
    """Insert a card row directly (bypasses PNG file I/O).

    Generates a unique source_path when one isn't provided so duplicate cards
    don't violate the UNIQUE constraint on that column.
    """
    import uuid
    if source_path is None:
        source_path = f'/fake/{name}_{creator}_{uuid.uuid4().hex[:8]}.png'
    with db._connect() as conn:
        cursor = conn.execute(
            'INSERT INTO characters (name, source_path, tags, creator, '
            'description_preview, creator_notes, token_count, spec_version, '
            'is_favorite, create_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (name, source_path, '[]', creator, '', '', tokens, spec_version,
             0, ''),
        )
        conn.commit()
        return cursor.lastrowid


class TestFindAllDuplicates:
    def test_finds_duplicate_group(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Other', 'Bob')
        groups = db.find_all_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 2
        assert all(g['name'] == 'Hero' for g in groups[0])

    def test_no_duplicates(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Other', 'Bob')
        assert db.find_all_duplicates() == []

    def test_empty_library(self, db: LibraryDatabase):
        assert db.find_all_duplicates() == []

    def test_case_insensitive(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'HERO', 'ALICE')
        groups = db.find_all_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 2

    def test_different_creators_not_duplicates(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Hero', 'Bob')
        assert db.find_all_duplicates() == []

    def test_multiple_groups(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Villain', 'Bob')
        _seed_card(db, 'Villain', 'Bob')
        groups = db.find_all_duplicates()
        assert len(groups) == 2

    def test_three_in_one_group(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Hero', 'Alice')
        _seed_card(db, 'Hero', 'Alice')
        groups = db.find_all_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 3

    def test_no_creator_grouped_together(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', '')
        _seed_card(db, 'Hero', '')
        groups = db.find_all_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 2


class TestPerceptualHash:
    def test_identical_images_same_hash(self, tmp_path: Path):
        img = Image.new('RGBA', (16, 16), (100, 150, 200, 255))
        p1 = tmp_path / 'a.png'
        p2 = tmp_path / 'b.png'
        img.save(p1, 'PNG')
        img.save(p2, 'PNG')
        assert perceptual_hash(p1) == perceptual_hash(p2)

    def test_different_patterns_different_hash(self, tmp_path: Path):
        # Horizontal split: left half black, right half white.
        img1 = Image.new('L', (16, 16), 0)
        for x in range(8, 16):
            for y in range(16):
                img1.putpixel((x, y), 255)
        p1 = tmp_path / 'hsplit.png'
        img1.save(p1, 'PNG')
        # Vertical split: top half black, bottom half white.
        img2 = Image.new('L', (16, 16), 0)
        for x in range(16):
            for y in range(8, 16):
                img2.putpixel((x, y), 255)
        p2 = tmp_path / 'vsplit.png'
        img2.save(p2, 'PNG')
        assert perceptual_hash(p1) != perceptual_hash(p2)

    def test_returns_hex_string(self, tmp_path: Path):
        img = Image.new('RGBA', (16, 16), (100, 150, 200, 255))
        p = tmp_path / 'solid.png'
        img.save(p, 'PNG')
        h = perceptual_hash(p)
        assert isinstance(h, str)
        # 8x8 = 64 bits = 16 hex chars
        assert len(h) == 16


class TestFindImageDuplicates:
    def test_finds_identical_images(self, db: LibraryDatabase, tmp_path: Path):
        # Two cards with identical images but different names.
        img = Image.new('RGBA', (16, 16), (100, 150, 200, 255))
        src1 = tmp_path / 'img1.png'
        src2 = tmp_path / 'img2.png'
        img.save(src1, 'PNG')
        img.save(src2, 'PNG')
        _seed_card(db, 'Hero', 'Alice', source_path=str(src1))
        _seed_card(db, 'Different', 'Bob', source_path=str(src2))
        groups = db.find_image_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 2

    def test_different_images_not_grouped(self, db: LibraryDatabase, tmp_path: Path):
        # Horizontal split vs vertical split — different perceptual hashes.
        img1 = Image.new('L', (16, 16), 0)
        for x in range(8, 16):
            for y in range(16):
                img1.putpixel((x, y), 255)
        src1 = tmp_path / 'hsplit.png'
        img1.save(src1, 'PNG')
        img2 = Image.new('L', (16, 16), 0)
        for x in range(16):
            for y in range(8, 16):
                img2.putpixel((x, y), 255)
        src2 = tmp_path / 'vsplit.png'
        img2.save(src2, 'PNG')
        _seed_card(db, 'Hero', 'Alice', source_path=str(src1))
        _seed_card(db, 'Other', 'Bob', source_path=str(src2))
        groups = db.find_image_duplicates()
        assert groups == []

    def test_missing_image_skipped(self, db: LibraryDatabase):
        _seed_card(db, 'Hero', 'Alice', source_path='/nonexistent/img1.png')
        _seed_card(db, 'Other', 'Bob', source_path='/nonexistent/img2.png')
        assert db.find_image_duplicates() == []

    def test_empty_library(self, db: LibraryDatabase):
        assert db.find_image_duplicates() == []
