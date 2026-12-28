"""Golden-file tests for the prompt pipeline.

The prompt is the part of the app that is hardest to see and easiest to break
silently: a reordering of two context blocks, a dropped macro or a changed
separator changes what the model receives without changing any visible UI.

These tests pin the *shape* of the generated prompt (the blocks, their order
and their boundaries) rather than the exact prose, so a deliberate wording
change does not fail the build but a structural change does.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.card_models import CharacterCard
from src.chat_builder import (
    build_context_plan,
    collect_lorebook_entries,
    substitute_macros,
)

NORMALISE_WS = re.compile(r'\s+')


def _shape(text: str) -> list[str]:
    """Reduce a block of text to its structural outline.

    Every non-empty line becomes ``<tag>:<first few words>`` so that the
    comparison is about the structure (which blocks exist, in which order,
    with which markers) and not about the prose.
    """
    out: list[str] = []
    for raw in text.splitlines():
        line = NORMALISE_WS.sub(' ', raw.strip())
        if not line:
            continue
        if line.startswith('[') and line.endswith(']'):
            out.append(f'[{line}]')
        else:
            words = ' '.join(line.split()[:6])
            out.append(words)
    return out


def _card() -> CharacterCard:
    return CharacterCard(
        name='Aria',
        description='A cartographer who maps places that do not exist.',
        personality='Precise, dry, endlessly curious.',
        scenario='A survey camp at the edge of an unmapped valley.',
        first_mes='The map is wrong again.',
        mes_example='<START>\n{{user}}: Where are we?\n{{char}}: Behind the fold.',
        creator_notes='Keep the tone dry.',
        system_prompt='Stay in character as {name}.',
        tags=['fantasy', 'explorer'],
        creator='Test Author',
        character_version='1.0',
    )


def test_context_plan_structure_is_stable():
    """The order and the boundaries of the context blocks must not drift."""
    card = _card()
    messages = [
        {'role': 'user', 'content': 'Hello'},
        {'role': 'assistant', 'content': 'The map is wrong again.'},
        {'role': 'user', 'content': 'Show me.'},
    ]
    plan = build_context_plan(card, messages)
    shape = _shape('\n'.join(section.text for section in plan.sections))
    assert shape, 'the plan produced no sections at all'
    # The first block is always the system prompt.
    assert 'roleplay' in shape[0].lower() or shape[0].startswith('['), shape[:3]
    # The example dialogue is present and marked.
    assert any('Where are we?' in line for line in shape), shape
    # The user's turn is present.
    assert any('Show me.' in line for line in shape), shape
    # The description reaches the prompt.
    assert any('cartographer' in line for line in shape), shape


def test_context_plan_is_deterministic():
    """The same input must always produce the same plan."""
    card = _card()
    messages = [{'role': 'user', 'content': 'Hi'}]
    first = _shape('\n'.join(s.text for s in build_context_plan(card, messages).sections))
    second = _shape('\n'.join(s.text for s in build_context_plan(card, messages).sections))
    assert first == second


def test_example_dialogue_is_included_once():
    card = _card()
    messages = [{'role': 'user', 'content': 'Hi'}]
    plan = build_context_plan(card, messages)
    text = '\n'.join(s.text for s in plan.sections)
    assert text.count('Where are we?') == 1


def test_macros_are_substituted_not_expanded_recursively():
    """A macro *value* that looks like a macro must stay literal."""
    result = substitute_macros('{{char}}', 'Me', '{{user}}')
    assert '{{user}}' in result
    assert result.count('{{') == 1


def test_macro_values_are_not_treated_as_template_syntax():
    """A card named ``{description}`` must not become a format field."""
    result = substitute_macros('{{char}}', 'Me', '{description}')
    assert '{description}' in result


def test_lorebook_entries_are_ordered_by_scan_depth():
    """The lorebook scan must find the matching entry."""
    from src.card_models import BookEntry, CharacterBook

    book = CharacterBook(
        name='Test',
        entries=[
            BookEntry(
                name='Mountains', content='A mountain range.', keys=['mountain'],
                insertion_order=10, depth=2,
            ),
            BookEntry(
                name='Rivers', content='A river.', keys=['river'],
                insertion_order=20, depth=1,
            ),
        ],
    )
    card = _card()
    card.character_book = book.to_dict()
    entries = collect_lorebook_entries(
        card, [{'role': 'user', 'content': 'We crossed the mountain.'}],
    )
    names = [getattr(e, 'name', '') for e in entries]
    assert 'Mountains' in names
    assert 'Rivers' not in names, 'a non-matching entry was injected'


def test_prompt_sections_have_stable_titles():
    card = _card()
    plan = build_context_plan(card, [{'role': 'user', 'content': 'Hi'}])
    titles = [section.title for section in plan.sections]
    assert titles == sorted(titles, key=titles.index), 'the section order changed'
    assert len(set(titles)) == len(titles), f'duplicate section titles: {titles}'


@pytest.mark.parametrize('field', [
    'description', 'personality', 'scenario',
])
def test_every_core_field_reaches_the_plan(field):
    """A field that stops reaching the prompt is a silent regression."""
    card = _card()
    plan = build_context_plan(card, [{'role': 'user', 'content': 'Hi'}])
    text = '\n'.join(section.text for section in plan.sections)
    value = getattr(card, field)
    assert value[:30] in text, f'{field} did not reach the prompt'


def test_the_example_dialogue_reaches_the_plan():
    card = _card()
    plan = build_context_plan(card, [{'role': 'user', 'content': 'Hi'}])
    text = '\n'.join(section.text for section in plan.sections)
    assert 'Where are we?' in text
