"""Regression tests for the second review-fix batch.

Pins each bug found in the follow-up code-review pass:
- missing ``split_for_context`` import (Test-tab send crash),
- ``extra_data`` loss on Edit-tab saves (V3 compatibility),
- non-ASCII tags unmatchable by the tag filter (storage + migration),
- Tag Manager silently stripping form tags,
- restart command dropping the script path in dev mode,
- avatar/chat clobbering in ``to_spec_dict``.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from src.card_models import CharacterCard
from src.card_parser import read_chara_card, write_chara_card_dual
from src.database import LibraryDatabase
from src.ui.edit_tab import assemble_edited_card, reconcile_form_tags
from src.ui.main_window import build_restart_command
from src.ui.widgets.character_book_editor import (
    compose_entry_extensions,
    merge_edited_entry,
    parse_secondary_keys,
)
from src.ui.widgets.extensions_editor import filter_extensions
from tests.conftest import make_test_png


# ---------------------------------------------------------------------------
# Test tab: rolling-summary wiring
# ---------------------------------------------------------------------------

class TestSummarizeEvictedWiring:

    @staticmethod
    def _make_tab(context_size: int = 8192, max_tokens: int = 256):
        """A TestTab instance built without Qt (bypasses __init__)."""
        from src.ui import test_tab as tt
        inst = tt.TestTab.__new__(tt.TestTab)

        class _Preset:
            pass

        preset = _Preset()
        preset.context_size = context_size
        preset.max_tokens = max_tokens

        class _CtxBox:
            """Stand-in for the Ctx spinbox (exposes only ``value()``)."""
            def value(self):
                return context_size

        inst._preset = preset
        inst._context_override = _CtxBox()
        inst._messages = [{'role': 'user', 'content': 'hello'}]
        inst._example_messages = []
        inst._card = None
        inst._summarized_through = 0
        inst._user_name = 'User'
        return inst

    def test_split_for_context_is_imported(self):
        import src.ui.test_tab as tt
        from src.ai_client import split_for_context
        assert tt.split_for_context is split_for_context

    def test_summarize_evicted_noop_does_not_raise(self):
        """Everything fits: the method must return without starting work."""
        inst = self._make_tab()
        started = []
        inst._start_summarize = lambda *a, **k: started.append(a)
        inst._summarize_evicted('system prompt')
        assert started == []

    def test_summarize_evicted_starts_quiet_summary(self):
        """Messages evicted by trimming must trigger background summarization."""
        inst = self._make_tab(context_size=10, max_tokens=0)
        inst._messages = [
            {'role': 'user', 'content': 'x' * 400},
            {'role': 'assistant', 'content': 'y' * 400},
        ]
        captured: dict = {}

        def fake_start(text, source='', end_index=None, prefix='', quiet=False):
            captured.update(text=text, source=source, end_index=end_index,
                            prefix=prefix, quiet=quiet)
            return True

        inst._start_summarize = fake_start
        inst._summarize_evicted('sys')
        assert captured, 'expected eviction summarization to start'
        assert captured['quiet'] is True
        assert captured['source'] == 'auto'
        # end_index records the last covered message; summarized_through
        # moves just past it so the same range isn't summarized twice.
        assert captured['end_index'] == 0
        assert inst._summarized_through == captured['end_index'] + 1


# ---------------------------------------------------------------------------
# Edit tab: extra_data preservation (V3 compatibility)
# ---------------------------------------------------------------------------

V3_RAW = {
    'spec': 'chara_card_v3',
    'spec_version': '3.0',
    'name': 'V3 Hero',
    'data': {
        'name': 'V3 Hero',
        'description': 'desc',
        'nickname': 'Nix',
        'assets': [{'type': 'icon', 'uri': 'icon.png'}],
        'group_only_greetings': ['hi all'],
        'creator_notes_multilingual': {'en': 'hello'},
        'avatar': 'custom.png',
        'chat': 'saved-chat',
        'extensions': {'talkativeness': 0.5, 'fav': False},
    },
}


def _edited(base: CharacterCard, **overrides) -> CharacterCard:
    fields = dict(
        name='Renamed', description='new', personality='', scenario='',
        first_mes='', mes_example='', creator_notes='', system_prompt='',
        post_history_instructions='', alternate_greetings=[], tags=['x'],
        creator='c', character_version='1.0', talkativeness=0.5,
        character_book=None,
    )
    fields.update(overrides)
    return assemble_edited_card(base, **fields)


class TestExtraDataPreservedOnSave:

    def test_assemble_keeps_extra_data(self):
        base = CharacterCard.from_spec_dict(V3_RAW)
        edited = _edited(base)
        assert edited.name == 'Renamed'
        out = edited.to_spec_dict()['data']
        assert out['nickname'] == 'Nix'
        assert out['assets'] == [{'type': 'icon', 'uri': 'icon.png'}]
        assert out['group_only_greetings'] == ['hi all']
        assert out['creator_notes_multilingual'] == {'en': 'hello'}

    def test_assemble_carries_runtime_state(self):
        base = CharacterCard.from_spec_dict({
            'spec': 'chara_card_v2',
            'name': 'Fav',
            'extensions': {'talkativeness': 0.7, 'fav': True},
            'create_date': '2024-01-02',
            'data': {'name': 'Fav', 'extensions': {'talkativeness': 0.7, 'fav': True}},
        })
        edited = _edited(base)
        assert edited.fav is True
        assert edited.create_date == '2024-01-02'

    def test_edit_save_reload_round_trip_on_disk(self, tmp_path):
        """Full edit -> save -> reload cycle keeps every unmodeled V3 field."""
        base = CharacterCard.from_spec_dict(V3_RAW)
        edited = _edited(base, name='Edited Hero', description='edited')
        png = make_test_png(tmp_path / 'v3.png')
        write_chara_card_dual(png, png, edited.to_spec_dict())
        reloaded = CharacterCard.from_spec_dict(read_chara_card(png))
        assert reloaded.name == 'Edited Hero'
        assert reloaded.spec == 'chara_card_v3'
        assert reloaded.extra_data.get('nickname') == 'Nix'
        assert reloaded.extra_data.get('assets') == [{'type': 'icon', 'uri': 'icon.png'}]
        assert reloaded.extra_data.get('group_only_greetings') == ['hi all']
        assert reloaded.extra_data.get('creator_notes_multilingual') == {'en': 'hello'}


class TestAvatarChatRoundTrip:

    def test_values_from_extra_data_are_preserved(self):
        out = CharacterCard.from_spec_dict(V3_RAW).to_spec_dict()['data']
        assert out['avatar'] == 'custom.png'
        assert out['chat'] == 'saved-chat'

    def test_defaults_when_absent(self):
        out = CharacterCard.from_spec_dict({
            'spec': 'chara_card_v2',
            'name': 'Plain',
            'data': {'name': 'Plain'},
        }).to_spec_dict()['data']
        assert out['avatar'] == 'none'
        assert out['chat'] == ''


# ---------------------------------------------------------------------------
# Database: non-ASCII tag storage / filter matching
# ---------------------------------------------------------------------------

class TestNonAsciiTagSearch:

    @pytest.fixture
    def db(self, tmp_path):
        return LibraryDatabase(db_path=tmp_path / 'db.sqlite')

    def test_non_ascii_tags_stored_literally(self, db, tmp_path):
        png = make_test_png(tmp_path / 'a.png')
        db.add_card(CharacterCard(name='Neko', tags=['猫', 'neko'],
                                  source_path=str(png)))
        conn = sqlite3.connect(db.db_path)
        try:
            (stored,) = conn.execute('SELECT tags FROM characters').fetchone()
        finally:
            conn.close()
        assert '\\u' not in stored
        assert '猫' in stored

    def test_non_ascii_tag_filter_matches(self, db, tmp_path):
        png = make_test_png(tmp_path / 'b.png')
        db.add_card(CharacterCard(name='Neko', tags=['日本語タグ'],
                                  source_path=str(png)))
        rows = db.search(tags=['日本語タグ'])
        assert [r['name'] for r in rows] == ['Neko']

    def test_legacy_escaped_rows_migrated_on_open(self, tmp_path):
        db_path = tmp_path / 'legacy.sqlite'
        db = LibraryDatabase(db_path=db_path)
        png = make_test_png(tmp_path / 'c.png')
        char_id = db.add_card(CharacterCard(name='Old', tags=['café'],
                                            source_path=str(png)))
        # Force the row back into the legacy ensure_ascii=True encoding.
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute('UPDATE characters SET tags = ? WHERE id = ?',
                         (json.dumps(['café']), char_id))
            conn.commit()
        finally:
            conn.close()
        # Re-opening runs _migrate_db, which rewrites the encoding...
        db2 = LibraryDatabase(db_path=db_path)
        rows = db2.search(tags=['café'])
        assert [r['name'] for r in rows] == ['Old']

    def test_corrupt_tag_json_left_alone(self, tmp_path):
        db_path = tmp_path / 'corrupt.sqlite'
        db = LibraryDatabase(db_path=db_path)
        png = make_test_png(tmp_path / 'd.png')
        char_id = db.add_card(CharacterCard(name='X', tags=['ok'],
                                            source_path=str(png)))
        legacy_garbage = 'not json \\u30cd'
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute('UPDATE characters SET tags = ? WHERE id = ?',
                         (legacy_garbage, char_id))
            conn.commit()
        finally:
            conn.close()
        LibraryDatabase(db_path=db_path)  # migration must not raise...
        row = LibraryDatabase(db_path=db_path).get_by_id(char_id)
        # ...and must leave unparseable values untouched.
        assert row['tags'] == legacy_garbage


# ---------------------------------------------------------------------------
# Edit tab: Tag Manager reconciliation
# ---------------------------------------------------------------------------

class TestReconcileFormTags:

    def test_mixed_case_existing_tag_is_kept(self):
        assert reconcile_form_tags(['Fantasy'], {'fantasy'}, {'fantasy'}) \
            == ['Fantasy']

    def test_deleted_tag_is_dropped(self):
        result = reconcile_form_tags(['gone', 'keep'], {'gone', 'keep'}, {'keep'})
        assert result == ['keep']

    def test_new_unsaved_tag_is_kept(self):
        assert reconcile_form_tags(['brandnew'], set(), set()) == ['brandnew']

    def test_order_preserved_and_case_insensitive_dedupe(self):
        result = reconcile_form_tags(['b', 'a', 'B'], {'a', 'b'}, {'a', 'b'})
        assert result == ['b', 'a']


# ---------------------------------------------------------------------------
# Lorebook entry editor: extensions preservation
# ---------------------------------------------------------------------------

class TestEntryExtensionsPreservedOnEdit:

    def test_edit_keeps_st_extension_fields(self):
        from src.card_models import BookEntry
        original = BookEntry(
            name='Dragon',
            keys=['dragon'],
            content='A dragon.',
            extensions={
                'uid': 7,
                'probability': 80,
                'selective': True,
                'sticky': 4,
                'keysecondary': ['fire'],
            },
        )
        edited = merge_edited_entry(
            original,
            name='Renamed', keys=['drake'], content='New text.',
            position='after_char', insertion_order=200, depth=3,
            enabled=False, case_sensitive=True, match_whole_words=True,
        )
        assert edited.name == 'Renamed'
        assert edited.extensions == {
            'uid': 7,
            'probability': 80,
            'selective': True,
            'sticky': 4,
            'keysecondary': ['fire'],
        }

    def test_edit_without_extensions_stays_empty(self):
        from src.card_models import BookEntry
        edited = merge_edited_entry(
            BookEntry(name='Plain'),
            name='Plain', keys=[], content='', position='before_char',
            insertion_order=0, depth=4, enabled=True,
            case_sensitive=False, match_whole_words=False,
        )
        assert edited.extensions == {}

    def test_st_book_entry_round_trip_through_editor_fields(self, tmp_path):
        """Import ST world info -> edit an entry -> save keeps extensions."""
        from src import lorebook_store
        st_raw = {
            'entries': {
                '0': {
                    'uid': 0, 'key': ['wolf'], 'keysecondary': ['moon'],
                    'comment': 'Wolf', 'content': 'Howls at the moon.',
                    'order': 100, 'position': 0, 'disable': False,
                    'probability': 66, 'useProbability': True,
                },
            },
        }
        book = lorebook_store.parse_book_json(st_raw)
        entry = book.entries[0]
        edited = merge_edited_entry(
            entry,
            name='Wolf', keys=['wolf'], content='Edited content.',
            position='before_char', insertion_order=100, depth=4,
            enabled=True, case_sensitive=False, match_whole_words=False,
        )
        book.entries[0] = edited
        filename = lorebook_store.save_lorebook('roundtrip.json', book)
        reloaded = lorebook_store.load_lorebook(filename)
        ext = reloaded.entries[0].extensions
        assert ext['probability'] == 66
        assert ext['keysecondary'] == ['moon']
        assert reloaded.entries[0].content == 'Edited content.'


# ---------------------------------------------------------------------------
# Entry editor: Advanced section composition (secondary keys + extensions)
# ---------------------------------------------------------------------------

class TestAdvancedEntryComposition:

    def test_parse_secondary_keys(self):
        assert parse_secondary_keys('a, b ,,c') == ['a', 'b', 'c']
        assert parse_secondary_keys('') == []
        assert parse_secondary_keys(None) == []

    def test_compose_injects_and_replaces_keysecondary(self):
        composed = compose_entry_extensions(
            {'uid': 1, 'keysecondary': ['old']},
            {'uid': 1},
            ['new1', 'new2'],
        )
        assert composed == {'uid': 1, 'keysecondary': ['new1', 'new2']}

    def test_compose_removes_keysecondary_when_empty(self):
        composed = compose_entry_extensions(
            {'uid': 1, 'probability': 50}, {'uid': 1, 'probability': 50}, [],
        )
        assert composed == {'uid': 1, 'probability': 50}

    def test_compose_keeps_original_when_no_edits_or_keys_given(self):
        original = {'uid': 3, 'keysecondary': ['keep']}
        assert compose_entry_extensions(original, None, None) == original

    def test_compose_handles_non_dict_source(self):
        assert compose_entry_extensions(None, None, ['x']) \
            == {'keysecondary': ['x']}
        assert compose_entry_extensions('junk', None, None) == {}

    def test_merge_explicit_empty_dict_clears_extensions(self):
        from src.card_models import BookEntry
        original = BookEntry(name='A', extensions={'uid': 9})
        edited = merge_edited_entry(
            original, name='A', keys=[], content='', position='before_char',
            insertion_order=0, depth=4, enabled=True,
            case_sensitive=False, match_whole_words=False, extensions={},
        )
        assert edited.extensions == {}
        # Default (no argument) still carries the original over.
        carried = merge_edited_entry(
            original, name='A', keys=[], content='', position='before_char',
            insertion_order=0, depth=4, enabled=True,
            case_sensitive=False, match_whole_words=False,
        )
        assert carried.extensions == {'uid': 9}

    def test_dialog_flow_round_trip(self, tmp_path):
        """ST import -> advanced edit (rename + new secondary) -> disk."""
        from src import lorebook_store
        from src.card_models import BookEntry
        book = lorebook_store.parse_book_json({'entries': {'0': {
            'uid': 0, 'key': ['wolf'], 'comment': 'Wolf',
            'content': 'Howls.', 'order': 100, 'position': 0,
            'disable': False, 'probability': 66,
        }}})
        entry = book.entries[0]
        # Simulate the dialog: user typed a secondary key and accepted.
        composed = compose_entry_extensions(
            entry.extensions, dict(entry.extensions),
            parse_secondary_keys('moon, night'),
        )
        edited = merge_edited_entry(
            entry, name='Wolf', keys=['wolf'], content='Edited.',
            position='before_char', insertion_order=100, depth=4,
            enabled=True, case_sensitive=False, match_whole_words=False,
            extensions=composed,
        )
        assert isinstance(edited, BookEntry)
        book.entries[0] = edited
        reloaded = lorebook_store.load_lorebook(
            lorebook_store.save_lorebook('adv.json', book),
        )
        final = reloaded.entries[0]
        assert final.content == 'Edited.'
        assert final.extensions['keysecondary'] == ['moon', 'night']
        assert final.extensions['probability'] == 66
        assert final.extensions['uid'] == 0


class TestExtensionsEditorReservedKeys:

    def test_filter_with_custom_reserved_set(self):
        data = {'talkativeness': 0.5, 'fav': True, 'uid': 4}
        # Card default reserves talkativeness/fav...
        assert filter_extensions(data) == {'uid': 4}
        # ...while lorebooks reserve nothing.
        assert filter_extensions(data, reserved_keys=set()) == data
        assert filter_extensions(None) == {}


# ---------------------------------------------------------------------------
# Lorebooks tab: card-context toggle label
# ---------------------------------------------------------------------------

class TestCardContextLabel:

    def test_no_card_is_empty(self):
        from src.ui.widgets.lorebooks_tab import format_card_context_label
        assert format_card_context_label(None, True) == ''
        assert format_card_context_label('', True) == ''

    def test_active_context(self):
        from src.ui.widgets.lorebooks_tab import format_card_context_label
        assert format_card_context_label('Hero', True) == 'Card context: Hero'

    def test_disabled_context_marks_unused(self):
        from src.ui.widgets.lorebooks_tab import format_card_context_label
        assert format_card_context_label('Hero', False) \
            == 'Card context: Hero (not used)'


# ---------------------------------------------------------------------------
# Restart command construction
# ---------------------------------------------------------------------------

class TestRestartCommand:

    def test_dev_mode_keeps_script_path(self):
        cmd = build_restart_command('py.exe', ['main.py', '--flag'])
        assert cmd == ['py.exe', 'main.py', '--flag']

    def test_dev_mode_no_args(self):
        cmd = build_restart_command('py.exe', ['main.py'])
        assert cmd == ['py.exe', 'main.py']

    def test_frozen_mode_drops_argv0(self):
        cmd = build_restart_command(
            r'C:\app\STExplorer.exe', [r'C:\app\STExplorer.exe', '--flag'],
            frozen=True,
        )
        assert cmd == [r'C:\app\STExplorer.exe', '--flag']
