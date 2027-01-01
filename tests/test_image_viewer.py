from __future__ import annotations

import pytest

from src.ui.widgets.image_viewer import clamp_thumb_size, next_zoom, wrap_index


class TestNextZoom:
    def test_zoom_in(self):
        assert next_zoom(1.0, 1.25) == 1.25

    def test_zoom_out(self):
        assert next_zoom(2.0, 0.8) == 1.6

    def test_clamped_to_min(self):
        assert next_zoom(0.05, 0.5) == 0.1

    def test_clamped_to_max(self):
        assert next_zoom(20.0, 2.0) == 10.0

    def test_stays_in_range(self):
        value = next_zoom(5.0, 1.5)
        assert 0.1 <= value <= 10.0


class TestClampThumbSize:
    def test_default_value(self):
        assert clamp_thumb_size(160) == 160

    def test_below_min(self):
        assert clamp_thumb_size(20) == 80

    def test_above_max(self):
        assert clamp_thumb_size(500) == 280

    def test_boundary_min(self):
        assert clamp_thumb_size(80) == 80

    def test_boundary_max(self):
        assert clamp_thumb_size(280) == 280


class TestWrapIndex:
    def test_forward_wraps_to_start(self):
        assert wrap_index(2, 1, 3) == 0

    def test_backward_wraps_to_end(self):
        assert wrap_index(0, -1, 3) == 2

    def test_empty_list(self):
        assert wrap_index(5, 1, 0) == 0

    def test_steps_longer_than_the_list(self):
        assert wrap_index(0, 5, 3) == 2
        assert wrap_index(0, -5, 3) == 1


class TestImageViewerImport:
    def test_class_importable(self):
        from src.ui.widgets.image_viewer import ImageViewer
        assert ImageViewer is not None

    def test_lightbox_class_importable(self):
        from src.ui.widgets.image_viewer import GalleryLightbox
        assert GalleryLightbox is not None


class TestViewerSceneBackground:
    """The dead space around the image follows the theme, not a fixed grey."""

    def test_letterbox_uses_the_theme_background(self, qapp):
        from src.ui.styles import DARK_PALETTE
        from src.ui.widgets.image_viewer import ImageViewer

        viewer = ImageViewer('does-not-exist.png')
        try:
            assert viewer._view.backgroundBrush().color().name() == (
                DARK_PALETTE['bg']
            )
        finally:
            viewer.deleteLater()

    def test_letterbox_is_not_the_old_grey(self, qapp):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QColor

        from src.ui.widgets.image_viewer import ImageViewer

        viewer = ImageViewer('does-not-exist.png')
        try:
            assert viewer._view.backgroundBrush().color() != (
                QColor(Qt.GlobalColor.darkGray)
            )
        finally:
            viewer.deleteLater()

    def test_a_theme_switch_while_closed_applies_on_show(self, qapp, monkeypatch):
        import src.ui.styles as styles
        from src.ui.widgets.image_viewer import ImageViewer

        monkeypatch.setattr(styles, 'current_palette', lambda: styles.LIGHT_PALETTE)
        viewer = ImageViewer('does-not-exist.png')
        try:
            assert viewer._view.backgroundBrush().color().name() == (
                styles.LIGHT_PALETTE['bg']
            )
            # The theme flips while the viewer is closed: the next show
            # re-reads the palette (the sidebar reuses one instance).
            monkeypatch.setattr(styles, 'current_palette', lambda: styles.DARK_PALETTE)
            viewer.show()
            qapp.processEvents()
            assert viewer._view.backgroundBrush().color().name() == (
                styles.DARK_PALETTE['bg']
            )
        finally:
            viewer.close()
            viewer.deleteLater()


@pytest.fixture
def lightbox(qapp):
    from src.ui.widgets.image_viewer import GalleryLightbox
    box = GalleryLightbox(['a.png', 'b.png', 'c.png'], start_index=0)
    yield box
    box.deleteLater()


class TestGalleryLightbox:
    def test_accessors(self, lightbox):
        assert lightbox.paths() == ['a.png', 'b.png', 'c.png']
        assert lightbox.current_index() == 0

    def test_set_images_replaces_the_pool(self, lightbox):
        """A reused lightbox can be re-pointed at a changed image pool."""
        lightbox.set_images(['d.png', 'e.png'], start_index=1, labels=['D', 'E'])
        assert lightbox.paths() == ['d.png', 'e.png']
        assert lightbox.current_index() == 1
        assert 'E \u2014 2/2' in lightbox.windowTitle()

    def test_set_images_clamps_the_start_index(self, lightbox):
        lightbox.set_images(['d.png'], start_index=5)
        assert lightbox.current_index() == 0

    def test_set_images_ignores_an_empty_pool(self, lightbox):
        lightbox.set_images([])
        assert lightbox.paths() == ['a.png', 'b.png', 'c.png']
        assert lightbox.current_index() == 0

    def test_show_index_forces_a_resync(self, lightbox):
        """Re-syncing to the already-current index still notifies callers."""
        seen: list[int] = []
        lightbox._on_index_changed = seen.append
        lightbox.show_index(0)
        assert seen == [0]
