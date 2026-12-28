"""Regression tests for spin box up/down arrow clicks (dark theme).

Under Qt's default ``windows11`` style, styling ``QSpinBox``/``QDoubleSpinBox``
with padding but without explicit ``::up-button``/``::down-button`` rules made
the stylesheet box model size the line-edit child across the (side-by-side)
up button, so real mouse clicks on the visible up arrow landed on the editor
and did nothing.  The fix styles the buttons explicitly; these tests pin the
geometry and click behaviour.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QDoubleSpinBox,
    QLineEdit,
    QSpinBox,
    QStyle,
    QStyleFactory,
    QStyleOptionSpinBox,
)

from src.ui.styles import get_dark_theme, _arrow_path


def _button_rects(spin):
    opt = QStyleOptionSpinBox()
    spin.initStyleOption(opt)
    style = spin.style()
    cc = QStyle.ComplexControl.CC_SpinBox
    up = style.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxUp, spin)
    down = style.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxDown, spin)
    return up, down


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def themed(qapp):
    """Apply the dark theme under a given style; restore afterwards."""
    original_style = qapp.style().objectName()
    qapp.setStyle(QStyleFactory.create('windows11'))
    qapp.setStyleSheet(get_dark_theme(16))  # the user's saved font size
    yield qapp
    qapp.setStyleSheet('')
    qapp.setStyle(QStyleFactory.create(original_style) if original_style else None)


@pytest.mark.parametrize('cls', [QDoubleSpinBox, QSpinBox])
@pytest.mark.parametrize('width', [120, 300])
def test_editor_never_covers_button_hit_rects(themed, cls, width):
    """The line-edit child must not sit on top of either arrow button."""
    spin = cls()
    spin.setRange(0.0 if cls is QDoubleSpinBox else 0, 2.0 if cls is QDoubleSpinBox else 200)
    spin.resize(width, spin.sizeHint().height())
    spin.show()
    up, down = _button_rects(spin)
    assert up.isValid() and down.isValid()
    editor = spin.findChild(QLineEdit)
    assert editor is not None
    assert not editor.geometry().contains(up.center()), (
        'editor overlaps the up button: clicking the visible up arrow '
        'would hit the editor and do nothing'
    )
    assert not editor.geometry().contains(down.center())


@pytest.mark.parametrize('cls', [QDoubleSpinBox, QSpinBox])
def test_up_and_down_arrows_step_value(themed, cls):
    """A click on each visible button rect must step the value that way."""
    if cls is QDoubleSpinBox:
        spin = cls()
        spin.setRange(0.0, 2.0)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        base = 0.8
    else:
        spin = cls()
        spin.setRange(0, 200)
        base = 10
    spin.setValue(base)

    spin.show()
    up, down = _button_rects(spin)
    QTest.mouseClick(spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, up.center())
    QTest.qWait(20)
    assert spin.value() > base
    QTest.mouseClick(spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, down.center())
    QTest.qWait(20)
    assert spin.value() == pytest.approx(base)


def test_arrow_image_paths_exist():
    """The stylesheet's arrow images must resolve on disk (also when frozen)."""
    for name in ('spin_arrow_up.png', 'spin_arrow_down.png', 'combo_arrow_down.png'):
        path = Path(_arrow_path(name))
        assert path.is_file(), f'missing bundled arrow image: {path}'


def test_stylesheet_references_arrow_images():
    qss = get_dark_theme(13)
    assert 'up-arrow' in qss and 'down-arrow' in qss
    assert _arrow_path('spin_arrow_up.png') in qss
    assert _arrow_path('spin_arrow_down.png') in qss


def test_combo_box_dropdown_arrow_is_visible():
    """Combo boxes must show the same generated arrow as the float boxes."""
    qss = get_dark_theme(13)
    assert 'QComboBox::down-arrow' in qss
    assert _arrow_path('combo_arrow_down.png') in qss
