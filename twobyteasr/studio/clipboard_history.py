"""Local, foreground-only Studio clipboard. Nothing observes other applications."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QMimeData, QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout

from ..design.studio_theme import apply_secondary_surface_theme
from ..projects import request_log

from ..timeline.source_selection import SOURCE_MIME, SourceInsertCommand, SourceSelection, resolve_insert_targets
from .caption_clipboard import MIME as CAPTION_MIME
from .local_asset_vault import tools_dir

STYLE_MIME = 'application/x-2byteasr-style-recipe+json'
MAX_ITEM = 8 * 1024 * 1024
LABELS = {'text':'文本模板', 'color':'色值', 'image':'图片', 'source':'时间轴片段', 'caption':'字幕段', 'style':'样式配方'}


def _unpack(mime):
    """``(kind, title, bytes)`` of what was copied, a picture as it is: reading the clipboard is the window's work."""
    if mime is None or any('passwordmanagerhint' in fmt.casefold() or 'excludeclipboardcontentfrommonitorprocessing' in fmt.casefold()
                           or ('canincludeinclipboardhistory' in fmt.casefold() and not any(bytes(mime.data(fmt)))) for fmt in mime.formats()):
        return None
    for kind, fmt in [('caption', CAPTION_MIME), ('source', SOURCE_MIME), ('style', STYLE_MIME)]:
        if mime.hasFormat(fmt):
            raw = bytes(mime.data(fmt))
            if not raw or len(raw) > MAX_ITEM:
                return None
            try:
                data = json.loads(raw)
                if kind == 'caption':
                    title = ' · '.join(str(row['cue']['text']) for row in data['rows'])
                elif kind == 'source':
                    title = f'{data["asset_id"]} · {data["source_in_ms"]}–{data["source_out_ms"]} ms'
                else:
                    title = str(data['style'].get('name') or data.get('effect_id') or LABELS[kind])
            except (ValueError, KeyError, TypeError, AttributeError):
                return None
            return kind, title[:1000], raw
    if mime.hasImage():
        image = mime.imageData()
        if isinstance(image, QPixmap):
            image = image.toImage()
        if not isinstance(image, QImage) or image.isNull() or image.sizeInBytes() > 64 * 1024 * 1024:
            return None
        return 'image', f'图片 / 截图 · {image.width()} × {image.height()}', image
    elif mime.hasText():
        text = mime.text()
        if not text.strip() or len(text) > MAX_ITEM:
            return None
        color = re.fullmatch(r'#(?:[\da-fA-F]{3,4}|[\da-fA-F]{6}|[\da-fA-F]{8})', text.strip())
        return 'color' if color else 'text', text[:1000], text.encode('utf8')
    return None


class ClipboardStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else tools_dir() / 'clipboard.sqlite3'

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute('CREATE TABLE IF NOT EXISTS clips(id TEXT PRIMARY KEY, kind TEXT, title TEXT, data BLOB, stamp INTEGER, pin INTEGER DEFAULT 0)')
        return connection

    def record(self, mime):
        item = _unpack(mime)
        return self.keep(item) if item else None

    def keep(self, item):
        kind, title, data = item
        if isinstance(data, QImage):
            buffer = QBuffer(); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            data = bytes(buffer.data()) if data.save(buffer, 'PNG') else b''
        if not data or len(data) > MAX_ITEM:
            return None
        identity = hashlib.sha256(kind.encode() + data).hexdigest()
        connection = self._open()
        try:
            with connection:
                connection.execute('INSERT INTO clips(id,kind,title,data,stamp) VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET stamp=excluded.stamp',
                                   (identity, kind, title, data, time.time_ns()))
                connection.execute('DELETE FROM clips WHERE pin=0 AND id NOT IN (SELECT id FROM clips WHERE pin=0 ORDER BY stamp DESC LIMIT 120)')
                connection.execute('DELETE FROM clips WHERE pin=0 AND id IN (SELECT id FROM (SELECT id,sum(length(data)) OVER (ORDER BY stamp DESC) AS total FROM clips WHERE pin=0) WHERE total>?)', (64*1024*1024,))
        finally:
            connection.close()
        return identity

    def rows(self, query=''):
        connection = self._open()
        try:
            return [dict(row) for row in connection.execute('SELECT id,kind,title,pin FROM clips ORDER BY pin DESC,stamp DESC')
                    if query.casefold() in (row['title'] + LABELS[row['kind']]).casefold()]
        finally:
            connection.close()

    def pin(self, identity):
        connection = self._open()
        try:
            with connection:
                connection.execute('UPDATE clips SET pin=1-pin WHERE id=?', (identity,))
        finally:
            connection.close()

    def remove(self, identity):
        connection = self._open()
        try:
            with connection:
                connection.execute('DELETE FROM clips WHERE id=?', (identity,))
        finally:
            connection.close()

    def mime(self, identity):
        connection = self._open()
        try:
            row = connection.execute('SELECT kind,data FROM clips WHERE id=?',(identity,)).fetchone()
        finally:
            connection.close()
        if not row:
            raise ValueError('此记录已删除')
        kind, data = row
        mime = QMimeData()
        if kind == 'image':
            mime.setImageData(QImage.fromData(data, 'PNG'))
        elif kind in ('color', 'text'):
            mime.setText(data.decode('utf8'))
        else:
            mime.setData({'style':STYLE_MIME, 'caption':CAPTION_MIME, 'source':SOURCE_MIME}[kind], data)
        return kind, mime


class ClipboardListener(QObject):
    failed = Signal(str)

    def __init__(self, page, store=None):
        super().__init__(page)
        self.page, self.store = page, store or ClipboardStore()
        self.failed.connect(lambda error: page._show_studio_hint(f'剪贴板历史无法保存：{error}'))
        QApplication.clipboard().dataChanged.connect(self.changed)

    def changed(self):
        page, window = self.page, QApplication.activeWindow()
        focus = QApplication.focusWidget()
        if not window or not page.isVisible() or not (window == page.window() or page.isAncestorOf(window)):
            return
        if isinstance(focus, QLineEdit) and focus.echoMode() != QLineEdit.EchoMode.Normal:
            return
        item = _unpack(QApplication.clipboard().mimeData())
        if item is None:
            return

        def keep():
            # Not by the window: on a busy disk a copied line took it 0.4 s, a picture is packed as PNG besides.
            try:
                self.store.keep(item)
            except (OSError, sqlite3.Error) as error:
                try:
                    self.failed.emit(str(error))
                except RuntimeError:
                    pass                    # the page is gone
        request_log.run(keep)


def copy_style(page):
    if not page._shortcut_copy_style() or not page._copied_style_payload:
        return False
    payload = dict(page._copied_style_payload)
    payload['style'] = asdict(payload['style'])
    mime = QMimeData(); mime.setData(STYLE_MIME, json.dumps(payload, ensure_ascii=False).encode('utf8'))
    QApplication.clipboard().setMimeData(mime)
    return True


def copy_clip(page):
    from .studio_source_monitor import source_mime
    if not page.project:
        return False
    _track, clip = page._selected_video_clip()
    mode = 'video'
    if clip is None:
        chosen = page.timeline.selected_audio_clip_ids
        clip = next((row for track in page.project.audio_tracks for row in track.clips if row.id in chosen), None)
        mode = 'audio'
    if not clip:
        page._show_studio_hint('请先选择视频或音频片段'); return False
    selection = SourceSelection(clip.asset_id, clip.source_in_ms, clip.source_out_ms, mode, getattr(clip, 'stream_index', 0) or 0)
    QApplication.clipboard().setMimeData(source_mime(page.project, selection)); return True


def paste(page, target, store, identity):
    from .asset_vault_ui import queue_insert
    from .caption_clipboard import paste_captions, put_captions
    from .studio_source_monitor import selection_from_mime
    from ..projects.studio_project import SubtitleStyle
    kind, mime = store.mime(identity)
    if kind in ('text', 'color') and target is not None and (page.isAncestorOf(target) or target is page):
        if isinstance(target, QLineEdit) and not target.isReadOnly():
            target.insert(mime.text()); return True
        if hasattr(target, 'insertPlainText') and not target.isReadOnly():
            target.insertPlainText(mime.text()); return True
    if page.project and kind == 'source':
        selection = selection_from_mime(page.project, mime)
        head = page.timeline.playhead_ms
        page.undo_stack.push(SourceInsertCommand(page.project, selection, head, *resolve_insert_targets(page.project, selection, head)))
        return True
    if page.project and kind == 'style' and page.selected_cue_id:
        payload = json.loads(bytes(mime.data(STYLE_MIME)))
        payload['style'] = SubtitleStyle(**payload['style'])
        page._copied_style_payload = payload
        return page._shortcut_paste_style()
    if page.project and kind == 'image':
        path = store.path.parent / 'pasted-images' / (identity + '.png'); path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() and not mime.imageData().save(str(path), 'PNG'):
            raise OSError('无法保存图片')
        return queue_insert(page, path, pip=True)
    if page.project and kind == 'caption':
        put_captions(page, bytes(mime.data(CAPTION_MIME)))
        return paste_captions(page)
    QApplication.clipboard().setMimeData(mime)
    page._show_studio_hint('已复制到剪贴板；请在目标输入框粘贴')
    return True


class ClipboardDrawer(QDialog):
    _stored = Signal()

    def __init__(self, store, callback, parent=None):
        super().__init__(parent)
        # What was copied a moment ago is usually kept by now. On a stuck disk the list opens without it and gets it later.
        self._stored.connect(self.refresh)
        if not request_log.flush(.2):
            request_log.run(self._stored.emit)
        self.store, self.callback = store, callback
        self.setWindowTitle('剪贴板历史'); self.resize(510, 400)
        self.query, self.items = QLineEdit(), QListWidget()
        self.query.setPlaceholderText('查找历史 · 1–9 粘贴当前列表对应项')
        layout = QVBoxLayout(self); layout.addWidget(self.query); layout.addWidget(self.items)
        self.info = QLabel('仅记录本工作台前台的复制操作'); layout.addWidget(self.info)
        buttons = QHBoxLayout(); layout.addLayout(buttons)
        for label, handler in [('置顶 / 取消置顶',store.pin),('删除记录',store.remove)]:
            button = QPushButton(label); buttons.addWidget(button)
            button.clicked.connect(lambda checked=False, change=handler: self.change(change))
        for widget in (self.query,self.items):
            widget.installEventFilter(self)
        self.query.textChanged.connect(self.refresh); self.items.itemDoubleClicked.connect(lambda *_: self.choose(self.items.currentRow()))
        apply_secondary_surface_theme(self)
        self.refresh()

    def change(self, action):
        index = self.items.currentRow()
        if index >= 0:
            action(self.matches[index]['id']); self.refresh()

    def refresh(self, *_):
        self.matches = self.store.rows(self.query.text()); self.items.clear()
        for index, row in enumerate(self.matches):
            self.items.addItem(f'{index+1}. {"★ " if row["pin"] else ""}{LABELS[row["kind"]]}　{row["title"][:100]}')
        self.items.setCurrentRow(0)

    def choose(self, index):
        if 0 <= index < len(self.matches):
            try:
                if self.callback(self.matches[index]['id']) is not False:
                    self.accept()
            except (TypeError, ValueError, KeyError, OSError, sqlite3.Error) as error:
                self.info.setText(str(error))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and not event.modifiers():
            key = event.key()
            if Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
                self.choose(key - Qt.Key.Key_1); return True
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                self.choose(self.items.currentRow()); return True
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.items.setCurrentRow(max(0,min(self.items.count()-1,self.items.currentRow() + (1 if key == Qt.Key.Key_Down else -1)))); return True
        return super().eventFilter(watched,event)


def open_clipboard(page):
    target, store = QApplication.focusWidget(), page.clipboard_listener.store
    dialog = ClipboardDrawer(store, lambda identity: paste(page, target, store, identity), page)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose); dialog.open(); dialog.query.setFocus()
    return dialog
