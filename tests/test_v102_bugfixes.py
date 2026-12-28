"""Regression tests for the v1.02 bug-fix batch.

Each test pins one of the fixes listed under v1.02 "Fixes:" in
``.text/Changes.txt`` so the original bug cannot quietly come back.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from src.card_models import BookEntry, CharacterCard, CharacterBook
from src.chat_builder import (
    _entry_matches,
    _entry_position,
    collect_lorebook_entries,
    match_book_entries,
)
from src.database import LibraryDatabase, _sql_fuzzy_tags
from src.sillytavern_sync import (
    ExplorerSyncEntry,
    StCardEntry,
    SyncCategory,
    build_explorer_entries,
    compare_libraries,
)


def _make_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(path, 'PNG')
    return path


# --------------------------------------------------------------------------
# Sync scan: light rows must carry the link columns
# --------------------------------------------------------------------------

def _card_png(path: Path, name: str = 'Hero') -> Path:
    """Write a PNG with embedded card data and return its path."""
    from src.card_parser import write_chara_card_dual
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(path, 'PNG')
    write_chara_card_dual(path, path, {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'data': {'name': name, 'description': 'A hero.', 'creator': 'Me'},
    })
    return path


class TestSyncScanLightRows:
    def _db_with_linked_card(self, tmp_path: Path) -> tuple[LibraryDatabase, int, str]:
        from src.card_parser import read_card_data
        from src.sillytavern_sync import compute_card_hash
        db = LibraryDatabase()
        source = _card_png(tmp_path / 'import' / 'Hero.png')
        card_id = db.add_card(CharacterCard(
            name='Hero', creator='Me', source_path=str(source),
        ))
        row = db.get_by_id(card_id)
        baseline = compute_card_hash(read_card_data(row['source_path']))
        db.link_to_st(card_id, 'Hero.png')
        db.mark_st_synced(card_id, baseline)
        return db, card_id, baseline

    def test_light_rows_carry_link_columns(self, tmp_path: Path):
        db, _card_id, baseline = self._db_with_linked_card(tmp_path)
        rows = db.get_all(light=True)
        assert rows, 'expected at least one card'
        row = rows[0]
        assert row.get('st_avatar_url') == 'Hero.png'
        assert row.get('st_sync_hash') == baseline

    def test_light_rows_classify_as_linked(self, tmp_path: Path):
        db, _card_id, _baseline = self._db_with_linked_card(tmp_path)
        entries = build_explorer_entries(db.get_all(light=True))
        assert entries and entries[0].st_avatar_url == 'Hero.png'
        st = StCardEntry(
            filename='Hero.png', path=tmp_path / 'Hero.png',
            name='Hero', creator='Me', card_hash='changed-hash', mtime=0.0,
        )
        pairs = compare_libraries(entries, [st])
        # Before the fix the link columns were missing from light rows, the
        # pair fell back to name+creator matching and a changed ST card was
        # classified as a harmless unlinked match.
        assert pairs[0].category == SyncCategory.ST_CHANGED


# --------------------------------------------------------------------------
# Batch edit must not wipe DB-only card state
# --------------------------------------------------------------------------

class TestUpdateCardFieldsPreservesState:
    def _db_with_card(self, tmp_path: Path, **card_kwargs) -> tuple[LibraryDatabase, int]:
        db = LibraryDatabase()
        source = _make_png(tmp_path / 'library' / 'Hero.png')
        card = CharacterCard(name='Hero', source_path=str(source), **card_kwargs)
        card_id = db.add_card(card)
        return db, card_id

    def test_batch_edit_keeps_favorite(self, tmp_path: Path):
        db, card_id = self._db_with_card(tmp_path, creator='Old')
        db.toggle_favorite(card_id)
        assert db.update_card_fields(card_id, {'creator': 'New'})
        assert db.get_by_id(card_id)['is_favorite'] == 1
        assert db.get_by_id(card_id)['creator'] == 'New'

    def test_batch_edit_recomputes_token_count(self, tmp_path: Path):
        # The bug wrote the dataclass default 0 into the row; the fix
        # re-counts the edited card, which for this card is > 0.
        db, card_id = self._db_with_card(tmp_path, creator='Old', description='Long text.')
        assert db.update_card_fields(card_id, {'creator': 'New'})
        assert db.get_by_id(card_id)['token_count'] > 0

    def test_batch_edit_keeps_spec_version(self, tmp_path: Path):
        db, card_id = self._db_with_card(
            tmp_path, creator='Old', spec_version='3.0', spec='chara_card_v3',
        )
        assert db.get_by_id(card_id)['spec_version'] == '3.0'
        assert db.update_card_fields(card_id, {'creator': 'New'})
        assert db.get_by_id(card_id)['spec_version'] == '3.0'

    def test_batch_edit_accepts_a_tag_list(self, tmp_path: Path):
        db, card_id = self._db_with_card(tmp_path, creator='Old')
        assert db.update_card_fields(card_id, {'tags': ['a', 'b']})
        row = db.get_by_id(card_id)
        assert json.loads(row['tags']) == ['a', 'b']


# --------------------------------------------------------------------------
# Lorebook trigger semantics
# --------------------------------------------------------------------------

def _entry(**kwargs) -> BookEntry:
    kwargs.setdefault('name', 'e')
    kwargs.setdefault('content', 'lore')
    return BookEntry(**kwargs)


class TestEntryMatchingSemantics:
    def test_constant_entry_activates_without_keys(self):
        entry = _entry(keys=[], extensions={'constant': True})
        assert _entry_matches(entry, 'anything at all')

    def test_constant_entry_survives_the_full_scan(self):
        book = CharacterBook(entries=[_entry(keys=[], extensions={'constant': True})])
        matches = match_book_entries(book, 'unrelated text')
        assert [idx for idx, _ in matches] == [0]

    def test_secondary_and_any_logic(self):
        entry = _entry(
            keys=['castle'],
            extensions={'keysecondary': ['guarded', 'moat'],
                        'selective_logic': 0},
        )
        assert _entry_matches(entry, 'the castle is guarded')
        assert not _entry_matches(entry, 'the castle is empty')

    def test_secondary_not_any_logic(self):
        entry = _entry(
            keys=['castle'],
            extensions={'keysecondary': ['ruined'], 'selective_logic': 2},
        )
        assert _entry_matches(entry, 'the castle stands tall')
        assert not _entry_matches(entry, 'the castle is ruined')

    def test_secondary_not_all_logic(self):
        entry = _entry(
            keys=['castle'],
            extensions={'keysecondary': ['ruined', 'empty'], 'selective_logic': 1},
        )
        assert _entry_matches(entry, 'the castle is ruined but lively')
        assert not _entry_matches(entry, 'the castle is ruined and empty')

    def test_secondary_and_all_logic(self):
        entry = _entry(
            keys=['castle'],
            extensions={'keysecondary': ['ruined', 'empty'], 'selective_logic': 3},
        )
        assert _entry_matches(entry, 'the castle is ruined and empty')
        assert not _entry_matches(entry, 'the castle is only ruined')

    def test_v2_top_level_secondary_keys_are_used(self):
        entry = BookEntry.from_dict({
            'keys': ['castle'], 'content': 'lore',
            'secondary_keys': ['moat'], 'selective': True,
        })
        assert _entry_matches(entry, 'the castle has a moat')
        assert not _entry_matches(entry, 'the castle has none')

    def test_macro_keys_are_substituted(self):
        entry = _entry(keys=['{{user}}'])
        assert _entry_matches(entry, 'Alice walks in', user_name='Alice')
        assert not _entry_matches(entry, 'Bob walks in', user_name='Alice')

    def test_regex_keys(self):
        entry = _entry(keys=['/dragon (lord|king)/i'])
        assert _entry_matches(entry, 'The DRAGON LORD appears')
        assert not _entry_matches(entry, 'The dragon appears')

    def test_broken_regex_key_does_not_crash(self):
        entry = _entry(keys=['/[unclosed/'])
        assert not _entry_matches(entry, 'anything')


class TestEntryPosition:
    def test_numeric_extension_position_wins(self):
        entry = _entry(position='after_char', extensions={'position': 4})
        assert _entry_position(entry) == 'at_depth'

    def test_numeric_top_level_position(self):
        entry = _entry(position='4')
        assert _entry_position(entry) == 'at_depth'

    def test_an_positions_map(self):
        assert _entry_position(_entry(extensions={'position': 2})) == 'before_em'
        assert _entry_position(_entry(extensions={'position': 3})) == 'after_em'

    def test_string_positions_unchanged(self):
        assert _entry_position(_entry(position='before_char')) == 'before_char'
        assert _entry_position(_entry(position='at_depth')) == 'at_depth'
        assert _entry_position(_entry(position='nonsense')) == 'before_char'


class TestEntryDepth:
    def test_extension_depth_is_used(self):
        from src.chat_builder import _entry_depth
        entry = _entry(depth=4, extensions={'depth': 2})
        assert _entry_depth(entry) == 2

    def test_falls_back_to_modeled_depth(self):
        from src.chat_builder import _entry_depth
        entry = _entry(depth=6)
        assert _entry_depth(entry) == 6


# --------------------------------------------------------------------------
# BookEntry round-trip fidelity
# --------------------------------------------------------------------------

class TestBookEntryRoundTrip:
    def test_unmodeled_fields_survive(self):
        raw = {
            'keys': ['k'], 'content': 'c', 'name': 'n',
            'secondary_keys': ['sk'], 'selective': True, 'constant': True,
            'priority': 10, 'id': 7, 'comment': 'a comment',
        }
        data = BookEntry.from_dict(raw).to_dict()
        for key in ('secondary_keys', 'selective', 'constant', 'priority',
                    'id', 'comment'):
            assert data[key] == raw[key], key


# --------------------------------------------------------------------------
# ST lorebook import/export keeps the constant flag
# --------------------------------------------------------------------------

class TestStLorebookConstantRoundTrip:
    def test_import_keeps_constant(self):
        from src.lorebook_store import _st_entry_to_book_entry
        entry = _st_entry_to_book_entry({
            'uid': 0, 'key': ['k'], 'content': 'c', 'constant': True,
            'disable': False, 'order': 0, 'position': 0, 'depth': 4,
        })
        assert entry.extensions.get('constant') is True

    def test_round_trip_through_st_export(self):
        from src.lorebook_store import (
            _st_entry_to_book_entry,
            looks_like_st_world_info,
            parse_book_json,
            book_to_st_world_info,
        )
        book = parse_book_json({
            'entries': {
                '0': {'uid': 0, 'key': ['k'], 'content': 'c',
                      'constant': True, 'disable': False},
            },
        })
        exported = book_to_st_world_info(book)
        raw = json.loads(json.dumps(exported))
        assert raw['entries']['0']['constant'] is True
        assert looks_like_st_world_info(raw)
        again = parse_book_json(raw)
        assert again.entries[0].extensions.get('constant') is True


# --------------------------------------------------------------------------
# Misc pure-function fixes
# --------------------------------------------------------------------------

class TestFuzzyTagsGuard:
    def test_non_string_tags_do_not_raise(self):
        assert _sql_fuzzy_tags(json.dumps([1, 'dragon', ['x']]), 'drag') == 1
        assert _sql_fuzzy_tags(json.dumps([1, 2, 3]), 'drag') == 0


class TestCleanTagAnchor:
    def test_leading_marker_is_stripped(self):
        from src.ai_output import clean_tag
        assert clean_tag('1. fantasy') == 'fantasy'
        assert clean_tag('- fantasy') == 'fantasy'

    def test_marker_like_text_inside_the_tag_is_kept(self):
        from src.ai_output import clean_tag
        assert clean_tag('star* wars') == 'star* wars'
        assert clean_tag('team 7. blue') == 'team 7. blue'


class TestEmbeddingIndexReorder:
    def test_reordered_batch_is_reassembled(self):
        from src.semantic_search import _extract_embeddings
        data = {'data': [
            {'embedding': [0.1], 'index': 1},
            {'embedding': [0.2], 'index': 0},
        ]}
        assert _extract_embeddings(data) == [[0.2], [0.1]]

    def test_missing_index_keeps_position(self):
        from src.semantic_search import _extract_embeddings
        data = {'data': [{'embedding': [0.3]}, {'embedding': [0.4]}]}
        assert _extract_embeddings(data) == [[0.3], [0.4]]


class TestClampDefaults:
    def test_nan_falls_back_to_default(self):
        from src.settings_manager import _clamp
        assert _clamp(float('nan'), 0.0, 2.0, 1.0) == 1.0

    def test_garbage_falls_back_to_default(self):
        from src.settings_manager import _clamp
        assert _clamp('junk', 0, 10, 5) == 5

    def test_int_type_is_preserved(self):
        from src.settings_manager import _clamp
        value = _clamp(7, 1, 100, 50)
        assert value == 7 and isinstance(value, int)


class TestSessionFlagCoercion:
    def test_string_false_is_not_true(self):
        from src.chat_sessions import session_flags
        flags = session_flags({
            'flags_version': 1,
            'auto_summarize': 'false',
            'auto_update_attributes': 'false',
        })
        assert flags == (False, False)

    def test_string_true_still_true(self):
        from src.chat_sessions import session_flags
        flags = session_flags({
            'flags_version': 1,
            'auto_summarize': 'true',
            'auto_update_attributes': 0,
        })
        assert flags == (True, False)


# --------------------------------------------------------------------------
# Vault: a cancelled seal pass must keep the migration flag
# --------------------------------------------------------------------------

class TestSealAllFilesCancelled:
    def test_cancelled_pass_keeps_migration_pending(self, tmp_path: Path):
        from src import vault

        vault.get_vault().enable('a-long-password-123', with_recovery=False)
        assert vault.migration_pending()
        target = vault.get_vault().root / 'sessions'
        target.mkdir(parents=True, exist_ok=True)
        plain = target / 'session.json'
        plain.write_text('{}', encoding='utf-8')

        changed, failed = vault.seal_all_files(cancelled=lambda: True)
        assert changed == 0 and failed == 0
        # The flag exists precisely to surface a half-plaintext library: a
        # cancelled pass is that state, "failed == 0" must not clear it.
        assert vault.migration_pending()

        changed, failed = vault.seal_all_files()
        assert failed == 0
        assert not vault.migration_pending()
