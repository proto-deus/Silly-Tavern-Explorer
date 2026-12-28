from __future__ import annotations


from src.token_counter import count_tokens, _guesstimate, count_card_tokens
from src.card_models import CharacterCard


class TestCountTokens:
    def test_empty_string(self):
        assert count_tokens('') == 0

    def test_simple_text(self):
        tokens = count_tokens('Hello world')
        assert tokens > 0

    def test_unicode_text(self):
        tokens = count_tokens('Hello 世界')
        assert tokens > 0

    def test_long_text(self):
        text = 'The quick brown fox ' * 100
        tokens = count_tokens(text)
        assert tokens > 0


class TestGuesstimate:
    def test_ascii(self):
        est = _guesstimate('Hello world')
        assert est > 0

    def test_unicode(self):
        est = _guesstimate('Hello 世界')
        assert est > 0

    def test_empty_falls_to_max(self):
        est = _guesstimate('')
        assert est >= 1


class TestCountCardTokens:
    def test_basic_card(self):
        card = CharacterCard(
            name='Test Hero',
            description='A brave warrior.',
            personality='Bold',
            scenario='In a dungeon',
        )
        tokens = count_card_tokens(card)
        assert tokens > 0

    def test_empty_card(self):
        card = CharacterCard()
        tokens = count_card_tokens(card)
        assert tokens == 0

    def test_null_fields(self):
        card = CharacterCard()
        card.description = None  # type: ignore
        tokens = count_card_tokens(card)
        assert tokens == 0
