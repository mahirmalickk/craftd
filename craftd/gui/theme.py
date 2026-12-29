"""Craftd's look: light and dark palettes, a type scale, and live theme switching.

Every color in the UI comes from PALETTES, so a theme change re-skins everything.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QProxyStyle, QPushButton, QStyle

from ..settings import Settings

PALETTES: dict[str, dict[str, str]] = {
    "dark": {  # Netherite: sampled from the block of netherite (#1b1617 → #4f4c4f), warm charcoal
        "bg": "#252020", "sidebar": "#1b1617", "surface": "#211c1d", "raised": "#3a3639",
        "raised_hover": "#474547", "border": "#433e40", "grid": "#2f2a2b", "header": "#2d2829", "input": "#1b1617",
        "text": "#eee8e8", "muted": "#ada4a6", "faint": "#857b7d", "accent": "#5cb85c", "accent_hover": "#6dc66d",
        "on_accent": "#0d1a0d", "selected": "#2c3a2b", "hover": "#2d2829", "banner": "#29362a",
        "available": "#6fd36f", "unavailable": "#e6b450", "local": "#ada4a6", "installed": "#7aaee6",
        "wrong_loader": "#e39595", "waitlisted": "#a8a9c2", "warning_bg": "#3e3222", "scroll_track": "#2d2829",
        "scroll": "#787375", "scroll_hover": "#938f91", "danger": "#e5484d", "switch_on": "#5cb85c",
    },
    "light": {  # Iron: the block of iron (#dcdcdc), neutral gray; greens darkened to stay readable on it
        "bg": "#dcdcdc", "sidebar": "#cdcdcd", "surface": "#e8e8e8", "raised": "#efefef",
        "raised_hover": "#f7f7f7", "border": "#a8a8a8", "grid": "#d4d4d4", "header": "#d6d6d6", "input": "#f3f3f3",
        "text": "#1a1a1a", "muted": "#474747", "faint": "#6b6b6b", "accent": "#1d612b", "accent_hover": "#195225",
        "on_accent": "#ffffff", "selected": "#c4dcc8", "hover": "#d0d0d0", "banner": "#cfe3d2",
        "available": "#17632c", "unavailable": "#7c4b00", "local": "#555555", "installed": "#235791",
        "wrong_loader": "#933737", "waitlisted": "#4a576b", "warning_bg": "#eadcbf", "scroll_track": "#cecece",
        "scroll": "#6f6f6f", "scroll_hover": "#595959", "danger": "#c62828", "switch_on": "#5cb85c",
    },
}

# First installed family wins. Segoe UI Variable is Windows 11's UI font.
UI_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Inter", "SF Pro Text", "Helvetica Neue",
            "Noto Sans", "DejaVu Sans"]
MONO_FONTS = ["Cascadia Mono", "Cascadia Code", "Consolas", "SF Mono", "Menlo", "JetBrains Mono",
              "DejaVu Sans Mono"]

# Type scale in px at 100% text size
TYPE = {"base": 13, "small": 12, "caption": 11, "title": 24, "brand": 20, "button": 13, "mono": 12}

_current = PALETTES["dark"]
_mono_family = "monospace"
_scale = 1.0
_pixel = False

# Craftd's font is Monocraft (OFL), a Minecraft-style pixel font. It's drawn on a 9-pixel grid
# (1080 units = 9 font pixels of 120, capitals 7 tall), so it's only crisp at multiples of 9px.
FONTS_DIR = Path(__file__).resolve().parent.parent / "fonts"
MONOCRAFT_FILE = FONTS_DIR / "monocraft" / "Monocraft-no-ligatures.ttc"  # every weight, no ligatures
EXTRAS_FILE = FONTS_DIR / "craftd-pixel-extras.ttf"  # the few symbols Monocraft lacks (⚠ ✓ ⚙), same grid
PIXEL_TYPE = {"base": 18, "small": 18, "caption": 18, "button": 18, "mono": 18, "title": 36, "brand": 36}
PIXEL_TYPE_LARGE = {"base": 27, "small": 27, "caption": 18, "button": 27, "mono": 27, "title": 45, "brand": 45}


def load_app_font() -> str | None:
    """Register Monocraft (and the symbols font that fills its gaps). Returns its family, or None."""
    extras = None
    if EXTRAS_FILE.is_file():
        fid = QFontDatabase.addApplicationFont(str(EXTRAS_FILE))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        extras = fams[0] if fams else None
    if not MONOCRAFT_FILE.is_file():
        return None
    fid = QFontDatabase.addApplicationFont(str(MONOCRAFT_FILE))
    fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    if not fams:
        return None
    if extras:  # characters missing from Monocraft come from the extras font first
        QFont.insertSubstitution(fams[0], extras)
    return fams[0]


def size_for(key: str, scale: float, pixel: bool) -> int:
    if pixel:
        return (PIXEL_TYPE_LARGE if scale >= 1.15 else PIXEL_TYPE)[key]
    return round(TYPE[key] * scale)


def weight(kind: str = "demibold") -> QFont.Weight:
    """Craftd's pixel font is always Regular: no bold anywhere (it looked heavy in the UI)."""
    if _pixel:
        return QFont.Weight.Normal
    return QFont.Weight.Bold if kind == "bold" else QFont.Weight.DemiBold


LOGO_FILE = Path(__file__).resolve().parent.parent / "assets" / "craftd-logo-16.png"
UI_ART = Path(__file__).resolve().parent.parent / "assets" / "ui"


def logo_pixmap(size: int):
    """Craftd's 16x16 pixel logo at `size` (rounded to a whole multiple of 16 so every pixel stays square)."""
    from PySide6.QtGui import QPixmap
    pm = QPixmap(str(LOGO_FILE))
    if pm.isNull():
        return pm
    side = max(16, int(size / 16 + 0.5) * 16)  # ordinary rounding (Python's round() sends 2.5 to 2)
    return pm.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)


def logo_size_for_brand() -> int:
    """The sidebar logo matches the brand text: 32px normally, 48px with Large text."""
    return 48 if px("brand") > 40 else 32


def strong(text: str) -> str:
    """Emphasis for rich-text labels: bold with system fonts, plain with Craftd's pixel font."""
    return text if _pixel else f"<b>{text}</b>"


def crisp(font: QFont) -> QFont:
    if _pixel:
        font.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return font


def is_pixel() -> bool:
    """True while Craftd's pixel font (Monocraft) is in use."""
    return _pixel


def color(role: str) -> str:
    """A color from the active palette, e.g. color('muted')."""
    return _current[role]


def is_dark() -> bool:
    """True while the Netherite (dark) palette is showing."""
    return _current is PALETTES["dark"]


def px(key: str) -> int:
    """A type-scale size in pixels at the current text size."""
    return size_for(key, _scale, _pixel)


def emphasis_px(key: str, factor: float) -> int:
    """A slightly larger size for names/titles; the pixel font stays on its 9px grid."""
    return px(key) if _pixel else round(px(key) * factor)


def mono_font() -> QFont:
    f = QFont(_mono_family)
    f.setPixelSize(px("mono"))
    return crisp(f)


def _first_installed(candidates: list[str]) -> str:
    installed = set(QFontDatabase.families())
    return next((c for c in candidates if c in installed), QApplication.font().family())


def default_font_family() -> str:
    return _first_installed(UI_FONTS)


CUT = 24  # a frame's two art pixels in the pictures (tools/make_field_art.py: 12 each)


def _art(name: str) -> str:
    return f'url("{(UI_ART / f"{name}.png").as_posix()}")'


def _art_pixel(scale: float, pixel: bool) -> int:
    return max(2, round(size_for("button", scale, pixel) / 9)) if pixel else 2  # like the buttons'


def _frame(kind: str, p: dict[str, str], a: int) -> str:
    """A blocky frame (1.8.3, frames.py) for a panel or list. It replaces "border", and the background shows through."""
    mode = "dark" if p is PALETTES["dark"] else "light"
    return (f"border-width: {2 * a}px; border-image: {_art(f'frame-{kind}-{mode}')} {CUT} {CUT} {CUT} {CUT} "
            "stretch stretch;")


def _check_styles(p: dict[str, str], a: int) -> str:
    """Checkboxes and radio buttons (1.8.3): 9 x 9 art pixels, green with a white mark when they're on."""
    mode = "dark" if p is PALETTES["dark"] else "light"

    def rule(widgets: tuple[str, ...], state: str, name: str) -> str:
        who = ", ".join(f"{w}::indicator{state}" for w in widgets)
        return f"{who} {{ border-image: {_art(name)} 0 0 0 0 stretch stretch; }}\n"

    boxes, radio = ("QCheckBox", "QTableWidget", "QListWidget", "QTreeWidget"), ("QRadioButton",)
    css = ", ".join(f"{w}::indicator" for w in boxes + radio)
    css += f" {{ width: {9 * a}px; height: {9 * a}px; border: none; background: transparent; }}\n"
    for widgets, shape in ((boxes, "check"), (radio, "radio")):
        css += rule(widgets, "", f"{shape}-off-{mode}") + rule(widgets, ":hover", f"{shape}-hot-{mode}")
        css += rule(widgets, ":checked", f"{shape}-on") + rule(widgets, ":checked:hover", f"{shape}-on")
        css += rule(widgets, ":disabled", f"{shape}-disabled-{mode}")
        css += rule(widgets, ":checked:disabled", f"{shape}-disabled-{mode}-on")
    css += rule(boxes, ":indeterminate", "some-on") + rule(boxes, ":indeterminate:hover", "some-on")
    return css + rule(boxes, ":indeterminate:disabled", f"some-disabled-{mode}-on")


def _field_styles(p: dict[str, str], scale: float, pixel: bool) -> str:
    """Text boxes, dropdowns and number boxes (1.8.2): a square pixel frame, and arrows on bright green buttons, like
    the color picker's. The pictures come from tools/make_field_art.py."""
    mode = "dark" if p is PALETTES["dark"] else "light"
    a = _art_pixel(scale, pixel)
    side = 11 * a  # the arrow button's width
    art, cut = _art, CUT
    line = 2 * round((size_for("base", scale, pixel) + 4) / 2)  # even, so the two arrows split a number box exactly
    return f"""
QLineEdit, QComboBox, QSpinBox {{ border-width: {2 * a}px; padding: 2px 6px; min-height: {line}px; background: transparent;
    selection-background-color: {p['accent']}; placeholder-text-color: {p['faint']};
    border-image: {art(f'field-{mode}')} {cut} {cut} {cut} {cut} stretch stretch; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border-image: {art(f'field-{mode}-focus')} {cut} {cut} {cut} {cut} stretch stretch; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {p['faint']};
    border-image: {art(f'field-{mode}-off')} {cut} {cut} {cut} {cut} stretch stretch; }}
/* the box you type in inside a number box or an editable dropdown: the frame around it is enough */
QSpinBox QLineEdit, QComboBox QLineEdit {{ border-width: 0px; border-image: none; padding: 0px;
    min-height: 0px; }}
QSpinBox {{ padding-right: {side}px; max-height: {line}px; }}
QComboBox::drop-down {{ subcontrol-origin: border; subcontrol-position: center right; width: {side - 2 * a}px;
    border-width: {2 * a}px; border-image: {art('arrow-button')} {cut} {cut} {cut} {cut} stretch stretch; }}
QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: {side - 2 * a}px;
    border-width: {2 * a}px; border-image: {art('arrow-button')} {cut} {cut} {cut} {cut} stretch stretch; }}
QSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; }}
QComboBox::drop-down:hover, QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    border-image: {art('arrow-button-hover')} {cut} {cut} {cut} {cut} stretch stretch; }}
QComboBox::drop-down:on, QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
    border-image: {art('arrow-button-down')} {cut} {cut} {cut} {cut} stretch stretch; }}
QComboBox::drop-down:disabled, QSpinBox::up-button:disabled, QSpinBox::down-button:disabled,
QSpinBox::up-button:off, QSpinBox::down-button:off {{
    border-image: {art(f'arrow-button-{mode}-off')} {cut} {cut} {cut} {cut} stretch stretch; }}
QComboBox::down-arrow, QSpinBox::down-arrow {{ border-image: {art('spin-down')} 0 0 0 0 stretch stretch;
    width: {5 * a}px; height: {3 * a}px; }}
QSpinBox::up-arrow {{ border-image: {art('spin-up')} 0 0 0 0 stretch stretch; width: {5 * a}px; height: {3 * a}px; }}
"""


def build_stylesheet(p: dict[str, str], family: str, scale: float, pixel: bool = False) -> str:
    def px(key: str) -> str:
        return f"{size_for(key, scale, pixel)}px"

    a = _art_pixel(scale, pixel)
    raised, sunken, chosen, warning = (_frame(k, p, a) for k in ("raised", "sunken", "chosen", "warning"))
    bar = 6 * a  # a scroll bar's width
    css = f"""
* {{ font-family: "{family}"; }}
QWidget {{ background: {p['bg']}; color: {p['text']}; font-size: {px('base')}; }}
QToolTip {{ background: {p['raised']}; color: {p['text']}; border: 1px solid {p['border']}; padding: 4px 6px; }}
#Sidebar, #Sidebar QListWidget {{ background: {p['sidebar']}; }}
#Sidebar QLabel {{ background: transparent; }}
#BrandRow, #BrandLogo {{ background: transparent; }}
#Brand {{ font-size: {px('brand')}; font-weight: 800; color: {p['accent']}; padding: 0px;
          letter-spacing: 0.5px; }}
#SectionLabel {{ font-size: {px('caption')}; font-weight: 700; color: {p['faint']}; letter-spacing: 1px;
                 padding: 4px 4px 2px 4px; }}
#InstanceTitle {{ font-size: {px('title')}; font-weight: 700; letter-spacing: -0.3px; }}
#Muted {{ color: {p['muted']}; font-size: {px('small')}; }}
#Banner {{ background: {p['banner']}; {chosen} }}
#Banner QLabel {{ background: transparent; }}
QListWidget {{ border: none; outline: none; }}
QPushButton {{ background: {p['raised']}; border: 1px solid {p['border']};
               padding: 6px 14px; font-size: {px('button')}; font-weight: 600; }}
QPushButton:hover {{ background: {p['raised_hover']}; }}
#Sidebar QPushButton {{ padding: 6px 6px; }}  /* full-width buttons: side padding only widens the window */
/* 1.6.0 layouts: Classic's toolbar and side panel, Rail's rail and top bar */
#Toolbar {{ background: {p['sidebar']}; border-bottom: 1px solid {p['border']}; }}
#Toolbar QLabel {{ background: transparent; }}
#SidePanel {{ background: {p['surface']}; }}
#SidePanel QLabel {{ background: transparent; }}
#SidePanel QPushButton {{ padding: 6px 6px; }}
#Rail {{ background: {p['sidebar']}; }}
#Rail QLabel {{ background: transparent; }}
#TopBar {{ background: {p['sidebar']}; border-bottom: 1px solid {p['border']}; }}
#TopBar QLabel {{ background: transparent; color: {p['muted']}; }}
QToolButton#RailButton {{ background: transparent; border: {a}px solid transparent; padding: 4px;
    color: {p['muted']}; font-size: {px('small')}; }}
QToolButton#RailButton:hover {{ background: {p['hover']}; }}
QToolButton#RailButton:checked {{ background: {p['selected']}; border-color: {p['accent']}; color: {p['text']}; }}
QPushButton#Crumb {{ background: transparent; border: none; padding: 0px; color: {p['muted']}; }}
QPushButton#Crumb:hover {{ color: {p['accent']}; text-decoration: underline; }}
QPushButton#Chip {{ padding: 4px 12px; }}
#LayoutCard {{ background: {p['surface']}; {raised} }}
#LayoutCard[chosen="true"] {{ background: {p['selected']}; {chosen} }}
#LayoutCard QLabel, #LayoutCard QRadioButton {{ background: transparent; }}
QPushButton:disabled {{ color: {p['faint']}; }}
QPushButton:checked {{ background: {p['accent']}; border-color: {p['accent']}; color: {p['on_accent']}; }}
QPushButton[primary="true"] {{ background: {p['accent']}; border-color: {p['accent']}; color: {p['on_accent']}; }}
QPushButton[primary="true"]:hover {{ background: {p['accent_hover']}; border-color: {p['accent_hover']}; }}
QPushButton[primary="true"]:disabled {{ background: {p['raised']}; border-color: {p['border']}; color: {p['faint']}; }}
{_field_styles(p, scale, pixel)}QComboBox {{ combobox-popup: 0; qproperty-maxVisibleItems: 12; }}  /* a scrolling list below the box, not a full-screen one */
QComboBox QAbstractItemView {{ background: {p['surface']}; {raised}
                               selection-background-color: {p['selected']}; selection-color: {p['text']}; }}
QTableWidget, QTreeWidget, QListWidget#Plain, QPlainTextEdit, QTextBrowser {{ background: {p['surface']};
               gridline-color: {p['grid']}; {sunken}
               selection-background-color: {p['selected']}; selection-color: {p['text']}; }}
QListWidget#Plain::item {{ padding: 4px 2px; }}
QTableWidget::item {{ padding: 4px 6px; border-bottom: 1px solid {p['grid']}; }}
QHeaderView::section {{ background: {p['header']}; color: {p['muted']}; border: none;
                        border-bottom: 1px solid {p['border']}; padding: 7px 6px;
                        font-size: {px('caption')}; font-weight: 700; letter-spacing: 0.6px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 8px 9px; color: {p['muted']}; font-weight: 600;
                border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {p['text']}; border-bottom: 2px solid {p['accent']}; }}
QTabBar::tab:hover:!selected {{ color: {p['text']}; }}
QStatusBar {{ background: {p['sidebar']}; color: {p['muted']}; font-size: {px('small')}; }}
QStatusBar QLabel {{ background: transparent; }}  /* the playtime sits on the bar's own color */
QStatusBar::item {{ border: none; }}
QStatusBar QSizeGrip {{ background: transparent; }}
QSplitter::handle {{ background: {p['border']}; width: 1px; }}
QSplitter#Gap::handle {{ background: transparent; width: 10px; }}
QScrollBar:vertical {{ background: {p['scroll_track']}; width: {bar}px; margin: 0; }}
QScrollBar:horizontal {{ background: {p['scroll_track']}; height: {bar}px; margin: 0; }}
QScrollBar::handle {{ background: {p['scroll']}; {raised} }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover, QScrollBar::handle:pressed {{ background: {p['scroll_hover']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QCheckBox {{ spacing: 8px; }}
{_check_styles(p, a)}QDialog, QMessageBox {{ background: {p['bg']}; }}
#DialogTitle {{ font-size: {px('brand')}; font-weight: 700; }}
#LoaderBadge {{ background: {p['selected']}; color: {p['accent']}; padding: 3px 10px;
                font-size: {px('small')}; font-weight: 700; }}
QPushButton#TextLink {{ background: transparent; border: none; border-image: none; padding: 2px 0px; min-height: 0px;
                        font-size: {px('small')}; font-weight: 400; color: {p['muted']}; text-decoration: underline; }}
QPushButton#TextLink:hover {{ color: {p['accent']}; }}
QPushButton#Chip {{ padding: 3px 12px; min-height: 16px; font-size: {px('small')}; font-weight: 600;
                    color: {p['muted']}; background: transparent; }}
QPushButton#Chip:hover {{ color: {p['text']}; background: {p['hover']}; }}
QPushButton#Chip:checked {{ background: {p['selected']}; border-color: {p['accent']}; color: {p['accent']}; }}
QListWidget#Results {{ background: {p['surface']}; {sunken} }}
#DetailPanel {{ background: {p['surface']}; {raised} }}
#DetailContent, #DetailPanel QLabel, #DetailPanel QWidget#FlowRow {{ background: transparent; }}
#DetailPanel QTextBrowser {{ background: transparent; border: none; border-image: none; }}
#DetailTitle {{ font-size: {px('title')}; font-weight: 700; }}
#WarnBanner {{ background: {p['warning_bg']}; {warning} }}
#WarnBanner QLabel {{ background: transparent; }}
QMenu {{ background: {p['surface']}; {raised} padding: 4px; }}
QMenu::item {{ padding: 7px 18px; color: {p['text']}; }}
QMenu::item:selected {{ background: {p['selected']}; color: {p['accent']}; }}
QMenu::item:disabled {{ color: {p['faint']}; }}
QMenu::separator {{ height: 1px; background: {p['border']}; margin: 5px 8px; }}
#Excerpt {{ background: {p['input']}; {sunken} padding: 6px;
            color: {p['muted']}; }}
#QueueBar {{ background: {p['sidebar']}; {raised} }}
#QueueBar QLabel, #QueueBar QWidget#FlowRow {{ background: transparent; }}
QProgressBar {{ background: {p['input']}; {sunken} min-height: 24px;
               color: {p['text']}; text-align: center; }}
QProgressBar::chunk {{ background: {p['switch_on']}; }}  /* readable text in both themes */
QTabBar#KindTabs::tab {{ padding: 6px 14px; }}
QListWidget#SettingsNav {{ background: {p['sidebar']}; {sunken} padding: 4px; }}
QListWidget#SettingsNav::item {{ padding: 8px 10px; color: {p['muted']}; }}
QListWidget#SettingsNav::item:hover {{ background: {p['raised']}; color: {p['text']}; }}
QListWidget#SettingsNav::item:selected {{ background: {p['selected']}; color: {p['accent']}; }}
QRadioButton {{ spacing: 8px; }}
QRadioButton:disabled {{ color: {p['faint']}; }}
QScrollArea {{ background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QListWidget#PackResults {{ background: {p['surface']}; {sunken} padding: 2px; }}
QListWidget#PackResults::item {{ padding: 8px 6px; color: {p['text']}; }}
QListWidget#PackResults::item:hover {{ background: {p['hover']}; }}
QListWidget#PackResults::item:selected {{ background: {p['selected']}; color: {p['text']}; }}
#SignInCode {{ color: {p['accent']}; font-size: {px('title')}; padding: 10px; letter-spacing: 3px;
               background: {p['surface']}; {sunken} }}
#BackButton {{ padding: 0px 8px; min-width: 0px; }}
#AccountButton {{ text-align: left; padding: 6px 8px; }}
#OptionRow {{ background: {p['surface']}; {raised} }}
#OptionRow[selected="true"] {{ background: {p['selected']}; {chosen} }}
#OptionRow:disabled {{ background: {p['bg']}; }}
#OptionRow QLabel, #OptionRow QRadioButton {{ background: transparent; }}
#OptionRow QLabel:disabled, #OptionRow QRadioButton:disabled {{ color: {p['faint']}; }}
#OptionFound {{ color: {p['accent']}; font-size: {px('small')}; }}
#SoonTag {{ color: {p['faint']}; border: 1px solid {p['border']}; padding: 1px 8px;
            font-size: {px('small')}; }}
#FolderBox {{ background: {p['surface']}; {raised} }}
#FolderBox QLabel {{ background: transparent; }}
/* 1.8.0: the first-start setup and the guide */
#Setup, #SetupStep {{ background: {p['bg']}; }}
#SetupBox {{ background: {p['surface']}; {raised} }}
#SetupBox QLabel, #SetupBox QCheckBox {{ background: transparent; }}
#SetupAmount {{ color: {p['faint']}; }}
#SetupAmount[on="true"] {{ color: {p['accent']}; }}
#GuideCard {{ background: {p['header']}; {chosen} }}
#GuideCard QLabel, #GuideCard QWidget {{ background: transparent; }}
#GuideWhere {{ color: {p['accent']}; }}
#ImportNotice {{ background: {p['banner']}; border-bottom: 1px solid {p['border']}; }}
#ImportNotice QLabel {{ background: transparent; }}
"""
    if pixel:  # Regular only, no letter-spacing: the pixel font stays plain and crisp
        css = re.sub(r"font-weight: \d+;", "font-weight: 400;", css)
        css = re.sub(r"letter-spacing: [-\d.]+px;", "", css)
    return css


class ThemeManager(QObject):
    """Applies settings to the app and re-applies when Windows switches light/dark (in Match Windows mode)."""

    changed = Signal()

    def __init__(self, qt_app: QApplication, settings: Settings):
        super().__init__()
        loaded = load_app_font()
        self.pixel = loaded is not None
        self.family = loaded or default_font_family()  # fallback only if the font files are missing
        self.app = qt_app
        self.settings = settings
        self.mode = "dark"
        self._applying = False
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_changed)

    def resolved_mode(self) -> str:
        if self.settings.theme in ("light", "dark"):
            return self.settings.theme
        hints = QGuiApplication.styleHints()
        hints.unsetColorScheme()  # read the real OS preference
        return "light" if hints.colorScheme() == Qt.ColorScheme.Light else "dark"

    def apply(self, settings: Settings | None = None) -> None:
        if settings is not None:
            self.settings = settings
        self._applying = True
        try:
            self.mode = self.resolved_mode()
            if self._already_showing():  # e.g. Settings closed without a new look: no need to restyle everything
                return
            self._apply_mode()
        finally:
            self._applying = False
        self.changed.emit()

    def _already_showing(self) -> bool:
        key = (self.mode, self.settings.theme == "system", self.settings.text_scale, self.family)
        same = getattr(self.app, "_craftd_look", None) == key and _current is PALETTES[self.mode] \
            and bool(self.app.styleSheet())
        self.app._craftd_look = key
        return same

    def _apply_mode(self) -> None:
        global _current, _mono_family, _scale, _pixel
        p = PALETTES[self.mode]
        _current, _scale = p, self.settings.text_scale
        family = self.family
        _pixel = self.pixel
        # with the pixel font, versions and file names use it too, so the whole UI matches
        _mono_family = family if _pixel else _first_installed(MONO_FONTS)

        hints = QGuiApplication.styleHints()
        if self.settings.theme == "system":
            hints.unsetColorScheme()
        else:  # also makes the Windows title bar match
            hints.setColorScheme(Qt.ColorScheme.Light if self.mode == "light" else Qt.ColorScheme.Dark)

        font = QFont(family)
        font.setPixelSize(px("base"))
        self.app.setFont(crisp(font))
        pal = QPalette()
        for role, key in [(QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.WindowText, "text"),
                          (QPalette.ColorRole.Base, "surface"), (QPalette.ColorRole.AlternateBase, "header"),
                          (QPalette.ColorRole.Text, "text"), (QPalette.ColorRole.Button, "raised"),
                          (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.Highlight, "accent"),
                          (QPalette.ColorRole.HighlightedText, "on_accent"), (QPalette.ColorRole.ToolTipBase, "raised"),
                          (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.PlaceholderText, "faint"),
                          (QPalette.ColorRole.Link, "accent"), (QPalette.ColorRole.LinkVisited, "accent")]:
            pal.setColor(role, QColor(p[key]))
        self.app.setPalette(pal)
        self.app.setStyleSheet(build_stylesheet(p, family, _scale, _pixel))

    def _system_changed(self, _scheme) -> None:
        if self.settings.theme == "system" and not self._applying:
            new = self.resolved_mode()
            if new != self.mode:
                self.apply()


class CraftdStyle(QProxyStyle):
    """Fusion, minus the always-on underlines under keyboard-shortcut letters.

    Qt's own windows (the color picker, file dialogs) mark letters like the H in "Hue" as Alt shortcuts, and
    Fusion underlines them all the time. Windows only shows them when you hold Alt; the shortcuts still work."""

    def __init__(self):
        super().__init__("Fusion")

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return 0
        return super().styleHint(hint, option, widget, returnData)

    def pixelMetric(self, metric, option=None, widget=None):  # noqa: N802
        """Lists leave room for Craftd's checkboxes, which are bigger with Large text (1.8.3)."""
        if metric in (QStyle.PixelMetric.PM_IndicatorWidth, QStyle.PixelMetric.PM_IndicatorHeight):
            return 9 * _art_pixel(_scale, _pixel)
        return super().pixelMetric(metric, option, widget)

    def polish(self, target):
        """Qt calls this for every widget once: buttons are painted as blocks (1.8.0, blocks.py)."""
        if isinstance(target, QPushButton):
            from .blocks import install
            install(target)
        return super().polish(target)
