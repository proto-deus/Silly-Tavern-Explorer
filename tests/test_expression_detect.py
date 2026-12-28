"""Local emotion detection for expression sprites."""
from __future__ import annotations

from src.expression_detect import (
    detect_expression,
    match_expression_label,
    normalize_expression_label,
    score_expressions,
)

AVAILABLE = ('happy', 'laughing', 'crying', 'sad', 'rage', 'normal')


class TestScoreExpressions:
    def test_counts_distinct_keywords(self):
        scores = score_expressions('She laughed and giggled all day', AVAILABLE)
        assert scores.get('laughing') == 2

    def test_repeated_word_counts_once(self):
        scores = score_expressions('haha haha haha', AVAILABLE)
        assert scores.get('laughing') == 1

    def test_only_available_names_are_scored(self):
        scores = score_expressions('He was furious and enraged', ('happy', 'normal'))
        assert scores == {}

    def test_word_boundaries_are_respected(self):
        # "mad" must not hit "made"; "cry" must not hit "crypt".
        scores = score_expressions('She made a crypt of it', ('rage', 'crying'))
        assert scores == {}

    def test_case_insensitive(self):
        scores = score_expressions('So HAPPY!!', AVAILABLE)
        assert scores.get('happy') == 1

    def test_empty_text(self):
        assert score_expressions('', AVAILABLE) == {}

    def test_multi_word_phrase(self):
        scores = score_expressions('He turned away in silence', ('turn_away', 'happy'))
        assert scores.get('turn_away') == 1


class TestDetectExpression:
    def test_best_score_wins(self):
        # crying: "wept" + "sobbed" (2) beats happy: "joy" (1).
        assert detect_expression('She wept and sobbed with joy', AVAILABLE) == 'crying'

    def test_single_emotion(self):
        assert detect_expression('She smiled, glad and cheerful', AVAILABLE) == 'happy'

    def test_no_keywords_falls_back_to_default(self):
        assert detect_expression('The door is closed.', AVAILABLE) == 'normal'

    def test_default_replaced_by_first_available_when_missing(self):
        # 'normal' is not available here: the fallback is the first name in
        # DEFAULT_EXPRESSIONS order ('happy' precedes 'sad').
        assert detect_expression('The door is closed.', ('sad', 'happy')) == 'happy'

    def test_empty_available_returns_empty(self):
        assert detect_expression('So happy!', ()) == ''

    def test_tie_breaks_by_default_expression_order(self):
        # Both single-hit emotions score 1; 'happy' precedes 'sad' in
        # DEFAULT_EXPRESSIONS so it wins deterministically.
        result = detect_expression('happy sad', ('sad', 'happy'))
        assert result == 'happy'

    def test_only_available_names_can_win(self):
        result = detect_expression('He laughed and giggled', ('normal',))
        assert result == 'normal'


class TestLabelMatching:
    def test_normalize(self):
        assert normalize_expression_label('  Happy! ') == 'happy'
        assert normalize_expression_label('turn-away') == 'turn_away'
        assert normalize_expression_label('') == ''

    def test_match_known_label(self):
        assert match_expression_label('Happy', AVAILABLE) == 'happy'

    def test_unknown_label_returns_empty(self):
        assert match_expression_label('melancholic', AVAILABLE) == ''

    def test_empty_available(self):
        assert match_expression_label('happy', ()) == ''
