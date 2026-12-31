"""Lazy, in-place personal sound view for StudioMediaPoolPanel."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import threading
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .asset_vault_grid import ROLE, VaultGrid, VaultModel, VaultPictures
from .sound_shelf import SoundShelf

PICK = 'personal_sound'
ERROR = (OSError, ValueError, RuntimeError, sqlite3.Error)


class _Sounds(VaultGrid):
    def startDrag(self, actions):
        from .asset_vault_ui import drag_file
        row = self.currentIndex().data(ROLE)
        if row:
            try:
                marks = self.shelf.selection(row)
                drag_file(self, row['path'], selection=marks,
                          picture=self.viewport().grab(self.visualRect(self.currentIndex())))
            except ERROR as exc:
                self.shelf.say(str(exc))


class _Pictures(VaultPictures):
    def _picture(self, row):
        self.vault.require_pick(row['id'], row['path'])
        return super()._picture(row)


def validate_pick(page, path, marks):
    panel = getattr(page.media_pool_panel, 'sound_shelf', None)
    uid = marks.get(PICK)
    if not panel or type(uid) is not int or marks.get('mode') != 'audio':
        raise ValueError('音效选择已过期，请在个人音效里重新拖动')
    if page.project is None or page.project.studio_state.get('nestedEditor'):
        raise ValueError('请在父序列的音轨添加音效')
    try:
        panel.vault.require_pick(uid, path)
    except ERROR as exc:
        raise ValueError(str(exc)) from exc
    return panel


def note_use(panel, uid):
    try:
        panel.vault.used(uid)
    except ERROR as exc:
        panel.say(f'最近使用记录写入失败 · {exc}')


def show_sounds(pool):
    try:
        if pool.sound_shelf is None:
            shelf = SoundPanel(pool)
            pool.layout().insertWidget(pool.layout().indexOf(pool.assets), shelf, 1)
            pool.sound_shelf = shelf
        pool.sound_shelf.enter()
    except ERROR as exc:
        pool._notice(f'打开个人音效失败 · {exc}')


class SoundPanel(QWidget):
    indexed = Signal(object)

    def __init__(self, pool):
        super().__init__(pool)
        self.setObjectName('personalSoundShelf')
        self.pool, self.page, self.vault = pool, pool.page, SoundShelf()
        self.hidden_pool = []
        self.stop = None
        self.closed = False
        self.audition = None
        self.audition_timer = QTimer(self, interval=60)
        self.audition_timer.timeout.connect(self._play_when_ready)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.back = QPushButton('‹  工程素材')
        self.back.clicked.connect(self.leave)
        top.addWidget(self.back)
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        self.heading = QLabel('个人音效')
        self.heading.setStyleSheet(f'color: {theme_definition(theme_key()).text}')
        top.addWidget(self.heading, 1)
        self.add = pool._icon_button('fa5s.plus', '选择本机音效文件或文件夹', self.add_menu)
        top.addWidget(self.add)
        layout.addLayout(top)
        tools = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setObjectName('mediaPoolSearch')
        self.query.setPlaceholderText('搜音效名、拼音或标签')
        self.query.setClearButtonEnabled(True)
        tools.addWidget(self.query, 1)
        self.star = pool._icon_button('fa5s.star', '只看收藏', self.refresh)
        self.recent = pool._icon_button('fa5s.history', '最近试听或加入的 100 项', self.refresh)
        for button in (self.star, self.recent):
            button.setCheckable(True)
            tools.addWidget(button)
        layout.addLayout(tools)
        self.pictures = _Pictures(self.vault, self, workers=1)
        self.model = VaultModel(self.vault, self)
        self.grid = _Sounds(self.pictures, self)
        self.grid.shelf = self
        self.grid.setModel(self.model)
        self.grid.preview_requested.connect(self.preview)
        self.grid.favorite_requested.connect(self.favorite)
        self.grid.insert_requested.connect(self.insert)
        self.grid.menu_requested.connect(self.menu)
        layout.addWidget(self.grid, 1)
        self.empty = QPushButton('选择本机音效…')
        self.empty.clicked.connect(self.add_menu)
        layout.addWidget(self.empty)
        controls = QHBoxLayout()
        self.listen = QPushButton('试听')
        self.listen.clicked.connect(lambda: self.preview(self.row(), play=True))
        self.insert_button = QPushButton('加入播放头')
        self.insert_button.clicked.connect(lambda: self.insert(self.row()))
        self.tag = pool._icon_button('fa5s.tag', '编辑音效标签', lambda: self.tags(self.row()))
        self.remove = pool._icon_button('fa5s.minus', '移出索引，保留原文件', lambda: self.forget(self.row()))
        for control in (self.listen, self.insert_button, self.tag, self.remove):
            controls.addWidget(control)
        layout.addLayout(controls)
        self.status = QLabel()
        self.status.setObjectName('mediaPoolMeta')
        self.status.setTextFormat(Qt.PlainText)
        self.status.setMinimumWidth(0)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self, singleShot=True, interval=140)
        self.timer.timeout.connect(self.refresh)
        self.query.textChanged.connect(lambda *_: self.timer.start())
        self.indexed.connect(self._complete, Qt.QueuedConnection)
        self.grid.selectionModel().currentChanged.connect(self._sync)
        self.hide()

    def say(self, text):
        self.status.setText(str(text))
        self.status.setToolTip(str(text))

    def enter(self):
        if not self.hidden_pool:
            p = self.pool
            p._keyboard_preview.stop()
            controls = [p.search, p.find_recordings, p.filter_button, p.thumbnail_button, p.list_button,
                        p.plus_button, p.assets, p.asset_count]
            self.hidden_pool = [c for c in controls if not c.isHidden()]
            for control in self.hidden_pool:
                control.hide()
        self.show()
        self.refresh()
        self.query.setFocus()

    def leave(self):
        self.stop_audition()
        self.hide()
        for item in self.hidden_pool:
            item.show()
        self.hidden_pool.clear()
        self.pool.assets.timer.start()

    def row(self):
        return self.grid.currentIndex().data(ROLE)

    def _sync(self, *_):
        enabled = bool(self.row())
        for control in (self.listen, self.insert_button, self.tag, self.remove):
            control.setEnabled(enabled)
        self.insert_button.setEnabled(enabled and self.page.project is not None)

    def refresh(self, *_):
        if self.closed:
            return
        previous = self.row() or {}
        query, favorite = self.query.text(), self.star.isChecked()
        if self.recent.isChecked():
            rows = self.vault.recent(query, favorite=favorite)
            self.model.beginResetModel()
            self.model.rows, self.model.total = rows, len(rows)
            self.model.endResetModel()
        else:
            self.model.load(query, 'sfx', favorite, len(self.model.rows))
        self.empty.setVisible(self.vault.count() == 0)
        self.grid.setVisible(self.vault.count() > 0)
        if self.model.rows:
            index = max(0, self.model.row_of(previous.get('id')))
            self.grid.setCurrentIndex(self.model.index(index, 0))
        self._sync()
        self.say(f'{self.model.total} 项 · 单击看波形，双击加入播放头，或拖到音轨' if self.model.total else
                 '没有匹配的音效' if self.vault.count() else '只索引你选择的本机音频。移出索引不会删除文件。')

    def add_menu(self):
        if self.stop:
            self.stop.set()
            self.say('正在停止…')
            return
        menu = self.pool._menu()
        menu.addAction('选择音效文件…', self.choose_files)
        menu.addAction('选择文件夹（含子目录）…', self.choose_folder)
        self.pool._popup(menu, self.add)

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '选择个人音效', '',
                                                '音频 (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aiff)')
        if paths:
            self.start(files=paths)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, '仅索引所选文件夹内的音频（含子目录）')
        if path:
            self.start(folder=path)

    def start(self, **selection):
        if self.stop or self.closed:
            return
        self.stop = stop = threading.Event()
        self.add.setToolTip('停止索引')
        self.say('正在索引所选音效，再点＋可停止…')
        vault = self.vault

        def work():
            try:
                result = vault.index(**selection, stopped=stop.is_set)
            except Exception as exc:
                result = exc
            try:
                self.indexed.emit(result)
            except RuntimeError:
                pass

        threading.Thread(target=work, name='personal-sound-index', daemon=True).start()

    def _complete(self, result):
        self.stop = None
        if not self.closed:
            self.add.setToolTip('选择本机音效文件或文件夹')
            self.pictures.memory.clear()
            self.pictures.failed.clear()
            self.pictures.durations.clear()
            self.refresh()
            self.say(str(result) if isinstance(result, Exception) else f'已核对 {result} 个音效 · 未复制媒体')

    def _matches(self, row):
        monitor = self.page.source_monitor
        return bool(monitor.asset and os.path.normcase(monitor.asset.canonical_source) == os.path.normcase(row['path']))

    def selection(self, row):
        self.vault.require_pick(row['id'], row['path'])
        marks = self.page.source_monitor.library_selection('audio') if self._matches(row) else dict(
            mode='audio', in_ms=None, out_ms=None, stream_index=None)
        return dict(marks, personal_sound=row['id'])

    def preview(self, row, *, play=False):
        if not row:
            return
        from .studio_source_monitor import open_source_file
        try:
            self.vault.require_pick(row['id'], row['path'])
            monitor = self.page.source_monitor
            if play and self._matches(row) and not monitor.paused:
                self.stop_audition()
                monitor.pause()
                return
            self.stop_audition()
            monitor = open_source_file(self.page, row['path'])
            note_use(self, row['id'])
            self.say(Path(row['path']).name + '  ·  ' + '、'.join(row.get('tags') or []))
            if play:
                self.audition = row, monitor.source_token, time.monotonic() + 12
                self.audition_timer.start()
                self.listen.setText('停止')
        except ERROR as exc:
            self.say(str(exc))

    def _play_when_ready(self):
        monitor = self.page.source_monitor
        row, token, end = self.audition
        if token != monitor.source_token or monitor.closed or not self.isVisible():
            self.stop_audition()
        elif end and time.monotonic() > end:
            self.stop_audition()
            self.say('试听准备超时，请检查源监视器提示')
        elif not monitor.loading:
            if not self._matches(row) or not monitor.controller:
                self.stop_audition()
                self.say('无法试听，请检查文件或源监视器提示')
            elif end:
                monitor.play_selection()
                self.audition = row, token, None
            elif monitor.paused:
                self.stop_audition()

    def stop_audition(self):
        self.audition_timer.stop()
        if self.audition and self.audition[1] == self.page.source_monitor.source_token:
            self.page.source_monitor.pause()
        self.audition = None
        self.listen.setText('试听')

    def insert(self, row):
        from .asset_vault_ui import queue_insert
        if not row:
            return
        try:
            marks = self.selection(row)
            validate_pick(self.page, row['path'], marks)
            if not queue_insert(self.page, row['path'], selection=marks):
                raise ValueError('没有打开的工程或文件已失联')
            self.say('正在加入播放头…')
        except ERROR as exc:
            self.say(str(exc))

    def favorite(self, row):
        if row:
            self.vault.edit(row['id'], favorite=not row['favorite'])
            self.refresh()

    def tags(self, row):
        if row:
            text, ok = QInputDialog.getText(self, '音效标签', '以逗号分隔', text=', '.join(row['tags']))
            if ok:
                self.vault.edit(row['id'], tags=text.replace('，', ',').split(','))
                self.refresh()

    def forget(self, row):
        if row:
            if self._matches(row):
                self.stop_audition()
            self.vault.forget(row['id'])
            self.refresh()
            self.say('已移出个人音效 · 原文件和时间线不变')

    def menu(self, row, pos):
        menu = self.pool._menu()
        if row:
            menu.addAction('试听选段', lambda: self.preview(row, play=True))
            menu.addAction('加入播放头', lambda: self.insert(row))
            menu.addAction('取消收藏' if row['favorite'] else '收藏', lambda: self.favorite(row))
            menu.addAction('编辑标签…', lambda: self.tags(row))
            menu.addAction('移出索引 · 保留原文件', lambda: self.forget(row))
            menu.addSeparator()
        menu.addAction('选择音效文件…', self.choose_files)
        menu.addAction('选择文件夹（含子目录）…', self.choose_folder)
        menu.exec(pos)
        menu.deleteLater()

    def shutdown(self):
        self.closed = True
        self.stop_audition()
        if self.stop:
            self.stop.set()
        self.pictures.close()
