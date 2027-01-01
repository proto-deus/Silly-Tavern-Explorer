"""Small, theme-aware line icons drawn with Qt's built-in painter.

Keeping the set in code avoids an icon-font dependency and gives every icon the
same stroke, proportions, and active-theme colour on every platform.
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from src.ui.styles import current_palette


def get_icon(name: str, colour: str | None = None, *, size: int = 20) -> QIcon:
    """Return a monochrome line icon from the application's semantic set."""
    from src.ui.styles import ui_font_px

    # Scale the artwork slightly with the configured UI font while retaining
    # crisp geometry at high-DPI sizes through Qt's normal icon rendering.
    logical_size = max(16, min(28, size + (ui_font_px() - 13) // 3))
    scale = 2
    pixmap = QPixmap(logical_size * scale, logical_size * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(logical_size / 24.0, logical_size / 24.0)
    pen = QPen(QColor(colour or current_palette()['fg_muted']))
    pen.setWidthF(1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _draw_icon(painter, name)
    painter.end()
    return QIcon(pixmap)


def add_search_icon(line_edit) -> None:
    """Add a decorative leading search icon to a QLineEdit."""
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import QLineEdit

    action = QAction(get_icon('search'), '', line_edit)
    line_edit.addAction(action, QLineEdit.ActionPosition.LeadingPosition)


def _draw_icon(p: QPainter, name: str) -> None:
    if name == 'library':
        for x, y in ((4, 4), (14, 4), (4, 14), (14, 14)):
            p.drawRoundedRect(QRectF(x, y, 6, 6), 1.2, 1.2)
    elif name == 'edit':
        path = QPainterPath(QPointF(4, 20))
        path.lineTo(5, 15)
        path.lineTo(16, 4)
        path.lineTo(20, 8)
        path.lineTo(9, 19)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(14, 6), QPointF(18, 10))
    elif name == 'gallery':
        p.drawRoundedRect(QRectF(3, 4, 18, 16), 2, 2)
        p.drawEllipse(QRectF(7, 7.5, 3, 3))
        p.drawPolyline(QPointF(4, 17), QPointF(10, 11), QPointF(14, 15))
        p.drawPolyline(QPointF(13, 16), QPointF(17, 12), QPointF(21, 17))
    elif name in ('lorebooks', 'book'):
        path = QPainterPath(QPointF(12, 6))
        path.cubicTo(9, 4, 6, 4, 3, 5)
        path.lineTo(3, 19)
        path.cubicTo(6, 18, 9, 18, 12, 20)
        path.cubicTo(15, 18, 18, 18, 21, 19)
        path.lineTo(21, 5)
        path.cubicTo(18, 4, 15, 4, 12, 6)
        path.lineTo(12, 20)
        p.drawPath(path)
    elif name in ('generate', 'sparkles'):
        _sparkle(p, 15, 10, 6)
        _sparkle(p, 6.5, 16, 3.5)
        _sparkle(p, 6, 6, 2.5)
    elif name in ('test', 'chat'):
        p.drawRoundedRect(QRectF(3, 4, 18, 14), 3, 3)
        p.drawPolyline(QPointF(8, 18), QPointF(6, 21), QPointF(13, 18))
        p.drawLine(QPointF(7, 9), QPointF(17, 9))
        p.drawLine(QPointF(7, 13), QPointF(14, 13))
    elif name == 'search':
        p.drawEllipse(QRectF(3.5, 3.5, 11, 11))
        p.drawLine(QPointF(12.5, 12.5), QPointF(20, 20))
    elif name in ('plus', 'import'):
        p.drawLine(QPointF(12, 4), QPointF(12, 20))
        p.drawLine(QPointF(4, 12), QPointF(20, 12))
    elif name == 'refresh':
        path = QPainterPath()
        path.arcMoveTo(QRectF(4, 4, 16, 16), 35)
        path.arcTo(QRectF(4, 4, 16, 16), 35, 285)
        p.drawPath(path)
        p.drawPolyline(QPointF(18, 3), QPointF(20, 8), QPointF(15, 7))
    elif name == 'settings':
        p.drawEllipse(QRectF(9, 9, 6, 6))
        p.drawEllipse(QRectF(4, 4, 16, 16))
        for start, end in (
            ((12, 2), (12, 5)), ((12, 19), (12, 22)),
            ((2, 12), (5, 12)), ((19, 12), (22, 12)),
            ((5, 5), (7, 7)), ((17, 17), (19, 19)),
            ((19, 5), (17, 7)), ((7, 17), (5, 19)),
        ):
            p.drawLine(QPointF(*start), QPointF(*end))
    elif name == 'duplicates':
        p.drawRoundedRect(QRectF(7, 3, 13, 15), 2, 2)
        p.drawRoundedRect(QRectF(3, 7, 13, 14), 2, 2)
    elif name == 'sun':
        p.drawEllipse(QRectF(8, 8, 8, 8))
        for start, end in (
            ((12, 2), (12, 5)), ((12, 19), (12, 22)),
            ((2, 12), (5, 12)), ((19, 12), (22, 12)),
            ((5, 5), (7, 7)), ((17, 17), (19, 19)),
            ((19, 5), (17, 7)), ((7, 17), (5, 19)),
        ):
            p.drawLine(QPointF(*start), QPointF(*end))
    elif name == 'moon':
        path = QPainterPath(QPointF(19, 15))
        path.cubicTo(12, 16, 7, 11, 9, 4)
        path.cubicTo(4, 7, 4, 15, 9, 19)
        path.cubicTo(13, 22, 18, 20, 19, 15)
        p.drawPath(path)
    elif name == 'command':
        for x, y in ((4, 4), (15, 4), (4, 15), (15, 15)):
            p.drawRoundedRect(QRectF(x, y, 5, 5), 2, 2)
        p.drawLine(QPointF(9, 6.5), QPointF(15, 6.5))
        p.drawLine(QPointF(9, 17.5), QPointF(15, 17.5))
        p.drawLine(QPointF(6.5, 9), QPointF(6.5, 15))
        p.drawLine(QPointF(17.5, 9), QPointF(17.5, 15))
    elif name == 'tags':
        path = QPainterPath(QPointF(3, 5))
        path.lineTo(11, 3)
        path.lineTo(21, 13)
        path.lineTo(13, 21)
        path.lineTo(3, 11)
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(QRectF(7, 7, 2.5, 2.5))
    else:
        p.drawEllipse(QRectF(5, 5, 14, 14))


def _sparkle(p: QPainter, cx: float, cy: float, radius: float) -> None:
    path = QPainterPath(QPointF(cx, cy - radius))
    path.quadTo(cx + radius * 0.25, cy - radius * 0.25, cx + radius, cy)
    path.quadTo(cx + radius * 0.25, cy + radius * 0.25, cx, cy + radius)
    path.quadTo(cx - radius * 0.25, cy + radius * 0.25, cx - radius, cy)
    path.quadTo(cx - radius * 0.25, cy - radius * 0.25, cx, cy - radius)
    p.drawPath(path)
