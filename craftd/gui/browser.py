"""Add from Modrinth: a store-style browser with tabs for Mods, Resource Packs and Shaders.

1.7.0: mods can come from CurseForge too (the Modrinth | CurseForge switch, shown when this copy of Craftd has a
CurseForge key). CurseForge projects use ids starting with "cf:", so one queue can hold mods from both.

Cards with icons, category chips, sorting, "hide installed", a details panel with a
version picker, and an install queue at the bottom. Resource packs go in the instance's
resourcepacks folder, shaders in shaderpacks; the Shaders tab offers Iris + Sodium when missing.
"""

from __future__ import annotations

import hashlib
import re
import zlib
from datetime import datetime, timezone
from pathlib import Path

import requests
from PySide6.QtCore import QEvent, QObject, QRect, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSizePolicy, QSplitter, QStyle,
    QScrollArea, QStyledItemDelegate, QTabBar, QTextBrowser, QVBoxLayout, QWidget,
)

from ..core import Craftd
from ..instances import Instance, compatible_loaders
from ..modrinth import USER_AGENT
from .. import packs as packlib
from . import frames, theme
from .blocks import INK
from .widgets import ElidedLabel, FlowLayout, SearchBox, add_search, can_minimize, flow_row
from .workers import Runner

SORTS = [("Relevance", "relevance"), ("Most downloaded", "downloads"), ("Most followed", "follows"),
         ("Recently updated", "updated"), ("Newest", "newest")]
CATEGORIES = [("All", None), ("Optimization", "optimization"), ("Utility", "utility"),
              ("Decoration", "decoration"), ("Adventure", "adventure"), ("Technology", "technology"),
              ("Magic", "magic"), ("Storage", "storage"), ("World generation", "worldgen"),
              ("Libraries", "library")]
RESOURCE_PACK_CATEGORIES = [("All", None), ("Vanilla-like", "vanilla-like"), ("Realistic", "realistic"),
                            ("Simplistic", "simplistic"), ("Themed", "themed"), ("Tweaks", "tweaks"),
                            ("Utility", "utility"), ("Combat", "combat"), ("Decoration", "decoration"),
                            ("16x", "16x"), ("32x", "32x"), ("64x", "64x")]
SHADER_CATEGORIES = [("All", None), ("Realistic", "realistic"), ("Semi-realistic", "semi-realistic"),
                     ("Vanilla-like", "vanilla-like"), ("Fantasy", "fantasy"), ("Cartoon", "cartoon"),
                     ("Potato PC", "potato"), ("Low", "low"), ("Medium", "medium"), ("High", "high")]
# tab order, and what each tab calls its things
KINDS = ["mod", "resourcepack", "shader", "world"]  # worlds: CurseForge only (1.9.0)
KIND_TEXT = {  # key: (tab, singular, plural)
    "mod": ("Mods", "mod", "mods"),
    "resourcepack": ("Resource Packs", "resource pack", "resource packs"),
    "shader": ("Shaders", "shader", "shaders"),
    "world": ("Worlds", "world", "worlds"),
}
KIND_CATEGORIES = {"mod": CATEGORIES, "resourcepack": RESOURCE_PACK_CATEGORIES, "shader": SHADER_CATEGORIES,
                   "world": [("All", None)]}
LOADER_TAGS = {"fabric", "quilt", "forge", "neoforge", "iris", "optifine", "canvas", "vanilla", "minecraft"}
HIT_ROLE = Qt.ItemDataRole.UserRole + 10


# ---- small helpers ---------------------------------------------------------------------
def short_number(n) -> str:
    """288624256 -> '288M', 1534 -> '1.5K'."""
    n = int(n or 0)
    for div, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= div:
            v = n / div
            return (f"{v:.0f}" if v >= 100 else f"{v:.1f}".rstrip("0").rstrip(".")) + suffix
    return str(n)


def relative_time(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return ""
    days = (datetime.now(timezone.utc) - when).days
    if days < 1:
        return "today"
    if days == 1:
        return "yesterday"
    for size, unit in ((365, "year"), (30, "month"), (7, "week")):
        if days >= size:
            n = days // size
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return f"{days} days ago"


def category_label(slug: str) -> str:
    if not slug.islower() or " " in slug:  # CurseForge gives names ("Utility & QoL"), not slugs
        return slug
    labels = {s: label for cats in KIND_CATEGORIES.values() for label, s in cats if s}
    labels.update(potato="Potato PC", low="Low-end PCs", medium="Mid-range PCs", high="High-end PCs")
    return labels.get(slug, slug.replace("-", " ").capitalize())


def clean_markdown(body: str) -> str:
    """Modrinth descriptions often embed images and raw HTML; keep the readable text."""
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body or "")
    body = re.sub(r"<img[^>]*>", "", body, flags=re.I)
    body = re.sub(r"</?(div|center|p|span|br|picture|source|details|summary)[^>]*>", "\n", body, flags=re.I)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


# ---- icons -------------------------------------------------------------------------------
class _Fetch(QRunnable):
    def __init__(self, session, url: str, path: Path, done):
        super().__init__()
        self.session, self.url, self.path, self.done = session, url, path, done

    def run(self):
        data = b""
        try:
            if self.path.is_file():
                data = self.path.read_bytes()
            else:
                resp = self.session.get(self.url, timeout=15)
                resp.raise_for_status()
                data = resp.content
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_bytes(data)
        except Exception:
            data = b""
        self.done(self.url, data)


class IconLoader(QObject):
    """Downloads mod icons/screenshots in the background and caches them on disk."""

    loaded = Signal(str)
    _arrived = Signal(str, object)

    def __init__(self, cache_dir: Path, session=None):
        super().__init__()
        self.cache_dir = cache_dir
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", USER_AGENT)
        self.pixmaps: dict[str, QPixmap | None] = {}
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(4)
        self._arrived.connect(self._store)

    def get(self, url: str | None) -> QPixmap | None:
        if not url:
            return None
        if url in self.pixmaps:
            return self.pixmaps[url]
        self.pixmaps[url] = None  # mark as pending so it's only fetched once
        path = self.cache_dir / hashlib.sha1(url.encode()).hexdigest()
        self.pool.start(_Fetch(self.session, url, path, self._arrived.emit))
        return None

    def _store(self, url: str, data) -> None:
        pm = QPixmap()
        if data:
            pm.loadFromData(data)
        self.pixmaps[url] = None if pm.isNull() else pm
        self.loaded.emit(url)


def square(pm: QPixmap, size: int) -> QPixmap:
    """A project's icon cut to a square, `size` wide."""
    scaled = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    return scaled.copy((scaled.width() - size) // 2, (scaled.height() - size) // 2, size, size)


def draw_placeholder(painter: QPainter, rect: QRect, title: str, font: QFont) -> None:
    painter.fillRect(rect, QColor(theme.color("selected")))
    initials = "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", title)[:2]).upper() or "?"
    painter.setPen(QColor(theme.color("accent")))
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, initials)


# ---- result cards ---------------------------------------------------------------------------
class ModCardDelegate(QStyledItemDelegate):
    """One mod per row: icon, name + author, description, stats, and an Add button."""

    toggled = Signal(str)
    ICON = 44
    BTN = QSize(96, 30)

    def __init__(self, browser: "BrowseModsDialog"):
        super().__init__(browser)
        self.browser = browser

    def _fonts(self, base: QFont):
        title = QFont(base)
        title.setPixelSize(theme.emphasis_px("base", 1.08))
        title.setWeight(theme.weight("demibold"))
        small = QFont(base)
        small.setPixelSize(theme.px("small"))
        caption = QFont(base)
        caption.setPixelSize(theme.px("caption"))
        button = QFont(base)
        button.setPixelSize(theme.px("small"))
        button.setWeight(theme.weight("demibold"))
        return theme.crisp(title), theme.crisp(small), theme.crisp(caption), theme.crisp(button)

    def sizeHint(self, option, index):
        title, small, caption, _ = self._fonts(option.font)
        h = QFontMetrics(title).height() + QFontMetrics(small).height() + QFontMetrics(caption).height() + 30
        return QSize(option.rect.width(), max(h, self.ICON + 26))

    def button_size(self, font) -> QSize:
        """Wide enough for "✓ Added" in the current font (Large text too), never smaller than BTN."""
        fm = QFontMetrics(self._fonts(font)[3])
        return QSize(max(self.BTN.width(), fm.horizontalAdvance("✓ Added") + 28),
                     max(self.BTN.height(), fm.height() + 12))

    def button_rect(self, rect: QRect, font=None) -> QRect:
        size = self.button_size(font) if font is not None else self.BTN
        return QRect(rect.right() - 14 - size.width(), rect.center().y() - size.height() // 2,
                     size.width(), size.height())

    def paint(self, painter: QPainter, option, index):
        hit = index.data(HIT_ROLE) or {}
        pid = hit.get("project_id", "")
        state = self.browser.state_of(pid)
        r = option.rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        bg = "banner" if state == "queued" else "raised" if selected else "hover" if hover else None
        if bg:
            painter.fillRect(r, QColor(theme.color(bg)))
        if selected:  # accent bar on the left marks the mod shown in the details panel
            painter.fillRect(QRect(r.left(), r.top(), 3, r.height()), QColor(theme.color("accent")))
        painter.setPen(QColor(theme.color("grid")))
        painter.drawLine(r.left(), r.bottom(), r.right(), r.bottom())

        title_f, small_f, caption_f, button_f = self._fonts(option.font)
        icon = QRect(r.left() + 14, r.center().y() - self.ICON // 2, self.ICON, self.ICON)
        pm = self.browser.icons.get(hit.get("icon_url"))
        if pm:
            painter.drawPixmap(icon, square(pm, self.ICON))
        else:
            draw_placeholder(painter, icon, hit.get("title", "?"), title_f)

        btn = self.button_rect(r, option.font)
        x = icon.right() + 14
        width = btn.left() - 14 - x
        tm, sm, cm = QFontMetrics(title_f), QFontMetrics(small_f), QFontMetrics(caption_f)
        block_h = tm.height() + sm.height() + cm.height() + 6
        y = r.center().y() - block_h // 2

        title = tm.elidedText(hit.get("title", ""), Qt.TextElideMode.ElideRight, width)
        painter.setFont(title_f)
        painter.setPen(QColor(theme.color("text")))
        painter.drawText(QRect(x, y, width, tm.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        author_x = x + tm.horizontalAdvance(title) + 8
        if author_x < x + width - 40:
            painter.setFont(caption_f)
            painter.setPen(QColor(theme.color("faint")))
            painter.drawText(QRect(author_x, y, x + width - author_x, tm.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             cm.elidedText(f"by {hit.get('author', '')}", Qt.TextElideMode.ElideRight, x + width - author_x))
        y += tm.height() + 2
        painter.setFont(small_f)
        painter.setPen(QColor(theme.color("muted")))
        painter.drawText(QRect(x, y, width, sm.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         sm.elidedText(hit.get("description", ""), Qt.TextElideMode.ElideRight, width))
        y += sm.height() + 4
        cats = [category_label(c) for c in (hit.get("display_categories") or []) if c not in LOADER_TAGS][:2]
        meta = " · ".join(filter(None, [f"↓ {short_number(hit.get('downloads'))}", ", ".join(cats),
                                         f"updated {relative_time(hit.get('date_modified'))}"
                                         if hit.get("date_modified") else ""]))
        painter.setFont(caption_f)
        painter.setPen(QColor(theme.color("faint")))
        painter.drawText(QRect(x, y, width, cm.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         cm.elidedText(meta, Qt.TextElideMode.ElideRight, width))

        # the button
        painter.setFont(button_f)
        if state == "installed":
            painter.setPen(QColor(theme.color("faint")))
            painter.drawText(btn, Qt.AlignmentFlag.AlignCenter, "Installed")
        else:
            queued = state == "queued"
            block = "green" if queued else "stone" if theme.is_dark() else "quartz"
            frames.draw_block(painter, btn, block, zlib.crc32(pid.encode()))
            painter.setPen(QColor(INK[block][1]))
            painter.drawText(btn, Qt.AlignmentFlag.AlignCenter, "✓  Added" if queued else "+  Add")
        painter.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and \
                self.button_rect(option.rect, option.font).contains(event.position().toPoint()):
            pid = (index.data(HIT_ROLE) or {}).get("project_id")
            if pid and self.browser.state_of(pid) != "installed":
                self.toggled.emit(pid)
                return True
        return super().editorEvent(event, model, option, index)


# ---- details panel ----------------------------------------------------------------------------
class _PlainBrowser(QTextBrowser):
    def loadResource(self, rtype, name):  # never try to fetch remote images inline
        return None


class DetailPanel(QFrame):
    """Right-hand panel: icon, title, stats, version picker, Add button, full description."""

    def __init__(self, browser: "BrowseModsDialog"):
        super().__init__()
        self.setObjectName("DetailPanel")
        self.browser = browser
        self.hit: dict | None = None
        self.gallery_url: str | None = None
        self._token = 0

        self.icon = QLabel()
        self.icon.setFixedSize(56, 56)
        self.title = ElidedLabel(mode=Qt.TextElideMode.ElideRight)  # one line: long names end in "…"
        self.title.setObjectName("DetailTitle")
        self.author = QLabel()
        self.author.setObjectName("Muted")
        head_text = QVBoxLayout()
        head_text.setSpacing(2)
        head_text.addWidget(self.title)
        head_text.addWidget(self.author)
        head = QHBoxLayout()
        head.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        head.addLayout(head_text, 1)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.stats = QLabel()
        self.stats.setObjectName("Muted")
        self.stats.setWordWrap(True)

        self.version = QComboBox()
        self.version.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.version.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.version.setMinimumContentsLength(8)
        self.version.currentIndexChanged.connect(self._version_changed)
        self.add_btn = QPushButton("Add to queue")
        self.add_btn.setProperty("primary", True)
        self.add_btn.clicked.connect(self._toggle)
        self._steady_add_width()
        self.link_btn = QPushButton("Modrinth ↗")
        self.link_btn.setToolTip("View it on modrinth.com")
        self.link_btn.clicked.connect(self._open_link)
        # wraps onto two lines when the panel is narrow (Large text), instead of pushing the list aside
        buttons = flow_row(self.add_btn, self.link_btn)

        self.gallery = QLabel()
        self.gallery.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gallery.hide()
        self.body = _PlainBrowser()
        self.body.setOpenExternalLinks(True)
        self.body.setFrameShape(QFrame.Shape.NoFrame)

        version_label = QLabel("VERSION")
        version_label.setObjectName("SectionLabel")
        about_label = QLabel("ABOUT")
        about_label.setObjectName("SectionLabel")

        self.content = QWidget()
        self.content.setObjectName("DetailContent")
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(8)
        layout.addLayout(head)
        layout.addWidget(self.summary)
        layout.addWidget(self.stats)
        layout.addSpacing(4)
        layout.addWidget(version_label)
        layout.addWidget(self.version)
        layout.addWidget(buttons)
        layout.addSpacing(4)
        layout.addWidget(about_label)
        layout.addWidget(self.gallery)
        layout.addWidget(self.body, 1)

        self.empty = QLabel("Select a mod to see its details,\npick a version, and add it to the queue.")
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)  # one long line made the panel (and the list's squeeze) huge at Large text

        # Scrolls when the window is too short for everything (Large text), instead of squashing the title
        self.scroll = QScrollArea()
        self.scroll.setObjectName("DetailScroll")
        self.scroll.setWidget(self.content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setMinimumHeight(40)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.empty, 1)
        outer.addWidget(self.scroll, 1)
        self.scroll.hide()
        browser.icons.loaded.connect(self._image_loaded)
        self._steady_width()

    def reset(self, message: str) -> None:
        """Back to the empty state (switching tabs)."""
        self._token += 1
        self.hit = None
        self.empty.setText(message)
        self.scroll.hide()
        self.empty.show()

    def show_hit(self, hit: dict) -> None:
        self.hit = hit
        self._token += 1
        token, pid = self._token, hit["project_id"]
        self.empty.hide()
        self.scroll.show()
        self.title.setText(hit.get("title", ""))
        self.author.setText(f"by {hit.get('author', '')}")
        self.summary.setText(hit.get("description", ""))
        cats = ", ".join(category_label(c) for c in (hit.get("display_categories") or []) if c not in LOADER_TAGS)
        follows = f"♥ {short_number(hit.get('follows'))}" if hit.get("follows") is not None else ""
        self.stats.setText(" · ".join(filter(None, [
            f"↓ {short_number(hit.get('downloads'))} downloads", follows, cats])))
        on_cf = hit.get("source") == "curseforge"
        self.link_btn.setText("CurseForge ↗" if on_cf else "Modrinth ↗")
        self.link_btn.setToolTip("View it on curseforge.com" if on_cf else "View it on modrinth.com")
        if on_cf and hit.get("allow_distribution") is False:
            self.summary.setText(hit.get("description", "") + "\n\n⚠ Its author only allows downloads from the "
                                 "CurseForge website: when you install it, Craftd opens its page for you.")
        self._set_icon()
        self.gallery.hide()
        self.gallery_url = None
        self.body.setMarkdown("*Loading description…*")
        self.version.blockSignals(True)
        self.version.clear()
        self.version.addItem("Loading versions…", None)
        self.version.blockSignals(False)
        self.refresh_state()

        b = self.browser
        inst = b.inst

        kind = b.kind

        def load(progress):
            project = b.app.client.project(pid) or {}
            if kind == "mod":
                versions = b.app.client.project_versions(pid, compatible_loaders(inst.loader), [inst.game_version])
            else:
                versions = b.app.packs.versions(inst, packlib.KINDS[kind], pid)
            return project, versions

        b.runner.run(load, on_done=lambda res: self._loaded(token, *res),
                     on_error=lambda msg: self._failed(token, msg), progress=lambda _: None)

    def _loaded(self, token: int, project: dict, versions: list[dict]) -> None:
        if token != self._token:
            return
        body = clean_markdown(project.get("body", ""))
        body = re.sub(r"^#\s*" + re.escape(self.hit.get("title", "")) + r"\s*\n", "", body) if self.hit else body
        self.body.setMarkdown(body or "*No description.*")
        gallery = project.get("gallery") or []
        featured = next((g for g in gallery if g.get("featured")), gallery[0] if gallery else None)
        if featured and featured.get("url"):
            self.gallery_url = featured["url"]
            self._show_gallery()
        recommended = next((v for v in versions if v.get("version_type", "release") == "release"),
                           versions[0] if versions else None)
        self.version.blockSignals(True)
        self.version.clear()
        for v in versions:
            date = (v.get("date_published") or "")[:10]
            label = f"{v.get('version_number')}  ·  {v.get('version_type', 'release')}  ·  {date}"
            if recommended and v["id"] == recommended["id"]:
                label += "  (recommended)"
            if self.browser.kind == "world" and v.get("game_versions"):  # often an older one, which is fine
                label = f"{v['game_versions'][-1]}  ·  {label}"
            self.version.addItem(label, v)
        if not versions:
            self.version.addItem(f"No builds for {self.browser.target_text}", None)
        chosen = self.browser.queue.get(self.hit["project_id"]) if self.hit else None
        target = chosen or recommended
        if target:
            self.version.setCurrentIndex(next((i for i in range(self.version.count())
                                               if (self.version.itemData(i) or {}).get("id") == target["id"]), 0))
        self.version.blockSignals(False)
        self.refresh_state()

    def _failed(self, token: int, msg: str) -> None:
        if token == self._token:
            self.body.setMarkdown(f"*Couldn't load details: {msg}*")
            self.version.clear()
            self.version.addItem("Recommended version", None)

    def _set_icon(self) -> None:
        if not self.hit:
            return
        pm = self.browser.icons.get(self.hit.get("icon_url"))
        if pm:
            self.icon.setPixmap(square(pm, 56))
        else:
            canvas = QPixmap(56, 56)
            canvas.fill(Qt.GlobalColor.transparent)
            p = QPainter(canvas)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            f = QFont(self.font())
            f.setPixelSize(20)
            f.setWeight(theme.weight("bold"))
            draw_placeholder(p, QRect(0, 0, 56, 56), self.hit.get("title", "?"), f)
            p.end()
            self.icon.setPixmap(canvas)

    def _show_gallery(self) -> None:
        pm = self.browser.icons.get(self.gallery_url)
        if pm:
            w = max(200, self.width() - 32)
            self.gallery.setPixmap(pm.scaledToWidth(w, Qt.TransformationMode.SmoothTransformation))
            self.gallery.show()

    def _image_loaded(self, url: str) -> None:
        if self.hit and url == self.hit.get("icon_url"):
            self._set_icon()
        if url == self.gallery_url:
            self._show_gallery()

    ADD_LABELS = ("Add to queue", "Remove from queue", "Already installed")

    def _steady_add_width(self) -> None:
        """Keep the button as wide as its longest label. Otherwise picking a queued mod ("Remove from queue")
        widens this panel and squeezes the list, so the + Add button you were about to click moves away."""
        fm = self.add_btn.fontMetrics()
        widest = max(fm.horizontalAdvance(t) for t in self.ADD_LABELS)
        extra = self.add_btn.sizeHint().width() - fm.horizontalAdvance(self.add_btn.text())
        self.add_btn.setMinimumWidth(widest + max(extra, 0))

    def _steady_width(self) -> None:
        """One minimum width whether the panel is empty or showing a mod, so the splitter never has to
        shift: an empty panel needed less room, so the first mod you picked squeezed the list."""
        self.setMinimumWidth(max(self.content.minimumSizeHint().width(), self.empty.minimumSizeHint().width())
                             + self.scroll.verticalScrollBar().sizeHint().width())

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._steady_add_width()
            self._steady_width()

    def refresh_state(self) -> None:
        if not self.hit:
            return
        state = self.browser.state_of(self.hit["project_id"])
        has_version = self.version.currentData() is not None or self.version.count() == 0 \
            or self.version.currentText() == "Recommended version"
        self.add_btn.setEnabled(state != "installed" and has_version)
        self.add_btn.setText({"installed": "Already installed", "queued": "Remove from queue"}.get(state, "Add to queue"))
        self.add_btn.setProperty("primary", state == "add")
        self.add_btn.style().unpolish(self.add_btn)
        self.add_btn.style().polish(self.add_btn)

    def _version_changed(self, _i: int) -> None:
        if self.hit and self.browser.state_of(self.hit["project_id"]) == "queued":
            self.browser.queue[self.hit["project_id"]] = self.version.currentData()

    def _toggle(self) -> None:
        if self.hit:
            self.browser.toggle_queue(self.hit["project_id"], self.version.currentData())

    def _open_link(self) -> None:
        if self.hit and self.hit.get("page_url"):
            QDesktopServices.openUrl(QUrl(self.hit["page_url"]))
        elif self.hit:
            QDesktopServices.openUrl(QUrl(f"https://modrinth.com/{self.browser.kind}/"
                                          f"{self.hit.get('slug') or self.hit['project_id']}"))


# ---- the dialog ---------------------------------------------------------------------------------
class BrowseModsDialog(QDialog):
    """Add from Modrinth or CurseForge, with a tab each for Mods, Resource Packs, Shaders and Worlds. Each tab keeps its
    own queue."""

    PAGE_SIZE = 30

    def __init__(self, app: Craftd, runner: Runner, inst: Instance, parent=None, kind: str = "mod"):
        super().__init__(parent)
        can_minimize(self)
        self.app, self.runner, self.inst = app, runner, inst
        if inst.loader == "vanilla" and kind == "mod":
            kind = "resourcepack"  # vanilla can't load mods
        self.kind = kind
        self.resize(1080, 700)
        self.setMinimumSize(820, 520)
        self.queues: dict[str, dict[str, dict | None]] = {k: {} for k in KINDS}  # project_id -> version (None = best)
        self.installed: dict[str, set[str]] = {k: set() for k in KINDS}
        self.titles: dict[str, str] = {}
        self.hits: list[dict] = []
        self.total = 0
        self.offset = 0
        self.loading = False
        self.changed = False          # mods changed (the Mods tab reloads)
        self.packs_changed = False    # resource packs, shaders or worlds changed (their tab reloads)
        self.has_shader_mod: bool | None = None  # Iris/Oculus in the instance; None until scanned
        self.notice_dismissed = False
        self._token = 0
        self.icons = IconLoader(app.home / "cache" / "icons", getattr(app.client, "session", None))
        self.icons.loaded.connect(lambda _url: self.list.viewport().update())

        # tabs: Mods | Resource Packs | Shaders | Worlds (Modrinth has no worlds, so those need a CurseForge key)
        self.has_curseforge = bool(getattr(app.client, "has_curseforge", False))
        self.cf_chips: dict[str, list[str]] = {}  # kind -> CurseForge's own categories, once they're known
        self.kind_tabs = QTabBar()
        self.kind_tabs.setObjectName("KindTabs")
        self.kind_tabs.setDocumentMode(True)
        self.kind_tabs.setExpanding(False)
        for k in KINDS if self.has_curseforge else KINDS[:3]:
            self.kind_tabs.addTab(KIND_TEXT[k][0])
        if inst.loader == "vanilla":
            self.kind_tabs.setTabEnabled(0, False)
            self.kind_tabs.setTabToolTip(0, "Vanilla Minecraft can't load mods.")
        self.kind_tabs.setCurrentIndex(KINDS.index(kind))

        # where it comes from: Modrinth | CurseForge (only with a CurseForge key)
        self.source = "modrinth"
        self.source_group = QButtonGroup(self)
        self.source_group.setExclusive(True)
        self.source_btns = {}
        for key, label in (("modrinth", "Modrinth"), ("curseforge", "CurseForge")):
            btn = QPushButton(label)
            btn.setObjectName("Chip")
            btn.setCheckable(True)
            btn.setChecked(key == "modrinth")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Search {label}")
            self.source_group.addButton(btn)
            self.source_btns[key] = btn
        self.source_row = QWidget()
        source_layout = QHBoxLayout(self.source_row)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.setSpacing(6)
        for btn in self.source_btns.values():
            source_layout.addWidget(btn)
        self.source_group.buttonClicked.connect(self._source_clicked)

        # header
        self.title_label = QLabel()
        self.title_label.setObjectName("DialogTitle")
        self.badge = QLabel()
        self.badge.setObjectName("LoaderBadge")
        target = ElidedLabel(f"to {inst.name}", Qt.TextElideMode.ElideRight)
        target.setObjectName("Muted")
        header = QHBoxLayout()
        header.addWidget(self.title_label)
        header.addSpacing(6)
        header.addWidget(self.badge)
        header.addWidget(target, 1)
        header.addWidget(self.source_row)

        # toolbar
        self.search = SearchBox()
        self.sort = QComboBox()
        for label, key in SORTS:
            self.sort.addItem(label, key)
        self.sort.setCurrentIndex(1)  # most downloaded until you type
        self.hide_installed = QCheckBox("Hide installed")
        self.hide_installed.setChecked(app.settings.hide_installed)  # Settings → Mods
        toolbar = QHBoxLayout()
        add_search(toolbar, self.search)
        toolbar.addWidget(self.sort)
        toolbar.addSpacing(6)
        toolbar.addWidget(self.hide_installed)

        # Shaders need Iris (or Oculus on Forge): offer it when the instance doesn't have it
        self.notice = QFrame()
        self.notice.setObjectName("QueueBar")
        self.notice_label = QLabel()
        self.notice_label.setWordWrap(True)
        self.notice_btn = QPushButton()
        self.notice_btn.setProperty("primary", True)
        self.notice_btn.clicked.connect(self.install_shader_mod)
        self.notice_later = QPushButton("Not Now")
        self.notice_later.clicked.connect(self._dismiss_notice)
        nl = QHBoxLayout(self.notice)
        nl.setContentsMargins(14, 10, 14, 10)
        nl.addWidget(self.notice_label, 1)
        nl.addWidget(self.notice_btn)
        nl.addWidget(self.notice_later)
        self.notice.hide()

        # category chips (rebuilt for each tab)
        self.chips = QWidget()
        self.chip_flow = FlowLayout(self.chips)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)

        # results + details
        self.list = QListWidget()
        self.list.setObjectName("Results")
        self.delegate = ModCardDelegate(self)
        self.list.setItemDelegate(self.delegate)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.list, 1)
        ll.addWidget(self.status)
        self.detail = DetailPanel(self)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([560, 500])  # room for both detail buttons on one line at Default text
        split.setChildrenCollapsible(False)
        split.setObjectName("Gap")  # the two frames don't touch
        split.setHandleWidth(10)

        # queue bar
        # Two one-line labels instead of one that wraps: the bar stays the same height whatever is queued,
        # so the list above doesn't grow and shrink with every + Add
        self.queue_label = ElidedLabel(mode=Qt.TextElideMode.ElideRight)
        self.queue_label.setObjectName("QueueText")
        self.queue_hint = ElidedLabel(mode=Qt.TextElideMode.ElideRight)
        self.queue_hint.setObjectName("Muted")
        queue_text = QVBoxLayout()
        queue_text.setSpacing(2)
        queue_text.addWidget(self.queue_label)
        queue_text.addWidget(self.queue_hint)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear_queue)
        self.install_btn = QPushButton("Install")
        self.install_btn.setProperty("primary", True)
        self.install_btn.clicked.connect(self.install)
        done = QPushButton("Done")
        done.clicked.connect(self.accept)
        bar = QFrame()
        bar.setObjectName("QueueBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.addLayout(queue_text, 1)
        bl.addWidget(self.clear_btn)
        bl.addWidget(self.install_btn)
        bl.addWidget(done)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(10)
        layout.addWidget(self.kind_tabs)
        layout.addLayout(header)
        layout.addLayout(toolbar)
        layout.addWidget(self.notice)
        layout.addWidget(self.chips)
        layout.addWidget(split, 1)
        layout.addWidget(bar)

        # wiring
        self.timer = QTimer(self, singleShot=True, interval=350)
        self.timer.timeout.connect(self.new_search)
        self.search.textChanged.connect(self._typed)
        self.sort.currentIndexChanged.connect(lambda _: self.new_search())
        self.chip_group.buttonClicked.connect(lambda _: self.new_search())
        self.hide_installed.toggled.connect(lambda _: self._refilter())
        self.list.currentItemChanged.connect(self._selected)
        self.list.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.delegate.toggled.connect(lambda pid: self.toggle_queue(pid))
        self.kind_tabs.currentChanged.connect(self._kind_changed)

        self._load_installed("mod")  # also tells the Shaders tab whether Iris is there
        for k in ("resourcepack", "shader", "world"):
            self._load_installed(k)
        self._apply_kind()
        self.new_search()

    # ---- what the current tab is about ------------------------------------------------------------
    @property
    def queue(self) -> dict[str, dict | None]:
        return self.queues[self.kind]

    @property
    def installed_ids(self) -> set[str]:
        return self.installed[self.kind]

    @property
    def noun(self) -> str:
        return KIND_TEXT[self.kind][1]

    @property
    def plural(self) -> str:
        return KIND_TEXT[self.kind][2]

    @property
    def target_text(self) -> str:
        """What results are filtered for: mods by loader too, resource packs only by Minecraft version, and worlds not
        at all (one for an older version works too)."""
        if self.kind == "mod":
            return self.inst.summary
        if self.kind == "world":
            return f"Minecraft {self.inst.game_version} or older"
        return f"Minecraft {self.inst.game_version}"

    @property
    def source_name(self) -> str:
        return "CurseForge" if self.searching_curseforge else "Modrinth"

    @property
    def searching_curseforge(self) -> bool:
        return self.kind == "world" or self.source == "curseforge"

    def set_source(self, source: str) -> None:
        if source == "curseforge" and not self.has_curseforge:
            source = "modrinth"
        self.source = source
        self.source_btns[source].setChecked(True)
        self._apply_kind()
        self.new_search()

    def _source_clicked(self, btn) -> None:
        source = next(k for k, b in self.source_btns.items() if b is btn)
        if source != self.source:
            self.set_source(source)

    def _count(self, n: int) -> str:
        return f"{n} {self.noun if n == 1 else self.plural}"

    def _apply_kind(self) -> None:
        inst, kind = self.inst, self.kind
        self.setWindowTitle(f"Add {self.plural} to {inst.name}")
        self.title_label.setText(f"Add {self.plural}")
        self.source_row.setVisible(self.has_curseforge and kind != "world")
        if kind == "resourcepack":
            self.badge.setText(inst.game_version)
            self.badge.setToolTip(f"Only resource packs made for Minecraft {inst.game_version} are shown.")
        elif kind == "world":
            self.badge.setText(inst.game_version)
            self.badge.setToolTip(f"Worlds from CurseForge made for Minecraft {inst.game_version} or older. Minecraft updates "
                                  "an older world when you open it.")
        else:
            self.badge.setText(f"{inst.game_version} · {inst.loader_label}")
            self.badge.setToolTip(f"Only mods with a build for Minecraft {inst.game_version} on {inst.loader_label} "
                                  f"are shown." if kind == "mod" else
                                  f"Only shaders made for Minecraft {inst.game_version} are shown.")
        self.search.setPlaceholderText(f"Search {self.source_name} {self.plural}"
                                       + (f" for {inst.game_version}" if kind != "world" else "")
                                       + (f" {inst.loader_label}" if kind == "mod" else ""))
        self._make_chips()
        self.detail.reset(f"Select a {self.noun} to see its details,\npick a version, and add it to the queue.")
        self._update_notice()
        self._update_bar()

    def _make_chips(self) -> None:
        """Category chips for this tab. For packs, shaders and worlds on CurseForge they're CurseForge's own categories,
        which show up as soon as it has answered."""
        kind = self.kind
        chips = KIND_CATEGORIES[kind]
        if self.searching_curseforge and kind != "mod":
            chips = [("All", None)] + [(name, name) for name in self.cf_chips.get(kind, [])]
            if kind not in self.cf_chips:
                self._load_chips(kind)
        for b in self.chip_group.buttons():
            self.chip_group.removeButton(b)
            self.chip_flow.removeWidget(b)
            b.hide()
            b.setParent(None)  # gone right away (deleteLater alone can leave it on screen for a moment)
            b.deleteLater()
        for i, (label, slug) in enumerate(chips):
            chip = QPushButton(label)
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setProperty("slug", slug)
            chip.setChecked(i == 0)
            self.chip_group.addButton(chip)
            self.chip_flow.addWidget(chip)
        self.chips.updateGeometry()

    def _load_chips(self, kind: str) -> None:
        def got(names: list[str]) -> None:
            if names:
                self.cf_chips[kind] = names
                if self.kind == kind and self.searching_curseforge:
                    self._make_chips()
        self.runner.run(lambda _p: self.app.client.categories_cf(kind), on_done=got, on_error=lambda _m: None,
                        progress=lambda _t: None)

    def _kind_changed(self, index: int) -> None:
        self.kind = KINDS[index]
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.sort.blockSignals(True)
        self.sort.setCurrentIndex(1)
        self.sort.blockSignals(False)
        self._apply_kind()
        self.new_search()

    # ---- state ----------------------------------------------------------------------------
    def state_of(self, pid: str) -> str:
        if pid in self.installed_ids:
            return "installed"
        return "queued" if pid in self.queue else "add"

    def _load_installed(self, kind: str) -> None:
        inst = self.inst

        def work(progress):
            if kind == "mod":
                mods = self.app.scanner.scan(inst)
                return {m.project_id for m in mods if m.project_id}, packlib.has_shader_mod(mods)
            return self.app.packs.installed_ids(inst, packlib.KINDS[kind]), None

        self.runner.run(work, on_done=lambda res: self._set_installed(kind, *res), progress=lambda _: None)

    def _set_installed(self, kind: str, ids: set[str], shader_mod: bool | None = None) -> None:
        self.installed[kind] = ids
        if kind == "mod":
            self.has_shader_mod = shader_mod
            self._update_notice()
        if kind == self.kind:
            self._refilter()
            self.detail.refresh_state()

    # ---- Iris / Oculus -------------------------------------------------------------------------
    def _update_notice(self) -> None:
        inst = self.inst
        show = self.kind == "shader" and not self.notice_dismissed and self.has_shader_mod is False
        if not show:
            self.notice.hide()
            return
        if inst.loader == "vanilla":
            self.notice_label.setText("Shaders need a mod loader: vanilla Minecraft can't load them. Make a Fabric, "
                                      "Quilt or NeoForge instance (+ New Instance) and add Iris to it.")
            self.notice_btn.hide()
        else:
            name = packlib.shader_mod_name(inst)
            why = "Oculus" if inst.loader == "forge" else "Iris"
            extra = "" if inst.loader == "forge" else " Iris needs Sodium, so both are added."
            self.notice_label.setText(f"Shaders need {why}, and {inst.name} doesn't have it yet. Craftd can add "
                                      f"{name} for {inst.summary}.{extra}")
            self.notice_btn.setText(f"Also Install {name}")
            self.notice_btn.setEnabled(True)
            self.notice_btn.show()
        self.notice_later.show()
        self.notice.show()

    def _dismiss_notice(self) -> None:
        self.notice_dismissed = True
        self.notice.hide()

    def install_shader_mod(self) -> None:
        inst = self.inst
        self.notice_btn.setEnabled(False)

        def done(report):
            self.changed = True
            if report.installed:
                self.has_shader_mod = True
                self.notice_label.setText("✓ Installed " + ", ".join(report.installed) + ". Shaders are ready: "
                                          "pick one in Minecraft under Options → Video Settings → Shader Packs.")
                self.notice_btn.hide()
                self.notice_later.setText("OK")
            else:
                self.notice_btn.setEnabled(True)
            if report.failed or report.missing_deps:
                QMessageBox.warning(self, "Craftd", report.summary())
            self._load_installed("mod")

        def failed(msg):
            self.notice_btn.setEnabled(True)
            QMessageBox.warning(self, "Craftd", msg)

        self.runner.run(lambda progress: packlib.PackInstaller.install_shader_mod(self.app.installer, inst, progress),
                        on_done=done, on_error=failed, progress=self.notice_label.setText)

    def category(self) -> str | None:
        chip = self.chip_group.checkedButton()
        return chip.property("slug") if chip else None

    # ---- searching ----------------------------------------------------------------------------
    def _typed(self, text: str) -> None:
        # Switch to relevance while searching, back to downloads when the box is cleared
        self.sort.blockSignals(True)
        self.sort.setCurrentIndex(0 if text.strip() else 1)
        self.sort.blockSignals(False)
        self.timer.start()

    def new_search(self) -> None:
        self._token += 1
        self.hits, self.offset, self.total, self.loading = [], 0, 0, False
        self.list.clear()
        self.status.setText("Searching…")
        self.fetch_page()

    def fetch_page(self) -> None:
        if self.loading:
            return
        self.loading = True
        token, offset, kind = self._token, self.offset, self.kind
        query, index, category = self.search.text().strip(), self.sort.currentData(), self.category()
        source = "curseforge" if self.searching_curseforge else "modrinth"
        # CurseForge's shaders don't say which shader mod they're for, and worlds for older versions work too
        loaders = compatible_loaders(self.inst.loader) if kind == "mod" else \
            [] if source == "curseforge" else list(packlib.KINDS[kind].loaders)
        version = self.inst.game_version if kind != "world" else None

        def work(progress):
            return self.app.client.search(query, loaders, version, self.PAGE_SIZE, offset,
                                          index=index, category=category, project_type=kind, source=source)

        self.runner.run(work, on_done=lambda res: self._got_page(token, res),
                        on_error=lambda msg: self._search_failed(token, msg), progress=lambda _: None)

    def _got_page(self, token: int, result: dict) -> None:
        if token != self._token:
            return  # an older search finished after a newer one started
        self.loading = False
        self.total = result.get("total_hits", 0)
        self.offset += self.PAGE_SIZE
        known = {h["project_id"] for h in self.hits}
        new = [h for h in result.get("hits", []) if h["project_id"] not in known]
        self.hits.extend(new)
        for h in new:
            self.titles[h["project_id"]] = h.get("title", h["project_id"])
        self._add_items(new)
        self._update_status()
        # keep the list from looking empty when many results are hidden as installed
        if self.list.count() < 12 and self.offset < self.total:
            self.fetch_page()

    def _search_failed(self, token: int, msg: str) -> None:
        if token == self._token:
            self.loading = False
            self.status.setText(f"Couldn't reach {self.source_name}: {msg}")

    def _too_new(self, hit: dict) -> bool:
        """A world that's only for versions newer than the instance's: Minecraft can't open it here."""
        return self.kind == "world" and not self.app.packs.fits(self.inst, hit.get("versions") or [])

    def _visible(self, hit: dict) -> bool:
        return not self._too_new(hit) and not (self.hide_installed.isChecked() and hit["project_id"] in self.installed_ids)

    def _add_items(self, hits: list[dict]) -> None:
        for h in hits:
            if self._visible(h):
                item = QListWidgetItem()
                item.setData(HIT_ROLE, h)
                item.setToolTip(h.get("description", ""))
                self.list.addItem(item)

    def _refilter(self) -> None:
        current = self.list.currentItem().data(HIT_ROLE)["project_id"] if self.list.currentItem() else None
        self.list.clear()
        self._add_items(self.hits)
        for row in range(self.list.count()):
            if self.list.item(row).data(HIT_ROLE)["project_id"] == current:
                self.list.setCurrentRow(row)
        self._update_status()
        if self.list.count() < 12 and self.offset < self.total and not self.loading and self.hits:
            self.fetch_page()

    def _update_status(self) -> None:
        if self.loading and not self.hits:
            return
        shown = self.list.count()
        too_new = sum(1 for h in self.hits if self._too_new(h))
        hidden = len(self.hits) - shown - too_new
        if not self.hits:
            q = self.search.text().strip()
            self.status.setText(f"No {self.plural} match “{q}” for {self.target_text}." if q
                                else f"No {self.plural} found for {self.target_text}.")
        else:
            where = "on CurseForge" if self.kind == "world" else f"for {self.target_text}"
            more = f"{self.total:,} {self.noun if self.total == 1 else self.plural} {where}"
            self.status.setText(more + (f" · {hidden} installed hidden" if hidden else "")
                                + (f" · {too_new} for a newer Minecraft hidden" if too_new else ""))

    def _scrolled(self, value: int) -> None:
        bar = self.list.verticalScrollBar()
        if value >= bar.maximum() - 300 and self.offset < self.total and not self.loading:
            self.fetch_page()

    def _selected(self, current, _previous) -> None:
        if current is not None:
            self.detail.show_hit(current.data(HIT_ROLE))

    # ---- queue + install ------------------------------------------------------------------------
    def toggle_queue(self, pid: str, version: dict | None = None) -> None:
        if self.state_of(pid) == "installed":
            return
        if pid in self.queue:
            del self.queue[pid]
        else:
            self.queue[pid] = version
        self._update_bar()
        self.list.viewport().update()
        self.detail.refresh_state()

    def clear_queue(self) -> None:
        self.queue.clear()
        self._update_bar()
        self.list.viewport().update()
        self.detail.refresh_state()

    def _update_bar(self, message: str | None = None) -> None:
        n = len(self.queue)
        if message:
            self.queue_label.setText(message)
            self.queue_hint.setText(" ")
        elif n:
            names = ", ".join(self.titles.get(pid, pid) for pid in list(self.queue)[:3])
            extra = f" and {n - 3} more" if n > 3 else ""
            self.queue_label.setText(f"{self._count(n)} queued: {names}{extra}")
            self.queue_hint.setText(
                "Anything they require is added automatically." if self.kind == "mod" else
                "Minecraft updates a world from an older version when you open it." if self.kind == "world" else
                f"{'It goes' if n == 1 else 'They go'} in this instance's {packlib.KINDS[self.kind].folder} folder.")
        else:
            self.queue_label.setText(f"Click + Add on any {self.noun} to queue it.")
            self.queue_hint.setText(f"Click a {self.noun} to see its details and pick a version.")
        self.install_btn.setText(f"Install {self._count(n)}" if n else "Install")
        self.install_btn.setEnabled(bool(n))
        self.clear_btn.setVisible(bool(n))

    def install(self) -> None:
        if not self.queue:
            return
        inst, kind, queue = self.inst, self.kind, dict(self.queue)
        installer = self.app.installer

        def work(progress):
            if kind != "mod":
                return self.app.packs.install(inst, packlib.KINDS[kind], queue, self.titles, progress)
            versions, missing = [], []
            for pid, version in queue.items():
                if version is None:
                    progress(f"Finding the best build of {self.titles.get(pid, pid)}…")
                    version = installer.resolve_project(inst, pid)
                if version:
                    versions.append(version)
                else:
                    missing.append(self.titles.get(pid, pid))
            report = installer.install_versions(inst, versions, progress)
            report.failed.extend(f"{name}: no build for {inst.summary}" for name in missing)
            return report

        def done(report):
            self.install_btn.setEnabled(True)
            if kind == "mod":
                self.changed = True
            else:
                self.packs_changed = True
            self.queues[kind].clear()
            if kind == self.kind:
                self._update_bar(f"✓ Installed {len(report.installed)}: {', '.join(report.installed)}"
                                 if report.installed else None)
            if report.installed:
                self.app.notify("installs", f"Installed {len(report.installed)} "
                                f"{self.noun if len(report.installed) == 1 else self.plural}", inst.name)
            if report.failed or report.missing_deps:
                QMessageBox.warning(self, "Craftd", report.summary())
            if report.manual:
                from .manualdl import offer

                def added(_item):
                    if kind == "mod":
                        self.changed = True
                    else:
                        self.packs_changed = True
                    self._load_installed(kind)
                offer(self, report.manual, on_added=added)
            self._load_installed(kind)
            self.detail.refresh_state()

        def failed(msg):
            self.install_btn.setEnabled(True)
            QMessageBox.warning(self, "Craftd", msg)

        self.install_btn.setEnabled(False)
        def progress(text: str) -> None:
            self.queue_label.setText(text)
            self.queue_hint.setText(" ")

        self.runner.run(work, on_done=done, on_error=failed, progress=progress)


BrowseDialog = BrowseModsDialog  # it browses more than mods now
