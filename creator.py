import atexit
import copy
import ctypes
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
from string import Template

if sys.version_info[:2] != (3, 10):
    raise SystemExit(
        "OpenSCR development requires Python 3.10. "
        f"The current interpreter is Python {sys.version_info.major}."
        f"{sys.version_info.minor}. Recreate .venv with Python 3.10."
    )

from builder import (
    DISPLAY_SECONDS_RANGE,
    MARGIN_MAX,
    MAX_IMAGES,
    SHADOW_OFFSET_LIMIT,
    TEXT_SIZE_MAX,
    TEXT_SIZE_MIN,
    TRANSITION_SECONDS_RANGE,
    build_screensaver,
    clamp_number,
    clamp_text_size,
    unc_host,
    is_supported_image,
    is_supported_video,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    MAX_VIDEO_BYTES,
    MAX_WEB_PAGES,
    WEB_REFRESH_MINUTES_RANGE,
    media_item_from_source,
    project_media_entries,
    sanitize_media_item,
    sanitize_url,
    INPUT_DELAY_RANGE,
    MAX_AUTHOR_LENGTH,
    MAX_DESCRIPTION_LENGTH,
    MAX_EXIT_SEQUENCE,
    MAX_NAME_LENGTH,
    MOUSE_THRESHOLD_RANGE,
    sanitize_general,
    ELEMENT_SIZE_RANGE,
    MAX_CSS_SELECTOR,
    MAX_CUSTOM_CSS,
    MAX_ELEMENT_IMAGE_BYTES,
    MAX_ELEMENTS,
    MAX_WEB_ELEMENTS,
    MOTION_INTERVAL_RANGE,
    MOTION_SPEED_RANGE,
    WEB_ELEMENT_SIZE_RANGE,
    WEB_ZOOM_RANGE,
    default_element,
    normalize_elements,
    resolve_transitions,
    sanitize_selector,
    sanitize_color,
    sanitize_markup,
)
from build_worker import (
    ScrBuildThread,
)
from pathlib import Path
from PySide2.QtCore import (
    QRegExp,
    Qt, QPointF, QProcess, QSize, QSettings, QTimer, QTranslator, QLibraryInfo,
)
from PySide2.QtGui import (
    QRegExpValidator,
    QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF,
    QTextCharFormat,
)
from PySide2.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAction, QActionGroup, QApplication,
    QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox,
    QDialog, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QPlainTextEdit,
    QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplashScreen,
    QStackedWidget, QStyleFactory, QTextEdit, QToolButton, QVBoxLayout,
    QWidget,
)

from openscr_variables import (
    AVAILABLE_VARIABLES,
    variable_examples,
)
from ui_icons import svg_icon
from ui_widgets import ImageDropList, LayoutPreview, TransitionPreview

APP_VERSION = "2.2.0"
PROJECT_URL = "https://github.com/bjmvictor/OpenSCR"
MEDIA_PAGE = 1
KEYBOARD_EXIT_OPTIONS = (
    ("any", "Qualquer tecla"),
    ("sequence", "Digitar uma sequência"),
    ("none", "Ignorar o teclado"),
)
DROP_PLACEHOLDER = "Arraste imagens, vídeos, pastas ou links para cá"
CSS_PLACEHOLDER = "Ex.: .card { color: white !important; }"
TEXT_PLACEHOLDER = (
    "Digite seu texto aqui...\n\n"
    "Exemplo:\n"
    "Hoje é {weekday}, {date}\n"
    "{time_seconds}"
)


EFFECTS = (
    ("fade", "Fade"),
    ("gradient", "Degradê"),
    ("slide_left", "Deslizar para esquerda"),
    ("slide_right", "Deslizar para direita"),
    ("slide_up", "Deslizar para cima"),
    ("slide_down", "Deslizar para baixo"),
    ("zoom", "Zoom"),
    ("pixel", "Pixel"),
    ("dissolve", "Dissolver"),
    ("glitch", "Glitch"),
    ("blinds", "Persianas"),
)

POSITIONS = (
    ("Inferior direito", "bottom_right"),
    ("Superior esquerdo", "top_left"),
    ("Superior direito", "top_right"),
    ("Inferior esquerdo", "bottom_left"),
    ("Superior central", "top_center"),
    ("Inferior central", "bottom_center"),
    ("Centro", "center"),
    ("Centro esquerdo", "center_left"),
    ("Centro direito", "center_right"),
)

MOTIONS = (
    ("Fixo", "fixed"),
    ("Trocar de canto", "corners"),
    ("Flutuar pela tela", "float"),
)

ELEMENT_ICONS = {"text": "text", "image": "images", "web": "web"}
ELEMENT_NAMES = {"text": "Texto {number}", "image": "Imagem {number}", "web": "Web {number}"}

# The editor shows text at half of its on-screen size so large fonts
# (up to 300 pt) stay editable; sizes are converted back when saving.
EDITOR_SCALE = 0.5

# Item data role that keeps the untranslated text of combo/list items.
SOURCE_ROLE = Qt.UserRole + 10

SUPPORTED_LANGUAGES = ("pt_BR", "en", "es", "fr", "zh_CN", "ja")
SUPPORTED_THEMES = ("system", "light", "dark")

THEME_COLORS = {
    "light": {
        "window": "#F3F4F6", "card": "#FFFFFF", "input": "#FFFFFF",
        "border": "#E3E6EB", "border_strong": "#CBD2DB",
        "text": "#1F2328", "muted": "#6B7280",
        "accent": "#2563EB", "accent_hover": "#1D4ED8",
        "accent_pressed": "#1E40AF", "accent_text": "#FFFFFF",
        "accent_soft": "#E6EEFF", "hover": "#F1F4F8",
        "disabled_bg": "#EEF0F3", "disabled_text": "#9AA3AF",
    },
    "dark": {
        "window": "#15171C", "card": "#1E2128", "input": "#262A32",
        "border": "#2E333C", "border_strong": "#3F4652",
        "text": "#E6E8EB", "muted": "#9AA3AF",
        "accent": "#4F8CFF", "accent_hover": "#6A9EFF",
        "accent_pressed": "#3B78EC", "accent_text": "#FFFFFF",
        "accent_soft": "#24324B", "hover": "#2A2F38",
        "disabled_bg": "#22262D", "disabled_text": "#5F6672",
    },
}

STYLE_SHEET = Template("""
QToolTip {
    background: $card; color: $text; border: 1px solid $border;
    padding: 4px 6px; border-radius: 6px;
}
#AppHeader { background: $card; border-bottom: 1px solid $border; }
#AppTitle { font-size: 17pt; font-weight: 700; color: $text; }
#AppSubtitle, #MutedLabel, #BusyLabel { color: $muted; }
QLabel#WarningLabel { color: #E5484D; font-weight: 600; }
QGroupBox {
    background: $card; border: 1px solid $border; border-radius: 12px;
    margin-top: 24px; padding: 14px 12px 12px 12px;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 6px; top: 4px; padding: 0 2px; color: $text;
}
QPushButton {
    background: $card; color: $text; border: 1px solid $border_strong;
    border-radius: 8px; padding: 6px 14px; min-height: 18px;
}
QPushButton:hover { background: $hover; border-color: $accent; }
QPushButton:pressed { background: $accent_soft; }
QPushButton:focus { border-color: $accent; }
QPushButton:disabled {
    background: $disabled_bg; color: $disabled_text; border-color: $border;
}
QPushButton#PrimaryButton {
    background: $accent; color: $accent_text; border: 1px solid $accent;
    font-weight: 600; padding: 7px 18px;
}
QPushButton#PrimaryButton:hover {
    background: $accent_hover; border-color: $accent_hover;
}
QPushButton#PrimaryButton:pressed {
    background: $accent_pressed; border-color: $accent_pressed;
}
QPushButton#PrimaryButton:disabled {
    background: $disabled_bg; color: $disabled_text; border-color: $border;
}
QToolButton#NavButton {
    background: transparent; color: $muted; border: none;
    border-radius: 10px; padding: 6px 16px; min-width: 64px; font-weight: 600;
}
QToolButton#NavButton:hover { background: $hover; color: $text; }
QToolButton#NavButton:checked { background: $accent_soft; color: $accent; }
QToolButton#IconButton {
    background: transparent; border: 1px solid transparent;
    border-radius: 8px; padding: 5px;
}
QToolButton#IconButton:hover { background: $hover; border-color: $border_strong; }
QToolButton#IconButton:pressed { background: $accent_soft; }
QStackedWidget, QStackedWidget > QWidget { background: transparent; }
QPushButton#FormatButton { min-width: 30px; max-width: 30px; padding: 6px 0; }
QPushButton#ColorButton { text-align: left; padding-left: 10px; }
QTextEdit, QPlainTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input; color: $text; border: 1px solid $border_strong;
    border-radius: 8px; padding: 4px 8px;
    selection-background-color: $accent; selection-color: $accent_text;
}
QSpinBox, QDoubleSpinBox, QComboBox { min-height: 22px; }
QTextEdit { padding: 6px; }
QTextEdit:hover, QPlainTextEdit:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border-color: $accent;
}
QTextEdit:focus, QPlainTextEdit:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid $accent;
}
QSpinBox, QDoubleSpinBox { padding-right: 22px; }
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border; width: 20px; border: none;
    background: transparent;
}
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-position: top right; margin-top: 3px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-position: bottom right; margin-bottom: 3px;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url($icon_dir/up.png); width: 10px; height: 10px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QComboBox::down-arrow {
    image: url($icon_dir/down.png); width: 10px; height: 10px;
}
QSpinBox::up-arrow:hover, QDoubleSpinBox::up-arrow:hover {
    image: url($icon_dir/up_hover.png);
}
QSpinBox::down-arrow:hover, QDoubleSpinBox::down-arrow:hover,
QComboBox::down-arrow:hover {
    image: url($icon_dir/down_hover.png);
}
QCheckBox::indicator, QListWidget::indicator {
    width: 16px; height: 16px; border: 1px solid $border_strong;
    border-radius: 4px; background: $input;
}
QCheckBox::indicator:hover, QListWidget::indicator:hover {
    border-color: $accent;
}
QCheckBox::indicator:checked, QListWidget::indicator:checked {
    background: $accent; border-color: $accent;
    image: url($icon_dir/check.png);
}
QComboBox { padding-right: 24px; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 24px; border: none; background: transparent;
}
QComboBox QAbstractItemView {
    background: $card; color: $text; border: 1px solid $border;
    selection-background-color: $accent_soft; selection-color: $text;
    outline: 0; padding: 4px;
}
QListWidget {
    background: $input; color: $text; border: 1px solid $border;
    border-radius: 10px; padding: 4px; outline: 0;
}
QListWidget::item { padding: 5px 6px; border-radius: 6px; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $accent_soft; color: $text; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical {
    background: transparent; width: 10px; margin: 2px;
}
QScrollBar:horizontal {
    background: transparent; height: 10px; margin: 2px;
}
QScrollBar::handle:vertical {
    background: $border_strong; border-radius: 3px; min-height: 32px;
}
QScrollBar::handle:horizontal {
    background: $border_strong; border-radius: 3px; min-width: 32px;
}
QScrollBar::handle:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QMenuBar { background: $card; color: $text; padding: 2px 6px; }
QMenuBar::item { padding: 4px 10px; border-radius: 6px; background: transparent; }
QMenuBar::item:selected { background: $hover; }
QMenu {
    background: $card; color: $text; border: 1px solid $border;
    border-radius: 8px; padding: 4px;
}
QMenu::item { padding: 6px 24px 6px 26px; border-radius: 6px; }
QMenu::item:selected { background: $accent_soft; color: $text; }
QMenu::item:disabled { color: $disabled_text; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }
QStatusBar { background: $card; color: $muted; border-top: 1px solid $border; }
QStatusBar::item { border: none; }
QSplitter::handle { background: transparent; }
QCheckBox { spacing: 8px; }
""")


def system_prefers_dark():
    """Read the Windows "app mode" preference; other platforms use light."""
    if sys.platform != "win32":
        return False
    settings = QSettings(
        "HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion"
        "\\Themes\\Personalize",
        QSettings.NativeFormat,
    )
    return str(settings.value("AppsUseLightTheme", 1)) == "0"


def build_palette(colors):
    palette = QPalette()
    roles = (
        (QPalette.Window, "window"), (QPalette.WindowText, "text"),
        (QPalette.Base, "input"), (QPalette.AlternateBase, "hover"),
        (QPalette.Text, "text"), (QPalette.Button, "card"),
        (QPalette.ButtonText, "text"), (QPalette.ToolTipBase, "card"),
        (QPalette.ToolTipText, "text"), (QPalette.Highlight, "accent"),
        (QPalette.HighlightedText, "accent_text"), (QPalette.Link, "accent"),
        (QPalette.PlaceholderText, "muted"), (QPalette.Mid, "border_strong"),
        (QPalette.Midlight, "border"), (QPalette.Light, "card"),
        (QPalette.Dark, "border_strong"),
    )
    for role, key in roles:
        palette.setColor(role, QColor(colors[key]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor(colors["disabled_text"]))
    return palette


_ICON_DIRS = {}


def theme_icon_dir(name, colors):
    """Render the arrow/check glyphs used by the style sheet.

    Qt style sheets can only draw these sub-controls from image files, so
    they are painted once per theme into a private mkdtemp() directory
    (owner-only permissions) that is removed when the application exits.
    """
    if name in _ICON_DIRS:
        return _ICON_DIRS[name]
    directory = Path(tempfile.mkdtemp(prefix=f"OpenSCR-ui-{name}-"))
    atexit.register(shutil.rmtree, str(directory), True)

    def render(filename, color, points, width=1.8, size=20):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color), width)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(x * size, y * size) for x, y in points]))
        painter.end()
        pixmap.save(str(directory / filename), "PNG")

    up = ((0.25, 0.62), (0.5, 0.37), (0.75, 0.62))
    down = ((0.25, 0.38), (0.5, 0.63), (0.75, 0.38))
    render("up.png", colors["muted"], up, 2.4)
    render("down.png", colors["muted"], down, 2.4)
    render("up_hover.png", colors["accent"], up, 2.4)
    render("down_hover.png", colors["accent"], down, 2.4)
    render("check.png", colors["accent_text"],
           ((0.24, 0.52), (0.43, 0.70), (0.77, 0.32)), 2.6)
    _ICON_DIRS[name] = directory.as_posix()
    return _ICON_DIRS[name]


def color_swatch(color, size=16):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QColor(128, 128, 128, 160))
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 4, 4)
    painter.end()
    return QIcon(pixmap)


def load_translations(language):
    # The language comes from the registry (QSettings); whitelist it so it
    # can never be used to build a path outside the locales folder.
    if language not in SUPPORTED_LANGUAGES:
        return {}
    path = resource_path(f"locales/{language}.json")
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}

# -----------------------------------------------------
# ASSETS / APPID
# -----------------------------------------------------

def configure_windows_app_id():
    if sys.platform != "win32":
        return

    app_id = "bjmvictor.OpenSCR"

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            app_id
        )
    except Exception:
        pass

def resource_path(relative_path: str) -> Path:
    if getattr(sys, "frozen", False):
        base_path = Path(sys._MEIPASS)
    else:
        base_path = Path(__file__).resolve().parent

    return base_path / relative_path

class OpenSCRCreator(
    QMainWindow
):
    def __init__(self):
        super().__init__()
        self.build_thread = None
        self.preview_process = None
        self.preview_started = False
        self.preview_output = ""
        self.preview_dir = None
        self.theme = "system"
        self.theme_colors = THEME_COLORS["light"]
        self.theme_actions = {}
        self.language_actions = {}
        self.icon_bindings = []
        self.current_project_path = None
        self.saved_project_state = None
        self.recent_menu = None
        self.loading_index = 0
        self.loading_timer = QTimer(self)
        self.loading_timer.timeout.connect(self.update_loading_indicator)

        self.media = []
        self._loading_media = False
        self.background_color = "#000000"
        self.elements = []
        self.current_layer = -1
        self._loading_layer = False
        self.preview_effect_override = None
        self.variable_samples = variable_examples()

        self.setWindowTitle("OpenSCR")
        icon_path = resource_path("assets/OpenSCR.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.resize(1240, 820)
        self.setMinimumSize(980, 640)

        self.setup_ui()
        self.load_preferences()
        first = default_element("text", self.translate("Texto {number}").format(number=1))
        first["text"] = "{weekday}, {date}\n{time_seconds}"
        self.set_elements([first])
        self.saved_project_state = self.project_state()

    # -----------------------------------------------------
    # UI
    # -----------------------------------------------------

    def bind_icon(self, widget, name, role="text"):
        """Register a widget whose SVG icon must follow the theme colors."""
        self.icon_bindings.append((widget, name, role))
        if hasattr(self, "theme_colors"):
            self._apply_icon(widget, name, role)

    def _apply_icon(self, widget, name, role):
        colors = self.theme_colors
        ratio = self.devicePixelRatioF()
        if role == "nav":
            icon = svg_icon(name, colors["muted"], colors["accent"],
                            colors["disabled_text"], 22, ratio)
            size = 22
        elif role == "primary":
            icon = svg_icon(name, colors["accent_text"], None,
                            colors["disabled_text"], 18, ratio)
            size = 18
        else:
            icon = svg_icon(name, colors["text"], None,
                            colors["disabled_text"], 18, ratio)
            size = 18
        widget.setIcon(icon)
        widget.setIconSize(QSize(size, size))

    def refresh_icons(self):
        for widget, name, role in self.icon_bindings:
            self._apply_icon(widget, name, role)
        if hasattr(self, "image_list"):
            for row in range(self.image_list.count()):
                item = self.image_list.item(row)
                kind = (item.data(Qt.UserRole) or {}).get("type")
                if kind in ("video", "web"):
                    item.setIcon(self.media_icon(kind))
        if hasattr(self, "layer_list"):
            for row, element in enumerate(self.elements[:self.layer_list.count()]):
                self.layer_list.item(row).setIcon(self.element_icon(element["type"]))

    def icon_button(self, name, tooltip):
        button = QToolButton()
        button.setObjectName("IconButton")
        button.setToolTip(tooltip)
        button.setCursor(Qt.PointingHandCursor)
        self.bind_icon(button, name)
        return button

    @staticmethod
    def card(title, layout_class=QVBoxLayout):
        group = QGroupBox(title)
        layout = layout_class(group)
        return group, layout

    @staticmethod
    def hint(text):
        label = QLabel(text)
        label.setObjectName("MutedLabel")
        label.setWordWrap(True)
        return label

    @staticmethod
    def scroll_page(widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def setup_ui(self):
        self.setup_menu()
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        header_widget = QWidget()
        header_widget.setObjectName("AppHeader")
        header_widget.setAttribute(Qt.WA_StyledBackground, True)
        header = QHBoxLayout(header_widget)
        header.setContentsMargins(18, 8, 18, 8)
        header.setSpacing(8)

        logo_path = resource_path("assets/logo.png")
        if logo_path.exists():
            logo = QLabel()
            ratio = self.devicePixelRatioF()
            pixmap = QPixmap(str(logo_path)).scaled(
                int(36 * ratio), int(36 * ratio),
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
            pixmap.setDevicePixelRatio(ratio)
            logo.setPixmap(pixmap)
            header.addWidget(logo)

        title = QLabel("OpenSCR")
        title.setObjectName("AppTitle")
        subtitle = QLabel("Open Source Windows Screensaver Creator")
        subtitle.setObjectName("AppSubtitle")
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(title)
        brand.addWidget(subtitle)
        header.addLayout(brand)
        header.addStretch(1)

        # Navigation: one tab per area of the screen saver.
        self.pages = QStackedWidget()
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for index, (icon_name, label, builder_method) in enumerate((
            ("general", "Geral", self.create_general_page),
            ("images", "Mídia", self.create_images_page),
            ("effects", "Efeitos", self.create_effects_page),
            ("layers", "Elementos", self.create_elements_page),
        )):
            button = QToolButton()
            button.setObjectName("NavButton")
            button.setText(label)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            self.bind_icon(button, icon_name, "nav")
            self.nav_group.addButton(button, index)
            header.addWidget(button)
            self.pages.addWidget(builder_method())
        self.nav_group.buttonClicked[int].connect(self.show_page)
        # The editor always opens on the media tab.
        self.nav_group.button(MEDIA_PAGE).setChecked(True)
        self.pages.setCurrentIndex(MEDIA_PAGE)
        header.addStretch(1)

        self.loading_label = QLabel()
        self.loading_label.setObjectName("BusyLabel")
        self.loading_label.setMinimumWidth(110)
        self.loading_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.loading_label.setVisible(False)
        header.addWidget(self.loading_label)

        self.preview_button = QPushButton("Visualizar")
        self.preview_button.setToolTip("Abrir o protetor de tela em tela cheia")
        self.bind_icon(self.preview_button, "play")
        self.build_button = QPushButton("Gerar .SCR")
        self.build_button.setObjectName("PrimaryButton")
        self.bind_icon(self.build_button, "build", "primary")
        for button in (self.preview_button, self.build_button):
            button.setCursor(Qt.PointingHandCursor)
        self.preview_button.clicked.connect(self.preview)
        self.build_button.clicked.connect(self.build_scr)
        header.addWidget(self.preview_button)
        header.addWidget(self.build_button)

        main_layout.addWidget(header_widget)
        main_layout.addWidget(self.pages, 1)
        self.statusBar().setSizeGripEnabled(False)

    def show_page(self, index):
        self.pages.setCurrentIndex(index)

    def setup_menu(self):
        file_menu = self.menuBar().addMenu("Arquivo")

        open_action = QAction("Abrir projeto...", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(
            lambda checked=False: self.import_project()
        )
        file_menu.addAction(open_action)

        self.recent_menu = file_menu.addMenu("Recentes")
        self.update_recent_projects_menu()
        file_menu.addSeparator()

        save_action = QAction("Salvar", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_project)
        file_menu.addAction(save_action)

        save_as_action = QAction("Salvar como...", self)
        save_as_action.setShortcut("Ctrl+Shift+S")
        save_as_action.triggered.connect(self.save_project_as)
        file_menu.addAction(save_as_action)
        file_menu.addSeparator()

        exit_action = QAction("Sair", self)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        view_menu = self.menuBar().addMenu("Exibir")
        theme_menu = view_menu.addMenu("Tema")
        theme_group = QActionGroup(self)
        for label, value in (("Sistema", "system"), ("Claro", "light"), ("Escuro", "dark")):
            action = QAction(label, self, checkable=True)
            action.triggered.connect(lambda checked=False, selected=value: self.set_theme(selected))
            theme_group.addAction(action)
            theme_menu.addAction(action)
            self.theme_actions[value] = action

        language_menu = view_menu.addMenu("Idioma")
        language_group = QActionGroup(self)
        for label, value in (
            ("Português (Brasil)", "pt_BR"), ("English", "en"),
            ("Español", "es"), ("Français", "fr"),
            ("中文", "zh_CN"), ("日本語", "ja"),
        ):
            action = QAction(label, self, checkable=True)
            action.triggered.connect(lambda checked=False, selected=value: self.set_language(selected))
            language_group.addAction(action)
            language_menu.addAction(action)
            self.language_actions[value] = action

        help_menu = self.menuBar().addMenu("Sobre")
        about_action = QAction("Sobre o OpenSCR", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def load_preferences(self):
        settings = QSettings("bjmvictor", "OpenSCR")
        self.set_theme(settings.value("theme", "system"))
        self.set_language(settings.value("language", "pt_BR"), persist=False)

    def set_theme(self, theme):
        theme = theme if theme in SUPPORTED_THEMES else "system"
        self.theme = theme
        effective = theme
        if theme == "system":
            effective = "dark" if system_prefers_dark() else "light"
        colors = THEME_COLORS[effective]
        app = QApplication.instance()
        app.setPalette(build_palette(colors))
        app.setStyleSheet(STYLE_SHEET.substitute(
            colors, icon_dir=theme_icon_dir(effective, colors)
        ))
        self.theme_colors = colors
        self.refresh_icons()
        if hasattr(self, "layout_preview"):
            self.layout_preview.accent = QColor(colors["accent"])
            self.layout_preview.update()
        if theme in self.theme_actions:
            self.theme_actions[theme].setChecked(True)
        QSettings("bjmvictor", "OpenSCR").setValue("theme", theme)

    def set_language(self, language, persist=True):
        language = language if language in SUPPORTED_LANGUAGES else "pt_BR"
        if language in self.language_actions:
            self.language_actions[language].setChecked(True)
        if persist:
            QSettings("bjmvictor", "OpenSCR").setValue("language", language)
        self.translations = load_translations(language)
        self.language = language
        self._apply_translation()
        if hasattr(self, "text_edit"):
            self.text_edit.setPlaceholderText(self.translate(TEXT_PLACEHOLDER))
            self.element_url.setPlaceholderText(self.translate("Ex.: http://servidor/status"))
            self.element_selector.setPlaceholderText(self.translate("Ex.: #status"))
            self.element_css.setPlaceholderText(self.translate(CSS_PLACEHOLDER))
            self.element_image_path.setPlaceholderText(self.translate("Nenhuma imagem escolhida"))
            self.element_width.setSpecialValueText(self.translate("Original"))
            self.element_refresh.setSpecialValueText(self.translate("Nunca"))
            self.element_interval.setPrefix(self.translate("a cada "))
        if hasattr(self, "saver_name"):
            self.saver_name.setPlaceholderText(self.translate("Ex.: Avisos da recepção"))
            self.exit_sequence.setPlaceholderText(self.translate("Ex.: sair"))
        if hasattr(self, "image_list"):
            self.image_list.placeholder = self.translate(DROP_PLACEHOLDER)
            self.image_list.viewport().update()
            self.update_image_count()
            self.update_media_details()
            self.web_refresh.setSpecialValueText(self.translate("Nunca"))
        self.refresh_variables_list()
        self._install_qt_translator(language)

    def _apply_translation(self):
        """Translate every UI string from its original Portuguese source.

        The source is remembered on each object the first time it is seen,
        so switching languages never depends on reverse-mapping translated
        text (two sources can share one translation, e.g. "Preview").
        Only strings that are translation keys are touched; user data such
        as colors, file names and text-layer names is left alone.
        """
        keys = self.translations

        def translated(obj, prop, current):
            source = obj.property(prop)
            if source is None:
                if not current or current not in keys:
                    return None
                obj.setProperty(prop, current)
                source = current
            return self.translate(source)

        for widget in self.findChildren(QWidget):
            if isinstance(widget, (QLabel, QAbstractButton)):
                text = translated(widget, "i18n_text", widget.text())
                if text is not None:
                    widget.setText(text)
            tooltip = translated(widget, "i18n_tooltip", widget.toolTip())
            if tooltip is not None:
                widget.setToolTip(tooltip)
        for group in self.findChildren(QGroupBox):
            title = translated(group, "i18n_title", group.title())
            if title is not None:
                group.setTitle(title)
        for action in self.findChildren(QAction):
            text = translated(action, "i18n_text", action.text())
            if text is not None:
                action.setText(text)
        for menu in self.menuBar().findChildren(QMenu):
            title = translated(menu, "i18n_title", menu.title())
            if title is not None:
                menu.setTitle(title)
        for combo in self.findChildren(QComboBox):
            for index in range(combo.count()):
                source = combo.itemData(index, SOURCE_ROLE)
                if source is None:
                    source = combo.itemText(index)
                    if source not in keys:
                        continue
                    combo.setItemData(index, source, SOURCE_ROLE)
                combo.setItemText(index, self.translate(source))
        effects_list = getattr(self, "effects_list", None)
        if effects_list is not None:
            for index in range(effects_list.count()):
                item = effects_list.item(index)
                source = item.data(SOURCE_ROLE)
                if source is None:
                    source = item.text()
                    if source not in keys:
                        continue
                    item.setData(SOURCE_ROLE, source)
                item.setText(self.translate(source))

    def _install_qt_translator(self, language):
        app = QApplication.instance()
        previous = getattr(app, "openscr_qt_translator", None)
        if previous is not None:
            app.removeTranslator(previous)
        translator = QTranslator(app)
        translations_path = QLibraryInfo.location(QLibraryInfo.TranslationsPath)
        if translator.load(f"qtbase_{language}", translations_path):
            app.installTranslator(translator)
            app.openscr_qt_translator = translator
        else:
            app.openscr_qt_translator = None

    def translate(self, source):
        return getattr(self, "translations", {}).get(source, source)

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(self.translate("Sobre o OpenSCR"))
        box.setIconPixmap(self.windowIcon().pixmap(64, 64))
        box.setText(f"<h3>OpenSCR {APP_VERSION}</h3>")
        box.setInformativeText(
            f"{self.translate('Open Source Windows Screensaver Creator')}<br><br>"
            f"{self.translate('Desenvolvido por')} <b>Benjamin Victor</b><br>"
            f'<a href="{PROJECT_URL}">{PROJECT_URL}</a><br><br>'
            f"{self.translate('Licença MIT · Python, PySide2/Qt 5 e runtime nativo Win32')}"
        )
        box.setTextFormat(Qt.RichText)
        (box.exec if hasattr(box, "exec") else box.exec_)()

    # -----------------------------------------------------
    # PAGE: GENERAL
    # -----------------------------------------------------

    def create_general_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(14, 4, 14, 10)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        identity_group, identity_layout = self.card("Identificação")
        identity_form = QFormLayout()
        self.style_form(identity_form)
        self.saver_name = QLineEdit()
        self.saver_name.setMaxLength(MAX_NAME_LENGTH)
        self.saver_name.setPlaceholderText("Ex.: Avisos da recepção")
        self.saver_author = QLineEdit()
        self.saver_author.setMaxLength(MAX_AUTHOR_LENGTH)
        self.saver_version = QLineEdit("1.0")
        self.saver_version.setMaxLength(23)
        self.saver_version.setValidator(QRegExpValidator(
            QRegExp(r"\d{1,5}(\.\d{1,5}){0,3}"), self.saver_version
        ))
        self.saver_description = QPlainTextEdit()
        self.saver_description.setFixedHeight(84)
        self.saver_description.textChanged.connect(self.limit_description)
        identity_form.addRow("Nome:", self.saver_name)
        identity_form.addRow("Autor:", self.saver_author)
        identity_form.addRow("Versão:", self.saver_version)
        identity_form.addRow("Descrição:", self.saver_description)
        identity_layout.addLayout(identity_form)
        identity_layout.addWidget(self.hint(
            "O nome aparece na lista de proteções de tela do Windows e é "
            "sugerido como nome do arquivo .scr. Autor, versão e descrição "
            "ficam nas propriedades do arquivo e no botão Configurações."
        ))
        left.addWidget(identity_group)

        display_group, display_layout = self.card("Exibição")
        self.show_cursor = QCheckBox("Exibir o ponteiro do mouse")
        display_layout.addWidget(self.show_cursor)
        display_layout.addWidget(self.hint(
            "Útil quando mover o mouse não encerra a proteção de tela."
        ))
        left.addWidget(display_group)
        left.addStretch()

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        exit_group, exit_layout = self.card("Como sair da proteção de tela")
        exit_form = QFormLayout()
        self.style_form(exit_form)
        self.exit_on_mouse_move = QCheckBox("Mover o mouse")
        self.mouse_threshold = QSpinBox()
        self.mouse_threshold.setRange(*MOUSE_THRESHOLD_RANGE)
        self.mouse_threshold.setSuffix(" px")
        self.mouse_threshold.setToolTip(
            "Distância que o mouse precisa percorrer para encerrar"
        )
        self.exit_on_click = QCheckBox("Clicar com o mouse")
        self.keyboard_exit = QComboBox()
        for value, label in KEYBOARD_EXIT_OPTIONS:
            self.keyboard_exit.addItem(label, value)
        self.exit_sequence = QLineEdit()
        self.exit_sequence.setMaxLength(MAX_EXIT_SEQUENCE)
        self.exit_sequence.setPlaceholderText("Ex.: sair")
        self.exit_sequence_label = QLabel("Sequência:")
        self.input_delay = QDoubleSpinBox()
        self.input_delay.setRange(*INPUT_DELAY_RANGE)
        self.input_delay.setSingleStep(0.5)
        self.input_delay.setDecimals(1)
        self.input_delay.setSuffix(" s")
        exit_form.addRow(self.exit_on_mouse_move)
        exit_form.addRow("Sensibilidade do movimento:", self.mouse_threshold)
        exit_form.addRow(self.exit_on_click)
        exit_form.addRow("Teclado:", self.keyboard_exit)
        exit_form.addRow(self.exit_sequence_label, self.exit_sequence)
        exit_form.addRow("Ignorar entradas no início:", self.input_delay)
        exit_layout.addLayout(exit_form)
        self.exit_warning = QLabel(
            "Escolha pelo menos uma forma de sair. Sem isso, qualquer tecla "
            "encerra a proteção de tela."
        )
        self.exit_warning.setObjectName("WarningLabel")
        self.exit_warning.setWordWrap(True)
        exit_layout.addWidget(self.exit_warning)
        exit_layout.addWidget(self.hint(
            "Com a sequência, a proteção de tela só fecha quando ela é digitada "
            "(maiúsculas e minúsculas são iguais). Ctrl+Alt+Del sempre funciona. "
            "A sequência não é uma senha: para proteger o computador, use a "
            "opção de bloqueio abaixo."
        ))
        right.addWidget(exit_group)

        after_group, after_layout = self.card("Ao sair")
        self.lock_on_exit = QCheckBox("Bloquear o computador (exige a senha do Windows)")
        after_layout.addWidget(self.lock_on_exit)
        right.addWidget(after_group)
        right.addStretch()

        for checkbox in (self.exit_on_mouse_move, self.exit_on_click):
            checkbox.toggled.connect(self.update_general_state)
        self.keyboard_exit.currentIndexChanged.connect(self.update_general_state)
        self.exit_sequence.textChanged.connect(self.update_general_state)
        self.set_general(sanitize_general({}))

        left_widget = QWidget()
        left_widget.setLayout(left)
        right_widget = QWidget()
        right_widget.setLayout(right)
        layout.addWidget(left_widget, 1)
        layout.addWidget(right_widget, 1)
        return self.scroll_page(page)

    def limit_description(self):
        text = self.saver_description.toPlainText()
        if len(text) > MAX_DESCRIPTION_LENGTH:
            cursor = self.saver_description.textCursor()
            self.saver_description.setPlainText(text[:MAX_DESCRIPTION_LENGTH])
            cursor.setPosition(min(cursor.position(), MAX_DESCRIPTION_LENGTH))
            self.saver_description.setTextCursor(cursor)

    def update_general_state(self, *args):
        self.mouse_threshold.setEnabled(self.exit_on_mouse_move.isChecked())
        sequence = self.keyboard_exit.currentData() == "sequence"
        self.exit_sequence.setVisible(sequence)
        self.exit_sequence_label.setVisible(sequence)
        keyboard_works = self.keyboard_exit.currentData() == "any" or (
            sequence and self.exit_sequence.text().strip()
        )
        self.exit_warning.setVisible(not (
            self.exit_on_mouse_move.isChecked() or self.exit_on_click.isChecked()
            or keyboard_works
        ))

    def get_general(self):
        return {
            "name": self.saver_name.text().strip(),
            "author": self.saver_author.text().strip(),
            "version": self.saver_version.text().strip() or "1.0",
            "description": self.saver_description.toPlainText().strip(),
            "exit_on_mouse_move": self.exit_on_mouse_move.isChecked(),
            "mouse_threshold": self.mouse_threshold.value(),
            "exit_on_click": self.exit_on_click.isChecked(),
            "keyboard_exit": self.keyboard_exit.currentData(),
            "exit_sequence": self.exit_sequence.text(),
            "input_delay_seconds": round(self.input_delay.value(), 1),
            "show_cursor": self.show_cursor.isChecked(),
            "lock_on_exit": self.lock_on_exit.isChecked(),
        }

    def set_general(self, general):
        self.saver_name.setText(general["name"])
        self.saver_author.setText(general["author"])
        self.saver_version.setText(general["version"])
        self.saver_description.setPlainText(general["description"])
        self.exit_on_mouse_move.setChecked(general["exit_on_mouse_move"])
        self.mouse_threshold.setValue(general["mouse_threshold"])
        self.exit_on_click.setChecked(general["exit_on_click"])
        self.set_combo_data(self.keyboard_exit, general["keyboard_exit"])
        self.exit_sequence.setText(general["exit_sequence"])
        self.input_delay.setValue(general["input_delay_seconds"])
        self.show_cursor.setChecked(general["show_cursor"])
        self.lock_on_exit.setChecked(general["lock_on_exit"])
        self.update_general_state()

    def suggested_scr_name(self):
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", self.saver_name.text()).strip(" .")
        return f"{name or 'MeuProtetor'}.scr"

    # -----------------------------------------------------
    # PAGE: IMAGES
    # -----------------------------------------------------

    def create_images_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(14, 4, 14, 10)
        layout.setSpacing(14)

        images_group, images_layout = self.card("Mídia")
        images_layout.addWidget(self.hint(
            "Arraste imagens, vídeos, pastas ou links do navegador para a "
            "lista, ou use os botões abaixo. Arraste os itens para mudar a ordem."
        ))
        self.image_list = ImageDropList()
        self.image_list.setMinimumHeight(260)
        self.image_list.setSpacing(2)
        self.image_list.placeholder = DROP_PLACEHOLDER
        self.image_list.filesDropped.connect(self.add_media_sources)
        self.image_list.model().rowsMoved.connect(self.sync_images_from_widget)
        self.image_list.itemSelectionChanged.connect(self.update_media_details)
        images_layout.addWidget(self.image_list, 1)

        toolbar = QHBoxLayout()
        add_image = QPushButton("Adicionar")
        add_image.setToolTip("Adicionar imagens ou vídeos")
        self.bind_icon(add_image, "add")
        add_image.clicked.connect(self.add_images)
        add_web = QPushButton("Página web")
        add_web.setToolTip("Adicionar o endereço de uma página web")
        self.bind_icon(add_web, "web")
        add_web.clicked.connect(self.add_web_page)
        remove_image = QPushButton("Remover")
        self.bind_icon(remove_image, "remove")
        remove_image.clicked.connect(self.remove_image)
        clear_images = QPushButton("Limpar")
        self.bind_icon(clear_images, "clear")
        clear_images.clicked.connect(self.clear_images)
        for button in (add_image, add_web, remove_image, clear_images):
            toolbar.addWidget(button)
        toolbar.addStretch()
        self.image_count_label = QLabel()
        self.image_count_label.setObjectName("MutedLabel")
        toolbar.addWidget(self.image_count_label)
        self.image_view_mode = QComboBox()
        self.image_view_mode.addItem("Lista", "list")
        self.image_view_mode.addItem("Grade", "grid")
        self.image_view_mode.currentIndexChanged.connect(self.update_image_view_mode)
        toolbar.addWidget(self.image_view_mode)
        images_layout.addLayout(toolbar)
        self.update_image_view_mode()
        layout.addWidget(images_group, 3)

        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(4)

        display_group, display_form = self.card("Exibição", QFormLayout)
        self.style_form(display_form)
        self.display_time = QDoubleSpinBox()
        self.display_time.setRange(*DISPLAY_SECONDS_RANGE)
        self.display_time.setValue(8)
        self.display_time.setSuffix(" s")
        self.image_order = QComboBox()
        self.image_order.addItem("Ordenado", "forward")
        self.image_order.addItem("Reverso", "reverse")
        self.image_order.addItem("Aleatório", "random")
        display_form.addRow("Duração de cada imagem:", self.display_time)
        display_form.addRow("Ordem:", self.image_order)
        side.addWidget(display_group)

        # Settings of the selected video or web page.
        self.media_details, details_layout = self.card("Item selecionado")
        self.media_details_name = QLabel()
        self.media_details_name.setWordWrap(True)
        self.media_details_name.setTextFormat(Qt.PlainText)
        details_layout.addWidget(self.media_details_name)
        self.video_play_to_end = QCheckBox("Reproduzir o vídeo até o fim")
        self.video_play_to_end.toggled.connect(self.on_media_details_changed)
        details_layout.addWidget(self.video_play_to_end)
        self.video_hint = self.hint(
            "Ligado: o vídeo fica na tela pela duração dele. Desligado: usa a "
            "duração de cada imagem. Vídeos não têm som e ficam embutidos no "
            ".scr (máximo de 30 MB cada)."
        )
        details_layout.addWidget(self.video_hint)
        refresh_row = QHBoxLayout()
        self.web_refresh_label = QLabel("Recarregar a cada:")
        self.web_refresh = QSpinBox()
        self.web_refresh.setRange(*WEB_REFRESH_MINUTES_RANGE)
        self.web_refresh.setSuffix(" min")
        self.web_refresh.setSpecialValueText("Nunca")
        self.web_refresh.valueChanged.connect(self.on_media_details_changed)
        refresh_row.addWidget(self.web_refresh_label)
        refresh_row.addWidget(self.web_refresh, 1)
        details_layout.addLayout(refresh_row)
        self.web_hint = self.hint(
            "A página é aberta com o Microsoft Edge WebView2 quando a proteção "
            "de tela inicia e precisa de rede no computador onde ela roda. "
            "Endereços da intranet são permitidos."
        )
        details_layout.addWidget(self.web_hint)
        side.addWidget(self.media_details)
        self.media_details.setVisible(False)

        fit_group, fit_layout = self.card("Ajuste na tela")
        fit_form = QFormLayout()
        self.style_form(fit_form)
        self.image_fit = QComboBox()
        self.image_fit.addItem("Preencher tela", "cover")
        self.image_fit.addItem("Conter imagem", "contain")
        self.image_fit.currentIndexChanged.connect(self.refresh_previews)
        fit_form.addRow("Ajuste da imagem:", self.image_fit)
        fit_layout.addLayout(fit_form)
        fit_layout.addWidget(self.hint(
            "Preencher tela: cobre a tela inteira mantendo a proporção; as "
            "bordas da imagem podem ser cortadas. Conter imagem: mostra a "
            "imagem inteira mantendo a proporção; o espaço que sobrar usa a "
            "cor de fundo."
        ))
        side.addWidget(fit_group)

        background_group, background_form = self.card("Fundo", QFormLayout)
        self.style_form(background_form)
        self.background_button = self.create_color_button(self.background_color)
        self.background_button.clicked.connect(self.select_background_color)
        background_form.addRow("Cor de fundo:", self.background_button)
        side.addWidget(background_group)
        side.addStretch()

        side_widget = QWidget()
        side_widget.setLayout(side)
        layout.addWidget(side_widget, 2)
        return self.scroll_page(page)

    # -----------------------------------------------------
    # PAGE: EFFECTS
    # -----------------------------------------------------

    def create_effects_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(14, 4, 14, 10)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)

        transition_group, transition_form = self.card("Transição", QFormLayout)
        self.style_form(transition_form)
        self.transition_time = QDoubleSpinBox()
        self.transition_time.setRange(*TRANSITION_SECONDS_RANGE)
        self.transition_time.setValue(1.5)
        self.transition_time.setSingleStep(0.1)
        self.transition_time.setSuffix(" s")
        self.transition_time.valueChanged.connect(self.on_effect_settings_changed)
        transition_form.addRow("Duração transição:", self.transition_time)
        left.addWidget(transition_group)

        effects_group, effects_layout = self.card("Efeitos de transição")
        effects_layout.addWidget(self.hint(
            "Marque os efeitos usados entre os slides. Eles se alternam na "
            "ordem da lista ou, com \"Escolher aleatoriamente\", são sorteados. "
            "Clique em um efeito para vê-lo na pré-visualização."
        ))
        self.effects_list = QListWidget()
        for value, label in EFFECTS:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.effects_list.addItem(item)
        self.effects_list.setMinimumHeight(300)
        self.effects_list.itemChanged.connect(self.on_effect_settings_changed)
        self.effects_list.itemClicked.connect(self.on_effect_clicked)
        effects_layout.addWidget(self.effects_list, 1)

        effect_buttons = QHBoxLayout()
        all_effects = QPushButton("Todos")
        self.bind_icon(all_effects, "select_all")
        no_effects = QPushButton("Nenhum")
        self.bind_icon(no_effects, "select_none")
        all_effects.clicked.connect(lambda: self.set_effects_checked(True))
        no_effects.clicked.connect(lambda: self.set_effects_checked(False))
        effect_buttons.addWidget(all_effects)
        effect_buttons.addWidget(no_effects)
        effect_buttons.addStretch()
        effects_layout.addLayout(effect_buttons)
        self.random_effects = QCheckBox("Escolher aleatoriamente")
        self.random_effects.setChecked(True)
        self.random_effects.toggled.connect(self.on_effect_settings_changed)
        effects_layout.addWidget(self.random_effects)
        left.addWidget(effects_group, 1)

        left_widget = QWidget()
        left_widget.setLayout(left)
        layout.addWidget(left_widget, 2)

        preview_group, preview_layout = self.card("Pré-visualização")
        self.transition_preview = TransitionPreview()
        self.transition_preview.caption_provider = self.effect_caption
        preview_layout.addWidget(self.transition_preview, 1)
        preview_layout.addWidget(self.hint(
            "Aproximação da animação usando as suas imagens. Use Visualizar "
            "para ver o resultado final em tela cheia."
        ))
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(preview_group)
        right.addStretch()
        right_widget = QWidget()
        right_widget.setLayout(right)
        layout.addWidget(right_widget, 3)
        return self.scroll_page(page)

    def effect_caption(self, effect):
        for value, label in EFFECTS:
            if value == effect:
                return self.translate(label)
        return effect

    def checked_effects(self):
        return [
            self.effects_list.item(index).data(Qt.UserRole)
            for index in range(self.effects_list.count())
            if self.effects_list.item(index).checkState() == Qt.Checked
        ]

    def on_effect_settings_changed(self, *args):
        self.preview_effect_override = None
        self.refresh_transition_preview()

    def on_effect_clicked(self, item):
        self.preview_effect_override = item.data(Qt.UserRole)
        self.refresh_transition_preview()
        self.transition_preview.restart()

    def refresh_transition_preview(self):
        if not hasattr(self, "transition_preview"):
            return
        if self.preview_effect_override:
            effects = [self.preview_effect_override]
        else:
            # The screen saver falls back to fade when nothing is checked.
            effects = self.checked_effects() or ["fade"]
        preview = self.transition_preview
        preview.duration = self.transition_time.value()
        preview.set_effects(effects)

    def set_effects_checked(self, checked):
        for index in range(self.effects_list.count()):
            self.effects_list.item(index).setCheckState(
                Qt.Checked if checked else Qt.Unchecked
            )

    # -----------------------------------------------------
    # PAGE: ELEMENTS
    # -----------------------------------------------------

    def create_elements_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(14, 4, 14, 10)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        layers_group, layers_layout = self.card("Elementos na tela")
        layers_layout.addWidget(self.hint(
            "Textos, imagens e páginas web exibidos sobre o papel de parede. "
            "O último da lista fica por cima. Marque ou desmarque para exibir; "
            "dê duplo clique para renomear."
        ))
        self.layer_list = QListWidget()
        # Height follows the number of elements (see fit_layer_list_height).
        self.layer_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.layer_list.currentRowChanged.connect(self.select_text_layer)
        self.layer_list.itemChanged.connect(self.on_layer_item_changed)
        layers_layout.addWidget(self.layer_list)

        add_buttons = QHBoxLayout()
        add_buttons.setSpacing(6)
        self.add_element_buttons = []
        for kind, label, tooltip in (
            ("text", "Texto", "Adicionar texto"),
            ("image", "Imagem", "Adicionar imagem"),
            ("web", "Web", "Adicionar página web"),
        ):
            button = QPushButton(label)
            button.setToolTip(tooltip)
            self.bind_icon(button, "add")
            button.clicked.connect(lambda _=False, kind=kind: self.add_element(kind))
            add_buttons.addWidget(button)
            self.add_element_buttons.append(button)
        add_buttons.addStretch()
        layers_layout.addLayout(add_buttons)

        layer_buttons = QHBoxLayout()
        layer_buttons.addStretch()
        for name, tooltip, handler in (
            ("duplicate", "Duplicar elemento", self.duplicate_text_layer),
            ("up", "Mover para cima", lambda: self.move_text_layer(-1)),
            ("down", "Mover para baixo", lambda: self.move_text_layer(1)),
            ("remove", "Remover elemento", self.remove_text_layer),
        ):
            button = self.icon_button(name, tooltip)
            button.clicked.connect(handler)
            layer_buttons.addWidget(button)
        layers_layout.addLayout(layer_buttons)
        left.addWidget(layers_group)

        preview_group, preview_layout = self.card("Pré-visualização do layout")
        self.layout_preview = LayoutPreview()
        self.layout_preview.examples = self.variable_samples
        self.layout_preview.setMaximumSize(400, 225)
        self.layout_preview.setCursor(Qt.PointingHandCursor)
        self.layout_preview.setToolTip("Clique para ampliar")
        self.layout_preview.clicked.connect(self.open_layout_preview)
        preview_layout.addWidget(self.layout_preview, 0, Qt.AlignHCenter)
        expand_row = QHBoxLayout()
        expand_row.addWidget(self.hint(
            "Páginas web aparecem como um retângulo; use Visualizar para ver o "
            "conteúdo real."
        ), 1)
        expand_button = self.icon_button("expand", "Ampliar pré-visualização")
        expand_button.clicked.connect(self.open_layout_preview)
        expand_row.addWidget(expand_button)
        preview_layout.addLayout(expand_row)
        left.addWidget(preview_group)
        left.addStretch()

        left_widget = QWidget()
        left_widget.setLayout(left)
        layout.addWidget(left_widget, 2)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        right.addWidget(self.create_text_editor_card())
        right.addWidget(self.create_image_editor_card())
        right.addWidget(self.create_web_editor_card())
        right.addWidget(self.create_placement_card())

        self.variables_group, variables_layout = self.card("Variáveis disponíveis")
        variables_layout.addWidget(self.hint(
            "Dê duplo clique para inserir no texto selecionado. Os exemplos "
            "seguem o formato regional do Windows deste computador, que é o "
            "mesmo usado pelo protetor de tela."
        ))
        self.variables_list = QListWidget()
        self.variables_list.setMinimumHeight(200)
        self.variables_list.itemDoubleClicked.connect(self.insert_variable)
        variables_layout.addWidget(self.variables_list, 1)
        right.addWidget(self.variables_group, 1)
        right.addStretch()
        self.refresh_variables_list()

        right_widget = QWidget()
        right_widget.setLayout(right)
        layout.addWidget(right_widget, 3)
        return self.scroll_page(page)

    def create_text_editor_card(self):
        self.layer_editor, editor_layout = self.card("Texto")
        self.text_edit = QTextEdit()
        self.text_edit.setMinimumHeight(110)
        self.text_edit.setPlaceholderText(TEXT_PLACEHOLDER)
        self.text_edit.textChanged.connect(self.commit_text_layer)
        editor_layout.addWidget(self.text_edit)

        format_bar = QHBoxLayout()
        format_bar.setSpacing(6)
        bold_button = QPushButton("B")
        italic_button = QPushButton("I")
        for button, bold, italic in ((bold_button, True, False), (italic_button, False, True)):
            button.setObjectName("FormatButton")
            font = button.font()
            font.setBold(bold)
            font.setItalic(italic)
            button.setFont(font)
        bold_button.setToolTip("Negrito no trecho selecionado")
        italic_button.setToolTip("Itálico no trecho selecionado")
        self.inline_size = QSpinBox()
        self.inline_size.setRange(TEXT_SIZE_MIN, TEXT_SIZE_MAX)
        self.inline_size.setValue(48)
        self.inline_size.setSuffix(" pt")
        size_button = QPushButton("Aplicar tamanho")
        bold_button.clicked.connect(self.apply_inline_bold)
        italic_button.clicked.connect(self.apply_inline_italic)
        size_button.clicked.connect(self.apply_inline_size)
        for widget in (bold_button, italic_button, self.inline_size, size_button):
            format_bar.addWidget(widget)
        format_bar.addStretch()
        editor_layout.addLayout(format_bar)

        form = QFormLayout()
        self.style_form(form)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.base_size = QSpinBox()
        self.base_size.setRange(TEXT_SIZE_MIN, TEXT_SIZE_MAX)
        self.base_size.setSuffix(" pt")
        self.base_size.valueChanged.connect(self.on_base_size_changed)
        self.color_button = self.create_color_button("#FFFFFF")
        self.color_button.clicked.connect(self.select_color)

        self.shadow_enabled = QCheckBox("Sombra ativa")
        self.shadow_enabled.toggled.connect(self.commit_text_layer)
        self.shadow_color_button = self.create_color_button("#000000")
        self.shadow_color_button.clicked.connect(self.select_shadow_color)
        self.shadow_x = QSpinBox()
        self.shadow_y = QSpinBox()
        for offset in (self.shadow_x, self.shadow_y):
            offset.setRange(-SHADOW_OFFSET_LIMIT, SHADOW_OFFSET_LIMIT)
            offset.valueChanged.connect(self.commit_text_layer)
        self.shadow_opacity = QSpinBox()
        self.shadow_opacity.setRange(0, 255)
        self.shadow_opacity.valueChanged.connect(self.commit_text_layer)
        self.shadow_options = QWidget()
        shadow_form = QFormLayout(self.shadow_options)
        shadow_form.setContentsMargins(0, 0, 0, 0)
        self.style_form(shadow_form)
        shadow_form.addRow("Cor da sombra:", self.shadow_color_button)
        shadow_form.addRow("Deslocamento X/Y:", self.create_shadow_offset_layout())
        shadow_form.addRow("Opacidade:", self.shadow_opacity)
        self.shadow_enabled.toggled.connect(self.shadow_options.setVisible)

        form.addRow("Tamanho base:", self.base_size)
        form.addRow("Cor:", self.color_button)
        form.addRow("Sombra:", self.shadow_enabled)
        form.addRow(self.shadow_options)
        editor_layout.addLayout(form)
        return self.layer_editor

    def create_image_editor_card(self):
        self.image_editor, form = self.card("Imagem", QFormLayout)
        self.style_form(form)
        self.element_image_path = QLineEdit()
        self.element_image_path.setReadOnly(True)
        self.element_image_path.setPlaceholderText("Nenhuma imagem escolhida")
        choose = QPushButton("Escolher...")
        choose.clicked.connect(self.choose_element_image)
        file_row = QHBoxLayout()
        file_row.addWidget(self.element_image_path, 1)
        file_row.addWidget(choose)
        self.element_width = QSpinBox()
        self.element_width.setRange(*ELEMENT_SIZE_RANGE)
        self.element_width.setSingleStep(10)
        self.element_width.setSuffix(" px")
        self.element_width.setSpecialValueText("Original")
        self.element_width.valueChanged.connect(self.commit_text_layer)
        form.addRow("Arquivo:", file_row)
        form.addRow("Largura:", self.element_width)
        form.addRow(self.hint(
            "PNG com transparência é desenhado sem fundo. A altura acompanha a "
            "proporção da imagem; tamanhos em pixels de uma tela 1920x1080."
        ))
        return self.image_editor

    def create_web_editor_card(self):
        self.web_editor, form = self.card("Página web", QFormLayout)
        self.style_form(form)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.element_url = QLineEdit()
        self.element_url.setPlaceholderText("Ex.: http://servidor/status")
        self.element_url.editingFinished.connect(self.commit_element_url)
        self.element_web_width = QSpinBox()
        self.element_web_height = QSpinBox()
        size_row = QHBoxLayout()
        separator = QLabel("x")
        separator.setObjectName("MutedLabel")
        for spin in (self.element_web_width, self.element_web_height):
            spin.setRange(*WEB_ELEMENT_SIZE_RANGE)
            spin.setSingleStep(10)
            spin.setSuffix(" px")
            spin.valueChanged.connect(self.commit_text_layer)
        size_row.addWidget(self.element_web_width, 1)
        size_row.addWidget(separator)
        size_row.addWidget(self.element_web_height, 1)
        self.element_zoom = QSpinBox()
        self.element_zoom.setRange(*WEB_ZOOM_RANGE)
        self.element_zoom.setSingleStep(10)
        self.element_zoom.setSuffix(" %")
        self.element_zoom.valueChanged.connect(self.commit_text_layer)
        self.element_refresh = QSpinBox()
        self.element_refresh.setRange(*WEB_REFRESH_MINUTES_RANGE)
        self.element_refresh.setSuffix(" min")
        self.element_refresh.setSpecialValueText("Nunca")
        self.element_refresh.valueChanged.connect(self.commit_text_layer)
        self.element_transparent = QCheckBox("Fundo transparente")
        self.element_transparent.setToolTip(
            "Remove o fundo da página: só o conteúdo aparece sobre o papel de parede."
        )
        self.element_transparent.toggled.connect(self.commit_text_layer)
        self.element_selector = QLineEdit()
        self.element_selector.setMaxLength(MAX_CSS_SELECTOR)
        self.element_selector.setPlaceholderText("Ex.: #status")
        self.element_selector.editingFinished.connect(self.commit_text_layer)
        self.element_css = QPlainTextEdit()
        self.element_css.setPlaceholderText(CSS_PLACEHOLDER)
        self.element_css.setMaximumHeight(80)
        self.element_css.textChanged.connect(self.commit_text_layer)
        form.addRow("Endereço:", self.element_url)
        form.addRow("Tamanho:", size_row)
        form.addRow("Zoom:", self.element_zoom)
        form.addRow("Recarregar a cada:", self.element_refresh)
        form.addRow("", self.element_transparent)
        form.addRow("Mostrar só esta parte:", self.element_selector)
        form.addRow("CSS adicional:", self.element_css)
        form.addRow(self.hint(
            "A página continua viva e atualiza sozinha (bom para painéis de "
            "status). Com fundo transparente, o fundo da página some e fica só "
            "o conteúdo. Em \"Mostrar só esta parte\" informe um seletor CSS "
            "(ex.: #status ou .painel) para esconder o resto da página; a parte "
            "escolhida vai para o canto superior esquerdo do elemento."
        ))
        return self.web_editor

    def create_placement_card(self):
        self.placement_editor, form = self.card("Posição e movimento", QFormLayout)
        self.style_form(form)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.text_position = QComboBox()
        for label, value in POSITIONS:
            self.text_position.addItem(label, value)
        self.text_position.currentIndexChanged.connect(self.commit_text_layer)

        self.margin_top = QSpinBox()
        self.margin_right = QSpinBox()
        self.margin_bottom = QSpinBox()
        self.margin_left = QSpinBox()
        margins_layout = QHBoxLayout()
        for label, margin in (
            ("Sup", self.margin_top), ("Dir", self.margin_right),
            ("Inf", self.margin_bottom), ("Esq", self.margin_left),
        ):
            margin.setRange(0, MARGIN_MAX)
            margin.valueChanged.connect(self.commit_text_layer)
            margin_label = QLabel(label)
            margin_label.setObjectName("MutedLabel")
            margins_layout.addWidget(margin_label)
            margins_layout.addWidget(margin, 1)

        self.element_motion = QComboBox()
        for label, value in MOTIONS:
            self.element_motion.addItem(label, value)
        self.element_motion.currentIndexChanged.connect(self.commit_text_layer)
        self.element_interval = QSpinBox()
        self.element_interval.setRange(*MOTION_INTERVAL_RANGE)
        self.element_interval.setPrefix("a cada ")
        self.element_interval.setSuffix(" s")
        self.element_interval.setToolTip("Tempo em cada canto")
        self.element_interval.valueChanged.connect(self.commit_text_layer)
        self.element_speed = QSpinBox()
        self.element_speed.setRange(*MOTION_SPEED_RANGE)
        self.element_speed.setSingleStep(10)
        self.element_speed.setSuffix(" px/s")
        self.element_speed.setToolTip("Velocidade do movimento")
        self.element_speed.valueChanged.connect(self.commit_text_layer)
        self.element_opacity = QSpinBox()
        self.element_opacity.setRange(0, 100)
        self.element_opacity.setSuffix(" %")
        self.element_opacity.valueChanged.connect(self.commit_text_layer)

        form.addRow("Posição:", self.text_position)
        form.addRow("Margens (sup/dir/inf/esq):", margins_layout)
        motion_row = QHBoxLayout()
        motion_row.addWidget(self.element_motion, 2)
        motion_row.addWidget(self.element_interval, 1)
        motion_row.addWidget(self.element_speed, 1)
        form.addRow("Movimento:", motion_row)
        form.addRow("Opacidade:", self.element_opacity)
        self.motion_hint = self.hint(
            "Trocar de canto percorre os quatro cantos da tela; flutuar move o "
            "elemento devagar, quicando nas bordas. Ambos evitam marcar a tela."
        )
        form.addRow(self.motion_hint)
        return self.placement_editor

    def update_element_editors(self):
        """Show the cards of the selected element type."""
        element = self.elements[self.current_layer] if self.current_layer >= 0 else None
        kind = element["type"] if element else None
        self.layer_editor.setVisible(kind in (None, "text"))
        self.variables_group.setVisible(kind in (None, "text"))
        self.image_editor.setVisible(kind == "image")
        self.web_editor.setVisible(kind == "web")
        for card in (self.layer_editor, self.image_editor, self.web_editor,
                     self.placement_editor, self.variables_group):
            card.setEnabled(element is not None)
        motion = self.element_motion.currentData()
        self.element_interval.setVisible(motion == "corners")
        self.element_speed.setVisible(motion == "float")
        self.motion_hint.setVisible(motion != "fixed")

    def element_icon(self, kind):
        colors = getattr(self, "theme_colors", None) or {"text": "#888888"}
        return svg_icon(ELEMENT_ICONS.get(kind, "text"), colors["text"], None,
                        colors["text"], 18, self.devicePixelRatioF())

    def fit_layer_list_height(self):
        """Size the text list to its rows (1 to 6 visible rows)."""
        lst = self.layer_list
        row_height = lst.sizeHintForRow(0) if lst.count() else -1
        if row_height <= 0:
            row_height = lst.fontMetrics().height() + 12
        rows = min(max(lst.count(), 1), 6)
        frame = lst.frameWidth() * 2 + 6
        lst.setFixedHeight(rows * (row_height + lst.spacing() * 2) + frame)

    def open_layout_preview(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.translate("Pré-visualização do layout"))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(12, 12, 12, 12)
        preview = LayoutPreview(dialog)
        preview.copy_state(self.layout_preview)
        preview.setCursor(Qt.PointingHandCursor)
        preview.setToolTip(self.translate("Clique para fechar"))
        preview.clicked.connect(dialog.accept)
        layout.addWidget(preview)
        screen = self.screen().availableGeometry() if hasattr(self, "screen") else None
        width = int(screen.width() * 0.7) if screen else 1100
        dialog.resize(width, int(width * 9 / 16) + 24)
        (dialog.exec if hasattr(dialog, "exec") else dialog.exec_)()

    @staticmethod
    def style_form(form):
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

    def create_color_button(self, color):
        button = QPushButton()
        button.setObjectName("ColorButton")
        button.setCursor(Qt.PointingHandCursor)
        button.setMinimumWidth(120)
        button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.update_color_button(button, color)
        return button

    @staticmethod
    def update_color_button(button, color):
        button.setText(color.upper())
        button.setIcon(color_swatch(color))
        button.setIconSize(QSize(16, 16))

    def create_shadow_offset_layout(self):
        layout = QHBoxLayout()
        separator = QLabel("/")
        separator.setObjectName("MutedLabel")
        layout.addWidget(self.shadow_x, 1)
        layout.addWidget(separator)
        layout.addWidget(self.shadow_y, 1)
        return layout

    def refresh_variables_list(self):
        variables_list = getattr(self, "variables_list", None)
        if variables_list is None:
            return
        self.variable_samples = variable_examples()
        if hasattr(self, "layout_preview"):
            self.layout_preview.examples = self.variable_samples
        variables_list.clear()
        for variable, label in AVAILABLE_VARIABLES:
            example = self.variable_samples.get(variable, "")
            item = QListWidgetItem(
                f"{variable}  —  {self.translate(label)}"
                + (f":  {example}" if example else "")
            )
            item.setData(Qt.UserRole, variable)
            variables_list.addItem(item)

    def refresh_previews(self, *args):
        fit = self.image_fit.currentData() if hasattr(self, "image_fit") else "cover"
        background = QColor(self.background_color)
        first = self.images[0] if self.images else None
        if hasattr(self, "transition_preview"):
            self.transition_preview.fit = fit
            self.transition_preview.background = background
            self.transition_preview.set_images(self.images)
        if hasattr(self, "layout_preview"):
            self.layout_preview.fit = fit
            self.layout_preview.background = background
            self.layout_preview.set_image(first)

    # -----------------------------------------------------
    # IMAGES
    # -----------------------------------------------------

    @property
    def images(self):
        """Paths of the still images (used by the editor previews)."""
        return [item["path"] for item in self.media if item["type"] == "image"]

    def refresh_image_list(self):
        self.image_list.clear()
        for item in self.media:
            self.image_list.addItem(self.create_image_item(item))
        self.on_images_changed()

    def on_images_changed(self):
        self.update_image_count()
        self.update_media_details()
        self.refresh_previews()

    def update_image_count(self):
        if hasattr(self, "image_count_label"):
            self.image_count_label.setText(
                self.translate("{count} itens").format(count=len(self.media))
            )

    def sync_images_from_widget(self, *args):
        self.media = [
            self.image_list.item(index).data(Qt.UserRole)
            for index in range(self.image_list.count())
        ]
        self.on_images_changed()

    def update_image_view_mode(self, *args):
        if self.image_view_mode.currentData() == "grid":
            self.image_list.setViewMode(QListView.IconMode)
            self.image_list.setIconSize(QSize(128, 80))
            self.image_list.setGridSize(QSize(165, 120))
            self.image_list.setResizeMode(QListView.Adjust)
            self.image_list.setWordWrap(True)
        else:
            self.image_list.setViewMode(QListView.ListMode)
            self.image_list.setIconSize(QSize(64, 44))
            self.image_list.setGridSize(QSize())
            self.image_list.setWordWrap(False)
        self.image_list.setMovement(QListView.Snap)
        # Changing the view mode resets drag & drop; keep import and reorder.
        self.image_list.setDragDropMode(QAbstractItemView.DragDrop)
        self.image_list.setDefaultDropAction(Qt.MoveAction)

    @staticmethod
    def media_key(item):
        return (item["type"], item.get("path") or item.get("url"))

    def media_icon(self, kind):
        colors = getattr(self, "theme_colors", None) or {"text": "#888888"}
        return svg_icon(kind, colors["text"], None, colors["text"], 40,
                        self.devicePixelRatioF())

    def create_image_item(self, media):
        source = media.get("path") or media.get("url")
        if media["type"] == "web":
            item = QListWidgetItem(source)
            item.setIcon(self.media_icon("web"))
        else:
            item = QListWidgetItem(Path(source).name)
            if media["type"] == "video":
                item.setIcon(self.media_icon("video"))
            else:
                pixmap = QPixmap(source)
                if not pixmap.isNull():
                    item.setIcon(QIcon(pixmap.scaled(
                        128, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )))
        item.setData(Qt.UserRole, dict(media))
        item.setToolTip(source)
        return item

    def add_images(self):
        patterns = " ".join(
            f"*{extension}" for extension in sorted(IMAGE_EXTENSIONS | VIDEO_EXTENSIONS)
        )
        files, _ = QFileDialog.getOpenFileNames(
            self,
            self.translate("Adicionar imagens ou vídeos"),
            "",
            f"{self.translate('Imagens e vídeos')} ({patterns})",
        )
        self.add_media_sources(files)

    def add_web_page(self):
        url, accepted = QInputDialog.getText(
            self,
            self.translate("Página web"),
            self.translate("Endereço da página (http ou https):"),
            text="https://",
        )
        if not accepted or not url.strip() or url.strip() in ("https://", "http://"):
            return
        clean = sanitize_url(url)
        if clean is None:
            self.show_message(
                QMessageBox.Warning,
                self.translate(
                    "Endereço inválido. Use um endereço http ou https, sem "
                    "usuário e senha."
                ),
            )
            return
        self.add_media_sources([clean])

    def add_media_sources(self, sources):
        """Add files or URLs chosen by the user (dialog or drag & drop),
        skipping duplicates and unsupported entries.

        os.path.abspath keeps mapped drives (P:\\...) as typed; resolve()
        would rewrite them to \\\\server\\share paths."""
        added = 0
        too_big = []
        rejected_web = False
        existing = {self.media_key(item) for item in self.media}
        web_count = sum(item["type"] == "web" for item in self.media)
        for source in sources:
            if len(self.media) >= MAX_IMAGES:
                break
            item = media_item_from_source(source)
            if item is None:
                continue
            if item["type"] == "web":
                if web_count >= MAX_WEB_PAGES:
                    rejected_web = True
                    continue
            else:
                item["path"] = os.path.abspath(item["path"])
                try:
                    if not Path(item["path"]).is_file():
                        continue
                    if (item["type"] == "video"
                            and Path(item["path"]).stat().st_size > MAX_VIDEO_BYTES):
                        too_big.append(item["path"])
                        continue
                except OSError:
                    continue
            key = self.media_key(item)
            if key in existing:
                continue
            existing.add(key)
            web_count += item["type"] == "web"
            self.media.append(item)
            self.image_list.addItem(self.create_image_item(item))
            added += 1
        if added:
            self.on_images_changed()
            self.image_list.setCurrentRow(self.image_list.count() - 1)
            self.statusBar().showMessage(
                self.translate("{count} itens adicionados.").format(count=added), 3000
            )
        problems = []
        if too_big:
            problems.append(
                self.translate("Vídeos acima de 30 MB não foram adicionados:")
                + "\n" + "\n".join(too_big[:10])
            )
        if rejected_web:
            problems.append(
                self.translate("Limite de {count} páginas web atingido.").format(
                    count=MAX_WEB_PAGES
                )
            )
        if problems:
            self.show_message(QMessageBox.Warning, "\n\n".join(problems))

    def add_image_paths(self, paths):
        self.add_media_sources(paths)

    def selected_media_row(self):
        rows = [self.image_list.row(item) for item in self.image_list.selectedItems()]
        return rows[0] if len(rows) == 1 else -1

    def update_media_details(self):
        if not hasattr(self, "media_details"):
            return
        row = self.selected_media_row()
        item = self.media[row] if 0 <= row < len(self.media) else None
        kind = item["type"] if item else None
        self.media_details.setVisible(kind in ("video", "web"))
        if kind not in ("video", "web"):
            return
        self._loading_media = True
        source = item.get("path") or item.get("url")
        label = self.translate("Vídeo") if kind == "video" else self.translate("Página web")
        self.media_details_name.setText(
            f"{label}: {Path(source).name if kind == 'video' else source}"
        )
        for widget in (self.video_play_to_end, self.video_hint):
            widget.setVisible(kind == "video")
        for widget in (self.web_refresh_label, self.web_refresh, self.web_hint):
            widget.setVisible(kind == "web")
        if kind == "video":
            self.video_play_to_end.setChecked(bool(item.get("play_to_end")))
        else:
            self.web_refresh.setValue(int(item.get("refresh_minutes", 0)))
        self._loading_media = False

    def on_media_details_changed(self, *args):
        if self._loading_media:
            return
        row = self.selected_media_row()
        if not 0 <= row < len(self.media):
            return
        item = self.media[row]
        if item["type"] == "video":
            item["play_to_end"] = self.video_play_to_end.isChecked()
        elif item["type"] == "web":
            item["refresh_minutes"] = self.web_refresh.value()
        self.image_list.item(row).setData(Qt.UserRole, dict(item))

    def remove_image(self):
        rows = sorted(
            (self.image_list.row(item) for item in self.image_list.selectedItems()),
            reverse=True,
        )
        if not rows and self.image_list.currentRow() >= 0:
            rows = [self.image_list.currentRow()]
        for row in rows:
            self.image_list.takeItem(row)
        self.sync_images_from_widget()

    def clear_images(self):
        self.image_list.clear()
        self.sync_images_from_widget()

    # -----------------------------------------------------
    # ELEMENTS
    # -----------------------------------------------------

    def set_elements(self, elements):
        self.elements = [copy.deepcopy(element) for element in elements]
        self.rebuild_layer_list(0 if self.elements else -1)

    def rebuild_layer_list(self, select):
        self._loading_layer = True
        self.layer_list.clear()
        for element in self.elements:
            item = QListWidgetItem(self.element_icon(element["type"]), element["name"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            item.setCheckState(Qt.Checked if element["enabled"] else Qt.Unchecked)
            self.layer_list.addItem(item)
        self._loading_layer = False
        self.fit_layer_list_height()
        full = len(self.elements) >= MAX_ELEMENTS
        for button in self.add_element_buttons:
            button.setEnabled(not full)
        self.current_layer = -1
        if 0 <= select < len(self.elements):
            self.layer_list.setCurrentRow(select)
            if self.current_layer != select:
                self.select_text_layer(select)
        else:
            self.select_text_layer(-1)
        self.refresh_layout_preview()

    def select_text_layer(self, index):
        self.current_layer = index if 0 <= index < len(self.elements) else -1
        if self.current_layer < 0:
            self._loading_layer = True
            self.text_edit.clear()
            self._loading_layer = False
            self.update_element_editors()
            self.refresh_layout_preview()
            return
        element = self.elements[self.current_layer]
        self._loading_layer = True
        try:
            kind = element["type"]
            if kind == "text":
                self.base_size.setValue(element["size"])
                self.set_formatted_text(element["text"], element["size"])
                self.update_color_button(self.color_button, element["color"])
                shadow = element["shadow"]
                self.shadow_enabled.setChecked(shadow["enabled"])
                self.shadow_options.setVisible(shadow["enabled"])
                self.update_color_button(self.shadow_color_button, shadow["color"])
                self.shadow_x.setValue(shadow["offset_x"])
                self.shadow_y.setValue(shadow["offset_y"])
                self.shadow_opacity.setValue(shadow["opacity"])
            elif kind == "image":
                self.element_image_path.setText(element["path"])
                self.element_image_path.setToolTip(element["path"])
                self.element_width.setValue(element["width"])
            else:
                self.element_url.setText(element["url"])
                self.element_web_width.setValue(element["width"])
                self.element_web_height.setValue(element["height"])
                self.element_zoom.setValue(element["zoom"])
                self.element_refresh.setValue(element["refresh_minutes"])
                self.element_transparent.setChecked(element["transparent"])
                self.element_selector.setText(element["selector"])
                self.element_css.setPlainText(element["css"])
            self.set_combo_data(self.text_position, element["position"])
            margin = element["margin"]
            self.margin_top.setValue(margin["top"])
            self.margin_right.setValue(margin["right"])
            self.margin_bottom.setValue(margin["bottom"])
            self.margin_left.setValue(margin["left"])
            self.set_combo_data(self.element_motion, element["motion"])
            self.element_interval.setValue(element["interval_seconds"])
            self.element_speed.setValue(element["speed"])
            self.element_opacity.setValue(element["opacity"])
        finally:
            self._loading_layer = False
        self.update_element_editors()
        self.refresh_layout_preview()

    def commit_text_layer(self, *args):
        """Copy the editor state into the selected element."""
        if self._loading_layer or self.current_layer < 0:
            return
        element = self.elements[self.current_layer]
        kind = element["type"]
        if kind == "text":
            element["text"] = self.get_formatted_text(element["size"])
            element["shadow"].update({
                "enabled": self.shadow_enabled.isChecked(),
                "offset_x": self.shadow_x.value(),
                "offset_y": self.shadow_y.value(),
                "opacity": self.shadow_opacity.value(),
            })
        elif kind == "image":
            element["width"] = self.element_width.value()
        else:
            element["width"] = self.element_web_width.value()
            element["height"] = self.element_web_height.value()
            element["zoom"] = self.element_zoom.value()
            element["refresh_minutes"] = self.element_refresh.value()
            element["transparent"] = self.element_transparent.isChecked()
            element["css"] = self.element_css.toPlainText()[:MAX_CUSTOM_CSS]
            selector = self.element_selector.text().strip()
            element["selector"] = sanitize_selector(selector)
            if selector and not element["selector"]:
                self.element_selector.setToolTip(self.translate(
                    "Seletor inválido: não use chaves, ponto e vírgula ou \"<\"."
                ))
                self.element_selector.setStyleSheet("border-color: #E5484D;")
            else:
                self.element_selector.setToolTip("")
                self.element_selector.setStyleSheet("")
        element["position"] = self.text_position.currentData()
        element["margin"] = {
            "top": self.margin_top.value(),
            "right": self.margin_right.value(),
            "bottom": self.margin_bottom.value(),
            "left": self.margin_left.value(),
        }
        element["motion"] = self.element_motion.currentData()
        element["interval_seconds"] = self.element_interval.value()
        element["speed"] = self.element_speed.value()
        element["opacity"] = self.element_opacity.value()
        self.update_element_editors()
        self.refresh_layout_preview()

    def commit_element_url(self):
        if self._loading_layer or self.current_layer < 0:
            return
        element = self.elements[self.current_layer]
        if element["type"] != "web":
            return
        text = self.element_url.text().strip()
        clean = sanitize_url(text) if text else ""
        if clean is None:
            self.show_message(
                QMessageBox.Warning,
                self.translate(
                    "Endereço inválido. Use um endereço http ou https, sem "
                    "usuário e senha."
                ),
            )
            self.element_url.setText(element["url"])
            return
        element["url"] = clean
        if clean != text:
            self.element_url.setText(clean)
        self.refresh_layout_preview()

    def choose_element_image(self):
        if self.current_layer < 0 or self.elements[self.current_layer]["type"] != "image":
            return
        patterns = " ".join(f"*{extension}" for extension in sorted(IMAGE_EXTENSIONS))
        filename, _ = QFileDialog.getOpenFileName(
            self,
            self.translate("Escolher imagem"),
            "",
            f"{self.translate('Imagens')} ({patterns})",
        )
        if not filename:
            return
        filename = os.path.abspath(filename)
        try:
            too_big = os.path.getsize(filename) > MAX_ELEMENT_IMAGE_BYTES
        except OSError:
            too_big = False
        if not is_supported_image(filename) or too_big:
            self.show_message(
                QMessageBox.Warning,
                self.translate("Escolha uma imagem suportada de até 20 MB."),
            )
            return
        element = self.elements[self.current_layer]
        element["path"] = filename
        self.element_image_path.setText(filename)
        self.element_image_path.setToolTip(filename)
        self.refresh_layout_preview()

    def on_base_size_changed(self, value):
        if self._loading_layer or self.current_layer < 0:
            return
        layer = self.elements[self.current_layer]
        if layer["type"] != "text":
            return
        # Unformatted text follows the base size; explicit [size] tags stay.
        markup = self.get_formatted_text(layer["size"])
        layer["size"] = value
        self._loading_layer = True
        try:
            self.set_formatted_text(markup, value)
        finally:
            self._loading_layer = False
        self.commit_text_layer()

    def on_layer_item_changed(self, item):
        if self._loading_layer:
            return
        row = self.layer_list.row(item)
        if not 0 <= row < len(self.elements):
            return
        layer = self.elements[row]
        name = item.text().strip()[:80]
        layer["name"] = name or layer["name"]
        layer["enabled"] = item.checkState() == Qt.Checked
        if layer["name"] != item.text():
            self._loading_layer = True
            item.setText(layer["name"])
            self._loading_layer = False
        self.refresh_layout_preview()

    def add_element(self, kind):
        if len(self.elements) >= MAX_ELEMENTS:
            return
        if kind == "web" and sum(e["type"] == "web" for e in self.elements) >= MAX_WEB_ELEMENTS:
            self.show_message(
                QMessageBox.Information,
                self.translate("No máximo {count} elementos web são suportados.").format(
                    count=MAX_WEB_ELEMENTS),
            )
            return
        used = {element["position"] for element in self.elements}
        position = next(
            (value for _, value in POSITIONS if value not in used), "center"
        )
        number = sum(element["type"] == kind for element in self.elements) + 1
        element = default_element(
            kind,
            self.translate(ELEMENT_NAMES[kind]).format(number=number),
            position,
        )
        self.elements.append(element)
        self.rebuild_layer_list(len(self.elements) - 1)
        if kind == "text":
            self.text_edit.setFocus()
        elif kind == "image":
            self.choose_element_image()
        else:
            self.element_url.setFocus()

    def duplicate_text_layer(self):
        if self.current_layer < 0 or len(self.elements) >= MAX_ELEMENTS:
            return
        layer = copy.deepcopy(self.elements[self.current_layer])
        if layer["type"] == "web" and sum(
                e["type"] == "web" for e in self.elements) >= MAX_WEB_ELEMENTS:
            return
        layer["name"] = f"{layer['name']} ({self.translate('cópia')})"[:80]
        self.elements.insert(self.current_layer + 1, layer)
        self.rebuild_layer_list(self.current_layer + 1)

    def move_text_layer(self, step):
        index = self.current_layer
        target = index + step
        if index < 0 or not 0 <= target < len(self.elements):
            return
        layers = self.elements
        layers[index], layers[target] = layers[target], layers[index]
        self.rebuild_layer_list(target)

    def remove_text_layer(self):
        if self.current_layer < 0:
            return
        index = self.current_layer
        del self.elements[index]
        self.rebuild_layer_list(min(index, len(self.elements) - 1))

    def refresh_layout_preview(self):
        if hasattr(self, "layout_preview"):
            self.layout_preview.set_layers(self.elements, self.current_layer)

    # -----------------------------------------------------
    # TEXT EDITOR
    # -----------------------------------------------------

    def insert_variable(self, item):
        if self.current_layer < 0 or self.elements[self.current_layer]["type"] != "text":
            return
        cursor = self.text_edit.textCursor()
        cursor.insertText(item.data(Qt.UserRole))
        self.text_edit.setTextCursor(cursor)
        self.text_edit.setFocus()

    def _merge_selection_format(self, apply):
        cursor = self.text_edit.textCursor()
        if not cursor.hasSelection():
            return
        text_format = QTextCharFormat()
        apply(text_format, cursor.charFormat())
        cursor.mergeCharFormat(text_format)
        self.text_edit.setTextCursor(cursor)
        self.commit_text_layer()

    def apply_inline_bold(self):
        self._merge_selection_format(lambda new, current: new.setFontWeight(
            400 if current.fontWeight() >= 600 else 700))

    def apply_inline_italic(self):
        self._merge_selection_format(lambda new, current: new.setFontItalic(
            not current.fontItalic()))

    def apply_inline_size(self):
        self._merge_selection_format(lambda new, current: new.setFontPointSize(
            self.inline_size.value() * EDITOR_SCALE))

    def get_formatted_text(self, base_size):
        parts = []
        document = self.text_edit.document()
        for block_index in range(document.blockCount()):
            block = document.findBlockByNumber(block_index)
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                text = fragment.text()
                if text:
                    char_format = fragment.charFormat()
                    if char_format.fontWeight() >= 600:
                        text = f"[b]{text}[/b]"
                    if char_format.fontItalic():
                        text = f"[i]{text}[/i]"
                    point_size = round(char_format.fontPointSize() / EDITOR_SCALE)
                    if point_size and point_size != base_size:
                        text = f"[size={point_size}]{text}[/size]"
                    parts.append(text)
                iterator += 1
            if block_index < document.blockCount() - 1:
                parts.append("\n")
        return sanitize_markup("".join(parts))

    def set_formatted_text(self, markup, base_size):
        self.text_edit.clear()
        # Newly typed text without explicit size uses the layer base size.
        default_font = QFont(self.text_edit.font())
        default_font.setPointSizeF(base_size * EDITOR_SCALE)
        self.text_edit.document().setDefaultFont(default_font)
        cursor = self.text_edit.textCursor()
        bold = italic = False
        size = base_size
        for token in re.split(r"(\[/?b\]|\[/?i\]|\[size=\d+\]|\[/size\])", str(markup)):
            if not token:
                continue
            if token in ("[b]", "[/b]"):
                bold = token == "[b]"
            elif token in ("[i]", "[/i]"):
                italic = token == "[i]"
            elif token.startswith("[size="):
                size = clamp_text_size(token[6:-1])
            elif token == "[/size]":
                size = base_size
            else:
                text_format = QTextCharFormat()
                text_format.setFontWeight(700 if bold else 400)
                text_format.setFontItalic(italic)
                text_format.setFontPointSize(size * EDITOR_SCALE)
                cursor.insertText(token, text_format)
        self.text_edit.setTextCursor(cursor)

    # -----------------------------------------------------
    # COLORS
    # -----------------------------------------------------

    def select_color(self):
        if self.current_layer < 0:
            return
        layer = self.elements[self.current_layer]
        if layer["type"] != "text":
            return
        color = QColorDialog.getColor(QColor(layer["color"]), self)
        if color.isValid():
            layer["color"] = color.name().upper()
            self.update_color_button(self.color_button, layer["color"])
            self.refresh_layout_preview()

    def select_shadow_color(self):
        if self.current_layer < 0:
            return
        if self.elements[self.current_layer]["type"] != "text":
            return
        shadow = self.elements[self.current_layer]["shadow"]
        color = QColorDialog.getColor(QColor(shadow["color"]), self)
        if color.isValid():
            shadow["color"] = color.name().upper()
            self.update_color_button(self.shadow_color_button, shadow["color"])
            self.refresh_layout_preview()

    def select_background_color(self):
        color = QColorDialog.getColor(QColor(self.background_color), self)
        if color.isValid():
            self.background_color = color.name().upper()
            self.update_color_button(self.background_button, self.background_color)
            self.refresh_previews()

    # -----------------------------------------------------
    # CONFIG
    # -----------------------------------------------------

    def get_config(self):
        return {
            "media": copy.deepcopy(self.media),
            # Still images only: lets older OpenSCR versions open the project.
            "images": list(self.images),
            "display_seconds": self.display_time.value(),
            "transition_seconds": self.transition_time.value(),
            "transition": "random" if self.random_effects.isChecked() else "sequence",
            "transition_effects": self.checked_effects(),
            "transition_random": self.random_effects.isChecked(),
            "image_fit": self.image_fit.currentData(),
            "image_order": self.image_order.currentData(),
            "background_color": self.background_color,
            "elements": copy.deepcopy(self.elements),
            # Text elements only: lets OpenSCR 2.1 open the project.
            "texts": [
                copy.deepcopy(element) for element in self.elements
                if element["type"] == "text"
            ],
            "general": self.get_general(),
        }

    def write_config(
        self,
        path,
    ):
        config = self.get_config()

        with open(
            path,
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                config,
                file,
                ensure_ascii=False,
                indent=4,
            )

    def project_state(self):
        """Return a stable representation used to detect unsaved changes."""
        return json.dumps(self.get_config(), ensure_ascii=False, sort_keys=True)

    def update_window_title(self):
        if self.current_project_path:
            title = f"{Path(self.current_project_path).name} - OpenSCR"
        else:
            title = "OpenSCR"
        self.setWindowTitle(title)

    def get_recent_projects(self):
        settings = QSettings("bjmvictor", "OpenSCR")
        paths = settings.value(
            "recent_projects",
            [],
        )
        if isinstance(paths, str):
            paths = [paths]
        if not isinstance(paths, list):
            paths = []
        valid_paths = [path for path in paths if Path(path).exists()][:10]
        if valid_paths != paths:
            settings.setValue("recent_projects", valid_paths)
        return valid_paths

    def add_recent_project(self, path):
        path = str(Path(path).resolve())
        paths = [item for item in self.get_recent_projects() if item != path]
        paths.insert(0, path)
        QSettings("bjmvictor", "OpenSCR").setValue(
            "recent_projects",
            paths[:10],
        )
        self.update_recent_projects_menu()

    def clear_recent_projects(self):
        QSettings("bjmvictor", "OpenSCR").setValue("recent_projects", [])
        self.update_recent_projects_menu()

    def update_recent_projects_menu(self):
        if self.recent_menu is None:
            return
        self.recent_menu.clear()
        paths = self.get_recent_projects()
        if not paths:
            action = QAction(self.translate("Nenhum projeto recente"), self)
            action.setEnabled(False)
            self.recent_menu.addAction(action)
            return
        for path in paths:
            action = QAction(Path(path).name, self)
            action.setToolTip(path)
            action.triggered.connect(
                lambda checked=False, value=path: self.import_project(value)
            )
            self.recent_menu.addAction(action)
        self.recent_menu.addSeparator()
        clear_action = QAction(self.translate("Limpar recentes"), self)
        clear_action.triggered.connect(self.clear_recent_projects)
        self.recent_menu.addAction(clear_action)

    def export_project(self):
        self.save_project_as()

    def save_project(self):
        if self.current_project_path:
            try:
                self.write_config(self.current_project_path)
                self.add_recent_project(self.current_project_path)
                self.saved_project_state = self.project_state()
                return True
            except OSError as exc:
                self.show_message(QMessageBox.Critical, f"{self.translate('Não foi possível salvar o projeto.')}\n\n{exc}")
                return False
        return self.save_project_as()

    def save_project_as(self):
        filename, _ = QFileDialog.getSaveFileName(
            self,
            self.translate("Salvar projeto"),
            "screensaver.json",
            self.translate("Projeto OpenSCR (*.json)"),
        )
        if not filename:
            return False
        if Path(filename).suffix.lower() != ".json":
            filename += ".json"
        try:
            self.write_config(filename)
        except OSError as exc:
            self.show_message(QMessageBox.Critical, f"{self.translate('Não foi possível salvar o projeto.')}\n\n{exc}")
            return False
        self.current_project_path = str(Path(filename).resolve())
        self.add_recent_project(self.current_project_path)
        self.update_window_title()
        self.saved_project_state = self.project_state()
        return True

    def import_project(self, filename=None):
        if filename is None:
            filename, _ = QFileDialog.getOpenFileName(
                self,
                self.translate("Abrir projeto"),
                "",
                self.translate("Projeto OpenSCR (*.json)"),
            )
        if not filename:
            return False

        try:
            with open(filename, "r", encoding="utf-8") as file:
                config = json.load(file)
            if not isinstance(config, dict):
                raise ValueError("Invalid project structure.")
            base_dir = Path(os.path.abspath(filename)).parent
            entries = project_media_entries(config)
            # Files on the same server as the project file are expected;
            # any other network host needs the user's consent.
            trusted_hosts = {unc_host(base_dir)} - {None}
            media, skipped, foreign = self.load_project_images(
                entries, base_dir, trusted_hosts
            )
            if foreign and self.confirm_network_images(foreign):
                trusted_hosts |= {unc_host(entry) for entry in foreign}
                media, skipped, foreign = self.load_project_images(
                    entries, base_dir, trusted_hosts
                )
            skipped += foreign
            self.media = media
            self.image_list.clear()
            self.refresh_image_list()
            self.apply_config(config)
            self.current_project_path = str(Path(filename).resolve())
            self.add_recent_project(self.current_project_path)
            self.update_window_title()
            self.saved_project_state = self.project_state()
        except (OSError, json.JSONDecodeError, TypeError, ValueError, AttributeError) as exc:
            self.show_message(
                QMessageBox.Critical,
                f"{self.translate('Não foi possível importar o projeto.')}\n\n{exc}",
            )
            return False

        if skipped:
            self.show_message(
                QMessageBox.Warning,
                self.translate(
                    "Alguns itens do projeto foram ignorados por não existirem, "
                    "não serem suportados ou estarem em caminhos de rede:"
                )
                + "\n\n" + "\n".join(skipped[:20])
                + ("\n..." if len(skipped) > 20 else ""),
            )
        return True

    def confirm_network_images(self, entries):
        hosts = sorted({unc_host(entry) for entry in entries})
        box = QMessageBox(
            QMessageBox.Warning,
            "OpenSCR",
            self.translate("Este projeto usa imagens em servidores de rede:")
            + "\n\n" + "\n".join(f"\\\\{host}" for host in hosts) + "\n\n"
            + self.translate(
                "Ao acessar a rede, o Windows pode enviar suas credenciais a "
                "esses servidores. Carregue somente se o projeto for de "
                "origem confiável. Carregar essas imagens?"
            ),
            QMessageBox.Yes | QMessageBox.No,
            self,
        )
        box.setTextFormat(Qt.PlainText)
        box.setDefaultButton(QMessageBox.No)
        return (box.exec if hasattr(box, "exec") else box.exec_)() == QMessageBox.Yes

    @staticmethod
    def load_project_images(entries, base_dir, trusted_hosts):
        """Validate the media list read from an untrusted project file.

        Returns (media, skipped, foreign); skipped and foreign hold the
        original paths/URLs. UNC paths whose host is not in trusted_hosts are
        returned in foreign *without being touched*: merely checking that
        they exist makes Windows authenticate to the host, which could leak
        the user's NTLM hash to an attacker. Mapped drives (P:\\...) are
        local paths for this purpose. Web pages are not contacted here.
        """
        media, skipped, foreign = [], [], []
        seen = set()
        web_count = 0
        for entry in entries:
            item = sanitize_media_item(entry)
            original = entry if isinstance(entry, str) else (
                entry.get("path") or entry.get("url") if isinstance(entry, dict) else None
            )
            if item is None:
                if isinstance(original, str) and original.strip():
                    skipped.append(original)
                continue
            if len(media) >= MAX_IMAGES:
                skipped.append(original)
                continue
            if item["type"] == "web":
                if web_count >= MAX_WEB_PAGES:
                    skipped.append(original)
                    continue
                web_count += 1
            else:
                path = Path(item["path"])
                if not path.is_absolute():
                    path = base_dir / path
                path = os.path.abspath(path)
                host = unc_host(path)
                if host is not None and host not in trusted_hosts:
                    foreign.append(original)
                    continue
                check = is_supported_video if item["type"] == "video" else is_supported_image
                try:
                    valid = check(path) and Path(path).is_file() and (
                        item["type"] != "video"
                        or Path(path).stat().st_size <= MAX_VIDEO_BYTES
                    )
                except OSError:
                    valid = False
                if not valid:
                    skipped.append(original)
                    continue
                item["path"] = path
            key = (item["type"], item.get("path") or item.get("url"))
            if key not in seen:
                seen.add(key)
                media.append(item)
        return media, skipped, foreign

    def show_message(self, icon, text, title="OpenSCR"):
        """Message box that never interprets text as HTML.

        File paths and exception messages may come from project files; with
        Qt's default AutoText they could inject rich text (e.g. <img> tags
        pointing to remote shares)."""
        box = QMessageBox(icon, title, text, QMessageBox.Ok, self)
        box.setTextFormat(Qt.PlainText)
        (box.exec if hasattr(box, "exec") else box.exec_)()

    def closeEvent(self, event):
        if self.saved_project_state == self.project_state():
            event.accept()
            self.cleanup_preview()
            return
        box = QMessageBox(QMessageBox.Question, "OpenSCR",
            self.translate("O projeto foi alterado. Deseja salvar antes de fechar?"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, self)
        box.setDefaultButton(QMessageBox.Save)
        for button, key in ((QMessageBox.Save, "Save"), (QMessageBox.Discard, "Discard"), (QMessageBox.Cancel, "Cancel")):
            box.button(button).setText(self.translate(key))
        answer = (box.exec if hasattr(box, "exec") else box.exec_)()
        if answer == QMessageBox.Save:
            event.accept() if self.save_project() else event.ignore()
        elif answer == QMessageBox.Discard:
            event.accept()
        else:
            event.ignore()
        if event.isAccepted():
            self.cleanup_preview()

    def stop_preview_process(self):
        """Terminate the running preview, if any, and release its file.

        Signals are disconnected first so that killing an old preview does
        not run on_preview_finished/on_preview_process_error, which would
        clear the busy state or show an error in the middle of a new build.
        Returns False if the process could not be stopped (the .scr file is
        then still locked by Windows and cannot be overwritten).
        """
        process = self.preview_process
        if process is None:
            return True
        for signal in (
            process.errorOccurred,
            process.started,
            process.readyReadStandardOutput,
            process.finished,
        ):
            try:
                signal.disconnect()
            except (RuntimeError, TypeError):
                pass
        stopped = True
        if process.state() != QProcess.NotRunning:
            process.kill()
            stopped = process.waitForFinished(3000)
        self.preview_process = None
        self.preview_started = False
        if stopped:
            process.deleteLater()
        return stopped

    def cleanup_preview(self):
        self.stop_preview_process()
        if self.preview_dir:
            shutil.rmtree(self.preview_dir, ignore_errors=True)
            self.preview_dir = None

    def apply_config(self, config):
        """Apply a project, coercing every value to its expected type/range."""
        self.display_time.setValue(clamp_number(
            config.get("display_seconds", 8), *DISPLAY_SECONDS_RANGE, 8.0, float))
        self.transition_time.setValue(clamp_number(
            config.get("transition_seconds", 1.5), *TRANSITION_SECONDS_RANGE, 1.5, float))
        self.set_combo_data(self.image_fit, config.get("image_fit", "cover"))
        self.set_combo_data(self.image_order, config.get("image_order", "forward"))
        self.background_color = sanitize_color(config.get("background_color"), "#000000")
        self.update_color_button(self.background_button, self.background_color)

        configured_effects, random_order = resolve_transitions(config)
        for index in range(self.effects_list.count()):
            item = self.effects_list.item(index)
            item.setCheckState(
                Qt.Checked if item.data(Qt.UserRole) in configured_effects
                else Qt.Unchecked
            )
        self.random_effects.setChecked(random_order)

        self.set_elements(normalize_elements(config))
        self.set_general(sanitize_general(config))
        self.refresh_previews()
        self.refresh_transition_preview()

    @staticmethod
    def set_combo_data(combo, value):
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    # -----------------------------------------------------
    # PREVIEW
    # -----------------------------------------------------

    def preview(self):
        if not self.media:
            QMessageBox.warning(
                self,
                "OpenSCR",
                self.translate("Adicione pelo menos uma imagem, vídeo ou página web."),
            )
            return


        # A private, unpredictable directory (created with owner-only
        # permissions by mkdtemp) instead of a fixed %TEMP%\\OpenSCR path,
        # so another process cannot pre-create or swap the executable that
        # is about to be launched.
        if self.preview_dir is None or not Path(self.preview_dir).is_dir():
            self.preview_dir = tempfile.mkdtemp(prefix="OpenSCR-preview-")

        preview_path = Path(self.preview_dir) / "OpenSCRPreview.scr"

        self.set_busy(True)
        QApplication.processEvents()

        # The previous preview must be closed BEFORE rebuilding: while it
        # runs, Windows keeps OpenSCRPreview.scr locked and copying the new
        # runtime over it fails ("arquivo em uso").
        if not self.stop_preview_process():
            self.show_message(
                QMessageBox.Critical,
                self.translate(
                    "Não foi possível encerrar o preview anterior. "
                    "Feche-o e tente novamente."
                ),
            )
            self.set_busy(False)
            return


        try:
            build_screensaver(
                self.get_config(),
                preview_path,
            )

        except Exception as exc:
            self.show_message(
                QMessageBox.Critical,
                self.translate("Não foi possível gerar o preview.") + f"\n\n{exc}",
            )
            self.set_busy(False)
            return


        self.preview_output = ""
        self.preview_started = False


        self.preview_process = QProcess(
            self
        )


        self.preview_process.setProgram(
            str(
                preview_path
            )
        )


        self.preview_process.setArguments(
            [
                "/s"
            ]
        )


        self.preview_process.errorOccurred.connect(
            self.on_preview_process_error
        )
        self.preview_process.started.connect(
            lambda: setattr(self, "preview_started", True)
        )

        self.preview_process.readyReadStandardOutput.connect(
            self.on_preview_output
        )


        self.preview_process.finished.connect(
            self.on_preview_finished
        )


        self.statusBar().showMessage(
            self.translate("Abrindo preview...")
        )

        self.preview_process.start()

    def on_preview_output(self):
        if not self.preview_process:
            return

        data = (
            self.preview_process
            .readAllStandardOutput()
            .data()
            .decode(
                "utf-8",
                errors="replace",
            )
        )

        self.preview_output += data

        if data:
            print(
                "[OpenSCR Preview]"
            )
            print(data)


    def on_preview_process_error(
        self,
        error,
    ):
        if not self.preview_process:
            return

        if error == QProcess.Crashed and self.preview_started:
            # Screen savers close themselves in response to user input. Some
            # Windows/Qt 5 combinations report that normal native exit as
            # QProcess.Crashed even though preview completed successfully.
            self.statusBar().showMessage(self.translate("Preview encerrado."), 3000)
            self.set_busy(False)
            return

        message = (
            self.preview_process
            .errorString()
        )

        self.show_message(
            QMessageBox.Critical,
            self.translate("Não foi possível iniciar o preview.") + f"\n\n{message}",
            self.translate("OpenSCR - Erro no preview"),
        )

        self.statusBar().showMessage(
            self.translate("Falha ao abrir preview."),
            5000,
        )
        self.set_busy(False)


    def on_preview_finished(
        self,
        exit_code,
        exit_status,
    ):
        # A preview that reached the running state and was closed by keyboard,
        # click, or mouse movement is a successful preview session.
        if exit_code == 0 or self.preview_started:
            self.statusBar().showMessage(
                self.translate("Preview encerrado."),
                3000,
            )
            self.set_busy(False)
            self.preview_started = False
            return

        message = (
            self.translate("O preview foi encerrado com código {code}.").format(
                code=exit_code
            )
        )

        if self.preview_output.strip():
            message += (
                f"\n\n{self.translate('Saída do runtime:')}\n\n"
                + self.preview_output[-4000:]
            )

        self.show_message(
            QMessageBox.Critical,
            message,
            self.translate("OpenSCR - Falha no preview"),
        )

        self.statusBar().showMessage(
            self.translate("Erro no preview."),
            5000,
        )
        self.set_busy(False)

    # -----------------------------------------------------
    # BUILD
    # -----------------------------------------------------

    def build_scr(self):
        if not self.media:
            QMessageBox.warning(
                self,
                "OpenSCR",
                self.translate("Adicione pelo menos uma imagem, vídeo ou página web."),
            )

            return

        filename, _ = QFileDialog.getSaveFileName(
            self,
            self.translate("Gerar protetor de tela"),
            self.suggested_scr_name(),
            self.translate("Protetor de tela (*.scr)"),
        )

        if not filename:
            return

        self.set_busy(True)
        QApplication.processEvents()

        self.build_button.setText(
            self.translate("Gerando...")
        )

        self.statusBar().showMessage(
            self.translate("Gerando protetor de tela...")
        )

        self.build_thread = ScrBuildThread(
            self.get_config(),
            filename,
            self,
        )

        self.build_thread.succeeded.connect(
            self.on_build_success
        )

        self.build_thread.failed.connect(
            self.on_build_error
        )

        self.build_thread.finished.connect(
            self.on_build_finished
        )

        self.build_thread.start()

    def on_build_success(
        self,
        scr_path,
    ):
        self.show_message(
            QMessageBox.Information,
            self.translate("Protetor de tela criado com sucesso.")
            + f"\n\n{scr_path}\n\n"
            + self.translate("O arquivo .SCR foi gerado e salvo."),
        )


        self.statusBar().showMessage(
            (
                self.translate("Protetor de tela criado com sucesso.")
            ),
            5000,
        )


    def on_build_error(
        self,
        message,
    ):
        self.show_message(QMessageBox.Critical, message)


    def on_build_finished(self):
        self.set_busy(False)

        self.build_button.setText(
            self.translate("Gerar .SCR")
        )

        self.statusBar().showMessage(
            self.translate("Pronto"),
            3000,
        )

        if self.build_thread:
            self.build_thread.deleteLater()

        self.build_thread = None

    def set_busy(self, busy):
        self.setEnabled(not busy)
        self.preview_button.setEnabled(not busy)
        self.build_button.setEnabled(not busy)
        self.loading_label.setVisible(busy)
        if busy:
            self.loading_index = 0
            self.update_loading_indicator()
            self.loading_timer.start(120)
        else:
            self.loading_timer.stop()
            self.loading_label.clear()

    def update_loading_indicator(self):
        frames = ["|", "/", "-", "\\"]
        frame = frames[self.loading_index % len(frames)]
        self.loading_label.setText(f"{frame} {self.translate('Carregando...')}")
        self.loading_index += 1

def main():
    configure_windows_app_id()

    QApplication.setAttribute(Qt.AA_DontUseNativeDialogs, True)

    app = QApplication(
        sys.argv
    )

    app.setApplicationName(
        "OpenSCR"
    )

    app.setApplicationDisplayName(
        "OpenSCR"
    )

    app.setOrganizationName(
        "bjmvictor"
    )

    # Fusion renders the custom palette/style sheet consistently on every
    # platform and Windows version.
    fusion = QStyleFactory.create("Fusion")
    if fusion is not None:
        app.setStyle(fusion)
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 9))

    icon_path = resource_path(
        "assets/OpenSCR.ico"
    )

    splash_path = resource_path(
        "assets/splash.png"
    )

    if icon_path.exists():
        app.setWindowIcon(
            QIcon(str(icon_path))
        )

    splash = None
    if splash_path.exists() and not getattr(sys, "frozen", False):
        splash_pixmap = QPixmap(str(splash_path)).scaled(
            600,
            600,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        splash = QSplashScreen(splash_pixmap)
        language = QSettings("bjmvictor", "OpenSCR").value("language", "pt_BR")
        splash_text = load_translations(language).get(
            "Carregando OpenSCR...", "Carregando OpenSCR..."
        )
        splash.showMessage(
            splash_text,
            Qt.AlignBottom | Qt.AlignHCenter,
            Qt.white,
        )
        splash.show()
        app.processEvents()

    window = OpenSCRCreator()

    window.show()

    if splash:
        splash.finish(window)

    if getattr(sys, "frozen", False):
        def close_native_splash():
            try:
                splash_module = importlib.import_module("pyi_splash")
                splash_module.close()
            except (ImportError, AttributeError):
                pass

        app.processEvents()
        QTimer.singleShot(150, close_native_splash)

    sys.exit(
        (app.exec if hasattr(app, "exec") else app.exec_)()
    )


if __name__ == "__main__":
    main()
