"""Tests for the prompt preview, the sync diff, the semantic search and the
persona pairings.

The autouse ``isolated_app_home`` fixture in ``tests/conftest.py`` already
points ``ST_EXPLORER_HOME`` at a per-test temp directory, so nothing here
touches the real app data - no extra home fixture is needed.

Nothing in this module touches the network: the embedding backend is always
injected as a fake, and the two tests that exercise the real
:func:`src.semantic_search.embed_text` replace ``requests.post`` with a
function that fails the test if it is ever called.
"""
from __future__ import annotations

import json

import pytest
import requests

from src.card_models import BookEntry, CharacterBook, CharacterCard
from src.persona_pairings import (
    delete_pairing,
    export_pairings,
    get_pairing,
    import_pairings,
    list_pairings,
    make_pairing,
    pairing_greeting,
    save_pairing,
)
from src.prompt_preview import build_preview
from src.semantic_search import (
    build_index,
    cosine_similarity,
    embed_text,
    search,
    semantic_or_keyword_search,
)
from src.sync_diff import diff_cards, diff_lorebooks, summarize_diffs


def _tokens(text: str) -> int:
    """A deterministic stand-in for the BPE token counter."""
    return len(text.split())


def _card(**overrides) -> CharacterCard:
    """A small card with every prompt field filled in."""
    card = CharacterCard(
        name='Aria',
        description='A smuggler pilot.',
        personality='Bold, witty',
        scenario='Docking bay 7',
        first_mes='Ready to fly?',
        mes_example='<START>\n{{user}}: Hi\n{{char}}: Hello.',
        system_prompt='Stay in character.',
        creator_notes='Notes.',
        creator='Tester',
        character_version='1.0',
        tags=['space', 'pilot'],
    )
    for key, value in overrides.items():
        setattr(card, key, value)
    return card


def _remote_card(**overrides) -> dict:
    """The same card in the SillyTavern V2 spec shape."""
    data = {
        'name': 'Aria',
        'description': 'A smuggler pilot.',
        'personality': 'Bold, witty',
        'scenario': 'Docking bay 7',
        'first_mes': 'Ready to fly?',
        'mes_example': '<START>\n{{user}}: Hi\n{{char}}: Hello.',
        'creator_notes': 'Notes.',
        'system_prompt': 'Stay in character.',
        'post_history_instructions': '',
        'creator': 'Tester',
        'character_version': '1.0',
        'tags': ['space', 'pilot'],
    }
    data.update(overrides)
    return {
        'spec': 'chara_card_v2',
        'spec_version': '2.0',
        'name': data['name'],
        'data': data,
    }


# ---------------------------------------------------------------------------
# src/prompt_preview.py
# ---------------------------------------------------------------------------

class TestPromptPreview:

    def test_every_prompt_part_gets_a_labelled_block(self):
        preview = build_preview(
            _card(),
            [
                {'role': 'user', 'content': 'Hello there'},
                {'role': 'assistant', 'content': 'Hi! Ready to fly?'},
            ],
            system_prompt='Main prompt.',
            context_limit=4096,
            personas=[{'name': 'Ann', 'text': 'A courier pilot'}],
            token_fn=_tokens,
        )
        labels = [block.label for block in preview.blocks]
        assert 'System prompt' in labels
        assert 'Description' in labels
        assert 'Personality' in labels
        assert 'Scenario' in labels
        assert 'User persona (Ann)' in labels
        assert 'Chat history 1 (user)' in labels
        assert 'Chat history 2 (assistant)' in labels
        assert preview.context_limit == 4096

    def test_token_counts_add_up_and_drive_the_pressure(self):
        preview = build_preview(
            _card(),
            [{'role': 'user', 'content': 'Hello there'}],
            system_prompt='Main prompt.',
            context_limit=100,
            token_fn=_tokens,
        )
        assert preview.total_tokens == sum(b.tokens for b in preview.blocks)
        assert preview.pressure == pytest.approx(preview.total_tokens / 100)
        for block in preview.blocks:
            assert block.tokens == _tokens(block.text)

    def test_the_payload_is_assembled_and_the_system_text_matches_it(self):
        preview = build_preview(
            _card(),
            [{'role': 'user', 'content': 'Hello there'}],
            system_prompt='Main prompt.',
            token_fn=_tokens,
        )
        assert preview.messages[0]['role'] == 'system'
        assert preview.system_text == preview.messages[0]['content']
        assert 'Main prompt.' in preview.system_text
        assert 'Stay in character.' in preview.system_text
        assert preview.messages[-1]['role'] == 'user'

    def test_the_activated_character_book_is_shown(self):
        card = _card(character_book={
            'name': 'Lore',
            'entries': [{
                'keys': ['moon'],
                'content': 'The moon is a liar.',
                'enabled': True,
            }],
        })
        preview = build_preview(
            card,
            [{'role': 'user', 'content': 'Tell me about the moon'}],
            system_prompt='Main prompt.',
            token_fn=_tokens,
        )
        block = preview.block_by_label('Character book')
        assert block is not None
        assert 'The moon is a liar.' in block.text

    def test_the_author_note_is_reported_as_a_context_injection(self):
        preview = build_preview(
            _card(),
            [{'role': 'user', 'content': 'Hi'}],
            system_prompt='Main prompt.',
            author_note='Keep it short.',
            token_fn=_tokens,
        )
        injections = [b for b in preview.blocks if b.role == 'context']
        assert len(injections) == 1
        assert 'Keep it short.' in injections[0].text
        assert 'Author' in injections[0].label

    def test_extra_depth_injections_are_previewed(self):
        preview = build_preview(
            _card(),
            [{'role': 'user', 'content': 'Hi'}],
            system_prompt='Main prompt.',
            depth_injections=[
                {'depth': 1, 'role': 'system', 'content': 'Injected text.',
                 'title': 'Custom'},
            ],
            token_fn=_tokens,
        )
        injections = [b for b in preview.blocks if b.role == 'context']
        assert len(injections) == 1
        assert 'Injected text.' in injections[0].text

    def test_an_over_long_history_is_trimmed_to_the_context_window(self):
        history = [
            {'role': 'user', 'content': f'message {i} ' * 50}
            for i in range(20)
        ]
        preview = build_preview(
            _card(), history, system_prompt='Main prompt.',
            context_limit=200, token_fn=_tokens,
        )
        assert preview.total_tokens > preview.context_limit
        assert preview.pressure > 1.0
        # The system message and the newest turn survive; the rest is cut.
        assert len(preview.messages) < len(history) + 1

    def test_a_missing_card_yields_an_empty_preview(self):
        preview = build_preview(None, [], context_limit=512, token_fn=_tokens)
        assert preview.blocks == []
        assert preview.messages == []
        assert preview.total_tokens == 0
        assert preview.context_limit == 512


# ---------------------------------------------------------------------------
# src/sync_diff.py
# ---------------------------------------------------------------------------

class TestSyncDiff:

    def test_only_the_changed_field_is_reported(self):
        diff = diff_cards(_card(), _remote_card(description='A retired smuggler.'))
        changed = {f.field for f in diff.fields if f.changed}
        assert changed == {'description'}
        assert diff.has_changes
        assert diff.card_name == 'Aria'
        assert not diff.local_only
        assert not diff.remote_only

    def test_identical_cards_have_no_changes(self):
        diff = diff_cards(_card(), _remote_card())
        assert not diff.has_changes
        assert diff.changed_fields == []

    def test_the_card_id_is_taken_from_a_database_row(self):
        row = {'id': 42, 'name': 'Aria', 'description': 'A smuggler pilot.'}
        diff = diff_cards(row, _remote_card())
        assert diff.card_id == 42

    def test_a_missing_side_is_flagged(self):
        local = diff_cards(_card(), None)
        assert local.local_only
        assert not local.remote_only
        assert local.has_changes
        remote = diff_cards(None, _remote_card())
        assert remote.remote_only
        assert not remote.local_only
        assert remote.has_changes

    def test_the_character_book_is_compared_as_canonical_json(self):
        book = {'name': 'Lore', 'entries': [{'keys': ['moon'], 'content': 'A'}]}
        local = _card(character_book=book)
        changed = diff_cards(local, _remote_card(character_book={
            'name': 'Lore', 'entries': [{'keys': ['moon'], 'content': 'B'}],
        }))
        book_diff = next(f for f in changed.fields if f.field == 'character_book')
        assert book_diff.changed
        # A different key order is not a change.
        same = diff_cards(local, _remote_card(character_book={
            'entries': [{'content': 'A', 'keys': ['moon']}], 'name': 'Lore',
        }))
        assert not same.has_changes

    def test_only_the_requested_fields_are_compared(self):
        diff = diff_cards(
            _card(), _remote_card(description='Other'), fields=['name'],
        )
        assert [f.field for f in diff.fields] == ['name']
        assert not diff.has_changes

    def test_lorebook_entries_are_compared_attribute_by_attribute(self):
        local = CharacterBook(name='Lore', entries=[BookEntry(
            name='Moon', keys=['moon'], content='A', insertion_order=10,
            position='before_char', depth=4, role=0,
        )])
        remote = CharacterBook(name='Lore', entries=[BookEntry(
            name='Moon', keys=['moon'], content='B', insertion_order=10,
            position='before_char', depth=4, role=0,
        )])
        diff = diff_lorebooks(local, remote)
        changed = {f.field for f in diff.fields if f.changed}
        assert changed == {'entry[Moon].content'}
        assert diff.has_changes
        assert diff.card_name == 'Lore'

    def test_matching_lorebooks_have_no_changes(self):
        local = CharacterBook(name='Lore', entries=[BookEntry(
            name='Moon', keys=['moon'], content='A', insertion_order=10,
            position='before_char', depth=4, role=0,
        )])
        remote = CharacterBook(name='Lore', entries=[BookEntry(
            name='Moon', keys=['moon'], content='A', insertion_order=10,
            position='before_char', depth=4, role=0,
        )])
        assert not diff_lorebooks(local, remote).has_changes

    def test_an_entry_only_on_one_side_is_reported(self):
        remote = CharacterBook(name='Lore', entries=[BookEntry(
            name='Moon', keys=['moon'], content='A',
        )])
        diff = diff_lorebooks(CharacterBook(name='Lore'), remote)
        assert any(f.field == 'entry[Moon]' and f.changed for f in diff.fields)
        assert diff.has_changes

    def test_the_summary_counts_the_differences(self):
        assert summarize_diffs([]) == 'No differences.'
        diff = diff_cards(_card(), _remote_card(description='Other'))
        summary = summarize_diffs([diff])
        assert '1 item(s) compared' in summary
        assert '1 with changes' in summary
        assert '1 differing field(s)' in summary


# ---------------------------------------------------------------------------
# src/semantic_search.py
# ---------------------------------------------------------------------------

def _fake_embedder(mapping: dict[str, list[float]]):
    """An embedder that returns a fixed vector for a known substring."""
    def embed(text: str):
        for needle, vector in mapping.items():
            if needle in text:
                return list(vector)
        return [0.0, 0.0]
    return embed


class TestSemanticSearch:

    def test_cosine_similarity(self):
        assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
        assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
        assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
        assert cosine_similarity([1.0], [1.0, 2.0]) == 0.0
        assert cosine_similarity([], []) == 0.0

    def test_build_index_uses_the_injected_embedder(self):
        cards = [
            {'id': 1, 'name': 'Aria', 'description': 'A smuggler pilot.'},
            {'id': 2, 'name': 'Borin', 'description': 'A dwarven smith.'},
        ]
        index = build_index(
            cards,
            embedder=_fake_embedder({'Aria': [1.0, 0.0], 'Borin': [0.0, 1.0]}),
        )
        assert index.card_ids == [1, 2]
        assert index.vectors[1] == [1.0, 0.0]
        assert index.vectors[2] == [0.0, 1.0]

    def test_a_failing_embedder_skips_the_card_instead_of_raising(self):
        def embed(text: str):
            if 'Borin' in text:
                raise RuntimeError('no embeddings today')
            return [1.0, 0.0]

        index = build_index(
            [{'id': 1, 'name': 'Aria'}, {'id': 2, 'name': 'Borin'}],
            embedder=embed,
        )
        assert index.card_ids == [1]
        assert 2 not in index.vectors

    def test_search_ranks_the_closest_card_first(self):
        cards = [
            {'id': 1, 'name': 'Aria', 'description': 'A smuggler pilot.'},
            {'id': 2, 'name': 'Borin', 'description': 'A dwarven smith.'},
        ]
        embedder = _fake_embedder({
            'Aria': [1.0, 0.0], 'Borin': [0.0, 1.0], 'smuggler': [1.0, 0.0],
        })
        index = build_index(cards, embedder=embedder)
        results = search('a smuggler', index, cards, embedder=embedder)
        assert results[0][0] == 1
        assert results[0][1] > results[1][1]
        assert results[0][1] == pytest.approx(1.0)

    def test_search_without_an_index_returns_nothing(self):
        assert search('a smuggler', None, [{'id': 1, 'name': 'Aria'}]) == []

    def test_the_keyword_fallback_finds_the_card(self):
        cards = [
            {'id': 1, 'name': 'Aria the Smuggler', 'description': 'A pilot.'},
            {'id': 2, 'name': 'Borin', 'description': 'A smith.'},
        ]
        results = semantic_or_keyword_search('smuggler', cards)
        assert results[0] == (1, pytest.approx(1.0))
        assert all(card_id == 1 for card_id, _ in results)

    def test_the_semantic_path_wins_when_an_index_is_available(self):
        cards = [
            {'id': 1, 'name': 'Aria', 'description': 'A smuggler pilot.'},
            {'id': 2, 'name': 'Borin', 'description': 'A dwarven smith.'},
        ]
        embedder = _fake_embedder({
            'Aria': [1.0, 0.0], 'Borin': [0.0, 1.0], 'dwarf': [0.0, 1.0],
        })
        index = build_index(cards, embedder=embedder)
        results = semantic_or_keyword_search(
            'dwarf smith', cards, index, embedder=embedder,
        )
        assert results[0][0] == 2

    def test_embed_text_never_calls_the_network_without_a_provider(self, monkeypatch):
        def boom(*args, **kwargs):
            raise AssertionError('embed_text must not reach the network here')

        monkeypatch.setattr('requests.post', boom)
        monkeypatch.setattr(
            'src.settings_manager.load_api_settings',
            lambda: {'base_url': '', 'api_key': ''},
        )
        assert embed_text('hello') is None
        assert embed_text('') is None

    def test_embed_text_survives_a_failing_request(self, monkeypatch):
        def boom(*args, **kwargs):
            raise requests.ConnectionError('offline')

        monkeypatch.setattr('requests.post', boom)
        monkeypatch.setattr(
            'src.settings_manager.load_api_settings',
            lambda: {'base_url': 'https://example.invalid/v1', 'api_key': 'secret'},
        )
        assert embed_text('hello') is None


# ---------------------------------------------------------------------------
# src/persona_pairings.py
# ---------------------------------------------------------------------------

class TestPersonaPairings:

    def test_a_saved_pairing_is_listed(self):
        pairing = make_pairing(7, 'Aria', 'Ann', 'A courier pilot\nSecond line')
        assert save_pairing(pairing)
        stored = list_pairings()
        assert len(stored) == 1
        assert stored[0].id == pairing.id
        assert stored[0].card_id == 7
        assert stored[0].card_name == 'Aria'
        assert stored[0].persona_name == 'Ann'
        assert stored[0].persona_text.startswith('A courier pilot')

    def test_saving_twice_replaces_the_pairing(self):
        pairing = make_pairing(7, 'Aria', 'Ann', 'text')
        assert save_pairing(pairing)
        pairing.notes = 'updated'
        assert save_pairing(pairing)
        stored = list_pairings()
        assert len(stored) == 1
        assert stored[0].notes == 'updated'

    def test_a_pairing_can_be_fetched_and_deleted(self):
        pairing = make_pairing(7, 'Aria', 'Ann', 'text')
        save_pairing(pairing)
        found = get_pairing(pairing.id)
        assert found is not None
        assert found.card_id == 7
        assert get_pairing('does-not-exist') is None
        assert get_pairing('') is None
        assert delete_pairing(pairing.id)
        assert list_pairings() == []
        assert not delete_pairing(pairing.id)

    def test_export_and_import_round_trip(self):
        first = make_pairing(1, 'Aria', 'Ann', 'text one')
        second = make_pairing(2, 'Borin', 'Bo', 'text two')
        save_pairing(first)
        save_pairing(second)

        exported = export_pairings()
        data = json.loads(exported)
        assert len(data) == 2

        for pairing in list_pairings():
            delete_pairing(pairing.id)
        assert list_pairings() == []

        assert import_pairings(exported) == 2
        assert len(list_pairings()) == 2

    def test_importing_garbage_never_raises(self):
        assert import_pairings('') == 0
        assert import_pairings('not json at all') == 0
        assert import_pairings('{"pairings": "nope"}') == 0
        assert import_pairings('[{"card_id": 1}]') == 0
        assert import_pairings('[1, 2, 3]') == 0
        assert list_pairings() == []

    def test_an_imported_pairing_replaces_the_stored_one(self):
        pairing = make_pairing(1, 'Aria', 'Ann', 'text')
        save_pairing(pairing)
        payload = json.dumps([{
            'id': pairing.id,
            'card_id': 1,
            'card_name': 'Aria',
            'persona_name': 'Ann',
            'persona_text': 'changed',
            'created_at': pairing.created_at,
            'notes': '',
        }])
        assert import_pairings(payload) == 1
        stored = list_pairings()
        assert len(stored) == 1
        assert stored[0].persona_text == 'changed'

    def test_the_greeting_is_the_first_non_empty_line(self):
        pairing = make_pairing(
            1, 'Aria', 'Ann', '\n\n  Hello from the cockpit.\nMore text',
        )
        assert pairing_greeting(pairing) == 'Hello from the cockpit.'
        blank = make_pairing(1, 'Aria', 'Ann', '   \n  ')
        assert pairing_greeting(blank) == ''
