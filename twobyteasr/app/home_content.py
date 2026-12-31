"""内容与术语 on the home page: what the tiles show and what a click does to the batch (2026-12-20).

A tile stands for one content name and its glossary. Its state is the window's own: the content name in
``game_box`` and the glossaries of this batch (``_enabled_glossary_ids``); nothing is kept twice. How many
words a glossary has is read after the page stands, for the shown tiles only, and kept until it changes;
the term library page counts the same way (``library_words``), so both write one number.
"""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text
from .home_content_tiles import ContentEntry, ContentPicker, ContentTiles
from .home_paint import LinkButton


log = logging.getLogger(__name__)


class HomeContent(QObject):
    counted = Signal(int, object)               # generation, {identity: words} (from the counting thread)

    def __init__(self, window, tiles: ContentTiles):
        super().__init__(window)
        self.window, self.tiles = window, tiles
        self.history: list[str] = []
        self._catalog: dict[str, str] = {}      # identity -> name
        self._counts: dict[str, int] = {}       # identity -> its words when last counted
        self._current: set[str] = set()         # counted since the glossaries last changed
        self._seen = False                      # Home has stood once
        self._generation = 0                    # a count from before the last change is not written
        self._worker: threading.Thread | None = None
        self.counted.connect(self._count_done)
        self._counting = QTimer(self)
        self._counting.setSingleShot(True)
        self._counting.setInterval(0)
        self._counting.timeout.connect(self._count)
        self._picker = None
        # 选择多个词库: in the list's foot, and kept by the window for whoever asks for it.
        self.many = LinkButton("", ink=lambda home: home.accent_text)
        bind_text(self.many, "一次选多个词库…")
        install_themed_icon(self.many, "fa5s.tasks")
        self.many.clicked.connect(self._choose_many)
        tiles.toggled.connect(self.toggle)
        tiles.more_requested.connect(self.open_picker)

    # ---- what there is ------------------------------------------------------------
    def _identity(self, name: str) -> str:
        legacy = self.window.legacy
        resolve = getattr(legacy, "resolve_glossary_identity", None)
        return str((resolve(name) if callable(resolve) else "") or legacy.runtime_game_identity(name) or name)

    def reload(self) -> None:
        """The glossaries or the names used before changed."""
        legacy = self.window.legacy
        rows = getattr(legacy, "glossary_catalog", lambda: [])() or []
        self._catalog = {str(row["id"]): str(row.get("name") or row["id"]) for row in rows if row.get("id")}
        self._current.clear()                   # the old numbers stay until the new ones are there
        self._generation += 1
        try:
            self.history = [str(name) for name in legacy.load_runtime_game_history() if str(name).strip()]
        except (OSError, ValueError, TypeError, AttributeError):
            self.history = []
        self.refresh()

    def entries(self) -> list[ContentEntry]:
        """This batch's first, then the names used lately, then every other glossary."""
        window = self.window
        enabled = list(window._enabled_glossary_ids())
        current = window.legacy.canonicalize_runtime_game_name(window.game_box.currentText()).strip()
        found: dict[str, str] = {}
        if current:
            found[self._identity(current)] = current
        chosen = {*found, *enabled}
        for identity in enabled:
            found.setdefault(identity, self._catalog.get(identity) or window._glossary_display_name(identity))
        for name in self.history:
            found.setdefault(self._identity(name), name)
        for identity, name in self._catalog.items():
            found.setdefault(identity, name)
        return [ContentEntry(identity, name, self._words(identity), identity in chosen) for identity, name in found.items()]

    def _words(self, identity: str) -> int | None:
        if identity not in self._catalog:
            return -1
        return self._counts.get(identity)

    def _uncounted(self) -> str | None:
        return next((identity for identity in self.tiles.order
                     if identity in self._catalog and identity not in self._current), None)

    def refresh(self) -> None:
        entries = self.entries()
        self.tiles.show_entries(entries, applied=self.window.terms.isChecked())
        if self._uncounted() is not None:
            # Behind another page: a moment after the last change, so that Home is right when it comes back.
            self._counting.start(0 if self.tiles.isVisible() else 400)

    def _count(self) -> None:
        """All glossaries that need it, on a thread of their own; the tiles change once, when they are counted.

        2026-12-23: this ran on the window's thread right after Home's first frame. The first count loads the
        glossary's modules and reads every list that came with the program: 0.3 s in which nothing answered."""
        if not self._seen:
            if not self.tiles.isVisible():
                self._counting.start(400)       # the page is still being built
                return
            self._seen = True
        if self._worker is not None:
            return                              # its end looks again
        if self.window.__dict__.get("_startup_building"):
            self._counting.start(150)           # Home's first frame comes first
            return
        wanted = {identity: self._catalog[identity] for identity in self.tiles.order
                  if identity in self._catalog and identity not in self._current}
        if not wanted:
            self.refresh()
            return
        self._worker = threading.Thread(
            target=self._count_words, name="home-word-count", daemon=True,
            args=(self._generation, self.window.legacy, wanted,
                  getattr(self.window.term_library_page, "library", None) is not None))
        self._worker.start()

    def _count_words(self, generation: int, legacy, wanted: dict[str, str], page_built: bool) -> None:
        found: dict[str, int | None] = dict.fromkeys(wanted)
        for attempt in (0, 1):
            for identity in [identity for identity, count in found.items() if count is None]:
                try:
                    from ..glossary.library_words import words_in_library
                    found[identity] = words_in_library(legacy, wanted[identity], identity, page_built=page_built)
                except Exception as error:  # noqa: BLE001 - an unreadable list leaves its own tile without a number
                    if attempt:
                        log.warning("the words of a glossary could not be counted: %s", error)
            if attempt or None not in found.values():
                break
            # Just after the start the recognition modules load on a thread too; two of them import each
            # other, and whoever comes second meets a half-loaded one. A moment later they are there.
            time.sleep(1.5)
        try:
            self.counted.emit(generation, found)
        except RuntimeError:
            pass                                # the window has gone

    def _count_done(self, generation: int, found: dict) -> None:
        self._worker = None
        if generation == self._generation:
            self._counts.update({identity: count for identity, count in found.items() if count is not None})
            self._current.update(found)
            self.refresh()
        elif self._uncounted() is not None:
            self._counting.start(0)

    # ---- what a click does -----------------------------------------------------------
    def toggle(self, entry: ContentEntry) -> None:
        if entry.chosen:
            self.drop(entry.identity)
        else:
            self.use(entry.identity, entry.name)

    def use(self, identity: str, name: str) -> None:
        """This batch is about ``name``; its glossary joins the ones already chosen."""
        window = self.window
        window._pick_recent_content(name)
        window._content_chosen()
        identity = identity or self._identity(name)
        enabled = list(window._enabled_glossary_ids())
        if identity in self._catalog and identity not in enabled:
            window.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})["enabled_glossary_ids"] = [*enabled, identity]
            window._save_glossary_settings()
        self.refresh()

    def drop(self, identity: str) -> None:
        """No longer part of this batch. When it was the content's own name, the batch is general again."""
        window = self.window
        current = window.game_box.currentText().strip()
        if current and self._identity(window.legacy.canonicalize_runtime_game_name(current)) == identity:
            window.game_box.setCurrentIndex(-1)
            window.game_box.setEditText("")
        window._remove_glossary(identity)
        self.refresh()

    def open_picker(self) -> None:
        if self._picker is None:
            self._picker = ContentPicker(self.window, footer=self.many)
            self._picker.picked.connect(self.use)
        self._picker.open_at(self.tiles.more, self.entries())

    def _choose_many(self) -> None:
        if self._picker is not None:
            self._picker.hide()
        self.window._pick_glossaries()


__all__ = ["HomeContent"]
