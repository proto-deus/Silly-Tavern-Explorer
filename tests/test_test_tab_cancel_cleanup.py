"""Cancelling a generation must leave the chat clean.

Regression: a fast cancel destroyed the worker's C++ object (the
``finished`` hookup deleteLater's it) before the cancel-poll timer fired;
``_finish_generation`` then raised ``RuntimeError`` on the dead wrapper and
aborted half-way, leaving the streaming bubble (empty or partial, with
greyed-out edit/copy/delete buttons) stuck on screen.
"""
from __future__ import annotations

import os
import threading
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication


def pump(ms: int) -> None:
    """Process GUI events for *ms* milliseconds."""
    app = QApplication.instance()
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


class FakeClient:
    """Streams a few chunks; blocks on a gate so a test can cancel mid-flight."""

    gate_before_default = 0  # applied to every client created after it is set

    def __init__(self, preset):
        self._cancel_requested = False
        self.gate = threading.Event()
        self.gate_before = FakeClient.gate_before_default

    def cancel(self):
        self._cancel_requested = True
        self.gate.set()

    def generate_chat(self, *a, **k):
        chunks = ['Hello ', 'brave ', 'hero.']
        for i, piece in enumerate(chunks):
            if self._cancel_requested:
                raise RuntimeError('Generation cancelled')
            if i == self.gate_before:
                self.gate.wait(10)  # hold the stream here
            if self._cancel_requested:
                raise RuntimeError('Generation cancelled')
            yield piece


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
    monkeypatch.setattr(test_tab_module, 'AIClient', FakeClient)
    # The side-workers an *completed* reply spawns (chat-memory summary,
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


def _start_send(tab) -> None:
    tab._input.setPlainText('hi')
    tab._on_send()
    pump(50)


def _assert_clean_after_cancel(tab) -> None:
    assert tab._generating is False, 'generation state stuck on after cancel'
    assert tab._stream_bubble is None, 'streaming placeholder survived the cancel'
    assert len(tab._bubbles) == len(tab._messages), (
        f'{len(tab._bubbles)} bubbles vs {len(tab._messages)} messages'
    )
    assert tab._send_btn.isEnabled(), 'Send stayed disabled after cancel'
    assert not tab._cancel_btn.isEnabled(), 'Cancel stayed enabled after cancel'
    for bubble in tab._bubbles:
        for btn in bubble._buttons:
            assert btn.isEnabled(), (
                f'{btn.text()!r} on bubble {bubble._index} stayed disabled'
            )


class TestCancelLeavesAUsableChat:
    def test_cancel_with_partial_content(self, chat_tab):
        tab = chat_tab
        FakeClient.gate_before_default = 1  # deliver 'Hello ', then block
        _start_send(tab)

        assert tab._generating is True
        assert len(tab._bubbles) == len(tab._messages) + 1  # placeholder bubble
        pump(200)  # let the first chunk land
        assert tab._bubbles[-1].text == 'Hello '

        tab._on_cancel()
        pump(500)  # poll timer + worker exit

        _assert_clean_after_cancel(tab)
        # The cancelled run committed nothing to the conversation.
        assert [m['role'] for m in tab._messages] == ['assistant', 'user']

    def test_cancel_before_first_chunk(self, chat_tab):
        tab = chat_tab
        FakeClient.gate_before_default = 0  # block before anything streams
        _start_send(tab)

        assert tab._generating is True
        tab._on_cancel()
        pump(500)

        _assert_clean_after_cancel(tab)

    def test_double_cancel_click(self, chat_tab):
        tab = chat_tab
        FakeClient.gate_before_default = 0
        _start_send(tab)

        tab._on_cancel()
        tab._on_cancel()  # second click while the worker winds down
        pump(500)

        _assert_clean_after_cancel(tab)

    def test_finish_generation_survives_a_deleted_worker(self, chat_tab):
        """The exact production failure: the worker's C++ object is already
        destroyed (finished -> deleteLater) when the cleanup runs."""
        from PyQt6 import sip

        tab = chat_tab
        FakeClient.gate_before_default = 0
        _start_send(tab)
        worker = tab._worker
        # Cancel, then let the worker thread stop while the GUI thread is
        # blocked in wait() - so the poll timer has not run yet and the
        # deleteLater scheduled by the finished signal is still pending.
        tab._on_cancel()
        assert worker.wait(5000)
        sip.delete(worker)  # the pending deleteLater, applied early
        tab._poll_cancel_finished()

        _assert_clean_after_cancel(tab)

    def test_cancel_then_generate_again(self, chat_tab):
        tab = chat_tab
        FakeClient.gate_before_default = 0
        _start_send(tab)
        tab._on_cancel()
        pump(500)
        _assert_clean_after_cancel(tab)

        # A fresh generation must work right after a cancelled one.
        FakeClient.gate_before_default = 99  # never blocks
        tab._input.setPlainText('again')
        tab._on_send()
        pump(500)
        assert tab._generating is False
        assert [m['role'] for m in tab._messages] == [
            'assistant', 'user', 'user', 'assistant',
        ]
        assert len(tab._bubbles) == len(tab._messages)
        assert tab._bubbles[-1].text == 'Hello brave hero.'
