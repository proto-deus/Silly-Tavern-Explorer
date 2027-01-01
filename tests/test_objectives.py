"""Tests for the Test tab's chat-objectives feature.

Covers:
- the ObjectivesDialog's list editing and its signals (including the
  completion toggle and the auto-complete / dynamic checkboxes);
- the Test tab wiring: persistence, prompt injection, the Generate
  button's worker flow;
- the auto-generate path: before the first reply the objectives request
  runs first, then the reply - and a failure or cancel never stalls the
  chat;
- the per-reply completion check: the model marks achieved objectives
  without removing them, and dynamic objectives generate replacements.
"""
from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication


def pump(ms: int) -> None:
    """Process GUI events for *ms* milliseconds."""
    app = QApplication.instance()
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


class FakeClient:
    """Stands in for AIClient: streams a short reply, never blocks."""

    def __init__(self, preset):
        self.preset = preset

    def cancel(self):
        pass

    def generate_chat(self, *a, **k):
        for piece in ('Hello ', 'brave ', 'hero.'):
            yield piece


class FakeObjectivesWorker(QObject):
    """Stands in for _SummarizeWorker: records, emits nothing on its own."""

    completed = pyqtSignal(str)
    error = pyqtSignal(str)
    finished = pyqtSignal()

    started: list['FakeObjectivesWorker'] = []
    cancelled: list['FakeObjectivesWorker'] = []

    def __init__(self, client, system, user, parent=None):
        super().__init__()
        self.client = client
        self.system = system
        self.user = user
        FakeObjectivesWorker.started.append(self)

    def cancel(self):
        FakeObjectivesWorker.cancelled.append(self)

    def start(self):
        pass

    def isRunning(self):
        # A started worker is "in flight" until the test emits its result,
        # so the cancel path treats it exactly like the real QThread.
        return True

    def wait(self, ms):
        return True


@pytest.fixture
def worker_log():
    FakeObjectivesWorker.started.clear()
    FakeObjectivesWorker.cancelled.clear()
    yield FakeObjectivesWorker
    FakeObjectivesWorker.started.clear()
    FakeObjectivesWorker.cancelled.clear()


@pytest.fixture
def chat_tab(qapp, tmp_path, monkeypatch, card_data_v2, worker_log):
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
    monkeypatch.setattr(
        test_tab_module, 'for_structured_output', lambda preset: preset,
    )
    monkeypatch.setattr(
        test_tab_module, '_SummarizeWorker', FakeObjectivesWorker,
    )
    # The side-workers a completed reply spawns are out of scope here.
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


# ---- the dialog itself ----

class TestObjectivesDialog:
    def _dialog(self, qapp):
        from src.chat_sessions import new_objective_entry
        from src.ui.widgets.objectives_dialog import ObjectivesDialog

        return ObjectivesDialog([
            new_objective_entry('Find the map'),
            new_objective_entry('Hidden agenda', enabled=False),
        ])

    def test_list_shows_text_and_checkstate(self, qapp):
        dlg = self._dialog(qapp)
        assert dlg._list.count() == 2
        assert dlg._list.item(0).text() == 'Find the map'
        assert dlg._list.item(0).checkState() == Qt.CheckState.Checked
        assert dlg._list.item(1).checkState() == Qt.CheckState.Unchecked

    def test_unchecking_emits_changed(self, qapp):
        dlg = self._dialog(qapp)
        received = []
        dlg.objectives_changed.connect(received.append)
        dlg._list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert received and received[0][0]['enabled'] is False
        assert received[0][1]['enabled'] is False  # untouched

    def test_completed_entry_is_struck_through(self, qapp):
        from src.chat_sessions import new_objective_entry
        from src.ui.widgets.objectives_dialog import ObjectivesDialog

        dlg = ObjectivesDialog([
            new_objective_entry('Find the map'),
            new_objective_entry('Duel won', completed=True),
        ])
        item = dlg._list.item(1)
        assert item.text() == '✓ Duel won'
        assert item.font().strikeOut()
        # Completed entries are kept in the list, never removed.
        assert dlg._list.count() == 2

    def test_done_button_toggles_completion(self, qapp):
        dlg = self._dialog(qapp)
        received = []
        dlg.objectives_changed.connect(received.append)
        dlg._list.setCurrentRow(0)
        dlg._on_toggle_done()
        assert received[0][0]['completed'] is True
        assert dlg._list.item(0).text() == '✓ Find the map'
        # And back again: Done restores the active state.
        dlg._list.setCurrentRow(0)
        dlg._on_toggle_done()
        assert received[1][0]['completed'] is False
        assert dlg._list.item(0).text() == 'Find the map'

    def test_generate_emits_requested_count(self, qapp):
        dlg = self._dialog(qapp)
        dlg.set_count(7)
        counts = []
        dlg.generate_requested.connect(counts.append)
        dlg._on_generate()
        assert counts == [7]

    def test_auto_toggle_emits(self, qapp):
        dlg = self._dialog(qapp)
        states = []
        dlg.auto_generate_changed.connect(states.append)
        dlg._auto_check.setChecked(True)
        assert states == [True]

    def test_auto_complete_toggle_emits(self, qapp):
        dlg = self._dialog(qapp)
        states = []
        dlg.auto_complete_changed.connect(states.append)
        dlg._complete_check.setChecked(True)
        assert states == [True]

    def test_dynamic_toggle_also_enables_completion(self, qapp):
        dlg = self._dialog(qapp)
        complete_states = []
        dynamic_states = []
        dlg.auto_complete_changed.connect(complete_states.append)
        dlg.dynamic_changed.connect(dynamic_states.append)
        dlg._dynamic_check.setChecked(True)
        # Dynamic objectives act on completions, so the per-reply check
        # comes with them.
        assert dynamic_states == [True]
        assert complete_states == [True]
        assert dlg._complete_check.isChecked()

    def test_setters_update_without_emitting(self, qapp):
        dlg = self._dialog(qapp)
        auto_states = []
        complete_states = []
        dynamic_states = []
        guidance_states = []
        dlg.auto_generate_changed.connect(auto_states.append)
        dlg.auto_complete_changed.connect(complete_states.append)
        dlg.dynamic_changed.connect(dynamic_states.append)
        dlg.guidance_changed.connect(guidance_states.append)
        dlg.set_auto_generate(True)
        dlg.set_auto_complete(True)
        dlg.set_dynamic(True)
        dlg.set_count(9)
        dlg.set_guidance('{{char}} plays a supervillain')
        assert dlg._auto_check.isChecked()
        assert dlg._complete_check.isChecked()
        assert dlg._dynamic_check.isChecked()
        assert dlg.count() == 9
        assert dlg.guidance() == '{{char}} plays a supervillain'
        # Programmatic updates are silent.
        assert (
            auto_states == [] and complete_states == []
            and dynamic_states == [] and guidance_states == []
        )

    def test_guidance_edit_emits(self, qapp):
        dlg = self._dialog(qapp)
        states = []
        dlg.guidance_changed.connect(states.append)
        dlg._guidance_edit.setText('{{char}} is a supervillain')
        assert states == ['{{char}} is a supervillain']

    def test_set_generating_flips_the_button(self, qapp):
        dlg = self._dialog(qapp)
        dlg.set_generating(True)
        assert not dlg._generate_btn.isEnabled()
        assert dlg._generate_btn.text() == 'Generating...'
        dlg.set_generating(False)
        assert dlg._generate_btn.isEnabled()
        assert dlg._generate_btn.text() == 'Generate'


# ---- the Test tab wiring ----

class TestObjectivesWiring:
    def test_toolbar_button_counts_enabled_only(self, chat_tab):
        tab = chat_tab
        assert tab._objectives_btn.text() == 'Objectives'
        tab._objectives = [
            {'text': 'A', 'enabled': True},
            {'text': 'B', 'enabled': False},
        ]
        tab._update_objectives_button()
        assert tab._objectives_btn.text() == 'Objectives (1)'

    def test_dialog_toggle_persists_to_session(self, chat_tab):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._objectives = [new_objective_entry('Find the map')]
        tab._on_objectives()
        dlg = tab._objectives_dialog
        assert dlg._list.count() == 1
        dlg._list.item(0).setCheckState(Qt.CheckState.Unchecked)
        # The toggle round-trips through the owner into the session file.
        assert tab._objectives[0]['enabled'] is False
        data = tab._store.load_session(tab._current_id, tab._session_id)
        assert data['objectives'][0]['enabled'] is False
        # Reopening keeps the list in sync.
        tab._on_objectives()
        assert tab._objectives_dialog._list.count() == 1

    def test_objectives_ride_in_the_system_prompt(self, chat_tab):
        tab = chat_tab
        tab._objectives = [{'text': 'Find the lost map', 'enabled': True}]
        system = tab._assemble_system()
        assert '[Chat objectives]' in system
        assert '1. Find the lost map' in system

    def test_new_session_clears_objectives(self, chat_tab):
        tab = chat_tab
        tab._objectives = [{'text': 'Old goal', 'enabled': True}]
        tab._start_new_session()
        assert tab._objectives == []
        assert tab._objectives_btn.text() == 'Objectives'

    def test_session_load_restores_objectives(self, chat_tab):
        tab = chat_tab
        tab._objectives = [{'text': 'Saved goal', 'enabled': True}]
        tab._save_current_session()
        tab._load_session_data(tab._current_id, tab._session_id)
        assert [o['text'] for o in tab._objectives] == ['Saved goal']

    def test_completed_objectives_stay_but_leave_the_goals(self, chat_tab):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._objectives = [
            new_objective_entry('Duel won', completed=True),
            new_objective_entry('Earn trust'),
        ]
        # The button counts only the goals still being pursued.
        tab._update_objectives_button()
        assert tab._objectives_btn.text() == 'Objectives (1)'
        system = tab._assemble_system()
        assert 'already achieved' in system
        assert '- Duel won' in system
        assert '1. Earn trust' in system
        assert '2. Duel won' not in system

    def test_done_in_dialog_persists_completion(self, chat_tab):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._objectives = [new_objective_entry('Find the map')]
        tab._on_objectives()
        dlg = tab._objectives_dialog
        dlg._list.setCurrentRow(0)
        dlg._on_toggle_done()
        assert tab._objectives[0]['completed'] is True
        data = tab._store.load_session(tab._current_id, tab._session_id)
        assert data['objectives'][0]['completed'] is True

    def test_new_toggles_persist_to_test_settings(self, chat_tab):
        from src.settings_manager import load_test_settings

        tab = chat_tab
        tab._on_auto_complete_objectives_toggled(True)
        tab._on_dynamic_objectives_toggled(True)
        settings = load_test_settings()
        assert settings['objectives_auto_complete'] is True
        assert settings['objectives_dynamic'] is True

    def test_dialog_state_pushed_on_reload(self, chat_tab):
        tab = chat_tab
        tab._on_objectives()
        dlg = tab._objectives_dialog
        assert not dlg._complete_check.isChecked()
        # The toggles are persisted as they change; a reload pushes the
        # stored values back into an already-open dialog.
        tab._on_auto_complete_objectives_toggled(True)
        tab._on_dynamic_objectives_toggled(True)
        tab._reload_test_settings()
        assert dlg._complete_check.isChecked()
        assert dlg._dynamic_check.isChecked()

    def test_generate_button_starts_worker_and_persists_count(self, chat_tab, worker_log):
        from src.settings_manager import load_test_settings

        tab = chat_tab
        tab._on_generate_objectives(4)
        assert len(worker_log.started) == 1
        assert tab._objectives_worker is not None
        worker = worker_log.started[0]
        # The requested count is remembered (dialog default + auto path).
        assert load_test_settings()['objectives_count'] == 4
        assert tab._objectives_count == 4
        # The generation prompt carries the card and the count.
        assert 'Test Hero' in worker.user
        assert 'Write exactly 4 objectives' in worker.user

    def test_generate_button_busy_when_generating(self, chat_tab, worker_log):
        tab = chat_tab
        tab._on_generate_objectives(2)
        assert len(worker_log.started) == 1
        tab._on_generate_objectives(5)  # busy: silently ignored
        assert len(worker_log.started) == 1
        assert tab._objectives_count == 2  # the second request changed nothing

    def test_generated_reply_becomes_objectives(self, chat_tab, worker_log):
        tab = chat_tab
        tab._on_generate_objectives(3)
        worker = worker_log.started[0]
        worker.completed.emit(
            'Here are the objectives:\n1. Find the map\n2. Find the map\n'
            '- Earn the captain\'s trust',
        )
        pump(50)
        # Duplicates collapse; headers and numbering are stripped.
        assert [o['text'] for o in tab._objectives] == [
            'Find the map', "Earn the captain's trust",
        ]
        assert tab._objectives_worker is None
        data = tab._store.load_session(tab._current_id, tab._session_id)
        assert [o['text'] for o in data['objectives']] == [
            'Find the map', "Earn the captain's trust",
        ]
        assert tab._objectives_btn.text() == 'Objectives (2)'

    def test_generate_error_shows_popup_path(self, chat_tab, worker_log, monkeypatch):
        tab = chat_tab
        tab._on_generate_objectives(2)
        worker = worker_log.started[0]
        shown = []
        monkeypatch.setattr(
            'src.ui.test_tab.QMessageBox.critical',
            lambda *a, **k: shown.append(a),
        )
        worker.error.emit('boom\ntraceback')
        pump(50)
        assert shown  # the manual path reports the failure
        assert tab._objectives_worker is None
        assert tab._objectives == []


# ---- the auto-generate-before-first-reply path ----

class TestAutoGenerateObjectives:
    def test_first_send_defers_reply_until_objectives(self, chat_tab, worker_log):
        tab = chat_tab
        tab._auto_generate_objectives = True
        tab._input.setPlainText('hi')
        tab._on_send()

        # The user message is saved, but the reply has not started: the
        # objectives request runs first.
        assert [m['role'] for m in tab._messages] == ['assistant', 'user']
        assert len(worker_log.started) == 1
        assert tab._objectives_worker is not None
        assert not tab._send_btn.isEnabled()
        assert tab._cancel_btn.isEnabled()
        # The opening message grounds the generated objectives.
        worker = worker_log.started[0]
        assert "The user's opening message:\nhi" in worker.user

        worker.completed.emit('1. Win the duel')
        pump(300)

        assert [o['text'] for o in tab._objectives] == ['Win the duel']
        # The gated reply ran after the objectives landed.
        assert [m['role'] for m in tab._messages] == [
            'assistant', 'user', 'assistant',
        ]
        assert tab._bubbles[-1].text == 'Hello brave hero.'
        assert tab._generating is False
        assert tab._objectives_worker is None

    def test_second_message_does_not_regenerate(self, chat_tab, worker_log):
        tab = chat_tab
        tab._auto_generate_objectives = True
        tab._objectives = [{'text': 'Already have one', 'enabled': True}]
        tab._input.setPlainText('first')
        tab._on_send()
        # Existing objectives: no objectives request, straight to the reply.
        assert worker_log.started == []
        pump(300)
        assert tab._objectives == [{'text': 'Already have one', 'enabled': True}]

        tab._input.setPlainText('second')
        tab._on_send()
        pump(300)
        # Not the first message any more.
        assert worker_log.started == []

    def test_objectives_error_still_replies(self, chat_tab, worker_log):
        tab = chat_tab
        tab._auto_generate_objectives = True
        tab._input.setPlainText('hi')
        tab._on_send()
        worker = worker_log.started[0]

        worker.error.emit('boom\ntraceback')
        pump(300)

        assert tab._objectives == []
        # A failed objectives request must not stall the chat.
        assert [m['role'] for m in tab._messages] == [
            'assistant', 'user', 'assistant',
        ]
        assert tab._generating is False

    def test_cancel_during_objectives_generation(self, chat_tab, worker_log):
        tab = chat_tab
        tab._auto_generate_objectives = True
        tab._input.setPlainText('hi')
        tab._on_send()
        worker = worker_log.started[0]

        tab._on_cancel()
        pump(100)

        assert worker in worker_log.cancelled
        assert tab._objectives_worker is None
        assert tab._send_btn.isEnabled()
        assert not tab._cancel_btn.isEnabled()
        # No reply was generated and none starts by itself.
        assert [m['role'] for m in tab._messages] == ['assistant', 'user']
        pump(200)
        assert [m['role'] for m in tab._messages] == ['assistant', 'user']
        assert tab._generating is False

    def test_is_generating_covers_objectives_worker(self, chat_tab, worker_log):
        tab = chat_tab
        tab._auto_generate_objectives = True
        tab._input.setPlainText('hi')
        tab._on_send()
        assert tab._is_generating() is True
        worker = worker_log.started[0]
        worker.completed.emit('1. Goal')
        pump(300)
        assert tab._is_generating() is False


# ---- the per-reply completion check ----

class TestObjectivesCompletionCheck:
    def _send_and_reply(self, tab):
        tab._input.setPlainText('hi')
        tab._on_send()
        pump(300)

    def test_reply_triggers_status_check(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._auto_complete_objectives = True
        tab._objectives = [
            new_objective_entry('Win the duel'),
            new_objective_entry('Keep the secret'),
        ]
        self._send_and_reply(tab)

        # The reply landed; one status-check request ran after it.
        assert [m['role'] for m in tab._messages] == [
            'assistant', 'user', 'assistant',
        ]
        assert len(worker_log.started) == 1
        worker = worker_log.started[0]
        assert '1. Win the duel' in worker.user
        assert '2. Keep the secret' in worker.user
        assert 'Recent conversation:' in worker.user
        # The objectives-generation prompt, not this one.
        assert 'Write exactly' not in worker.user

        worker.completed.emit('COMPLETED: 1')
        pump(50)

        # The first objective is completed in place, never removed.
        assert [o['text'] for o in tab._objectives] == [
            'Win the duel', 'Keep the secret',
        ]
        assert tab._objectives[0]['completed'] is True
        assert tab._objectives[1]['completed'] is False
        assert tab._obj_status_worker is None
        data = tab._store.load_session(tab._current_id, tab._session_id)
        assert data['objectives'][0]['completed'] is True
        # The button counts only the goal still being pursued, and the
        # prompt moves the finished one to the achieved section.
        assert tab._objectives_btn.text() == 'Objectives (1)'
        system = tab._assemble_system()
        assert '1. Keep the secret' in system
        assert 'already achieved' in system

    def test_numbers_map_onto_active_objectives_only(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._auto_complete_objectives = True
        tab._objectives = [
            new_objective_entry('Duel won', completed=True),
            new_objective_entry('Earn trust'),
            new_objective_entry('Find the map'),
        ]
        self._send_and_reply(tab)
        worker = worker_log.started[0]
        # Completed entries are not assessed again; the numbering is
        # gapless over the active ones.
        assert 'Duel won' not in worker.user
        assert '1. Earn trust' in worker.user
        assert '2. Find the map' in worker.user

        worker.completed.emit('COMPLETED: 2')
        pump(50)

        assert tab._objectives[0]['completed'] is True
        assert tab._objectives[1]['completed'] is False
        assert tab._objectives[2]['completed'] is True

    def test_none_reply_changes_nothing(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._auto_complete_objectives = True
        tab._objectives = [
            new_objective_entry('Win the duel'),
            new_objective_entry('Keep the secret'),
        ]
        tab._update_objectives_button()
        self._send_and_reply(tab)
        worker_log.started[0].completed.emit('NONE')
        pump(50)
        assert all(o['completed'] is False for o in tab._objectives)
        assert tab._objectives_btn.text() == 'Objectives (2)'

    def test_out_of_range_numbers_are_ignored(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._auto_complete_objectives = True
        tab._objectives = [new_objective_entry('Win the duel')]
        self._send_and_reply(tab)
        worker_log.started[0].completed.emit('COMPLETED: 7')
        pump(50)
        assert tab._objectives[0]['completed'] is False

    def test_no_check_without_the_toggle(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._objectives = [new_objective_entry('Win the duel')]
        self._send_and_reply(tab)
        assert worker_log.started == []

    def test_status_error_is_quiet(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._auto_complete_objectives = True
        tab._objectives = [new_objective_entry('Win the duel')]
        self._send_and_reply(tab)
        worker_log.started[0].error.emit('boom\ntraceback')
        pump(50)
        # A failed check must not stall or disturb the chat; the next
        # reply simply checks again.
        assert tab._obj_status_worker is None
        assert tab._objectives[0]['completed'] is False
        assert tab._generating is False


# ---- dynamic objectives ----

class TestDynamicObjectives:
    def _send_and_reply(self, tab):
        tab._input.setPlainText('hi')
        tab._on_send()
        pump(300)

    def test_completion_refills_the_list(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._auto_complete_objectives = True
        tab._dynamic_objectives = True
        tab._objectives_count = 2
        tab._objectives = [
            new_objective_entry('Win the duel'),
            new_objective_entry('Keep the secret'),
        ]
        self._send_and_reply(tab)
        status = worker_log.started[0]
        status.completed.emit('COMPLETED: 1\nCOMPLETED: 2')

        # The completion handler runs synchronously: both objectives are
        # done and the top-up request is already in flight.
        assert len(worker_log.started) == 2
        assert all(o['completed'] for o in tab._objectives)
        gen = worker_log.started[1]
        assert 'Write exactly 2 objectives' in gen.user
        # Grounded in the objectives the chat already has (completed ones
        # flagged) and the recent conversation, so replacements follow
        # the chat instead of restarting it.
        assert 'Win the duel (completed)' in gen.user
        assert 'Keep the secret (completed)' in gen.user
        assert 'Recent conversation:' in gen.user

        gen.completed.emit('1. Find the treasure\n2. Uncover the betrayal')
        pump(50)

        assert [o['text'] for o in tab._objectives] == [
            'Win the duel', 'Keep the secret',
            'Find the treasure', 'Uncover the betrayal',
        ]
        assert tab._objectives[2]['source'] == 'dynamic'
        assert tab._objectives[2]['completed'] is False
        assert tab._objectives_btn.text() == 'Objectives (2)'
        data = tab._store.load_session(tab._current_id, tab._session_id)
        assert [o['text'] for o in data['objectives']] == [
            'Win the duel', 'Keep the secret',
            'Find the treasure', 'Uncover the betrayal',
        ]

    def test_dynamic_alone_implies_the_check(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._dynamic_objectives = True
        tab._objectives_count = 2
        tab._objectives = [
            new_objective_entry('Win the duel'),
            new_objective_entry('Keep the secret'),
        ]
        self._send_and_reply(tab)
        assert len(worker_log.started) == 1
        assert 'Which objectives are completed?' in worker_log.started[0].user

    def test_no_refill_when_list_is_full(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._dynamic_objectives = True
        tab._objectives_count = 2
        tab._objectives = [
            new_objective_entry('Win the duel'),
            new_objective_entry('Keep the secret'),
        ]
        self._send_and_reply(tab)
        worker_log.started[0].completed.emit('NONE')
        # The active list is still at its target: no top-up request.
        assert len(worker_log.started) == 1

    def test_empty_list_refills_without_a_check(self, chat_tab, worker_log):
        tab = chat_tab
        tab._dynamic_objectives = True
        tab._objectives_count = 2
        self._send_and_reply(tab)
        # No active objectives: the status check is skipped and the list
        # is topped up directly.
        assert len(worker_log.started) == 1
        gen = worker_log.started[0]
        assert 'Write exactly 2 objectives' in gen.user
        assert 'Recent conversation:' in gen.user

    def test_status_error_still_refills(self, chat_tab, worker_log):
        from src.chat_sessions import new_objective_entry

        tab = chat_tab
        tab._dynamic_objectives = True
        tab._objectives_count = 2
        tab._objectives = [new_objective_entry('Win the duel')]
        self._send_and_reply(tab)
        worker_log.started[0].error.emit('boom\ntraceback')
        # The check failed, but the shortfall is still refilled.
        assert len(worker_log.started) == 2
        assert 'Write exactly 1 objectives' in worker_log.started[1].user
