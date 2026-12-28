from __future__ import annotations

import random
from datetime import datetime

from src.chat_builder import clean_generated_text, substitute_macros


class TestClockMacros:
    def test_time(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        assert substitute_macros('At {{time}}', 'Bob', 'Aria', now=now) == 'At 14:30'

    def test_date(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        assert substitute_macros('On {{date}}', 'Bob', 'Aria', now=now) == 'On 2026-10-09'

    def test_datetime(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        assert substitute_macros('{{datetime}}!', 'Bob', 'Aria', now=now) == '2026-10-09 14:30!'

    def test_case_insensitive(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        assert substitute_macros('{{ TIME }}', 'Bob', 'Aria', now=now) == '14:30'

    def test_custom_macro_wins_over_builtin(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        result = substitute_macros(
            '{{time}}', 'Bob', 'Aria',
            custom_macros={'time': 'midnight'}, now=now,
        )
        assert result == 'midnight'


class TestRandomMacros:
    def test_pipe_separated(self):
        rng = random.Random(0)
        result = substitute_macros('{{random:a|b|c}}', 'Bob', 'Aria', rng=rng)
        assert result in ('a', 'b', 'c')

    def test_comma_separated(self):
        rng = random.Random(1)
        result = substitute_macros('{{random: red, green, blue}}', 'Bob', 'Aria', rng=rng)
        assert result in ('red', 'green', 'blue')

    def test_pick_is_alias(self):
        rng = random.Random(2)
        assert substitute_macros('{{pick: x, y}}', 'Bob', 'Aria', rng=rng) in ('x', 'y')

    def test_quotes_stripped(self):
        rng = random.Random(3)
        result = substitute_macros('{{random: "only"}}', 'Bob', 'Aria', rng=rng)
        assert result == 'only'

    def test_deterministic_with_seeded_rng(self):
        first = substitute_macros('{{random: 1|2|3}}', 'Bob', 'Aria', rng=random.Random(42))
        second = substitute_macros('{{random: 1|2|3}}', 'Bob', 'Aria', rng=random.Random(42))
        assert first == second

    def test_empty_options_become_empty(self):
        assert substitute_macros('x{{random:}}y', 'Bob', 'Aria') == 'xy'


class TestRollMacros:
    def test_d20_within_range(self):
        result = int(substitute_macros('{{roll: d20}}', 'Bob', 'Aria', rng=random.Random(0)))
        assert 1 <= result <= 20

    def test_2d6_plus_bonus(self):
        result = int(substitute_macros('{{roll:2d6+3}}', 'Bob', 'Aria', rng=random.Random(0)))
        assert 5 <= result <= 15

    def test_negative_modifier(self):
        result = int(substitute_macros('{{roll: 1d4-1}}', 'Bob', 'Aria', rng=random.Random(0)))
        assert 0 <= result <= 3

    def test_invalid_expression_left_alone(self):
        assert substitute_macros('{{roll: banana}}', 'Bob', 'Aria') == '{{roll: banana}}'


class TestCleanGeneratedText:
    def test_replaces_leaked_macros(self):
        assert clean_generated_text('Hi {{user}}, says {{char}}', 'Bob', 'Aria') == 'Hi Bob, says Aria'

    def test_case_insensitive(self):
        assert clean_generated_text('{{USER}}/{{CHAR}}', 'Bob', 'Aria') == 'Bob/Aria'

    def test_plain_text_untouched(self):
        assert clean_generated_text('no macros here', 'Bob', 'Aria') == 'no macros here'

    def test_empty(self):
        assert clean_generated_text('', 'Bob', 'Aria') == ''


class TestValueMacroInjection:
    """Regression: dynamic macros ran over the already-substituted values,
    so third-party card/persona text could trigger {{random}}/{{roll}}."""

    def test_char_name_is_not_rolled(self):
        result = substitute_macros('{{char}} speaks', 'Bob', '{{random:alpha|beta}}')
        assert result == '{{random:alpha|beta}} speaks'

    def test_user_name_is_not_rolled(self):
        rng = random.Random(0)
        result = substitute_macros('{{user}} waves', '{{roll:1d1}}', 'Aria', rng=rng)
        assert result == '{{roll:1d1}} waves'

    def test_custom_value_is_not_rolled(self):
        result = substitute_macros('{{m}}', 'Bob', 'Aria',
                                   custom_macros={'m': '{{time}}'})
        assert result == '{{time}}'

    def test_dynamic_macros_in_the_template_still_run(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        assert substitute_macros('{{char}} at {{time}}', 'Bob', 'Aria', now=now) \
            == 'Aria at 14:30'

    def test_custom_still_shadows_dynamic(self):
        now = datetime(2026, 10, 9, 14, 30, 0)
        result = substitute_macros('{{time}}', 'Bob', 'Aria',
                                   custom_macros={'time': 'midnight'}, now=now)
        assert result == 'midnight'
