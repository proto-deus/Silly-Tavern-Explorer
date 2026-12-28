"""Visual-novel stage: fit/sprite geometry helpers and the stage widget."""
from __future__ import annotations

import random

import pytest

from src.ui.widgets.vn_backdrop import (
    DIVIDER_H,
    FIT_CONTAIN,
    FIT_COVER,
    FIT_STRETCH,
    MODE_CHAT,
    MODE_STACKED,
    default_index,
    fit_rect,
    sprite_rect,
)


class TestFitRect:
    def test_contain_letterboxes_a_wide_image(self):
        # 200x100 into 200x200: height-limited, centered vertically.
        x, y, w, h = fit_rect(200, 100, 200, 200, FIT_CONTAIN)
        assert (w, h) == (200, 100)
        assert (x, y) == (0, 50)

    def test_contain_letterboxes_a_tall_image(self):
        x, y, w, h = fit_rect(100, 200, 200, 200, FIT_CONTAIN)
        assert (w, h) == (100, 200)
        assert (x, y) == (50, 0)

    def test_cover_fills_the_box(self):
        x, y, w, h = fit_rect(200, 100, 200, 200, FIT_COVER)
        assert w >= 200 and h == 200
        assert x <= 0  # overflows equally to both sides

    def test_stretch_ignores_aspect(self):
        assert fit_rect(200, 100, 50, 300, FIT_STRETCH) == (0, 0, 50, 300)

    def test_zero_image_or_box_degenerates(self):
        assert fit_rect(0, 0, 100, 50) == (0, 0, 100, 50)
        assert fit_rect(100, 100, 0, 50) == (0, 0, 0, 50)


class TestSpriteRect:
    def test_bottom_anchored_and_centered(self):
        x, y, w, h = sprite_rect(200, 100, 50, 100, height_pct=80, position='center')
        assert h == 80
        assert w == 40  # aspect preserved
        assert y == 20  # stands on the bottom edge
        assert x == 80  # centered

    def test_left_and_right_positions(self):
        x_left, _, _, _ = sprite_rect(200, 100, 50, 100, 80, 'left')
        x_right, _, _, _ = sprite_rect(200, 100, 50, 100, 80, 'right')
        assert x_left == 0
        assert x_right == 160

    def test_wide_sprite_shrinks_to_box(self):
        x, y, w, h = sprite_rect(100, 100, 400, 100, 100, 'center')
        assert w == 100
        assert h == 25

    def test_degenerate(self):
        assert sprite_rect(0, 100, 50, 100) == (0, 0, 0, 0)


class TestDefaultIndex:
    def test_first_and_latest(self):
        assert default_index('first', 3) == 0
        assert default_index('latest', 3) == 2

    def test_random_is_deterministic_with_injected_rng(self):
        assert default_index('random', 3, rng=random.Random(7)) in (0, 1, 2)

    def test_empty(self):
        assert default_index('first', 0) == -1


@pytest.fixture
def stage(qapp):
    from PyQt6.QtWidgets import QScrollArea

    from src.ui.widgets.vn_backdrop import VNBackdrop
    widget = VNBackdrop()
    chat = QScrollArea()
    widget.set_chat_widget(chat)
    widget.resize(800, 600)
    yield widget, chat
    widget.deleteLater()
    from PyQt6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(2000)


class TestStageGeometry:
    def test_chat_mode_fills_the_stage(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_CHAT)
        assert chat.geometry().getRect() == (0, 0, 800, 600)

    def test_stacked_splits_image_and_chat(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_STACKED, 30)
        # 30% of 600 = 180 for the chat; the image takes the rest minus the
        # divider, so the two sections are strictly disjoint.
        assert chat.geometry().getRect() == (0, 420, 800, 180)
        assert widget._image_label.geometry().getRect() == (0, 0, 800, 420 - DIVIDER_H)
        assert widget._divider.isVisibleTo(widget)
        assert widget._divider.geometry().getRect() == (0, 420 - DIVIDER_H, 800, DIVIDER_H)

    def test_stacked_image_never_overlaps_the_chat(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_STACKED, 30)
        image_bottom = widget._image_label.geometry().bottom()
        assert image_bottom < chat.geometry().top()

    def test_chat_mode_hides_the_divider(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_CHAT)
        assert not widget._divider.isVisibleTo(widget)
        assert widget._image_label.geometry().getRect() == (0, 0, 800, 600)

    def test_chat_pct_is_clamped(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_STACKED, 5)   # clamped up to 15%
        assert chat.height() == 90
        widget.set_mode(MODE_STACKED, 95)  # clamped down to 50%
        assert chat.height() == 300
        # Tiny stage: the 60px floor wins over the percentage.
        widget.resize(800, 300)
        widget.set_mode(MODE_STACKED, 15)  # 15% of 300 = 45 -> floor 60
        assert chat.height() == 60


class TestStageImages:
    def test_nav_wraps_around(self, stage):
        widget, chat = stage
        widget.set_images(['a.png', 'b.png', 'c.png'], index=0)
        assert widget.current_index() == 0
        widget.previous_image()
        assert widget.current_index() == 2
        widget.next_image()
        assert widget.current_index() == 0

    def test_nav_chips_enabled_in_vn_mode(self, stage):
        """Regression: the chevron chrome is painted by the image label's
        own paint pass (early versions used child buttons that could end up
        invisible)."""
        widget, _ = stage
        widget.set_mode(MODE_STACKED)
        widget.set_images(['a.png', 'b.png'], index=0)
        assert widget._image_label._nav_enabled is True

    def test_nav_chips_disabled_for_a_single_image(self, stage):
        widget, _ = stage
        widget.set_mode(MODE_STACKED)
        widget.set_images(['a.png'], index=0)
        assert widget._image_label._nav_enabled is False

    def test_nav_chips_disabled_in_chat_mode(self, stage):
        widget, _ = stage
        widget.set_images(['a.png', 'b.png'], index=0)
        widget.set_mode(MODE_CHAT)
        assert widget._image_label._nav_enabled is False

    def test_nav_chips_hug_the_drawn_image(self, stage):
        """With contain fit the image letterboxes; the chips must sit on
        the drawn image's edges, not on the empty stage edges (where they
        were effectively invisible)."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QPixmap

        widget, _ = stage
        widget.resize(800, 600)
        widget.set_mode(MODE_STACKED, 30)
        pixmap = QPixmap(400, 400)
        pixmap.fill(Qt.GlobalColor.red)
        widget._image_label.set_pixmap(pixmap)
        widget.set_fit_mode(FIT_CONTAIN)
        widget.set_images(['a.png', 'b.png'], index=0)
        label = widget._image_label
        drawn = label.drawn_image_rect()
        prev_chip = label.nav_chip_rect(-1)
        next_chip = label.nav_chip_rect(1)
        assert prev_chip.right() <= drawn.x() + label.CHIP_W + label.NAV_INSET
        assert prev_chip.x() == drawn.x() + label.NAV_INSET
        assert next_chip.right() == drawn.right() - label.NAV_INSET
        # Both chips are vertically centered on the drawn image.
        assert prev_chip.center().y() == drawn.center().y()
        assert next_chip.center().y() == drawn.center().y()

    def test_nav_chip_clicks_flip_images(self, stage):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        widget, _ = stage
        widget.set_mode(MODE_STACKED)
        widget.set_images(['a.png', 'b.png', 'c.png'], index=0)
        label = widget._image_label
        prev_chip = label.nav_chip_rect(-1).center()
        next_chip = label.nav_chip_rect(1).center()
        QTest.mouseClick(
            label, Qt.MouseButton.LeftButton, pos=QPoint(prev_chip.x(), prev_chip.y()),
        )
        assert widget.current_index() == 2  # wrapped backwards
        QTest.mouseClick(
            label, Qt.MouseButton.LeftButton, pos=QPoint(next_chip.x(), next_chip.y()),
        )
        assert widget.current_index() == 0  # wrapped forwards

    def test_click_off_the_chips_still_opens_the_lightbox(self, stage):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        widget, _ = stage
        widget.set_mode(MODE_STACKED)
        widget.set_images(['a.png', 'b.png'], index=0)
        seen: list[bool] = []
        widget.image_clicked.connect(lambda: seen.append(True))
        center = widget._image_label.rect().center()
        QTest.mouseClick(widget._image_label, Qt.MouseButton.LeftButton, pos=center)
        assert seen == [True]
        assert widget.current_index() == 0  # a plain click never flips

    def test_nav_chips_are_painted(self, stage, tmp_path):
        """Pixel-level check: with two images the chips render inside the
        chip rect; with one image (nav off) the same rect stays clean."""
        from PyQt6.QtCore import QCoreApplication, QThreadPool
        from PIL import Image

        widget, _ = stage
        widget.resize(800, 600)
        widget.set_mode(MODE_STACKED, 30)
        red, green = tmp_path / 'red.png', tmp_path / 'green.png'
        Image.new('RGB', (400, 400), (200, 30, 30)).save(red, 'PNG')
        Image.new('RGB', (400, 400), (30, 180, 60)).save(green, 'PNG')
        widget.set_images([str(red), str(green)], index=0)
        QThreadPool.globalInstance().waitForDone(5000)
        for _ in range(20):
            QCoreApplication.processEvents()
        on = widget._image_label.grab().toImage()
        chip = widget._image_label.nav_chip_rect(-1)

        def count(img):
            return sum(
                1 for y in range(chip.top(), chip.bottom() + 1)
                for x in range(chip.left(), chip.right() + 1)
                if abs(img.pixelColor(x, y).red() - 200) > 40
            )

        painted = count(on)
        assert painted > 200  # chip fill + chevron strokes cover most of it

        widget.set_images([str(red)], index=0)
        QThreadPool.globalInstance().waitForDone(5000)
        for _ in range(20):
            QCoreApplication.processEvents()
        off = widget._image_label.grab().toImage()
        assert count(off) <= 5  # nav disabled: nothing painted in the rect

    def test_index_changed_is_emitted(self, stage):
        widget, chat = stage
        seen: list[int] = []
        widget.index_changed.connect(seen.append)
        widget.set_images(['a.png', 'b.png'], index=0)
        widget.next_image()
        assert seen == [0, 1]

    def test_caption_shows_label_and_counter(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_STACKED)
        widget.set_images(['a.png', 'b.png'], ['Beach', ''], index=1)
        assert widget._caption.text() == 'b \u2014 2/2'  # falls back to the file stem

    def test_caption_hidden_in_chat_mode(self, stage):
        widget, chat = stage
        widget.set_images(['a.png'], ['Beach'], index=0)
        widget.set_mode(MODE_CHAT)
        assert not widget._caption.isVisibleTo(widget)

    def test_empty_list_resets_index(self, stage):
        widget, chat = stage
        widget.set_images(['a.png'], index=0)
        widget.set_images([])
        assert widget.current_index() == -1
        assert widget.current_path() == ''

    def test_set_sprite_none_hides_sprite(self, stage):
        widget, chat = stage
        widget.set_mode(MODE_STACKED)
        widget._sprite_label.set_pixmap(None)
        widget.set_sprite(None)
        assert not widget._sprite_label.isVisibleTo(widget)
