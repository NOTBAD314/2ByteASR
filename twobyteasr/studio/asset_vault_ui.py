"""本机素材库 page and explicit import + insert (ordinary imports remain pool-only)."""
import copy
import json
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QEvent, QIODevice, QMimeData, QObject, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDrag, QImageReader, QPainter, QPen, QPixmap, QUndoCommand
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..i18n import tr
from ..timeline.history_steps import in_turn
from .local_asset_vault import AssetVault, VaultWatcher

VAULT_MIME = 'application/x-2byteasr-vault-file'
PIN_MIME = 'application/x-2byteasr-pin-file'
# 2026-12-10: a library file previewed in the source monitor carries its I–O range and part with it.
VAULT_RANGE_MIME = 'application/x-2byteasr-vault-range'
KINDS = {'sfx': '音效', 'bgm': '配乐', 'sticker': '表情贴纸', 'green': '绿幕视频', 'video': '视频', 'image': '图片'}
ROLE = Qt.ItemDataRole.UserRole
STILL_MS = 3000         # how long a still picture from the library lasts, as in the media pool
TOOL_FACE, TOOL_RADIUS = 36, 10     # the search field and the buttons beside it (2026-12-20)


def is_library_still(path) -> bool:
    """A picture that does not move (a GIF or WebP may)."""
    from ..media.animated_gif import is_frame_image
    return is_frame_image(path) and Path(path).suffix.lower() not in {'.gif', '.webp'}


def vault_metadata(path, identity):
    """(duration ms, video metadata, audio metadata) of a library file from its probe: a still
    picture lasts ``STILL_MS`` and has no sound, as when it is imported into the media pool."""
    from .studio_media_pool_ui import StudioMediaPoolPanel
    video, audio = StudioMediaPoolPanel._metadata_dicts(identity)
    duration = int(identity.get('duration_ms') or 0)
    if is_library_still(path):
        duration = duration or STILL_MS
        video['has_video'], audio['has_audio'] = True, False
    return duration, video, audio


class VaultInsert(QUndoCommand):
    """Add a file to the media pool and put it on the timeline: one undo step.

    ``selection`` (``in_ms`` / ``out_ms`` / ``mode`` / ``stream_index``, all optional) is what the
    source monitor marked on the file before it was in the pool; without it the whole file goes in."""

    def __init__(self, project, path, identity, position, pip=False, track='', *, selection=None):
        from ..timeline.source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets, source_state
        from ..timeline.studio_media_commands import MediaPoolAssetsCommand
        from ..timeline.studio_media_pool import add_media_asset
        super().__init__('贴图加入画中画' if pip else '从本机素材库加入时间线')
        staging = copy.copy(project)
        staging.media_pool = copy.deepcopy(project.media_pool)
        from ..projects.document_read import state_copy
        staging.studio_state = state_copy(project.studio_state)
        staging.studio_state['source_monitor'] = copy.deepcopy(staging.studio_state.get('source_monitor', {}))
        duration, video, audio = vault_metadata(path, identity)
        asset = add_media_asset(staging, path, fingerprint=str(identity.get('fingerprint') or ''),
                                duration_ms=duration, video_metadata=video, audio_metadata=audio, materialize_audio=False)
        mode = 'auto'
        if selection:
            # Only the staging copy's source state is written; the project's own marks stay as they were.
            state = source_state(staging, asset.asset_id)
            for key in ('in_ms', 'out_ms', 'stream_index'):
                if selection.get(key) is not None:
                    state[key] = int(selection[key])
                elif key in selection:
                    state.pop(key, None)            # "to the end" / "from the start" / the first stream
            mode = str(selection.get('mode') or 'auto')
        selection = SourceSelection.capture(staging, asset.asset_id, 'video' if pip else mode)
        targets = resolve_insert_targets(staging, selection, position, track)
        self.pool = MediaPoolAssetsCommand(project, staging.media_pool) if staging.media_pool != project.media_pool else None
        self.insert = SourceInsertCommand(staging, selection, position, *targets)
        self.insert.project = project
        if pip:
            track = next(track for track in self.insert.after[0] if track.id == self.insert.placement['video_track_id'])
            clip = next(clip for clip in track.clips if clip.asset_id == asset.asset_id and clip.timeline_in_ms == position)
            clip.transform.scale_x = clip.transform.scale_y = .4
            clip.transform.position_x = clip.transform.position_y = .73

    def redo(self):
        in_turn([part for part in (self.pool, self.insert) if part], 'redo')

    def undo(self):
        in_turn([part for part in (self.insert, self.pool) if part], 'undo')


def queue_insert(page, path, pip=False, at=None, track='', selection=None):
    """Read the file in the background, then put it on the timeline: at the playhead, or at ``at`` ms
    on ``track`` when it was dropped there (2026-12-09, user: a drop lands where the pointer is).
    ``selection``: the I–O range and part marked in the source monitor (see ``VaultInsert``)."""
    panel = getattr(page, 'media_pool_panel', None)
    if panel is None or page.project is None or not Path(path).is_file():
        return False
    panel.import_paths([path], insert_at=int(page.timeline.playhead_ms) if at is None else int(at), pip=pip,
                       **(dict(insert_track=track, dropped=True) if at is not None else {}),
                       **(dict(selection=dict(selection)) if selection else {}))
    return True


def range_of(mime):
    """The source-monitor marks a library drag carries, or None for a whole file."""
    if not mime.hasFormat(VAULT_RANGE_MIME):
        return None
    try:
        value = json.loads(bytes(mime.data(VAULT_RANGE_MIME)).decode('utf8'))
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def drop_place(timeline, event):
    """(ms, video track id) under a drop on the timeline; (None, '') on a track name or another widget.

    The time snaps to the playhead and to clip edges like a drop from 本工程素材 (Alt: no snapping).
    """
    point = event.position().toPoint()
    if not hasattr(timeline, '_x_to_time') or point.x() < timeline.TRACK_HEADER_WIDTH:
        return None, ''
    track = timeline._video_track_at(point)
    project = timeline.project
    if not track and project is not None:
        row = timeline._audio_track_at(point)
        track = next((g.video_track_id for g in project.av_track_groups if g.audio_track_id == row), '')
    at = max(0, int(timeline._x_to_time(point.x())))
    if project is not None and not event.modifiers() & Qt.KeyboardModifier.AltModifier:
        from .source_timeline_drop import snapped_start
        at = snapped_start(timeline, project, at, 0)
    return at, track


class DropLine(QWidget):
    """Where a file dragged from 本机素材库 will start: a line at that time, its track tinted."""

    def __init__(self, timeline):
        super().__init__(timeline)
        self.timeline, self.at, self.track = timeline, None, ''
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.hide()

    def place(self, at, track):
        self.at, self.track = at, track
        self.setGeometry(self.timeline.rect())
        self.setVisible(at is not None)
        self.raise_()
        self.update()

    def paintEvent(self, event):
        if self.at is None:
            return
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        timeline = self.timeline
        color = QColor(theme_definition(theme_key()).accent)
        painter = QPainter(self)
        x = round(timeline._time_to_x(self.at))
        row = timeline._video_track_rects().get(self.track)
        if row is not None:
            band = QColor(color)
            band.setAlpha(34)
            painter.fillRect(QRectF(timeline.TRACK_HEADER_WIDTH, row.top(),
                                    timeline._content_right() - timeline.TRACK_HEADER_WIDTH, row.height()), band)
        painter.setPen(QPen(color, 2))
        painter.drawLine(x, timeline.RULER_HEIGHT, x, timeline._stack_bottom())


class VaultDrop(QObject):
    def __init__(self, page, target):
        super().__init__(target)
        self.page = page
        self.line = DropLine(target) if hasattr(target, '_x_to_time') else None
        target.setAcceptDrops(True)     # Qt does not deliver a drag to a widget that has not asked for drops
        target.installEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.DragLeave and self.line is not None:
            self.line.place(None, '')
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return False
        mime = event.mimeData()
        for fmt in (VAULT_MIME, PIN_MIME):
            if mime.hasFormat(fmt) and self.page.project:
                at, track = drop_place(watched, event)
                if self.line is not None:
                    self.line.place(None if kind == QEvent.Type.Drop else at, track)
                if kind == QEvent.Type.Drop:
                    path = bytes(mime.data(fmt)).decode('utf8', errors='replace')
                    if not queue_insert(self.page, path, fmt == PIN_MIME, at, track, range_of(mime)):
                        event.ignore()
                        return True
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                return True
        return False


def drag_file(widget, path, fmt=VAULT_MIME, picture=None, selection=None):
    drag = QDrag(widget)
    mime = QMimeData()
    mime.setData(fmt, str(path).encode('utf8'))
    if selection:
        mime.setData(VAULT_RANGE_MIME, json.dumps(dict(selection)).encode('utf8'))
    drag.setMimeData(mime)
    if picture is not None:
        from .drag_ghost import dress
        dress(drag, picture, widget.devicePixelRatioF())
    drag.exec(Qt.DropAction.CopyAction)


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
        # The 素材库 grid keeps a bigger card picture in the index; a preview frame never replaces it.
        if vault and not vault.thumbnail(row['id']):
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
    """本机素材库 page (2026-12-10, user): a picture grid with one compact tool row — search, 仅收藏,
    a type filter, the folder menu (挂载 / 卸载 / 刷新) — and every card action on its right-click
    menu. A click previews the file in the source monitor on the left (not under the grid any more);
    a double click adds it at the playhead; a drag puts it where it is dropped."""

    def __init__(self, page, vault=None, parent=None):
        super().__init__(parent)
        from ..design.themed_icons import themed_icon
        from ..i18n import bind_text
        from .asset_vault_grid import VaultGrid, VaultModel, VaultPictures
        self.setObjectName('vaultPanel')
        self.page, self.vault = page, vault or AssetVault()
        self.monitor = VaultWatcher(self.vault, self)
        self.monitor.changed.connect(self.refresh)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(8)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.query = QLineEdit()
        bind_text(self.query, '搜素材名、拼音、首字母或标签', property='placeholderText')
        self.query.setObjectName('mediaPoolSearch')
        self.query.setClearButtonEnabled(True)
        self.query.addAction(themed_icon('fa5s.search', 'muted'), QLineEdit.ActionPosition.LeadingPosition)
        self.query.setFixedHeight(TOOL_FACE)
        tools.addWidget(self.query, 1, Qt.AlignmentFlag.AlignTop)
        self.favorite_button = self._tool('fa5s.star', '只看收藏', None)
        self.favorite_button.setCheckable(True)
        self.filter_button = self._tool('fa5s.filter', '按类型筛选', self._show_filter_menu)
        self.folder_button = self._tool('fa5s.folder-open', '素材目录：挂载、卸载、刷新', self._show_folder_menu)
        for button in (self.favorite_button, self.filter_button, self.folder_button):
            tools.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(tools)
        # State holders kept for scripts and older callers; the tool row drives them.
        self.kinds = QComboBox(self)
        self.kinds.addItem('全部类型', None)
        for key, name in KINDS.items():
            self.kinds.addItem(name, key)
        self.kinds.hide()
        self.favorites = QCheckBox(tr('仅收藏'), self)
        self.favorites.hide()
        self.pictures = VaultPictures(self.vault, self)
        self.model = VaultModel(self.vault, self)
        self.grid = VaultGrid(self.pictures, self)
        self.grid.setModel(self.model)
        self.listing = self.grid
        layout.addWidget(self.grid, 1)
        self.mount_button = bind_text(QPushButton(self.grid.viewport()), '挂载素材目录…')
        self.mount_button.setObjectName('studioPrimary')
        self.mount_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mount_button.clicked.connect(self.mount)
        self.mount_button.hide()
        self.grid.viewport().installEventFilter(self)
        self.status = QLabel()
        self.status.setObjectName('mediaPoolMeta')
        self.status.setMinimumWidth(0)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.status)
        self.monitor.failed.connect(self.status.setText)
        self.search_timer = QTimer(self, singleShot=True, interval=160)
        self.search_timer.timeout.connect(self.refresh)
        self.query.textChanged.connect(lambda *_: self.search_timer.start())
        self.kinds.currentIndexChanged.connect(self.refresh)
        self.favorites.toggled.connect(self._favorites_changed)
        self.favorite_button.toggled.connect(self.favorites.setChecked)
        self.grid.preview_requested.connect(self.preview)
        self.grid.insert_requested.connect(lambda row: self.insert(row))
        self.grid.favorite_requested.connect(lambda row: self.favorite(row))
        self.grid.menu_requested.connect(self._show_card_menu)
        self._dressed = None
        self._dress()
        self.refresh()

    def _dress(self):
        """2026-12-20 (user: the page's parts were hard to make out): the search field and the three
        buttons beside it get a fine edge, the buttons a darker lower edge; colours from the theme."""
        from ..design.tray_colours import tray_colours
        from .edged_controls import edged_sheet, field_sheet
        colours = tray_colours()
        if colours == self._dressed:
            return
        self._dressed = colours
        self.setStyleSheet(field_sheet('QLineEdit#mediaPoolSearch', colours, radius=TOOL_RADIUS)
                           + edged_sheet('QToolButton#vaultTool', colours, radius=TOOL_RADIUS))
        for button in (self.favorite_button, self.filter_button, self.folder_button):
            button.set_lip(colours.lip, TOOL_RADIUS)

    def showEvent(self, event):
        super().showEvent(event)
        self._dress()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and getattr(self, '_dressed', None) is not None:
            self._dress()             # the theme changed while the page is open

    @staticmethod
    def _tool(icon, tip, slot):
        from ..design.themed_icons import themed_icon
        from ..i18n import bind_text
        from .edged_controls import LIP, EdgedToolButton
        button = EdgedToolButton()
        button.setObjectName('vaultTool')
        button.setFixedSize(TOOL_FACE, TOOL_FACE + LIP)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIcon(themed_icon(icon, 'primary'))
        bind_text(button, tip, property='toolTip')
        button.setAccessibleName(tr(tip))
        if slot is not None:
            button.clicked.connect(slot)
        return button

    def _menu(self):
        from ..design.studio_theme import create_studio_menu
        return create_studio_menu(self)

    def _popup(self, menu, button):
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    # ---- what the grid shows
    def refresh(self):
        current = self.selected()
        bar = self.grid.verticalScrollBar().value()
        self.model.load(self.query.text(), self.kinds.currentData(), self.favorites.isChecked(),
                        keep=self.model.rowCount())
        if current is not None:
            number = self.model.row_of(current['id'])
            if number >= 0:
                self.grid.setCurrentIndex(self.model.index(number, 0))
        self.grid.verticalScrollBar().setValue(bar)
        roots = len(self.vault.roots())
        self._sync_filter_button()
        self.mount_button.setVisible(not roots)
        self._place_mount_button()
        if not roots:
            self.grid.empty_text = tr('还没有挂载素材目录。挂载后，目录里的视频、图片、贴纸、音效和配乐都会出现在这里；'
                                      '源文件不会被移动或修改。')
        elif self.model.browsing:
            self.grid.empty_text = tr('这个筛选下没有素材')
        else:
            self.grid.empty_text = tr('没有匹配的素材')
        if self.model.browsing:
            self.status.setText(tr('{value0} 个目录 · 共 {value1} 个素材 · 单击预览，双击加到播放头',
                                   value0=roots, value1=self.model.total))
        else:
            self.status.setText(tr('{value0} 个目录 · {value1} 个匹配', value0=roots, value1=self.model.total)
                                + (tr('（只列前 200 个）') if self.model.total >= 200 else ''))
        self.grid.viewport().update()

    def _favorites_changed(self, checked):
        if self.favorite_button.isChecked() != checked:
            self.favorite_button.setChecked(checked)
        self.refresh()

    def _sync_filter_button(self):
        from ..design.themed_icons import themed_icon
        kind = self.kinds.currentData()
        self.filter_button.setIcon(themed_icon('fa5s.filter', 'accent' if kind else 'primary'))
        self.filter_button.setToolTip(tr('筛选：') + tr(self.kinds.currentText()) if kind else tr('按类型筛选'))
        self.favorite_button.setIcon(themed_icon('fa5s.star', 'accent' if self.favorites.isChecked() else 'primary'))

    def _place_mount_button(self):
        if self.mount_button.isVisible():
            self.mount_button.adjustSize()
            area = self.grid.viewport().rect()
            self.mount_button.move((area.width() - self.mount_button.width()) // 2, min(132, max(8, area.height() // 2)))

    def eventFilter(self, watched, event):
        if watched is self.grid.viewport() and event.type() == QEvent.Type.Resize:
            self._place_mount_button()
        return super().eventFilter(watched, event)

    def selected(self):
        index = self.grid.currentIndex()
        return index.data(ROLE) if index.isValid() else None

    # ---- menus
    def _show_filter_menu(self):
        menu = self._menu()
        menu.addSection(tr('类型'))
        for row in range(self.kinds.count()):
            action = menu.addAction(tr(self.kinds.itemText(row)), lambda row=row: self.kinds.setCurrentIndex(row))
            action.setCheckable(True)
            action.setChecked(row == self.kinds.currentIndex())
        menu.addSeparator()
        only = menu.addAction(tr('仅收藏'), lambda: self.favorites.setChecked(not self.favorites.isChecked()))
        only.setCheckable(True)
        only.setChecked(self.favorites.isChecked())
        self._popup(menu, self.filter_button)

    def _add_folder_actions(self, menu):
        from ..design.themed_icons import themed_icon
        menu.addAction(themed_icon('fa5s.folder-plus', 'primary'), tr('挂载目录…'), self.mount)
        roots = self.vault.roots()
        unmount = menu.addAction(themed_icon('fa5s.folder-minus', 'primary'), tr('卸载目录…'), self.unmount)
        unmount.setEnabled(bool(roots))
        menu.addAction(themed_icon('fa5s.sync-alt', 'primary'), tr('刷新索引'), self.rescan).setEnabled(bool(roots))

    def _show_folder_menu(self):
        menu = self._menu()
        self._add_folder_actions(menu)
        self._popup(menu, self.folder_button)

    def _show_card_menu(self, row, position):
        from ..design.themed_icons import themed_icon
        menu = self._menu()
        if row is not None:
            menu.addAction(themed_icon('fa5s.play', 'primary'), tr('在源素材里预览'), lambda: self.preview(row))
            menu.addAction(themed_icon('fa5s.plus', 'primary'), tr('加到时间线（播放头处）'), lambda: self.insert(row))
            menu.addSeparator()
            menu.addAction(themed_icon('fa5s.star', 'primary'), tr('取消收藏') if row['favorite'] else tr('收藏'),
                           lambda: self.favorite(row))
            menu.addAction(themed_icon('fa5s.tag', 'primary'), tr('编辑标签…'), lambda: self.tags(row))
            menu.addSeparator()
        self._add_folder_actions(menu)
        menu.exec(position)
        menu.deleteLater()

    # ---- actions
    def preview(self, row=None):
        row = row or self.selected()
        if not row or not Path(row['path']).is_file():
            return False
        monitor = getattr(self.page, 'source_monitor', None)
        if monitor is None or not hasattr(monitor, 'open_file'):
            return False
        from .studio_source_monitor import open_source_file
        open_source_file(self.page, row['path'])
        return True

    def mount(self):
        path = QFileDialog.getExistingDirectory(self, tr('挂载本机素材目录'))
        if path:
            try:
                self.monitor.schedule(self.vault.mount(path, False), True)
                self.status.setText(tr('后台建立索引…'))
            except (ValueError, OSError) as error:
                self.status.setText(str(error))

    def unmount(self):
        roots = self.vault.roots()
        if roots:
            path, accepted = QInputDialog.getItem(self, tr('卸载目录'), tr('仅移除索引，不删除源文件'), roots, editable=False)
            if accepted:
                self.vault.unmount(path)
                self.monitor._ready('') if not self.monitor.busy else self.refresh()

    def rescan(self):
        for root in self.vault.roots():
            self.monitor.schedule(root, True)

    def insert(self, row=None):
        row = row or self.selected()
        if row and not queue_insert(self.page, row['path']):
            self.status.setText(tr('请先打开工程，并确认源文件仍存在'))

    def favorite(self, row=None):
        row = row or self.selected()
        if row:
            value = not row['favorite']
            self.vault.edit(row['id'], favorite=value)
            if self.favorites.isChecked():
                self.refresh()
            else:
                self.model.changed(row['id'], favorite=int(value))

    def tags(self, row=None):
        row = row or self.selected()
        if row:
            text, accepted = QInputDialog.getText(self, tr('自定义标签'), tr('以逗号分隔'), text=', '.join(row['tags']))
            if accepted:
                self.vault.edit(row['id'], tags=text.replace('，', ',').split(','))
                self.refresh()

    def shutdown(self):
        """Stop the index watcher and the picture workers (the page is going away)."""
        self.monitor.close()
        self.pictures.close()
