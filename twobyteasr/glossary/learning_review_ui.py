"""Words picked from corrected captions: read, taken into a library, refused, changed.

Nothing is shown here but the two windows (change one word, look through words of older versions). The
term library page counts ``entries`` and asks about them one by one (``glossary_nod_flow``, 2026-12-21;
until then this was a list with check boxes on the page).
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from ..i18n import bind_text, tr
from .learning_review import suspected_legacy


class LearningReviewPanel(QObject):
    prepared = Signal(int, object)
    changed = Signal()              # the waiting words were read again

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.store = owner._learning_store
        self.entries: dict[str, dict] = {}
        self.names: dict[str, str] = {}
        self.error = ''
        self._request = 0
        self._running = False
        self.prepared.connect(self._received)

    # -- reading
    def _libraries(self):
        games = self.owner.legacy.load_learned_term_payload(strict=True).get("games", {})
        return {key: str(row.get("game") or key) for key, row in games.items()}

    def _read(self):
        self.store.sync_legacy(self.owner.legacy)
        return self._libraries(), self.store.pending()

    def refresh_async(self):
        self._request += 1
        QTimer.singleShot(0, self, self._start_read)

    def _start_read(self):
        if self._running:
            return
        request, signal = self._request, self.prepared
        self._running = True

        def run():
            try:
                value = self._read()
            except (OSError, ValueError, TypeError) as exc:
                value = exc
            try:
                signal.emit(request, value)
            except RuntimeError:
                pass
        threading.Thread(target=run, name="term-candidate-read", daemon=True).start()

    def _received(self, request, value):
        self._running = False
        if request != self._request:
            self._start_read()
        else:
            self._apply_read(value)

    def refresh(self):
        self._request += 1
        try:
            result = self._read()
        except (OSError, ValueError, TypeError) as exc:
            result = exc
        self._apply_read(result)

    def _apply_read(self, result):
        if isinstance(result, Exception):
            if str(result) != self.error:       # said once, not on every refresh
                self.error = str(result)
                self.owner._show_toast(str(tr('没读到等你点头的词：{reason}', reason=self.error)), 5000)
            self.changed.emit()
            return
        self.error = ''
        self.names, pending = result
        self.entries = {row['id']: row for row in pending}
        self.changed.emit()

    # -- answers
    def _changed(self):
        self.owner._mappings_cache.clear()
        self.owner._notify_library_changed()
        self.owner.refresh_current_game()
        self.refresh()

    def accept(self, identities) -> tuple[int, int]:
        """Into the libraries they name: (confirmed, newly written). Raises when one of them could not be taken."""
        waiting = {row['id']: row for row in self.store.pending()}
        groups, errors, count, added = {}, [], 0, 0
        for key in identities:
            row = waiting.get(key)
            if row is None:
                continue
            destination = str(row.get('glossary_id') or '')
            if not destination:
                errors.append(str(tr('「{word}」还没说要记进哪本词库', word=row['corrected_term'])))
                continue
            groups.setdefault(destination, []).append(key)
        for destination, keys in groups.items():
            count += self.store.accept(keys, destination,
                                       add_mapping=self.owner.legacy.confirm_learning_candidate,
                                       add_mappings=getattr(self.owner.legacy, "confirm_learning_candidates", None))
            added += self.store.added_count
            errors.extend(self.store.errors)
        if errors:
            raise ValueError('；'.join(errors))
        return count, added

    def commit(self, identities) -> None:
        """``accept``, then the page follows and says what happened."""
        if not identities:
            return
        message = ''
        try:
            count, _added = self.accept(identities)
            message = str(tr('记住了 {count} 个词', count=count)) if count else ''
        except (OSError, ValueError, TypeError) as exc:
            message = str(tr('没记住，词还留着：{reason}', reason=exc))
        finally:
            # A formal write may have succeeded just before a ledger IO failure.
            self._changed()
        if message:
            self.owner._show_toast(message, 6000)

    def edit_entry(self, key: str, done=lambda: None) -> None:
        """Change one waiting word; ``done()`` once the window is closed."""
        row = self.entries.get(key)
        if row is None:
            return
        dialog = QDialog(self.owner)
        bind_text(dialog, '改一改这个词', property='windowTitle')
        dialog.resize(520, 240)
        form = QFormLayout(dialog)
        source, target = QLineEdit(row['original_term']), QLineEdit(row['corrected_term'])
        destination = QComboBox()
        destination.addItem(str(tr('选一本词库')), "")
        for identity, name in self.names.items():
            destination.addItem(name, identity)
        destination.setCurrentIndex(max(0, destination.findData(row.get('glossary_id', ''))))
        form.addRow(bind_text(QLabel(), '常听成（可以不填）'), source)
        form.addRow(bind_text(QLabel(), '该写成'), target)
        form.addRow(bind_text(QLabel(), '记进哪本'), destination)
        error = QLabel()
        error.setWordWrap(True)
        form.addRow(error)
        buttons = QHBoxLayout()
        save, confirm = bind_text(QPushButton(), '改好了'), bind_text(QPushButton(), '改好并记住')
        buttons.addStretch(1)
        buttons.addWidget(save)
        buttons.addWidget(confirm)
        form.addRow(buttons)

        def submit(commit=False):
            try:
                self.store.edit_candidate(key, source.text(), target.text(), destination.currentData())
            except (OSError, ValueError) as exc:
                error.setText(str(exc))
                return
            self.refresh()
            if commit:
                self.commit([key])
                if key in self.entries:
                    error.setText(self.entries[key].get('last_error') or str(tr('还没写进词库，看看上面填的对不对')))
                    return
            dialog.accept()

        save.clicked.connect(lambda: submit(False))
        confirm.clicked.connect(lambda: submit(True))
        dialog.finished.connect(lambda _code: done())
        self.editor = dialog
        self.edit_source, self.edit_target, self.edit_destination = source, target, destination
        self.edit_save, self.edit_confirm = save, confirm
        dialog.show()

    def open_history(self):
        """Words older versions wrote on their own: the user picks what is not wanted."""
        key = self.owner._library_key()
        payload = self.owner.legacy.load_learned_term_payload()
        games = payload.get('games', {})
        identity = self.owner.legacy._glossary_entry_key(key, games)
        rows = [row for row in games.get(identity, {}).get('mappings', ()) if suspected_legacy(row)]
        name = str(games.get(identity, {}).get('game') or identity)
        if not rows:
            self.owner._show_toast(str(tr('《{name}》里没有以前自动记下的词', name=name)), 3200)
            return
        dialog = QDialog(self.owner)
        bind_text(dialog, '以前自动记下的词', property='windowTitle')
        dialog.resize(620, 380)
        layout = QVBoxLayout(dialog)
        hint = bind_text(QLabel(), '《{name}》里有 {count} 个词说不清是谁记下的。勾上不放心的，再选怎么处理；原来的记录都会留着。',
                         name=name, count=len(rows))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        listing = QListWidget()
        for row in rows:
            item = QListWidgetItem(f"{row.get('from')} → {row.get('to')}　{row.get('origin') or tr('来源不明')}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            listing.addItem(item)
        layout.addWidget(listing)
        actions = QHBoxLayout()
        actions.addStretch(1)
        layout.addLayout(actions)

        def apply(ignore):
            keys = [(row.get('from'), row.get('to')) for i, row in enumerate(rows)
                    if listing.item(i).checkState() == Qt.CheckState.Checked]
            if not keys:
                return
            try:
                self.owner.legacy.review_legacy_mappings(identity, keys, ignore=ignore)
                self.store.sync_legacy(self.owner.legacy)
            except (OSError, ValueError) as exc:
                hint.setText(str(tr('没处理成，原来的记录都还在：{reason}', reason=exc)))
                self._changed()
                return
            self._changed()
            dialog.accept()

        for label, ignore in (("放到「等你点头」里", False), ("不要了", True)):
            button = bind_text(QPushButton(), label)
            button.clicked.connect(lambda _checked=False, ignored=ignore: apply(ignored))
            actions.addWidget(button)
        self.history_dialog = dialog
        dialog.show()
