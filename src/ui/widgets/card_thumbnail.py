from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.ui.styles import ui_font_px
from src.ui.widgets.async_image import (
    AsyncImageLoader,
    _PIXMAP_CACHE,
    THUMBNAIL_LOADER_OWNER,
    cache_key,
)

_STAR_FILLED = '\u2605'
_STAR_OUTLINE = '\u2606'

#: Sidebar (compact) cards: a portrait that fills the row width with the
#: name stacked underneath, in the same card style the Library grid uses.
#: The row width (image plus 12px of margins) fits the sidebar's fixed
#: 208px scroll area.
COMPACT_IMAGE_SIZE = 172


def _format_token_count(count: int) -> str:
    if count >= 10000:
        return f'{count / 1000:.1f}k'
    return f'{count:,}'


class _StarOverlay(QLabel):
    """Favorite toggle pinned over the image, independent of card selection."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._favorite = False
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._render()

    def set_favorite(self, favorite: bool) -> None:
        if favorite != self._favorite:
            self._favorite = favorite
            self._render()

    def _render(self) -> None:
        self.setText(_STAR_FILLED if self._favorite else _STAR_OUTLINE)
        self.setToolTip('Remove from favorites' if self._favorite else 'Add to favorites')
        self.setAccessibleName(self.toolTip())
        color = '#ffd66b' if (self._favorite or self._hovered) else '#f0f1f4'
        self.setStyleSheet(
            'QLabel {'
            ' background-color: rgba(12, 15, 22, 180);'
            f' color: {color};'
            ' border: 1px solid rgba(255, 255, 255, 35);'
            ' border-radius: 7px;'
            ' padding: 1px 5px;'
            f' font-size: {ui_font_px(1)}px;'
            '}'
        )
        self.adjustSize()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._render()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._render()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        event.accept()


class CardThumbnail(QWidget):
    clicked = pyqtSignal(int)
    selection_requested = pyqtSignal(int, bool, bool)
    double_clicked = pyqtSignal(int)
    context_menu_requested = pyqtSignal(int, QPoint)
    favorite_toggled = pyqtSignal(int)

    def __init__(
        self,
        char_id: int,
        name: str,
        thumb_path: str,
        is_favorite: bool = False,
        token_count: int = 0,
        parent: QWidget | None = None,
        loader_owner: str = THUMBNAIL_LOADER_OWNER,
        auto_load: bool = True,
        compact: bool = False,
    ):
        super().__init__(parent)
        self.char_id = char_id
        self._selected = False
        self._is_favorite = is_favorite
        self._thumb_path = thumb_path
        self._compact = compact
        self._img_size = COMPACT_IMAGE_SIZE if compact else 152
        self._name_lines_max = 2 if compact else 3
        self._loader_owner = loader_owner
        self._star_label: _StarOverlay | None = None
        self._image_requested = False

        self.setObjectName('cardThumbnail')
        self.setProperty('selected', False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f'Character card: {name}')

        # Both modes stack vertically: image on top, name underneath.  The
        # sidebar rows run at the sidebar's own width instead of the grid
        # tile size, and carry the token count as a badge over the portrait.
        layout = QVBoxLayout(self)
        if compact:
            layout.setContentsMargins(6, 6, 6, 6)
            layout.setSpacing(6)
        else:
            layout.setContentsMargins(5, 5, 5, 5)
            layout.setSpacing(7)
        self._root_layout = layout

        self._image_label = QLabel()
        self._image_label.setObjectName('cardImage')
        self._image_label.setFixedSize(self._img_size, self._img_size)
        self._image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_label.setAccessibleDescription('Character portrait')
        layout.addWidget(self._image_label, 0, Qt.AlignmentFlag.AlignTop)

        self._token_badge = QLabel(self._image_label)
        self._token_badge.setStyleSheet(
            'background-color: rgba(12, 15, 22, 180); color: #f0f1f4;'
            'border: 1px solid rgba(255, 255, 255, 30);'
            f'padding: 2px 5px; border-radius: 5px; font-size: {ui_font_px(-3)}px;'
        )
        self._token_badge.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        self._token_badge.hide()

        self._star_label = _StarOverlay(self._image_label)
        self._star_label.set_favorite(is_favorite)
        self._star_label.clicked.connect(self._on_star_clicked)
        self._reposition_overlays()

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(2)
        self._name_row = name_row
        self._name_label = QLabel(name)
        self._name_label.setObjectName('cardName')
        self._name_label.setTextFormat(Qt.TextFormat.PlainText)
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._name_label.setWordWrap(True)
        name_row.addWidget(self._name_label, 1)

        if compact:
            # The name sits directly under the portrait; the token count
            # rides as a badge over it (see _reposition_overlays).
            layout.addLayout(name_row)
        else:
            layout.addLayout(name_row)

        self.set_token_count(token_count)
        self._apply_name_fit()
        if auto_load:
            self.load_image()

    def _on_star_clicked(self) -> None:
        self.favorite_toggled.emit(self.char_id)

    @property
    def image_requested(self) -> bool:
        return self._image_requested

    def load_image(self) -> None:
        if not self._image_requested:
            self._request_load()

    def _apply_name_fit(self) -> None:
        """Keep names legible while giving every grid row a stable rhythm."""
        fm = self._name_label.fontMetrics()
        line_height = fm.lineSpacing()
        name_width = self._img_size - 4
        rect = fm.boundingRect(
            QRect(0, 0, max(20, name_width), 10000),
            Qt.TextFlag.TextWordWrap,
            self._name_label.text() or ' ',
        )
        needed = max(line_height, rect.height())
        name_height = min(needed, line_height * self._name_lines_max)

        if self._compact:
            self._name_label.setFixedHeight(name_height)
            # Vertical margins (12) plus the gap between portrait and name (6).
            total = self._img_size + 18 + name_height
            self.setFixedSize(self._img_size + 12, total)
            return

        # Reserve two lines even for short names so badges and neighboring
        # cards do not jump vertically as the grid is populated.
        name_height = max(name_height, line_height * 2)
        self._name_label.setFixedHeight(name_height)
        total = self._img_size + 17 + name_height
        self.setFixedSize(self._img_size + 12, total)

    def _apply_border(self) -> None:
        if self.property('selected') != self._selected:
            self.setProperty('selected', self._selected)
        # Dynamic QSS properties need a style refresh after selection changes.
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _request_load(self) -> None:
        self._image_requested = True
        path = self._thumb_path
        if not path or not Path(path).exists():
            self._show_no_image()
            return
        ratio = self.devicePixelRatio() or 1.0
        target_px = max(1, int((self._img_size - 4) * ratio))
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            mtime = 0.0
        key = cache_key(path, target_px, mtime)
        cached = _PIXMAP_CACHE.get(key)
        if cached is not None:
            self._set_pixmap(cached)
            return
        self._image_label.setText('')
        loader = AsyncImageLoader(path, target_px, context=key, owner=self._loader_owner)
        loader.signals.loaded.connect(self._on_image_loaded)
        loader.submit()

    def _on_image_loaded(self, qimg, path: str, target_px: int, key=None) -> None:
        if path != self._thumb_path:
            return
        if qimg is None:
            self._show_no_image()
            return
        ratio = self.devicePixelRatio() or 1.0
        expected_px = max(1, int((self._img_size - 4) * ratio))
        if target_px != expected_px:
            return
        pixmap = QPixmap.fromImage(qimg)
        pixmap.setDevicePixelRatio(ratio)
        if key is None:
            key = cache_key(path, target_px)
        _PIXMAP_CACHE.put(key, pixmap)
        self._set_pixmap(pixmap)

    def _set_pixmap(self, pixmap) -> None:
        self._image_label.setText('')
        self._image_label.setPixmap(pixmap)

    def _show_no_image(self) -> None:
        self._image_label.setPixmap(QPixmap())
        self._image_label.setText('No image')

    def set_thumb_size(self, img_size: int) -> None:
        if self._compact:
            return
        self._img_size = img_size
        self._image_label.setFixedSize(img_size, img_size)
        self._request_load()
        self._reposition_overlays()
        self._apply_name_fit()

    def set_token_count(self, count: int) -> None:
        if count and count > 0:
            text = _format_token_count(count)
            self._token_badge.setText(text)
            self._token_badge.setToolTip(f'{count:,} tokens')
            self._token_badge.adjustSize()
            self._token_badge.setVisible(True)
            self._reposition_overlays()
        else:
            self._token_badge.hide()

    def _reposition_overlays(self) -> None:
        """Pin the token badge and the favorite star over the portrait.

        Both the Library grid and the sidebar rows use the same layout: the
        favorite star in the lower-left corner, the token badge opposite it
        on the lower-right.
        """
        self._token_badge.adjustSize()
        img = self._image_label
        badge_y = max(0, img.height() - self._token_badge.height() - 4)
        badge_x = max(0, img.width() - self._token_badge.width() - 4)
        self._token_badge.move(badge_x, badge_y)
        self._token_badge.raise_()
        star = self._star_label
        if star is not None:
            star.adjustSize()
            star_y = max(0, img.height() - star.height() - 4)
            star.move(4, star_y)
            star.raise_()

    def _set_favorite_state(self, is_favorite: bool) -> None:
        self._is_favorite = is_favorite
        if self._star_label is not None:
            self._star_label.set_favorite(is_favorite)

    def update_from_entry(
        self,
        name: str,
        thumb_path: str,
        is_favorite: bool = False,
        token_count: int | None = None,
    ) -> None:
        self._thumb_path = thumb_path
        self._name_label.setText(name)
        self.setAccessibleName(f'Character card: {name}')
        self._set_favorite_state(is_favorite)
        if token_count is not None:
            self.set_token_count(token_count)
        self._request_load()
        self._apply_name_fit()

    def refresh_font_size(self) -> None:
        """Re-apply the few pixel-specific overlay styles after a UI change."""
        if self._star_label is not None:
            self._star_label._render()
        self._token_badge.setStyleSheet(
            'background-color: rgba(12, 15, 22, 180); color: #f0f1f4;'
            'border: 1px solid rgba(255, 255, 255, 30);'
            f'padding: 2px 5px; border-radius: 5px; font-size: {ui_font_px(-3)}px;'
        )
        self._reposition_overlays()
        self._apply_name_fit()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._apply_border()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            mods = event.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            self.clicked.emit(self.char_id)
            self.selection_requested.emit(self.char_id, ctrl, shift)
        elif event.button() == Qt.MouseButton.RightButton:
            self.context_menu_requested.emit(self.char_id, event.globalPosition().toPoint())
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.char_id)
        super().mouseDoubleClickEvent(event)
