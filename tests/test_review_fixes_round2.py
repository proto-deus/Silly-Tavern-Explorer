"""Regression tests for the round-two review fixes.

Each test pins a bug that was fixed: if one of these fails, the bug is back.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.card_models import CharacterCard, CharacterBook
from src.chat_builder import resolve_system_prompt
from src.chat_sessions import ChatSessionStore, new_memory_entry
from src.database import hash_hamming_distance, LibraryDatabase
from src.lorebook_store import st_world_info_to_book
from src.ui.form_undo import FormSnapshot, UndoStack


# ---------------------------------------------------------------------------
# card_models: talkativeness 0.0 must survive
# ---------------------------------------------------------------------------

class TestTalkativenessZero:
    def test_zero_survives_spec_round_trip(self):
        card = CharacterCard(name='X', talkativeness=0.0)
        d = card.to_spec_dict()
        assert d['talkativeness'] == 0.0
        assert d['data']['extensions']['talkativeness'] == 0.0

    def test_zero_survives_from_spec_dict(self):
        card = CharacterCard.from_spec_dict(
            {'spec': 'chara_card_v2', 'data': {'name': 'X', 'extensions': {'talkativeness': 0.0}}},
        )
        assert card.talkativeness == 0.0

    def test_missing_still_defaults_to_half(self):
        d = CharacterCard(name='X').to_spec_dict()
        assert d['talkativeness'] == 0.5


class TestSpecDictDataEdgeCases:
    def test_empty_data_dict_keeps_v2_spec(self):
        card = CharacterCard.from_spec_dict(
            {'spec': 'chara_card_v2', 'spec_version': '2.0', 'data': {}},
        )
        assert card.spec == 'chara_card_v2'
        assert card.to_spec_dict()['spec'] == 'chara_card_v2'

    def test_duplicate_card_gets_own_character_book(self):
        base = CharacterCard(name='X', character_book={'entries': [{'name': 'e', 'content': 'c'}]})
        from src.card_models import build_duplicate_card
        clone = build_duplicate_card(base)
        clone.character_book['entries'][0]['content'] = 'mutated'
        assert base.character_book['entries'][0]['content'] == 'c'

    def test_corrupt_scan_depth_is_dropped_not_zeroed(self):
        book = CharacterBook.from_dict({'scan_depth': 'auto', 'token_budget': 'abc'})
        assert book.scan_depth is None
        assert book.token_budget is None


# ---------------------------------------------------------------------------
# lorebook_store: one corrupt field must not kill the whole book
# ---------------------------------------------------------------------------

class TestLorebookCorruptFields:
    def test_non_numeric_order_does_not_raise(self):
        book = st_world_info_to_book({
            'entries': {'0': {'comment': 'a', 'content': 'x', 'key': ['k'], 'order': 'abc'}},
        })
        assert len(book.entries) == 1
        assert book.entries[0].insertion_order == 0

    def test_non_numeric_depth_does_not_raise(self):
        book = st_world_info_to_book({
            'entries': {'0': {'comment': 'a', 'content': 'x', 'depth': 'deep'}},
        })
        assert book.entries[0].depth == 4

    def test_book_level_fields_survive_st_round_trip(self):
        raw = {
            'name': 'B', 'description': 'D', 'entries': {},
            'extensions': {'custom': 1}, 'unknown_top': 'kept',
        }
        book = st_world_info_to_book(raw)
        from src.lorebook_store import book_to_st_world_info
        out = book_to_st_world_info(book)
        assert out['extensions'] == {'custom': 1}
        assert out['unknown_top'] == 'kept'


# ---------------------------------------------------------------------------
# database: sessions follow the card / near-duplicate grouping
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    return LibraryDatabase(tmp_path / 'library.db')


class TestRemoveCardSessions:
    def test_delete_files_false_keeps_sessions(self, db: LibraryDatabase, png_with_card: Path):
        from src.app_paths import data_dir
        char_id = db.import_card(png_with_card)
        sess = data_dir() / 'sessions' / str(char_id)
        sess.mkdir(parents=True, exist_ok=True)
        (sess / 'a.json').write_text('{"id": "a"}', encoding='utf-8')
        db.remove_card(char_id, delete_files=False, record_tombstone=False)
        assert (sess / 'a.json').exists()

    def test_migrate_chat_sessions_moves_history(self, db: LibraryDatabase):
        from src.app_paths import data_dir
        old = data_dir() / 'sessions' / '11'
        old.mkdir(parents=True, exist_ok=True)
        (old / 'a.json').write_text('{}', encoding='utf-8')
        db.migrate_chat_sessions(11, 22)
        assert not old.exists()
        assert (data_dir() / 'sessions' / '22' / 'a.json').exists()

    def test_migrate_chat_sessions_keeps_colliding_names(self, db: LibraryDatabase):
        """A name collision must merge, not destroy the old session file."""
        from src.app_paths import data_dir
        old = data_dir() / 'sessions' / '31'
        new = data_dir() / 'sessions' / '32'
        old.mkdir(parents=True, exist_ok=True)
        new.mkdir(parents=True, exist_ok=True)
        (old / 'same.json').write_text('OLD', encoding='utf-8')
        (new / 'same.json').write_text('NEW', encoding='utf-8')
        db.migrate_chat_sessions(31, 32)
        assert not old.exists()
        assert (new / 'same.json').read_text(encoding='utf-8') == 'NEW'
        merged = [p for p in new.iterdir() if p.name.startswith('same__')]
        assert len(merged) == 1
        assert merged[0].read_text(encoding='utf-8') == 'OLD'


class TestHammingDistance:
    def test_identical(self):
        assert hash_hamming_distance('ff00', 'ff00') == 0

    def test_counts_differing_bits(self):
        assert hash_hamming_distance('0', '1') == 1
        assert hash_hamming_distance('0', 'f') == 4

    def test_garbage_is_maximally_different(self):
        assert hash_hamming_distance('zz', 'ff') == 64

    def test_near_duplicates_group(self, db: LibraryDatabase, monkeypatch):
        from src import database as database_mod
        hashes = iter(['0000000000000000', '0000000000000001', 'ffffffffffffffff'])
        monkeypatch.setattr(database_mod, 'perceptual_hash', lambda *a, **k: next(hashes))
        for name in ('a', 'b', 'c'):
            p = Path(db.db_path).parent / f'{name}.png'
            p.write_bytes(b'x')
            db.add_card(CharacterCard(name=name, source_path=str(p)))
        groups = db.find_image_duplicates()
        assert len(groups) == 1
        assert len(groups[0]) == 2


# ---------------------------------------------------------------------------
# chat_sessions: legacy memory must not be wiped
# ---------------------------------------------------------------------------

class TestSessionMemoryPreservation:
    def test_legacy_memory_string_survives_save(self, tmp_path: Path):
        store = ChatSessionStore(tmp_path)
        legacy = {
            'id': 's', 'title': 'T', 'messages': [],
            'memory': 'Remember this.', 'created_at': '', 'updated_at': '',
        }
        path = tmp_path / '1' / 's.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(legacy), encoding='utf-8')
        store.save_session(1, 's', 'T', [{'role': 'user', 'content': 'x'}])
        data = store.load_session(1, 's')
        assert any('Remember this.' in m.get('content', '') for m in data['memories'])

    def test_auto_summarize_can_be_turned_off_without_wiping_memories(self, tmp_path: Path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', [], memories=[new_memory_entry('keep me')],
                           auto_summarize=True)
        store.save_session(1, 's', 'T', [], auto_summarize=False)
        data = store.load_session(1, 's')
        assert data['auto_summarize'] is False
        assert any('keep me' in m.get('content', '') for m in data['memories'])

    def test_non_dict_messages_are_skipped(self, tmp_path: Path):
        store = ChatSessionStore(tmp_path)
        store.save_session(1, 's', 'T', ['garbage', {'role': 'user', 'content': 'ok'}])
        data = store.load_session(1, 's')
        assert [m['content'] for m in data['messages']] == ['ok']


# ---------------------------------------------------------------------------
# form undo: undo back to pristine clears the dirty flag
# ---------------------------------------------------------------------------

class TestUndoBaseline:
    def test_is_at_baseline(self):
        stack = UndoStack()
        base = FormSnapshot(values={'a': '1'})
        stack.reset(base)
        assert stack.is_at_baseline
        stack.commit(FormSnapshot(values={'a': '2'}))
        assert not stack.is_at_baseline
        stack.undo()
        assert stack.is_at_baseline


# ---------------------------------------------------------------------------
# ai_client: secrets never reach logs/messages
# ---------------------------------------------------------------------------

class TestSecretRedaction:
    def test_redact_bearer(self):
        from src.ai_client import redact_secrets
        msg = redact_secrets("Connection failed: header value ' Bearer sk-secret123'")
        assert 'sk-secret123' not in msg

    def test_redact_api_key_field(self):
        from src.ai_client import redact_secrets
        msg = redact_secrets('api_key=sk-leakme now')
        assert 'sk-leakme' not in msg

    def test_redact_key_echoed_in_server_prose(self):
        """Servers echo keys in prose where the label is not adjacent to the
        value ('Incorrect API key provided: sk-live-SECRET')."""
        from src.ai_client import redact_secrets
        msg = redact_secrets('Incorrect API key provided: sk-live-SECRET123 abc')
        assert 'sk-live-SECRET123' not in msg
        assert '[redacted]' in msg

    def test_redact_bare_key_assignment(self):
        from src.ai_client import redact_secrets
        msg = redact_secrets('request failed: key=sk-raw-query-secret&x=1')
        assert 'sk-raw-query-secret' not in msg

    def test_redact_key_shaped_token_without_label(self):
        from src.ai_client import redact_secrets
        msg = redact_secrets('auth failed for token-abcdef123456 during call')
        assert 'abcdef123456' not in msg

    def test_cleartext_remote_detection(self):
        from src.ai_client import is_cleartext_remote
        assert is_cleartext_remote('http://192.168.1.5:1234/v1')
        assert is_cleartext_remote('http://llm.example.com/v1')
        assert is_cleartext_remote('192.168.1.5:1234/v1')  # bare host
        assert not is_cleartext_remote('https://api.openai.com/v1')
        assert not is_cleartext_remote('http://localhost:1234/v1')
        assert not is_cleartext_remote('http://127.0.0.1:11434/v1')
        assert not is_cleartext_remote('http://[::1]:8080/v1')
        assert not is_cleartext_remote('')
        assert not is_cleartext_remote('https://openrouter.ai/api/v1')

    def test_headers_warn_but_still_send_for_cleartext_remote(self):
        """A key to a remote http host is flagged in the log but the
        connection keeps working (LAN servers are a real setup)."""
        from src.ai_client import AIClient, APIPreset
        preset = APIPreset(
            name='p', base_url='http://192.168.1.5:1234/v1',
            api_key='sk-lan-key', model='m',
        )
        headers = AIClient(preset)._headers()
        assert headers['Authorization'] == 'Bearer sk-lan-key'

    def test_headers_reject_unsendable_key_without_echoing_it(self):
        from src.ai_client import AIClient, APIPreset
        preset = APIPreset(name='p', base_url='http://x', api_key='bad\r\nInjected: 1', model='m')
        client = AIClient(preset)
        with pytest.raises(RuntimeError) as excinfo:
            client._headers()
        assert 'bad' not in str(excinfo.value)

    def test_invalid_header_error_message_has_no_key(self):
        from src.ai_client import _permanent_config_message
        exc = requests.exceptions.InvalidHeader(
            "Illegal header value ' Bearer sk-secret123'")
        msg = _permanent_config_message(exc)
        assert 'sk-secret123' not in msg


class TestStreamProducedFlag:
    def test_multiline_sse_content_blocks_retry(self):
        """Content delivered via a multi-line SSE event counts as output: a
        later transport error must not retry (which duplicated the text)."""
        from tests.test_ai_retry import FakeClock, _client_with_responses, _make_preset
        from src.ai_client import AIClient

        client = AIClient(_make_preset(retry_attempts=2))
        lines = [
            b'data: {"choices":[{"delta":',
            b'data: {"content":"Hi"}}]}',
            b'',
        ]
        partial = MagicMock()
        partial.status_code = 200
        partial.raise_for_status = MagicMock()
        original = iter(lines)

        def iter_lines_fail_after_event():
            for line in original:
                yield line
            raise requests.ConnectionError('dropped mid-stream')

        partial.iter_lines = MagicMock(side_effect=lambda: iter_lines_fail_after_event())
        session, posts = _client_with_responses(client, [partial])
        clock = FakeClock()
        with patch('src.ai_client.requests.Session', return_value=session), \
                patch('src.ai_client.time.sleep', clock.sleep), \
                patch('src.ai_client.time.monotonic', clock.monotonic):
            gen = client.generate('sys', 'user', stream=True)
            assert next(gen) == 'Hi'
            with pytest.raises(requests.ConnectionError):
                list(gen)
        assert len(posts) == 1


# ---------------------------------------------------------------------------
# chat_builder: third-party text must not become template syntax
# ---------------------------------------------------------------------------

class TestMacroBraceInjection:
    def test_braces_in_char_name_do_not_inject_fields(self):
        template = 'You are {{char}}, described as: {description}'
        card = CharacterCard(name='{description}', description='SECRET')
        out = resolve_system_prompt(card, user_name='Bob', chat_template=template)
        # The macro-substituted name must stay literal...
        assert out.startswith('You are {description}, described as:')
        # ...and the {description} placeholder still expands normally.
        assert out.endswith('SECRET')

    def test_braces_in_user_name_do_not_inject_fields(self):
        card = CharacterCard(name='Aria', description='SECRET')
        out = resolve_system_prompt(
            card, user_name='{description}', chat_template='Hello {{user}}',
        )
        assert out == 'Hello {description}'
