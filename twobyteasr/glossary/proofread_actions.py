"""What the tools, the menus and the panels of the proofread page do (2026-12-22).

``PageActions`` is the part of ``GlossaryProofreadPage`` that answers ``CaptionBlocks`` and the frame around
it (``proofread_frame``); the edits themselves are in ``proofread_structure``.
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMenu

from ..i18n import bind_text, tr
from ..design.interface_zoom import px
from . import proofread_structure as structure

LIBRARY_KEY = "glossary_proofread/library_open"


class PageActions:
    _main_mode = "done"

    def _clear_frame(self):
        """Another film: nothing floats over it, the library stands as it was left."""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.replace_input.clear()
        self.replace_bar.hide()
        self.find_button.set_role("quiet")
        self._delete_confirm = None
        if self.list.editing():
            self.list.cancel_edit()
        self.list.slip = None
        self.word_slip.hide()
        self.word_slip.pages.setCurrentIndex(0)
        self.toast.hide()
        self.list.set_tool("v")
        self.dock.show_tool("v")
        self.list.clear_selection()
        if self._library_was_open() == self.left_panel.isHidden():
            self.left_panel.setVisible(self._library_was_open())
            self.library_button.set_role("chosen" if self._library_was_open() else "quiet")
        self._told_step = None
        self._fit_soon()

    # ---- the tools ------------------------------------------------------------------
    def _tool_changed(self, tool):
        self.dock.show_tool(tool)
        self.picture.put_away()
        self._close_slip()
        self.stage.lay_out()

    def _cut_at(self, cue_id, position):
        self.list.commit_pending_edit()
        self._hold_row(cue_id)
        self.list.current = cue_id
        right = structure.cut(self, cue_id, position)
        if right:
            self._hold_row(right)
        return right

    def _join(self, cue_ids):
        """The merge tool let go over a run of sentences."""
        self.list.commit_pending_edit()
        self._batch_selected.clear()
        kept = structure.join(self, cue_ids)
        if kept:
            self.list.current = kept
            self.list.fuse_done(kept)
        return kept

    def _join_neighbour(self, previous):
        """Shift+Q / Shift+W: with the sentence before / after, or all the sentences picked."""
        if len(self._batch_selected) > 1:
            self._join(self._picked_keys())
            return
        slot = self.list.slot_of(self.list.current)
        if slot < 0:
            self._set_status(tr("先点一句"))
            return
        first = slot - 1 if previous else slot
        if not 0 <= first < len(self.list.slots) - 1:
            self._set_status(tr("前面没有别的句子了") if previous else tr("后面没有别的句子了"))
        elif not self.list.adjacent(first):
            self._set_status(self.list._between_note(first))
        else:
            self._join([self._rows[self.list._primary(one)]["cue_id"] for one in (first, first + 1)])

    def _delete_captions(self):
        """The words selected, else the sentences picked, else the one being looked at."""
        if self.list.selection() is not None:
            self._cut_out_words()
            return
        keys = self._picked_keys() or [self.list.current]
        if not keys[0]:
            self._set_status(tr("先点一句，再删除"))
            return
        self._delete_keys(keys)

    def _delete_keys(self, keys):
        self.list.commit_pending_edit()
        gone = {self.list.slot_of(key) for key in keys}
        following = [slot for slot in range(max(gone) + 1, len(self.list.slots)) if slot not in gone] or \
            [slot for slot in range(max(gone), -1, -1) if slot not in gone]
        next_key = self._rows[self.list._primary(following[0])]["cue_id"] if following else ""
        removed = structure.delete(self, keys)
        if removed:
            if self._batch_selected:
                self._batch_clear()
            if next_key and next_key in self._by_id:
                self.list.current = next_key
        return removed

    def _picked_keys(self):
        """The sentences picked, in their order."""
        return [self._rows[index]["cue_id"] for index in sorted(
            self._row_indexes[key] for key in self._batch_selected if key in self._row_indexes)
            if self._rows[index].get("group_first", True)]

    def _pick_rows(self, cue_ids):
        """A run of sentences (Shift), or the one looked at joining the ones picked (Ctrl)."""
        allowed = self._pickable_ids()
        for cue_id in cue_ids:
            row = self._by_id.get(cue_id)
            self._batch_selected.update(set(row.get("group_fields", (cue_id,))) & allowed if row else ())
        self._batch_update()

    def _pickable_ids(self):
        """Every sentence on the page that is not locked: deleting and joining take any of them."""
        project, _studio = self._live_project()
        from ..studio.studio_text_tools import cue_locked
        from ..studio.studio_text_tools import locked_caption_ids
        locked = locked_caption_ids(project, getattr(_studio, 'timeline', None))
        from ..projects.document_read import read_records_only
        closed = {cue.id for cue in read_records_only(project) if cue_locked(cue, locked)}
        shown = {index for slot in self.list.slots for index in slot if index is not None}
        return {self._rows[index]["cue_id"] for index in shown if self._rows[index]["target"].cue_id not in closed}

    def _insert_after(self, cue_id):
        self.list.commit_pending_edit()
        if structure.insertion_slot(self, cue_id):
            self.picture.put_away()
            self.list.start_edit(cue_id, "", inserting=True)

    def _finish_inserted(self, cue_id, text):
        """The draft lives only in the field. Recheck the pause before the single undo step."""
        made = structure.insert_after(self, cue_id, text)
        if made:
            if made in self._by_id:
                self.list.current = made
                self.list.ensure_visible(made)
            self._set_status(tr("已插入「{text}」", text=text if len(text) <= 16 else text[:15] + "…"))

    def _listen(self):
        if self.list.current:
            self._play(self.list.current)
        elif self.list.slots:
            first = next(iter(self.list._on_screen()), 0)
            self.list.current = self._rows[self.list._primary(self.list.spans[first][0])]["cue_id"]
            self._play(self.list.current)

    def _structure_changed(self):
        project, studio = self._live_project()
        if project is None:
            return
        self.picture.put_away()
        self._rebuild_rows(project)
        self._update_undo_buttons()
        self._persist_soon(project, studio)

    def _rebuild_rows(self, project):
        """Captions came or went, or changed their time or their speaker; answers and places stay."""
        from .proofread_retention import review_state
        before = {key: row["base"] for key, row in self._by_id.items()}
        origins = {key: row["origin"] for key, row in self._by_id.items()}
        decisions, held = self._decisions(), self._held
        anchor = self.list.leave_rows()
        self._build_rows(project, start_checks=False, populate=False)
        saved = review_state(project)["rows"]
        for row in self._rows:
            if row["cue_id"] not in saved:
                row["origin"] = origins.get(row["cue_id"], row["origin"])
                row["applied"] = row["base"] != row["origin"]
            self._apply_decisions(row, decisions)
        self._held = held
        self._apply_filter()
        self.list._restore_anchor(anchor)
        fresh = {row["cue_id"] for row in self._rows if before.get(row["cue_id"]) != row["base"]}
        if len(fresh) > 200:
            self._schedule_local_checks()
            if self._selected_ids():
                self._run(False)
        elif fresh:
            for cue_id in fresh:
                self._cue_versions[cue_id] = self._cue_versions.get(cue_id, 0) + 1
            self._rematch_ids |= fresh
            self._rematch_timer.start()
            self._schedule_local_checks(fresh)

    def _current_changed(self, _cue_id):
        self.picture.put_away()
        if self.list.slip is not None and self.list.selection() is None:
            self._close_slip()

    def _move_answered(self, cue_id, move_id, taken):
        from . import proofread_moves
        proofread_moves.answer(self, cue_id, move_id, taken)

    # ---- the button that does the most ------------------------------------------------------
    def _film_rows(self):
        """What the main button works on: the whole film, looked through or not, without the speakers put away."""
        return [index for index, row in enumerate(self._rows) if self._filter_included.get(row["cue_id"], False)]

    def _sync_main_button(self):
        """有把握的 N 处，全部改好 → 下一处 → 没有要改的了."""
        from .proofread_blocks import moves_of
        sure = left = 0
        for index in self._film_rows():
            row = self._rows[index]
            summary = self._row_summaries.get(row["cue_id"], {})
            sure += summary.get("sure", 0)
            left += summary.get("remaining", 0) + summary.get("suspects", 0) + len(moves_of(row))
        some = bool(self._proposal_totals.get("proposals") or left or getattr(self, "_moves_seen", False))
        self._main_mode = "adopt" if sure else "next" if left else "done"
        button = self.select_all
        if sure:
            bind_text(button, "有把握的 {count} 处，全部改好", count=sure)
        elif left:
            bind_text(button, "下一处")
        else:
            bind_text(button, "没有要改的了")
        button.setEnabled(bool(sure or left))
        shown = button.isVisibleTo(self)
        button.setVisible(some)
        self.ai_button.set_role("nav" if some else "main")
        open_rows = sum(bool(self._row_summaries.get(row["cue_id"], {}).get("remaining") or moves_of(row))
                        for row in self._rows if self._filter_included.get(row["cue_id"], False))
        self.filter_buttons["suggested"].set_parts(tr("只看要改的"), open_rows)
        if shown != some:
            self._fit_soon()

    def _main_pressed(self):
        if self._main_mode == "adopt":
            self._set_all(True, self._film_rows())
        elif self._main_mode == "next":
            seen = {self._rows[index]["cue_id"] for index in self.list.visible}
            if not any(self._row_states.get(cue_id, (False, False, False))[1] for cue_id in seen):
                self.show_find(False)       # what is left stands outside what is being looked for
                self._apply_filter()
            self._jump_next_pending(False)

    def _fit_soon(self):
        """After the buttons of the top line changed."""
        if not getattr(self, "_fit_waiting", False):
            self._fit_waiting = True
            QTimer.singleShot(0, self, self._fit)

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        """The line at the top gives way (fit_page); it never holds the window open."""
        return QSize(px(640), px(420))

    def _fit(self):
        from .proofread_frame import fit_page
        self._fit_waiting = False
        fit_page(self)

    # ---- selected words -----------------------------------------------------------------------
    def _words_selected(self):
        selection = self.list.selection()
        if selection is None or not selection[3].strip() or self.list.tool != "v":
            if not self.word_slip.asking or selection is None:
                self._close_slip(keep_selection=True)
            return
        self.word_slip.set_words(selection[3].strip())
        self.list.slip = self.word_slip
        self.list.refresh_row(selection[0])
        self.stage.place_floating()

    def _slip_resized(self):
        if self.list.slip is not None:
            if self.word_slip.asking:
                self._show_slip_library()
            self.list.refresh_row(self.list.current)
            self.stage.place_floating()

    def _close_slip(self, *, keep_selection=False):
        if self.list.slip is None:
            return
        self.list.slip = None
        self.word_slip.hide()
        self.word_slip.pages.setCurrentIndex(0)
        if not keep_selection:
            self.list.clear_selection()
        self.list.refresh_row(self.list.current)
        if self.word_slip.isAncestorOf(QApplication.focusWidget()) if QApplication.focusWidget() else False:
            self.list.setFocus()

    def _slip_library(self):
        """Where words go when nobody chose: the library new words went to last, else the first one in use."""
        chosen = self._target_id()
        return chosen or next(iter(self._selected_ids()), "") or next(iter(getattr(self, "_catalog", {})), "通用词库")

    def _show_slip_library(self):
        identity = self._slip_library()
        name = getattr(self, "_catalog", {}).get(identity, identity)
        self.word_slip.library.setText((name if len(name) <= 10 else name[:9] + "…") + " ▾")

    def _pick_slip_library(self):
        from .glossary_menu import PlateMenu

        def answer(identity):
            index = self.target_combo.findData(identity)
            if index < 0:
                self.target_combo.addItem(self._catalog.get(identity, identity), identity)
                index = self.target_combo.count() - 1
            self.target_combo.setCurrentIndex(index)
            self._slip_resized()
            self.word_slip.right.setFocus()

        def fill(menu):
            chosen = set(self._selected_ids())
            names = sorted(self._catalog.items(), key=lambda item: (item[0] not in chosen, item[1].casefold()))
            menu.add_choices([(name, identity) for identity, name in names[:40]], self._slip_library(), answer)

        menu = getattr(self, "_slip_menu", None)
        if menu is None:
            menu = self._slip_menu = PlateMenu(self.word_slip.library, fill=fill, opens=False)
        menu.show_below()

    def _learn_words(self, heard, right):
        """「隔离分 → 格利芬」 into the library; the same words in the whole film become remarks at once."""
        import subtitle_core as legacy
        heard, right = heard.strip(), right.strip()
        if not heard:
            return
        prepare = getattr(self._window, "_prepare_glossary_for_task", None)
        if callable(prepare) and not prepare():
            self._set_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再添加"))
            return
        identity = self._slip_library()
        category = str(self.category_combo.currentData() or "其他")
        name = right or heard

        def write():
            legacy.add_learned_mapping(identity, name, name, category=category, origin="手动")
            if right and right != heard:
                legacy.add_learned_mapping(identity, heard, right, category=category, origin="手动")

        try:
            change = library_change(legacy, write)
        except (OSError, ValueError, TypeError) as error:
            self._set_status(tr("没有加入词库：{reason}", reason=str(error)[:160]))
            return
        self._close_slip()
        self._keep_library(identity, [name])
        count = sum(row["base"].count(heard) for row in self._rows if not self._speaker_hidden(row))
        library = self._target_name() or identity
        if change is not None:
            self._library_edits.append(change)
            self.term_undo.setEnabled(True)
            self._sync_term_actions()
        if right and right != heard:
            text = tr("「{old} → {new}」加进「{library}」了，这支片里有 {count} 处，都标出来了", old=heard, new=right,
                      library=library, count=count)
        else:
            text = tr("「{name}」加进「{library}」了", name=name, library=library)
        self._set_status(text, undo=self._undo_term_edit if change is not None else None)
        self._run(False)

    def _keep_library(self, identity, names):
        """After words went into ``identity``: this film uses it, and the list shows them."""
        self._notify_library_changed()
        self._session_added |= {(identity, name) for name in names}
        self._session_added_labels |= set(names)
        live, _studio = self._live_project()
        self._fill_libraries(live, keep=set(self._selected_ids()) | {identity}, target=identity)
        if identity not in (live.glossary_ids or ()):
            self._store_term_settings(source_ids=self._selected_ids())

    def _find_words(self):
        selection = self.list.selection()
        if selection is not None:
            words = selection[3].strip()
            self._close_slip()
            self.show_find(True, words)

    def _cut_out_words(self):
        selection = self.list.selection()
        if selection is None:
            return
        cue_id, start, end, words = selection
        row = self._by_id[cue_id]
        text = (row["base"][:start] + row["base"][end:]).strip()
        self._close_slip()
        self.list.clear_selection()
        if not text:
            self._delete_keys([cue_id])
            return
        self._hold_row(cue_id)
        if self._write({cue_id: text}, label=tr("删去「{text}」", text=words), manual=True, operation="manual_edit",
                       focus=cue_id):
            self._set_status(tr("已删去「{text}」", text=words if len(words) <= 16 else words[:15] + "…"))

    # ---- find and replace -----------------------------------------------------------------------
    def _find_pressed(self):
        if self.replace_bar.isHidden():
            selection = self.list.selection()
            self.show_find(True, selection[3].strip() if selection is not None else None)
        else:
            self.show_find(False)

    def show_find(self, on, words=None, *, focus=True):
        """The find bar comes and goes; closing it brings every sentence back."""
        if on:
            self._close_slip()
            if words:
                if words != self.search.text():
                    self.replace_input.clear()      # it was typed for the words before
                self.search.setText(words)
                self._apply_filter()
            self.replace_bar.show()
            self.find_button.set_role("chosen")
            self._fit()
            if words and self._hits and self.list.find.get("current") is None:
                self._step_hit(1)
            if focus:
                field = self.replace_input if words else self.search
                field.setFocus(Qt.FocusReason.OtherFocusReason)
                field.selectAll()
        elif not self.replace_bar.isHidden():
            self.replace_bar.hide()
            self.find_button.set_role("quiet")
            self.replace_input.clear()
            self.search.clear()
            self._delete_confirm = None
            self._fit()
            self.list.setFocus()
            if self.list.current:
                self.list.ensure_visible(self.list.current)

    # ---- the term library --------------------------------------------------------------------------
    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        """Esc, wherever the keyboard is: what was opened last over the sentences goes first."""
        if event.key() == Qt.Key.Key_Escape:
            if self.replace_bar.isVisible():
                self.show_find(False)
                return
            if self.left_panel.isVisible():
                self.show_library(False)
                return
        super().keyPressEvent(event)

    def show_library(self, on, *, remember=True):
        self.left_panel.setVisible(bool(on))
        self.library_button.set_role("chosen" if on else "quiet")
        if remember:
            QSettings("2ByteASR", "2ByteASR").setValue(LIBRARY_KEY, bool(on))
        self._fit()
        if on:
            self.term_list.lead(getattr(self, "_term_hits", {}))
            self.show_library_choices(not self._selected_ids())

    def _library_was_open(self):
        return str(QSettings("2ByteASR", "2ByteASR").value(LIBRARY_KEY, False)).lower() in {"true", "1"}

    def show_library_choices(self, on):
        self.library_list.setVisible(bool(on))
        self._fit_library_list()
        self._sync_library_choice()

    def _sync_library_choice(self):
        names = [getattr(self, "_catalog", {}).get(identity, identity) for identity in self._selected_ids()]
        mark = "▴" if not self.library_list.isHidden() else "▾"
        if not names:
            bind_text(self.library_choice, "选这支片用的词库 {mark}", mark=mark)
        elif len(names) == 1:
            bind_text(self.library_choice, "用「{name}」 {mark}", name=_short(names[0], 16), mark=mark)
        else:
            bind_text(self.library_choice, "用「{name}」等 {count} 本 {mark}", name=_short(names[0], 10), count=len(names),
                      mark=mark)

    def _find_current_term(self):
        item = self.term_list.currentItem()
        if item is not None:
            self._term_clicked(item)

    # ---- who speaks -----------------------------------------------------------------------------------
    def _sync_speaker_button(self):
        speakers = self._speaker_widgets
        shown = [key for key in speakers if key not in self._hidden_speakers]
        hidden = len(speakers) - len(shown)
        self.speaker_button.setVisible(len(speakers) > 1)
        self.speaker_button.set_role("chosen" if hidden else "quiet")
        if not hidden:
            bind_text(self.speaker_button, "所有人 ▾")
        elif len(shown) == 1:
            bind_text(self.speaker_button, "只看{name} ▾", name=_short(speakers[shown[0]]["name"], 8))
        else:
            bind_text(self.speaker_button, "藏了 {count} 人 ▾", count=hidden)
        self._fit_soon()

    # ---- the menu of one sentence ------------------------------------------------------------------------
    def _caption_actions(self, menu, cue_id, target):
        """What can be done with the sentence itself."""
        row = self._by_id[cue_id]
        picked = self._picked_keys() if cue_id in self._batch_selected else []
        many = len(picked) > 1
        if many:
            self._menu_action(menu, tr("合并这 {count} 句", count=len(picked)), lambda: self._join(picked), "Shift+W")
            self._menu_action(menu, tr("删除这 {count} 句", count=len(picked)), lambda: self._delete_keys(picked), "Del")
        else:
            self._menu_action(menu, tr("改字"), lambda: self._edit(cue_id), "Enter")
            self._menu_action(menu, tr("试听这句"), lambda: self._play(cue_id), "Space")
            place = self.list.cut_place()
            if place is not None and place[0] == cue_id and row["target"].storage == "cue":
                base, at = row["base"], place[1]
                self._menu_action(menu, tr("在「{left}｜{right}」切开", left=base[max(0, at - 4):at], right=base[at:at + 4]),
                                  lambda: self._cut_at(cue_id, at), "C")
            slot = self.list.slot_of(cue_id)
            before = self._menu_action(menu, tr("合并到上一句"), lambda: self._join_neighbour(True), "Shift+Q")
            before.setEnabled(slot > 0)
            after = self._menu_action(menu, tr("合并到下一句"), lambda: self._join_neighbour(False), "Shift+W")
            after.setEnabled(slot < len(self.list.slots) - 1)
            self._menu_action(menu, tr("删除这句"), lambda: self._delete_keys([cue_id]), "Del")
            self._menu_action(menu, tr("在后面插入一句"), lambda: self._insert_after(cue_id))
        menu.addSeparator()
        speakers = structure.speakers_of(self)
        if len(speakers) > 1:
            who = menu.addMenu(tr("说话人"))
            who.setObjectName("proofreadMenu")
            self._speaker_submenu = who
            for identity, name in speakers:
                action = who.addAction(name)
                action.setCheckable(True)
                action.setChecked(identity == row.get("speaker_id"))
                action.triggered.connect(lambda _checked=False, identity=identity: structure.give_to(
                    self, picked if many else [cue_id], identity))
        if not many:
            self._menu_action(menu, tr("精确时间…"), lambda: self._set_times(cue_id))
        studio = self._live_project()[1]
        ids = structure.cue_ids_of(self, picked if many else [cue_id], translations=False)
        if studio is not None and ids:
            self._menu_action(menu, tr("按声音修正时间"), lambda: self._align_times(studio, ids))
            from ..studio.studio_realign import aligner_language, start_realign
            if aligner_language(studio.project):
                self._menu_action(menu, tr("重新对齐字词时间"), lambda: start_realign(studio, ids))
            if not many:
                from ..app.bunny_chat import ask_about_cue
                self._menu_action(menu, tr("问兔白这句"), lambda: ask_about_cue(self.window(), ids[0]))
        if row["base"] != row["origin"] and not many:
            self._menu_action(menu, tr("还原这句"), lambda: self._revert(cue_id))

    @staticmethod
    def _menu_action(menu, text, handler, keys=""):
        action = menu.addAction(text + (f"\t{keys}" if keys else ""))
        action.triggered.connect(lambda _checked=False: handler())
        return action

    def _align_times(self, studio, ids):
        """Studio's own correction of start and end by the sound, for these sentences."""
        studio.select_cue(ids[0])
        if len(ids) > 1 and hasattr(studio, "cue_table"):
            self._set_status(tr("一次修一句：先修第一句"))
        studio.cue_controller.smart_align_current()
        self._set_status(tr("正在按声音修正这一句的时间…"))

    def _set_times(self, cue_id):
        from .proofread_times import ask_times
        ask_times(self, cue_id)

    def _new_menu(self):
        menu = QMenu(self)
        menu.setObjectName("proofreadMenu")
        return menu


def library_change(legacy, write):
    """``write()`` and what it changed, so it can be taken back (``LibraryEdit``); None when nothing did."""
    from .term_editing import LibraryEdit
    before = copy.deepcopy(legacy.load_learned_term_payload(strict=True).get("games", {}))
    write()
    after = legacy.load_learned_term_payload(strict=True).get("games", {})
    for identity, entry in after.items():
        if before.get(identity) != entry:
            return LibraryEdit(identity, before.get(identity), copy.deepcopy(entry))
    return None


def _short(text, most):
    return text if len(text) <= most else text[:most - 1] + "…"


__all__ = ['PageActions', 'library_change']
