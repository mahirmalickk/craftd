"""The guide (1.8.0): a short tour of Craftd that lights up one part of the window at a time.

Two parts: Getting started (4 steps), and Your first instance (5 steps), which needs an instance to point at. It runs
in all three layouts; each step finds its part of the window in the layout you use. Start it again from
Settings → Guide."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme
from .cover import Cover

PARTS = {"start": "Getting started", "first": "Your first instance"}
# Settings → Guide: (step, name, what it shows)
TOPICS = [("signin", "Sign in", "Your Microsoft account"), ("settings", "Settings", "Theme, layout, skins and memory"),
          ("add", "Add an instance", "New, modpacks and importing"),
          ("instances", "Your instances", "Selecting, right-click and icons"),
          ("play", "Play", "Launch, the gear and the folder"), ("tabs", "The tabs", "Mods, packs, worlds and logs"),
          ("mods", "Mods", "Adding, updating and turning off"),
          ("carry", "Carry Over", "Bringing mods to a new version")]


@dataclass
class GuideStep:
    key: str
    part: str  # "start" or "first"
    title: str
    text: str
    spots: Callable[[], list]  # the widgets (or rectangles in the window) to light up
    prepare: Callable[[], None] = lambda: None  # show the page or tab it points at
    numbered: bool = False  # 1, 2, 3 on the spots, instead of a line from the card
    logo: bool = False


def rect_in(win, w) -> QRect:
    """A widget's place in the window (or a rectangle that already is one)."""
    return w if isinstance(w, QRect) else QRect(w.mapTo(win, QPoint(0, 0)), w.size())


def together(win, *widgets) -> QRect:
    out = QRect()
    for w in widgets:
        if isinstance(w, QRect) or (w is not None and w.isVisibleTo(win)):
            out = out.united(rect_in(win, w))
    return out


def _button(root: QWidget, text: str) -> QPushButton | None:
    return next((b for b in root.findChildren(QPushButton) if b.text().replace("&&", "&").strip() == text), None)


def _tiles(win) -> QRect:
    """The instances that are on screen."""
    grid = win.list
    view = grid.viewport().rect()
    out = QRect()
    for n in range(grid.count()):
        out = out.united(grid.visualItemRect(grid.item(n)).intersected(view))
    out = out if out.isValid() and not out.isEmpty() else view
    return QRect(grid.viewport().mapTo(win, out.topLeft()), out.size())


def _tab(win, *tabs) -> QRect:
    """These tabs' names in the tab bar (all of them when none are given)."""
    bar = win.tabs.tabBar()
    which = [win.tabs.indexOf(t) for t in tabs] if tabs else range(bar.count())
    out = QRect()
    for n in which:
        out = out.united(bar.tabRect(n).intersected(bar.rect()))
    return QRect(bar.mapTo(win, out.topLeft()), out.size())


def build_steps(win) -> list[GuideStep]:
    """The nine steps, for the layout in use. The second part is left out while there are no instances."""
    layout, shell = win.shell.name, win.shell
    acc = win.app.accounts.active()
    rail, classic = layout == "rail", layout == "classic"
    account = lambda: [shell.buttons["account"] if rail else win.account_btn]  # noqa: E731
    settings = lambda: [shell.buttons["settings"] if rail else win.settings_btn]  # noqa: E731

    def add():
        if rail:
            return [shell.buttons["browse"], together(win, shell.buttons["new"], shell.buttons["import"])]
        root = win.centralWidget()
        return [together(win, *(_button(root, t) for t in ("+ New Instance", "Browse Modpacks", "Import from")))]

    out = [
        GuideStep("look", "start", "A quick look around",
                  "Each step lights up one part of Craftd. Use the buttons or the arrow keys, and press Esc to stop. You "
                  "can open this guide again from Settings → Guide.", lambda: [], logo=True),
        GuideStep("signin", "start", "Your account" if acc else "Sign in",
                  f"You're signed in as {acc.name}. Click here to add or switch accounts." if acc else
                  "Sign in here with the Microsoft account that owns Minecraft: Java Edition. You need it to play.",
                  account),
        GuideStep("settings", "start", "Settings",
                  "Change the theme, text size, skins and memory here. You can also switch between three layouts: "
                  "Craftd, Classic and Rail.", settings),
        GuideStep("add", "start", "Add an instance",
                  "An instance is its own copy of Minecraft. " + (
                      "The magnifying glass finds ready-made modpacks, the plus makes a fresh instance, and the arrow "
                      "brings yours in from Prism, MultiMC, CurseForge and more." if rail else
                      "New Instance starts fresh, Browse Modpacks finds ready-made packs, and Import from brings yours "
                      "in from Prism, MultiMC, CurseForge and more."), add),
    ]
    if not win.instances:
        return out

    def page(tab=None):  # an instance's own page (Classic keeps its tabs in a window of their own)
        if not classic:
            shell.focus_tabs(tab)

    grid = lambda: [_tiles(win)]  # noqa: E731
    if classic:
        edit, own, carry = shell.actions[0], shell.actions[1], shell.actions[2]
        play = GuideStep("play", "first", "Play",
                         "Launch starts the selected instance. Edit Instance opens everything inside it, and Instance "
                         "Settings changes its memory, Java and window size.", lambda: [together(win, win.launch_btn, edit, own)])
        tabs = GuideStep("tabs", "first", "Everything inside it",
                         "Edit Instance opens a window with its mods, resource packs and shaders, worlds and servers, "
                         "screenshots and notes. If the game crashes, look in Crash Help.", lambda: [edit])
        mods = GuideStep("mods", "first", "Mods",
                         "Edit Instance opens on the Mods tab. Add Mods searches for mods, and Check for Updates finds "
                         "newer versions. In the list, the switch turns a mod off and the trash can deletes it.",
                         lambda: [edit])
        over = GuideStep("carry", "first", "Carry Over",
                         "Moving to a newer Minecraft? Select your new instance and press Carry Over. Pick your old "
                         "instance there, and Craftd finds the mods that work in the new one and brings them over.",
                         lambda: [carry])
    else:
        source = "Modrinth and CurseForge" if getattr(win.app.client, "has_curseforge", False) else "Modrinth"
        m = win.mods_tab
        c = win.carry_tab

        def mods_spots():
            return [together(win, m.add_btn, m.file_btn, _button(m, "Check for Updates"))]

        def carry_spots():
            spots = [_tab(win, c)]
            if c.source.isVisibleTo(win) and c.source.isEnabled():
                spots += [c.source, c.carry_btn]
            return spots

        play = GuideStep("play", "first", "Play",
                         "Launch starts the selected instance. The gear changes its memory, Java and window size. Open "
                         "Folder shows its files.",
                         lambda: [together(win, win.launch_btn, win.inst_settings_btn, win.folder_btn)], page)
        tabs = GuideStep("tabs", "first", "Everything inside it",
                         "These tabs hold its mods, resource packs and shaders, worlds and servers, screenshots and "
                         "notes. If the game crashes, look in Logs.", lambda: [_tab(win)],
                         lambda: page(win.mods_tab))
        mods = GuideStep("mods", "first", "Mods",
                         f"Add Mods searches {source}. Check for Updates finds newer versions. In the list, the switch "
                         "turns a mod off and the trash can deletes it.", mods_spots, lambda: page(win.mods_tab))
        can = win.current() is not None and win.current().loader != "vanilla" and len(win.instances) > 1
        over = GuideStep("carry", "first", "Carry Over",
                         "Moving to a newer Minecraft? Select your new instance and open this tab"
                         + (" (1). Pick your old instance (2). Craftd finds the mods that work here, and this button "
                            "brings them over (3)." if can else ". Pick your old instance there, and Craftd finds the "
                            "mods that work in the new one and brings them over."),
                         carry_spots, lambda: page(win.carry_tab), numbered=can)
    out += [GuideStep("instances", "first", "Your instances",
                      "Each one has its own Minecraft version, mods and worlds. Click one to select it. Right-click it "
                      "for more, like Copy Instance or changing its icon.", grid, shell.show_instances),
            play, tabs, mods, over]
    return out


class Card(QFrame):
    """The guide's own box: what the lit-up part does, how far you are, and the buttons."""

    PAD = 20

    def __init__(self, guide: "Guide"):
        super().__init__(guide)
        self.setObjectName("GuideCard")
        self.logo = QLabel()
        self.where = QLabel()
        self.where.setObjectName("GuideWhere")
        self.title = QLabel()
        self.title.setObjectName("DialogTitle")
        self.text = QLabel()
        for label in (self.where, self.title, self.text):
            label.setWordWrap(True)
        self.dots = Dots()
        self.stop = QPushButton("Skip Guide")
        self.stop.clicked.connect(guide.finish)
        self.back = QPushButton("Back")
        self.back.clicked.connect(guide.previous)
        self.next = QPushButton("Next")
        self.next.setProperty("primary", True)
        self.next.clicked.connect(guide.forward)
        for b in (self.stop, self.back, self.next):
            b.setAutoDefault(True)
        row = QHBoxLayout()
        row.addWidget(self.stop)
        row.addStretch(1)
        row.addWidget(self.back)
        row.addWidget(self.next)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(self.PAD, self.PAD - 2, self.PAD, self.PAD - 2)
        self.lay.setSpacing(12)
        for w in (self.logo, self.where, self.title, self.text, self.dots):
            self.lay.addWidget(w)
        self.lay.addLayout(row)

    def fit(self, room: QRect) -> None:
        """Wide enough to read well, and tall enough for every wrapped line."""
        width = min(440 if theme.px("base") <= 18 else 620, room.width())
        self.lay.invalidate()
        self.lay.activate()
        self.resize(width, max(self.lay.totalHeightForWidth(width), self.lay.totalMinimumSize().height()))


class Dots(QWidget):
    """How far along: a small square per step."""

    def __init__(self):
        super().__init__()
        self.done, self.total = 0, 0
        self.setFixedHeight(10)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        for n in range(self.total):
            p.fillRect(n * 18, 1, 10, 8, QColor(theme.color("accent" if n < self.done else "scroll")))
        p.end()


class Guide(Cover):
    MARGIN = 6  # around a lit-up part
    GAP = 44  # between it and the card

    def __init__(self, win, only: str | None = None, start: str | None = None):
        """`only`: just that step (Settings → Guide → Show Me). `start`: "first" for the second part."""
        super().__init__(win)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.only = only
        self.was = (win._current_id, win.tabs.currentWidget(), getattr(win.shell, "page", None))
        if win.instances and only not in ("signin", "settings", "add"):
            self._pick_instance()
        self.steps = build_steps(win)
        if only:
            self.steps = [s for s in self.steps if s.key == only]
        elif start:
            self.steps = [s for s in self.steps if s.part == start]
        self.at = 0
        self.spots: list[QRect] = []
        self.card = Card(self)
        self._settle = QTimer(self, singleShot=True, interval=0)
        self._settle.timeout.connect(self.place)

    def _pick_instance(self) -> None:
        """The second part shows mods and Carry Over: point at an instance that has them, if there is one."""
        win = self.win
        now = win.current()
        if now is None or now.loader == "vanilla":
            modded = next((i for i in win.instances if i.loader != "vanilla"), None)
            if modded is not None:
                win.refresh_instances(select_id=modded.id)

    @property
    def step(self) -> GuideStep:
        return self.steps[self.at]

    def open(self) -> None:
        if not self.steps:
            self.leave()
            return
        super().open()
        self.show_step(0)

    # ---- moving ----------------------------------------------------------------------------------------------
    def show_step(self, n: int) -> None:
        self.at = n
        step, card = self.step, self.card
        step.prepare()
        self.raise_()
        part = [s for s in self.steps if s.part == step.part]
        card.logo.setVisible(step.logo)
        if step.logo:
            card.logo.setPixmap(theme.logo_pixmap(64))
        card.where.setText(f"{PARTS[step.part]} · {part.index(step) + 1} of {len(part)}")
        card.where.setVisible(not self.only)
        card.title.setText(step.title)
        card.text.setText(step.text)
        card.dots.done, card.dots.total = n + 1, len(self.steps)
        card.dots.setVisible(len(self.steps) > 1)
        last = n == len(self.steps) - 1
        card.next.setText("Done" if last else "Next")
        card.back.setVisible(n > 0)
        card.stop.setVisible(not last)
        card.dots.update()
        card.show()
        self.place()
        self._settle.start()  # a page that was just shown gets its final size a moment later
        card.next.setFocus()

    def forward(self) -> None:
        if self.at + 1 < len(self.steps):
            self.show_step(self.at + 1)
        else:
            self.finish()

    def previous(self) -> None:
        if self.at > 0:
            self.show_step(self.at - 1)

    def finish(self) -> None:
        win = self.win
        s = win.app.settings
        if not self.only:  # the second half waits until there's an instance to show
            s.guide = "done" if win.instances else "started"
            win.save_settings()
        self.leave()
        inst, tab, page = self.was  # back to what you were looking at
        if inst and win._current_id != inst:
            win.refresh_instances(select_id=inst)
        win.tabs.setCurrentWidget(tab)
        if page and hasattr(win.shell, "show_page"):
            win.shell.show_page(page)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.finish()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.forward()
        elif key == Qt.Key.Key_Left:
            self.previous()
        event.accept()

    # ---- where things go ---------------------------------------------------------------------------------------
    def place(self) -> None:
        """Find the lit-up parts again (the window may have been resized) and put the card beside them."""
        inside = self.rect().adjusted(3, 3, -3, -3)
        found = [rect_in(self.win, w) for w in self.step.spots()]
        self.spots = [r.adjusted(-self.MARGIN, -self.MARGIN, self.MARGIN, self.MARGIN).intersected(inside)
                      for r in found if r.width() > 0 and r.height() > 0]
        self.card.fit(self.rect().adjusted(16, 16, -16, -16))
        self.card.move(self._beside())
        self.update()

    def _beside(self) -> QPoint:
        room = self.rect().adjusted(16, 16, -16, -16)
        w, h = self.card.width(), self.card.height()
        if not self.spots:
            return QPoint((self.width() - w) // 2, max(room.top(), (self.height() - h) // 2))
        first, everything = self.spots[0], QRect()
        for r in self.spots:
            everything = everything.united(r)
        near = everything if self.step.numbered else first

        def clamp(x, y):
            return QPoint(max(room.left(), min(x, room.right() - w + 1)), max(room.top(), min(y, room.bottom() - h + 1)))

        cx, cy = near.center().x() - w // 2, near.center().y() - h // 2
        tries = []
        for r in (near, first):
            beside = [clamp(r.right() + self.GAP, cy), clamp(r.left() - self.GAP - w, cy)]
            below = [clamp(cx, r.bottom() + self.GAP)]
            wide_on_top = r.width() > 120 and r.center().y() < self.height() // 4  # tabs, a row of buttons
            tries += [*below, *beside] if wide_on_top else [*beside, *below]
            tries += [clamp(cx, r.top() - self.GAP - h)]
        tries += [clamp(x, y) for x in (room.left(), cx, room.right()) for y in (room.top(), cy, room.bottom())]

        def covered(at: QPoint) -> int:
            card = QRect(at, self.card.size())
            total = 0
            for r in self.spots:
                hit = card.intersected(r)
                total += max(0, hit.width()) * max(0, hit.height())
            return total

        return min(tries, key=covered)  # the first one that covers nothing, or the one that covers the least

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.isVisible():
            self.place()
            self._settle.start()

    # ---- drawing -----------------------------------------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade, holes = QPainterPath(), QPainterPath()
        shade.addRect(QRectF(self.rect()))
        for r in self.spots:
            one = QPainterPath()
            one.addRect(QRectF(r))
            holes = holes.united(one)
        p.fillPath(shade.subtracted(holes), QColor(8, 5, 6, 175))
        green = QColor(theme.PALETTES["dark"]["accent"])  # on the dark shade, in both themes
        p.setPen(QPen(green, 4, j=Qt.PenJoinStyle.MiterJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for r in self.spots:
            p.drawRect(r)
        if self.spots and not self.step.numbered:
            line = self._line(self.card.geometry(), self.spots[0])
            if line:
                p.drawLine(*line)
        if self.step.numbered and len(self.spots) > 1:
            p.setFont(self.font())
            side = max(24, p.fontMetrics().height() + 6)
            for n, r in enumerate(self.spots, 1):
                badge = QRect(r.left() - side // 2, r.top() - side // 2, side, side)
                badge.moveLeft(max(2, badge.left()))
                badge.moveTop(max(2, badge.top()))
                p.fillRect(badge, green)
                p.setPen(QColor(theme.PALETTES["dark"]["on_accent"]))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(n))
        p.end()

    @staticmethod
    def _line(card: QRect, spot: QRect) -> tuple[QPointF, QPointF] | None:
        """From the card's edge straight to the lit-up part (none when they touch)."""
        def between(value, low, high):
            return min(max(value, low), high) if low <= high else (low + high) // 2

        if card.left() > spot.right() or card.right() < spot.left():
            y = between(spot.center().y(), card.top() + 20, card.bottom() - 20)
            x1, x2 = (card.left(), spot.right()) if card.left() > spot.right() else (card.right(), spot.left())
            return QPointF(x1, y), QPointF(x2, between(y, spot.top() + 8, spot.bottom() - 8))
        if card.top() > spot.bottom() or card.bottom() < spot.top():
            x = between(spot.center().x(), card.left() + 24, card.right() - 24)
            y1, y2 = (card.top(), spot.bottom()) if card.top() > spot.bottom() else (card.bottom(), spot.top())
            return QPointF(x, y1), QPointF(between(x, spot.left() + 8, spot.right() - 8), y2)
        return None
