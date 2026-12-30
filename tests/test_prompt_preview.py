"""Tests for the prompt preview that the Context Inspector shows.

The preview has to mirror the send path exactly: the same system
assembly, the same trailing blocks (example dialogue, post-history
instructions, jailbreak) and the same trim.  A preview that drifts from
the request is worse than no preview at all.
"""

from __future__ import annotations

from src.card_models import CharacterCard
from src.prompt_preview import build_preview


def _card(**kwargs) -> CharacterCard:
    defaults = dict(
        name='Aria',
        description='An elven mage.',
        personality='Curious',
        scenario='The Academy',
        first_mes='Hello!',
    )
    defaults.update(kwargs)
    return CharacterCard(**defaults)


def _labels(preview) -> list[str]:
    return [block.label for block in preview.blocks]


class TestPreviewBlocks:
    def test_the_system_blocks_are_listed(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            system_prompt='You are {name}.',
        )
        assert 'System prompt' in _labels(preview)
        assert preview.total_tokens > 0

    def test_the_history_is_listed(self):
        preview = build_preview(_card(), [
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': 'hello'},
        ])
        labels = _labels(preview)
        assert 'Chat history 1 (user)' in labels
        assert 'Chat history 2 (assistant)' in labels

    def test_the_jailbreak_is_listed(self):
        """The jailbreak used to be missing from the preview entirely."""
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            jailbreak='Always reply in character.',
        )
        assert 'Jailbreak' in _labels(preview)
        block = preview.block_by_label('Jailbreak')
        assert 'Always reply in character.' in block.text

    def test_the_post_history_instructions_are_listed(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            post_history='Keep the scene going.',
        )
        assert 'Post-history instructions' in _labels(preview)

    def test_the_persona_is_listed(self):
        preview = build_preview(
            _card(), [], personas=[{'name': 'Bob', 'text': 'A wandering knight.'}],
        )
        assert 'User persona (Bob)' in _labels(preview)

    def test_the_objectives_are_listed(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            objectives=[{'text': 'Find the lost map'}],
        )
        assert 'Chat objectives' in _labels(preview)
        block = preview.block_by_label('Chat objectives')
        assert '1. Find the lost map' in block.text
        # The objectives ride in the system message, like the memory block.
        assert '[Chat objectives]' in preview.system_text

    def test_no_objectives_block_when_none_enabled(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            objectives=[{'text': 'Hidden', 'enabled': False}],
        )
        assert 'Chat objectives' not in _labels(preview)


class TestPreviewPayload:
    def test_the_trailing_blocks_are_in_the_payload(self):
        """The send path appends them after the history, in this order."""
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            post_history='Keep the scene going.',
            jailbreak='Always reply in character.',
        )
        roles = [m.get('role') for m in preview.messages]
        contents = [m.get('content', '') for m in preview.messages]
        assert roles[0] == 'system'
        # The trailing blocks come after the history, post-history first.
        assert 'Keep the scene going.' in contents[-2]
        assert 'Always reply in character.' in contents[-1]

    def test_the_examples_can_be_a_trailing_block(self):
        card = _card(mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello')
        preview = build_preview(
            card, [{'role': 'user', 'content': 'hi'}],
            examples_block='<START>\n{{user}}: Hi\n{{char}}: Hello',
        )
        assert 'Example dialogue (post-history)' in _labels(preview)
        # The examples are not part of the system message any more.
        assert 'Example dialogue' not in _labels(preview)
        assert preview.messages[-1]['content'].startswith('<START>')

    def test_the_examples_can_be_history_turns(self):
        card = _card(mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello')
        preview = build_preview(
            card, [{'role': 'user', 'content': 'hi'}],
            example_turns=[
                {'role': 'user', 'content': 'Hi'},
                {'role': 'assistant', 'content': 'Hello'},
            ],
        )
        # The example turns are counted as chat history.
        assert 'Chat history 1 (user)' in _labels(preview)
        assert 'Chat history 2 (assistant)' in _labels(preview)

    def test_the_examples_are_part_of_the_system_by_default(self):
        card = _card(mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello')
        preview = build_preview(card, [{'role': 'user', 'content': 'hi'}])
        assert 'Example dialogue' in _labels(preview)
        assert preview.system_text.find('<START>') != -1

    def test_the_reply_budget_shrinks_the_payload(self):
        """The trim reserves room for the reply, like the send path."""
        card = _card()
        history = [
            {'role': 'user', 'content': 'x' * 200},
            {'role': 'assistant', 'content': 'y' * 200},
        ]
        without = build_preview(card, history, context_limit=1000)
        with_reserve = build_preview(card, history, context_limit=1000, max_tokens=400)
        assert len(with_reserve.messages) <= len(without.messages)

    def test_the_name_prefixes_are_applied(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            name_prefixes={'user': 'Bob: '},
        )
        assert 'Bob: hi' in preview.messages[1]['content']


class TestAuthorNote:
    def test_the_note_is_injected(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            author_note='Keep it slow.',
        )
        assert any('Keep it slow.' in (b.text or '') for b in preview.blocks)

    def test_the_note_depth_is_honoured(self):
        """A note dict carries its own depth and role."""
        preview = build_preview(
            _card(),
            [
                {'role': 'user', 'content': 'one'},
                {'role': 'assistant', 'content': 'two'},
                {'role': 'user', 'content': 'three'},
            ],
            author_note={'text': 'Keep it slow.', 'depth': 1, 'role': 'system'},
        )
        # The note ends up one message from the end (depth 1), so it sits
        # right before the last message.
        contents = [str(m.get('content', '')) for m in preview.messages]
        note_at = next(i for i, c in enumerate(contents) if 'Keep it slow.' in c)
        assert note_at == len(contents) - 2
        assert contents[-1] == 'three'

    def test_a_note_dict_with_no_text_is_ignored(self):
        preview = build_preview(
            _card(), [{'role': 'user', 'content': 'hi'}],
            author_note={'text': '', 'depth': 4, 'role': 'system'},
        )
        assert not any('Context injection' in label for label in _labels(preview))
