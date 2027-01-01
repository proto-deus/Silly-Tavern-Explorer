from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget


class CollapsibleSection(QWidget):
    """A quiet, card-like disclosure section used throughout the editor."""

    def __init__(
        self,
        title: str,
        content_widget: QWidget,
        parent: QWidget | None = None,
        show_token_count: bool = True,
    ):
        super().__init__(parent)
        self._expanded = True
        self._title = title
        self._content = content_widget
        self._token_count = 0
        self._show_token_count = show_token_count
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._header = QPushButton()
        self._header.setObjectName('sectionHeader')
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.setAccessibleName(title)
        self._header.clicked.connect(self.toggle)
        layout.addWidget(self._header)

        self._content_container = QWidget()
        self._content_container.setObjectName('sectionContent')
        content_layout = QVBoxLayout(self._content_container)
        content_layout.setContentsMargins(10, 0, 10, 10)
        content_layout.setSpacing(6)
        content_layout.addWidget(content_widget)
        layout.addWidget(self._content_container)

        self._refresh_header()

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._content_container.setVisible(expanded)
        self._refresh_header()

    def set_token_count(self, count: int) -> None:
        self._token_count = count
        self._refresh_header()

    def _refresh_header(self) -> None:
        arrow = '⌄' if self._expanded else '›'
        title = self._title.rstrip(':')
        if self._show_token_count:
            self._header.setText(f'{arrow}  {title}  ·  {self._token_count:,} tokens')
        else:
            self._header.setText(f'{arrow}  {title}')

    def is_expanded(self) -> bool:
        return self._expanded
