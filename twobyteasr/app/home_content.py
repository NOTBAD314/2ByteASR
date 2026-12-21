"""内容与术语 on the home page: what the tiles show and what a click does to the batch (2026-12-20).

A tile stands for one content name and its glossary. Its state is the window's own: the content name in
``game_box`` and the glossaries of this batch (``_enabled_glossary_ids``); nothing is kept twice. How many
words a glossary has is read after the page stands, for the shown tiles only, and kept until it changes;
the term library page counts the same way (``library_words``), so both write one number.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer

from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text
from .home_content_tiles import ContentEntry, ContentPicker, ContentTiles
from .home_paint import LinkButton


class HomeContent(QObject):
    def __init__(self, window, tiles: ContentTiles):
        super().__init__(window)
        self.window, self.tiles = window, tiles
        self.history: list[str] = []
        self._catalog: dict[str, str] = {}      # identity -> name
        self._counts: dict[str, int] = {}       # identity -> its words when last counted
        self._current: set[str] = set()         # counted since the glossaries last changed
        self._seen = False                      # Home has stood once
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
        """One glossary per turn of the event loop; the tiles change once, when all are counted."""
        if not self._seen:
            if not self.tiles.isVisible():
                self._counting.start(400)       # the page is still being built
                return
            self._seen = True
        identity = self._uncounted()
        if identity is None:
            self.refresh()
            return
        from ..glossary.library_words import words_in_library
        self._counts[identity] = words_in_library(
            self.window.legacy, self._catalog[identity], identity,
            page_built=getattr(self.window.term_library_page, "library", None) is not None)
        self._current.add(identity)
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
