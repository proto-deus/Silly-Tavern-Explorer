"""Chat-window UI: export format picking, the Chats dialog, and the Context tabs."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QPushButton

from src.card_models import CharacterCard
from src.chat_builder import build_context_plan
from src.ui.test_tab import _SessionsDialog, _resolve_export_format
from src.ui.widgets.context_inspector_dialog import ContextInspectorDialog


class TestResolveExportFormat:
    def test_adds_filter_extension_when_missing(self):
        path, fmt = _resolve_export_format(r'C:/chats/hero', 'Text (*.txt)')
        assert path.endswith('hero.txt')
        assert fmt == 'txt'

    def test_json_filter(self):
        path, fmt = _resolve_export_format(r'C:/chats/hero', 'JSON (*.json)')
        assert path.endswith('hero.json')
        assert fmt == 'json'

    def test_jsonl_filter(self):
        path, fmt = _resolve_export_format(r'C:/chats/hero', 'SillyTavern chat (*.jsonl)')
        assert path.endswith('hero.jsonl')
        assert fmt == 'jsonl'

    def test_known_suffix_is_replaced_by_the_chosen_format(self):
        path, fmt = _resolve_export_format(r'C:/chats/hero.json', 'Text (*.txt)')
        assert path.endswith('hero.txt')
        assert fmt == 'txt'

    def test_unknown_suffix_is_kept(self):
        path, fmt = _resolve_export_format(r'C:/chats/hero.chat', 'JSON (*.json)')
        assert path.endswith('hero.chat')
        assert fmt == 'json'

    def test_unmatched_filter_defaults_to_text(self):
        path, fmt = _resolve_export_format(r'C:/chats/hero', 'Whatever')
        assert path.endswith('hero.txt')
        assert fmt == 'txt'


@pytest.fixture
def sessions():
    return [
        {
            'id': 's1', 'title': 'First', 'message_count': 2,
            'created_at': '2024-01-01T10:00:00', 'updated_at': '2024-01-01T10:00:00',
        },
        {
            'id': 's2', 'title': 'Second', 'message_count': 5,
            'created_at': '2024-01-02T10:00:00', 'updated_at': '2024-01-02T10:00:00',
        },
    ]


class TestSessionsDialog:
    def test_title_says_chats(self, qapp, sessions):
        dlg = _SessionsDialog(sessions)
        assert dlg.windowTitle() == 'Chats'
        dlg.deleteLater()

    def test_export_sits_between_load_and_delete(self, qapp, sessions):
        dlg = _SessionsDialog(sessions)
        row = None
        for i in range(dlg.layout().count()):
            item = dlg.layout().itemAt(i)
            if item.layout() is not None and item.layout().indexOf(dlg._load_btn) != -1:
                row = item.layout()
        assert row is not None
        order = [row.itemAt(i).widget() for i in range(row.count()) if row.itemAt(i).widget()]
        names = [w.text() for w in order if isinstance(w, QPushButton)]
        assert names.index('Export') == names.index('Load') + 1
        assert names.index('Delete') == names.index('Export') + 1
        dlg.deleteLater()

    def test_action_buttons_are_plain_push_buttons(self, qapp, sessions):
        dlg = _SessionsDialog(sessions)
        for btn in (dlg._load_btn, dlg._export_btn, dlg._delete_btn, dlg._import_btn):
            assert type(btn) is QPushButton
        dlg.deleteLater()

    def test_export_emits_selected_id(self, qapp, sessions):
        dlg = _SessionsDialog(sessions)
        dlg._list.setCurrentRow(1)
        got: list[str] = []
        dlg.export_requested.connect(got.append)
        dlg._export_btn.click()
        assert got == ['s2']
        dlg.deleteLater()

    def test_import_emits_signal(self, qapp, sessions):
        dlg = _SessionsDialog(sessions)
        got: list[int] = []
        dlg.import_requested.connect(lambda: got.append(1))
        dlg._import_btn.click()
        assert got == [1]
        dlg.deleteLater()

    def test_empty_list_disables_selection_actions_only(self, qapp):
        dlg = _SessionsDialog([])
        assert not dlg._load_btn.isEnabled()
        assert not dlg._export_btn.isEnabled()
        assert not dlg._delete_btn.isEnabled()
        assert dlg._import_btn.isEnabled()
        dlg.deleteLater()

    def test_delete_disables_when_the_list_empties(self, qapp, sessions):
        dlg = _SessionsDialog(sessions)
        dlg._list.setCurrentRow(0)
        dlg._list.takeItem(0)
        dlg._list.takeItem(0)
        dlg._sync_buttons()
        assert not dlg._export_btn.isEnabled()
        dlg.deleteLater()


def _preview(card: CharacterCard | None = None, jailbreak: str = ''):
    from src.prompt_preview import PreviewBlock, PromptPreview
    card = card or CharacterCard(name='Hero', description='A hero.')
    return PromptPreview(
        blocks=[PreviewBlock('System prompt', 'You are Hero.', 13, 'system')],
        total_tokens=13,
        context_limit=1000,
        system_text='You are Hero.',
        messages=[{'role': 'system', 'content': 'You are Hero.'}],
    )


class TestContextDialogTabs:
    def test_has_three_tabs(self, qapp):
        dlg = ContextInspectorDialog(_preview())
        assert [dlg._tabs.tabText(i) for i in range(3)] == [
            'Prompt', "Author's Note", 'Jailbreak',
        ]
        dlg.deleteLater()

    def test_editors_round_trip_the_opening_values(self, qapp):
        dlg = ContextInspectorDialog(
            _preview(),
            author_note={'text': 'Keep it slow', 'depth': 3, 'role': 'user'},
            jailbreak='Stay in character.',
        )
        assert dlg.author_note() == {'text': 'Keep it slow', 'depth': 3, 'role': 'user'}
        assert dlg.jailbreak() == 'Stay in character.'
        dlg.deleteLater()

    def test_tab_titles_mark_set_values(self, qapp):
        dlg = ContextInspectorDialog(_preview())
        assert dlg._tabs.tabText(1) == "Author's Note"
        assert dlg._tabs.tabText(2) == 'Jailbreak'
        dlg._tabs.widget(1)._text.setPlainText('Note!')
        assert dlg._tabs.tabText(1) == "Author's Note*"
        dlg._tabs.widget(2)  # jailbreak page
        dlg._jailbreak_edit.setPlainText('JB!')
        assert dlg._tabs.tabText(2) == 'Jailbreak*'
        dlg.deleteLater()

    def test_preview_factory_refreshes_the_prompt_tab(self, qapp):
        calls: list[tuple[dict, str]] = []
        rebuilt = _preview(CharacterCard(name='Rebuilt', description='x'))

        def factory(note: dict, jailbreak: str):
            calls.append((note, jailbreak))
            return rebuilt

        dlg = ContextInspectorDialog(
            _preview(), author_note={'text': 'N', 'depth': 1, 'role': 'system'},
            jailbreak='J', preview_factory=factory,
        )
        dlg._tabs.setCurrentIndex(1)
        dlg._tabs.setCurrentIndex(0)
        assert calls == [({'text': 'N', 'depth': 1, 'role': 'system'}, 'J')]
        assert dlg.preview() is rebuilt
        dlg.deleteLater()


class TestStreamBubbleLifetime:
    """Regression: cancelling a generation left the streaming placeholder
    on screen (one more bubble than messages) until a later rebuild."""

    @pytest.fixture
    def chat_tab(self, qapp, tmp_path, monkeypatch):
        from src.database import LibraryDatabase
        from src.settings_manager import save_provider_models
        from src.ui.test_tab import TestTab
        from tests.test_settings_manager import _FakeSettings

        fake = _FakeSettings({
            'api/active_provider': 'LM Studio',
            'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
            'api/providers/LM Studio/model': 'model-b',
        })
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        save_provider_models(
            'LM Studio', ['model-a'], 'http://localhost:1234/v1',
        )
        db = LibraryDatabase(str(tmp_path / 'lib.db'))
        t = TestTab(db)
        yield t
        t._sampling_save_timer.stop()
        t.deleteLater()

    def test_finish_generation_drops_the_stream_bubble(self, chat_tab):
        tab = chat_tab
        tab._messages.append({'role': 'user', 'content': 'hi', 'ts': 't'})
        tab._render_history()
        before = tab._bubble_layout.count()

        # Simulate the streaming placeholder _start_generation creates.
        tab._stream_bubble = tab._add_bubble(len(tab._messages), {
            'role': 'assistant', 'content': '',
        })
        assert tab._bubble_layout.count() == before + 1

        tab._finish_generation()

        assert tab._stream_bubble is None
        assert tab._bubble_layout.count() == before
        assert len(tab._bubbles) == len(tab._messages)

    def test_finish_generation_without_stream_is_a_noop(self, chat_tab):
        tab = chat_tab
        tab._messages.append({'role': 'user', 'content': 'hi', 'ts': 't'})
        tab._render_history()
        before = tab._bubble_layout.count()
        tab._finish_generation()
        assert tab._bubble_layout.count() == before
