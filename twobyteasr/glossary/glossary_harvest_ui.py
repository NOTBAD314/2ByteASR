"""One opt-in review surface; all background work receives value snapshots, not widgets.

2026-12-10 (user, 「不要 win 自带的」): the window itself moved to ``studio/term_harvest_window.py``
(the product's rounded shell lives in ``app``, which this package may not import). This module keeps
the reading, accepting and dismissing; ``HarvestService`` builds whatever window its factory makes."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QWidget

from .ai_term_distiller import CATEGORIES, Harvest, distill
from .silent_term_harvester import enqueue, settle


_reader = ThreadPoolExecutor(max_workers=2, thread_name_prefix='term-harvest')


def _catalog():
    import subtitle_core as legacy
    return {row['id']: row['name'] for row in legacy.glossary_catalog()}


def _review(store, project_id, allow_ai, cache):
    endpoint = None
    if allow_ai:
        import subtitle_core as legacy
        from ..providers.llm_config import endpoint_from_settings
        try:
            endpoint = endpoint_from_settings(legacy.RUNTIME_SETTINGS, 'polish')
        except (OSError, ValueError, TypeError, RuntimeError):
            endpoint = None
    # 2026-12-10: wait for edits already queued on the evidence writer, so the cards carry the evidence
    # 「收下」 / 「略过」 will be checked against (they failed with 「证据已变化」 when read a moment early).
    settle(store.path)
    result = distill(store.load(strict=True)['candidates'], project_id, endpoint=endpoint, cache=cache)
    return result, _catalog() if result.cards else {}


def accept_cards(store, project_id, selections, catalog=None):
    """Accept harvest cards as the window or the scheme card left them (2026-12-10).

    ``selections`` holds ``(card, destination, category, aliases, term)``. A card the user retyped,
    or one recorded against another glossary than the chosen one, is rewritten first
    (``edit_candidate``); then each destination's cards are accepted in one write. The evidence the
    cards were built from is checked once, before anything changes."""
    available = _catalog() if catalog is None else dict(catalog)
    payload = store.load(strict=True)
    rows = {row['id']: row for row in payload['candidates']}
    wanted = {identity for card, *_rest in selections for identity in card.ids}
    expected = {identity: tokens for card, *_rest in selections for identity, tokens in card.expected}
    store._verify_selection(payload, wanted, project_id, expected)
    groups, errors = defaultdict(list), []
    for card, destination, category, aliases, term in selections:
        if destination not in available or category not in CATEGORIES:
            raise ValueError('请为每个勾选项选择可用词库和类别。')
        term = str(term or card.term).strip()
        aliases = tuple(str(alias or '').strip() for alias in (aliases or card.aliases))
        if not term or len(aliases) != len(card.ids) or not all(aliases):
            raise ValueError('请填写误识写法和规范词。')
        try:
            for identity, alias in zip(card.ids, aliases):
                row = rows.get(identity, {})
                if ((row.get('original_term'), row.get('corrected_term')) != (alias, term)
                        or (row.get('glossary_id') and row.get('glossary_id') != destination)):
                    store.edit_candidate(identity, alias, term, destination)
        except (ValueError, OSError) as exc:
            errors.append(f'{term}：{exc}')
            continue
        groups[destination].append((card, category))
    saved = 0
    for destination, entries in groups.items():
        categories = {identity: category for card, category in entries for identity in card.ids}
        definitions = {identity: card.definition for card, _ in entries for identity in card.ids}
        try:
            saved += store.accept(list(categories), destination, categories=categories, definitions=definitions,
                                  project_id=project_id)
            errors.extend(store.errors)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    names = '、'.join(dict.fromkeys(available.get(destination, destination) for destination in groups))
    message = f'已收进「{names}」{saved} 个。' if saved else '没有收下。'
    return message + (' 未收下：' + '；'.join(dict.fromkeys(errors)) if errors else '')


def dismiss_cards(store, project_id, cards):
    """「略过」 / 「×」: this episode stops offering the cards; no glossary changes."""
    cards, count = tuple(cards), 0
    for card in cards:
        count += store.ignore(list(card.ids), project_id=project_id, expected=dict(card.expected))
    return f'已从本片略过 {len(cards)} 个；没有改动术语库。' if count else '没有可略过的专名。'


class HarvestService(QObject):
    def __init__(self, page, panel_factory=None):
        super().__init__(page)
        self.page = page
        # Builds the review window: (service) -> widget with render(result, catalog), show_notice(text).
        self.panel_factory = panel_factory
        # Called with each finished write's message (the scheme card shows it too).
        self.written_listeners = []
        self.owner = self.badge = self.panel = self.reading = self.writing = None
        # 2026-12-20: the page's 「术语」 button and row (studio.term_strip.TermEntry); ``badge`` is its button.
        self.entry = None
        self.loaded = False      # this project's names have been read at least once
        self.result, self.catalog, self.cache = Harvest(), {}, {}
        self.epoch, self.allow_ai = 0, False
        self.debounce = QTimer(self, singleShot=True, interval=700)
        self.debounce.timeout.connect(self.refresh)
        self.poll = QTimer(self, interval=90)
        self.poll.timeout.connect(self.consume)
        page.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self.sync()
        return False

    def sync(self):
        page = self.page
        # 2026-12-20 (user: 「本片術語也應該在更重要的地方 現在卻很難找到」): the entry was four small
        # characters in the title bar. It is now the 「术语」 button beside the subtitle list's title and a
        # row above the list while names are new; the page builds both and this service fills them in.
        entry = getattr(page, 'term_entry', None)
        if self.entry is None and entry is not None:
            self.entry, self.badge = entry, entry.chip
            entry.open_requested.connect(lambda: self.open_panel())
            self.paint_badge()
        project = getattr(page, 'project', None)
        if self.owner is not project:
            if self.panel is not None:
                self.panel.close(); self.panel.deleteLater(); self.panel = None
            self.owner, self.result, self.catalog, self.cache = project, Harvest(), {}, {}
            self.allow_ai = False
            self.loaded = False
            self.dirty()
            self.paint_badge()

    def paint_badge(self):
        count = len(self.result.cards)
        entry = getattr(self, 'entry', None)
        if entry is not None:
            owner = self.owner
            entry.show_count(count, None if owner is None else str(getattr(owner, 'project_id', '') or ''),
                             settled=self.loaded)
        # 「专名与方案」 shows the same count (2026-12-09) and, since 12-10, the cards themselves.
        panel = getattr(self.page, 'finish_checklist_panel', None)
        follow = getattr(panel, 'update_harvest', None)
        if callable(follow):
            follow(self.result)

    def dirty(self):
        self.epoch += 1
        if self.owner is not None:
            self.debounce.start()

    def set_ai(self, enabled):
        self.allow_ai = enabled
        self.dirty()

    def refresh(self):
        self.sync()
        if self.owner is not None and self.reading is None:
            future = _reader.submit(_review, self.page._learning_store, self.owner.project_id, self.allow_ai, self.cache)
            self.reading = self.epoch, future
            self.poll.start()

    def consume(self):
        self.sync()
        if self.writing and self.writing[1].done():
            owner, future = self.writing; self.writing = None
            if self.owner is owner:
                try:
                    message = str(future.result())
                except Exception as exc:
                    message = '未能完成：' + str(exc)[:160]
                if self.panel is not None:
                    self.panel.show_notice(message)
                    self.panel.setEnabled(True)
                self.dirty()
                for listener in tuple(self.written_listeners):
                    try:
                        listener(message)
                    except Exception:  # noqa: BLE001 - a listener's failure must not stop the re-read
                        import logging
                        logging.getLogger(__name__).exception('harvest write listener failed')
        if self.reading and self.reading[1].done():
            epoch, future = self.reading; self.reading = None
            if epoch != self.epoch:
                if not self.debounce.isActive():
                    self.refresh()
            else:
                try:
                    self.result, self.catalog = future.result()
                    self.loaded = True
                    self.paint_badge()
                    if self.panel is not None:
                        self.panel.render(self.result, self.catalog)
                except Exception as exc:
                    if self.panel is not None:
                        self.panel.show_notice('未能读取本片候选：' + str(exc)[:160])
        if not self.reading and not self.writing:
            self.poll.stop()

    def open_panel(self, focus=None):
        """Show the review window; ``focus`` (a card) is selected in it when given."""
        self.sync()
        if self.owner is None or self.panel_factory is None:
            return
        if self.panel is None:
            self.panel = self.panel_factory(self)
        self.panel.render(self.result, self.catalog)
        if focus is not None and callable(getattr(self.panel, 'select_card', None)):
            self.panel.select_card(focus)
        self.panel.show(); self.panel.raise_(); self.panel.activateWindow()
        self.debounce.stop(); self.refresh()

    def submit(self, action, *args):
        """Run ``action(store, project_id, *args)`` on the evidence writer; False when it cannot start."""
        if self.owner is None or self.owner is not self.page.project or self.writing:
            return False
        if self.panel is not None:
            self.panel.setEnabled(False)
        store = self.page._learning_store
        self.writing = self.owner, enqueue(store.path, action, store, self.owner.project_id, *args)
        self.poll.start()
        return True


def install(page, panel_factory=None):
    if isinstance(page, QWidget):
        page._term_harvest = HarvestService(page, panel_factory)
        return page._term_harvest
