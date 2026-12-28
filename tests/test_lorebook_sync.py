"""Tests for two-way lorebook sync with SillyTavern world-info directories.

Covers path derivation, baseline state persistence, pair classification
(only/changed/conflict/in-sync), format-agnostic semantic comparison,
push/pull conversions, plan builders, and the bulk executor.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.card_models import BookEntry, CharacterBook
from src import lorebook_store
from src.lorebook_sync import (
    LorebookPlanItem,
    LorebookSyncCategory,
    LorebookSyncPair,
    bulk_lorebook_sync,
    build_lorebook_pull_all_plan,
    build_lorebook_push_all_plan,
    build_lorebook_sync_plan,
    compare_lorebooks,
    list_explorer_lorebooks,
    list_st_lorebooks,
    load_sync_state,
    pull_lorebook,
    push_lorebook,
    resolve_worlds_dir,
    save_sync_state,
    semantic_hash_of_book,
)
from src.sillytavern_sync import SyncAction


def make_book(name: str = 'Alpha', keys: list[str] | None = None) -> CharacterBook:
    return CharacterBook(
        name=name,
        description=f'{name} description',
        scan_depth=3,
        token_budget=512,
        recursive_scanning=True,
        entries=[
            BookEntry(
                name=f'{name} entry',
                keys=keys or [name.lower()],
                content=f'Content of {name}.',
                insertion_order=100,
                depth=2,
            ),
        ],
    )


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Point the lorebook store + sync state at a temp directory."""
    monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
    return tmp_path


@pytest.fixture
def worlds_dir(tmp_path):
    d = tmp_path / 'st' / 'worlds'
    d.mkdir(parents=True)
    return d


def write_st_book(worlds_dir: Path, filename: str, book: CharacterBook) -> Path:
    payload = lorebook_store.book_to_st_world_info(book)
    target = worlds_dir / filename
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8',
    )
    return target


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

class TestResolveWorldsDir:

    def test_sibling_of_characters(self):
        # Portable check: build the path with this OS's separator so the
        # parent/sibling logic is exercised on every platform.
        parent = Path('ST') / 'data' / 'default-user'
        assert resolve_worlds_dir(parent / 'characters') == parent / 'worlds'
        if os.name == 'nt':
            # A raw backslash-separated Windows string is only a multi-level
            # path on Windows; on POSIX it is a single flat filename (and the
            # portable assertion above covers that case).
            assert resolve_worlds_dir(r'C:\ST\data\default-user\characters') \
                == Path(r'C:\ST\data\default-user\worlds')

    def test_case_insensitive_characters_name(self):
        assert resolve_worlds_dir('/st/data/user/Characters') \
            == Path('/st/data/user/worlds')

    def test_fallback_for_nonstandard_path(self):
        assert resolve_worlds_dir('/somewhere/else') == Path('/somewhere/worlds')


# ---------------------------------------------------------------------------
# Baseline state
# ---------------------------------------------------------------------------

class TestSyncState:

    def test_round_trip(self, isolated_home):
        save_sync_state({'a.json': {'explorer': 'h1', 'st': 'h2'}})
        assert load_sync_state() == {'a.json': {'explorer': 'h1', 'st': 'h2'}}

    def test_missing_or_corrupt_state_is_empty(self, isolated_home):
        assert load_sync_state() == {}
        isolated_home.joinpath('lorebook_sync_state.json').write_text('{bad')
        assert load_sync_state() == {}


# ---------------------------------------------------------------------------
# Comparison / classification
# ---------------------------------------------------------------------------

class TestCompareLorebooks:

    def test_only_sides(self, isolated_home, worlds_dir):
        lorebook_store.save_lorebook('alpha.json', make_book('Alpha'))
        write_st_book(worlds_dir, 'beta.json', make_book('Beta'))

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir), {})
        cats = {p.category for p in pairs}
        assert cats == {LorebookSyncCategory.ONLY_EXPLORER,
                        LorebookSyncCategory.ONLY_ST}

    def test_filename_matching_is_case_insensitive(self, isolated_home, worlds_dir):
        """MyWorld.json (Explorer) pairs with myworld.json (ST).

        os.path.normcase is a no-op on POSIX, so on a case-insensitive macOS
        volume these looked like two unrelated books and a push then
        overwrote the *other* book's file.
        """
        lorebook_store.save_lorebook('MyWorld.json', make_book('MyWorld'))
        write_st_book(worlds_dir, 'myworld.json', make_book('MyWorld'))

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir), {})
        assert len(pairs) == 1
        assert pairs[0].category == LorebookSyncCategory.IN_SYNC
        assert pairs[0].explorer is not None and pairs[0].st is not None

    def test_identical_content_in_sync_across_formats(self, isolated_home, worlds_dir):
        """Explorer-schema and its ST-native conversion must compare equal."""
        book = make_book('Same')
        lorebook_store.save_lorebook('same.json', book)
        write_st_book(worlds_dir, 'same.json', book)

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir), {})
        assert len(pairs) == 1
        assert pairs[0].category is LorebookSyncCategory.IN_SYNC

    def test_differing_content_without_baseline_is_conflict(self, isolated_home, worlds_dir):
        lorebook_store.save_lorebook('x.json', make_book('Mine'))
        write_st_book(worlds_dir, 'x.json', make_book('Theirs'))

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir), {})
        assert pairs[0].category is LorebookSyncCategory.BOTH_CHANGED

    def test_baseline_detects_st_change(self, isolated_home, worlds_dir):
        original = make_book('Orig')
        lorebook_store.save_lorebook('y.json', original)
        sem = semantic_hash_of_book(original)
        save_sync_state({'y.json': {'explorer': sem, 'st': sem}})
        # Only the ST side changes afterwards.
        write_st_book(worlds_dir, 'y.json', make_book('Edited on ST'))

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir),
                                  load_sync_state())
        assert pairs[0].category is LorebookSyncCategory.ST_CHANGED

    def test_baseline_detects_explorer_change(self, isolated_home, worlds_dir):
        original = make_book('Orig')
        write_st_book(worlds_dir, 'z.json', original)
        sem = semantic_hash_of_book(original)
        save_sync_state({'z.json': {'explorer': sem, 'st': sem}})
        # Only the Explorer side changes afterwards.
        lorebook_store.save_lorebook('z.json', make_book('Edited locally'))

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir),
                                  load_sync_state())
        assert pairs[0].category is LorebookSyncCategory.EXPLORER_CHANGED

    def test_corrupt_st_file_is_skipped(self, isolated_home, worlds_dir):
        """Unparseable world files are skipped (mirroring card sync)."""
        (worlds_dir / 'broken.json').write_text('not json{', encoding='utf-8')
        assert list_st_lorebooks(worlds_dir) == []


# ---------------------------------------------------------------------------
# Push / Pull
# ---------------------------------------------------------------------------

class TestPushPull:

    def test_push_writes_st_native_format(self, isolated_home, worlds_dir):
        lorebook_store.save_lorebook('pushed.json', make_book('Pushed'))
        entry = list_explorer_lorebooks()[0]

        error = push_lorebook(entry, worlds_dir)
        assert error is None

        raw = json.loads((worlds_dir / 'pushed.json').read_text(encoding='utf-8'))
        assert set(raw['entries'].keys()) == {'0'}
        st_entry = raw['entries']['0']
        assert st_entry['key'] == ['pushed']
        assert st_entry['comment'] == 'Pushed entry'
        assert st_entry['content'] == 'Content of Pushed.'
        assert raw.get('token_budget') == 512

    def test_push_then_compare_is_in_sync(self, isolated_home, worlds_dir):
        lorebook_store.save_lorebook('sync-me.json', make_book('SyncMe'))
        entry = list_explorer_lorebooks()[0]
        assert push_lorebook(entry, worlds_dir) is None

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir),
                                  load_sync_state())
        assert pairs[0].category is LorebookSyncCategory.IN_SYNC

    def test_pull_imports_and_preserves_filename(self, isolated_home, worlds_dir):
        write_st_book(worlds_dir, 'from-st.json', make_book('FromST'))
        st_entry = list_st_lorebooks(worlds_dir)[0]
        assert st_entry.filename == 'from-st.json'

        error = pull_lorebook(st_entry)
        assert error is None

        loaded = lorebook_store.load_lorebook('from-st.json')
        assert loaded is not None
        assert loaded.name == 'FromST'
        assert loaded.entries[0].keys == ['fromst']

    def test_pull_then_compare_is_in_sync(self, isolated_home, worlds_dir):
        write_st_book(worlds_dir, 'roundtrip.json', make_book('RT'))
        st_entry = list_st_lorebooks(worlds_dir)[0]
        assert pull_lorebook(st_entry) is None

        pairs = compare_lorebooks(list_explorer_lorebooks(),
                                  list_st_lorebooks(worlds_dir),
                                  load_sync_state())
        assert pairs[0].category is LorebookSyncCategory.IN_SYNC

    def test_full_cycle_explorer_to_st_to_explorer(self, isolated_home, worlds_dir):
        """push -> pull back keeps the book semantically equivalent.

        The pulled book carries ST-normalized extension fields (uid,
        selective, probability, ...), so equivalence is asserted on the
        normalized form plus the modeled fields.
        """
        book = make_book('Cycle', keys=['cyc'])
        lorebook_store.save_lorebook('cycle.json', book)
        entry = list_explorer_lorebooks()[0]
        assert push_lorebook(entry, worlds_dir) is None

        st_entry = list_st_lorebooks(worlds_dir)[0]
        assert pull_lorebook(st_entry) is None
        pulled = lorebook_store.load_lorebook('cycle.json')
        assert semantic_hash_of_book(pulled) == semantic_hash_of_book(book)
        assert pulled.name == book.name
        assert pulled.description == book.description
        assert pulled.scan_depth == book.scan_depth
        assert pulled.token_budget == book.token_budget
        assert pulled.recursive_scanning == book.recursive_scanning
        assert pulled.entries[0].name == book.entries[0].name
        assert pulled.entries[0].keys == book.entries[0].keys
        assert pulled.entries[0].content == book.entries[0].content
        assert pulled.entries[0].insertion_order == book.entries[0].insertion_order
        assert pulled.entries[0].depth == book.entries[0].depth


# ---------------------------------------------------------------------------
# Plans / bulk execution
# ---------------------------------------------------------------------------

def _pair(cat: LorebookSyncCategory) -> LorebookSyncPair:
    return LorebookSyncPair(category=cat)


class TestPlans:

    def test_pull_all_skips_conflicts_and_local_changes(self):
        pairs = [
            _pair(LorebookSyncCategory.ONLY_ST),
            _pair(LorebookSyncCategory.ST_CHANGED),
            _pair(LorebookSyncCategory.EXPLORER_CHANGED),
            _pair(LorebookSyncCategory.BOTH_CHANGED),
            _pair(LorebookSyncCategory.ONLY_EXPLORER),
            _pair(LorebookSyncCategory.IN_SYNC),
        ]
        actions = [item.action for item in build_lorebook_pull_all_plan(pairs)]
        assert SyncAction.DELETE_ST not in actions
        assert actions.count(SyncAction.PULL) == 2
        assert actions.count(SyncAction.SKIP) == 4

    def test_push_all_skips_conflicts_and_remote_changes(self):
        pairs = [
            _pair(LorebookSyncCategory.ONLY_EXPLORER),
            _pair(LorebookSyncCategory.EXPLORER_CHANGED),
            _pair(LorebookSyncCategory.ST_CHANGED),
            _pair(LorebookSyncCategory.BOTH_CHANGED),
        ]
        actions = [item.action for item in build_lorebook_push_all_plan(pairs)]
        assert actions.count(SyncAction.PUSH) == 2
        assert actions.count(SyncAction.SKIP) == 2

    def test_default_sync_plan_moves_both_ways_but_not_conflicts(self):
        pairs = [
            _pair(LorebookSyncCategory.ONLY_ST),
            _pair(LorebookSyncCategory.ONLY_EXPLORER),
            _pair(LorebookSyncCategory.BOTH_CHANGED),
        ]
        plan = build_lorebook_sync_plan(pairs)
        assert [i.action for i in plan] == [
            SyncAction.PULL, SyncAction.PUSH, SyncAction.SKIP,
        ]


class TestBulkSync:

    def test_bulk_pull_imports_and_counts(self, isolated_home, worlds_dir):
        write_st_book(worlds_dir, 'bulk.json', make_book('Bulk'))
        st_entry = list_st_lorebooks(worlds_dir)[0]
        pair = LorebookSyncPair(category=LorebookSyncCategory.ONLY_ST, st=st_entry)

        progress: list[tuple[int, int, str]] = []
        summary = bulk_lorebook_sync(
            [LorebookPlanItem(pair, SyncAction.PULL)],
            worlds_dir,
            on_progress=lambda c, t, n: progress.append((c, t, n)),
        )
        assert summary.pulled == 1
        assert summary.errors == []
        assert lorebook_store.load_lorebook('bulk.json') is not None
        assert progress == [(1, 1, 'bulk.json')]

    def test_bulk_cancelled_before_work(self, isolated_home, worlds_dir):
        write_st_book(worlds_dir, 'cancel.json', make_book('Cancel'))
        st_entry = list_st_lorebooks(worlds_dir)[0]
        pair = LorebookSyncPair(category=LorebookSyncCategory.ONLY_ST, st=st_entry)

        summary = bulk_lorebook_sync(
            [LorebookPlanItem(pair, SyncAction.PULL)],
            worlds_dir,
            is_cancelled=lambda: True,
        )
        assert summary.pulled == 0
        assert lorebook_store.list_lorebooks() == []

    def test_bulk_skip_counted(self, isolated_home, worlds_dir):
        pair = LorebookSyncPair(category=LorebookSyncCategory.IN_SYNC)

        summary = bulk_lorebook_sync(
            [LorebookPlanItem(pair, SyncAction.SKIP)], worlds_dir,
        )
        assert summary.skipped == 1
