"""Tests for the wiring of the feature modules into the application.

Three modules existed but were never called: the SillyTavern diff view
(:mod:`src.sync_diff`), the plugin/event hook system (:mod:`src.hooks`)
and the token usage ledger (:mod:`src.usage_ledger`).  These tests
drive the real code paths (a real import, a real save, a real delete, a
real backup, a real sync and a real generation) and check that the
modules are reached.

The context pressure meter of the Test tab is covered as well: its
threshold logic lives in a pure helper, so it is tested without a
running chat.
"""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image

from src.card_models import CharacterCard
from src.card_parser import read_card_data, write_chara_card_dual
from src.database import LibraryDatabase
from src import hooks
from src import usage_ledger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _card_png(path: Path, name: str, description: str = 'A card.') -> Path:
    """Write a PNG carrying V2 character card data."""
    data = {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': name,
        'data': {
            'name': name,
            'description': description,
            'personality': 'Kind',
            'first_mes': 'Hello!',
            'extensions': {'talkativeness': 0.5},
        },
    }
    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(path, 'PNG')
    write_chara_card_dual(path, path, data)
    return path


class _FakeImportDB:
    """The slice of the database API the import worker uses."""

    def __init__(self, char_id: int = 42):
        self.char_id = char_id

    def find_duplicate(self, card):
        return None

    def add_card(self, card):
        return self.char_id


class _FakeSyncDB:
    """The slice of the database API a push needs."""

    def __init__(self):
        self.linked: list[tuple[int, str]] = []
        self.synced: list[tuple[int, str]] = []

    def link_to_st(self, char_id, filename):
        self.linked.append((char_id, filename))

    def mark_st_synced(self, char_id, card_hash):
        self.synced.append((char_id, card_hash))


class _FakeClient:
    """A stand-in for :class:`src.ai_client.AIClient` that streams a reply.

    It mimics the one piece of the real client the chat worker relies on:
    the messages of the last request are exposed so the usage ledger can
    count the prompt that was really sent.
    """

    def __init__(self, reply: str = 'Hello there!'):
        self.reply = reply
        self.last_request_messages = [
            {'role': 'system', 'content': 'You are Aria, a cheerful cartographer.'},
            {'role': 'user', 'content': 'Where are we going?'},
        ]

    def generate_chat(self, messages, system, stream=False, **kwargs):
        yield self.reply

    def cancel(self):
        pass


@pytest.fixture
def events():
    """Collect the events the app emits while the test runs."""
    hooks.clear()
    seen: list[tuple[str, dict]] = []

    def _record(event):
        seen.append((event.name, dict(event.payload)))

    for name in hooks.BUILTIN_EVENTS:
        hooks.register(name, _record)
    yield seen
    hooks.clear()


# ---------------------------------------------------------------------------
# The hook system
# ---------------------------------------------------------------------------

def test_card_imported_fires_on_a_real_import(events, tmp_path):
    """Importing a card announces it to the event bus."""
    from src.ui.widgets.import_worker import import_single_file

    png = _card_png(tmp_path / 'hero.png', 'Aria')

    result = import_single_file(str(png), _FakeImportDB(char_id=42))

    assert result.succeeded
    assert result.char_id == 42
    imported = [payload for name, payload in events if name == 'card_imported']
    assert len(imported) == 1
    assert imported[0]['card_id'] == 42
    assert imported[0]['name'] == 'Aria'


def test_card_saved_fires_on_a_real_save(events, qapp, tmp_path):
    """Saving a card in the Edit tab announces it to the event bus."""
    from src.ui.edit_tab import EditTab

    png = _card_png(tmp_path / 'old.png', 'Aria')
    tab = EditTab(MagicMock())
    try:
        tab.db.get_by_id.return_value = {
            'id': 7,
            'name': 'Aria',
            'source_path': str(png),
            'thumbnail_path': '',
            'is_favorite': 0,
            'user_notes': '',
        }
        tab.load_card_by_id(7)

        assert tab.save() is True
    finally:
        tab.deleteLater()

    saved = [payload for name, payload in events if name == 'card_saved']
    assert len(saved) == 1
    assert saved[0]['card_id'] == 7
    assert saved[0]['name'] == 'Aria'


def test_card_deleted_fires_on_a_real_delete(events, qapp, tmp_path, monkeypatch):
    """Deleting a card in the Library tab announces it to the event bus."""
    from PyQt6.QtWidgets import QMessageBox

    from src.ui.library_tab import LibraryTab

    db = LibraryDatabase(db_path=str(tmp_path / 'library.db'))
    source = _card_png(tmp_path / 'aria.png', 'Aria')
    card = CharacterCard(name='Aria', creator='tester')
    card.source_path = str(source)
    char_id = db.add_card(card)

    monkeypatch.setattr(
        QMessageBox, 'question',
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes),
    )

    tab = LibraryTab(db)
    try:
        tab._selected_id = char_id
        tab._on_delete()
    finally:
        tab.close()
        tab.deleteLater()

    deleted = [payload for name, payload in events if name == 'card_deleted']
    assert len(deleted) == 1
    assert deleted[0]['card_id'] == char_id
    assert deleted[0]['name'] == 'Aria'
    assert db.get_by_id(char_id) is None


def test_backup_created_fires_on_a_real_backup(events, tmp_path):
    """Creating a library backup announces the archive path."""
    from src import library_backup

    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    LibraryDatabase(db_path=str(data_dir / 'library.db'))
    dest = tmp_path / 'backup.zip'

    library_backup.create_backup(dest, data_dir=data_dir)

    created = [payload for name, payload in events if name == 'backup_created']
    assert len(created) == 1
    assert created[0]['path'] == str(dest)


def test_sync_completed_fires_after_a_sync_run(events, tmp_path):
    """A finished sync run announces what was pushed and pulled."""
    from src.sillytavern_sync import (
        ExplorerSyncEntry,
        SyncAction,
        SyncCategory,
        SyncPair,
        SyncPlanItem,
        bulk_sync,
        compute_card_hash,
    )

    source = _card_png(tmp_path / 'aria.png', 'Aria')
    raw = read_card_data(source)
    characters_dir = tmp_path / 'characters'
    characters_dir.mkdir()
    pair = SyncPair(
        category=SyncCategory.ONLY_EXPLORER,
        explorer=ExplorerSyncEntry(
            char_id=5,
            name='Aria',
            creator='tester',
            source_path=str(source),
            st_avatar_url=None,
            st_sync_hash=None,
            current_hash=compute_card_hash(raw),
        ),
    )
    db = _FakeSyncDB()

    summary = bulk_sync([SyncPlanItem(pair, SyncAction.PUSH)], db, characters_dir)

    assert summary.pushed == 1
    completed = [payload for name, payload in events if name == 'sync_completed']
    assert len(completed) == 1
    assert completed[0]['pushed'] == 1
    assert completed[0]['pulled'] == 0


def test_generation_finished_fires_after_a_generation(events, qapp):
    """A finished chat generation announces the card, provider and model."""
    from src.ui.test_tab import _ChatWorker

    worker = _ChatWorker(
        _FakeClient(), 'system', [{'role': 'user', 'content': 'Hi'}],
        card_id=7, card_name='Aria', session_id='sess-1',
        provider='OpenAI', model='gpt-4o-mini',
    )
    worker.run()

    finished = [payload for name, payload in events if name == 'generation_finished']
    assert len(finished) == 1
    assert finished[0]['card_id'] == 7
    assert finished[0]['provider'] == 'OpenAI'
    assert finished[0]['model'] == 'gpt-4o-mini'


def test_a_failing_plugin_never_breaks_an_operation(events, tmp_path):
    """A plugin that raises is skipped; the import still succeeds."""
    from src.ui.widgets.import_worker import import_single_file

    def boom(event):
        raise RuntimeError('plugin is broken')

    hooks.register('card_imported', boom, priority=10)
    png = _card_png(tmp_path / 'hero.png', 'Aria')

    result = import_single_file(str(png), _FakeImportDB())

    assert result.succeeded
    # The other (lower priority) callback still ran.
    imported = [payload for name, payload in events if name == 'card_imported']
    assert len(imported) == 1


def test_the_payload_may_carry_a_name_key():
    """The event name is its own parameter, so a payload can hold a name."""
    hooks.clear()
    seen: list[dict] = []
    hooks.register('card_imported', lambda event: seen.append(event.payload))

    hooks.emit_safe('card_imported', card_id=1, name='Aria')

    assert seen == [{'card_id': 1, 'name': 'Aria'}]
    hooks.clear()


# ---------------------------------------------------------------------------
# The usage ledger
# ---------------------------------------------------------------------------

def test_the_ledger_records_a_generation(qapp):
    """A finished generation books its tokens in the usage ledger."""
    from src.token_counter import count_tokens
    from src.ui.test_tab import _ChatWorker, count_prompt_tokens

    client = _FakeClient(reply='The roads end at the sea.')
    worker = _ChatWorker(
        client, 'system', [{'role': 'user', 'content': 'Hi'}],
        card_id=7, card_name='Aria', session_id='sess-1',
        provider='OpenAI', model='gpt-4o-mini',
    )
    worker.run()

    entries = usage_ledger.load_entries()
    # The prompt and the completion are stored as two entries (one per
    # role) so the "By role" breakdown of the usage dialog is meaningful.
    assert len(entries) == 2
    prompt_entry = next(e for e in entries if e.role == 'prompt')
    completion_entry = next(e for e in entries if e.role == 'completion')
    for entry in entries:
        assert entry.provider == 'OpenAI'
        assert entry.model == 'gpt-4o-mini'
        assert entry.card_id == 7
        assert entry.card_name == 'Aria'
        assert entry.session_id == 'sess-1'
    # The prompt is the one the client really sent.
    assert prompt_entry.input_tokens == count_prompt_tokens(client.last_request_messages)
    assert prompt_entry.input_tokens > 0
    assert prompt_entry.output_tokens == 0
    assert completion_entry.input_tokens == 0
    assert completion_entry.output_tokens == count_tokens('The roads end at the sea.')


def test_the_ledger_counts_the_messages_that_were_sent():
    """The token count covers every message of the request."""
    from src.ui.test_tab import count_prompt_tokens

    messages = [
        {'role': 'system', 'content': 'A system prompt.'},
        {'role': 'user', 'content': 'A question.'},
    ]
    counted = count_prompt_tokens(messages)
    assert counted == count_prompt_tokens(messages)
    assert counted > 0
    assert count_prompt_tokens([]) == 0
    # Image parts carry no text and must not be counted as text.
    assert count_prompt_tokens([
        {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'x'}}]},
    ]) == 0


def test_the_client_remembered_the_messages_it_sent():
    """``AIClient`` exposes the payload messages of the last request."""
    from src.ai_client import APIPreset, AIClient

    client = AIClient(APIPreset(
        name='Test', base_url='http://localhost:1/v1', api_key='x', model='m',
        context_size=4096, max_tokens=256,
    ))
    client._build_payload = lambda messages, stream: {'messages': messages}
    client._generate_sync = lambda payload, rebuild=None: ''

    client.generate('A system prompt.', 'A question.')

    assert client.last_request_messages
    contents = [m['content'] for m in client.last_request_messages]
    assert 'A system prompt.' in contents
    assert 'A question.' in contents


# ---------------------------------------------------------------------------
# The context pressure meter
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(('tokens', 'limit', 'expected'), [
    (0, 1000, 'ok'),
    (699, 1000, 'ok'),
    (700, 1000, 'warning'),
    (999, 1000, 'warning'),
    (1000, 1000, 'warning'),
    (1001, 1000, 'over'),
    (5000, 1000, 'over'),
    (100, 0, 'ok'),
])
def test_context_pressure_level(tokens, limit, expected):
    """The pressure level switches at 70 % and at 100 % of the window."""
    from src.ui.test_tab import context_pressure_level

    assert context_pressure_level(tokens, limit) == expected


def test_the_token_label_follows_the_context_pressure(qapp, tmp_path):
    """The label turns amber, then red, and says so when it does not fit."""
    from src.ui.test_tab import (
        CONTEXT_COLOR_NORMAL,
        CONTEXT_COLOR_OVER,
        CONTEXT_COLOR_WARNING,
        CONTEXT_OVER_SUFFIX,
        TestTab,
    )

    db = LibraryDatabase(db_path=str(tmp_path / 'lib.db'))
    tab = TestTab(db)
    try:
        tab._apply_context_pressure('700 / 1,000 tokens', 700, 1000)
        assert tab._token_label.text() == '700 / 1,000 tokens'
        assert CONTEXT_COLOR_WARNING in tab._token_label.styleSheet()
        assert CONTEXT_OVER_SUFFIX not in tab._token_label.text()

        tab._apply_context_pressure('1,200 / 1,000 tokens', 1200, 1000)
        assert CONTEXT_COLOR_OVER in tab._token_label.styleSheet()
        assert tab._token_label.text().endswith(CONTEXT_OVER_SUFFIX)

        tab._apply_context_pressure('100 / 1,000 tokens', 100, 1000)
        assert CONTEXT_COLOR_NORMAL in tab._token_label.styleSheet()
        assert CONTEXT_OVER_SUFFIX not in tab._token_label.text()
    finally:
        tab._sampling_save_timer.stop()
        tab.deleteLater()


# ---------------------------------------------------------------------------
# The SillyTavern diff view
# ---------------------------------------------------------------------------

def test_diffable_pairs_are_the_push_and_pull_candidates():
    """Only the pairs that exist on both sides and differ are compared."""
    from src.sillytavern_sync import ExplorerSyncEntry, StCardEntry, SyncCategory, SyncPair
    from src.ui.widgets.sync_worker import diffable_pairs

    explorer = ExplorerSyncEntry(
        char_id=1, name='Aria', creator='c', source_path='a.png',
        st_avatar_url='Aria.png', st_sync_hash='h', current_hash='x',
    )
    st = StCardEntry(
        filename='Aria.png', path=Path('Aria.png'), name='Aria',
        creator='c', card_hash='y', mtime=0.0,
    )

    def pair(category, ex=explorer, st_entry=st):
        return SyncPair(category=category, explorer=ex, st=st_entry)

    selected = diffable_pairs([
        pair(SyncCategory.ST_CHANGED),
        pair(SyncCategory.EXPLORER_CHANGED),
        pair(SyncCategory.BOTH_CHANGED),
        pair(SyncCategory.UNLINKED_MATCH),
        pair(SyncCategory.IN_SYNC),
        pair(SyncCategory.ONLY_EXPLORER, st_entry=None),
        pair(SyncCategory.ONLY_ST, ex=None),
    ])
    assert [p.category for p in selected] == [
        SyncCategory.ST_CHANGED,
        SyncCategory.EXPLORER_CHANGED,
        SyncCategory.BOTH_CHANGED,
        SyncCategory.UNLINKED_MATCH,
    ]


def test_the_diff_worker_reports_the_changed_fields(qapp, tmp_path):
    """The worker compares the two copies field by field."""
    from src.sillytavern_sync import ExplorerSyncEntry, StCardEntry, SyncCategory, SyncPair
    from src.ui.widgets.sync_worker import DiffWorker

    local_png = _card_png(tmp_path / 'local.png', 'Aria', description='The local copy.')
    remote_png = _card_png(tmp_path / 'remote.png', 'Aria', description='The remote copy.')
    pair = SyncPair(
        category=SyncCategory.BOTH_CHANGED,
        explorer=ExplorerSyncEntry(
            char_id=5, name='Aria', creator='c', source_path=str(local_png),
            st_avatar_url='Aria.png', st_sync_hash='h', current_hash='x',
        ),
        st=StCardEntry(
            filename='Aria.png', path=remote_png, name='Aria',
            creator='c', card_hash='y', mtime=0.0,
        ),
    )

    worker = DiffWorker([pair])
    diffs: list = []
    worker.completed.connect(diffs.extend)
    worker.run()

    assert len(diffs) == 1
    diff = diffs[0]
    assert diff.card_id == 5
    assert diff.card_name == 'Aria'
    changed = {f.field for f in diff.changed_fields}
    assert 'description' in changed
    description = next(f for f in diff.changed_fields if f.field == 'description')
    assert description.local == 'The local copy.'
    assert description.remote == 'The remote copy.'


def test_the_dialog_shows_the_diff_summary(qapp, tmp_path):
    """The sync dialog shows the one-line summary of the comparison."""
    from src.sync_diff import diff_cards, summarize_diffs
    from src.ui.widgets.st_sync_dialog import STSyncDialog

    local = CharacterCard(name='Aria', description='Local.')
    remote = {'name': 'Aria', 'description': 'Remote.'}
    diffs = [diff_cards(local, remote)]

    dialog = STSyncDialog(MagicMock(), '')
    try:
        dialog._on_diff_finished(diffs)
        assert dialog._status_label.text() == summarize_diffs(diffs)
        assert '1 item(s) compared' in dialog._status_label.text()
        assert dialog._diff_dialog is not None
        assert dialog._diff_dialog.summary() == summarize_diffs(diffs)
    finally:
        if dialog._diff_dialog is not None:
            dialog._diff_dialog.close()
        dialog.close()
        dialog.deleteLater()


def test_the_diff_view_lists_the_changed_fields(qapp):
    """The read-only view shows the field name and both values."""
    from src.sync_diff import diff_cards
    from src.ui.widgets.sync_diff_dialog import SyncDiffDialog

    local = CharacterCard(name='Aria', description='Local.')
    remote = {'name': 'Aria', 'description': 'Remote.'}
    dialog = SyncDiffDialog([diff_cards(local, remote)])
    try:
        tree = dialog._tree
        assert tree.topLevelItemCount() == 1
        top = tree.topLevelItem(0)
        assert top.text(0) == 'Aria'
        fields = {top.child(i).text(0) for i in range(top.childCount())}
        assert 'description' in fields
        child = top.child(0)
        assert child.text(1) == 'Local.'
        assert child.text(2) == 'Remote.'
    finally:
        dialog.close()
        dialog.deleteLater()
