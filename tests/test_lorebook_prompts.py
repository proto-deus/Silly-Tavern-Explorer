from __future__ import annotations

from src import ai_prompts


def test_lorebook_prompts_include_core_fields():
    system, user = ai_prompts.build_lorebook_prompts(
        'A fantasy kingdom', count='8', length='80',
        extra='Focus on factions',
    )
    assert 'JSON' in system
    assert 'A fantasy kingdom' in user
    assert 'Target number of new entries: 8' in user
    assert '80 words per entry' in user
    assert 'Additional instructions: Focus on factions' in user


def test_lorebook_prompts_card_context():
    card = ai_prompts.CharacterCard(
        name='Aria', description='An elven mage.', scenario='Arcane Academy',
    )
    _system, user = ai_prompts.build_lorebook_prompts('magic schools', card=card)
    assert 'Card context' in user
    assert 'Aria' in user
    assert 'Arcane Academy' in user


def test_lorebook_prompts_existing_entries_block():
    summary = '1. Dragons [dragon]: Big lizards'
    _system, user = ai_prompts.build_lorebook_prompts('more creatures', existing_summary=summary)
    assert 'do NOT duplicate these topics' in user
    assert summary in user


def test_lorebook_prompts_empty_optionals():
    _system, user = ai_prompts.build_lorebook_prompts('concept')
    assert 'Target number' not in user
    assert 'Card context' not in user
    assert 'do NOT duplicate' not in user


def test_lorebook_entry_prompts_fields():
    system, user = ai_prompts.build_lorebook_entry_prompts(
        'The Keep', ['keep', 'castle'],
        book_description='Places of the realm',
        length='50',
        extra='Mention the garrison',
    )
    assert 'ONE lorebook entry' in system or 'one lorebook entry' in system.lower()
    assert '"The Keep"' in user
    assert 'keep, castle' in user
    assert 'Places of the realm' in user
    assert '50 words' in user
    assert 'Mention the garrison' in user


def test_lorebook_entry_prompts_other_entries():
    other = '1. Gate [gate]: The main entrance'
    _system, user = ai_prompts.build_lorebook_entry_prompts(
        'Wall', ['wall'], other_entries=other,
    )
    assert 'Other entries' in user
    assert other in user


def test_templates_override_defaults():
    templates = {'lorebook_system': 'SYS {name}', 'lorebook_user': 'USR'}
    system, user = ai_prompts.build_lorebook_prompts('c', templates=templates)
    # Unknown placeholders resolve to '' rather than raising.  The
    # untrusted-data guard is appended to every system prompt.
    assert system.startswith('SYS ')
    assert ai_prompts.CARD_DATA_GUARD in system
    assert user == 'USR'


def test_prompt_keys_registered():
    for key in ('lorebook_system', 'lorebook_user',
                'lorebook_entry_system', 'lorebook_entry_user'):
        assert key in ai_prompts.PROMPT_KEYS
        assert ai_prompts.default_prompt(key)
