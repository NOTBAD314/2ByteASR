"""The pictures on the 字幕工作台 card: recent projects, the user's own pictures, or both in turn (2026-12-21).

User: the cover there is mostly a decoration; it may show more than one project, pictures of one's own, and
change by itself now and then. The way in are the two buttons under it.

``Showcase`` decides what the cover (``home_studio_entry.RecentProjectHero``) and the row of small ones under
it (``RecentProjectList``) show. The choice and bounded copies of the pictures lie in
``<user data>/appearance/showcase``: the user's files may be moved or deleted afterwards.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QImage, QImageReader
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

from ..i18n import tr

PROJECTS, PICTURES, BOTH = "projects", "pictures", "both"
EVERY = (0, 8, 15, 30, 60, 300)     # seconds; 0: it stays
LONG_EDGE = 1600                    # the copies kept of one's own pictures
MOST_PROJECTS, MOST_PICTURES = 8, 24


@dataclass(frozen=True)
class ShowcaseChoice:
    show: str = PROJECTS
    every: int = 15
    pictures: tuple[str, ...] = ()      # file names in ``folder()``


# ---- files ---------------------------------------------------------------------
def folder() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / "appearance" / "showcase"


def load() -> ShowcaseChoice:
    """The saved choice; a file nobody can read is the same as none."""
    try:
        raw = json.loads((folder() / "showcase.json").read_text("utf-8"))
        pictures = tuple(Path(str(name)).name for name in raw.get("pictures", ()))
        pictures = tuple(name for name in dict.fromkeys(pictures) if (folder() / name).is_file())[:MOST_PICTURES]
        show = raw.get("show") if raw.get("show") in (PROJECTS, PICTURES, BOTH) else PROJECTS
        every = raw.get("every") if raw.get("every") in EVERY else ShowcaseChoice.every
        return ShowcaseChoice(show if pictures else PROJECTS, every, pictures)
    except (OSError, ValueError, TypeError, AttributeError):
        return ShowcaseChoice()


def save(choice: ShowcaseChoice) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    target = folder() / "showcase.json"
    part = target.with_suffix(".part")
    part.write_text(json.dumps({"version": 1, **asdict(choice)}, ensure_ascii=False, indent=1), "utf-8", newline="\n")
    os.replace(part, target)


def keep_picture(source: Path) -> str:
    """Copy ``source``, upright and at most ``LONG_EDGE`` long; the copy's name. ValueError: not a picture."""
    from ..design.picture_theme import _flat
    reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > LONG_EDGE:
        reader.setScaledSize(size.scaled(QSize(LONG_EDGE, LONG_EDGE), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    folder().mkdir(parents=True, exist_ok=True)
    part = folder() / f"taking-{threading.get_ident()}.part"
    if not _flat(image).save(str(part), "JPG", 90):
        raise OSError(str(part))
    name = f"own-{hashlib.sha1(part.read_bytes()).hexdigest()[:12]}.jpg"
    os.replace(part, folder() / name)
    return name


def drop_unused(choice: ShowcaseChoice) -> None:
    for path in folder().glob("own-*.jpg"):
        if path.name not in choice.pictures:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass        # still being read; the next change takes it away


# ---- what is shown ------------------------------------------------------------------
def _same(one: dict, other: dict) -> bool:
    return (one.get("picture"), one.get("path")) == (other.get("picture"), other.get("path"))


class Showcase(QObject):
    """Hands the slides to the cover and its row, changes them by itself, and owns the menu behind 换图片."""

    _read = Signal(object)          # {name: QImage} from the worker
    _taken = Signal(object, int)    # names of the copies made, how many could not be read

    def __init__(self, hero, row, parent=None):
        super().__init__(parent or hero)
        self.hero, self.row = hero, row
        self.choice = load()
        self.entries: list[dict] = []
        self.slides: list[dict] = []
        self.index = 0
        self._images: dict[str, QImage] = {}
        self._menu = None
        self._turn = QTimer(self)
        self._turn.timeout.connect(self._by_itself)
        self._read.connect(self._pictures_read)
        self._taken.connect(self._pictures_taken)
        hero.change_button.clicked.connect(self.open_menu)
        row.preview_requested.connect(self._point_at)
        for part in (hero, row):
            part.installEventFilter(self)
        self._keep_time()
        self._read_pictures()

    # ---- slides
    def set_entries(self, entries) -> None:
        """The recent projects, the last one first (``recent_studio_entries``)."""
        newest = entries[0].get("path") if entries else None
        fresh = bool(self.entries) and newest != self.entries[0].get("path")
        self.entries = [dict(entry) for entry in entries[:MOST_PROJECTS]]
        self._make_slides(first=fresh and self.choice.show != PICTURES)

    def _make_slides(self, first: bool = False) -> None:
        """``first``: begin again with the first one, else stay on the one that is shown."""
        shown = self.slides[self.index] if self.index < len(self.slides) else {}
        own = [{"picture": name, "path": "", "name": "", "cover_image": self._images.get(name)}
               for name in self.choice.pictures] if self.choice.show != PROJECTS else []
        projects = self.entries if self.choice.show != PICTURES or not own else []
        self.slides = [*own, *projects]
        self.index = 0 if first else next((at for at, slide in enumerate(self.slides) if shown and _same(slide, shown)), 0)
        self.row.set_entries(self.slides)
        self._show(fade=False)

    def _show(self, *, fade: bool) -> None:
        slide = self.slides[self.index] if self.slides else None
        self.hero.set_entry(slide, fade=fade)
        self.row.set_current(self.index if self.slides else -1)

    def go_to(self, index: int) -> None:
        if self.slides and index % len(self.slides) != self.index:
            self.index = index % len(self.slides)
            self._show(fade=True)
            self._keep_time()

    def _point_at(self, index: int) -> None:
        """The pointer is over a small one: the cover shows it and stays with it until the next change."""
        if index >= 0:
            self.go_to(index)

    # ---- by itself
    def _keep_time(self) -> None:
        self._turn.stop()
        if self.choice.every:
            self._turn.start(self.choice.every * 1000)

    def _by_itself(self) -> None:
        """Nobody is looking (another page, another window), or the pointer is on it: it waits."""
        hero = self.hero
        window = hero.window()
        if (len(self.slides) < 2 or not hero.isVisible() or not window.isActiveWindow() or window.isMinimized()
                or self._menu is not None or hero.underMouse() or self.row.underMouse()):
            return
        self.go_to(self.index + 1)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Leave:
            self._keep_time()       # a whole turn after the pointer left
        return False

    # ---- one's own pictures
    def _read_pictures(self) -> None:
        missing = [name for name in self.choice.pictures if name not in self._images]
        if not missing:
            return
        root = folder()

        def work():
            images = {name: QImage(str(root / name)) for name in missing}
            try:
                self._read.emit(images)
            except RuntimeError:
                pass        # the window is gone
        threading.Thread(target=work, daemon=True, name="home-showcase-read").start()

    def _pictures_read(self, images) -> None:
        self._images.update(images)
        self._make_slides()

    def add_pictures(self, paths) -> None:
        """Copy them in the background, then show them."""
        wanted = [Path(path) for path in paths][:MOST_PICTURES]
        if not wanted:
            return

        def work():
            names, failed = [], 0
            for path in wanted:
                try:
                    names.append(keep_picture(path))
                except (OSError, ValueError):
                    failed += 1
            try:
                self._taken.emit(names, failed)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="home-showcase-take").start()

    def _pictures_taken(self, names, failed: int) -> None:
        if names:
            pictures = tuple(dict.fromkeys((*names, *self.choice.pictures)))[:MOST_PICTURES]
            self._keep(replace(self.choice, pictures=pictures, show=BOTH if self.choice.show == BOTH else PICTURES))
            self._read_pictures()
            self._make_slides(first=True)
        if failed:
            QMessageBox.warning(self.hero.window(), tr("换图片"),
                                tr("有 {count} 张图片打不开，换成 PNG、JPG 或 WebP 再试试。", count=failed))

    def remove_picture(self, name: str) -> None:
        pictures = tuple(one for one in self.choice.pictures if one != name)
        self._keep(replace(self.choice, pictures=pictures, show=self.choice.show if pictures else PROJECTS))
        self._images.pop(name, None)
        self._make_slides()

    def _keep(self, choice: ShowcaseChoice) -> None:
        self.choice = choice
        try:
            save(choice)
            drop_unused(choice)
        except OSError:
            QMessageBox.warning(self.hero.window(), tr("换图片"), tr("这个选择没能存下来，请看看磁盘空间够不够。"))
        self._keep_time()

    # ---- the menu
    def set_show(self, show: str) -> None:
        self._keep(replace(self.choice, show=show))
        self._make_slides(first=True)

    def set_every(self, seconds: int) -> None:
        self._keep(replace(self.choice, every=seconds))

    def _ask_for_pictures(self) -> None:
        paths, _kind = QFileDialog.getOpenFileNames(
            self.hero.window(), str(tr("选图片")), "", str(tr("图片")) + " (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)")
        self.add_pictures(paths)

    def menu(self) -> QMenu:
        menu = QMenu(self.hero)
        menu.addAction(tr("放自己的图片…")).triggered.connect(self._ask_for_pictures)
        slide = self.slides[self.index] if self.slides else {}
        if slide.get("picture"):
            menu.addAction(tr("去掉这张图片")).triggered.connect(
                lambda _checked=False, name=slide["picture"]: self.remove_picture(name))
        menu.addSeparator()
        shows = QActionGroup(menu)
        for show, text in ((PROJECTS, "放最近的工程"), (PICTURES, "放我的图片"), (BOTH, "两样轮着放")):
            action = shows.addAction(menu.addAction(tr(text)))
            action.setCheckable(True)
            action.setChecked(show == self.choice.show)
            action.setEnabled(show == PROJECTS or bool(self.choice.pictures))
            action.triggered.connect(lambda _checked=False, wanted=show: self.set_show(wanted))
        menu.addSeparator()
        times = QActionGroup(menu)
        for seconds in EVERY:
            text = (tr("不自动换") if not seconds else tr("每 {count} 秒换一张", count=seconds) if seconds < 60
                    else tr("每 {count} 分钟换一张", count=seconds // 60))
            action = times.addAction(menu.addAction(text))
            action.setCheckable(True)
            action.setChecked(seconds == self.choice.every)
            action.triggered.connect(lambda _checked=False, wanted=seconds: self.set_every(wanted))
        return menu

    def open_menu(self) -> None:
        button = self.hero.change_button
        self._menu = menu = self.menu()
        try:
            menu.exec(button.mapToGlobal(QPoint(button.width() - menu.sizeHint().width(), button.height() + 4)))
        finally:
            self._menu = None
            menu.deleteLater()


__all__ = ["BOTH", "EVERY", "PICTURES", "PROJECTS", "Showcase", "ShowcaseChoice", "keep_picture", "load", "save"]
