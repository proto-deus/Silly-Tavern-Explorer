from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.database import LibraryDatabase
from src.ui.widgets.stats_dialog import (
    _bucket_tokens,
    compute_bar_width,
    top_n_tags,
)


# ---------------------------------------------------------------------------
# Pure-function tests (no DB, no Qt)
# ---------------------------------------------------------------------------


class TestComputeBarWidth:
    def test_full_width(self):
        assert compute_bar_width(100, 100) == 260

    def test_half(self):
        assert compute_bar_width(50, 100) == 130

    def test_zero_value(self):
        assert compute_bar_width(0, 100) == 0

    def test_zero_max(self):
        assert compute_bar_width(50, 0) == 0

    def test_negative_value(self):
        assert compute_bar_width(-5, 100) == 0

    def test_negative_max(self):
        assert compute_bar_width(50, -10) == 0

    def test_minimum_visible(self):
        # A tiny non-zero value should still produce a visible bar.
        assert compute_bar_width(1, 10000) >= 2

    def test_custom_max_width(self):
        assert compute_bar_width(50, 100, max_width=200) == 100

    def test_value_exceeds_max(self):
        # If value > max_value the bar can exceed max_width.
        result = compute_bar_width(200, 100)
        assert result == 520


class TestTopNTags:
    def test_basic(self):
        counts = {'a': 5, 'b': 3, 'c': 10, 'd': 1}
        result = top_n_tags(counts, 3)
        assert result == [('c', 10), ('a', 5), ('b', 3)]

    def test_tiebreak_by_name(self):
        counts = {'b': 5, 'a': 5, 'c': 3}
        result = top_n_tags(counts, 2)
        assert result == [('a', 5), ('b', 5)]

    def test_fewer_than_n(self):
        counts = {'a': 1}
        result = top_n_tags(counts, 10)
        assert result == [('a', 1)]

    def test_empty(self):
        assert top_n_tags({}, 10) == []

    def test_default_n_is_10(self):
        counts = {str(i): i for i in range(15)}
        result = top_n_tags(counts)
        assert len(result) == 10
        assert result[0] == ('14', 14)


class TestBucketTokens:
    def test_basic_distribution(self):
        cards = [
            {'token_count': 100},
            {'token_count': 400},
            {'token_count': 600},
            {'token_count': 1200},
            {'token_count': 5000},
        ]
        buckets = _bucket_tokens(cards)
        assert buckets == [
            ('0-499', 2),
            ('500-999', 1),
            ('1000-1999', 1),
            ('2000-3999', 0),
            ('4000+', 1),
        ]

    def test_empty(self):
        buckets = _bucket_tokens([])
        assert buckets == [
            ('0-499', 0),
            ('500-999', 0),
            ('1000-1999', 0),
            ('2000-3999', 0),
            ('4000+', 0),
        ]

    def test_boundary_values(self):
        # 499 goes in first bucket, 500 in second, 1000 in third, etc.
        cards = [
            {'token_count': 499},
            {'token_count': 500},
            {'token_count': 999},
            {'token_count': 1000},
            {'token_count': 1999},
            {'token_count': 2000},
            {'token_count': 3999},
            {'token_count': 4000},
        ]
        buckets = _bucket_tokens(cards)
        assert buckets[0] == ('0-499', 1)       # 499
        assert buckets[1] == ('500-999', 2)    # 500, 999
        assert buckets[2] == ('1000-1999', 2)  # 1000, 1999
        assert buckets[3] == ('2000-3999', 2)  # 2000, 3999
        assert buckets[4] == ('4000+', 1)      # 4000

    def test_missing_token_count(self):
        cards = [{'token_count': 100}, {}]
        buckets = _bucket_tokens(cards)
        assert buckets[0] == ('0-499', 2)  # 100 and 0 both fall here

    def test_zero_tokens(self):
        cards = [{'token_count': 0}]
        buckets = _bucket_tokens(cards)
        assert buckets[0] == ('0-499', 1)


# ---------------------------------------------------------------------------
# Database-level stats tests
# ---------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    db_path = tmp_path / 'test_stats_lib.db'
    with patch('src.database._get_data_dir', return_value=tmp_path), \
         patch('src.database._get_library_dir', return_value=tmp_path / 'library'), \
         patch('src.database._get_thumbnail_dir', return_value=tmp_path / 'thumbnails'):
        (tmp_path / 'library').mkdir(exist_ok=True)
        (tmp_path / 'thumbnails').mkdir(exist_ok=True)
        yield LibraryDatabase(db_path)


def _seed_card(db: LibraryDatabase, name: str, creator: str = '', tokens: int = 0,
               spec_version: str = '2.0', tags: list[str] | None = None,
               favorite: bool = False) -> int:
    """Insert a card row directly (bypasses PNG file I/O)."""
    with db._connect() as conn:
        cursor = conn.execute(
            'INSERT INTO characters (name, source_path, tags, creator, '
            'description_preview, creator_notes, token_count, spec_version, '
            'is_favorite, create_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (name, f'/fake/{name}.png', json.dumps(tags or []), creator, '', '',
             tokens, spec_version, int(favorite), ''),
        )
        conn.commit()
        return cursor.lastrowid


class TestGetDetailedStats:
    def test_empty_library(self, db: LibraryDatabase):
        stats = db.get_detailed_stats()
        assert stats['count'] == 0
        assert stats['total_tokens'] == 0
        assert stats['avg_tokens'] == 0
        assert stats['min_tokens'] == 0
        assert stats['max_tokens'] == 0
        assert stats['favorites'] == 0

    def test_with_cards(self, db: LibraryDatabase):
        _seed_card(db, 'A', tokens=100)
        _seed_card(db, 'B', tokens=300, favorite=True)
        _seed_card(db, 'C', tokens=500)
        stats = db.get_detailed_stats()
        assert stats['count'] == 3
        assert stats['total_tokens'] == 900
        assert stats['avg_tokens'] == 300.0
        assert stats['min_tokens'] == 100
        assert stats['max_tokens'] == 500
        assert stats['favorites'] == 1

    def test_avg_rounded(self, db: LibraryDatabase):
        _seed_card(db, 'A', tokens=100)
        _seed_card(db, 'B', tokens=101)
        _seed_card(db, 'C', tokens=103)
        stats = db.get_detailed_stats()
        assert stats['avg_tokens'] == 101.3

    def test_all_favorites(self, db: LibraryDatabase):
        _seed_card(db, 'A', tokens=100, favorite=True)
        _seed_card(db, 'B', tokens=200, favorite=True)
        stats = db.get_detailed_stats()
        assert stats['favorites'] == 2


class TestGetCreatorCounts:
    def test_empty(self, db: LibraryDatabase):
        assert db.get_creator_counts() == []

    def test_counts(self, db: LibraryDatabase):
        _seed_card(db, 'A', creator='Alice')
        _seed_card(db, 'B', creator='Alice')
        _seed_card(db, 'C', creator='Bob')
        counts = db.get_creator_counts()
        assert counts == [('Alice', 2), ('Bob', 1)]

    def test_empty_creator_shown_as_unknown(self, db: LibraryDatabase):
        _seed_card(db, 'A', creator='')
        counts = db.get_creator_counts()
        assert counts == [('Unknown', 1)]

    def test_sorted_by_count_desc(self, db: LibraryDatabase):
        _seed_card(db, 'A', creator='Alice')
        _seed_card(db, 'B', creator='Bob')
        _seed_card(db, 'C', creator='Bob')
        counts = db.get_creator_counts()
        assert counts[0] == ('Bob', 2)
        assert counts[1] == ('Alice', 1)


class TestGetSpecVersionCounts:
    def test_empty(self, db: LibraryDatabase):
        assert db.get_spec_version_counts() == {}

    def test_counts(self, db: LibraryDatabase):
        _seed_card(db, 'A', spec_version='2.0')
        _seed_card(db, 'B', spec_version='2.0')
        _seed_card(db, 'C', spec_version='3.0')
        counts = db.get_spec_version_counts()
        assert counts == {'2.0': 2, '3.0': 1}

    def test_empty_spec_shown_as_unknown(self, db: LibraryDatabase):
        _seed_card(db, 'A', spec_version='')
        counts = db.get_spec_version_counts()
        assert counts == {'Unknown': 1}


class TestGetCardsPerWeek:
    def test_empty(self, db: LibraryDatabase):
        assert db.get_cards_per_week() == []

    def test_returns_week_counts(self, db: LibraryDatabase):
        _seed_card(db, 'A')
        _seed_card(db, 'B')
        per_week = db.get_cards_per_week()
        # Both cards are added in the same week (now), so one group of 2.
        assert len(per_week) >= 1
        assert per_week[0][1] == 2

    def test_sorted_oldest_first(self, db: LibraryDatabase):
        _seed_card(db, 'A')
        _seed_card(db, 'B')
        per_week = db.get_cards_per_week()
        weeks = [w for w, _ in per_week]
        assert weeks == sorted(weeks)
