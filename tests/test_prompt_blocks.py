from __future__ import annotations

from src.card_models import BookEntry, CharacterBook, CharacterCard
from src.chat_builder import (
    assemble_system,
    build_context_plan,
    character_def_blocks,
    example_block_text,
    system_prompt_blocks,
)


def _len_tokens(text: str) -> int:
    return len(text)


def _card(**kwargs) -> CharacterCard:
    kwargs.setdefault('name', 'Hero')
    return CharacterCard(**kwargs)


def _titles(blocks) -> list[str]:
    return [title for title, _text in blocks]


class TestCharacterDefBlocks:
    def test_labelled_blocks_for_filled_fields(self):
        card = _card(description='A hero.', personality='brave', scenario='in a cave')
        assert _titles(character_def_blocks(card)) == ['Description', 'Personality', 'Scenario']
        blocks = dict(character_def_blocks(card))
        assert blocks['Description'] == '[Description]\n<card_data>\nA hero.\n</card_data>'

    def test_empty_fields_skipped(self):
        card = _card(description='A hero.')
        assert _titles(character_def_blocks(card)) == ['Description']

    def test_macros_substituted(self):
        card = _card(description='Follows {{user}}.')
        blocks = dict(character_def_blocks(card, 'Bob'))
        assert 'Follows Bob.' in blocks['Description']


class TestSystemPromptBlocks:
    def test_card_system_prompt_appended_to_main_prompt(self):
        """A card system prompt adds to the main prompt; def blocks stay."""
        card = _card(
            description='A hero.', personality='brave', scenario='cave',
            system_prompt='You are {{char}}.',
        )
        blocks = system_prompt_blocks(
            card, [], user_name='Bob', chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt', 'Description', 'Personality', 'Scenario']
        # The card's own prompt is quoted as data (it is third-party text),
        # and the untrusted-data rule rides along with the system prompt.
        from src.ai_prompts import CHAT_CARD_DATA_GUARD
        assert blocks[0][1] == (
            'Main\n\n<card_data>\nYou are Hero.\n</card_data>\n\n'
            + CHAT_CARD_DATA_GUARD
        )

    def test_template_inlined_fields_not_duplicated(self):
        card = _card(description='A hero.')
        blocks = system_prompt_blocks(
            card, [], chat_template='Who: {name} / {description}', token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt']

    def test_short_field_matching_prompt_text_is_kept(self):
        """A field that merely *appears* in the prompt must not be dropped.

        The old inline check was a substring test of the raw field against the
        whole main prompt, so a card whose description/name was a word the
        template contained ("Aria", "user", ...) silently lost its block.
        """
        card = _card(name='Aria', description='Aria', personality='kind')
        blocks = system_prompt_blocks(
            card, [], user_name='Bob',
            chat_template="Write {{char}}'s reply as a user in chat.",
            token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt', 'Description', 'Personality']

    def test_field_inlined_by_card_system_prompt_still_emitted(self):
        """Only template placeholders count as inlining, not raw coincidence."""
        card = _card(description='brave', system_prompt='be brave always')
        blocks = system_prompt_blocks(
            card, [], chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt', 'Description']

    def test_escaped_brace_placeholder_is_not_inlining(self):
        card = _card(description='A hero.')
        blocks = system_prompt_blocks(
            card, [], chat_template='Literal {{description}} stays; {name} goes',
            token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt', 'Description']

    def test_world_info_split_around_character_definition(self):
        book = CharacterBook(entries=[
            BookEntry(keys=['fire'], content='Fire!', position='before_char'),
            BookEntry(keys=['ice'], content='Ice!', position='after_char'),
        ])
        card = _card(description='A hero.')
        card.character_book = book.to_dict()
        blocks = system_prompt_blocks(
            card, [{'role': 'user', 'content': 'fire and ice'}],
            chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == [
            'System Prompt', 'World Info', 'Description', 'World Info (after character)',
        ]

    def test_persona_and_memory_sections(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [], persona='A knight.', memories=[{'content': 'Met a dragon.'}],
            user_name='Bob', chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt', 'User Persona', 'Chat Memory']

    def test_attributes_between_persona_and_memory(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [], persona='A knight.',
            attributes=[
                {'name': 'Setting', 'value': 'the docks'},
                {'name': 'Char mood', 'value': ''},
            ],
            memories=[{'content': 'Met a dragon.'}],
            user_name='Bob', chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == [
            'System Prompt', 'User Persona', 'Persistent Attributes', 'Chat Memory',
        ]
        attr_text = dict(blocks)['Persistent Attributes']
        assert attr_text == '[Persistent attributes]\nSetting: the docks'

    def test_unset_attributes_omitted(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [], attributes=[{'name': 'Char mood', 'value': '  '}],
            chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt']

    def test_attribute_names_resolve_char_macros(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            attributes=[{'name': '{{char}} mood', 'value': 'smug'}],
            user_name='Bob', chat_template='Main', token_fn=_len_tokens,
        )
        attr_text = dict(blocks)['Persistent Attributes']
        assert attr_text == '[Persistent attributes]\nHero mood: smug'

    def test_disabled_attributes_omitted(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            attributes=[
                {'name': 'Setting', 'value': 'docks'},
                {'name': '{{char}} mood', 'value': 'smug', 'enabled': False},
            ],
            chat_template='Main', token_fn=_len_tokens,
        )
        attr_text = dict(blocks)['Persistent Attributes']
        assert attr_text == '[Persistent attributes]\nSetting: docks'

    def test_objectives_after_memory(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [], memories=[{'content': 'Met a dragon.'}],
            objectives=[{'text': 'Find the lost map'}],
            chat_template='Main', token_fn=_len_tokens,
        )
        assert _titles(blocks) == ['System Prompt', 'Chat Memory', 'Chat Objectives']

    def test_objectives_block_format(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            objectives=[
                {'text': 'Find the lost map'},
                {'text': 'Earn the captain\'s trust'},
            ],
            chat_template='Main', token_fn=_len_tokens,
        )
        obj_text = dict(blocks)['Chat Objectives']
        assert obj_text == (
            '[Chat objectives]\n'
            'Pursue these goals during the chat. Work them into the scene '
            'naturally across replies; never announce, list or mention them '
            'outright:\n'
            "1. Find the lost map\n2. Earn the captain's trust"
        )

    def test_objectives_skipped_when_empty_or_disabled(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            objectives=[{'text': ''}, {'text': 'Hidden', 'enabled': False}],
            chat_template='Main', token_fn=_len_tokens,
        )
        assert 'Chat Objectives' not in _titles(blocks)

    def test_completed_objectives_move_to_an_achieved_section(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            objectives=[
                {'text': 'Find the lost map', 'completed': True},
                {'text': 'Earn the captain\'s trust'},
            ],
            chat_template='Main', token_fn=_len_tokens,
        )
        obj_text = dict(blocks)['Chat Objectives']
        # Only the active goal is numbered as something to pursue.
        assert obj_text == (
            '[Chat objectives]\n'
            'Pursue these goals during the chat. Work them into the scene '
            'naturally across replies; never announce, list or mention them '
            'outright:\n'
            "1. Earn the captain's trust\n\n"
            'These goals are already achieved - do not re-pursue or repeat '
            'them; let them shape what happens next:\n'
            '- Find the lost map'
        )

    def test_only_completed_objectives_leave_no_pursue_section(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            objectives=[{'text': 'Find the lost map', 'completed': True}],
            chat_template='Main', token_fn=_len_tokens,
        )
        obj_text = dict(blocks)['Chat Objectives']
        assert 'Pursue these goals' not in obj_text
        assert 'already achieved' in obj_text
        assert 'Find the lost map' in obj_text

    def test_objective_text_resolves_char_macros(self):
        card = _card()
        blocks = system_prompt_blocks(
            card, [],
            objectives=[{'text': '{{char}} wants the map'}],
            user_name='Bob', chat_template='Main', token_fn=_len_tokens,
        )
        obj_text = dict(blocks)['Chat Objectives']
        assert 'Hero wants the map' in obj_text

    def test_depth_entries_not_in_system(self):
        book = CharacterBook(entries=[
            BookEntry(keys=['x'], content='Deep.', position='at_depth', depth=2),
        ])
        card = _card()
        card.character_book = book.to_dict()
        blocks = system_prompt_blocks(
            card, [{'role': 'user', 'content': 'x'}],
            chat_template='Main', token_fn=_len_tokens,
        )
        assert 'World Info' not in _titles(blocks)


class TestAssembleSystem:
    def test_joins_blocks_with_blank_lines(self):
        from src.ai_prompts import CHAT_CARD_DATA_GUARD

        card = _card(description='A hero.', system_prompt='Main.')
        text = assemble_system(card, [], chat_template='Template.', token_fn=_len_tokens)
        assert text == (
            'Template.\n\n<card_data>\nMain.\n</card_data>\n\n'
            + CHAT_CARD_DATA_GUARD
            + '\n\n[Description]\n<card_data>\nA hero.\n</card_data>'
        )

    def test_empty_card(self):
        from src.ai_prompts import CHAT_CARD_DATA_GUARD

        card = _card()
        text = assemble_system(card, [], chat_template='', token_fn=_len_tokens)
        # The untrusted-data rule is always present.
        assert text.strip() == CHAT_CARD_DATA_GUARD


class TestExampleBlock:
    def test_start_blocks_kept_and_macros_substituted(self):
        card = _card(mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello.\n<START>\n{{user}}: Bye')
        text = example_block_text(card, 'Bob')
        assert '<START>' in text
        assert 'Bob: Hi' in text
        assert 'Hero: Hello.' in text
        assert text.count('<START>') == 2

    def test_empty_when_no_examples(self):
        assert example_block_text(_card()) == ''


class TestContextPlanPlacements:
    def _card_with_examples(self) -> CharacterCard:
        card = _card(mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello.')
        card.post_history_instructions = 'PHI'
        return card

    def test_system_placement_single_section(self):
        plan = build_context_plan(
            self._card_with_examples(), [{'role': 'user', 'content': 'hey'}],
            user_name='Bob', token_fn=_len_tokens,
            chat_template='Main', example_placement='system',
        )
        titles = [s.title for s in plan.sections]
        assert 'Example Dialogue (system prompt)' in titles
        assert not any(t.startswith('Example 1') for t in titles)
        # The block sits after the system blocks, before the messages.
        assert titles.index('Example Dialogue (system prompt)') < titles.index('Message 1 (user)')

    def test_post_history_placement_after_messages(self):
        plan = build_context_plan(
            self._card_with_examples(), [{'role': 'user', 'content': 'hey'}],
            user_name='Bob', token_fn=_len_tokens,
            chat_template='Main', example_placement='post_history',
        )
        titles = [s.title for s in plan.sections]
        assert titles == [
            'System Prompt',
            'Message 1 (user)',
            'Example Dialogue (post-history)',
            'Post-History Instructions',
        ]

    def test_history_placement_keeps_turn_sections(self):
        plan = build_context_plan(
            self._card_with_examples(), [{'role': 'user', 'content': 'hey'}],
            user_name='Bob', token_fn=_len_tokens,
            chat_template='Main', example_placement='history',
        )
        titles = [s.title for s in plan.sections]
        assert 'Example 1 (user)' in titles
        assert 'Example 2 (assistant)' in titles

    def test_jailbreak_section_last(self):
        plan = build_context_plan(
            self._card_with_examples(), [{'role': 'user', 'content': 'hey'}],
            user_name='Bob', token_fn=_len_tokens,
            chat_template='Main', jailbreak='Stay evil.',
        )
        assert plan.sections[-1].title == 'Jailbreak'
        assert 'Stay evil.' in plan.sections[-1].text


class TestImpersonateContinuePrompts:
    """Impersonate / Continue trailing instructions (ST feature parity)."""

    def test_defaults_registered(self):
        from src.ai_prompts import default_prompt
        for key in ('impersonate_user', 'continue_user'):
            assert default_prompt(key).strip(), f'{key} default missing'

    def test_impersonate_prompt_mentions_user(self):
        from src.ai_prompts import default_prompt
        assert '{{user}}' in default_prompt('impersonate_user')
