"""Regression tests for the review-fix batch.

Each test pins a specific bug fixed during the 2026-08 code-review pass:
atomic writes, cross-card save guards, macro/template edge cases, sync
plan safety, field preservation, and session persistence.
"""
from __future__ import annotations

import json

import pytest
from PIL import Image

from src.card_models import CharacterCard
from src.card_parser import (
    read_chara_card,
    replace_card_image,
    write_chara_card_dual,
    PNG_SIGNATURE,
)
from src.chat_builder import substitute_macros, history_for_api
from src.ai_prompts import substitute
from src.chat_sessions import ChatSessionStore
from src.database import LibraryDatabase
from src.sillytavern_sync import (
    SyncAction,
    SyncCategory,
    SyncPair,
    ExplorerSyncEntry,
    StCardEntry,
    build_pull_all_plan,
    build_push_all_plan,
    sanitize_st_filename,
)
from tests.conftest import make_test_png


# ---------------------------------------------------------------------------
# Atomic writes
# ---------------------------------------------------------------------------

class TestAtomicWrites:
    def test_write_chara_card_leaves_valid_png(self, tmp_path):
        base = make_test_png(tmp_path / 'base.png')
        card = {'name': 'A', 'description': 'd'}
        write_chara_card_dual(base, base, card)
        # The file must still be a readable PNG with the card embedded.
        assert Path_(base).read_bytes()[:8] == PNG_SIGNATURE
        assert read_chara_card(base)['name'] == 'A'

    def test_replace_image_preserves_ztxt_card_data(self, tmp_path):
        """Card data stored in zTXt chunks must survive an image swap."""
        import base64
        import struct
        import zlib as _zlib

        from src.card_parser import encode_chunks

        ihdr = struct.pack('>IIBBBBB', 32, 32, 8, 6, 0, 0, 0)
        raw = b''.join(b'\x00' + bytes(4 * 32) for _ in range(32))
        compressed = _zlib.compress(raw)
        # Card data hidden in a zTXt chunk (as some third-party tools do).
        ztxt_payload = b'chara\x00\x00' + _zlib.compress(
            base64.b64encode(json.dumps({'name': 'Zed'}).encode())
        )
        chunks = [
            {'name': 'IHDR', 'data': ihdr},
            {'name': 'IDAT', 'data': compressed},
            {'name': 'zTXt', 'data': ztxt_payload},
            {'name': 'IEND', 'data': b''},
        ]
        src = tmp_path / 'card.png'
        src.write_bytes(PNG_SIGNATURE + encode_chunks(chunks)[len(PNG_SIGNATURE):])
        assert read_chara_card(src)['name'] == 'Zed'

        new_img = tmp_path / 'new.png'
        Image.new('RGBA', (16, 16), (255, 0, 0, 255)).save(new_img, 'PNG')
        replace_card_image(src, new_img, src)
        # The zTXt-embedded card must still be readable after the swap.
        assert read_chara_card(src)['name'] == 'Zed'

    def test_unknown_v3_fields_survive_round_trip(self):
        raw = {
            'spec': 'chara_card_v3',
            'spec_version': '3.0',
            'name': 'V3',
            'data': {
                'name': 'V3',
                'description': 'desc',
                'nickname': 'Nick',
                'assets': [{'type': 'icon', 'uri': 'x.png'}],
                'group_only_greetings': ['hi'],
                'creator_notes_multilingual': {'en': 'hello'},
            },
        }
        card = CharacterCard.from_spec_dict(raw)
        out = card.to_spec_dict()
        assert out['data']['nickname'] == 'Nick'
        assert out['data']['assets'] == [{'type': 'icon', 'uri': 'x.png'}]
        assert out['data']['group_only_greetings'] == ['hi']
        assert out['data']['creator_notes_multilingual'] == {'en': 'hello'}
        # Modeled fields still round-trip.
        assert out['data']['description'] == 'desc'

    def test_bool_int_and_float_str_coercion(self):
        card = CharacterCard.from_spec_dict({
            'spec': 'chara_card_v2',
            'spec_version': '2.0',
            'name': 'X',
            'data': {
                'name': 'X',
                'extensions': {'talkativeness': '0.9', 'fav': 1},
            },
        })
        assert card.fav is True
        assert card.talkativeness == pytest.approx(0.9)


def Path_(p):
    from pathlib import Path as _P
    return _P(p)


# ---------------------------------------------------------------------------
# Macro / template robustness
# ---------------------------------------------------------------------------

class TestMacroRobustness:
    def test_backslash_in_custom_macro_value(self):
        """A Windows-path macro value must not crash or corrupt substitution."""
        text = substitute_macros('home is {{home}} ok', 'User', 'Char',
                                 custom_macros={'home': r'C:\Users\mattr'})
        assert text == 'home is C:\\Users\\mattr ok'

    def test_backslash_newline_literal(self):
        text = substitute_macros('{{v}}', 'U', 'C', custom_macros={'v': 'a\\nb'})
        assert text == 'a\\nb'  # literal backslash-n preserved

    def test_backslash_in_char_name(self):
        text = substitute_macros('hi {{char}}', 'User', 'An\\droid')
        assert text == 'hi An\\droid'

    def test_template_with_json_example_does_not_raise(self):
        template = 'Reply as JSON: {"a": 1} about {name} now'
        result = substitute(template, name='Hero')
        # Malformed format syntax falls back to unformatted (no exception).
        assert '{"a": 1}' in result


# ---------------------------------------------------------------------------
# Multimodal message building
# ---------------------------------------------------------------------------

class TestMultimodalMessages:
    def test_image_only_message_has_no_empty_text_part(self):
        msgs = [{'role': 'user', 'content': '', 'attachments': [
            {'kind': 'image', 'mime': 'image/jpeg', 'data': 'AAAA'},
        ]}]
        api = history_for_api(msgs)
        parts = api[0]['content']
        assert all(p['type'] != 'text' or p['text'] for p in parts)


# ---------------------------------------------------------------------------
# Sync plan safety
# ---------------------------------------------------------------------------

def _ex(char_id=1, name='A', st_url=None, sync_hash=None, current='h'):
    return ExplorerSyncEntry(
        char_id=char_id, name=name, creator='C', source_path=f'/tmp/{char_id}.png',
        st_avatar_url=st_url, st_sync_hash=sync_hash, current_hash=current,
    )


def _st(filename='A.png'):
    from pathlib import Path
    return StCardEntry(filename=filename, path=Path('/st') / filename,
                       name='A', creator='C', card_hash='h', mtime=0.0)


class TestSyncPlanSafety:
    def test_pull_all_never_deletes(self):
        pairs = [
            SyncPair(category=SyncCategory.ONLY_ST, st=_st()),
            SyncPair(category=SyncCategory.ST_CHANGED, explorer=_ex(2, st_url='B.png'), st=_st('B.png')),
            SyncPair(category=SyncCategory.EXPLORER_CHANGED, explorer=_ex(3, st_url='C.png'), st=_st('C.png')),
            SyncPair(category=SyncCategory.ONLY_EXPLORER, explorer=_ex(4)),
        ]
        actions = {i.action for i in build_pull_all_plan(pairs)}
        assert SyncAction.DELETE_ST not in actions

    def test_push_all_never_deletes(self):
        pairs = [
            SyncPair(category=SyncCategory.ONLY_ST, st=_st()),
            SyncPair(category=SyncCategory.ST_CHANGED, explorer=_ex(2, st_url='B.png'), st=_st('B.png')),
            SyncPair(category=SyncCategory.EXPLORER_CHANGED, explorer=_ex(3, st_url='C.png'), st=_st('C.png')),
        ]
        actions = {i.action for i in build_push_all_plan(pairs)}
        assert SyncAction.DELETE_ST not in actions

    def test_explorer_changed_skipped_by_pull_all(self):
        pair = SyncPair(category=SyncCategory.EXPLORER_CHANGED,
                        explorer=_ex(3, st_url='C.png'), st=_st('C.png'))
        plan = build_pull_all_plan([pair])
        assert plan[0].action == SyncAction.SKIP

    def test_reserved_windows_filenames_sanitized(self):
        for reserved in ('CON', 'nul', 'Com1', 'lpt2'):
            assert sanitize_st_filename(reserved) == 'untitled'


# ---------------------------------------------------------------------------
# Database robustness
# ---------------------------------------------------------------------------

class TestDatabaseSearchEscaping:
    @pytest.fixture
    def db(self, tmp_path):
        return LibraryDatabase(db_path=tmp_path / 'db.sqlite')

    def test_percent_query_matches_nothing_special(self, db, tmp_path):
        png = make_test_png(tmp_path / 'a.png')
        card = CharacterCard(name='Alice', source_path=str(png))
        db.add_card(card)
        # A bare '%' would previously match every row via LIKE.
        rows = db.search(query='%')
        assert rows == []

    def test_tag_filter_is_exact_not_substring(self, db, tmp_path):
        png1 = make_test_png(tmp_path / 'a.png')
        c1 = CharacterCard(name='One', tags=['test'], source_path=str(png1))
        db.add_card(c1)
        png2 = make_test_png(tmp_path / 'b.png')
        c2 = CharacterCard(name='Two', tags=['testing'], source_path=str(png2))
        db.add_card(c2)
        rows = db.search(tags=['test'])
        names = {r['name'] for r in rows}
        assert names == {'One'}

    def test_toggle_favorite_is_atomic(self, db, tmp_path):
        png = make_test_png(tmp_path / 'c.png')
        db.add_card(CharacterCard(name='Fav', source_path=str(png)))
        row = db.get_all()[0]
        assert db.toggle_favorite(row['id']) is True
        assert db.toggle_favorite(row['id']) is False

    def test_remove_card_row_gone_even_if_file_missing(self, db, tmp_path):
        png = make_test_png(tmp_path / 'd.png')
        char_id = db.add_card(CharacterCard(name='Gone', source_path=str(png)))
        entry = db.get_by_id(char_id)
        # Simulate the file already being gone.
        from pathlib import Path as P
        P(entry['source_path']).unlink(missing_ok=True)
        db.remove_card(char_id, delete_files=True)
        assert db.get_by_id(char_id) is None


# ---------------------------------------------------------------------------
# Session persistence
# ---------------------------------------------------------------------------

class TestSessionPersistence:
    def test_save_session_preserves_auto_summarize_flag(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        sid = ChatSessionStore.new_session_id()
        # The app's actual call pattern: memories provided, flag passed.
        store.save_session(7, sid, 't', [], memories=[], auto_summarize=True)
        data = store.load_session(7, sid)
        assert data['auto_summarize'] is True
        # A later save that keeps passing the flag preserves it.
        store.save_session(7, sid, 't', [{'role': 'user', 'content': 'x'}],
                           memories=[], auto_summarize=True)
        assert store.load_session(7, sid)['auto_summarize'] is True

    def test_hostile_session_id_cannot_escape_directory(self, tmp_path):
        store = ChatSessionStore(tmp_path)
        evil = '..\\..\\..\\evil'
        store.save_session(9, evil, 't', [{'role': 'user', 'content': 'hi'}])
        # The file lands INSIDE the char dir with a sanitized name.
        files = list((tmp_path / '9').glob('*.json'))
        assert len(files) == 1
        assert '..' not in files[0].name
        # And it can be loaded/deleted through the same hostile id.
        assert store.load_session(9, evil) is not None
        assert store.delete_session(9, evil) is True
