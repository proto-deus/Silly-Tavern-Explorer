import sys


def _default_font_family() -> str:
    """Return the native UI font family for the current platform."""
    if sys.platform == 'win32':
        return 'Segoe UI'
    if sys.platform == 'darwin':
        return 'SF Pro Text'
    return 'Noto Sans'


def _logical_dpi() -> float:
    """Logical DPI of the primary screen (96 where unavailable)."""
    try:
        from PyQt6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            dpi = screen.logicalDotsPerInch()
            if dpi and dpi > 0:
                return dpi
    except Exception:
        pass
    return 96.0


def px_to_pt(px: int) -> int:
    """Convert a pixel font size to points at the current logical DPI."""
    dpi = max(1.0, float(_logical_dpi()))
    return max(1, round(int(px) * 72.0 / dpi))


# The configured base font size. Secondary and heading text is derived from it
# so View > Font Size continues to scale the whole interface.
_base_font_size = 13
_current_theme = 'dark'


def set_base_font_size(size: int) -> None:
    global _base_font_size
    _base_font_size = max(6, int(size))


def base_font_size() -> int:
    return _base_font_size


def current_theme() -> str:
    return _current_theme


def ui_font_px(delta: int = 0) -> int:
    """Return a per-widget font size that tracks the global font setting."""
    return max(7, _base_font_size + delta)


def apply_theme(app, font_size: int = 13, theme: str = 'dark') -> None:
    """Apply the palette, application font, and shared component styling."""
    global _current_theme
    from PyQt6.QtGui import QColor, QFont, QPalette

    _current_theme = 'light' if str(theme).strip().lower() == 'light' else 'dark'
    set_base_font_size(font_size)
    font = QFont(_default_font_family())
    # Use the native family rather than an optional download: every widget,
    # native dialog, and tooltip then shares a reliable system font.
    font.setPointSize(px_to_pt(font_size))
    app.setFont(font)

    colours = palette_for(_current_theme)
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: colours['bg'],
        QPalette.ColorRole.WindowText: colours['fg'],
        QPalette.ColorRole.Base: colours['input'],
        QPalette.ColorRole.AlternateBase: colours['bg_alt'],
        QPalette.ColorRole.Text: colours['fg'],
        QPalette.ColorRole.Button: colours['panel'],
        QPalette.ColorRole.ButtonText: colours['fg'],
        QPalette.ColorRole.BrightText: colours['fg_bright'],
        QPalette.ColorRole.Highlight: colours['accent'],
        QPalette.ColorRole.HighlightedText: colours['on_accent'],
        QPalette.ColorRole.ToolTipBase: colours['panel'],
        QPalette.ColorRole.ToolTipText: colours['fg'],
        QPalette.ColorRole.PlaceholderText: colours['fg_muted'],
        QPalette.ColorRole.Link: colours['accent'],
        QPalette.ColorRole.LinkVisited: colours['accent_hover'],
    }
    for role, colour in roles.items():
        palette.setColor(role, QColor(colour))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(
            QPalette.ColorGroup.Disabled, role, QColor(colours['muted_dim']),
        )
    app.setPalette(palette)
    app.setStyleSheet(get_theme(_current_theme, font_size))


def _arrow_path(name: str) -> str:
    """Absolute POSIX-style path of a bundled control image."""
    from src.app_paths import bundle_root

    return (bundle_root() / 'src' / 'resources' / 'icons' / name).as_posix()


# One semantic token set drives Qt widgets and custom-painted components.
# The base background values remain stable for compatibility with portable
# configurations and existing theme regression tests.
DARK_PALETTE = {
    'bg': '#1e1e1e',
    'bg_alt': '#24262b',
    'panel': '#292c32',
    'bg_deep': '#17191d',
    'border_dim': '#34383f',
    'border': '#3b4049',
    'border_strong': '#4a515d',
    'border_subtle': '#30343b',
    'muted': '#697386',
    'muted_dim': '#818b9b',
    'fg': '#e9ebf1',
    'fg_dim': '#d5d9e2',
    'fg_alt': '#c7cdd8',
    'fg_muted': '#a3adbd',
    'fg_bright': '#ffffff',
    'hover': '#343943',
    'select': '#333e5b',
    'accent_dim': '#56638e',
    'accent': '#8a9bff',
    'accent_hover': '#a4b1ff',
    'accent_soft': '#303854',
    'on_accent': '#12162a',
    'ok_dim': '#293f38',
    'ok': '#62b895',
    'ok_border': '#3d725e',
    'ok_fg': '#8bd2b4',
    'warning': '#e7b75f',
    'danger': '#f0959d',
    'danger_soft': '#472f36',
    'assistant': '#e7ad78',
    'input': '#22262c',
    'scroll_track': '#121417',
    'scroll_handle': '#9aa3b2',
    'scroll_handle_hover': '#c3cad5',
}

LIGHT_PALETTE = {
    'bg': '#f4f4f4',
    'bg_alt': '#eceff4',
    'panel': '#ffffff',
    'bg_deep': '#f7f8fb',
    'border_dim': '#dce1e9',
    'border': '#d4dbe5',
    'border_strong': '#bdc7d5',
    'border_subtle': '#e7ebf1',
    'muted': '#8994a5',
    'muted_dim': '#778295',
    'fg': '#202634',
    'fg_dim': '#343d4e',
    'fg_alt': '#465165',
    'fg_muted': '#626e81',
    'fg_bright': '#111624',
    'hover': '#edf0f6',
    'select': '#e2e7fb',
    'accent_dim': '#c5cdf5',
    'accent': '#5364d9',
    'accent_hover': '#4052c2',
    'accent_soft': '#e9ecff',
    'on_accent': '#ffffff',
    'ok_dim': '#e2f2e9',
    'ok': '#267a55',
    'ok_border': '#a9d5bd',
    'ok_fg': '#1c6545',
    'warning': '#966510',
    'danger': '#c43f50',
    'danger_soft': '#fbeaec',
    'assistant': '#995a25',
    'input': '#ffffff',
    'scroll_track': '#e3e7ed',
    'scroll_handle': '#667085',
    'scroll_handle_hover': '#424d60',
}


_THEME_TEMPLATE = """
/* ---- Foundation ------------------------------------------------------- */
QMainWindow, QDialog, QMessageBox, QWidget#appRoot {
    background-color: $bg;
    color: $fg;
}

QWidget {
    color: $fg;
    font-size: __FONT_SIZE__px;
}

QLabel {
    background-color: transparent;
}

QLabel#pageTitle {
    color: $fg_bright;
    font-size: __TITLE_SIZE__px;
    font-weight: 700;
}

QLabel#sectionTitle {
    color: $fg;
    font-size: __SECTION_SIZE__px;
    font-weight: 600;
}

QLabel#secondaryText, QLabel[textRole="secondary"] {
    color: $fg_muted;
}

QLabel#accentText, QLabel[textRole="accent"] {
    color: $accent;
    font-weight: 600;
}

QLabel[textRole="warning"] {
    color: $warning;
}

QLabel[textRole="danger"] {
    color: $danger;
}

QLabel[textRole="success"] {
    color: $ok;
}

QLabel#brandLabel {
    color: $fg_bright;
    font-size: __SECTION_SIZE__px;
    font-weight: 700;
    padding: 0 12px;
}

QWidget[surface="panel"], QFrame[surface="panel"] {
    background-color: $panel;
    border: 1px solid $border_dim;
    border-radius: 10px;
}

QWidget[surface="subtle"], QFrame[surface="subtle"] {
    background-color: $bg_alt;
    border: 1px solid $border_dim;
    border-radius: 10px;
}

/* ---- Menus ------------------------------------------------------------ */
QMenuBar {
    background-color: $bg;
    color: $fg_dim;
    padding: 4px 8px 2px;
    border-bottom: 1px solid $border_subtle;
}

QMenuBar::item {
    background-color: transparent;
    padding: 6px 11px;
    border-radius: 5px;
}

QMenuBar::item:selected, QMenuBar::item:pressed {
    background-color: $hover;
    color: $fg_bright;
}

QMenu {
    background-color: $panel;
    color: $fg;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 6px;
}

QMenu::item {
    padding: 8px 30px 8px 22px;
    border-radius: 5px;
}

QMenu::item:selected {
    background-color: $select;
    color: $fg_bright;
}

QMenu::item:disabled {
    color: $muted_dim;
}

QMenu::indicator {
    width: 15px;
    height: 15px;
    margin-left: 2px;
    border: 1px solid $muted;
    border-radius: 4px;
    background-color: $input;
}

QMenu::indicator:checked {
    background-color: $accent;
    border: 1px solid $accent;
    image: url("__CHECK__");
}

QMenu::separator {
    height: 1px;
    background-color: $border_dim;
    margin: 6px 9px;
}

/* ---- Navigation tabs ------------------------------------------------- */
QTabWidget::pane {
    border: none;
    background-color: transparent;
}

QTabBar {
    background-color: $bg;
    qproperty-drawBase: 0;
}

QTabBar::tab {
    background-color: transparent;
    color: $fg_muted;
    border: 1px solid transparent;
    padding: 9px 15px;
    margin: 4px 2px 7px;
    border-radius: 7px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: $accent_soft;
    color: $accent;
    border-color: $accent_dim;
}

QTabBar::tab:hover:!selected {
    background-color: $hover;
    color: $fg;
}

QTabBar::tab:focus {
    border-color: $accent;
}

QTabBar::tab:disabled {
    background-color: transparent;
    color: $muted_dim;
}

/* ---- Inputs ----------------------------------------------------------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QKeySequenceEdit {
    background-color: $input;
    border: 1px solid $border_strong;
    border-radius: 7px;
    padding: 6px 10px;
    min-height: 20px;
    color: $fg;
    selection-background-color: $accent;
    selection-color: $on_accent;
}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: $muted_dim;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus, QKeySequenceEdit:focus {
    border: 1px solid $accent;
}

QLineEdit#searchInput {
    padding: 8px 12px;
    min-height: 22px;
    border-radius: 8px;
}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QDoubleSpinBox:disabled, QDateEdit:disabled, QTextEdit:disabled,
QPlainTextEdit:disabled {
    background-color: $bg_alt;
    border: 1px solid $border_dim;
    color: $muted_dim;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 28px;
    border: none;
    padding-right: 7px;
}

QComboBox::down-arrow {
    image: url("__COMBO_ARROW_DOWN__");
    width: 10px;
    height: 6px;
}

QComboBox QAbstractItemView {
    background-color: $panel;
    border: 1px solid $border_strong;
    border-radius: 6px;
    padding: 4px;
    color: $fg;
    selection-background-color: $select;
    selection-color: $fg_bright;
}

/* Multi-select drop-downs (collection filters) dress like the combos they
   share a row with - an input, not a push button - so the row reads as one
   set of filters. */
QToolButton#multiSelect {
    background-color: $input;
    border: 1px solid $border_strong;
    border-radius: 7px;
    padding: 6px 24px 6px 10px;
    min-height: 20px;
    color: $fg;
    font-weight: normal;
}

QToolButton#multiSelect:hover {
    border-color: $muted_dim;
}

QToolButton#multiSelect:pressed, QToolButton#multiSelect:focus {
    border: 1px solid $accent;
}

QTextEdit, QPlainTextEdit {
    background-color: $input;
    border: 1px solid $border_dim;
    border-radius: 8px;
    padding: 8px;
    color: $fg_dim;
    selection-background-color: $accent;
    selection-color: $on_accent;
}

QTextEdit:hover, QPlainTextEdit:hover {
    border-color: $border_strong;
}

QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid $accent;
}

/* ---- Buttons ---------------------------------------------------------- */
QPushButton, QToolButton {
    background-color: $panel;
    border: 1px solid $border_strong;
    border-radius: 7px;
    padding: 7px 13px;
    min-height: 20px;
    color: $fg_dim;
    font-weight: 600;
    text-align: left;
}

QPushButton {
    text-align: center;
}

QPushButton:hover, QToolButton:hover {
    background-color: $hover;
    border-color: $muted_dim;
    color: $fg_bright;
}

QPushButton:focus, QToolButton:focus {
    border: 1px solid $accent;
}

QPushButton:pressed, QToolButton:pressed {
    background-color: $accent_soft;
    border-color: $accent_dim;
}

QPushButton:disabled, QToolButton:disabled {
    background-color: $bg_alt;
    color: $muted_dim;
    border: 1px solid $border_dim;
}

QPushButton:checked, QToolButton:checked {
    background-color: $accent_soft;
    color: $accent;
    border: 1px solid $accent_dim;
}

QPushButton[role="primary"], QToolButton[role="primary"] {
    background-color: $accent;
    color: $on_accent;
    border: 1px solid $accent;
}

QPushButton[role="primary"]:hover, QToolButton[role="primary"]:hover {
    background-color: $accent_hover;
    color: $on_accent;
    border-color: $accent_hover;
}

QPushButton[role="primary"]:disabled, QToolButton[role="primary"]:disabled {
    background-color: $accent_dim;
    color: $fg_muted;
    border-color: $accent_dim;
}

QPushButton[role="danger"] {
    background-color: $danger_soft;
    color: $danger;
    border: 1px solid $danger_soft;
}

QPushButton[role="danger"]:hover {
    border-color: $danger;
    color: $danger;
}

QPushButton[role="ghost"], QToolButton[role="ghost"] {
    background-color: transparent;
    color: $fg_muted;
    border: 1px solid transparent;
}

QPushButton[role="ghost"]:hover, QToolButton[role="ghost"]:hover {
    background-color: $hover;
    color: $fg;
    border-color: transparent;
}

QToolButton {
    text-align: left;
}

QToolButton::menu-indicator {
    image: url("__COMBO_ARROW_DOWN__");
    width: 10px;
    height: 6px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
    padding-right: 7px;
}

QToolButton#themeToggle {
    min-width: 20px;
    padding: 7px;
}

QDialogButtonBox QPushButton {
    min-width: 76px;
}

/* ---- Checkboxes and radio buttons ------------------------------------ */
QCheckBox, QRadioButton {
    spacing: 8px;
    background-color: transparent;
    color: $fg_dim;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid $muted;
    border-radius: 4px;
    background-color: $input;
}

QCheckBox::indicator:hover, QRadioButton::indicator:hover {
    border-color: $accent;
}

QCheckBox::indicator:checked {
    background-color: $accent;
    border: 1px solid $accent;
    image: url("__CHECK__");
}

QCheckBox:disabled, QRadioButton:disabled {
    color: $muted_dim;
}

QRadioButton:checked {
    color: $fg_bright;
    font-weight: 600;
}

QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border-radius: 8px;
}

QRadioButton::indicator:checked {
    background-color: $accent;
    border: 2px solid $accent;
    image: url("__RADIO_CHECK__");
}

QRadioButton::indicator:unchecked {
    background-color: $input;
    border: 2px solid $muted;
}

/* Filter labels retain their compact chip treatment. */
QCheckBox#filterChip {
    background-color: $hover;
    border: 1px solid $muted;
    border-radius: 4px;
    padding: 2px 10px;
    color: $fg;
    font-weight: bold;
}

QCheckBox#filterChip:checked {
    background-color: $accent_soft;
    color: $accent;
    border-color: $accent;
}

QLabel#filterChip {
    background-color: $panel;
    border: 1px solid $border_strong;
    border-radius: 4px;
    padding: 2px 10px;
    color: $fg;
    font-weight: bold;
}

/* ---- Groups and collapsible editor sections -------------------------- */
QGroupBox {
    background-color: $panel;
    border: 1px solid $border_dim;
    border-radius: 10px;
    margin-top: 15px;
    padding: 18px 12px 12px;
    font-weight: 600;
    color: $fg;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: $fg_muted;
    background-color: $bg;
}

CollapsibleSection {
    background-color: $panel;
    border: 1px solid $border_dim;
    border-radius: 9px;
}

QPushButton#sectionHeader {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 11px 12px;
    text-align: left;
    color: $fg;
    font-weight: 600;
}

QPushButton#sectionHeader:hover {
    background-color: $hover;
    color: $accent;
}

QWidget#sectionContent {
    background-color: transparent;
}

/* ---- Card grid and character picker ---------------------------------- */
QWidget#cardThumbnail {
    background-color: $panel;
    border: 1px solid $border_dim;
    border-radius: 10px;
}

QWidget#cardThumbnail:hover {
    background-color: $hover;
    border-color: $border_strong;
}

QWidget#cardThumbnail[selected="true"] {
    background-color: $accent_soft;
    border: 2px solid $accent;
}

QLabel#cardImage {
    background-color: $bg_deep;
    border: none;
    border-radius: 7px;
    color: $fg_muted;
}

QLabel#cardName {
    background-color: transparent;
    color: $fg;
    font-weight: 600;
}

QLabel#cardMeta {
    background-color: transparent;
    color: $fg_muted;
    font-size: __SMALL_SIZE__px;
}

QWidget#characterSidebar {
    background-color: $panel;
    border-right: 1px solid $border_dim;
}

QWidget#libraryGrid, QWidget#libraryGridContents {
    background-color: transparent;
}

QScrollArea#detailTagsScroll,
QScrollArea#detailTagsScroll > QWidget > QWidget {
    background-color: transparent;
}

QWidget#emptyState {
    background-color: $bg_alt;
    border: 1px dashed $border_strong;
    border-radius: 12px;
}

QLabel#imagePreview {
    background-color: $bg_deep;
    color: $fg_muted;
    border: 1px dashed $border_strong;
    border-radius: 8px;
}

QWidget#gridSeparator {
    background-color: $border_dim;
}

/* ---- Tags and chat ---------------------------------------------------- */
QWidget#tagChip {
    background-color: $accent_soft;
    border: 1px solid $accent_dim;
    border-radius: 10px;
}

QLabel#tagText {
    color: $fg_dim;
    background-color: transparent;
}

QPushButton#tagRemove {
    background-color: transparent;
    color: $fg_muted;
    border: none;
    padding: 0;
    min-height: 0;
}

QPushButton#tagRemove:hover {
    background-color: transparent;
    color: $danger;
}

QFrame#chat_bubble {
    background-color: $panel;
    border: 1px solid $border_dim;
    border-radius: 11px;
}

QFrame#chat_bubble[role="user"] {
    background-color: $accent_soft;
    border-color: $accent_dim;
}

/* ---- Item views ------------------------------------------------------- */
QAbstractItemView, QListWidget, QTreeWidget, QTableWidget,
QListView, QTreeView, QTableView {
    background-color: $bg_deep;
    alternate-background-color: $bg_alt;
    border: 1px solid $border_dim;
    border-radius: 8px;
    color: $fg;
    selection-background-color: $select;
    selection-color: $fg_bright;
    outline: none;
}

QListWidget::item, QTreeWidget::item, QTableWidget::item {
    padding: 6px;
    color: $fg;
    border-radius: 5px;
}

QListWidget::item:hover, QTreeWidget::item:hover, QTableWidget::item:hover {
    background-color: $hover;
}

QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {
    background-color: $select;
    color: $fg_bright;
}

QListWidget::item:disabled, QTreeWidget::item:disabled {
    color: $muted_dim;
}

QHeaderView::section {
    background-color: $panel;
    color: $fg_muted;
    border: none;
    border-right: 1px solid $border_dim;
    border-bottom: 1px solid $border_dim;
    padding: 7px 8px;
    font-weight: 600;
}

QHeaderView::section:hover {
    background-color: $hover;
}

QTableCornerButton::section {
    background-color: $panel;
    border: none;
}

/* ---- Scrolling and splitters ----------------------------------------- */
QScrollArea {
    border: none;
    background-color: transparent;
}

QScrollBar:vertical {
    background-color: $scroll_track;
    width: 14px;
    margin: 0;
    border-radius: 7px;
}

QScrollBar::handle:vertical {
    background-color: $scroll_handle;
    border-radius: 5px;
    min-height: 32px;
    margin: 2px;
}

QScrollBar::handle:vertical:hover {
    background-color: $scroll_handle_hover;
}

QScrollBar::handle:vertical:pressed {
    background-color: $accent;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    border: none;
}

QScrollBar:horizontal {
    background-color: $scroll_track;
    height: 14px;
    margin: 0;
    border-radius: 7px;
}

QScrollBar::handle:horizontal {
    background-color: $scroll_handle;
    border-radius: 5px;
    min-width: 32px;
    margin: 2px;
}

QScrollBar::handle:horizontal:hover {
    background-color: $scroll_handle_hover;
}

QScrollBar::handle:horizontal:pressed {
    background-color: $accent;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    border: none;
}

QScrollBar::corner {
    background-color: $scroll_track;
}

QSplitter::handle {
    background-color: $border_dim;
}

QSplitter::handle:horizontal {
    width: 2px;
}

QSplitter::handle:vertical {
    height: 2px;
}

QSplitter::handle:hover {
    background-color: $accent_dim;
}

/* ---- Spin boxes ------------------------------------------------------- */
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 19px;
    border: none;
    border-left: 1px solid $border_dim;
    background-color: $bg_alt;
    border-top-right-radius: 6px;
}

QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 19px;
    border: none;
    border-left: 1px solid $border_dim;
    background-color: $bg_alt;
    border-bottom-right-radius: 6px;
}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background-color: $hover;
}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url("__SPIN_ARROW_UP__");
    width: 10px;
    height: 6px;
}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url("__SPIN_ARROW_DOWN__");
    width: 10px;
    height: 6px;
}

/* ---- Feedback and native helpers ------------------------------------- */
QProgressBar {
    background-color: $bg_deep;
    border: 1px solid $border_dim;
    border-radius: 6px;
    color: $fg;
    text-align: center;
    min-height: 18px;
}

QProgressBar::chunk {
    background-color: $accent;
    border-radius: 5px;
}

QStatusBar {
    background-color: $bg_alt;
    border-top: 1px solid $border_dim;
    color: $fg_muted;
    padding: 2px 6px;
}

QStatusBar::item {
    border: none;
}

QToolBar {
    background-color: $bg_alt;
    border: none;
    spacing: 6px;
    padding: 6px;
}

QToolTip {
    background-color: $panel;
    color: $fg;
    border: 1px solid $border_strong;
    border-radius: 5px;
    padding: 6px 8px;
}

QSlider::groove:horizontal {
    height: 4px;
    background-color: $border_dim;
    border-radius: 2px;
}

QSlider::sub-page:horizontal {
    background-color: $accent;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background-color: $accent;
    border: 2px solid $panel;
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 9px;
}

QSlider::handle:horizontal:hover {
    background-color: $accent_hover;
}

QFrame[frameShape="4"], QFrame[frameShape="5"] {
    background-color: $border_dim;
}
"""


def get_theme(theme: str = 'dark', font_size: int = 13) -> str:
    """Return the complete Qt stylesheet for *theme* and *font_size*."""
    palette = LIGHT_PALETTE if str(theme).strip().lower() == 'light' else DARK_PALETTE
    from string import Template

    css = Template(_THEME_TEMPLATE).safe_substitute(palette)
    return (
        css.replace('__FONT_SIZE__', str(font_size))
        .replace('__TITLE_SIZE__', str(font_size + 6))
        .replace('__SECTION_SIZE__', str(font_size + 1))
        .replace('__SMALL_SIZE__', str(max(7, font_size - 2)))
        .replace('__SPIN_ARROW_UP__', _arrow_path('spin_arrow_up.png'))
        .replace('__SPIN_ARROW_DOWN__', _arrow_path('spin_arrow_down.png'))
        .replace('__COMBO_ARROW_DOWN__', _arrow_path('combo_arrow_down.png'))
        .replace('__CHECK__', _arrow_path('check.svg'))
        .replace('__RADIO_CHECK__', _arrow_path('radio_check.svg'))
    )


def get_dark_theme(font_size: int = 13) -> str:
    return get_theme('dark', font_size)


def get_light_theme(font_size: int = 13) -> str:
    return get_theme('light', font_size)


def available_themes() -> list[str]:
    return ['dark', 'light']


def palette_for(theme: str) -> dict[str, str]:
    """Return the semantic colour palette of *theme*."""
    return LIGHT_PALETTE if str(theme).strip().lower() == 'light' else DARK_PALETTE


def current_palette() -> dict[str, str]:
    """The palette of the theme the user has configured."""
    try:
        from src.settings_manager import load_theme
        theme = load_theme()
    except Exception:
        theme = _current_theme
    return palette_for(theme)
