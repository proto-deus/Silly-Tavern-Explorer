from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src.card_parser import read_card_data, write_chara_card_dual
from src.database import LibraryDatabase
from src.sillytavern_sync import (
    ExplorerSyncEntry,
    PullResult,
    PushResult,
    StCardEntry,
    SyncAction,
    SyncCategory,
    SyncPair,
    SyncPlanItem,
    SyncSummary,
    build_explorer_entries,
    build_pull_all_plan,
    build_sync_plan,
    bulk_sync,
    compare_libraries,
    compute_card_hash,
    link_pair,
    list_st_characters,
    push_card_to_st,
    pull_card_from_st,
)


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
def st_dir(tmp_path: Path) -> Path:
    d = tmp_path / 'st_characters'
    d.mkdir()
    return d


@pytest.fixture
def source_png(tmp_path: Path, card_data_v2: dict) -> Path:
    """A PNG with embedded card data (simulates an ST Explorer library card)."""
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    p = tmp_path / 'explorer_card.png'
    img.save(p, 'PNG')
    write_chara_card_dual(p, p, card_data_v2)
    return p


@pytest.fixture
def st_png(st_dir: Path, card_data_v2: dict) -> Path:
    """A PNG with embedded card data in the ST characters directory."""
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    p = st_dir / 'Test Hero.png'
    img.save(p, 'PNG')
    write_chara_card_dual(p, p, card_data_v2)
    return p


def _make_st_entry(st_dir: Path, name: str, card_data: dict) -> StCardEntry:
    """Helper: create a PNG in the ST dir and return an StCardEntry."""
    img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
    p = st_dir / f'{name}.png'
    img.save(p, 'PNG')
    d = dict(card_data, name=name, data=dict(card_data['data'], name=name))
    write_chara_card_dual(p, p, d)
    entries = list_st_characters(st_dir)
    return [e for e in entries if e.name == name][0]


class TestPushResult:
    def test_succeeded(self):
        r = PushResult(char_id=1, avatar_url='Hero.png')
        assert r.succeeded

    def test_not_succeeded(self):
        r = PushResult(char_id=1, avatar_url=None, error='boom')
        assert not r.succeeded


class TestPullResult:
    def test_succeeded(self):
        r = PullResult(avatar_url='Hero.png', char_id=5)
        assert r.succeeded

    def test_not_succeeded(self):
        r = PullResult(avatar_url='Hero.png', char_id=None, error='fail')
        assert not r.succeeded


class TestSyncSummary:
    def test_empty(self):
        s = SyncSummary()
        assert s.pulled == 0
        assert s.pushed == 0
        assert s.linked == 0
        assert s.deleted == 0
        assert s.skipped == 0
        assert s.error_count == 0
        assert s.message() == 'Nothing to sync.'

    def test_message_with_results(self):
        s = SyncSummary(pulled=2, pushed=1, linked=3)
        msg = s.message()
        assert 'Pulled 2 card(s)' in msg
        assert 'Pushed 1 card(s)' in msg
        assert 'Linked 3 card(s)' in msg

    def test_message_with_deleted(self):
        s = SyncSummary(deleted=4)
        assert 'Deleted 4 card(s)' in s.message()

    def test_message_with_errors(self):
        s = SyncSummary(pulled=1, errors=['a', 'b'])
        assert '2 error(s)' in s.message()

    def test_message_skip_only(self):
        s = SyncSummary(skipped=5)
        assert 'Skipped 5' in s.message()


class TestBuildSyncPlan:
    def _pair(self, cat, ex=None, st=None):
        return SyncPair(category=cat, explorer=ex, st=st)

    def _ex(self, char_id=1, st_url=None):
        return ExplorerSyncEntry(
            char_id=char_id, name='A', creator='C', source_path='/x.png',
            st_avatar_url=st_url, st_sync_hash=None, current_hash='h',
        )

    def _st(self, filename='A.png'):
        return StCardEntry(filename=filename, path=Path('/st/A.png'),
                           name='A', creator='C', card_hash='h', mtime=0.0)

    def test_only_st_pulls(self):
        pair = self._pair(SyncCategory.ONLY_ST, st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.PULL

    def test_st_changed_pulls(self):
        pair = self._pair(SyncCategory.ST_CHANGED, ex=self._ex(st_url='A.png'), st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.PULL

    def test_only_explorer_pushes(self):
        pair = self._pair(SyncCategory.ONLY_EXPLORER, ex=self._ex())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.PUSH

    def test_explorer_changed_pushes(self):
        pair = self._pair(SyncCategory.EXPLORER_CHANGED, ex=self._ex(st_url='A.png'), st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.PUSH

    def test_both_changed_skips(self):
        pair = self._pair(SyncCategory.BOTH_CHANGED, ex=self._ex(st_url='A.png'), st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_unlinked_match_skips(self):
        pair = self._pair(SyncCategory.UNLINKED_MATCH, ex=self._ex(), st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_in_sync_linked_skips(self):
        pair = self._pair(SyncCategory.IN_SYNC, ex=self._ex(st_url='A.png'), st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_in_sync_unlinked_links(self):
        pair = self._pair(SyncCategory.IN_SYNC, ex=self._ex(), st=self._st())
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.LINK

    def test_empty(self):
        assert build_sync_plan([]) == []


class TestPushCardToSt:
    def test_push_new_card(self, source_png: Path, st_dir: Path):
        result = push_card_to_st(
            {'id': 1, 'source_path': str(source_png)},
            read_card_data(source_png),
            st_dir,
            existing_filenames=set(),
        )
        assert result.succeeded
        assert result.avatar_url == 'Test Hero.png'
        assert (st_dir / 'Test Hero.png').exists()

    def test_push_writes_valid_card_data(self, source_png: Path, st_dir: Path):
        result = push_card_to_st(
            {'id': 1, 'source_path': str(source_png)},
            read_card_data(source_png),
            st_dir,
            existing_filenames=set(),
        )
        pushed_data = read_card_data(st_dir / result.avatar_url)
        assert pushed_data is not None
        assert pushed_data['name'] == 'Test Hero'

    def test_push_with_linked_name_overwrites(self, source_png: Path, st_dir: Path):
        existing = {'Old Name.png'}
        result = push_card_to_st(
            {'id': 1, 'source_path': str(source_png)},
            read_card_data(source_png),
            st_dir,
            existing_filenames=existing,
            linked_name='Old Name.png',
        )
        assert result.avatar_url == 'Old Name.png'

    def test_push_collision_appends_suffix(self, source_png: Path, st_dir: Path):
        existing = {'Test Hero.png'}
        result = push_card_to_st(
            {'id': 1, 'source_path': str(source_png)},
            read_card_data(source_png),
            st_dir,
            existing_filenames=existing,
        )
        assert result.avatar_url == 'Test Hero_1.png'

    def test_push_creates_directory_if_missing(self, source_png: Path, tmp_path: Path):
        st_dir = tmp_path / 'new_dir' / 'characters'
        result = push_card_to_st(
            {'id': 1, 'source_path': str(source_png)},
            read_card_data(source_png),
            st_dir,
            existing_filenames=set(),
        )
        assert result.succeeded
        assert (st_dir / 'Test Hero.png').exists()

    def test_push_missing_source_creates_placeholder(self, tmp_path: Path, st_dir: Path, card_data_v2: dict):
        result = push_card_to_st(
            {'id': 1, 'source_path': str(tmp_path / 'nonexistent.json')},
            card_data_v2,
            st_dir,
            existing_filenames=set(),
        )
        assert result.succeeded
        assert (st_dir / 'Test Hero.png').exists()


class TestPullCardFromSt:
    def test_pull_new_card(self, db: LibraryDatabase, st_png: Path):
        with patch('src.sillytavern_sync.count_card_tokens', return_value=100):
            entries = list_st_characters(st_png.parent)
            result = pull_card_from_st(entries[0], db)
        assert result.succeeded
        assert result.char_id is not None
        entry = db.get_by_id(result.char_id)
        assert entry['name'] == 'Test Hero'
        assert entry['st_avatar_url'] == 'Test Hero.png'
        assert entry['st_sync_hash'] is not None

    def test_pull_updates_linked_card(self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path):
        char_id = db.import_card(source_png)
        db.link_to_st(char_id, 'Test Hero.png')
        original_hash = 'old_hash'
        db.mark_st_synced(char_id, original_hash)

        with patch('src.sillytavern_sync.count_card_tokens', return_value=100):
            entries = list_st_characters(st_dir)
            result = pull_card_from_st(entries[0], db)

        assert result.succeeded
        assert result.char_id == char_id
        entry = db.get_by_id(char_id)
        assert entry['st_sync_hash'] != original_hash

    def test_pull_missing_st_file(self, db: LibraryDatabase, tmp_path: Path):
        fake_entry = StCardEntry(
            filename='Gone.png', path=tmp_path / 'Gone.png',
            name='Gone', creator='', card_hash='h', mtime=0.0,
        )
        result = pull_card_from_st(fake_entry, db)
        assert not result.succeeded
        assert result.error is not None


class TestLinkPair:
    def test_link_success(self, db: LibraryDatabase, source_png: Path, st_png: Path):
        char_id = db.import_card(source_png)
        entries = list_st_characters(st_png.parent)
        ex = ExplorerSyncEntry(
            char_id=char_id, name='Test Hero', creator='TestSuite',
            source_path=str(source_png), st_avatar_url=None,
            st_sync_hash=None, current_hash=entries[0].card_hash,
        )
        pair = SyncPair(category=SyncCategory.IN_SYNC, explorer=ex, st=entries[0])
        assert link_pair(pair, db)
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] == 'Test Hero.png'
        assert entry['st_sync_hash'] is not None

    def test_link_missing_pair(self, db: LibraryDatabase):
        pair = SyncPair(category=SyncCategory.IN_SYNC)
        assert not link_pair(pair, db)


class TestBulkSync:
    def test_pull_only_st(self, db: LibraryDatabase, st_dir: Path, st_png: Path, card_data_v2: dict):
        entries = list_st_characters(st_dir)
        pair = SyncPair(category=SyncCategory.ONLY_ST, st=entries[0])
        plan = [SyncPlanItem(pair, SyncAction.PULL)]

        with patch('src.sillytavern_sync.count_card_tokens', return_value=100):
            summary = bulk_sync(plan, db, st_dir)

        assert summary.pulled == 1
        assert summary.error_count == 0
        assert db.get_by_id(1) is not None

    def test_push_only_explorer(self, db: LibraryDatabase, source_png: Path, st_dir: Path):
        char_id = db.import_card(source_png)
        raw = read_card_data(source_png)
        ex = ExplorerSyncEntry(
            char_id=char_id, name='Test Hero', creator='TestSuite',
            source_path=str(source_png), st_avatar_url=None,
            st_sync_hash=None, current_hash=compute_card_hash(raw),
        )
        pair = SyncPair(category=SyncCategory.ONLY_EXPLORER, explorer=ex)
        plan = [SyncPlanItem(pair, SyncAction.PUSH)]

        summary = bulk_sync(plan, db, st_dir)

        assert summary.pushed == 1
        assert summary.error_count == 0
        assert (st_dir / 'Test Hero.png').exists()
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] == 'Test Hero.png'

    def test_skip_action(self, db: LibraryDatabase, st_dir: Path):
        pair = SyncPair(category=SyncCategory.IN_SYNC)
        plan = [SyncPlanItem(pair, SyncAction.SKIP)]
        summary = bulk_sync(plan, db, st_dir)
        assert summary.skipped == 1

    def test_cancellation(self, db: LibraryDatabase, st_dir: Path, card_data_v2: dict):
        entries = list_st_characters(st_dir)
        plan = [SyncPlanItem(SyncPair(category=SyncCategory.ONLY_ST, st=e), SyncAction.PULL)
                for e in entries]
        state = {'n': 0}

        def is_cancelled():
            state['n'] += 1
            return state['n'] > 0

        with patch('src.sillytavern_sync.count_card_tokens', return_value=100):
            summary = bulk_sync(plan, db, st_dir, is_cancelled=is_cancelled)
        assert summary.pulled == 0

    def test_empty_plan(self, db: LibraryDatabase, st_dir: Path):
        summary = bulk_sync([], db, st_dir)
        assert summary.pulled == 0
        assert summary.message() == 'Nothing to sync.'

    def test_full_round_trip(self, db: LibraryDatabase, source_png: Path, st_dir: Path):
        """Push a card to ST, then verify it appears in the ST directory."""
        char_id = db.import_card(source_png)
        raw = read_card_data(source_png)
        h = compute_card_hash(raw)

        ex = ExplorerSyncEntry(
            char_id=char_id, name='Test Hero', creator='TestSuite',
            source_path=str(source_png), st_avatar_url=None,
            st_sync_hash=None, current_hash=h,
        )
        plan = [SyncPlanItem(SyncPair(category=SyncCategory.ONLY_EXPLORER, explorer=ex), SyncAction.PUSH)]

        summary = bulk_sync(plan, db, st_dir)
        assert summary.pushed == 1

        st_entries = list_st_characters(st_dir)
        assert len(st_entries) == 1
        assert st_entries[0].name == 'Test Hero'

        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] == 'Test Hero.png'
        assert entry['st_sync_hash'] == h

    def test_delete_st(self, db: LibraryDatabase, st_dir: Path, st_png: Path):
        """Delete an ST file that has no linked explorer card."""
        entries = list_st_characters(st_dir)
        assert len(entries) == 1
        st_file = Path(entries[0].path)
        assert st_file.exists()

        pair = SyncPair(category=SyncCategory.ONLY_ST, st=entries[0])
        plan = [SyncPlanItem(pair, SyncAction.DELETE_ST)]

        summary = bulk_sync(plan, db, st_dir)
        assert summary.deleted == 1
        assert summary.error_count == 0
        assert not st_file.exists()

    def test_delete_st_unlinks_card(self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path):
        """Delete an ST file that has a linked explorer card — should unlink."""
        char_id = db.import_card(source_png)
        db.link_to_st(char_id, 'Test Hero.png')

        entries = list_st_characters(st_dir)
        pair = SyncPair(category=SyncCategory.ONLY_ST, st=entries[0])
        plan = [SyncPlanItem(pair, SyncAction.DELETE_ST)]

        summary = bulk_sync(plan, db, st_dir)
        assert summary.deleted == 1
        entry = db.get_by_id(char_id)
        assert entry['st_avatar_url'] is None

    def test_pull_skipped_when_explorer_changed_after_scan(
        self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path,
        card_data_v2: dict,
    ):
        """A stale PULL plan must not overwrite newer Explorer edits."""
        char_id = db.import_card(source_png)
        st_entries = list_st_characters(st_dir)
        raw_before = read_card_data(source_png)
        ex = ExplorerSyncEntry(
            char_id=char_id, name='Test Hero', creator='TestSuite',
            source_path=str(source_png), st_avatar_url='Test Hero.png',
            st_sync_hash='baseline', current_hash=compute_card_hash(raw_before),
        )
        pair = SyncPair(
            category=SyncCategory.ST_CHANGED, explorer=ex, st=st_entries[0],
        )
        plan = [SyncPlanItem(pair, SyncAction.PULL)]

        # The local card is edited AFTER the plan was built (plan is stale).
        from src.card_parser import write_chara_card_dual
        edited = dict(card_data_v2, description='LOCAL EDIT WINS')
        write_chara_card_dual(source_png, source_png, edited)
        local_before = read_card_data(source_png)

        with patch('src.sillytavern_sync.count_card_tokens', return_value=100):
            summary = bulk_sync(plan, db, st_dir)

        assert summary.pulled == 0
        assert summary.error_count == 1
        assert 'changed since the sync scan' in summary.errors[0]
        # The local edit survived untouched.
        assert read_card_data(source_png) == local_before

    def test_push_skipped_when_st_changed_after_scan(
        self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path,
        card_data_v2: dict,
    ):
        """A stale PUSH plan must not overwrite newer ST edits."""
        char_id = db.import_card(source_png)
        st_entries = list_st_characters(st_dir)
        raw_ex = read_card_data(source_png)
        ex = ExplorerSyncEntry(
            char_id=char_id, name='Test Hero', creator='TestSuite',
            source_path=str(source_png), st_avatar_url='Test Hero.png',
            st_sync_hash='baseline', current_hash=compute_card_hash(raw_ex),
        )
        pair = SyncPair(
            category=SyncCategory.EXPLORER_CHANGED, explorer=ex, st=st_entries[0],
        )
        plan = [SyncPlanItem(pair, SyncAction.PUSH)]

        # The ST card is edited AFTER the plan was built.
        from src.card_parser import write_chara_card_dual
        st_path = Path(st_entries[0].path)
        edited = dict(card_data_v2, description='ST EDIT WINS')
        write_chara_card_dual(st_path, st_path, edited)
        st_before = st_path.read_bytes()

        summary = bulk_sync(plan, db, st_dir)

        assert summary.pushed == 0
        assert summary.error_count == 1
        assert 'changed since the sync scan' in summary.errors[0]
        # The ST file was not overwritten.
        assert st_path.read_bytes() == st_before


class TestDeletionTombstones:
    """Cards deleted on purpose in ST Explorer must be deleted in ST (by
    Sync All) and never re-imported (by Pull All / Sync All)."""

    def _link_and_sync(self, db: LibraryDatabase, source_png: Path, sync_hash: str) -> int:
        char_id = db.import_card(source_png)
        db.link_to_st(char_id, 'Test Hero.png')
        db.mark_st_synced(char_id, sync_hash)
        return char_id

    # --- scan helpers (regression: stray nested defs caused
    # UnboundLocalError for _get_deleted_entries at scan time) ---

    def test_scan_pairs_direct_call(self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path):
        """_scan_pairs must be callable at module level, tombstones included."""
        from src.ui.widgets import sync_worker

        raw = read_card_data(source_png)
        char_id = db.import_card(source_png)
        db.link_to_st(char_id, 'Test Hero.png')
        db.mark_st_synced(char_id, compute_card_hash(raw))
        db.remove_card(char_id)

        pairs = sync_worker._scan_pairs(db, str(st_dir))
        assert len(pairs) == 1
        assert pairs[0].category == SyncCategory.DELETED_IN_EXPLORER

    def test_scan_pairs_clean_library(self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path):
        from src.ui.widgets import sync_worker

        char_id = db.import_card(source_png)
        db.link_to_st(char_id, 'Test Hero.png')
        db.mark_st_synced(char_id, compute_card_hash(read_card_data(source_png)))

        pairs = sync_worker._scan_pairs(db, str(st_dir))
        assert [p.category for p in pairs] == [SyncCategory.IN_SYNC]

    def test_get_deleted_entries_tolerates_missing_support(self):
        from src.ui.widgets import sync_worker

        class NoTombstoneSupport:
            pass

        assert sync_worker._get_deleted_entries(NoTombstoneSupport()) == []

    # --- database layer ---

    def test_remove_linked_card_records_tombstone(self, db: LibraryDatabase, source_png: Path):
        char_id = self._link_and_sync(db, source_png, 'baseline')
        db.remove_card(char_id)

        deleted = db.get_deleted_st_cards()
        assert len(deleted) == 1
        assert os.path.normcase(deleted[0]['st_avatar_url']) == os.path.normcase('Test Hero.png')
        assert deleted[0]['name'] == 'Test Hero'
        assert deleted[0]['creator'] == 'TestSuite'
        assert deleted[0]['st_sync_hash'] == 'baseline'
        assert deleted[0]['deleted_at']

    def test_remove_unlinked_card_records_no_tombstone(self, db: LibraryDatabase, source_png: Path):
        char_id = db.import_card(source_png)
        db.remove_card(char_id)
        assert db.get_deleted_st_cards() == []

    def test_unlink_then_delete_records_no_tombstone(self, db: LibraryDatabase, source_png: Path):
        """Unlinking first keeps the ST copy out of deletion propagation."""
        char_id = self._link_and_sync(db, source_png, 'baseline')
        db.unlink_from_st(char_id)
        db.remove_card(char_id)
        assert db.get_deleted_st_cards() == []

    def test_pull_superseded_card_records_no_tombstone(self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path):
        """A card replaced during a pull must not tombstone its own file."""
        char_id = db.import_card(source_png)
        db.link_to_st(char_id, 'Test Hero.png')
        # Remove the card's actual library source (the row's source_path)
        # so the pull takes the re-import path.
        entry = db.get_by_id(char_id)
        Path(entry['source_path']).unlink()

        with patch('src.sillytavern_sync.count_card_tokens', return_value=100):
            entries = list_st_characters(st_dir)
            result = pull_card_from_st(entries[0], db)

        assert result.succeeded
        assert result.char_id != char_id
        assert db.get_deleted_st_cards() == []
        assert db.get_by_id(char_id) is None
        new_entry = db.get_by_id(result.char_id)
        assert new_entry is not None
        assert new_entry['st_avatar_url'] == 'Test Hero.png'

    def test_record_and_clear_tombstone(self, db: LibraryDatabase):
        db.record_deleted_st_card('A.png', name='A', creator='C', sync_hash='h')
        assert len(db.get_deleted_st_cards()) == 1
        db.record_deleted_st_card('A.png', name='A', sync_hash='h2')
        assert len(db.get_deleted_st_cards()) == 1
        assert db.get_deleted_st_cards()[0]['st_sync_hash'] == 'h2'
        db.clear_deleted_st_card('A.png')
        assert db.get_deleted_st_cards() == []

    def test_clear_missing_tombstone_is_noop(self, db: LibraryDatabase):
        db.record_deleted_st_card('A.png')
        db.clear_deleted_st_card('NeverSeen.png')
        assert len(db.get_deleted_st_cards()) == 1

    def test_link_to_st_clears_tombstone(self, db: LibraryDatabase, source_png: Path):
        """Re-creating/re-linking a card revokes the deletion intent."""
        char_id = self._link_and_sync(db, source_png, 'baseline')
        db.remove_card(char_id)
        assert len(db.get_deleted_st_cards()) == 1

        new_id = db.import_card(source_png)
        db.link_to_st(new_id, 'Test Hero.png')
        assert db.get_deleted_st_cards() == []

    # --- sync flow ---

    def test_sync_all_propagates_deletion_to_st(
        self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path,
    ):
        """Delete locally → Sync All deletes the ST copy, imports nothing."""
        raw = read_card_data(source_png)
        baseline = compute_card_hash(raw)
        char_id = self._link_and_sync(db, source_png, baseline)
        db.remove_card(char_id)

        pairs = compare_libraries([], list_st_characters(st_dir), db.get_deleted_st_cards())
        assert len(pairs) == 1
        assert pairs[0].category == SyncCategory.DELETED_IN_EXPLORER

        plan = build_sync_plan(pairs)
        assert plan[0].action == SyncAction.DELETE_ST

        summary = bulk_sync(plan, db, st_dir)
        assert summary.deleted == 1
        assert summary.error_count == 0
        assert not (st_dir / 'Test Hero.png').exists()
        # The tombstone is fulfilled and nothing was re-imported.
        assert db.get_deleted_st_cards() == []
        assert db.get_all() == []

    def test_pull_all_does_not_reimport_tombstoned_card(
        self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path,
    ):
        raw = read_card_data(source_png)
        char_id = self._link_and_sync(db, source_png, compute_card_hash(raw))
        db.remove_card(char_id)

        pairs = compare_libraries([], list_st_characters(st_dir), db.get_deleted_st_cards())
        plan = build_pull_all_plan(pairs)
        assert all(item.action == SyncAction.SKIP for item in plan)

        summary = bulk_sync(plan, db, st_dir)
        assert summary.pulled == 0
        assert db.get_all() == []
        assert (st_dir / 'Test Hero.png').exists()

    def test_push_after_delete_leaves_old_file_to_next_sync(
        self, db: LibraryDatabase, st_dir: Path, st_png: Path, source_png: Path,
    ):
        """Delete a linked card, push a new card with the same name: the
        pushed card must not overwrite the tombstoned ST file, and the
        old copy is cleaned up by the next Sync All."""
        raw = read_card_data(source_png)
        char_id = self._link_and_sync(db, source_png, compute_card_hash(raw))
        db.remove_card(char_id)

        # A different card, same name → new card in the library.
        new_id = db.import_card(source_png)
        ex = ExplorerSyncEntry(
            char_id=new_id, name='Test Hero', creator='TestSuite',
            source_path=str(source_png), st_avatar_url=None,
            st_sync_hash=None, current_hash=compute_card_hash(raw),
        )
        plan = [SyncPlanItem(SyncPair(category=SyncCategory.ONLY_EXPLORER, explorer=ex), SyncAction.PUSH)]
        summary = bulk_sync(plan, db, st_dir)
        assert summary.pushed == 1
        # Collision suffix: the old (tombstoned) file is left alone.
        assert (st_dir / 'Test Hero.png').exists()
        assert (st_dir / 'Test Hero_1.png').exists()
        assert db.get_by_id(new_id)['st_avatar_url'] == 'Test Hero_1.png'
        # The tombstone for the old file is still pending...
        deleted_urls = [d['st_avatar_url'] for d in db.get_deleted_st_cards()]
        assert [os.path.normcase(u) for u in deleted_urls] == [os.path.normcase('Test Hero.png')]

        # ...and the next Sync All deletes exactly the old copy.
        pairs = compare_libraries(
            build_explorer_entries(db.get_all()),
            list_st_characters(st_dir),
            db.get_deleted_st_cards(),
        )
        sync_plan = build_sync_plan(pairs)
        assert [i.action for i in sync_plan] == [SyncAction.SKIP, SyncAction.DELETE_ST]
        summary = bulk_sync(sync_plan, db, st_dir)
        assert summary.deleted == 1
        assert not (st_dir / 'Test Hero.png').exists()
        assert (st_dir / 'Test Hero_1.png').exists()
        assert db.get_deleted_st_cards() == []
        assert db.get_by_id(new_id) is not None


class TestSyncWorkerClass:
    def test_class_importable(self):
        from src.ui.widgets.sync_worker import SyncWorker
        assert SyncWorker is not None

    def test_construct_and_cancel(self, tmp_path: Path):
        from src.ui.widgets.sync_worker import SyncWorker
        worker = SyncWorker(db=None, plan=[], characters_dir=str(tmp_path))
        assert worker.plan == []
        assert worker._cancel is False
        worker.cancel()
        assert worker._cancel is True


class TestScanWorkerClass:
    def test_importable(self):
        from src.ui.widgets.sync_worker import ScanWorker
        assert ScanWorker is not None

    def test_construct_and_cancel(self, tmp_path: Path):
        from src.ui.widgets.sync_worker import ScanWorker
        worker = ScanWorker(db=None, characters_dir=str(tmp_path))
        assert worker.characters_dir == str(tmp_path)
        assert worker._cancel is False
        worker.cancel()
        assert worker._cancel is True


class TestPushPullWorkerClass:
    def test_importable(self):
        from src.ui.widgets.sync_worker import PushPullWorker
        assert PushPullWorker is not None

    def test_construct(self, tmp_path: Path):
        from src.sillytavern_sync import SyncAction
        from src.ui.widgets.sync_worker import PushPullWorker
        worker = PushPullWorker(db=None, characters_dir=str(tmp_path),
                                 char_id=7, action=SyncAction.PUSH)
        assert worker.char_id == 7
        assert worker.action == SyncAction.PUSH
