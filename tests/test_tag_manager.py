from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.database import LibraryDatabase
from src.tag_ops import (
    count_tags,
    merge_tag,
    merge_tags,
    normalize_tag,
    remove_tag,
    rename_tag,
)


# ---------------------------------------------------------------------------
# Pure-function tests (no DB, no Qt)
# ---------------------------------------------------------------------------


class TestNormalizeTag:
    def test_strips_and_lowercases(self):
        assert normalize_tag('  Fantasy  ') == 'fantasy'

    def test_empty(self):
        assert normalize_tag('') == ''
        assert normalize_tag('   ') == ''

    def test_none_safe(self):
        assert normalize_tag(None) == ''


class TestRenameTag:
    def test_basic_rename(self):
        assert rename_tag(['fantasy', 'mage', 'wise'], 'mage', 'wizard') == ['fantasy', 'wizard', 'wise']

    def test_case_insensitive(self):
        # The renamed tag is normalised; the tags that are not renamed keep
        # their own spelling (a bulk rename must not rewrite the rest of
        # the library's tags).
        assert rename_tag(['Fantasy', 'Mage'], 'MAGE', 'wizard') == ['Fantasy', 'wizard']

    def test_rename_collapses_duplicates(self):
        # If 'wizard' already exists, renaming 'mage' -> 'wizard' drops the dup.
        result = rename_tag(['fantasy', 'mage', 'wizard'], 'mage', 'wizard')
        assert result == ['fantasy', 'wizard']

    def test_rename_preserves_position(self):
        result = rename_tag(['a', 'b', 'c', 'd'], 'b', 'X')
        assert result == ['a', 'x', 'c', 'd']

    def test_rename_multiple_occurrences(self):
        # Duplicates of the old tag in the list are collapsed.
        result = rename_tag(['mage', 'fantasy', 'mage'], 'mage', 'wizard')
        assert result == ['wizard', 'fantasy']

    def test_rename_to_empty_removes(self):
        result = rename_tag(['fantasy', 'mage'], 'mage', '')
        assert result == ['fantasy']

    def test_rename_not_present(self):
        result = rename_tag(['fantasy', 'mage'], 'nonexistent', 'wizard')
        assert result == ['fantasy', 'mage']

    def test_rename_empty_list(self):
        assert rename_tag([], 'mage', 'wizard') == []

    def test_dedupes_existing(self):
        result = rename_tag(['Fantasy', 'fantasy', 'mage'], 'mage', 'wizard')
        assert result == ['Fantasy', 'wizard']


class TestMergeTag:
    def test_merge_into_existing(self):
        result = merge_tag(['fantasy', 'mage', 'wizard'], 'mage', 'wizard')
        assert result == ['fantasy', 'wizard']

    def test_merge_replaces_in_place_when_target_absent(self):
        result = merge_tag(['fantasy', 'mage', 'wise'], 'mage', 'wizard')
        assert result == ['fantasy', 'wizard', 'wise']

    def test_merge_case_insensitive(self):
        result = merge_tag(['Fantasy', 'Mage'], 'MAGE', 'WIZARD')
        assert result == ['Fantasy', 'wizard']

    def test_merge_source_equals_target_noop(self):
        result = merge_tag(['fantasy', 'mage'], 'mage', 'mage')
        assert result == ['fantasy', 'mage']

    def test_merge_source_not_present(self):
        # If the source tag isn't on the card, the target shouldn't be added.
        result = merge_tag(['fantasy'], 'mage', 'wizard')
        assert result == ['fantasy']

    def test_merge_to_empty_removes(self):
        result = merge_tag(['fantasy', 'mage'], 'mage', '')
        assert result == ['fantasy']

    def test_merge_empty_list(self):
        assert merge_tag([], 'mage', 'wizard') == []


class TestMergeTags:
    def test_appends_new(self):
        assert merge_tags(['fantasy', 'mage'], ['wise', 'mentor']) == ['fantasy', 'mage', 'wise', 'mentor']

    def test_skips_existing_case_insensitive(self):
        assert merge_tags(['fantasy', 'mage'], ['MAGE', 'wise']) == ['fantasy', 'mage', 'wise']

    def test_dedupes_existing(self):
        # Case-insensitive dedupe, but the *first-seen* spelling wins:
        # a merge must not rewrite the casing of tags it did not touch.
        assert merge_tags(['Fantasy', 'fantasy'], ['mage']) == ['Fantasy', 'mage']

    def test_keeps_spelling_of_untouched_tags(self):
        assert merge_tags(['Sci-Fi'], ['cyberpunk']) == ['Sci-Fi', 'cyberpunk']

    def test_empty_new(self):
        assert merge_tags(['fantasy', 'mage'], []) == ['fantasy', 'mage']

    def test_empty_existing(self):
        assert merge_tags([], ['fantasy', 'mage']) == ['fantasy', 'mage']

    def test_empty_both(self):
        assert merge_tags([], []) == []

    def test_normalizes(self):
        # Padding is stripped, but the spelling of each tag is preserved.
        assert merge_tags([' Fantasy '], ['  Mage  ']) == ['Fantasy', 'Mage']


class TestRemoveTag:
    def test_basic_remove(self):
        assert remove_tag(['fantasy', 'mage', 'wise'], 'mage') == ['fantasy', 'wise']

    def test_case_insensitive(self):
        assert remove_tag(['Fantasy', 'Mage'], 'MAGE') == ['Fantasy']

    def test_remove_not_present(self):
        assert remove_tag(['fantasy'], 'mage') == ['fantasy']

    def test_remove_empty_list(self):
        assert remove_tag([], 'mage') == []

    def test_remove_dedupes(self):
        assert remove_tag(['Fantasy', 'fantasy', 'mage'], 'mage') == ['Fantasy']


class TestCountTags:
    def test_basic_count(self):
        counts = count_tags([['fantasy', 'mage'], ['fantasy', 'wise']])
        assert counts == {'fantasy': 2, 'mage': 1, 'wise': 1}

    def test_dedupes_within_card(self):
        counts = count_tags([['Fantasy', 'fantasy']])
        assert counts == {'fantasy': 1}

    def test_normalizes(self):
        counts = count_tags([['  Fantasy  '], ['FANTASY']])
        assert counts == {'fantasy': 2}

    def test_empty(self):
        assert count_tags([]) == {}
        assert count_tags([[], []]) == {}

    def test_skips_empty_tags(self):
        counts = count_tags([['fantasy', '', '   ']])
        assert counts == {'fantasy': 1}


# ---------------------------------------------------------------------------
# Database-level tag operations
# ---------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    db_path = tmp_path / 'test_tag_lib.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


def _seed_card(db: LibraryDatabase, name: str, tags: list[str]) -> int:
    """Insert a card row with the given tags directly (bypasses PNG file I/O)."""
    with db._connect() as conn:
        cursor = conn.execute(
            'INSERT INTO characters (name, source_path, tags, creator, '
            'description_preview, creator_notes, token_count, spec_version, '
            'is_favorite, create_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (name, f'/fake/{name}.png', json.dumps(tags), 'Tester', '', '', 0,
             '2.0', 0, ''),
        )
        conn.commit()
        return cursor.lastrowid


class TestGetTagCounts:
    def test_counts(self, db: LibraryDatabase):
        _seed_card(db, 'A', ['fantasy', 'mage'])
        _seed_card(db, 'B', ['fantasy', 'wise'])
        _seed_card(db, 'C', [])
        counts = db.get_tag_counts()
        assert counts == {'fantasy': 2, 'mage': 1, 'wise': 1}

    def test_empty_library(self, db: LibraryDatabase):
        assert db.get_tag_counts() == {}


class TestRenameTagAll:
    def test_rename_updates_cards(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['fantasy', 'mage'])
        id_b = _seed_card(db, 'B', ['mage', 'wise'])
        changed = db.rename_tag_all('mage', 'wizard')
        assert changed == 2
        tags_a = json.loads(db.get_by_id(id_a)['tags'])
        tags_b = json.loads(db.get_by_id(id_b)['tags'])
        assert tags_a == ['fantasy', 'wizard']
        assert tags_b == ['wizard', 'wise']

    def test_rename_no_match(self, db: LibraryDatabase):
        _seed_card(db, 'A', ['fantasy'])
        changed = db.rename_tag_all('nonexistent', 'wizard')
        assert changed == 0

    def test_rename_no_match_leaves_the_other_tags_alone(self, db: LibraryDatabase):
        """A rename that matches nothing must not rewrite the library.

        The transform used to return a lower-cased list even when the tag
        was not on the card, so renaming a tag that does not exist
        lower-cased every other tag in the library.
        """
        id_a = _seed_card(db, 'A', ['Fantasy', 'Adventure'])
        changed = db.rename_tag_all('nonexistent', 'Whatever')
        assert changed == 0
        assert json.loads(db.get_by_id(id_a)['tags']) == ['Fantasy', 'Adventure']

    def test_rename_keeps_the_spelling_of_untouched_tags(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['Fantasy', 'Mage'])
        changed = db.rename_tag_all('mage', 'wizard')
        assert changed == 1
        assert json.loads(db.get_by_id(id_a)['tags']) == ['Fantasy', 'wizard']

    def test_delete_no_match_leaves_the_other_tags_alone(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['Fantasy', 'Adventure'])
        assert db.delete_tag_all('nonexistent') == 0
        assert json.loads(db.get_by_id(id_a)['tags']) == ['Fantasy', 'Adventure']

    def test_merge_no_match_leaves_the_other_tags_alone(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['Fantasy', 'Adventure'])
        assert db.merge_tag_all('nonexistent', 'wizard') == 0
        assert json.loads(db.get_by_id(id_a)['tags']) == ['Fantasy', 'Adventure']

    def test_rename_empty_args(self, db: LibraryDatabase):
        _seed_card(db, 'A', ['fantasy'])
        assert db.rename_tag_all('', 'wizard') == 0
        assert db.rename_tag_all('fantasy', '') == 0

    def test_rename_collapses_duplicates(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['fantasy', 'mage', 'wizard'])
        changed = db.rename_tag_all('mage', 'wizard')
        assert changed == 1
        tags = json.loads(db.get_by_id(id_a)['tags'])
        assert tags == ['fantasy', 'wizard']


class TestMergeTagAll:
    def test_merge_into_existing(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['fantasy', 'mage', 'wizard'])
        changed = db.merge_tag_all('mage', 'wizard')
        assert changed == 1
        tags = json.loads(db.get_by_id(id_a)['tags'])
        assert tags == ['fantasy', 'wizard']

    def test_merge_replaces_in_place(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['fantasy', 'mage', 'wise'])
        changed = db.merge_tag_all('mage', 'wizard')
        assert changed == 1
        tags = json.loads(db.get_by_id(id_a)['tags'])
        assert tags == ['fantasy', 'wizard', 'wise']

    def test_merge_source_equals_target(self, db: LibraryDatabase):
        _seed_card(db, 'A', ['fantasy', 'mage'])
        assert db.merge_tag_all('mage', 'mage') == 0


class TestDeleteTagAll:
    def test_delete_removes_from_cards(self, db: LibraryDatabase):
        id_a = _seed_card(db, 'A', ['fantasy', 'mage'])
        id_b = _seed_card(db, 'B', ['mage', 'wise'])
        changed = db.delete_tag_all('mage')
        assert changed == 2
        tags_a = json.loads(db.get_by_id(id_a)['tags'])
        tags_b = json.loads(db.get_by_id(id_b)['tags'])
        assert tags_a == ['fantasy']
        assert tags_b == ['wise']

    def test_delete_no_match(self, db: LibraryDatabase):
        _seed_card(db, 'A', ['fantasy'])
        assert db.delete_tag_all('nonexistent') == 0

    def test_delete_empty_arg(self, db: LibraryDatabase):
        _seed_card(db, 'A', ['fantasy'])
        assert db.delete_tag_all('') == 0
