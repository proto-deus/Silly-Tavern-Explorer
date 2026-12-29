"""Per-reply style variation: rotating cues + the natural-prose prompts.

The Test chat injects one short style directive per reply (never the same
one twice in a row) so consecutive generations do not settle into one
fixed shape, and the main-prompt texts steer the model towards natural,
human-like prose instead of the asterisk/quotes markup of the old default.
"""
from __future__ import annotations

import random

import pytest

from src.ai_prompts import DEFAULT_CHAT_SYSTEM
from src.card_models import CharacterCard
from src.chat_builder import resolve_system_prompt
from src.prompt_templates import (
    NATURAL_WRITING_ID,
    NATURAL_WRITING_MAIN,
    NATURAL_WRITING_POST_HISTORY,
    all_templates,
    builtin_templates,
    get_template,
)
from src.settings_manager import load_test_settings
from src.style_cues import STYLE_CUES, StyleCuePicker
from tests.test_settings_manager import _FakeSettings


class TestStyleCuePool:
    def test_cues_are_unique_and_plentiful(self):
        # "A lot more vary templates": the pool was 16 cues; it now keeps
        # every turn's directive fresh over a long chat.
        assert len(STYLE_CUES) >= 60
        assert len(set(STYLE_CUES)) == len(STYLE_CUES)

    def test_cues_are_single_line_text(self):
        for cue in STYLE_CUES:
            assert cue.strip()
            assert '\n' not in cue

    def test_cues_stay_directives_not_dialogue(self):
        # Every cue must open with a verb phrase, so the model reads it as
        # a writing instruction and never as chat content.
        first_words = {
            'open', 'keep', 'let', 'vary', 'write', 'give', 'make', 'start',
            'use', 'slow', 'break', 'do', 'answer', 'show', 'include',
            'focus', 'anchor', 'mention', 'ground', 'have', 'hold', 'end',
            'skip', 'prefer', 'avoid', 'resist', 'stay', 'allow',
        }
        for cue in STYLE_CUES:
            first = cue.split(' ', 1)[0].lower()
            assert first in first_words, cue


class TestStyleCuePicker:
    def test_never_repeats_the_previous_cue(self):
        picker = StyleCuePicker(rng=random.Random(1234))
        previous = None
        for _ in range(200):
            cue = picker.next()
            assert cue != previous
            previous = cue

    def test_peek_is_stable_and_next_consumes_it(self):
        picker = StyleCuePicker(rng=random.Random(7))
        peeked = picker.peek()
        assert picker.peek() == peeked
        assert picker.next() == peeked

    def test_rotation_advances_after_next(self):
        picker = StyleCuePicker(rng=random.Random(7))
        first = picker.next()
        assert picker.peek() != first

    def test_single_cue_pool_still_works(self):
        picker = StyleCuePicker(rng=random.Random(0), cues=('only one',))
        assert picker.next() == 'only one'
        assert picker.next() == 'only one'

    def test_empty_pool_is_rejected(self):
        with pytest.raises(ValueError):
            StyleCuePicker(rng=random.Random(0), cues=())


class TestNaturalWritingTemplate:
    def test_registered_as_builtin(self):
        tpl = get_template(NATURAL_WRITING_ID)
        assert tpl is not None
        assert tpl.name == 'Natural Writing'
        assert tpl.builtin

    def test_listed_first_among_builtins(self):
        builtins = builtin_templates()
        assert builtins[0].id == NATURAL_WRITING_ID
        assert NATURAL_WRITING_ID in [t.id for t in all_templates()]

    def test_content_uses_chat_macros(self):
        assert '{{char}}' in NATURAL_WRITING_MAIN
        assert '{{user}}' in NATURAL_WRITING_MAIN

    def test_content_preaches_plain_prose(self):
        lowered = NATURAL_WRITING_MAIN.lower()
        assert '*asterisks*' not in NATURAL_WRITING_MAIN
        assert '"quotes"' in NATURAL_WRITING_MAIN
        assert 'vary your replies from turn to turn' in lowered

    def test_post_history_carries_the_style_guardrail(self):
        lowered = NATURAL_WRITING_POST_HISTORY.lower()
        assert 'style guardrail' in lowered
        assert 'vary the shape of your reply' in lowered
        assert 'stock ai phrasing' in lowered

    def test_macros_resolve_in_the_chat_path(self):
        card = CharacterCard(name='Aria')
        system = resolve_system_prompt(card, 'Bob', chat_template=NATURAL_WRITING_MAIN)
        assert "Write Aria's next reply" in system
        assert 'between Aria and Bob' in system
        assert '{{char}}' not in system
        assert '{{user}}' not in system


class TestDefaultChatSystem:
    def test_no_asterisk_format_mandate(self):
        assert '*asterisks*' not in DEFAULT_CHAT_SYSTEM
        assert '"quotes"' in DEFAULT_CHAT_SYSTEM

    def test_variation_guidance_present(self):
        lowered = DEFAULT_CHAT_SYSTEM.lower()
        assert 'vary your replies from turn to turn' in lowered
        assert 'stock ai phrasing' in lowered

    def test_macro_conventions_unchanged(self):
        assert '{name}' in DEFAULT_CHAT_SYSTEM
        assert '{{{{user}}}}' in DEFAULT_CHAT_SYSTEM

    def test_leaked_macros_render_like_before(self):
        card = CharacterCard(name='Aria')
        system = resolve_system_prompt(card, 'Bob', chat_template=DEFAULT_CHAT_SYSTEM)
        assert 'roleplaying as Aria' in system
        # The format-escaped macro survives as a literal {{user}} macro.
        assert '{{user}}' in system
        assert 'Bob' not in system


class TestTabStyleVariation:
    @pytest.fixture
    def fake_settings(self, monkeypatch) -> _FakeSettings:
        fake = _FakeSettings({
            'api/active_provider': 'LM Studio',
            'api/providers/LM Studio/base_url': 'http://localhost:1234/v1',
            'api/providers/LM Studio/model': 'm',
        })
        monkeypatch.setattr('src.settings_manager._get_settings', lambda: fake)
        return fake

    @pytest.fixture
    def tab(self, qapp, tmp_path, fake_settings):
        from src.database import LibraryDatabase
        from src.ui.test_tab import TestTab

        db = LibraryDatabase(str(tmp_path / 'lib.db'))
        t = TestTab(db)
        t._card = CharacterCard(name='Aria')
        yield t
        t._sampling_save_timer.stop()
        t.deleteLater()

    def test_toggle_defaults_on(self, tab):
        assert tab._style_variation is True
        assert tab._vary_check.isChecked()

    def test_note_rotates_without_repeating(self, tab):
        from itertools import pairwise

        notes = [tab._style_note(consume=True) for _ in range(30)]
        assert all(n.startswith('Style note for this reply only: ') for n in notes)
        assert all(a != b for a, b in pairwise(notes))

    def test_peek_shows_what_the_next_request_sends(self, tab):
        peeked = tab._style_note()
        assert tab._style_note() == peeked
        assert tab._style_note(consume=True) == peeked
        assert tab._style_note(consume=False) != peeked

    def test_note_macros_are_substituted(self, tab, monkeypatch):
        monkeypatch.setattr(
            tab._style_picker, '_cues',
            ('Open with {{char}} talking to {{user}}.',),
        )
        note = tab._style_note(consume=True)
        assert 'Aria talking to User' in note

    def test_toggle_off_sends_no_note_and_persists(self, tab, fake_settings):
        tab._vary_check.setChecked(False)
        assert tab._style_note(consume=True) == ''
        assert load_test_settings()['style_variation'] is False
        tab._vary_check.setChecked(True)
        assert tab._style_note(consume=True) != ''
        assert load_test_settings()['style_variation'] is True

    def test_preview_shows_the_next_note(self, tab):
        peeked = tab._style_note(consume=False)
        preview = tab._build_preview({}, '')
        block = preview.block_by_label('Style cue (this reply)')
        assert block is not None
        assert peeked in block.text
        # The note is its own block now, not folded into the jailbreak.
        jailbreak_block = preview.block_by_label('Jailbreak')
        assert jailbreak_block is None or peeked not in jailbreak_block.text

    def test_preview_payload_carries_the_note_as_its_own_message(self, tab):
        peeked = tab._style_note(consume=False)
        tab._jailbreak = 'Stay in character.'
        preview = tab._build_preview({}, tab._jailbreak)
        trailing = [m for m in preview.messages if m.get('role') == 'system'][1:]
        assert [m['content'] for m in trailing][-1] == peeked
        assert 'Stay in character.' in [m['content'] for m in trailing][-2]

    def test_preview_has_no_note_when_off(self, tab):
        tab._vary_check.setChecked(False)
        preview = tab._build_preview({}, '')
        assert preview.block_by_label('Jailbreak') is None
        assert preview.block_by_label('Style cue (this reply)') is None

    def test_token_count_includes_the_note(self, tab):
        """The token label budgets the note like the real payload does."""
        from src.chat_builder import build_context_plan

        tab._messages = [{'role': 'user', 'content': 'hello'}]
        note = tab._style_note(consume=False)
        assert note
        with_note = build_context_plan(
            tab._card, tab._messages, jailbreak='', style_note=note,
            token_fn=len,
        )
        without_note = build_context_plan(
            tab._card, tab._messages, jailbreak='', style_note='',
            token_fn=len,
        )
        assert with_note.total_tokens == without_note.total_tokens + len(note)
        titles = [s.title for s in with_note.sections]
        assert titles[-1] == 'Style cue (this reply)'

    def test_vary_tooltip_names_the_next_directive(self, tab):
        tooltip = tab._vary_check.toolTip()
        assert 'Next directive:' in tooltip
        # The raw cue (macros visible), not a substituted variant that could
        # drift from what the next request actually sends.
        assert tab._style_picker.peek() in tooltip
        tab._vary_check.setChecked(False)
        assert 'Currently off' in tab._vary_check.toolTip()

    def test_no_note_without_a_card(self, tab):
        tab._card = None
        assert tab._style_note(consume=True) == ''

    def test_send_path_passes_the_note_as_its_own_block(
        self, qapp, tmp_path, fake_settings, monkeypatch,
    ):
        """The real send path: the note reaches the client separately."""
        from src.database import LibraryDatabase
        from src.ui import test_tab

        calls: list[dict] = []

        class RecordingClient:
            def __init__(self, preset):
                self.preset = preset

            def generate_chat(self, messages, system, stream=False, **kwargs):
                calls.append(dict(kwargs))
                yield 'ok'

            def cancel(self):
                pass

        monkeypatch.setattr(test_tab, 'AIClient', RecordingClient)
        db = LibraryDatabase(str(tmp_path / 'lib.db'))
        chat_tab = test_tab.TestTab(db)
        chat_tab._current_id = 1
        chat_tab._card = CharacterCard(name='Aria')
        chat_tab._jailbreak = 'Stay in character.'
        chat_tab._messages = [{'role': 'user', 'content': 'hello'}]
        try:
            chat_tab._start_generation()
            worker = chat_tab._worker
            assert worker is not None
            worker.wait(5000)
            assert calls, 'generate_chat was never called'
            kwargs = calls[-1]
            assert kwargs['style_note'].startswith('Style note for this reply only:')
            # The note must NOT be folded into the jailbreak any more: the
            # wire sends it as its own trailing system block.
            assert 'Style note' not in kwargs['jailbreak']
            assert kwargs['jailbreak'] == 'Stay in character.'
        finally:
            chat_tab._sampling_save_timer.stop()
            chat_tab.deleteLater()

    def test_wire_payload_places_the_note_last(self):
        """generate_chat: the style note is the final trailing system block."""
        from unittest.mock import MagicMock, patch

        from src.ai_client import AIClient, APIPreset

        preset = APIPreset(name='Test', base_url='http://localhost', api_key='', model='m')
        client = AIClient(preset)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_lines.return_value = iter([b'data: [DONE]'])
        mock_resp.headers = {'content-type': 'text/event-stream'}
        mock_session = MagicMock()
        mock_session.post.return_value = mock_resp
        with patch('src.ai_client.requests.Session', return_value=mock_session):
            list(client.generate_chat(
                [{'role': 'user', 'content': 'hi'}], 'sys', stream=True,
                jailbreak='Stay in character.',
                style_note='Style note for this reply only: test cue',
            ))
        sent = mock_session.post.call_args.kwargs['json']['messages']
        assert sent[-1] == {
            'role': 'system', 'content': 'Style note for this reply only: test cue',
        }
        assert sent[-2] == {'role': 'system', 'content': 'Stay in character.'}
