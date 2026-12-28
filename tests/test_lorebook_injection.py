from __future__ import annotations

from src.card_models import BookEntry, CharacterBook, CharacterCard
from src.chat_builder import (
    DEFAULT_LOREBOOK_SCAN_DEPTH,
    MAX_LOREBOOK_PASSES,
    apply_lorebook,
    collect_lorebook_entries,
    match_book_entries,
)


def make_book(entries: list[BookEntry], **kwargs) -> CharacterBook:
    return CharacterBook(entries=entries, **kwargs)


def make_entry(
    name='entry',
    keys=None,
    content='lore text',
    enabled=True,
    insertion_order=0,
    case_sensitive=False,
    match_whole_words=False,
) -> BookEntry:
    return BookEntry(
        name=name,
        keys=keys or [],
        content=content,
        enabled=enabled,
        insertion_order=insertion_order,
        case_sensitive=case_sensitive,
        match_whole_words=match_whole_words,
    )


def make_card(book: CharacterBook | None) -> CharacterCard:
    card = CharacterCard(name='Hero')
    card.character_book = book.to_dict() if book is not None else None
    return card


def msg(role: str, content: str) -> dict:
    return {'role': role, 'content': content}


class TestEntryMatching:
    def test_key_match(self):
        entry = make_entry(keys=['dragon'])
        assert match_book_entries(make_book([entry]), 'A dragon appears') == [(0, entry)]

    def test_no_match(self):
        entry = make_entry(keys=['dragon'])
        assert match_book_entries(make_book([entry]), 'A knight appears') == []

    def test_case_insensitive_by_default(self):
        entry = make_entry(keys=['Dragon'])
        assert match_book_entries(make_book([entry]), 'a DRAGON appears') != []

    def test_case_sensitive_flag(self):
        entry = make_entry(keys=['Dragon'], case_sensitive=True)
        assert match_book_entries(make_book([entry]), 'a dragon appears') == []
        assert match_book_entries(make_book([entry]), 'a Dragon appears') != []

    def test_whole_words(self):
        entry = make_entry(keys=['king'], match_whole_words=True)
        assert match_book_entries(make_book([entry]), 'the kingdom falls') == []
        assert match_book_entries(make_book([entry]), 'the king falls') != []

    def test_whole_words_with_edge_punctuation(self):
        """Regression: \\b needs a word/non-word transition, so keys starting
        or ending with a non-word character could never match."""
        for key in ('.hack', 'C++', '#tag'):
            entry = make_entry(keys=[key], match_whole_words=True)
            assert match_book_entries(
                make_book([entry]), f'play {key} now',
            ) != [], f'{key!r} should match with whole-word on'
        entry = make_entry(keys=['.hack'], match_whole_words=True)
        assert match_book_entries(make_book([entry]), 'play x.hackx now') == []

    def test_substring_without_whole_words(self):
        entry = make_entry(keys=['king'], match_whole_words=False)
        assert match_book_entries(make_book([entry]), 'the kingdom falls') != []

    def test_multiple_keys_any_match(self):
        entry = make_entry(keys=['sword', 'shield'])
        assert match_book_entries(make_book([entry]), 'he raises his shield') != []

    def test_disabled_entries_skipped(self):
        entry = make_entry(keys=['dragon'], enabled=False)
        assert match_book_entries(make_book([entry]), 'a dragon appears') == []

    def test_empty_content_skipped(self):
        entry = make_entry(keys=['dragon'], content='   ')
        assert match_book_entries(make_book([entry]), 'a dragon appears') == []

    def test_empty_keys_skipped(self):
        entry = make_entry(keys=['', '  '])
        assert match_book_entries(make_book([entry]), 'anything') == []

    def test_regex_metacharacters_literal(self):
        entry = make_entry(keys=['a.b'])
        assert match_book_entries(make_book([entry]), 'axb') == []
        assert match_book_entries(make_book([entry]), 'a.b') != []

    def test_exclude_set(self):
        entry = make_entry(keys=['dragon'])
        result = match_book_entries(make_book([entry]), 'a dragon', exclude={0})
        assert result == []

    def test_ordered_by_insertion_order(self):
        low = make_entry(name='low', keys=['a'], insertion_order=5)
        high = make_entry(name='high', keys=['b'], insertion_order=1)
        result = match_book_entries(make_book([low, high]), 'a and b')
        assert [e.name for _, e in result] == ['high', 'low']


class TestScanDepth:
    def test_only_recent_messages_scanned(self):
        entry = make_entry(keys=['dragon'])
        messages = [
            msg('user', 'dragon old history'),
            msg('assistant', 'm1'),
            msg('user', 'm2'),
            msg('assistant', 'm3'),
            msg('user', 'm4'),
        ]
        scan = collect_lorebook_entries(make_card(make_book([entry])), messages)
        assert scan == []  # 'dragon' is outside the default window of 4

    def test_within_window_matches(self):
        entry = make_entry(keys=['dragon'])
        messages = [
            msg('user', 'old'),
            msg('user', 'a dragon appears'),
        ]
        scan = collect_lorebook_entries(make_card(make_book([entry])), messages)
        assert [e.name for e in scan] == ['entry']

    def test_book_scan_depth_override(self):
        entry = make_entry(keys=['dragon'])
        book = make_book([entry], scan_depth=10)
        messages = [msg('user', 'dragon old history')] + [msg('user', f'm{i}') for i in range(8)]
        scan = collect_lorebook_entries(make_card(book), messages)
        assert len(scan) == 1

    def test_default_scan_depth_value(self):
        assert DEFAULT_LOREBOOK_SCAN_DEPTH == 4


class TestRecursion:
    def test_recursive_activation(self):
        first = make_entry(name='first', keys=['dragon'], content='The dragon guards the hoard of gold')
        second = make_entry(name='second', keys=['gold'], content='Gold shines')
        book = make_book([first, second], recursive_scanning=True)
        messages = [msg('user', 'a dragon appears')]
        scan = collect_lorebook_entries(make_card(book), messages)
        assert [e.name for e in scan] == ['first', 'second']

    def test_no_recursion_when_disabled(self):
        first = make_entry(name='first', keys=['dragon'], content='The dragon hoards gold')
        second = make_entry(name='second', keys=['gold'], content='Gold shines')
        book = make_book([first, second], recursive_scanning=False)
        messages = [msg('user', 'a dragon appears')]
        scan = collect_lorebook_entries(make_card(book), messages)
        assert [e.name for e in scan] == ['first']

    def test_mutual_triggers_terminate(self):
        a = make_entry(name='a', keys=['alpha'], content='mentions beta')
        b = make_entry(name='b', keys=['beta'], content='mentions alpha')
        book = make_book([a, b], recursive_scanning=True)
        messages = [msg('user', 'alpha')]
        scan = collect_lorebook_entries(make_card(book), messages)
        assert [e.name for e in scan] == ['a', 'b']

    def test_recursion_pass_cap(self):
        # Chain of 10 entries, each triggering the next: capped at MAX passes.
        entries = [
            make_entry(name=f'e{i}', keys=[f'trigger{i}'], content=f'next trigger{i + 1}')
            for i in range(10)
        ]
        book = make_book(entries, recursive_scanning=True)
        messages = [msg('user', 'trigger0')]
        scan = collect_lorebook_entries(make_card(book), messages)
        assert len(scan) <= MAX_LOREBOOK_PASSES


class TestTokenBudget:
    def _token_fn(self, text: str) -> int:
        return len(text)

    def test_budget_drops_lowest_priority(self):
        e1 = make_entry(name='e1', keys=['a'], content='x' * 10, insertion_order=1)
        e2 = make_entry(name='e2', keys=['b'], content='y' * 10, insertion_order=2)
        book = make_book([e1, e2], token_budget=15)
        messages = [msg('user', 'a and b')]
        scan = collect_lorebook_entries(
            make_card(book), messages, token_fn=self._token_fn,
        )
        assert [e.name for e in scan] == ['e1']

    def test_no_budget_keeps_all(self):
        e1 = make_entry(name='e1', keys=['a'], content='x' * 10, insertion_order=1)
        e2 = make_entry(name='e2', keys=['b'], content='y' * 10, insertion_order=2)
        book = make_book([e1, e2])
        messages = [msg('user', 'a and b')]
        scan = collect_lorebook_entries(
            make_card(book), messages, token_fn=self._token_fn,
        )
        assert [e.name for e in scan] == ['e1', 'e2']

    def test_single_oversized_entry_activates_nothing(self):
        e1 = make_entry(name='e1', keys=['a'], content='x' * 100)
        book = make_book([e1], token_budget=10)
        messages = [msg('user', 'a')]
        scan = collect_lorebook_entries(
            make_card(book), messages, token_fn=self._token_fn,
        )
        assert scan == []


class TestApplyLorebook:
    def test_appends_world_info_block(self):
        entry = make_entry(keys=['dragon'], content='Dragons breathe fire.')
        card = make_card(make_book([entry]))
        messages = [msg('user', 'a dragon appears')]
        result = apply_lorebook('BASE', card, messages)
        assert result == 'BASE\n\n[World Info]\n<card_data>\nDragons breathe fire.\n</card_data>'

    def test_no_match_returns_system_unchanged(self):
        entry = make_entry(keys=['dragon'])
        card = make_card(make_book([entry]))
        messages = [msg('user', 'hello')]
        assert apply_lorebook('BASE', card, messages) == 'BASE'

    def test_none_book_returns_system_unchanged(self):
        card = make_card(None)
        assert apply_lorebook('BASE', card, [msg('user', 'hi')]) == 'BASE'

    def test_empty_system_gets_block_only(self):
        entry = make_entry(keys=['dragon'], content='Fire.')
        card = make_card(make_book([entry]))
        messages = [msg('user', 'a dragon appears')]
        assert apply_lorebook('', card, messages) == '[World Info]\n<card_data>\nFire.\n</card_data>'

    def test_multiple_entries_separated_by_blank_lines(self):
        e1 = make_entry(name='e1', keys=['a'], content='Alpha.', insertion_order=1)
        e2 = make_entry(name='e2', keys=['b'], content='Beta.', insertion_order=2)
        card = make_card(make_book([e1, e2]))
        messages = [msg('user', 'a b')]
        result = apply_lorebook('', card, messages)
        assert result == '[World Info]\n<card_data>\nAlpha.\n\nBeta.\n</card_data>'


class TestExtraBooks:
    def test_extra_book_entries_activate(self):
        card = make_card(None)
        extra = make_book([make_entry(name='x1', keys=['dragon'], content='Extra lore.')])
        messages = [msg('user', 'a dragon appears')]
        scan = collect_lorebook_entries(card, messages, extra_books=[extra])
        assert [e.name for e in scan] == ['x1']

    def test_card_book_scanned_before_extras(self):
        card_entry = make_entry(name='card', keys=['a'], content='Card.')
        card = make_card(make_book([card_entry]))
        extra_entry = make_entry(name='extra', keys=['b'], content='Extra.')
        extra = make_book([extra_entry])
        messages = [msg('user', 'a and b')]
        scan = collect_lorebook_entries(card, messages, extra_books=[extra])
        assert [e.name for e in scan] == ['card', 'extra']

    def test_extra_books_in_given_order(self):
        first = make_book([make_entry(name='first', keys=['k'], content='1.')])
        second = make_book([make_entry(name='second', keys=['k'], content='2.')])
        card = make_card(None)
        scan = collect_lorebook_entries(
            card, [msg('user', 'mention k')], extra_books=[first, second],
        )
        assert [e.name for e in scan] == ['first', 'second']

    def test_budgets_apply_per_book(self):
        # The card book's budget does not clip the extra book's entries.
        big = make_entry(name='big', keys=['a'], content='x' * 100)
        card = make_card(make_book([big], token_budget=10))
        small = make_entry(name='small', keys=['b'], content='y')
        extra = make_book([small])
        messages = [msg('user', 'a b')]
        scan = collect_lorebook_entries(
            card, messages,
            token_fn=lambda t: len(t),
            extra_books=[extra],
        )
        assert [e.name for e in scan] == ['small']

    def test_extra_scan_depth_independent(self):
        entry = make_entry(keys=['dragon'])
        extra = make_book([entry], scan_depth=10)
        card = make_card(None)
        messages = [msg('user', 'dragon long ago')] + [
            msg('user', f'm{i}') for i in range(8)
        ]
        # Default depth (4) would miss it; the extra book's 10 finds it.
        scan = collect_lorebook_entries(card, messages, extra_books=[extra])
        assert len(scan) == 1

    def test_disabled_extra_entries_skipped(self):
        entry = make_entry(keys=['dragon'], enabled=False)
        extra = make_book([entry])
        card = make_card(None)
        scan = collect_lorebook_entries(card, [msg('user', 'dragon')], extra_books=[extra])
        assert scan == []

    def test_non_character_book_objects_ignored(self):
        card = make_card(None)
        scan = collect_lorebook_entries(
            card, [msg('user', 'dragon')], extra_books=['not a book', None],
        )
        assert scan == []

    def test_apply_lorebook_with_extra_books(self):
        card = make_card(make_book([make_entry(keys=['a'], content='Alpha.')]))
        extra = make_book([make_entry(keys=['b'], content='Beta.')])
        result = apply_lorebook(
            'BASE', card, [msg('user', 'a b')], extra_books=[extra],
        )
        assert result == 'BASE\n\n[World Info]\n<card_data>\nAlpha.\n\nBeta.\n</card_data>'
