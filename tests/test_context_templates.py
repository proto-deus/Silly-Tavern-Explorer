"""Context templates: builtins, storage, rendering, and chat-builder wiring."""

from __future__ import annotations

import pytest

from src.context_templates import (
    DEFAULT_CONTEXT_TEMPLATE_ID,
    ContextTemplate,
    all_templates,
    builtin_templates,
    default_template,
    name_prefixes,
    render_block,
    render_jailbreak,
    render_main,
    render_post_history,
    resolve_template,
    save_user_templates,
    user_templates,
)
from src.settings_manager import (
    load_active_context_template,
    save_active_context_template,
)


class TestBuiltinTemplates:
    def test_default_is_first_and_identity(self):
        assert all_templates()[0].id == DEFAULT_CONTEXT_TEMPLATE_ID
        tpl = default_template()
        assert tpl.builtin
        assert tpl.block_format == '[{title}]\n{body}'
        assert tpl.names_behavior == 'none'
        assert render_block(tpl, 'Description', 'A hero.') == '[Description]\nA hero.'
        assert render_main(tpl, 'Main.') == 'Main.'

    def test_builtin_ids_unique_and_read_only(self):
        ids = [t.id for t in builtin_templates()]
        assert len(ids) == len(set(ids))
        assert all(t.builtin for t in builtin_templates())
        assert all(not t.id.startswith('user:') for t in builtin_templates())

    def test_many_presets_offered(self):
        assert len(builtin_templates()) >= 10

    def test_every_builtin_renders(self):
        for tpl in builtin_templates():
            block = render_block(tpl, 'Description', 'BODY')
            assert 'BODY' in block
            assert name_prefixes(tpl, 'Bob', 'Aria') is not None or (
                tpl.names_behavior == 'none'
            )


class TestTemplateLookup:
    def test_empty_and_default_ids_resolve_to_default(self):
        for tid in (None, '', DEFAULT_CONTEXT_TEMPLATE_ID):
            assert resolve_template(tid).id == DEFAULT_CONTEXT_TEMPLATE_ID

    def test_stale_id_falls_back_to_default(self):
        assert resolve_template('user:gone').id == DEFAULT_CONTEXT_TEMPLATE_ID

    def test_user_template_roundtrip(self):
        save_user_templates([
            ContextTemplate(id='user:1', name='Mine', names_behavior='both'),
        ])
        assert [t.name for t in user_templates()] == ['Mine']
        assert resolve_template('user:1').names_behavior == 'both'


class TestTemplateStorage:
    def test_save_load_preserves_fields(self):
        tpl = ContextTemplate(
            id='user:2', name='Kept', block_format='## {title}\n{body}',
            names_behavior='char', example_separator='***',
        )
        save_user_templates([tpl, default_template()])
        loaded = user_templates()
        assert [t.id for t in loaded] == ['user:2']  # builtins never stored
        kept = loaded[0]
        assert (kept.name, kept.block_format, kept.names_behavior) == (
            'Kept', '## {title}\n{body}', 'char',
        )
        assert kept.example_separator == '***'

    def test_corrupt_json_resets(self, monkeypatch):
        from tests.test_settings_manager import _FakeSettings

        fake = _FakeSettings({'prompts/context_templates': '{not json'})
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        assert user_templates() == []

    def test_active_id_default_and_roundtrip(self):
        assert load_active_context_template() == DEFAULT_CONTEXT_TEMPLATE_ID
        save_active_context_template('user:2')
        assert load_active_context_template() == 'user:2'


class TestRenderingHelpers:
    def test_malformed_format_falls_back(self):
        tpl = ContextTemplate(id='x', name='X', block_format='{nope}')
        assert 'BODY' in render_block(tpl, 'T', 'BODY')

    def test_post_history_and_jailbreak_wrapping(self):
        tpl = ContextTemplate(
            id='x', name='X',
            post_history_format='### PHI\n{body}',
            jailbreak_format='[JB] {body}',
        )
        assert render_post_history(tpl, 'tail') == '### PHI\ntail'
        assert render_jailbreak(tpl, 'stay') == '[JB] stay'
        assert render_post_history(None, 'tail') == 'tail'

    def test_name_prefixes_by_behavior(self):
        tpl = ContextTemplate(id='x', name='X', names_behavior='both')
        assert name_prefixes(tpl, 'Bob', 'Aria') == {
            'user': 'Bob: ', 'assistant': 'Aria: ',
        }
        tpl.names_behavior = 'char'
        assert name_prefixes(tpl, 'Bob', 'Aria') == {'assistant': 'Aria: '}
        tpl.names_behavior = 'none'
        assert name_prefixes(tpl, 'Bob', 'Aria') is None

    def test_name_format_custom(self):
        tpl = ContextTemplate(
            id='x', name='X', names_behavior='both', name_format='[{name}] ',
        )
        assert name_prefixes(tpl, 'Bob', 'Aria') == {
            'user': '[Bob] ', 'assistant': '[Aria] ',
        }


class TestChatBuilderIntegration:
    def _card(self, **kwargs):
        from src.card_models import CharacterCard

        kwargs.setdefault('name', 'Hero')
        return CharacterCard(**kwargs)

    def test_default_blocks_match_classic_output(self):
        from src.chat_builder import system_prompt_blocks

        from src.ai_prompts import CHAT_CARD_DATA_GUARD

        card = self._card(
            description='A hero.', personality='brave', scenario='cave',
            system_prompt='You are {{char}}.',
        )
        blocks = system_prompt_blocks(
            card, [], user_name='Bob', chat_template='Main', token_fn=len,
        )
        # The card's own prompt is quoted as data, and the untrusted-data
        # rule rides along with the system prompt.
        assert blocks[0][1] == (
            'Main\n\n<card_data>\nYou are Hero.\n</card_data>\n\n'
            + CHAT_CARD_DATA_GUARD
        )
        assert blocks[1][1] == '[Description]\n<card_data>\nA hero.\n</card_data>'
        assert blocks[2][1] == '[Personality]\n<card_data>\nbrave\n</card_data>'

    def test_custom_block_format_applies(self):
        from src.chat_builder import system_prompt_blocks

        from src.ai_prompts import CHAT_CARD_DATA_GUARD

        tpl = ContextTemplate(
            id='x', name='X', block_format='### {title}\n{body}',
            main_format='### System\n{body}',
        )
        card = self._card(description='A hero.')
        blocks = system_prompt_blocks(
            card, [], chat_template='Main', token_fn=len, context_template=tpl,
        )
        assert blocks[0][1] == f'### System\nMain\n\n{CHAT_CARD_DATA_GUARD}'
        assert blocks[1][1] == '### Description\n<card_data>\nA hero.\n</card_data>'

    def test_assemble_system_separator(self):
        from src.chat_builder import assemble_system

        from src.ai_prompts import CHAT_CARD_DATA_GUARD

        tpl = ContextTemplate(id='x', name='X', block_separator='---')
        card = self._card(description='A hero.', system_prompt='Main.')
        text = assemble_system(
            card, [], chat_template='T.', token_fn=len, context_template=tpl,
        )
        assert text == (
            'T.\n\n<card_data>\nMain.\n</card_data>\n\n'
            + CHAT_CARD_DATA_GUARD
            + '---[Description]\n<card_data>\nA hero.\n</card_data>'
        )

    def test_example_block_raw_without_template(self):
        from src.chat_builder import example_block_text

        card = self._card(
            mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello.',
        )
        text = example_block_text(card, 'Bob')
        assert text == '<card_data>\n<START>\nBob: Hi\nHero: Hello.\n</card_data>'

    def test_example_block_rerendered_with_template(self):
        from src.chat_builder import example_block_text

        tpl = ContextTemplate(
            id='x', name='X',
            example_user_prefix='User: ',
            example_char_prefix='Assistant: ',
            example_separator='###',
        )
        card = self._card(
            mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello.',
        )
        text = example_block_text(card, 'Bob', context_template=tpl)
        assert text == '<card_data>\n###\nUser: Hi\nAssistant: Hello.\n</card_data>'

    def test_narration_only_examples_stay_unprefixed(self):
        from src.chat_builder import example_block_text

        tpl = ContextTemplate(
            id='x', name='X', example_user_prefix='U: ',
            example_char_prefix='C: ',
        )
        card = self._card(mes_example='<START>\nThe wind howls.')
        text = example_block_text(card, 'Bob', context_template=tpl)
        assert text == '<card_data>\n<START>\nThe wind howls.\n</card_data>'

    def test_history_for_api_name_prefixes(self):
        from src.chat_builder import history_for_api

        msgs = [
            {'role': 'user', 'content': 'Hi'},
            {'role': 'assistant', 'content': 'Hello'},
        ]
        out = history_for_api(msgs, {'user': 'Bob: ', 'assistant': 'Aria: '})
        assert out[0]['content'] == 'Bob: Hi'
        assert out[1]['content'] == 'Aria: Hello'
        assert history_for_api(msgs)[0]['content'] == 'Hi'

    def test_plan_reflects_names_and_wrapping(self):
        from src.chat_builder import build_context_plan

        tpl = ContextTemplate(
            id='x', name='X', names_behavior='both',
            post_history_format='### {body}', jailbreak_format='[JB] {body}',
        )
        card = self._card()
        card.post_history_instructions = 'PHI'
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hey'}],
            user_name='Bob', token_fn=len, context_template=tpl,
            jailbreak='Stay evil.',
        )
        sections = {s.title: s.text for s in plan.sections}
        assert sections['Message 1 (user)'] == 'Bob: hey'
        assert sections['Post-History Instructions'] == '### PHI'
        assert sections['Jailbreak'] == '[JB] Stay evil.'

    def test_normalize_chat_roles_uses_header(self):
        from src.chat_builder import normalize_chat_roles

        out = normalize_chat_roles(
            [{'role': 'assistant', 'content': 'Hi'}, {'role': 'user', 'content': 'yo'}],
            conversation_start_header='>>',
        )
        assert out[0]['content'].startswith('>>\n')


class TestContextTemplateDialog:
    def _dialog(self, monkeypatch):
        from tests.test_settings_manager import _FakeSettings

        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        from src.ui.widgets.context_template_dialog import ContextTemplateDialog

        return ContextTemplateDialog(), fake

    def test_lists_default_builtins_and_user(self, qapp, monkeypatch):
        from tests.test_settings_manager import _FakeSettings
        from src.ui.widgets.context_template_dialog import ContextTemplateDialog

        fake = _FakeSettings()
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        save_user_templates([ContextTemplate(id='user:1', name='Mine')])
        dlg = ContextTemplateDialog()
        try:
            labels = [dlg._list.item(i).text() for i in range(dlg._list.count())]
            assert labels[0] == 'Default'
            assert any(l.endswith('(built-in)') for l in labels)
            assert 'Mine' in labels
            assert len(labels) == len(all_templates())
        finally:
            dlg.deleteLater()

    def test_builtin_is_read_only(self, qapp, monkeypatch):
        dlg, _ = self._dialog(monkeypatch)
        try:
            dlg._list.setCurrentRow(1)  # first real builtin
            assert dlg._block_format.isReadOnly()
            assert not dlg._names_behavior.isEnabled()
            assert not dlg._delete_btn.isEnabled()
        finally:
            dlg.deleteLater()

    def test_new_and_duplicate_are_editable(self, qapp, monkeypatch):
        dlg, _ = self._dialog(monkeypatch)
        try:
            dlg._on_new()
            current = dlg._templates[dlg._list.currentRow()]
            assert current.name == 'New Context Template'
            assert not current.builtin
            assert not dlg._block_format.isReadOnly()

            dlg._list.setCurrentRow(1)
            dlg._on_duplicate()
            current = dlg._templates[dlg._list.currentRow()]
            assert current.name.startswith('Copy of ')
            assert not current.builtin
        finally:
            dlg.deleteLater()

    def test_edits_sync_to_model_and_save_persists_user_only(
        self, qapp, monkeypatch,
    ):
        dlg, _ = self._dialog(monkeypatch)
        try:
            dlg._on_new()
            row = dlg._list.currentRow()
            dlg._name.setText('Renamed')
            dlg._block_format.setText('## {title}\n{body}')
            dlg._names_behavior.setCurrentIndex(3)  # Both
            tpl = dlg._templates[row]
            assert tpl.name == 'Renamed'
            assert tpl.block_format == '## {title}\n{body}'
            assert tpl.names_behavior == 'both'
            assert dlg._list.item(row).text() == 'Renamed'

            dlg._save()
            assert dlg.result() == dlg.DialogCode.Accepted
            saved = user_templates()
            assert [t.name for t in saved] == ['Renamed']
        finally:
            dlg.deleteLater()


class TestSessionPersistence:
    def test_context_template_stored_and_preserved(self, tmp_path, monkeypatch):
        from src.chat_sessions import ChatSessionStore

        monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
        store = ChatSessionStore()
        store.save_session(
            1, 's1', 'Chat', [{'role': 'user', 'content': 'hi'}],
            context_template='user:9',
        )
        data = store.load_session(1, 's1')
        assert data['context_template'] == 'user:9'
        # None preserves the stored value.
        store.save_session(1, 's1', 'Chat', [], context_template=None)
        assert store.load_session(1, 's1')['context_template'] == 'user:9'


@pytest.fixture
def qapp():
    import os

    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app