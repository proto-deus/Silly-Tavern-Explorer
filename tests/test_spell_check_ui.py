from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QApplication, QMenu

from src.spellcheck import get_checker, reset_checker
from src.ui.spell_check import (
    SpellCheckPlainTextEdit,
    SpellCheckTextEdit,
    apply_enabled_to_all,
)

MISPELLED_SENTENCE = 'this is mispelled for sure'
MISPELLED_START = 8
MISPELLED_END = 17


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture(autouse=True)
def ready_checker(monkeypatch):
    """Deterministic spell state: enabled setting stubbed, dictionary warm."""
    monkeypatch.setattr(
        'src.settings_manager.load_spellcheck_enabled', lambda: True,
    )
    reset_checker()
    get_checker().ensure_loading(block=True)
    yield
    reset_checker()


@pytest.fixture
def text_edit(qapp):
    edit = SpellCheckTextEdit()
    edit.setPlainText(MISPELLED_SENTENCE)
    edit._spell_recheck()
    return edit


@pytest.fixture
def plain_edit(qapp):
    edit = SpellCheckPlainTextEdit()
    edit.setPlainText(MISPELLED_SENTENCE)
    edit._spell_recheck()
    return edit


def _underlined_text(edit) -> list[str]:
    return [s.cursor.selectedText() for s in edit.extraSelections()]


def _menu_for(edit) -> tuple[QMenu, list]:
    """Build the spell section of the context menu for the misspelled word.

    Avoids ``menu.exec`` (blocking); ``_spell_extend_menu`` is the same code
    path the context-menu event runs once it has a word span.
    """
    checker = get_checker()
    span = checker.misspellings(edit.toPlainText())[0]
    menu = QMenu()
    edit._spell_extend_menu(menu, span)
    return menu, menu.actions()


class TestUnderlines:
    def test_misspelled_word_underlined(self, text_edit):
        assert _underlined_text(text_edit) == ['mispelled']

    def test_plain_text_edit_underlines(self, plain_edit):
        assert _underlined_text(plain_edit) == ['mispelled']

    def test_correct_text_has_no_underlines(self, qapp):
        edit = SpellCheckTextEdit()
        edit.setPlainText('this is perfectly fine')
        edit._spell_recheck()
        assert _underlined_text(edit) == []

    def test_macros_urls_and_identifiers_ignored(self, qapp):
        edit = SpellCheckTextEdit()
        edit.setPlainText(
            '{{char}} meets {{user}} at https://example.com/mispelled '
            'in file.txt with snake_case and v2'
        )
        edit._spell_recheck()
        assert _underlined_text(edit) == []

    def test_disabled_clears_underlines(self, text_edit):
        assert _underlined_text(text_edit) == ['mispelled']
        text_edit.setSpellCheckEnabled(False)
        assert _underlined_text(text_edit) == []

    def test_readonly_clears_underlines(self, text_edit):
        assert _underlined_text(text_edit) == ['mispelled']
        text_edit.setReadOnly(True)
        text_edit._spell_recheck()
        assert _underlined_text(text_edit) == []

    def test_edit_updates_underlines(self, text_edit):
        cursor = text_edit.textCursor()
        cursor.setPosition(MISPELLED_START)
        cursor.setPosition(MISPELLED_END, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText('misspelled')
        text_edit._spell_recheck()
        assert _underlined_text(text_edit) == []


class TestContextMenu:
    def test_menu_offers_suggestions_then_actions(self, text_edit):
        suggestions = get_checker().suggestions('mispelled')
        assert suggestions, 'expected at least one correction for "mispelled"'
        _menu, actions = _menu_for(text_edit)
        labels = [a.text() for a in actions]
        assert labels[:len(suggestions)] == suggestions
        assert 'Ignore "mispelled"' in labels
        assert 'Add "mispelled" to dictionary' in labels

    def test_suggestion_action_replaces_word(self, text_edit):
        suggestion = get_checker().suggestions('mispelled')[0]
        _menu, actions = _menu_for(text_edit)
        actions[0].trigger()
        assert text_edit.toPlainText() == f'this is {suggestion} for sure'

    def test_replacement_is_undoable(self, text_edit):
        _menu, actions = _menu_for(text_edit)
        actions[0].trigger()
        text_edit.undo()
        assert text_edit.toPlainText() == MISPELLED_SENTENCE

    def test_ignore_action_clears_underline(self, text_edit):
        _menu, actions = _menu_for(text_edit)
        ignore = next(a for a in actions if a.text() == 'Ignore "mispelled"')
        ignore.trigger()
        assert _underlined_text(text_edit) == []
        assert 'mispelled' in get_checker().ignored_words()

    def test_add_action_clears_underline(self, text_edit):
        _menu, actions = _menu_for(text_edit)
        add = next(a for a in actions if a.text() == 'Add "mispelled" to dictionary')
        add.trigger()
        assert _underlined_text(text_edit) == []
        assert 'mispelled' in get_checker().added_words()

    def test_word_under_cursor_found(self, qapp, text_edit):
        text_edit.show()
        qapp.processEvents()
        cursor = QTextCursor(text_edit.document())
        cursor.setPosition(MISPELLED_START + 3)
        pos = text_edit.cursorRect(cursor).center()
        span = text_edit._spell_misspelling_at(pos)
        assert span is not None
        start, end, word = span
        assert (start, end, word) == (MISPELLED_START, MISPELLED_END, 'mispelled')


class TestApplyEnabled:
    def test_apply_enabled_to_all_disables_widgets(self, qapp, monkeypatch):
        enabled = {'value': True}
        monkeypatch.setattr(
            'src.settings_manager.load_spellcheck_enabled', lambda: enabled['value'],
        )
        edit_a = SpellCheckTextEdit()
        edit_a.setPlainText(MISPELLED_SENTENCE)
        edit_b = SpellCheckPlainTextEdit()
        edit_b.setPlainText(MISPELLED_SENTENCE)
        edit_a._spell_recheck()
        edit_b._spell_recheck()
        assert _underlined_text(edit_a) == ['mispelled']

        enabled['value'] = False
        apply_enabled_to_all()
        assert edit_a._spell_enabled is False
        assert edit_b._spell_enabled is False
        assert _underlined_text(edit_a) == []
        assert _underlined_text(edit_b) == []


class TestIntegration:
    def test_chat_input_is_spell_checked(self, qapp):
        from src.ui.test_tab import ChatInputEdit

        assert issubclass(ChatInputEdit, SpellCheckTextEdit)

    def test_user_lists_survive_checker_reset(self, qapp):
        get_checker().add_word('flanbeuf')
        reset_checker()
        try:
            assert 'flanbeuf' in get_checker().added_words()
        finally:
            get_checker()._added.discard('flanbeuf')
