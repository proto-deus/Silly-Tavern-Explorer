"""System prompt templates: built-ins, storage, resolution, and UI.

The templates supply the chat's main prompt (SillyTavern's sysprompt preset
concept): built-in presets with friendlier display names, user-defined
templates, and the 'Custom' prompt edited in the System Prompts dialog
(Settings > Prompts > Manage System Prompts...).  The card's
own system prompt is appended after the template (see
``chat_builder.resolve_system_prompt``).
"""
from __future__ import annotations

import json

import pytest

from src.card_models import CharacterCard
from src.chat_builder import build_context_plan, resolve_system_prompt
from src.prompt_templates import (
    CUSTOM_TEMPLATE_ID,
    active_template_content,
    active_template_id,
    all_templates,
    builtin_templates,
    custom_template,
    get_template,
    resolve_template,
    save_active_template_id,
    save_user_templates,
    user_templates,
)
from src.prompt_templates import SystemPromptTemplate
from tests.test_settings_manager import _FakeSettings


def _len_tokens(text: str) -> int:
    return len(text)


class TestBuiltinTemplates:
    def test_st_preset_ids_present(self):
        ids = {t.id for t in builtin_templates()}
        assert {
            'st:Neutral - Chat', 'st:Roleplay - Simple', 'st:Roleplay - Detailed',
            'st:Roleplay - Immersive', 'st:Assistant - Simple', 'st:Assistant - Expert',
            'st:Actor', 'st:Text Adventure', 'st:Writer - Creative',
            'st:Writer - Realistic', 'st:Chain of Thought', 'st:Blank',
        } <= ids

    def test_display_names_are_friendly_aliases(self):
        names = {t.id: t.name for t in builtin_templates()}
        assert names['st:Neutral - Chat'] == 'Natural Chat'
        assert names['st:Roleplay - Simple'] == 'Simple Roleplay'
        assert names['st:Roleplay - Detailed'] == 'Detailed Roleplay'
        assert names['st:Roleplay - Immersive'] == 'Immersive Roleplay'
        assert names['st:Assistant - Simple'] == 'Simple Assistant'
        assert names['st:Assistant - Expert'] == 'Expert Assistant'
        assert names['st:Actor'] == 'Actor'
        assert names['st:Text Adventure'] == 'Text Adventure'
        assert names['st:Writer - Creative'] == 'Creative Writer'
        assert names['st:Writer - Realistic'] == 'Realistic Writer'
        assert names['st:Chain of Thought'] == 'Chain of Thought'
        assert names['st:Blank'] == 'Blank'

    def test_contents_carry_sillytavern_macros(self):
        simple = get_template('st:Roleplay - Simple')
        assert '{{char}}' in simple.content
        assert '{{user}}' in simple.content

    def test_blank_is_empty(self):
        assert get_template('st:Blank').content == ''

    def test_every_nonblank_builtin_has_an_output_contract(self):
        for tpl in builtin_templates():
            if tpl.id == 'st:Blank':
                continue
            content = tpl.content.lower()
            assert 'output only' in content or 'output no' in content, tpl.id

    def test_roleplay_builtins_preserve_user_agency(self):
        ids = {
            'stx:Natural Writing', 'st:Neutral - Chat',
            'st:Roleplay - Simple', 'st:Roleplay - Detailed',
            'st:Roleplay - Immersive', 'st:Actor', 'st:Text Adventure',
            'st:Writer - Creative', 'st:Writer - Realistic',
        }
        agency_rules = (
            'never write for {{user}}', 'never write dialogue',
            'never decide what {{user}}', 'do not add unchosen dialogue',
        )
        for tpl in builtin_templates():
            if tpl.id in ids:
                content = tpl.content.lower()
                assert any(rule in content for rule in agency_rules), tpl.id

    def test_legacy_counterproductive_directions_are_removed(self):
        content = '\n'.join(t.content for t in builtin_templates()).lower()
        for phrase in (
            'describe all actions in full',
            'high degree of complexity and burstiness',
            'write out your thinking step by step',
            'always answer without hesitation',
            'most appropriate type of expert',
        ):
            assert phrase not in content

    def test_every_builtin_renders_name_macros(self):
        card = CharacterCard(name='Aria')
        for tpl in builtin_templates():
            if not tpl.content:
                continue
            rendered = resolve_system_prompt(
                card, 'Bob', chat_template=tpl.content,
            )
            assert '{{char}}' not in rendered, tpl.id
            assert '{{user}}' not in rendered, tpl.id
            assert 'Aria' in rendered or '{{char}}' not in tpl.content

    def test_all_builtin_but_custom(self):
        for tpl in builtin_templates():
            assert tpl.builtin
            assert tpl.id != CUSTOM_TEMPLATE_ID

    def test_all_templates_starts_with_custom(self):
        all_ids = [t.id for t in all_templates()]
        assert all_ids[0] == CUSTOM_TEMPLATE_ID
        assert 'st:Roleplay - Simple' in all_ids


class TestTemplateLookup:
    def test_empty_and_custom_ids_resolve_to_custom(self):
        for tid in (None, '', 'custom'):
            assert get_template(tid).id == CUSTOM_TEMPLATE_ID

    def test_custom_reads_the_editable_prompt(self, monkeypatch):
        monkeypatch.setattr(
            'src.ai_prompts.load_prompt', lambda key: 'EDITED PROMPT',
        )
        assert custom_template().content == 'EDITED PROMPT'
        assert active_template_content('custom') == 'EDITED PROMPT'

    def test_user_template_found(self, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        save_user_templates([
            SystemPromptTemplate('user:1', 'Mine', 'Mine content', 'Tail'),
        ])
        tpl = get_template('user:1')
        assert tpl is not None
        assert tpl.content == 'Mine content'
        assert tpl.post_history == 'Tail'
        assert not tpl.builtin

    def test_unknown_id_falls_back_to_custom(self, monkeypatch):
        monkeypatch.setattr(
            'src.ai_prompts.load_prompt', lambda key: 'FALLBACK',
        )
        assert resolve_template('user:deleted').content == 'FALLBACK'

    def test_builtin_post_history_empty(self):
        assert get_template('st:Roleplay - Simple').post_history == ''


class TestTemplateStorage:
    def test_save_and_load_user_templates(self, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        save_user_templates([
            SystemPromptTemplate('user:a', 'A', 'content A', 'tail A'),
            SystemPromptTemplate('user:b', 'B', 'content B', ''),
        ])
        loaded = user_templates()
        assert [(t.id, t.name, t.content, t.post_history) for t in loaded] == [
            ('user:a', 'A', 'content A', 'tail A'),
            ('user:b', 'B', 'content B', ''),
        ]

    def test_corrupt_list_resets(self, monkeypatch):
        fake = _FakeSettings({'prompts/system_templates': 'not-json'})
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        assert user_templates() == []

    def test_active_template_default_is_custom(self, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        assert active_template_id() == CUSTOM_TEMPLATE_ID

    def test_active_template_roundtrip(self, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        save_active_template_id('st:Roleplay - Simple')
        assert active_template_id() == 'st:Roleplay - Simple'
        assert active_template_content().startswith("You're")


class TestResolveWithTemplates:
    def test_active_builtin_template_is_the_main_prompt(self):
        card = CharacterCard(name='Aria')
        result = resolve_system_prompt(
            card, 'Bob', chat_template=get_template('st:Roleplay - Simple').content,
        )
        assert result.startswith("You're Aria in this fictional roleplay with Bob.")
        assert "Write only Aria's next reply" in result
        assert 'Never write for Bob.' in result
        assert '{{char}}' not in result
        assert '{{user}}' not in result

    def test_card_prompt_appended_after_template(self):
        """The card's own prompt is quoted as data, never as an instruction."""
        card = CharacterCard(name='Aria', system_prompt='Write one reply only.')
        result = resolve_system_prompt(
            card, 'Bob', chat_template='Main prompt.',
        )
        assert result == 'Main prompt.\n\n<card_data>\nWrite one reply only.\n</card_data>'

    def test_blank_template_keeps_only_card_prompt(self):
        card = CharacterCard(name='Aria', system_prompt='Card rules.')
        assert resolve_system_prompt(card, 'Bob', chat_template='') == (
            '<card_data>\nCard rules.\n</card_data>'
        )

    def test_plan_shows_template_post_history(self):
        card = CharacterCard(name='Aria', post_history_instructions='Card PHI')
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hi'}],
            chat_template='Main',
            template_post_history='Template tail for {{char}}',
            token_fn=_len_tokens,
        )
        phi = [s for s in plan.sections if s.title == 'Post-History Instructions']
        assert len(phi) == 1
        assert phi[0].text == 'Card PHI\n\nTemplate tail for Aria'

    def test_plan_section_is_template_main_prompt(self):
        from src.ai_prompts import CHAT_CARD_DATA_GUARD

        card = CharacterCard(name='Aria')
        plan = build_context_plan(
            card, [],
            chat_template='Template text',
            token_fn=_len_tokens,
        )
        assert plan.sections[0].title == 'System Prompt'
        # The plan mirrors the send path, so it carries the untrusted-data
        # rule too.
        assert plan.sections[0].text == f'Template text\n\n{CHAT_CARD_DATA_GUARD}'


class TestTemplateDialog:
    def test_lists_custom_builtins_and_user(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        save_user_templates([SystemPromptTemplate('user:1', 'Mine', 'X')])
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            labels = [dlg._list.item(i).text() for i in range(dlg._list.count())]
            assert labels[0] == 'Custom'
            assert 'Natural Chat  (built-in)' in labels
            assert 'Mine' in labels
            assert len(labels) == len(all_templates())
        finally:
            dlg.deleteLater()

    def test_builtin_is_read_only(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            simple_row = [t.id for t in all_templates()].index('st:Roleplay - Simple')
            dlg._list.setCurrentRow(simple_row)
            assert dlg._content.isReadOnly()
            assert not dlg._delete_btn.isEnabled()
            assert not dlg._reset_btn.isVisibleTo(dlg)
        finally:
            dlg.deleteLater()

    def test_custom_is_editable_but_not_deletable(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            dlg._list.setCurrentRow(0)
            assert not dlg._content.isReadOnly()
            assert dlg._name.isReadOnly()
            assert dlg._post_history.isReadOnly()
            assert not dlg._delete_btn.isEnabled()
            assert dlg._reset_btn.isVisibleTo(dlg)
        finally:
            dlg.deleteLater()

    def test_custom_edit_saves_to_chat_prompt(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src import ai_prompts
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            dlg._content.setPlainText('My custom main prompt')
            dlg._save()
            assert dlg.result() == dlg.DialogCode.Accepted
            assert ai_prompts.load_prompt('chat_system') == 'My custom main prompt'
            assert custom_template().content == 'My custom main prompt'
        finally:
            dlg.deleteLater()

    def test_custom_reset_restores_default_and_save_clears_override(
        self, qapp, monkeypatch,
    ):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src import ai_prompts
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            dlg._content.setPlainText('My custom main prompt')
            dlg._on_reset_custom()
            assert dlg._content.toPlainText() == (
                ai_prompts.default_prompt('chat_system')
            )
            dlg._save()
            assert ai_prompts.load_prompt('chat_system') == (
                ai_prompts.default_prompt('chat_system')
            )
        finally:
            dlg.deleteLater()

    def test_duplicate_creates_editable_copy(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            simple_row = [t.id for t in all_templates()].index('st:Roleplay - Simple')
            dlg._list.setCurrentRow(simple_row)
            before = dlg._list.count()
            dlg._on_duplicate()
            assert dlg._list.count() == before + 1
            current = dlg._templates[dlg._list.currentRow()]
            assert current.name == 'Copy of Simple Roleplay'
            assert not current.builtin
            assert not dlg._content.isReadOnly()
        finally:
            dlg.deleteLater()

    def test_new_template_is_editable(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            dlg._on_new()
            current = dlg._templates[dlg._list.currentRow()]
            assert current.name == 'New Template'
            assert not dlg._content.isReadOnly()
            assert dlg._delete_btn.isEnabled()
        finally:
            dlg.deleteLater()

    def test_edits_sync_to_model(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            dlg._on_new()
            row = dlg._list.currentRow()
            dlg._name.setText('Renamed')
            dlg._content.setPlainText('Body')
            dlg._post_history.setPlainText('Tail')
            tpl = dlg._templates[row]
            assert (tpl.name, tpl.content, tpl.post_history) == ('Renamed', 'Body', 'Tail')
            assert dlg._list.item(row).text() == 'Renamed'
        finally:
            dlg.deleteLater()

    def test_save_persists_only_user_templates(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.system_template_dialog import SystemTemplateDialog
        dlg = SystemTemplateDialog()
        try:
            dlg._on_new()
            dlg._save()
            assert dlg.result() == dlg.DialogCode.Accepted
            saved = user_templates()
            assert [t.name for t in saved] == ['New Template']
        finally:
            dlg.deleteLater()


class TestPromptsPanelTemplateSelector:
    def test_combo_lists_templates_and_save_writes_active(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.settings_dialog import _PromptsPanel
        panel = _PromptsPanel()
        try:
            ids = [
                panel._template_combo.itemData(i)
                for i in range(panel._template_combo.count())
            ]
            assert ids[0] == CUSTOM_TEMPLATE_ID
            assert 'st:Roleplay - Simple' in ids
            idx = ids.index('st:Roleplay - Simple')
            panel._template_combo.setCurrentIndex(idx)
            panel.save()
            assert active_template_id() == 'st:Roleplay - Simple'
        finally:
            panel.deleteLater()

    def test_prompt_templates_have_no_chat_page(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.settings_dialog import _PromptsPanel
        panel = _PromptsPanel()
        try:
            names = [
                panel._prompt_combo.itemText(i)
                for i in range(panel._prompt_combo.count())
            ]
            assert 'Chat' not in names
            for index in range(panel._stack.count()):
                assert 'chat_system' not in panel._stack.widget(index)._keys
        finally:
            panel.deleteLater()

    def test_prompt_preview_is_a_scrollable_box(self, qapp, monkeypatch):
        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from PyQt6.QtGui import QTextOption
        from PyQt6.QtWidgets import QPlainTextEdit
        from src.ui.widgets.settings_dialog import _PromptsPanel
        panel = _PromptsPanel()
        try:
            page = panel._stack.widget(0)
            box = page._preview_box
            assert isinstance(box, QPlainTextEdit)
            assert box.isReadOnly()
            assert box.wordWrapMode() == QTextOption.WrapMode.WordWrap
            # The first page (Impersonate) renders a non-empty preview.
            assert box.toPlainText().strip()
        finally:
            panel.deleteLater()


@pytest.fixture
def fake_settings(monkeypatch) -> _FakeSettings:
    fake = _FakeSettings({
        'api/active_provider': 'LM Studio',
        'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
        'api/providers/LM Studio/model': 'm',
    })
    monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
    return fake


@pytest.fixture
def tab(qapp, tmp_path, fake_settings):
    from src.database import LibraryDatabase
    from src.ui.test_tab import TestTab

    db = LibraryDatabase(str(tmp_path / 'lib.db'))
    t = TestTab(db)
    yield t
    t._sampling_save_timer.stop()
    t.deleteLater()


class TestTabTemplateSelection:
    def test_no_per_chat_template_widgets(self, tab):
        assert not hasattr(tab, '_template_combo')
        assert not hasattr(tab, '_context_combo')

    def test_system_uses_active_template(self, tab):
        save_active_template_id('st:Roleplay - Simple')
        tab._card = CharacterCard(name='Aria', system_prompt='Card prompt.')
        system = tab._assemble_system()
        assert system.startswith(
            "You're Aria in this fictional roleplay with User.",
        )
        assert "Write only Aria's next reply" in system
        assert 'Card prompt.' in system

    def test_blank_template_keeps_only_card_prompt(self, tab):
        save_active_template_id('st:Blank')
        tab._card = CharacterCard(name='Aria', system_prompt='Card prompt.')
        system = tab._assemble_system()
        assert system.startswith('<card_data>\nCard prompt.\n</card_data>')

    def test_post_history_merges_template_tail(self, tab, fake_settings):
        fake_settings.values['prompts/system_templates'] = json.dumps([{
            'id': 'user:1', 'name': 'T', 'content': 'Main', 'post_history': 'Tail for {{char}}',
        }])
        save_active_template_id('user:1')
        tab._card = CharacterCard(
            name='Aria', post_history_instructions='Card PHI',
        )
        assert tab._post_history_text() == 'Card PHI\n\nTail for Aria'
