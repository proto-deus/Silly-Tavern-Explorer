from __future__ import annotations

from src.card_models import BookEntry, CharacterBook, CharacterCard
from src.chat_builder import build_context_plan
from src.ui.widgets.prompt_preview_widget import (
    format_preview_summary,
    format_preview_text,
)



def _len_tokens(text: str) -> int:
    return len(text)


def make_card(book: CharacterBook | None = None, system_prompt: str = '') -> CharacterCard:
    card = CharacterCard(name='Hero', description='A hero.', system_prompt=system_prompt)
    card.character_book = book.to_dict() if book is not None else None
    return card


def entry(keys, content, insertion_order=0) -> BookEntry:
    return BookEntry(keys=keys, content=content, insertion_order=insertion_order)


class TestBuildContextPlan:
    def test_sections_in_order(self):
        book = CharacterBook(entries=[entry(['dragon'], 'Dragons breathe fire.')])
        card = make_card(book)
        messages = [
            {'role': 'assistant', 'content': 'A dragon appears.'},
            {'role': 'user', 'content': 'I see the dragon.'},
        ]
        memories = [{'content': 'The party met in a tavern.'}]
        plan = build_context_plan(
            card, messages, memories=memories, token_fn=_len_tokens,
            chat_template='You are {name}',
        )
        titles = [s.title for s in plan.sections]
        assert titles == [
            'System Prompt', 'World Info', 'Description', 'Chat Memory',
            'Message 1 (assistant)', 'Message 2 (user)',
        ]

    def test_total_is_sum_of_sections(self):
        card = make_card()
        messages = [{'role': 'user', 'content': 'hello'}]
        plan = build_context_plan(card, messages, token_fn=_len_tokens)
        assert plan.total_tokens == sum(s.tokens for s in plan.sections)
        assert plan.total_tokens > 0

    def test_no_lorebook_no_world_info_section(self):
        card = make_card(None)
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hi'}], token_fn=_len_tokens,
        )
        assert all(s.title != 'World Info' for s in plan.sections)

    def test_no_memories_no_memory_section(self):
        card = make_card()
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hi'}], memories=[],
            token_fn=_len_tokens,
        )
        assert all(s.title != 'Chat Memory' for s in plan.sections)

    def test_untriggered_lorebook_excluded(self):
        book = CharacterBook(entries=[entry(['dragon'], 'Fire.')])
        card = make_card(book)
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hello'}], token_fn=_len_tokens,
        )
        assert all(s.title != 'World Info' for s in plan.sections)

    def test_attachment_count_in_title(self):
        card = make_card()
        messages = [{
            'role': 'user',
            'content': 'see attached',
            'attachments': [
                {'kind': 'text', 'name': 'a.txt', 'data': 'x'},
                {'kind': 'text', 'name': 'b.txt', 'data': 'y'},
            ],
        }]
        plan = build_context_plan(card, messages, token_fn=_len_tokens)
        assert '2 attachment(s)' in plan.sections[-1].title

    def test_empty_messages(self):
        card = make_card()
        plan = build_context_plan(card, [], token_fn=_len_tokens)
        assert all(not s.title.startswith('Message') for s in plan.sections)


class TestFormatPreviewSummary:
    def test_without_context_size(self):
        from src.prompt_preview import PromptPreview
        preview = PromptPreview(total_tokens=3, context_limit=0)
        assert format_preview_summary(preview) == '3 tokens'

    def test_within_context(self):
        from src.prompt_preview import PromptPreview
        preview = PromptPreview(total_tokens=50, context_limit=1000)
        assert format_preview_summary(preview) == '50 / 1,000 tokens'

    def test_over_context_warns(self):
        from src.prompt_preview import PromptPreview
        preview = PromptPreview(total_tokens=2000, context_limit=1000)
        assert 'over the context window' in format_preview_summary(preview)


class TestFormatPreviewText:
    def test_contains_labels_and_content(self):
        from src.prompt_preview import PreviewBlock, PromptPreview
        preview = PromptPreview(
            blocks=[
                PreviewBlock('System prompt', 'You are Hero.', 13, 'system'),
                PreviewBlock('Chat history 1 (user)', 'hi', 2, 'user'),
            ],
            total_tokens=15,
            messages=[{'role': 'user', 'content': 'hi'}],
        )
        text = format_preview_text(preview)
        assert '== System prompt [system] (13 tokens) ==' in text
        assert 'You are Hero.' in text
        assert '== Payload (exactly what is sent) ==' in text
        assert '-- user --' in text
        assert 'hi' in text

    def test_multimodal_content_is_flattened(self):
        from src.prompt_preview import PromptPreview
        preview = PromptPreview(
            messages=[{
                'role': 'user',
                'content': [
                    {'type': 'text', 'text': 'look at this'},
                    {'type': 'image_url', 'image_url': {'url': 'x'}},
                ],
            }],
        )
        text = format_preview_text(preview)
        assert 'look at this' in text
        assert 'image_url' not in text


class TestPromptPreviewWidget:
    def test_the_widget_shows_the_blocks_and_the_payload(self, qapp):
        from src.prompt_preview import PreviewBlock, PromptPreview
        from src.ui.widgets.prompt_preview_widget import PromptPreviewWidget

        preview = PromptPreview(
            blocks=[PreviewBlock('System prompt', 'You are Hero.', 13, 'system')],
            total_tokens=13,
            context_limit=1000,
            messages=[{'role': 'system', 'content': 'You are Hero.'}],
        )
        widget = PromptPreviewWidget()
        try:
            widget.set_preview(preview)
            tree = widget._tree
            # The payload row comes first, then one row per block.
            assert tree.topLevelItemCount() == 2
            assert tree.topLevelItem(0).text(0).startswith('Payload')
            assert tree.topLevelItem(1).text(0) == 'System prompt'
            # Selecting a block shows its text.
            tree.setCurrentItem(tree.topLevelItem(1))
            assert 'You are Hero.' in widget._text.toPlainText()
        finally:
            widget.deleteLater()

    def test_the_meter_reflects_the_pressure(self, qapp):
        from src.prompt_preview import PromptPreview
        from src.ui.widgets.prompt_preview_widget import PromptPreviewWidget

        widget = PromptPreviewWidget()
        try:
            widget.set_preview(PromptPreview(total_tokens=500, context_limit=1000))
            assert widget._meter.value() == 50
            widget.set_preview(PromptPreview(total_tokens=5000, context_limit=1000))
            assert widget._meter.value() == 100
        finally:
            widget.deleteLater()


class TestContextInspectorDialog:
    def _preview(self):
        from src.prompt_preview import PreviewBlock, PromptPreview
        return PromptPreview(
            blocks=[PreviewBlock('System prompt', 'You are Hero.', 13, 'system')],
            total_tokens=13,
            context_limit=1000,
            messages=[{'role': 'system', 'content': 'You are Hero.'}],
        )

    def test_the_prompt_tab_shows_the_preview(self, qapp):
        from src.ui.widgets.context_inspector_dialog import ContextInspectorDialog
        dlg = ContextInspectorDialog(self._preview(), 1000)
        try:
            assert dlg._tabs.tabText(0) == 'Prompt'
            assert dlg._tabs.tabText(1) == "Author's Note"
            assert dlg._tabs.tabText(2) == 'Jailbreak'
            assert dlg._preview_widget._tree.topLevelItemCount() == 2
        finally:
            dlg.deleteLater()

    def test_the_preview_is_rebuilt_when_the_tab_is_shown(self, qapp):
        from src.ui.widgets.context_inspector_dialog import ContextInspectorDialog
        calls = []

        def factory(note, jailbreak):
            calls.append((note, jailbreak))
            return self._preview()

        dlg = ContextInspectorDialog(self._preview(), 1000, preview_factory=factory)
        try:
            dlg._tabs.setCurrentIndex(1)
            dlg._tabs.setCurrentIndex(0)
            assert calls, 'the preview factory was never called'
        finally:
            dlg.deleteLater()

    def test_the_note_and_jailbreak_are_edited(self, qapp):
        from src.ui.widgets.context_inspector_dialog import ContextInspectorDialog
        dlg = ContextInspectorDialog(self._preview(), 1000, jailbreak='stay in character')
        try:
            assert dlg.jailbreak() == 'stay in character'
            assert dlg.author_note()['text'] == ''
        finally:
            dlg.deleteLater()



class TestContextPlanNewSections:
    """Persona / example-dialogue / post-history sections (chat quality pass)."""

    def test_persona_has_own_section(self):
        card = make_card()
        plan = build_context_plan(
            card, [], persona='A wandering knight.', user_name='Bob',
            token_fn=_len_tokens, chat_template='You are {name}',
        )
        persona = next(s for s in plan.sections if s.title == 'User Persona')
        assert '[User persona]' in persona.text
        assert 'Bob is: A wandering knight.' in persona.text

    def test_example_and_phi_sections_in_order(self):
        card = make_card()
        card.mes_example = '<START>\n{{user}}: Hi\n{{char}}: Hello.'
        card.post_history_instructions = 'Stay in character.'
        messages = [{'role': 'user', 'content': 'hey'}]
        plan = build_context_plan(card, messages, user_name='Bob',
                                  token_fn=_len_tokens,
                                  chat_template='You are {name}')
        titles = [s.title for s in plan.sections]
        assert titles == [
            'System Prompt',
            'Description',
            'Example 1 (user)',
            'Example 2 (assistant)',
            'Message 1 (user)',
            'Post-History Instructions',
        ]
        phi = plan.sections[-1]
        assert phi.text == 'Stay in character.'

    def test_example_macros_substituted(self):
        card = make_card()
        card.mes_example = '<START>\n{{char}}: Welcome, {{user}}!'
        plan = build_context_plan(card, [], user_name='Bob', token_fn=_len_tokens)
        ex = next(s for s in plan.sections if s.title.startswith('Example'))
        assert 'Welcome, Bob!' in ex.text

    def test_plain_card_has_no_new_sections(self):
        card = make_card()
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hi'}], token_fn=_len_tokens,
        )
        titles = [s.title for s in plan.sections]
        assert not any(t.startswith('Example') for t in titles)
        assert all(t != 'Post-History Instructions' for t in titles)
