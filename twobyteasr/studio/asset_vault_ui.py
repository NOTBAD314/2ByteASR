"""Studio media shelf and explicit import + insert (ordinary imports remain pool-only)."""
import copy
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QEvent, QIODevice, QMimeData, QObject, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDrag, QIcon, QImageReader, QPixmap, QUndoCommand
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from .local_asset_vault import AssetVault, VaultWatcher

VAULT_MIME = 'application/x-2byteasr-vault-file'
PIN_MIME = 'application/x-2byteasr-pin-file'
KINDS = {'sfx': '音效', 'bgm': '配乐', 'sticker': '表情贴纸', 'green': '绿幕视频', 'video': '视频', 'image': '图片'}
ROLE = Qt.ItemDataRole.UserRole


class VaultInsert(QUndoCommand):
    def __init__(self, project, path, identity, position, pip=False):
        from ..timeline.source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets
        from ..timeline.studio_media_commands import MediaPoolAssetsCommand
        from ..timeline.studio_media_pool import add_media_asset
        from .studio_media_pool_ui import StudioMediaPoolPanel
        super().__init__('贴图加入画中画' if pip else '从本机素材库加入时间线')
        staging = copy.copy(project)
        staging.media_pool = copy.deepcopy(project.media_pool)
        staging.studio_state = dict(project.studio_state)
        staging.studio_state['source_monitor'] = copy.deepcopy(staging.studio_state.get('source_monitor', {}))
        video, audio = StudioMediaPoolPanel._metadata_dicts(identity)
        from ..media.animated_gif import is_frame_image
        duration = int(identity.get('duration_ms') or 0)
        if is_frame_image(path) and Path(path).suffix.lower() not in {'.gif', '.webp'}:
            duration = duration or 3000
            video['has_video'], audio['has_audio'] = True, False
        asset = add_media_asset(staging, path, fingerprint=str(identity.get('fingerprint') or ''),
                                duration_ms=duration, video_metadata=video, audio_metadata=audio, materialize_audio=False)
        selection = SourceSelection.capture(staging, asset.asset_id, 'video' if pip else 'auto')
        targets = resolve_insert_targets(staging, selection, position)
        self.pool = MediaPoolAssetsCommand(project, staging.media_pool) if staging.media_pool != project.media_pool else None
        self.insert = SourceInsertCommand(staging, selection, position, *targets)
        self.insert.project = project
        if pip:
            track = next(track for track in self.insert.after[0] if track.id == self.insert.placement['video_track_id'])
            clip = next(clip for clip in track.clips if clip.asset_id == asset.asset_id and clip.timeline_in_ms == position)
            clip.transform.scale_x = clip.transform.scale_y = .4
            clip.transform.position_x = clip.transform.position_y = .73

    def redo(self):
        if self.pool:
            self.pool.redo()
        self.insert.redo()

    def undo(self):
        self.insert.undo()
        if self.pool:
            self.pool.undo()


def queue_insert(page, path, pip=False):
    panel = getattr(page, 'media_pool_panel', None)
    if panel is None or page.project is None or not Path(path).is_file():
        return False
    panel.import_paths([path], insert_at=int(page.timeline.playhead_ms), pip=pip)
    return True


class VaultDrop(QObject):
    def __init__(self, page, target):
        super().__init__(target)
        self.page = page
        target.installEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return False
        mime = event.mimeData()
        for fmt in (VAULT_MIME, PIN_MIME):
            if mime.hasFormat(fmt) and self.page.project:
                if kind == QEvent.Type.Drop:
                    path = bytes(mime.data(fmt)).decode('utf8', errors='replace')
                    if not queue_insert(self.page, path, fmt == PIN_MIME):
                        event.ignore()
                        return True
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                return True
        return False


def drag_file(widget, path, fmt=VAULT_MIME):
    drag = QDrag(widget)
    mime = QMimeData()
    mime.setData(fmt, str(path).encode('utf8'))
    drag.setMimeData(mime)
    drag.exec(Qt.DropAction.CopyAction)


class Results(QListWidget):
    def startDrag(self, supported):
        if self.currentItem():
            drag_file(self, self.currentItem().data(ROLE)['path'])


class MediaPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.image.setMaximumHeight(105)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.layout_box.addWidget(self.image)
        self.player = self.screen = None
        self.active = None
        self.hide()

    def play(self, row, vault=None):
        self.stop()
        self.active = (row, vault)
        if not Path(row['path']).is_file():
            return
        self.show()
        if row['kind'] in ('image', 'sticker'):
            reader = QImageReader(row['path'])
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(QSize(280, 105), Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if not image.isNull():
                self.image.setMinimumHeight(min(105, image.height()))
                self.setMinimumHeight(self.image.minimumHeight())
                self.image.setPixmap(QPixmap.fromImage(image))
                self._cache_image(image)
                if not reader.supportsAnimation():
                    return
        if self.player is None:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtMultimediaWidgets import QVideoWidget
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.audio.setVolume(.35)
            self.player.setAudioOutput(self.audio)
            self.screen = QVideoWidget(self)
            self.screen.setMaximumHeight(105)
            self.layout_box.addWidget(self.screen)
            self.player.setVideoOutput(self.screen)
            self.player.durationChanged.connect(self._duration)
            self.screen.videoSink().videoFrameChanged.connect(self._frame)
            self.player.errorOccurred.connect(lambda *_: self.image.setText(self.player.errorString()))
        self.image.setText(Path(row['path']).name)
        self.screen.setVisible(row['kind'] not in ('sfx', 'bgm'))
        if not self.screen.isHidden():
            self.screen.setMinimumHeight(105)
            self.setMinimumHeight(105 + self.image.sizeHint().height() + self.layout_box.spacing())
        self.need_frame = True
        self.player.setSource(QUrl.fromLocalFile(row['path']))
        self.player.play()

    def _duration(self, value):
        if self.active and value > 0:
            row, vault = self.active
            if vault and Path(self.player.source().toLocalFile()) == Path(row['path']):
                vault.cache(row['id'], row['modified'], duration_ms=value)

    def _frame(self, frame):
        if self.active and self.need_frame and frame.isValid():
            self.need_frame = False
            image = frame.toImage()
            if not image.isNull():
                self._cache_image(image.scaledToHeight(88, Qt.TransformationMode.SmoothTransformation))

    def _cache_image(self, image):
        row, vault = self.active
        if vault:
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if image.save(buffer, 'PNG'):
                vault.cache(row['id'], row['modified'], thumbnail=bytes(data))

    def stop(self):
        self.active = None
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
            self.screen.hide()
        self.image.clear()
        self.image.setMinimumHeight(0)
        self.setMinimumHeight(0)
        self.hide()


class VaultPanel(QWidget):
    def __init__(self, page, vault=None, parent=None):
        super().__init__(parent)
        self.page, self.vault = page, vault or AssetVault()
        self.monitor = VaultWatcher(self.vault, self)
        self.monitor.changed.connect(self.refresh)
        layout = QVBoxLayout(self)
        self.query = QLineEdit(placeholderText='搜素材名、拼音、首字母或标签')
        layout.addWidget(self.query)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.kinds = QComboBox()
        self.kinds.addItem('全部类型', None)
        for key, name in KINDS.items():
            self.kinds.addItem(name, key)
        row.addWidget(self.kinds)
        self.favorites = QCheckBox('仅收藏')
        row.addWidget(self.favorites)
        self.listing = Results()
        self.listing.setMouseTracking(True)
        self.listing.setDragEnabled(True)
        layout.addWidget(self.listing, 1)
        self.preview = MediaPreview(self)
        layout.addWidget(self.preview)
        self.hover = QTimer(self, singleShot=True, interval=320)
        self.hover.timeout.connect(self._play_hover)
        self.hovered = None
        self.listing.viewport().installEventFilter(self)
        self.listing.itemEntered.connect(self._hover)
        self.listing.itemDoubleClicked.connect(lambda item: queue_insert(page, item.data(ROLE)['path']))
        for controls in ((('挂载目录', self.mount), ('卸载目录', self.unmount), ('刷新', self.rescan)),
                         (('加入播放头', self.insert), ('收藏 / 取消', self.favorite), ('标签', self.tags))):
            tools = QHBoxLayout()
            layout.addLayout(tools)
            for label, action in controls:
                button = QPushButton(label)
                button.clicked.connect(action)
                tools.addWidget(button)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.monitor.failed.connect(self.status.setText)
        self.query.textChanged.connect(self.refresh)
        self.kinds.currentIndexChanged.connect(self.refresh)
        self.favorites.toggled.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.listing.clear()
        for row in self.vault.search(self.query.text(), kind=self.kinds.currentData(), favorite=self.favorites.isChecked(), limit=100):
            item = QListWidgetItem(('★ ' if row['favorite'] else '') + Path(row['path']).name + '  ·  ' + KINDS[row['kind']])
            item.setToolTip(row['path'] + '\n' + ' · '.join(row['tags']))
            item.setData(ROLE, row)
            self.listing.addItem(item)
        self.status.setText(f'{len(self.vault.roots())} 个目录 · 显示 {self.listing.count()} 个匹配')

    def _hover(self, item):
        self.hovered = item.data(ROLE)
        self.hover.start()

    def _play_hover(self):
        if self.hovered and self.isVisible():
            self.preview.play(self.hovered, self.vault)
            current = self.listing.itemAt(self.listing.viewport().mapFromGlobal(self.cursor().pos()))
            if current and current.data(ROLE)['id'] == self.hovered['id']:
                data = self.vault.thumbnail(self.hovered['id'])
                if data:
                    pixmap = QPixmap()
                    pixmap.loadFromData(data)
                    current.setIcon(QIcon(pixmap))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Leave:
            self.hover.stop()
            self.preview.stop()
        return super().eventFilter(watched, event)

    def hideEvent(self, event):
        self.hover.stop()
        self.preview.stop()
        super().hideEvent(event)

    def mount(self):
        path = QFileDialog.getExistingDirectory(self, '挂载本机素材目录')
        if path:
            try:
                self.monitor.schedule(self.vault.mount(path, False), True)
                self.status.setText('后台建立索引…')
            except (ValueError, OSError) as error:
                self.status.setText(str(error))

    def unmount(self):
        roots = self.vault.roots()
        if roots:
            path, accepted = QInputDialog.getItem(self, '卸载目录', '仅移除索引，不删除源文件', roots, editable=False)
            if accepted:
                self.vault.unmount(path)
                self.monitor._ready('') if not self.monitor.busy else self.refresh()

    def rescan(self):
        for root in self.vault.roots():
            self.monitor.schedule(root, True)

    def selected(self):
        item = self.listing.currentItem()
        return item.data(ROLE) if item else None

    def insert(self):
        if self.selected() and not queue_insert(self.page, self.selected()['path']):
            self.status.setText('请先打开工程，并确认源文件仍存在')

    def favorite(self):
        row = self.selected()
        if row:
            self.vault.edit(row['id'], favorite=not row['favorite'])
            self.refresh()

    def tags(self):
        row = self.selected()
        if row:
            text, accepted = QInputDialog.getText(self, '自定义标签', '以逗号分隔', text=', '.join(row['tags']))
            if accepted:
                self.vault.edit(row['id'], tags=text.replace('，', ',').split(','))
                self.refresh()


def install_tabs(panel, page):
    panel.vault_tabs = QTabWidget(panel)
    container = QVBoxLayout(panel)
    container.setContentsMargins(0, 0, 0, 0)
    container.addWidget(panel.vault_tabs)
    project_tab, vault_tab = QWidget(), QWidget()
    panel.vault_tabs.addTab(project_tab, '本工程素材')
    panel.vault_tabs.addTab(vault_tab, '本机素材库')
    panel.vault_panel = None
    def ensure():
        if panel.vault_panel is None:
            panel.vault_panel = VaultPanel(page, parent=vault_tab)
            QVBoxLayout(vault_tab).addWidget(panel.vault_panel)
        return panel.vault_panel
    panel.ensure_vault = ensure
    panel.vault_tabs.currentChanged.connect(lambda index: ensure() if index == 1 else None)
    return QVBoxLayout(project_tab)
