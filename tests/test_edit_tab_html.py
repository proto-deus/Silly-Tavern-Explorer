from __future__ import annotations

import importlib
import os
from unittest.mock import MagicMock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import QApplication

from src.card_models import CharacterCard


class TestHtmlPreservation:
    """Tests verifying that HTML formatting is preserved in card data.

    Previously the edit tab stripped HTML on load and saved the stripped text
    back, destroying formatting. These tests confirm the stripping is gone and
    that HTML round-trips through the data layer.
    """

    def test_strip_html_removed(self):
        """The _strip_html function should no longer exist in edit_tab."""
        edit_tab = importlib.import_module('src.ui.edit_tab')
        assert not hasattr(edit_tab, '_strip_html')

    def test_html_round_trips_through_spec_dict(self):
        """Card data with HTML should survive a from_spec_dict/to_spec_dict round trip."""
        raw = {
            'spec': 'chara_card_v2',
            'spec_version': '2.0',
            'name': 'HTML Hero',
            'data': {
                'name': 'HTML Hero',
                'description': '<i>Italic</i> and <b>bold</b> text.',
                'first_mes': 'Hello <font color="red">world</font>',
            },
        }
        card = CharacterCard.from_spec_dict(raw)
        assert '<i>' in card.description
        assert '<b>' in card.description
        assert '<font' in card.first_mes

        out = card.to_spec_dict()
        assert '<i>' in out['data']['description']
        assert '<font' in out['data']['first_mes']

    def test_html_entities_preserved(self):
        """HTML entities like &lt; should be preserved, not unescaped."""
        raw = {
            'spec': 'chara_card_v2',
            'spec_version': '2.0',
            'name': 'Entity Hero',
            'data': {
                'name': 'Entity Hero',
                'description': 'Use &lt;tags&gt; for formatting.',
            },
        }
        card = CharacterCard.from_spec_dict(raw)
        assert '&lt;' in card.description
        assert '&gt;' in card.description


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def edit_tab(qapp, tmp_path):
    from src.ui.edit_tab import EditTab

    db = MagicMock()
    return EditTab(db)


def _format_state(field):
    """Snapshot the formatting defaults that preview must not corrupt.

    Avoids ``QTextCharFormat.fontFamily()`` (unsafe on some offscreen
    builds); colour/weight/size/flags fully characterise the leak.
    """
    doc = field.document()
    blocks = []
    block = doc.firstBlock()
    while block.isValid():
        cf = block.charFormat()
        fg = cf.foreground()
        blocks.append((
            fg.style(),
            fg.color().name() if fg.style() != 0 else '',
            cf.fontPointSize(),
            int(cf.fontWeight()),
            cf.fontItalic(),
            cf.fontUnderline(),
            cf.fontStrikeOut(),
        ))
        block = block.next()
    cur_cf = field.currentCharFormat()
    cur_fg = cur_cf.foreground()
    default_font = doc.defaultFont()
    return {
        'blocks': tuple(blocks),
        'current': (
            cur_fg.style(),
            cur_fg.color().name() if cur_fg.style() != 0 else '',
            cur_cf.fontPointSize(),
            int(cur_cf.fontWeight()),
        ),
        'default_font_family': default_font.family(),
        'default_font_point_size': default_font.pointSize(),
    }


SOURCE_TEXT = 'Plain description line.\nSecond plain line.'


class TestPreviewFormattingRestore:
    """Toggling HTML preview off must restore plain-text look exactly.

    ``QTextEdit.setHtml`` can permanently change a widget's formatting
    defaults (document default font, char formats carried by blocks and by
    the cursor).  ``clear() + setPlainText()`` does not undo that on every
    Qt build, so stale colours/fonts from the rendered HTML used to bleed
    into the source view after disabling the preview.
    """

    def test_toggle_off_restores_source_and_editable(self, edit_tab):
        field = edit_tab._desc_edit
        field.setPlainText(SOURCE_TEXT)
        edit_tab._preview_html_btn.setChecked(True)
        assert edit_tab._html_preview_mode is True
        assert field.isReadOnly()

        edit_tab._preview_html_btn.setChecked(False)

        assert edit_tab._html_preview_mode is False
        assert not field.isReadOnly()
        assert field.toPlainText() == SOURCE_TEXT

    def test_toggle_preserves_dirty_state(self, edit_tab):
        field = edit_tab._desc_edit
        field.setPlainText(SOURCE_TEXT)
        edit_tab._dirty_state.mark_dirty()

        edit_tab._preview_html_btn.setChecked(True)
        assert edit_tab.is_dirty() is True
        edit_tab._preview_html_btn.setChecked(False)
        assert edit_tab.is_dirty() is True

    def test_full_cycle_leaves_no_formatting_residue(self, edit_tab):
        """After enable→disable, every field's format state matches baseline."""
        for field in edit_tab._html_fields:
            field.setPlainText(SOURCE_TEXT)
        baseline = {id(f): _format_state(f) for f in edit_tab._html_fields}

        edit_tab._preview_html_btn.setChecked(True)
        edit_tab._preview_html_btn.setChecked(False)

        for field in edit_tab._html_fields:
            assert _format_state(field) == baseline[id(field)], (
                'field formatting changed after a full preview cycle'
            )
        assert edit_tab._html_sources == {}
        assert edit_tab._html_field_formats == {}

    def test_restore_strips_stale_char_formats(self, edit_tab):
        """Simulated leaky-Qt residue must be stripped by _restore_plain_text.

        Mimics what affected Qt builds leave behind: red bold text persisting
        after clear()+setPlainText(). The snapshot-based restore must return
        the document to its pristine state.
        """
        field = edit_tab._desc_edit
        field.setPlainText(SOURCE_TEXT)
        clean_fmt = field.currentCharFormat()
        clean_font = field.document().defaultFont()
        clean_state = _format_state(field)

        # Corrupt every char format exactly like a leaking setHtml would.
        red_bold = QTextCharFormat()
        red_bold.setForeground(QColor('#ff0000'))
        red_bold.setFontWeight(int(QFont.Weight.Bold))
        cursor = field.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.setCharFormat(red_bold)

        # Seed the dicts exactly as toggling preview on would have.
        edit_tab._html_sources[id(field)] = SOURCE_TEXT
        edit_tab._html_field_formats[id(field)] = (clean_fmt, clean_font)

        edit_tab._restore_plain_text(field)

        assert not field.isReadOnly()
        assert field.toPlainText() == SOURCE_TEXT
        assert _format_state(field) == clean_state

    def test_clear_form_resets_preview_mode(self, edit_tab):
        field = edit_tab._desc_edit
        field.setPlainText(SOURCE_TEXT)
        edit_tab._form_loaded_for_id = 1
        edit_tab._current_card = CharacterCard(name='X')
        edit_tab._dirty_state.begin_load()
        try:
            edit_tab._preview_html_btn.setEnabled(True)
            edit_tab._preview_html_btn.setChecked(True)
        finally:
            edit_tab._dirty_state.end_load()
        assert edit_tab._html_preview_mode is True

        edit_tab._clear_form()

        assert edit_tab._html_preview_mode is False
        assert not field.isReadOnly()
        assert field.toPlainText() == ''
        assert edit_tab._preview_html_btn.isChecked() is False
        assert edit_tab._html_field_formats == {}

    def test_restored_cursor_format_uses_default(self, edit_tab):
        """Newly typed text after disabling preview must be unformatted."""
        field = edit_tab._desc_edit
        field.setPlainText(SOURCE_TEXT)
        edit_tab._preview_html_btn.setChecked(True)
        edit_tab._preview_html_btn.setChecked(False)

        cursor = field.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(' more')
        fg = cursor.charFormat().foreground()
        assert fg.style() == Qt.BrushStyle.NoBrush
