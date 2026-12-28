from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from src.card_parser import write_chara_card_dual
from src.sillytavern_sync import (
    DeletedCardEntry,
    ExplorerSyncEntry,
    StCardEntry,
    SyncAction,
    SyncCategory,
    SyncPair,
    build_explorer_entries,
    build_pull_all_plan,
    build_push_all_plan,
    build_sync_plan,
    category_label,
    compare_libraries,
    compute_card_hash,
    detect_st_installs,
    list_st_characters,
    resolve_st_filename,
    sanitize_st_filename,
    st_filename_for,
    summarize_pairs,
)
from src.card_models import CharacterCard


class TestSanitizeStFilename:
    def test_plain_name(self):
        assert sanitize_st_filename('Test Hero') == 'Test Hero'

    def test_strips_illegal_chars(self):
        assert sanitize_st_filename('Test: Hero*') == 'Test Hero'

    def test_strips_all_illegal(self):
        for ch in '\\?*:/|"<>':
            assert sanitize_st_filename(f'A{ch}B') == 'AB'

    def test_strips_control_chars(self):
        assert sanitize_st_filename('A\x00B\x01C') == 'ABC'

    def test_trims_whitespace(self):
        assert sanitize_st_filename('  Hero  ') == 'Hero'

    def test_trims_dots(self):
        assert sanitize_st_filename('..Hero..') == 'Hero'

    def test_empty_returns_untitled(self):
        assert sanitize_st_filename('') == 'untitled'
        assert sanitize_st_filename('   ') == 'untitled'
        assert sanitize_st_filename('...') == 'untitled'

    def test_all_illegal_returns_untitled(self):
        assert sanitize_st_filename('??**') == 'untitled'

    def test_truncates_long_name(self):
        result = sanitize_st_filename('A' * 300)
        assert len(result) == 200


class TestStFilenameFor:
    def test_basic(self):
        card = CharacterCard(name='Aria')
        assert st_filename_for(card) == 'Aria.png'

    def test_sanitizes_name(self):
        card = CharacterCard(name='Test: Hero*')
        assert st_filename_for(card) == 'Test Hero.png'

    def test_empty_name(self):
        card = CharacterCard(name='')
        assert st_filename_for(card) == 'untitled.png'


class TestResolveStFilename:
    def test_no_collision(self):
        result = resolve_st_filename('Hero.png', set())
        assert result == 'Hero.png'

    def test_collision_appends_suffix(self):
        existing = {'Hero.png'}
        result = resolve_st_filename('Hero.png', existing)
        assert result == 'Hero_1.png'

    def test_multiple_collisions(self):
        existing = {'Hero.png', 'Hero_1.png', 'Hero_2.png'}
        result = resolve_st_filename('Hero.png', existing)
        assert result == 'Hero_3.png'

    def test_linked_name_overrides(self):
        existing = {'Hero.png'}
        result = resolve_st_filename('Hero.png', existing, linked_name='Hero.png')
        assert result == 'Hero.png'

    def test_linked_name_overrides_collision(self):
        existing = {'Linked.png', 'Hero.png'}
        result = resolve_st_filename('Hero.png', existing, linked_name='Linked.png')
        assert result == 'Linked.png'

    def test_no_collision_with_linked(self):
        result = resolve_st_filename('Hero.png', set(), linked_name='Custom.png')
        assert result == 'Custom.png'

    def test_case_insensitive_collision(self):
        existing = {'Noah.png'}
        result = resolve_st_filename('noah.png', existing)
        assert result == 'noah_1.png'

    def test_case_insensitive_collision_reversed(self):
        existing = {'noah.png'}
        result = resolve_st_filename('Noah.png', existing)
        assert result == 'Noah_1.png'

    def test_unsafe_linked_name_is_ignored(self):
        """Regression: the DB-supplied link name was returned verbatim and
        joined onto the characters dir - '..' or a directory part escaped it."""
        assert resolve_st_filename('Hero.png', set(), linked_name='..') == 'Hero.png'
        assert resolve_st_filename('Hero.png', set(), linked_name='../evil.png') == 'evil.png'
        assert resolve_st_filename('Hero.png', set(), linked_name='a/b.png') == 'b.png'

    def test_safe_linked_name_is_reused_verbatim(self):
        assert resolve_st_filename('Hero.png', set(), linked_name='Hero_1.png') == 'Hero_1.png'


class TestComputeCardHash:
    def test_same_dict_same_hash(self, card_data_v2: dict):
        h1 = compute_card_hash(card_data_v2)
        h2 = compute_card_hash(card_data_v2)
        assert h1 == h2

    def test_different_content_different_hash(self, card_data_v2: dict):
        d2 = dict(card_data_v2)
        d2['name'] = 'Different'
        assert compute_card_hash(card_data_v2) != compute_card_hash(d2)

    def test_spec_stripped(self, card_data_v2: dict):
        d1 = dict(card_data_v2, spec='chara_card_v2', spec_version='2.0')
        d2 = dict(card_data_v2, spec='chara_card_v3', spec_version='3.0')
        assert compute_card_hash(d1) == compute_card_hash(d2)

    def test_key_order_irrelevant(self, card_data_v2: dict):
        d1 = {'name': 'A', 'description': 'B'}
        d2 = {'description': 'B', 'name': 'A'}
        assert compute_card_hash(d1) == compute_card_hash(d2)

    def test_non_finite_floats_do_not_crash(self, card_data_v2: dict):
        """NaN/Infinity payloads (json.loads accepts them) must still hash.

        The old canonicaliser passed them through and json.dumps(allow_nan=False)
        raised, aborting the whole sync scan over one hand-edited card.
        """
        d = dict(card_data_v2)
        d['data'] = dict(card_data_v2['data'], talkativeness=float('nan'))
        h1 = compute_card_hash(d)
        h2 = compute_card_hash(d)
        assert h1 == h2

        d_inf = dict(card_data_v2)
        d_inf['extra'] = float('inf')
        assert compute_card_hash(d_inf) == compute_card_hash(
            dict(card_data_v2, extra=None))

    def test_non_finite_nested_values(self):
        h = compute_card_hash({
            'name': 'x',
            'data': {'ext': {'a': [1.0, float('nan'), float('-inf')]}},
        })
        assert isinstance(h, str) and len(h) == 64


class TestCategoryLabel:
    def test_all_categories_have_labels(self):
        for cat in SyncCategory:
            label = category_label(cat)
            assert isinstance(label, str)
            assert len(label) > 0

    def test_specific_label(self):
        assert category_label(SyncCategory.IN_SYNC) == 'In sync'
        assert category_label(SyncCategory.BOTH_CHANGED) == 'Conflict (both changed)'


class TestListStCharacters:
    def test_empty_directory(self, tmp_path: Path):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        assert list_st_characters(st_dir) == []

    def test_nonexistent_directory(self, tmp_path: Path):
        assert list_st_characters(tmp_path / 'nope') == []

    def test_reads_png_with_card(self, tmp_path: Path, card_data_v2: dict):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
        png_path = st_dir / 'Test Hero.png'
        img.save(png_path, 'PNG')
        write_chara_card_dual(png_path, png_path, card_data_v2)

        entries = list_st_characters(st_dir)
        assert len(entries) == 1
        assert entries[0].filename == 'Test Hero.png'
        assert entries[0].name == 'Test Hero'
        assert entries[0].creator == 'TestSuite'
        assert entries[0].card_hash != ''

    def test_skips_png_without_card(self, tmp_path: Path):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
        img.save(st_dir / 'empty.png', 'PNG')

        entries = list_st_characters(st_dir)
        assert entries == []

    def test_skips_non_png_files(self, tmp_path: Path, card_data_v2: dict):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        json_path = st_dir / 'card.json'
        json_path.write_text(json.dumps(card_data_v2), encoding='utf-8')

        entries = list_st_characters(st_dir)
        assert entries == []

    def test_multiple_cards_sorted(self, tmp_path: Path, card_data_v2: dict):
        st_dir = tmp_path / 'characters'
        st_dir.mkdir()
        for name in ['Zelda', 'Aria', 'Milo']:
            d = dict(card_data_v2, name=name, data=dict(card_data_v2['data'], name=name))
            img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
            p = st_dir / f'{name}.png'
            img.save(p, 'PNG')
            write_chara_card_dual(p, p, d)

        entries = list_st_characters(st_dir)
        assert [e.name for e in entries] == ['Aria', 'Milo', 'Zelda']


class TestBuildExplorerEntries:
    def test_reads_card_from_disk(self, tmp_path: Path, card_data_v2: dict):
        img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
        png_path = tmp_path / 'card.png'
        img.save(png_path, 'PNG')
        write_chara_card_dual(png_path, png_path, card_data_v2)

        rows = [{'id': 1, 'name': 'Test Hero', 'creator': 'TestSuite',
                 'source_path': str(png_path)}]
        entries = build_explorer_entries(rows)
        assert len(entries) == 1
        assert entries[0].char_id == 1
        assert entries[0].name == 'Test Hero'
        assert entries[0].current_hash != ''

    def test_skips_missing_source(self, tmp_path: Path):
        rows = [{'id': 1, 'name': 'X', 'source_path': str(tmp_path / 'gone.png')}]
        assert build_explorer_entries(rows) == []

    def test_skips_no_card_data(self, tmp_path: Path):
        img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
        png_path = tmp_path / 'empty.png'
        img.save(png_path, 'PNG')
        rows = [{'id': 1, 'name': 'X', 'source_path': str(png_path)}]
        assert build_explorer_entries(rows) == []

    def test_preserves_link_fields(self, tmp_path: Path, card_data_v2: dict):
        img = Image.new('RGBA', (4, 4), (50, 50, 50, 255))
        png_path = tmp_path / 'card.png'
        img.save(png_path, 'PNG')
        write_chara_card_dual(png_path, png_path, card_data_v2)

        rows = [{'id': 1, 'name': 'X', 'source_path': str(png_path),
                 'st_avatar_url': 'X.png', 'st_sync_hash': 'abc'}]
        entries = build_explorer_entries(rows)
        assert entries[0].st_avatar_url == 'X.png'
        assert entries[0].st_sync_hash == 'abc'


class TestCompareLibraries:
    def _ex(self, char_id, name, creator='Creator', st_url=None, sync_hash=None, current_hash='h'):
        return ExplorerSyncEntry(
            char_id=char_id, name=name, creator=creator,
            source_path=f'/tmp/{char_id}.png',
            st_avatar_url=st_url, st_sync_hash=sync_hash, current_hash=current_hash,
        )

    def _st(self, filename, name, creator='Creator', card_hash='h'):
        return StCardEntry(
            filename=filename, path=Path(f'/st/{filename}'),
            name=name, creator=creator, card_hash=card_hash, mtime=0.0,
        )

    def test_only_explorer(self):
        ex = [self._ex(1, 'A')]
        pairs = compare_libraries(ex, [])
        assert len(pairs) == 1
        assert pairs[0].category == SyncCategory.ONLY_EXPLORER
        assert pairs[0].explorer is not None
        assert pairs[0].st is None

    def test_only_st(self):
        st = [self._st('A.png', 'A')]
        pairs = compare_libraries([], st)
        assert len(pairs) == 1
        assert pairs[0].category == SyncCategory.ONLY_ST
        assert pairs[0].explorer is None
        assert pairs[0].st is not None

    def test_linked_in_sync(self):
        h = 'abc'
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=h, current_hash=h)]
        st = [self._st('A.png', 'A', card_hash=h)]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.IN_SYNC

    def test_linked_st_changed(self):
        baseline = 'base'
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=baseline, current_hash=baseline)]
        st = [self._st('A.png', 'A', card_hash='changed')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.ST_CHANGED

    def test_linked_explorer_changed(self):
        baseline = 'base'
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=baseline, current_hash='changed')]
        st = [self._st('A.png', 'A', card_hash=baseline)]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.EXPLORER_CHANGED

    def test_linked_both_changed(self):
        baseline = 'base'
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=baseline, current_hash='ex_new')]
        st = [self._st('A.png', 'A', card_hash='st_new')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.BOTH_CHANGED

    def test_linked_no_baseline_hashes_match(self):
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=None, current_hash='h')]
        st = [self._st('A.png', 'A', card_hash='h')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.IN_SYNC

    def test_linked_no_baseline_hashes_differ(self):
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=None, current_hash='h1')]
        st = [self._st('A.png', 'A', card_hash='h2')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.BOTH_CHANGED

    def test_linked_st_file_missing(self):
        ex = [self._ex(1, 'A', st_url='Missing.png', sync_hash='h', current_hash='h')]
        pairs = compare_libraries(ex, [])
        assert len(pairs) == 1
        assert pairs[0].category == SyncCategory.ONLY_EXPLORER
        assert pairs[0].explorer.st_avatar_url == 'Missing.png'

    def test_unlinked_match_same_content(self):
        ex = [self._ex(1, 'A', current_hash='h')]
        st = [self._st('A.png', 'A', card_hash='h')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.IN_SYNC

    def test_unlinked_match_different_content(self):
        ex = [self._ex(1, 'A', current_hash='h1')]
        st = [self._st('A.png', 'A', card_hash='h2')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.UNLINKED_MATCH

    def test_unlinked_match_case_insensitive(self):
        ex = [self._ex(1, 'Test Hero', creator='Bob', current_hash='h')]
        st = [self._st('test hero.png', 'TEST HERO', creator='bob', card_hash='h')]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.IN_SYNC

    def test_mixed_scenario(self):
        baseline = 'base'
        ex = [
            self._ex(1, 'Linked', st_url='Linked.png', sync_hash=baseline, current_hash=baseline),
            self._ex(2, 'OnlyExplorer', current_hash='h'),
            self._ex(3, 'UnlinkedMatch', current_hash='h1'),
        ]
        st = [
            self._st('Linked.png', 'Linked', card_hash=baseline),
            self._st('UnlinkedMatch.png', 'UnlinkedMatch', card_hash='h2'),
            self._st('OnlyST.png', 'OnlyST', card_hash='h'),
        ]
        pairs = compare_libraries(ex, st)
        cats = {p.category for p in pairs}
        assert SyncCategory.IN_SYNC in cats
        assert SyncCategory.ONLY_EXPLORER in cats
        assert SyncCategory.UNLINKED_MATCH in cats
        assert SyncCategory.ONLY_ST in cats
        assert len(pairs) == 4

    def test_empty_libraries(self):
        pairs = compare_libraries([], [])
        assert pairs == []

    def test_link_takes_priority_over_name_match(self):
        h = 'linked_hash'
        ex = [self._ex(1, 'A', st_url='Different.png', sync_hash=h, current_hash=h)]
        st = [self._st('A.png', 'A', card_hash='h'), self._st('Different.png', 'A', card_hash=h)]
        pairs = compare_libraries(ex, st)
        linked_pair = [p for p in pairs if p.explorer is not None and p.explorer.char_id == 1][0]
        assert linked_pair.category == SyncCategory.IN_SYNC
        assert linked_pair.st.filename == 'Different.png'
        unmatched_st = [p for p in pairs if p.st is not None and p.st.filename == 'A.png']
        assert len(unmatched_st) == 1
        assert unmatched_st[0].category == SyncCategory.ONLY_ST

    def test_linked_case_insensitive_filename(self):
        h = 'abc'
        ex = [self._ex(1, 'Noah', st_url='Noah.png', sync_hash=h, current_hash=h)]
        st = [self._st('noah.png', 'Noah', card_hash=h)]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.IN_SYNC
        assert pairs[0].st is not None

    def test_linked_case_insensitive_filename_reversed(self):
        h = 'abc'
        ex = [self._ex(1, 'noah', st_url='noah.png', sync_hash=h, current_hash=h)]
        st = [self._st('Noah.png', 'noah', card_hash=h)]
        pairs = compare_libraries(ex, st)
        assert pairs[0].category == SyncCategory.IN_SYNC
        assert pairs[0].st is not None

    def test_two_cards_same_name_different_case_both_linked(self):
        h = 'abc'
        ex = [
            self._ex(1, 'Noah', st_url='Noah.png', sync_hash=h, current_hash=h),
            self._ex(2, 'noah', st_url='noah.png', sync_hash=h, current_hash=h),
        ]
        st = [self._st('Noah.png', 'Noah', card_hash=h)]
        pairs = compare_libraries(ex, st)
        matched = [p for p in pairs if p.category == SyncCategory.IN_SYNC]
        only_ex = [p for p in pairs if p.category == SyncCategory.ONLY_EXPLORER]
        assert len(matched) == 2
        assert len(only_ex) == 0

    def test_two_cards_same_name_different_case_unlinked(self):
        ex = [
            self._ex(1, 'Noah', current_hash='h1'),
            self._ex(2, 'noah', current_hash='h2'),
        ]
        st = [
            self._st('Noah.png', 'Noah', card_hash='h1'),
            self._st('noah.png', 'noah', card_hash='h2'),
        ]
        pairs = compare_libraries(ex, st)
        matched = [p for p in pairs if p.category in (SyncCategory.IN_SYNC, SyncCategory.UNLINKED_MATCH)]
        only_ex = [p for p in pairs if p.category == SyncCategory.ONLY_EXPLORER]
        # Name+creator matching is case-insensitive on every OS, and _fs_key
        # case-folds filenames unconditionally (see its docstring), so the
        # two ST filenames 'Noah.png'/'noah.png' collide even on a
        # case-sensitive filesystem: only one explorer card can match, and
        # the other stays ONLY_EXPLORER.
        assert len(matched) == 1
        assert len(only_ex) == 1


class TestSummarizePairs:
    def test_empty(self):
        assert summarize_pairs([]) == {}

    def test_counts_by_category(self):
        pairs = [
            SyncPair(category=SyncCategory.ONLY_EXPLORER),
            SyncPair(category=SyncCategory.ONLY_EXPLORER),
            SyncPair(category=SyncCategory.IN_SYNC),
            SyncPair(category=SyncCategory.ONLY_ST),
        ]
        counts = summarize_pairs(pairs)
        assert counts == {'only_explorer': 2, 'in_sync': 1, 'only_st': 1}


class TestDeletedCardTombstones:
    """Deletion tombstones: cards deleted in Explorer must be deleted in ST
    and never re-imported."""

    def _ex(self, char_id, name, creator='Creator', st_url=None, sync_hash=None, current_hash='h'):
        return ExplorerSyncEntry(
            char_id=char_id, name=name, creator=creator,
            source_path=f'/tmp/{char_id}.png',
            st_avatar_url=st_url, st_sync_hash=sync_hash, current_hash=current_hash,
        )

    def _st(self, filename, name, creator='Creator', card_hash='h'):
        return StCardEntry(
            filename=filename, path=Path(f'/st/{filename}'),
            name=name, creator=creator, card_hash=card_hash, mtime=0.0,
        )

    def _tomb(self, filename, sync_hash='h'):
        return DeletedCardEntry(
            st_avatar_url=filename, name='A', creator='Creator',
            st_sync_hash=sync_hash, deleted_at='2026-01-01 00:00:00',
        )

    # --- classification ---

    def test_tombstoned_file_classified_deleted_in_explorer(self):
        st = [self._st('A.png', 'A')]
        pairs = compare_libraries([], st, [self._tomb('A.png')])
        assert len(pairs) == 1
        assert pairs[0].category == SyncCategory.DELETED_IN_EXPLORER
        assert pairs[0].explorer is None
        assert pairs[0].st is not None
        assert pairs[0].tombstone is not None
        assert pairs[0].tombstone.st_avatar_url == 'A.png'

    def test_tombstone_match_case_insensitive(self):
        st = [self._st('noah.png', 'Noah')]
        pairs = compare_libraries([], st, [self._tomb('Noah.png')])
        assert pairs[0].category == SyncCategory.DELETED_IN_EXPLORER

    def test_tombstone_accepts_db_rows(self):
        st = [self._st('A.png', 'A')]
        rows = [{'st_avatar_url': 'A.png', 'name': 'A', 'creator': 'Creator',
                 'st_sync_hash': 'h', 'deleted_at': '2026-01-01 00:00:00'}]
        pairs = compare_libraries([], st, rows)
        assert pairs[0].category == SyncCategory.DELETED_IN_EXPLORER
        assert pairs[0].tombstone.name == 'A'

    def test_untombstoned_file_still_only_st(self):
        st = [self._st('A.png', 'A'), self._st('B.png', 'B')]
        pairs = compare_libraries([], st, [self._tomb('A.png')])
        by_file = {p.st.filename: p.category for p in pairs}
        assert by_file['A.png'] == SyncCategory.DELETED_IN_EXPLORER
        assert by_file['B.png'] == SyncCategory.ONLY_ST

    def test_no_tombstones_keeps_only_st(self):
        st = [self._st('A.png', 'A')]
        pairs = compare_libraries([], st, [])
        assert pairs[0].category == SyncCategory.ONLY_ST

    def test_linked_card_overrides_tombstone(self):
        """A live card re-linked to a tombstoned filename wins."""
        h = 'abc'
        ex = [self._ex(1, 'A', st_url='A.png', sync_hash=h, current_hash=h)]
        st = [self._st('A.png', 'A', card_hash=h)]
        pairs = compare_libraries(ex, st, [self._tomb('A.png')])
        assert pairs[0].category == SyncCategory.IN_SYNC
        assert pairs[0].tombstone is None

    def test_unlinked_name_match_overrides_tombstone(self):
        """A new unlinked card matching the tombstoned file consumes it."""
        ex = [self._ex(1, 'A', current_hash='h')]
        st = [self._st('A.png', 'A', card_hash='h')]
        pairs = compare_libraries(ex, st, [self._tomb('A.png')])
        assert pairs[0].category == SyncCategory.IN_SYNC
        assert pairs[0].tombstone is None

    # --- plans ---

    def test_sync_plan_deletes_unchanged_tombstoned(self):
        pair = SyncPair(
            category=SyncCategory.DELETED_IN_EXPLORER,
            st=self._st('A.png', 'A', card_hash='h'),
            tombstone=self._tomb('A.png', sync_hash='h'),
        )
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.DELETE_ST

    def test_sync_plan_skips_tombstoned_without_baseline(self):
        """No baseline means the ST copy's safety can't be verified.

        Regression: this used to return DELETE_ST, so deleting a card that was
        linked but never successfully synced destroyed whatever the user had
        in SillyTavern with no way to detect it.
        """
        pair = SyncPair(
            category=SyncCategory.DELETED_IN_EXPLORER,
            st=self._st('A.png', 'A', card_hash='h'),
            tombstone=self._tomb('A.png', sync_hash=None),
        )
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_sync_plan_skips_changed_tombstoned(self):
        """The ST copy was edited after the deletion — user must decide."""
        pair = SyncPair(
            category=SyncCategory.DELETED_IN_EXPLORER,
            st=self._st('A.png', 'A', card_hash='changed'),
            tombstone=self._tomb('A.png', sync_hash='h'),
        )
        plan = build_sync_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_pull_all_skips_deleted_in_explorer(self):
        """Pull All must never copy a deliberately deleted card back."""
        pair = SyncPair(
            category=SyncCategory.DELETED_IN_EXPLORER,
            st=self._st('A.png', 'A'),
            tombstone=self._tomb('A.png'),
        )
        plan = build_pull_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_push_all_skips_deleted_in_explorer(self):
        pair = SyncPair(
            category=SyncCategory.DELETED_IN_EXPLORER,
            st=self._st('A.png', 'A'),
            tombstone=self._tomb('A.png'),
        )
        plan = build_push_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP


class TestDetectStInstalls:
    def test_returns_list(self):
        result = detect_st_installs()
        assert isinstance(result, list)

    def test_does_not_crash(self):
        detect_st_installs()


class TestBuildPushAllPlan:
    def _ex(self, char_id, name, creator='Creator', st_url=None, sync_hash=None, current_hash='h'):
        return ExplorerSyncEntry(
            char_id=char_id, name=name, creator=creator,
            source_path=f'/tmp/{char_id}.png',
            st_avatar_url=st_url, st_sync_hash=sync_hash, current_hash=current_hash,
        )

    def _st(self, filename, name, creator='Creator', card_hash='h'):
        return StCardEntry(
            filename=filename, path=Path(f'/st/{filename}'),
            name=name, creator=creator, card_hash=card_hash, mtime=0.0,
        )

    def test_empty(self):
        assert build_push_all_plan([]) == []

    def test_only_explorer_pushed(self):
        pair = SyncPair(category=SyncCategory.ONLY_EXPLORER, explorer=self._ex(1, 'A'))
        plan = build_push_all_plan([pair])
        assert len(plan) == 1
        assert plan[0].action == SyncAction.PUSH

    def test_explorer_changed_pushed(self):
        pair = SyncPair(category=SyncCategory.EXPLORER_CHANGED, explorer=self._ex(1, 'A'))
        plan = build_push_all_plan([pair])
        assert plan[0].action == SyncAction.PUSH

    def test_only_st_skipped(self):
        """Push All never deletes ST-only cards (they may just be unimported)."""
        pair = SyncPair(category=SyncCategory.ONLY_ST, st=self._st('A.png', 'A'))
        plan = build_push_all_plan([pair])
        assert len(plan) == 1
        assert plan[0].action == SyncAction.SKIP

    def test_st_changed_skipped(self):
        pair = SyncPair(category=SyncCategory.ST_CHANGED,
                        explorer=self._ex(1, 'A', st_url='A.png'),
                        st=self._st('A.png', 'A'))
        plan = build_push_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_in_sync_skipped(self):
        pair = SyncPair(category=SyncCategory.IN_SYNC,
                        explorer=self._ex(1, 'A', st_url='A.png'),
                        st=self._st('A.png', 'A'))
        plan = build_push_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_both_changed_skipped(self):
        pair = SyncPair(category=SyncCategory.BOTH_CHANGED,
                        explorer=self._ex(1, 'A', st_url='A.png'),
                        st=self._st('A.png', 'A'))
        plan = build_push_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP


class TestBuildPullAllPlan:
    def _ex(self, char_id, name, creator='Creator', st_url=None, sync_hash=None, current_hash='h'):
        return ExplorerSyncEntry(
            char_id=char_id, name=name, creator=creator,
            source_path=f'/tmp/{char_id}.png',
            st_avatar_url=st_url, st_sync_hash=sync_hash, current_hash=current_hash,
        )

    def _st(self, filename, name, creator='Creator', card_hash='h'):
        return StCardEntry(
            filename=filename, path=Path(f'/st/{filename}'),
            name=name, creator=creator, card_hash=card_hash, mtime=0.0,
        )

    def test_empty(self):
        assert build_pull_all_plan([]) == []

    def test_only_st_pulled(self):
        pair = SyncPair(category=SyncCategory.ONLY_ST, st=self._st('A.png', 'A'))
        plan = build_pull_all_plan([pair])
        assert len(plan) == 1
        assert plan[0].action == SyncAction.PULL

    def test_st_changed_pulled(self):
        pair = SyncPair(category=SyncCategory.ST_CHANGED,
                        explorer=self._ex(1, 'A', st_url='A.png'),
                        st=self._st('A.png', 'A'))
        plan = build_pull_all_plan([pair])
        assert plan[0].action == SyncAction.PULL

    def test_only_explorer_skipped(self):
        """Pull All never deletes or touches Explorer-only cards."""
        pair = SyncPair(category=SyncCategory.ONLY_EXPLORER, explorer=self._ex(1, 'A'))
        plan = build_pull_all_plan([pair])
        assert len(plan) == 1
        assert plan[0].action == SyncAction.SKIP

    def test_explorer_changed_skipped(self):
        """Pull All must not overwrite local edits (data loss)."""
        pair = SyncPair(category=SyncCategory.EXPLORER_CHANGED,
                        explorer=self._ex(1, 'A', st_url='A.png'),
                        st=self._st('A.png', 'A'))
        plan = build_pull_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_in_sync_skipped(self):
        pair = SyncPair(category=SyncCategory.IN_SYNC,
                        explorer=self._ex(1, 'A', st_url='A.png'),
                        st=self._st('A.png', 'A'))
        plan = build_pull_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP
