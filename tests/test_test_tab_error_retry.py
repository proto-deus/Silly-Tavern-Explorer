"""API errors must leave a usable chat with a Retry affordance.

A failed generation shows an inline error row whose Retry button re-runs
exactly the generation that failed (send, impersonate/continue, or a
regeneration).  The conversation is untouched by the failure: the user's
message stays in place, and a failed regeneration puts the reply back
before offering the retry.
"""
from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication, QPushButton


def pump(ms: int) -> None:
    """Process GUI events for *ms* milliseconds."""
    app = QApplication.instance()
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def pump_until_idle(tab, timeout_ms: int = 10000) -> None:
    """Pump until the running generation lands (reply or error row).

    A plain fixed-duration pump races the worker thread: the first
    successful generation in a process pays a one-time import cost (the
    plugin-notification module) while the spell-check dictionary loads in
    the background, so completion time varies.
    """
    end = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < end and tab._generating:
        pump(30)
    pump(50)


class ScriptedClient:
    """Per-call script: 'fail' raises, 'ok' streams a two-chunk reply."""
    script: list[str] = []

    def __init__(self, preset):
        pass

    def cancel(self):
        pass

    def generate_chat(self, *a, **k):
        step = ScriptedClient.script.pop(0) if ScriptedClient.script else 'ok'
        if step == 'fail':
            raise RuntimeError('Connection refused')
        yield 'A reply '
        yield 'for you.'


@pytest.fixture
def chat_tab(qapp, tmp_path, monkeypatch, card_data_v2):
    from PIL import Image

    from src.card_parser import write_chara_card_dual
    from src.database import LibraryDatabase
    from src.settings_manager import save_provider_models
    from src.ui import test_tab as test_tab_module
    from src.ui.test_tab import TestTab
    from tests.test_settings_manager import _FakeSettings

    fake = _FakeSettings({
        'api/active_provider': 'LM Studio',
        'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
        'api/providers/LM Studio/model': 'model-b',
    })
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
    save_provider_models('LM Studio', ['model-a'], 'http://localhost:1234/v1')
    monkeypatch.setattr(test_tab_module, 'AIClient', ScriptedClient)
    # The side-workers a *completed* reply spawns (chat-memory summary,
    # expression/attribute updates) are out of scope here - and their error
    # paths open modal dialogs that would block the event pump.
    monkeypatch.setattr(TestTab, '_maybe_update_expression', lambda self, *a, **k: None)
    monkeypatch.setattr(TestTab, '_start_summarize', lambda self, *a, **k: None)
    monkeypatch.setattr(TestTab, '_start_attribute_update', lambda self, *a, **k: None)

    db = LibraryDatabase(str(tmp_path / 'lib.db'))
    png_path = tmp_path / 'source_card.png'
    Image.new('RGBA', (4, 4), (50, 50, 50, 255)).save(png_path, 'PNG')
    write_chara_card_dual(png_path, png_path, card_data_v2)
    char_id = db.import_card(png_path)

    t = TestTab(db)
    t.select_card(char_id)
    pump(50)
    yield t
    t._sampling_save_timer.stop()
    t.cleanup_workers(timeout_ms=2000)
    t.deleteLater()


def _retry_button(tab) -> QPushButton | None:
    row = tab._error_row
    if row is None:
        return None
    for i in range(row.layout().count()):
        widget = row.layout().itemAt(i).widget()
        if isinstance(widget, QPushButton) and widget.text() == 'Retry':
            return widget
    return None


def _start_send(tab, text: str) -> None:
    tab._input.setPlainText(text)
    tab._on_send()


class TestErrorRetryRow:
    def test_send_error_offers_retry_and_retry_succeeds(self, chat_tab):
        tab = chat_tab
        ScriptedClient.script = ['fail', 'fail', 'ok']
        _start_send(tab, 'hi')
        pump_until_idle(tab)
        # The failure is inline and re-runnable; the message was kept.
        assert tab._error_row is not None
        assert _retry_button(tab) is not None
        assert [m['role'] for m in tab._messages] == ['assistant', 'user']

        # A retry that fails again replaces the row; no duplicate message.
        _retry_button(tab).click()
        pump_until_idle(tab)
        assert tab._error_row is not None
        assert _retry_button(tab) is not None
        assert [m.get('content') for m in tab._messages] == [
            'Hello, I am Test Hero.', 'hi',
        ]

        # The next retry succeeds: the reply lands, the error row is gone.
        _retry_button(tab).click()
        pump_until_idle(tab)
        assert tab._error_row is None
        assert tab._messages[-1]['role'] == 'assistant'
        assert tab._messages[-1]['content'] == 'A reply for you.'

    def test_regen_error_retries_the_regen(self, chat_tab):
        tab = chat_tab
        # A successful reply first, then a failed regeneration, then a
        # retry that succeeds.
        ScriptedClient.script = ['ok', 'fail', 'ok']
        _start_send(tab, 'hi')
        pump_until_idle(tab)
        assert tab._messages[-1]['role'] == 'assistant'
        tab._on_regenerate_message(len(tab._messages) - 1)
        pump_until_idle(tab)
        # The failure put the reply back untouched, with a Retry row.
        assert len(tab._messages) == 3
        assert tab._messages[-1]['content'] == 'A reply for you.'
        assert tab._error_row is not None

        _retry_button(tab).click()
        pump_until_idle(tab)
        assert tab._error_row is None
        msg = tab._messages[-1]
        assert msg['role'] == 'assistant'
        # Regenerate is a full replacement: the slot holds only the fresh
        # reply (the failed attempt kept nothing).
        assert msg.get('variants', []) == ['A reply for you.']

    def test_new_generation_replaces_the_error_row(self, chat_tab):
        tab = chat_tab
        ScriptedClient.script = ['fail']
        _start_send(tab, 'hi')
        pump_until_idle(tab)
        assert tab._error_row is not None
        # Sending a new message starts a new attempt: the stale error row
        # (and its Retry) must not survive it.
        _start_send(tab, 'more')
        assert tab._error_row is None
        pump_until_idle(tab)
        assert tab._messages[-1]['role'] == 'assistant'

    def test_cancelled_run_leaves_no_retry_row(self, chat_tab):
        tab = chat_tab
        ScriptedClient.script = ['ok']
        _start_send(tab, 'hi')
        pump(30)
        tab._on_cancel()
        pump(500)
        assert tab._error_row is None
        assert tab._generating is False
