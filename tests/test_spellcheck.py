from __future__ import annotations

import json

import pytest

from src.spellcheck import (
    SpellChecker,
    get_checker,
    iter_words,
    reset_checker,
)


@pytest.fixture(scope='module')
def checker():
    """A warmed-up checker.

    The SymSpell trie is process-wide and immutable, so one load serves every
    test; each test still gets its own added/ignored lists via fresh instances
    where that matters.
    """
    c = SpellChecker()
    c.ensure_loading(block=True)
    return c


class TestTokenization:
    def test_simple_words_with_offsets(self):
        assert list(iter_words('hello wrold')) == [(0, 5, 'hello'), (6, 11, 'wrold')]

    def test_macros_are_masked(self):
        words = [w for _, _, w in iter_words('{{char}} tehm {{user:Bob}}')]
        assert 'char' not in words
        assert 'user' not in words
        assert 'Bob' not in words
        assert 'tehm' in words

    def test_tags_and_urls_are_masked(self):
        text = 'see <b>heer</b> at https://example.com/soemthing ok'
        words = [w for _, _, w in iter_words(text)]
        assert words == ['see', 'heer', 'at', 'ok']

    def test_acronyms_and_short_tokens_skipped(self):
        words = [w for _, _, w in iter_words('I use ST and PNG for AI')]
        assert 'I' not in words
        assert 'ST' not in words
        assert 'PNG' not in words
        assert 'AI' not in words
        assert 'use' in words

    def test_digit_and_identifier_tokens_skipped(self):
        words = [w for _, _, w in iter_words('v2 build2 snake_case @user file.txt init.py')]
        assert words == []

    def test_contractions_and_apostrophes_kept(self):
        words = [w for _, _, w in iter_words("don't stop believin' okay")]
        assert words == ["don't", 'stop', 'believin', 'okay']

    def test_offsets_index_into_original_text(self):
        text = '{{char}} wrold'
        spans = list(iter_words(text))
        assert spans == [(9, 14, 'wrold')]
        start, end, word = spans[0]
        assert text[start:end] == word


class TestCorrectness:
    def test_dictionary_words_are_correct(self, checker):
        assert checker.available
        for word in ('hello', 'members', 'character', "don't", 'naive'):
            assert checker.is_correct(word), word

    def test_misspellings_flagged(self, checker):
        for word in ('mispelled', 'wrold', 'memebers', 'teh'):
            assert not checker.is_correct(word), word

    def test_case_insensitive(self, checker):
        assert checker.is_correct('Hello')
        assert not checker.is_correct('Mispelled')

    def test_possessive_stems(self, checker):
        assert checker.is_correct("john's")

    def test_curly_apostrophe_matches(self, checker):
        assert checker.is_correct('don\u2019t')

    def test_added_and_ignored_words(self, checker):
        assert not checker.is_correct('yanderedere')
        checker.add_word('yanderedere')
        try:
            assert checker.is_correct('yanderedere')
            assert checker.is_correct('Yanderedere')
        finally:
            checker._added.discard('yanderedere')

        assert not checker.is_correct('qwertyuiop')
        checker.ignore_word('qwertyuiop')
        try:
            assert checker.is_correct('qwertyuiop')
        finally:
            checker._ignored.discard('qwertyuiop')

    def test_add_moves_word_from_ignored(self, checker):
        checker.ignore_word('flibbertigibbet')
        checker.add_word('flibbertigibbet')
        assert 'flibbertigibbet' in checker.added_words()
        assert 'flibbertigibbet' not in checker.ignored_words()
        checker._added.discard('flibbertigibbet')


class TestSuggestions:
    def test_close_corrections(self, checker):
        suggestions = checker.suggestions('memebers')
        assert 'members' in suggestions

    def test_limit_respected(self, checker):
        assert len(checker.suggestions('wrold', limit=1)) <= 1

    def test_casing_transferred(self, checker):
        assert 'Members' in checker.suggestions('Memebers')

    def test_no_self_suggestion(self, checker):
        assert 'memebers' not in checker.suggestions('memebers')


class TestMisspellings:
    def test_spans_point_at_words(self, checker):
        text = 'this is mispelled and so is wrold'
        found = checker.misspellings(text)
        assert [(text[s:e], s, e) for s, e, _ in found] == [
            ('mispelled', 8, 17),
            ('wrold', 28, 33),
        ]

    def test_clean_text_has_none(self, checker):
        assert checker.misspellings('this is perfectly fine') == []


class TestUserLists:
    def test_round_trip_through_disk(self):
        first = SpellChecker()
        first.add_word('zzzadded')
        first.ignore_word('zzzignored')

        second = SpellChecker()
        assert 'zzzadded' in second.added_words()
        assert 'zzzignored' in second.ignored_words()
        assert second.is_correct('zzzadded')
        assert second.is_correct('zzzignored')

    def test_stored_as_json(self, tmp_path, monkeypatch):
        monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
        c = SpellChecker()
        c.add_word('persistme')
        raw = json.loads((tmp_path / 'spellcheck.json').read_text(encoding='utf-8'))
        assert raw['added'] == ['persistme']
        assert raw['ignored'] == []

    def test_corrupt_file_is_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setenv('ST_EXPLORER_HOME', str(tmp_path))
        (tmp_path / 'spellcheck.json').write_text('{not json', encoding='utf-8')
        c = SpellChecker()
        assert c.added_words() == set()
        assert c.ignored_words() == set()

    def test_add_and_ignore_are_exclusive(self):
        c = SpellChecker()
        c.ignore_word('wobble')
        c.add_word('wobble')
        assert c.ignored_words() == set()
        c.ignore_word('wobble')
        assert c.added_words() == set()


class TestDegradation:
    def test_missing_dictionary_treats_everything_as_correct(self, monkeypatch):
        import src.spellcheck as sp

        monkeypatch.setattr(sp, '_dictionary_path', lambda: None)
        monkeypatch.setattr(sp, '_sym', None)
        monkeypatch.setattr(sp, '_sym_ready', False)
        monkeypatch.setattr(sp, '_sym_loading', False)
        c = SpellChecker()
        c.ensure_loading(block=True)
        assert c.is_ready()
        assert not c.available
        assert c.is_correct('zzzzqqq')
        assert c.misspellings('zzzzqqq wwwwww') == []


class TestSingleton:
    def test_get_and_reset(self):
        reset_checker()
        try:
            first = get_checker()
            assert get_checker() is first
        finally:
            reset_checker()
        assert get_checker() is not first


class TestSetting:
    def test_round_trips(self, monkeypatch, tmp_path):
        from PyQt6.QtCore import QSettings

        import src.settings_manager as sm

        ini = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
        monkeypatch.setattr(sm, '_get_settings', lambda: ini)
        assert sm.load_spellcheck_enabled() is True
        sm.save_spellcheck_enabled(False)
        assert sm.load_spellcheck_enabled() is False
        sm.save_spellcheck_enabled(True)
        assert sm.load_spellcheck_enabled() is True
