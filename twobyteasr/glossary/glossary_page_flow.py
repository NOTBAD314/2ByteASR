"""What the term library page does when something on it is pressed (2026-12-21, draft 甲「一个框」).

A mixin of ``TermLibraryDialog``: its pages, the green box, a new library, files, the two menus over the
words, the header. ``glossary_page_build`` makes the widgets, ``glossary_nod_flow`` asks about the words
that wait, ``main_ui_glossary`` keeps the stores, the cards and the edit boxes.
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt, QTimer

from ..i18n import bind_text, tr
from .glossary_menu import PlateMenu
from .glossary_words import Word, remember
from .glossary_write_feedback import glossary_write_errors

COMMON_LIBRARY = '通用词库'
STATES = (('confirmed', '已经记住的'), ('reference', '还没点头的'), ('hidden', '藏起来的'), ('conflict', '写法有冲突的'))
NAME_STATES = (('pending', '译名等你确认的'), ('missing', '缺译名的'))
WORD_FILES = '*.txt *.csv *.tsv *.xlsx *.xlsm *.json *.md'


class GlossaryPageFlow:

    # ---- pages -------------------------------------------------------------------------
    def cards(self) -> tuple:
        """The frames that stand on the window's ground now."""
        return self.library_sidebar, *((self.library_card, self.names_drawer)
                                       if self.page_stack.currentWidget() is self.mine_page else (self.page_stack.currentWidget(),))

    def show_page(self, page: str) -> None:
        """"mine" the chosen library, "hub" the online ones, "new" a new library, "ask" the waiting words."""
        target = {'mine': self.mine_page, 'hub': self.hub_page, 'new': self.new_library_panel,
                  'ask': self.ask_page}[page]
        if page == 'ask' and not self._start_asking():
            return
        before = self.page_stack.currentWidget()
        if before is not target:
            from ..design.transitions import capture_page, start_page_crossfade
            picture = capture_page(self.page_stack)
            if page == 'hub':
                self._open_hub()
            self.page_stack.setCurrentWidget(target)
            if before is self.ask_page:
                self._settle_answers()
            start_page_crossfade(self.page_stack, picture)
        if page == 'ask':
            self.ask_page.show_question()       # the answer button takes the keyboard once it is seen
        self.hub_button.set_role('chosen' if page == 'hub' else 'quiet')
        self._mark_chosen_library()

    def current_page(self) -> str:
        names = {self.hub_page: 'hub', self.new_library_panel: 'new', self.ask_page: 'ask'}
        return names.get(self.page_stack.currentWidget(), 'mine')

    def _mark_chosen_library(self) -> None:
        """The chosen library is marked while its own pages are shown."""
        shown = self.current_page() in ('mine', 'ask')
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            row = self.game_list.itemWidget(item)
            if row is not None:
                row.set_selected(shown and item is self.game_list.currentItem())

    def _library_clicked(self, item) -> None:
        self.game_list.setCurrentItem(item)
        self.show_page('mine')

    def _open_hub(self) -> None:
        if self.hub_panel is None:
            from .glossary_hub_ui import HubPanel
            self.hub_panel = HubPanel(self, self.hub_page)
            self.hub_panel.counts_changed.connect(self._set_hub_counts)
            self.hub_page_layout.addWidget(self.hub_panel, 1)
        if not self.hub_panel.loaded_once:
            self.hub_panel.load(force=False)

    def _set_hub_counts(self, _libraries: int, updates: int) -> None:
        if updates:
            bind_text(self.hub_button, '用别人做好的 · {count} 本有更新', count=updates)
        else:
            bind_text(self.hub_button, '用别人做好的')

    # ---- a new library -------------------------------------------------------------------
    def library_called(self, name: str) -> str:
        """The library in the list with this name, or ''."""
        wanted, identity = self._canonical(name).casefold(), self._game_identity(name)
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            key = str(item.data(Qt.ItemDataRole.UserRole + 1) or '')
            if key == identity or str(item.data(Qt.ItemDataRole.UserRole) or '').casefold() == wanted:
                return key or identity
        return ''

    def _focus_new_game(self) -> None:
        self._refresh_restore_builtin()
        self.show_page('new')
        self.game_input.setFocus()

    def leave_new_library(self) -> None:
        self.new_library_panel.start()
        self.show_page('mine')

    def _item_of(self, key: str):
        return next((self.game_list.item(index) for index in range(self.game_list.count())
                     if self.game_list.item(index).data(Qt.ItemDataRole.UserRole + 1) == key), None)

    def _make_library(self, name: str, kind: str = 'game') -> str:
        """The library with this name, made if it is not there, and chosen in the list."""
        key = self.library_called(name)
        if key:
            self.game_list.setCurrentItem(self._item_of(key))
            return key
        if not getattr(self.legacy, 'ensure_learned_content', lambda *_args: True)(name, kind):
            self._show_toast('词库没有保存成，请检查文件写入权限。', 5000)
            return ''
        self._notify_library_changed()
        self.add_game_item(name, select=True)
        return self._library_key(name)

    @glossary_write_errors
    def create_game(self, *_args) -> bool:
        """「做好了」: the library, its words, and whether the next recognition uses it."""
        new = self.new_library_panel
        name = self._canonical(self.game_input.text())
        if not name:
            self.game_input.setFocus()
            return False
        new.box.settle()
        words = new.box.found.chosen
        key = self._make_library(name)
        if not key:
            return False
        edit = remember(self.legacy, key, words) if words else None
        if new.use_switch.isChecked():
            self._use_library(key, name)
        self._after_words(new.box, edit)
        new.start()
        self.show_page('mine')
        bind_text(self.owner.term_hint, '已创建《{value0}》术语库', value0=name)
        if edit:
            self._offer_term_undo(edit, str(tr('《{name}》做好了，记住了 {count} 个词', name=name, count=edit.count)))
        else:
            self._show_toast(str(tr('《{name}》做好了', name=name)), 2600)
        return True

    def find_words_for_new_library(self) -> None:
        """「让 AI 上网找」 on the new page: it looks for the words of a name, so the name comes first."""
        if not self._canonical(self.game_input.text()):
            self.game_input.setFocus()
            self._show_toast('先写上名字，AI 才知道要找谁的词', 2600)
        elif self.create_game():
            QTimer.singleShot(0, self, self.ai_popup.show_below)

    # ---- the green box ---------------------------------------------------------------------
    def _words_there(self):
        """This library's rows, read again only when the file changed."""
        key = self._library_key() if self.state.get('game') else ''
        if not key:
            return ()
        try:
            stat = os.stat(self.legacy.LEARNED_TERMS_PATH)
            stamp = key, stat.st_mtime_ns, stat.st_size
        except (AttributeError, OSError):
            stamp = key, None, None
        held = self.__dict__.get('_box_rows')
        if held is None or held[0] != stamp:
            held = self._box_rows = stamp, self.legacy.learned_mappings_for_game(key)
        return held[1]

    def _pick_words_with_ai(self, text, cancelled):
        """The text AI names the words of a guide (on the box's worker)."""
        from .quick_term_capture import extract_terms_with_ai
        game = self.game_input.text() if self.current_page() == 'new' else self.state.get('game')
        rows, _note = extract_terms_with_ai(text, str(game or ''), self.legacy.RUNTIME_SETTINGS,
                                            suggest_homophones=True, cancel_check=cancelled)
        words: dict[str, Word] = {}
        for row in rows:
            word = words.setdefault(row.target, Word(row.target, category=row.category))
            if row.source and row.source != row.target and row.source not in word.heard:
                word.heard.append(row.source)
        return list(words.values())

    @glossary_write_errors
    def _remember_words(self, words) -> bool:
        """「记住这 N 个」: into the library whose name stands above the box."""
        key = self._library_key() if self.state.get('game') else self._make_library(COMMON_LIBRARY)
        if not key:
            return False
        edit = remember(self.legacy, key, words)
        if not edit:
            self.word_box.refresh()
            self._show_toast('这些词已经在词库里了', 2600)
            return False
        self._after_words(self.word_box, edit)
        self.word_box.clear()
        text = str(tr('记住了 {count} 个词', count=edit.count))
        if key not in self.owner._enabled_glossary_ids():
            text += str(tr('。识别时还没用这本，打开右上角的开关就行'))
        self._offer_term_undo(edit, text)
        return True

    def _after_words(self, box, edit) -> None:
        """Words were written: the cards and the numbers follow; lines nobody understood stay in the box."""
        rest = '\n'.join(item.text for item in box.found.unread if item.text)
        self._notify_library_changed()
        self.refresh_current_game()
        if edit:
            from ..app.newbie_tasks import mark
            mark('add_term')
        if rest:
            QTimer.singleShot(0, self, lambda: self.word_box.has_text() or self.word_box.take_text(rest))

    def _boxes(self):
        """(box, the library its words go to), of those that hold text."""
        pairs = ((self.word_box, str(self.state.get('game') or '') or str(tr(COMMON_LIBRARY))),
                 (self.new_library_panel.box, self.game_input.text().strip() or str(tr('新词库'))))
        return [(box, name) for box, name in pairs if box.has_text()]

    def _box_summary(self) -> str:
        """What waits in the boxes, for the question before a task starts."""
        lines = []
        for box, name in self._boxes():
            box.settle()
            words = [f"{word.target}（{'、'.join(word.heard)}）" if word.heard else word.target
                     for word in box.found.chosen]
            shown = '、'.join(words[:12]) + ('…' if len(words) > 12 else '')
            lines.append(f"《{name}》　{shown or box.text.toPlainText().strip()[:60]}")
        return '\n'.join(lines)

    def _save_boxes(self) -> bool:
        """Both boxes into their libraries; False when one of them needs the user first."""
        if self.word_box.has_text():
            self.word_box.settle()
            if not self.word_box.found.chosen:
                self.show_page('mine')
                self._show_toast('框里的字没看懂，改一改，或者清掉再继续', 3200)
                return False
            if not self._remember_words(self.word_box.found.chosen):
                return False
        if self.new_library_panel.has_words():
            if not self._canonical(self.game_input.text()):
                self._focus_new_game()
                self._show_toast('先给新词库起个名字', 2600)
                return False
            return bool(self.create_game())
        return True

    def _drop_boxes(self) -> None:
        self.word_box.clear()
        self.new_library_panel.box.clear()

    # ---- files -------------------------------------------------------------------------------
    def choose_word_file(self, box) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _kind = QFileDialog.getOpenFileName(self, str(tr('选一个文件')), '',
                                                  f"{tr('词表')} ({WORD_FILES});;{tr('全部文件')} (*)")
        if path:
            self.read_word_file(path, box)

    def read_word_file(self, path: str, box=None) -> None:
        from .term_import_files import json_game_groups, load_import_file
        box = box or self.word_box
        try:
            loaded = load_import_file(path)
        except (OSError, ValueError) as exc:
            self._show_toast(str(exc), 5000)
            return
        text = loaded['text']
        payload = json.loads(text) if loaded['kind'] == 'json' else None
        if isinstance(payload, dict) and payload.get('concepts'):
            self._read_whole_library(payload, text, box)
        elif len(json_game_groups(text)) > 1:
            self._ask_which_library(payload['games'], box)
        else:
            box.take_text(text)

    def _read_whole_library(self, payload: dict, text: str, box) -> None:
        """A library saved with its foreign names: the import window keeps them."""
        if box is not self.word_box or not self.state.get('game'):
            if not self.game_input.text().strip():
                self.game_input.setText(str(payload.get('name') or ''))
            if not self._canonical(self.game_input.text()):
                self._focus_new_game()
                self._show_toast('先给新词库起个名字，再选一次这个文件', 3200)
                return
            if not self.create_game():
                return
        from .multilingual_terms_ui import import_dialog
        QTimer.singleShot(0, self, lambda: import_dialog(self, text))

    def _ask_which_library(self, games: dict, box) -> None:
        """A file of several libraries: which one goes into the box."""
        menu = self.file_libraries_menu = PlateMenu(box.file_button, min_width=260, opens=False)
        menu.add_caption('这个文件里有几本，要哪一本？')
        entries = {f"{entry.get('game') or key}（{len(entry.get('mappings') or ())}）": entry
                   for key, entry in games.items() if isinstance(entry, dict)}

        def take(name):
            entry = entries[name]
            if box is self.new_library_panel.box and not self.game_input.text().strip():
                self.game_input.setText(str(entry.get('game') or ''))
            box.take_text(json.dumps({'mappings': entry.get('mappings') or []}, ensure_ascii=False))
        menu.add_choices([(name, name) for name in entries], None, take)
        menu.show_below()

    def _show_word_details(self) -> None:
        """「有 N 行没看懂」: line by line, with the reason."""
        if not self.state.get('game') and not self._make_library(COMMON_LIBRARY):
            return
        text = self.word_box.text.toPlainText()
        self.show_import_dialog()
        if getattr(self, '_import_sheet', None) is not None:
            self._import_from_box = True
            self.import_editor.setPlainText(text)

    def open_import_with_text(self, text) -> None:
        """A list from outside (兔白, a drop): into the box, for the user to look at."""
        self._box_in_sight().add_text(str(text))

    def open_import_with_file(self, path) -> None:
        self.read_word_file(str(path), self._box_in_sight())

    def _box_in_sight(self):
        if self.current_page() == 'new':
            return self.new_library_panel.box
        self.show_page('mine')
        return self.word_box

    def _drop_payload(self, event):
        from .term_import_ui import local_file
        mime = event.mimeData()
        path = local_file(mime)
        if path:
            return 'file', path
        return ('text', mime.text()) if mime.hasText() and mime.text().strip() else None

    def dragEnterEvent(self, event):  # noqa: N802 - Qt API
        if self._drop_payload(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):  # noqa: N802 - Qt API
        self.dragEnterEvent(event)

    def dropEvent(self, event):  # noqa: N802 - Qt API
        payload = self._drop_payload(event)
        if not payload:
            event.ignore()
            return
        event.acceptProposedAction()
        kind, value = payload
        self.open_import_with_file(value) if kind == 'file' else self.open_import_with_text(value)

    # ---- the menus over the words ------------------------------------------------------------------
    def _fill_filter_menu(self, menu) -> None:
        combo, category = self.filter_category, str(self.filter_category.currentData() or '')
        status, names = str(self.filter_status.currentData() or ''), str(self.term_language_filter.currentData() or '')
        menu.add_caption('分类')
        kinds = [(combo.itemText(index), str(combo.itemData(index))) for index in range(1, combo.count())]
        menu.add_choices([(str(tr('全部分类')), ''), *kinds], None if status or names else category,
                         lambda value: self._set_filters(category=value))
        stats = getattr(self, '_card_stats', None) or {}
        counts = self.__dict__.get('_translation_counts') or {}
        states = [(f"{tr(label)}　{stats[value]}", ('status', value)) for value, label in STATES if stats.get(value)]
        states += [(f"{tr(label)}　{counts[value]}", ('names', value)) for value, label in NAME_STATES if counts.get(value)]
        if states:
            menu.add_caption('只看')
            menu.add_choices(states, ('names', names) if names else ('status', status),
                             lambda value: self._set_filters(**{value[0]: value[1]}))

    def _set_filters(self, *, category: str = '', status: str = '', names: str = '') -> None:
        """One filter at a time: the button names it."""
        for combo, value in ((self.filter_category, category), (self.filter_status, status),
                             (self.term_language_filter, names)):
            blocked = combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(blocked)
        self._name_filter()
        self.apply_filter()

    def _name_filter(self, *_args) -> None:
        status, names = self.filter_status.currentData(), ''
        if hasattr(self, 'term_language_filter'):
            names = self.term_language_filter.currentData()
        text = (self.filter_category.currentText() if self.filter_category.currentData() else
                dict(STATES).get(status) or dict(NAME_STATES).get(names) or '全部分类')
        bind_text(self.filter_button, text)
        self.filter_button.set_role('chosen' if text != '全部分类' and (self.filter_category.currentData() or status or names)
                                    else 'quiet')

    def _name_wall(self) -> None:
        """「已经记住的」, unless words nobody confirmed stand among the cards."""
        mixed = bool((getattr(self, '_card_stats', None) or {}).get('reference'))
        bind_text(self.wall_title, '这本里的词' if mixed else '已经记住的')

    def _fill_language_menu(self, menu) -> None:
        from .multilingual_terms import LANGUAGES
        own = [code for code in self.__dict__.get('_library_languages', ()) if code in LANGUAGES and code != 'und']
        others = [code for code in LANGUAGES if code not in own and code != 'und']
        menu.add_choices([(str(tr('只看原文')), ''), *((LANGUAGES[code], code) for code in (*own, *others))],
                         str(self.term_display_language.currentData() or ''), self._show_language)

    def _show_language(self, code: str) -> None:
        from .multilingual_terms_ui import choose_display_language
        choose_display_language(self, code)

    def _name_language(self, *_args) -> None:
        from .multilingual_terms import LANGUAGES
        code = str(self.term_display_language.currentData() or '')
        bind_text(self.language_button, LANGUAGES.get(code, code) if code else '只看原文')
        self.language_button.set_role('chosen' if code else 'quiet')

    def _look_up_names(self) -> None:
        from .multilingual_terms_ui import start_completion
        start_completion(self)

    def _review_names(self) -> None:
        from .multilingual_terms_ui import CandidateDialog
        CandidateDialog(self, self._library_key()).exec()

    # ---- the header ----------------------------------------------------------------------------------
    def _set_selected_header(self, game_name: str) -> None:
        if game_name:
            bind_text(self.selected_title, '{name}', name=game_name)
        else:
            bind_text(self.selected_title, '先选一本词库' if self.game_list.count() else '还没有词库')

    def _show_library_stats(self, stats) -> None:
        confirmed, reference, hidden = (stats.get(key, 0) for key in ('confirmed', 'reference', 'hidden'))
        if not all(isinstance(value, int) for value in (confirmed, reference, hidden)):
            bind_text(self.selected_stats, '正在数…')
            return
        words = confirmed + reference
        bind_text(self.selected_stats, '{count} 个词' if words else '还没有词', count=words)
        lines = [tr('记住了 {count} 个', count=confirmed)]
        if reference:
            lines.append(tr('自带的参考词 {count} 个，还没点头', count=reference))
        if hidden:
            lines.append(tr('藏起来 {count} 个', count=hidden))
        self.selected_stats.setToolTip('\n'.join(map(str, lines)) if reference or hidden else '')

    def rename_current_game(self) -> None:
        if self.state.get('game'):
            from .glossary_library_sheet import LibrarySheet
            self.rename_sheet = LibrarySheet(self)


__all__ = ['COMMON_LIBRARY', 'GlossaryPageFlow']
