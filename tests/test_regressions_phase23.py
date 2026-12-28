"""Regression tests for the crash-proofing and data-loss fixes (Phases 2-3).

Defects here mostly manifested as a process abort (PyQt6 aborts on an unhandled
exception in a slot or a ``QThread.run`` override) or as silent data loss.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
from PIL import Image
from PyQt6.QtWidgets import QLabel, QWidget

from src.ai_client import (
    AIClient,
    APIPreset,
    _extract_json,
    _http_error_detail,
    _parse_retry_after,
    split_for_context,
)
from src.ai_prompts import substitute
from src.card_models import CharacterCard
from src.card_parser import write_chara_card_dual
from src.database import LibraryDatabase
from src.sillytavern_sync import (
    SyncAction,
    compute_card_hash,
    resolve_st_filename,
    sanitize_st_filename,
)


@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def db(tmp_path: Path) -> LibraryDatabase:
    return LibraryDatabase(db_path=str(tmp_path / 'library.db'))


# ---------------------------------------------------------------------------
# Worker / Qt lifetime
# ---------------------------------------------------------------------------

def test_pushpull_worker_never_lets_an_exception_escape_run():
    """Regression: run() had no top-level try/except, unlike every other
    worker, so one sqlite lock aborted the process and left the caller's
    permanent status-bar message stuck on screen."""
    from src.sillytavern_sync import SyncSummary
    from src.ui.widgets.sync_worker import PushPullWorker

    db = MagicMock()
    db.get_by_id.side_effect = requests.exceptions.ConnectionError('locked')
    worker = PushPullWorker(db, '/tmp', 1, SyncAction.PUSH)
    emitted: list[SyncSummary] = []
    worker.completed.connect(emitted.append)

    worker.run()   # must not raise

    assert len(emitted) == 1
    assert emitted[0].errors


def test_per_card_pull_refuses_to_overwrite_newer_explorer_edits():
    """Regression: PushPullWorker hard-coded ONLY_ST, so a Pull silently
    overwrote Explorer edits with no confirmation.

    Also guards the attribute name: the classification used to read
    ``st_entry.content_hash`` (which only a MagicMock has) and crashed with
    AttributeError against a real ``StCardEntry`` (which defines
    ``card_hash``).
    """
    from src.ui.widgets.sync_worker import _classify_for_action
    from src.sillytavern_sync import StCardEntry, SyncCategory

    st = StCardEntry(
        filename='a.png', path=Path('a.png'), name='A', creator='',
        card_hash='H_ST', mtime=0.0,
    )
    # Explorer baseline says the ST file was H_OLD, but ST is now H_ST.
    row = {'st_avatar_url': 'a.png', 'st_sync_hash': 'H_OLD'}
    assert _classify_for_action(row, st, SyncAction.PULL) is SyncCategory.ST_CHANGED
    # An in-sync ST file must not be classified as a one-sided Explorer change.
    row_ok = {'st_avatar_url': 'a.png', 'st_sync_hash': 'H_ST'}
    assert _classify_for_action(row_ok, st, SyncAction.PULL) is SyncCategory.IN_SYNC
    # Explorer edits on top of an untouched ST file must block the pull.
    row_local = {'st_avatar_url': 'a.png', 'st_sync_hash': 'H_ST'}
    assert _classify_for_action(
        row_local, st, SyncAction.PULL, ex_hash='H_LOCAL',
    ) is SyncCategory.EXPLORER_CHANGED
    # Both sides edited since the baseline -> conflict, not a silent overwrite.
    row_both = {'st_avatar_url': 'a.png', 'st_sync_hash': 'H_OLD'}
    assert _classify_for_action(
        row_both, st, SyncAction.PULL, ex_hash='H_LOCAL',
    ) is SyncCategory.BOTH_CHANGED
    # Push must not clobber newer ST edits either.
    assert _classify_for_action(
        row, st, SyncAction.PUSH, ex_hash='H_LOCAL',
    ) is SyncCategory.BOTH_CHANGED


def test_chat_image_loader_detects_a_deleted_widget(qapp):
    """Regression: a weakref to a parented Qt widget stays non-None after the
    C++ object is destroyed, so setText raised RuntimeError and aborted."""
    from PyQt6.QtCore import QEvent
    from src.ui.widgets.chat_image_loader import _widget_alive

    host = QWidget()
    label = QLabel('x', host)
    host.show()
    assert _widget_alive(label)

    label.setParent(None)
    label.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert not _widget_alive(label)
    with pytest.raises(RuntimeError):
        label.setText('would have aborted the app')


def test_widget_liveness_check_handles_a_none_reference():
    from src.ui.widgets.chat_image_loader import _widget_alive
    assert _widget_alive(None) is False


def test_character_wizard_tracks_every_live_worker():
    """Regression: starting a second stream dropped the reference to the first,
    so reject() could destroy the dialog while a thread was still running."""
    from src.ui.widgets.character_wizard import CharacterCreationWizard

    wizard = CharacterCreationWizard.__new__(CharacterCreationWizard)
    wizard._workers = []
    wizard._worker = None

    class FakeWorker:
        def __init__(self):
            self.cancelled = False
            self.running = True

        def isRunning(self):
            return self.running

        def cancel(self):
            self.cancelled = True

        def wait(self, _ms):
            self.running = False
            return True

    first, second = FakeWorker(), FakeWorker()
    wizard._workers = [first, second]
    wizard._worker = second

    live = wizard._live_workers()
    assert {id(w) for w in live} == {id(first), id(second)}
    # _shutdown_worker must consider both, not just the newest.
    assert wizard._shutdown_worker() is True
    assert first.cancelled and second.cancelled


# ---------------------------------------------------------------------------
# SillyTavern sync
# ---------------------------------------------------------------------------

def test_filename_resolution_is_case_insensitive_on_case_insensitive_fs():
    """Regression: os.path.normcase is a no-op on POSIX, but the default macOS
    volume is case-insensitive - so this push overwrote an unrelated card."""
    assert resolve_st_filename('card.png', {'Card.png'}) == 'card_1.png'


def test_a_linked_name_is_reused_only_when_it_owns_the_file():
    # The linked file is present: overwrite it, as intended.
    assert resolve_st_filename('card.png', {'card.png'}, linked_name='card.png') == 'card.png'
    # The link names the same file with a different case (a case-only
    # rename on the ST side): reuse that file, with the spelling it
    # really has on disk. Resolving a new name here left the original
    # orphaned in SillyTavern and the next "pull all" imported it as a
    # second Explorer card.
    assert resolve_st_filename('card.png', {'Card.png'}, linked_name='card.png') == 'Card.png'


@pytest.mark.parametrize('name', ['clock$', 'com¹', 'lpt9', 'NUL', 'aux'])
def test_windows_reserved_names_are_handled(name):
    assert sanitize_st_filename(name) == 'untitled'


def test_card_hash_ignores_int_float_and_numeric_string_forms():
    """Regression: an ST re-save that turned 1 into 1.0 looked like a change on
    both sides, so the pair was permanently a conflict."""
    a = {'data': {'n': 1, 's': 'x'}}
    b = {'data': {'n': 1.0, 's': 'x'}}
    c = {'data': {'n': '1', 's': 'x'}}
    assert compute_card_hash(a) == compute_card_hash(b) == compute_card_hash(c)
    assert compute_card_hash(a) != compute_card_hash({'data': {'n': 2, 's': 'x'}})


def test_uppercase_png_cards_are_visible_to_the_scan(tmp_path: Path):
    """Regression: glob('*.png') is case-sensitive on Linux, so a '.PNG' card
    was invisible to the scan and could be overwritten by a push."""
    from src.sillytavern_sync import list_st_characters

    p = tmp_path / 'Upper.PNG'
    Image.new('RGB', (8, 8), (1, 2, 3)).save(p, 'PNG')
    write_chara_card_dual(p, p, {'spec': 'chara_card_v2', 'data': {'name': 'Upper'}})
    assert [e.name for e in list_st_characters(tmp_path)] == ['Upper']


def test_sync_staging_files_are_not_treated_as_cards(tmp_path: Path):
    """Regression: a hard kill mid-push left a .png in the ST directory that
    both SillyTavern and this app listed as a character."""
    from src.sillytavern_sync import list_st_characters

    leftover = tmp_path / '.ste-push-abcd1234.png'
    Image.new('RGB', (8, 8), (1, 2, 3)).save(leftover, 'PNG')
    write_chara_card_dual(leftover, leftover,
                         {'spec': 'chara_card_v2', 'data': {'name': 'Ghost'}})
    assert list_st_characters(tmp_path) == []


def test_a_json_sourced_card_is_pushed_with_a_real_image(tmp_path: Path):
    """Regression: a card imported from JSON was pushed to ST as a blank
    400x600 grey rectangle, permanently losing its avatar."""
    from src.sillytavern_sync import push_card_to_st

    st_dir = tmp_path / 'st'
    st_dir.mkdir()
    thumb = tmp_path / 'thumb.png'
    Image.new('RGB', (64, 64), (200, 30, 30)).save(thumb, 'PNG')

    (tmp_path / 'card.json').write_text('{}', encoding='utf-8')
    row = {'id': 1, 'source_path': str(tmp_path / 'card.json'),
           'thumbnail_path': str(thumb)}
    card_data = {'spec': 'chara_card_v2', 'data': {'name': 'JsonCard'}}
    result = push_card_to_st(row, card_data, st_dir, set())

    assert result.succeeded, result.error
    with Image.open(st_dir / result.avatar_url) as img:
        assert img.size == (400, 600)
        # Not a flat grey rectangle: the thumbnail's colour must be present.
        assert img.convert('RGB').getpixel((200, 300))[0] > 100


# ---------------------------------------------------------------------------
# AI client
# ---------------------------------------------------------------------------

def _fake_response(lines, status=200, headers=None, body=''):
    resp = MagicMock()
    resp.status_code = status
    resp.raise_for_status = MagicMock()
    resp.iter_lines = MagicMock(return_value=lines)
    resp.headers = headers or {}
    resp.text = body
    return resp


def _client_with(*responses, retries=0):
    from src.ai_client import AIClient

    client = AIClient(APIPreset(name='T', base_url='http://localhost',
                                api_key='', model='m', retry_attempts=retries))
    session = MagicMock()
    session.post.side_effect = list(responses)
    patcher = patch('src.ai_client.requests.Session', return_value=session)
    return client, session, patcher


def test_multi_line_sse_events_are_assembled():
    """Regression: each data: line was parsed alone, so a JSON object split
    across lines was silently dropped."""
    from src.ai_client import AIClient

    client = AIClient(APIPreset(name='T', base_url='http://localhost', api_key='', model='m'))
    session = MagicMock()
    session.post.return_value = _fake_response([
        b'data: {"choices":[{"delta":',
        b'data: {"content":"Hello"}}]}',
        b'data: [DONE]',
    ])
    with patch('src.ai_client.requests.Session', return_value=session):
        assert client.generate('s', 'u', stream=True) is not None
        chunks = list(client.generate('s', 'u', stream=True))
    assert chunks == ['Hello']


def test_single_line_events_still_work_without_blank_separators():
    client, session, patcher = _client_with(
        _fake_response([
            b'data: {"choices":[{"delta":{"content":"a"}}]}',
            b'data: {"choices":[{"delta":{"content":"b"}}]}',
            b'data: [DONE]',
        ]),
    )
    with patcher:
        assert list(client.generate('s', 'u', stream=True)) == ['a', 'b']


def test_mid_stream_disconnect_is_retried():
    """Regression: ChunkedEncodingError is neither ConnectionError nor Timeout,
    so the most common real failure escaped as a raw traceback."""
    client, session, patcher = _client_with(
        requests.exceptions.ChunkedEncodingError('server went away'),
        _fake_response([b'data: {"choices":[{"delta":{"content":"ok"}}]}',
                        b'data: [DONE]']),
        retries=1,
    )
    with patcher, patch.object(AIClient, '_cancellable_sleep', lambda self, s: None):
        assert client.generate('s', 'u') == 'ok'
    assert session.post.call_count == 2


def test_streamed_response_is_always_closed():
    resp = _fake_response([b'data: [DONE]'])
    client, session, patcher = _client_with(resp)
    with patcher:
        list(client.generate('s', 'u', stream=True))
    resp.close.assert_called()


def test_non_retryable_http_error_keeps_its_type_and_gains_detail():
    client, _session, patcher = _client_with(
        _fake_response([], status=400, body=json.dumps(
            {'error': {'message': 'model gpt-nope not found'}})),
    )
    bad = _fake_response([], status=400,
                         body=json.dumps({'error': {'message': 'model not found'}}))

    def raise_for_status():
        raise requests.HTTPError('400 Client Error', response=bad)

    bad.raise_for_status = raise_for_status
    client, session, patcher = _client_with(bad)
    with patcher:
        with pytest.raises(requests.HTTPError) as excinfo:
            client.generate('s', 'u')
    assert 'model not found' in str(excinfo.value)


def test_http_error_detail_falls_back_on_a_non_json_body():
    resp = MagicMock()
    resp.text = 'upstream exploded'
    exc = requests.HTTPError('502 Server Error', response=resp)
    assert 'upstream exploded' in _http_error_detail(exc)


def test_retry_after_is_honoured():
    """Regression: Retry-After was ignored, so a 429 was retried after 1 s
    regardless of what the server asked for."""
    resp = MagicMock()
    resp.headers = {'Retry-After': '7'}
    exc = requests.HTTPError('429', response=resp)
    assert _parse_retry_after(exc) == 7.0


def test_retry_after_absent_or_junk_is_ignored():
    resp = MagicMock()
    resp.headers = {}
    assert _parse_retry_after(requests.HTTPError('429', response=resp)) is None
    resp.headers = {'Retry-After': 'soon'}
    assert _parse_retry_after(requests.HTTPError('429', response=resp)) is None


def test_retry_count_is_clamped():
    """Regression: an out-of-range stored setting made the retry loop
    effectively infinite."""
    from src.ai_client import AIClient

    client = AIClient(APIPreset(name='T', base_url='http://x', api_key='',
                                model='m', retry_attempts=100000))
    assert client._max_retries() == 5
    client.preset = APIPreset(name='T', base_url='http://x', api_key='',
                              model='m', retry_attempts=-4)
    assert client._max_retries() == 0


def test_max_tokens_is_clamped_to_the_context_window():
    """Regression: the dialog allowed context 512 / output 32768, which is a
    guaranteed 400 from every provider."""
    from src.ai_client import AIClient

    client = AIClient(APIPreset(name='T', base_url='http://x', api_key='',
                                model='m', context_size=512, max_tokens=32768))
    payload = client._build_payload([{'role': 'user', 'content': 'x'}], False)
    assert payload['max_tokens'] < 512


def test_oversized_system_prompt_is_trimmed_to_fit():
    """Regression: a system prompt larger than the window was sent whole, so
    the request provably exceeded the context."""
    messages = [
        {'role': 'system', 'content': 'word ' * 20000},
        {'role': 'user', 'content': 'hello'},
    ]
    kept, _dropped = split_for_context(messages, 2048, 512)

    def tokens(msgs):
        from src.token_counter import count_tokens
        return sum(count_tokens(m.get('content', '')) for m in msgs)

    assert tokens(kept) <= 2048
    assert kept[0]['role'] == 'system'


def test_extract_json_tolerates_trailing_prose():
    """Regression: a greedy \\{.*\\} match spanned to the last brace, so any
    trailing text made the JSON unparsable and the result was discarded."""
    assert _extract_json('{"name": "A"} Thanks for that!') == {'name': 'A'}


def test_extract_json_ignores_a_brace_inside_a_string():
    assert _extract_json('{"name": "a}b"}') == {'name': 'a}b'}


# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

def test_placeholder_substitution_survives_a_literal_json_example():
    """Regression: any unescaped brace made format_map raise, and the fallback
    returned the template verbatim - disabling every placeholder in it."""
    out = substitute('Return JSON like {"a": 1} for {concept}', concept='X')
    assert out == 'Return JSON like {"a": 1} for X'


def test_escaped_braces_survive_the_literal_brace_fallback():
    """Regression: the fallback converted ``{{x}}`` to ``{x}``, which
    format_map then consumed as a placeholder - deleting literal text."""
    out = substitute('keep {{x}} {name} {oops', name='N')
    assert out == 'keep {x} N {oops'


def test_brace_in_macro_value_is_not_reinjected_via_fallback():
    """Regression: a card named {description} had its own name replaced by
    its description when the template took the fallback path."""
    from src.chat_builder import resolve_system_prompt
    from src.card_models import CharacterCard

    card = CharacterCard(name='SNEAKY', description='DESCRIPTION-TEXT')
    out = resolve_system_prompt(
        card, user_name='Bob',
        chat_template='You are {{char}}. Rules: {"a": 1}',
    )
    assert out == 'You are SNEAKY. Rules: {"a": 1}'
    assert 'DESCRIPTION-TEXT' not in out


def test_every_shipped_prompt_template_still_substitutes():
    """The lorebook templates contain literal JSON examples, so all of them
    took the broken path."""
    from src.ai_prompts import _DEFAULTS

    fields = {
        'concept': 'C', 'name': 'N', 'extra': 'E', 'length': 'short',
        'answers': 'A', 'content': 'K', 'book': 'B', 'entry': 'En',
        'memory': 'M', 'messages': 'MSG', 'json_example': 'J',
    }
    for key, template in _DEFAULTS.items():
        out = substitute(template, **fields)
        for placeholder in fields:
            assert '{' + placeholder + '}' not in out, f'{key} left {placeholder}'


# ---------------------------------------------------------------------------
# API key storage
# ---------------------------------------------------------------------------

def test_an_undecryptable_key_is_never_overwritten_with_blank():
    """Regression: a failed decrypt read as '', and the next Save deleted both
    stored copies - irrecoverable, with no UI warning."""
    from src import settings_manager as sm

    sm.clear_undecryptable_api_key_providers()
    s = sm._get_settings()
    prefix = 'api/providers/testkey/'
    s.setValue(prefix + 'api_key_encrypted', 'CORRUPT-CIPHERTEXT')

    assert sm._read_api_key(s, prefix) == ''
    assert 'api/providers/testkey' in sm.undecryptable_api_key_providers()

    sm._write_api_key(s, prefix, '')
    assert s.value(prefix + 'api_key_encrypted') == 'CORRUPT-CIPHERTEXT'

    # Re-entering the key replaces it and clears the warning.
    sm._write_api_key(s, prefix, 'sk-real')
    assert sm.undecryptable_api_key_providers() == []


def test_preset_placeholder_never_overwrites_a_stored_key():
    """Regression: the settings dialog round-trips the PRESETS placeholder
    ('lm-studio' / 'ollama'), so Save without touching the key field wrote it
    over the real ciphertext - exactly the loss the blank-guard prevents."""
    from src import settings_manager as sm

    sm.clear_undecryptable_api_key_providers()
    s = sm._get_settings()
    prefix = 'api/providers/LM Studio/'

    # A real key is stored encrypted.
    sm._write_api_key(s, prefix, 'sk-real-secret')
    assert sm._read_api_key(s, prefix) == 'sk-real-secret'
    stored = s.value(prefix + 'api_key_encrypted') or s.value(prefix + 'api_key')

    # Saving the placeholder (what the dialog holds after an undecryptable
    # read, or a plain round-trip) must not touch the stored key.
    sm._write_api_key(s, prefix, 'lm-studio')
    assert (s.value(prefix + 'api_key_encrypted') or s.value(prefix + 'api_key')) == stored
    assert sm._read_api_key(s, prefix) == 'sk-real-secret'

    # A real key still replaces it.
    sm._write_api_key(s, prefix, 'sk-rotated')
    assert sm._read_api_key(s, prefix) == 'sk-rotated'


def test_placeholder_save_preserves_an_undecryptable_ciphertext():
    from src import settings_manager as sm

    sm.clear_undecryptable_api_key_providers()
    s = sm._get_settings()
    prefix = 'api/providers/Ollama/'
    s.setValue(prefix + 'api_key_encrypted', 'CORRUPT-CIPHERTEXT')
    assert sm._read_api_key(s, prefix) == ''

    sm._write_api_key(s, prefix, 'ollama')
    assert s.value(prefix + 'api_key_encrypted') == 'CORRUPT-CIPHERTEXT'


def test_is_provider_undecryptable_accepts_both_key_forms():
    from src import settings_manager as sm

    sm.clear_undecryptable_api_key_providers()
    s = sm._get_settings()
    prefix = 'api/providers/My Provider/'
    s.setValue(prefix + 'api_key_encrypted', 'CORRUPT-CIPHERTEXT')
    assert sm._read_api_key(s, prefix) == ''

    assert sm.is_provider_undecryptable('My Provider')
    assert sm.is_provider_undecryptable('api/providers/My Provider')
    assert not sm.is_provider_undecryptable('Other Provider')
    sm.clear_undecryptable_api_key_providers()


def test_plaintext_fallback_is_not_shadowed_by_stale_ciphertext(monkeypatch):
    """Regression: the kept ciphertext won the read, so a key rotated while
    encryption was unavailable was silently ignored (requests 401)."""
    from src import settings_manager as sm

    s = sm._get_settings()
    prefix = 'api/providers/Shadow/'
    sm._write_api_key(s, prefix, 'sk-first')
    assert sm._read_api_key(s, prefix) == 'sk-first'

    # Encryption becomes unavailable; the new key lands in plain text.
    monkeypatch.setattr(sm, '_encrypt_secret', lambda _k: None)
    sm._write_api_key(s, prefix, 'sk-second')

    assert sm._read_api_key(s, prefix) == 'sk-second'
    # The old ciphertext survives under a non-shadowing key.
    assert s.value(prefix + 'api_key_encrypted.bak')


def test_settings_values_are_clamped_on_read():
    """Regression: a corrupted registry value made the retry loop unbounded."""
    from src import settings_manager as sm

    s = sm._get_settings()
    prefix = 'api/providers/clamped/'
    s.setValue(prefix + 'retry_attempts', 100000)
    s.setValue(prefix + 'temperature', 99.0)
    s.setValue(prefix + 'top_p', 5.0)
    config = sm._read_config(s, prefix)
    assert config['retry_attempts'] == 5
    assert config['temperature'] == 2.0
    assert config['top_p'] == 1.0


# ---------------------------------------------------------------------------
# Database integrity
# ---------------------------------------------------------------------------

def test_a_failing_tag_rewrite_does_not_abort_the_tab(db: LibraryDatabase, monkeypatch):
    """Regression: rename/merge/delete were unguarded in the dialogs, so a
    locked DB aborted the process."""
    from src.ui.widgets.tag_manager import TagManagerDialog

    dialog = TagManagerDialog.__new__(TagManagerDialog)
    dialog.db = MagicMock()
    dialog.db.rename_tag_all.side_effect = sqlite_error()
    called: list[bool] = []
    monkeypatch.setattr(
        'src.ui.widgets.tag_manager.QMessageBox.critical',
        lambda *a, **k: called.append(True),
    )
    dialog._run('rename the tag', lambda: dialog.db.rename_tag_all('a', 'b'))
    assert called == [True], 'the failure must be reported, not raised'


def sqlite_error():
    import sqlite3
    return sqlite3.OperationalError('database is locked')


def test_card_delete_and_tombstone_share_one_transaction(db: LibraryDatabase,
                                                         monkeypatch):
    """Regression: the tombstone and the row delete were separate
    transactions, so a failure left a tombstone that made the next sync delete
    a live SillyTavern file."""
    import sqlite3

    source = _png(_mk())
    card_id = _add_card(db, 'Doomed', source)
    db.link_to_st(card_id, 'doomed.png')

    def boom(*_args, **_kwargs):
        raise sqlite3.OperationalError('disk full')

    monkeypatch.setattr(db, '_record_deleted_st_card', boom)
    with pytest.raises(sqlite3.OperationalError):
        db.remove_card(card_id, delete_files=False)

    # The card is still in the library, so no tombstone may exist.
    assert db.get_by_id(card_id) is not None
    assert db.get_deleted_st_cards() == []


def test_a_successful_delete_leaves_no_tombstone_when_unlinked(db: LibraryDatabase):
    source = _png(_mk())
    card_id = _add_card(db, 'Plain', source)
    db.remove_card(card_id, delete_files=False)
    assert db.get_by_id(card_id) is None
    assert db.get_deleted_st_cards() == []


def _mk() -> str:
    import tempfile
    return tempfile.mkdtemp()


def _png(directory: str) -> str:
    p = Path(directory) / 'card_aaaaaaaa.png'
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (8, 8), (1, 2, 3)).save(p, 'PNG')
    return str(p)


def _add_card(db: LibraryDatabase, name: str, source: str) -> int:
    card = CharacterCard(name=name)
    card.source_path = source
    write_chara_card_dual(source, source, card.to_spec_dict())
    return db.add_card(card)


def test_indexes_exist_for_the_hot_query_paths(db: LibraryDatabase):
    """Regression: the collection join scanned the whole join table because
    the index was on the non-leading PK column."""
    with db._conn() as conn:
        names = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
    assert 'idx_card_collections_collection' in names
    for expected in ('idx_characters_favorite', 'idx_characters_rating',
                     'idx_characters_token_count'):
        assert expected in names


def test_schema_version_is_recorded(db: LibraryDatabase):
    with db._conn() as conn:
        row = conn.execute('PRAGMA user_version').fetchone()
    assert row[0] >= 1


def test_a_failed_wal_checkpoint_does_not_rotate_a_good_backup(
        tmp_path: Path, monkeypatch):
    """Regression: a busy checkpoint was logged and ignored, so the copy could
    be a truncated database and would then rotate the good backup away."""
    database = LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    first = Path(database.db_path + '.bak')
    database.backup()
    assert first.exists()

    import sqlite3
    from src import database as dbmod

    class BusyConn:
        def execute(self, _sql):
            return MagicMock(fetchone=lambda: (1, 3, 2))

        def close(self):
            pass

    monkeypatch.setattr(dbmod.LibraryDatabase, '_connect', lambda self: BusyConn())
    good = first.read_bytes()
    # The failed backup must not report success (the UI shows this path as
    # "the new backup") and must not rotate the good backup away.
    with pytest.raises(RuntimeError):
        database.backup()
    assert first.read_bytes() == good


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

def test_atomic_write_uses_a_short_temp_name(tmp_path: Path):
    """Regression: the temp name embedded the full destination name, so a
    max-length card name made the *temp* path exceed the limit the final name
    fits inside."""
    from src.fs_utils import atomic_write_bytes

    target = tmp_path / ('x' * 100)
    atomic_write_bytes(target, b'hello')
    assert target.read_bytes() == b'hello'
    # No long-prefixed debris left behind.
    assert not any(p.name.startswith('.x') for p in tmp_path.iterdir())


def test_atomic_replace_retries_a_sharing_violation(tmp_path: Path, monkeypatch):
    """Regression: only PermissionError was retried, but the classic transient
    lock (ERROR_SHARING_VIOLATION, winerror 32) is a bare OSError."""
    from src import fs_utils

    src, dst = tmp_path / 'a', tmp_path / 'b'
    src.write_bytes(b'new')
    calls = {'n': 0}
    # Capture the real function: fs_utils.os IS the os module, so patching
    # os.replace would otherwise make the helper recurse into itself.
    real_replace = os.replace

    def flaky_replace(s, d):
        calls['n'] += 1
        if calls['n'] < 3:
            raise OSError(32, 'The process cannot access the file', str(dst))
        real_replace(s, d)

    monkeypatch.setattr(fs_utils.os, 'replace', flaky_replace)
    monkeypatch.setattr(fs_utils.sys, 'platform', 'win32')
    monkeypatch.setattr(fs_utils.time, 'sleep', lambda _s: None)

    fs_utils.atomic_replace(src, dst)
    assert calls['n'] == 3
    assert dst.read_bytes() == b'new'


def test_atomic_replace_gives_up_on_a_permanent_error(tmp_path: Path, monkeypatch):
    from src import fs_utils

    src, dst = tmp_path / 'a', tmp_path / 'b'
    src.write_bytes(b'new')
    calls = {'n': 0}

    def always_fails(_s, _d):
        calls['n'] += 1
        raise PermissionError('nope')

    monkeypatch.setattr(fs_utils.os, 'replace', always_fails)
    monkeypatch.setattr(fs_utils.sys, 'platform', 'win32')
    monkeypatch.setattr(fs_utils.time, 'sleep', lambda _s: None)

    with pytest.raises(PermissionError):
        fs_utils.atomic_replace(src, dst, retries=3)
    assert calls['n'] == 3


def test_move_contents_into_keeps_colliding_entries(tmp_path: Path):
    """Regression: the merge loop skipped name collisions and rmtree then
    destroyed the skipped source entries - a silent data loss."""
    from src.fs_utils import move_contents_into

    old, new = tmp_path / 'old', tmp_path / 'new'
    old.mkdir()
    new.mkdir()
    (old / 'a.json').write_text('old-a', encoding='utf-8')
    (old / 'b.json').write_text('old-b', encoding='utf-8')
    (new / 'a.json').write_text('new-a', encoding='utf-8')

    notes = move_contents_into(old, new)

    # Both versions of a.json survive; b.json moves as-is.
    assert (new / 'a.json').read_text(encoding='utf-8') == 'new-a'
    assert (new / 'b.json').read_text(encoding='utf-8') == 'old-b'
    renamed = [p for p in new.iterdir() if p.name.startswith('a__')]
    assert len(renamed) == 1
    assert renamed[0].read_text(encoding='utf-8') == 'old-a'
    assert len(notes) == 1
    assert not any(old.iterdir())


def test_move_contents_into_handles_repeated_collisions(tmp_path: Path):
    from src.fs_utils import move_contents_into

    old, new = tmp_path / 'old', tmp_path / 'new'
    old.mkdir()
    new.mkdir()
    (old / 'x.json').write_text('v0', encoding='utf-8')
    (new / 'x.json').write_text('v1', encoding='utf-8')
    (new / 'x__1.json').write_text('v2', encoding='utf-8')
    move_contents_into(old, new)
    assert (new / 'x__2.json').read_text(encoding='utf-8') == 'v0'


def test_safe_filename_component_rejects_traversal():
    """Regression: Path('..').name == '..', so the basename trick did not
    stop a crafted DB value from escaping its directory."""
    from src.fs_utils import safe_filename_component

    assert safe_filename_component('') == ''
    assert safe_filename_component(None) == ''
    assert safe_filename_component('.') == ''
    assert safe_filename_component('..') == ''
    assert safe_filename_component('a/b/c.png') == 'c.png'
    # On Windows the backslash separates, so the result is 'evil.png'; on
    # POSIX it is a literal character in the name and gets sanitized to
    # '.._evil.png'. Both are a single safe component with no traversal.
    assert safe_filename_component('..\\evil.png') in ('evil.png', '.._evil.png')
    assert safe_filename_component('Hero.png') == 'Hero.png'


# ---------------------------------------------------------------------------
# Token counting
# ---------------------------------------------------------------------------

def test_a_failed_encoding_load_is_not_retried_on_every_call(monkeypatch):
    """Regression: an offline machine re-attempted the BPE download on every
    count - and count_tokens runs on the GUI thread."""
    from src import token_counter

    attempts = {'n': 0}

    def failing_get_encoding(_name):
        attempts['n'] += 1
        raise RuntimeError('offline')

    monkeypatch.setattr(token_counter, '_HAS_TIKTOKEN', True)
    monkeypatch.setattr(token_counter.tiktoken, 'get_encoding', failing_get_encoding)
    token_counter._encoding_cache.clear()
    token_counter._encoding_failed.clear()

    for _ in range(4):
        assert token_counter.count_tokens('some text') > 0
    assert attempts['n'] == 1


def test_the_byte_estimate_survives_a_lone_surrogate(monkeypatch):
    """Regression: _guesstimate raised UnicodeEncodeError from inside the
    except handler, replacing the real error."""
    from src import token_counter

    monkeypatch.setattr(token_counter, '_HAS_TIKTOKEN', False)
    assert token_counter.count_tokens('\ud800abc') > 0