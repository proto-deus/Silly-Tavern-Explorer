from __future__ import annotations

from unittest.mock import MagicMock, patch

from src.ai_client import AIClient, APIPreset, splice_injections
from src.card_models import BookEntry, CharacterBook, CharacterCard
from src.chat_builder import (
    PromptInjection,
    apply_depth_injections,
    author_note_injection,
    build_context_plan,
    injections_for_chat,
)


def _len_tokens(text: str) -> int:
    return len(text)


def _card_with_book(*entries: BookEntry) -> CharacterCard:
    card = CharacterCard(name='Hero')
    book = CharacterBook(entries=list(entries))
    card.character_book = book.to_dict()
    return card


def _card_with_note(note: dict | None) -> CharacterCard:
    return CharacterCard(name='Hero')


class TestApplyDepthInjections:
    def test_depth_zero_appends(self):
        history = [{'role': 'user', 'content': 'a'}, {'role': 'assistant', 'content': 'b'}]
        out = apply_depth_injections(history, [PromptInjection(0, 'system', 'AN')])
        assert [m['role'] for m in out] == ['user', 'assistant', 'system']
        assert out[-1]['content'] == 'AN'

    def test_depth_two_spliced_before_last_two(self):
        history = [{'role': 'user', 'content': c} for c in 'abcd']
        out = apply_depth_injections(history, [PromptInjection(2, 'system', 'X')])
        assert [m['content'] for m in out] == ['a', 'b', 'X', 'c', 'd']

    def test_deepest_placed_first(self):
        history = [{'role': 'user', 'content': c} for c in 'abcd']
        out = apply_depth_injections(history, [
            PromptInjection(1, 'system', 'near'),
            PromptInjection(3, 'system', 'far'),
        ])
        assert [m['content'] for m in out] == ['a', 'far', 'b', 'c', 'near', 'd']

    def test_with_titles(self):
        out = apply_depth_injections(
            [{'role': 'user', 'content': 'a'}],
            [PromptInjection(0, 'system', 'X', title="Author's Note")],
            with_titles=True,
        )
        assert out[-1]['_title'] == "Author's Note"

    def test_history_not_mutated(self):
        history = [{'role': 'user', 'content': 'a'}]
        apply_depth_injections(history, [PromptInjection(0, 'system', 'X')])
        assert len(history) == 1

    def test_empty_injections(self):
        history = [{'role': 'user', 'content': 'a'}]
        assert apply_depth_injections(history, []) == history


class TestAuthorNoteInjection:
    def test_blank_returns_none(self):
        assert author_note_injection('') is None
        assert author_note_injection('   ') is None

    def test_fields(self):
        inj = author_note_injection('Slow pace.', depth=6, role='user', user_name='Bob')
        assert inj is not None
        assert inj.depth == 6
        assert inj.role == 'user'
        assert inj.content == 'Slow pace.'
        assert inj.title == "Author's Note"

    def test_bad_role_falls_back_to_system(self):
        assert author_note_injection('x', role='narrator').role == 'system'

    def test_macros_substituted(self):
        inj = author_note_injection('{{user}} is tired.', user_name='Bob')
        assert inj.content == 'Bob is tired.'


class TestInjectionsForChat:
    def test_author_note_alone(self):
        card = _card_with_note(None)
        out = injections_for_chat(
            card, [{'role': 'user', 'content': 'hi'}],
            author_note={'text': 'Note!', 'depth': 4, 'role': 'system'},
            token_fn=_len_tokens,
        )
        assert [i.title for i in out] == ["Author's Note"]
        assert out[0].depth == 4

    def test_at_depth_entry(self):
        card = _card_with_book(BookEntry(
            keys=['dragon'], content='Deep lore.', position='at_depth', depth=2, role=1,
        ))
        out = injections_for_chat(
            card, [{'role': 'user', 'content': 'a dragon!'}], token_fn=_len_tokens,
        )
        assert len(out) == 1
        assert out[0].depth == 2
        assert out[0].role == 'user'
        assert out[0].content == 'Deep lore.'

    def test_an_positions_wrap_the_note(self):
        card = _card_with_book(
            BookEntry(keys=['x'], content='Top.', position='before_EM'),
            BookEntry(keys=['x'], content='Bottom.', position='after_EM'),
        )
        out = injections_for_chat(
            card, [{'role': 'user', 'content': 'x'}],
            author_note={'text': 'The note', 'depth': 4, 'role': 'system'},
            token_fn=_len_tokens,
        )
        assert [i.content for i in out] == ['Top.', 'The note', 'Bottom.']
        assert all(i.depth == 4 for i in out)

    def test_untriggered_entries_excluded(self):
        card = _card_with_book(BookEntry(
            keys=['dragon'], content='Deep.', position='at_depth',
        ))
        out = injections_for_chat(
            card, [{'role': 'user', 'content': 'nothing relevant'}], token_fn=_len_tokens,
        )
        assert out == []

    def test_before_after_char_not_injections(self):
        card = _card_with_book(
            BookEntry(keys=['x'], content='B.', position='before_char'),
            BookEntry(keys=['x'], content='A.', position='after_char'),
        )
        out = injections_for_chat(
            card, [{'role': 'user', 'content': 'x'}], token_fn=_len_tokens,
        )
        assert out == []


class TestSpliceInjections:
    def test_leading_system_kept_in_place(self):
        messages = [
            {'role': 'system', 'content': 'S'},
            {'role': 'user', 'content': 'a'},
            {'role': 'assistant', 'content': 'b'},
        ]
        out = splice_injections(messages, [PromptInjection(0, 'system', 'X')])
        assert [m['role'] for m in out] == ['system', 'user', 'assistant', 'system']

    def test_dict_injections_supported(self):
        out = splice_injections(
            [{'role': 'user', 'content': 'a'}],
            [{'depth': 0, 'role': 'system', 'content': 'X'}],
        )
        assert out[-1] == {'role': 'system', 'content': 'X'}


class TestBookEntryRole:
    def test_round_trip(self):
        entry = BookEntry(keys=['x'], content='c', position='at_depth', depth=3, role=2)
        restored = BookEntry.from_dict(entry.to_dict())
        assert restored.role == 2
        assert restored.depth == 3
        assert restored.position == 'at_depth'

    def test_role_in_extensions_accepted(self):
        entry = BookEntry.from_dict({'keys': ['x'], 'content': 'c', 'extensions': {'role': 1}})
        assert entry.role == 1

    def test_default_role_is_system(self):
        assert BookEntry.from_dict({'content': 'c'}).role == 0


class TestGenerateChatInjections:
    def _fake_response(self):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.iter_lines = MagicMock(return_value=[b'data: [DONE]'])
        return resp

    def test_injection_spliced_at_depth(self):
        preset = APIPreset(name='T', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_session = MagicMock()
        mock_session.post.return_value = self._fake_response()
        history = [{'role': 'user', 'content': c} for c in ('a', 'b', 'c', 'd')]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                history, 'sys', stream=True,
                injections=[PromptInjection(2, 'system', 'AN')],
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['content'] for m in sent] == ['sys', 'a', 'b', 'AN', 'c', 'd']

    def test_injection_reserved_against_budget(self):
        """Injections can never blow the payload past the context window."""
        from src.token_counter import count_tokens

        preset = APIPreset(name='T', base_url='http://localhost', api_key='',
                           model='m', context_size=1024, max_tokens=128)
        client = AIClient(preset)
        mock_session = MagicMock()
        mock_session.post.return_value = self._fake_response()
        history = [{'role': 'user', 'content': 'filler ' * 120} for _ in range(20)]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                history, 'sys', stream=True,
                injections=[PromptInjection(0, 'system', 'note ' * 100)],
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        total = sum(count_tokens(m.get('content', '')) for m in sent)
        assert total <= preset.context_size
        assert sent[-1]['content'].startswith('note')

    def test_jailbreak_and_examples_order(self):
        preset = APIPreset(name='T', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_session = MagicMock()
        mock_session.post.return_value = self._fake_response()
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                [{'role': 'user', 'content': 'hi'}], 'sys', stream=True,
                examples_block='EX', post_history='PHI', jailbreak='JB',
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['content'] for m in sent] == ['sys', 'hi', 'EX', 'PHI', 'JB']

    def test_depth_counts_from_the_conversation_not_the_trailing_blocks(self):
        """Regression: trailing blocks were appended before the splice, so
        depth was counted from after them - the wire disagreed with the
        Context Inspector (and with SillyTavern) by len(trailing) messages."""
        preset = APIPreset(name='T', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_session = MagicMock()
        mock_session.post.return_value = self._fake_response()
        history = [{'role': 'user', 'content': c} for c in ('a', 'b', 'c', 'd')]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                history, 'sys', stream=True,
                examples_block='EX', post_history='PHI', jailbreak='JB',
                injections=[PromptInjection(2, 'system', 'AN')],
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        # Depth 2 = two conversation messages after the injection, and the
        # trailing blocks come after that (they are their own depth-0 blocks).
        assert [m['content'] for m in sent] == [
            'sys', 'a', 'b', 'AN', 'c', 'd', 'EX', 'PHI', 'JB',
        ]

    def test_depth_zero_injection_lands_before_trailing_blocks(self):
        preset = APIPreset(name='T', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_session = MagicMock()
        mock_session.post.return_value = self._fake_response()
        history = [{'role': 'user', 'content': 'a'}, {'role': 'assistant', 'content': 'b'}]
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                history, 'sys', stream=True,
                post_history='PHI',
                injections=[PromptInjection(0, 'system', 'AN')],
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert [m['content'] for m in sent] == ['sys', 'a', 'b', 'AN', 'PHI']


class TestContextPlanInjections:
    def test_injection_sections_interleaved(self):
        card = _card_with_book(BookEntry(
            keys=['x'], content='Deep.', position='at_depth', depth=1,
        ))
        plan = build_context_plan(
            card,
            [{'role': 'user', 'content': 'x'}, {'role': 'assistant', 'content': 'reply'}],
            author_note={'text': 'Note.', 'depth': 1, 'role': 'system'},
            chat_template='Main',
            token_fn=_len_tokens,
        )
        titles = [s.title for s in plan.sections]
        # Message 1, then the depth-1 block (note + world info), then Message 2.
        assert titles[0] == 'System Prompt'
        assert titles[1] == 'Message 1 (user)'
        assert 'Author\'s Note (system)' in titles[2]
        assert 'Message 2 (assistant)' in titles[-1]

    def test_plan_total_counts_injections(self):
        card = _card_with_note(None)
        plan = build_context_plan(
            card, [{'role': 'user', 'content': 'hi'}],
            author_note={'text': 'Note.', 'depth': 0, 'role': 'system'},
            chat_template='Main',
            token_fn=_len_tokens,
        )
        assert plan.total_tokens == sum(s.tokens for s in plan.sections)
        assert any('Note.' in s.text for s in plan.sections)
