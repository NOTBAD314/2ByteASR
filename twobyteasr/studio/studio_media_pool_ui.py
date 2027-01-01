"""Searchable Media Pool and multi-track controls for Subtitle Studio."""

from __future__ import annotations

from pathlib import Path
import threading
from collections import OrderedDict

from PySide6.QtCore import Qt, Signal, QSortFilterProxyModel, QTimer, QSettings
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QSlider,
    QSizePolicy,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..timeline.studio_media_commands import media_graph_command, media_pool_import_command
from ..timeline.studio_media_pool import (
    add_video_clip,
    create_video_track,
    media_usage,
    primary_video_track_id,
    add_media_asset,
    relink_media_asset,
    remove_unused_media,
)
from ..design.themed_icons import themed_icon
from . import lottie_actions
from .media_pool_view import CARD_IDEAL, CARD_MIN, BinFilter, MediaPoolModel, MediaPoolView
from .studio_helpers import probe_media_identity

from ..i18n import bind_text

from ..i18n import tr


def generator_size(page):
    """The canvas the project is seen in (project_canvas); what the monitor shows while nothing says."""
    from .project_canvas import canvas_size
    overlay = getattr(page, 'position_overlay', None)
    seen = int(getattr(overlay, 'video_width', 0) or 0), int(getattr(overlay, 'video_height', 0) or 0)
    return canvas_size(page.project) or (seen if min(seen) > 0 else (1920, 1080))


MEDIA_FILTER = (
    "媒体文件 (*.mp4 *.mkv *.mov *.webm *.flv *.avi *.gif *.png *.jpg *.jpeg *.webp *.bmp *.wav *.mp3 "
    "*.m4a *.flac *.aac);;所有文件 (*)"
)


def _format_duration(milliseconds: int) -> str:
    total = max(0, int(milliseconds)) // 1000
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return (
        f"{hours}:{minutes:02d}:{seconds:02d}"
        if hours
        else f"{minutes:02d}:{seconds:02d}"
    )


class StudioMediaPoolPanel(QWidget):
    """A project-bound panel. Mutations always enter the page undo stack."""

    metadata_ready = Signal(object)

    def __init__(self, page, parent=None) -> None:
        super().__init__(parent)
        self.page = page
        self.setAcceptDrops(True)
        self.view_settings = QSettings('2ByteASR', '2ByteASR')
        self.setObjectName("studioMediaPoolPanel")
        # 2026-12-10 (user): no 本工程素材 / 本机素材库 tabs here any more. This page is the project's
        # media; 本机素材库 is the tool panel's own 素材库 page (tool_panel_pages.LibraryPageHost).
        self._vault_fallback = None
        self.sound_shelf = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(8)

        # 2026-12-03 (user, 合并版 ③ 素材页): one tool row — search, a type
        # filter icon, thumbnail / list, "+" — the grid, and one footer line.
        # The type buttons, bin / colour rows and the button rows under the
        # pool left the screen; every action is in the right-click menu (on a
        # card or on empty space) and behind "+".
        self.model = MediaPoolModel(self)
        self.proxy = BinFilter(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterRole(Qt.ItemDataRole.UserRole+3)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        # Controls whose job moved into menus stay as hidden state holders:
        # media availability writes 「取消检查」 into the relink button, the
        # preview code writes into the contract label, and scripts click them.
        self._hidden_controls = QWidget(self)
        self._hidden_controls.setObjectName('mediaPoolHiddenControls')
        hidden = QVBoxLayout(self._hidden_controls)
        self._hidden_controls.hide()

        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.search = QLineEdit()
        self.search.setObjectName("mediaPoolSearch")
        bind_text(self.search, '搜索素材', property='placeholderText')
        self.search.setClearButtonEnabled(True)
        self.search.addAction(themed_icon('fa5s.search', 'muted'), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._apply_filter)
        tools.addWidget(self.search, 1)
        def search_recordings():
            from .recording_find_studio import show_search
            show_search(page, self.search)
        self.find_recordings = self._icon_button("fa5s.film", "跨工程搜索原片", search_recordings)
        self.find_recordings.setObjectName("mediaFindRecordings")
        tools.addWidget(self.find_recordings)
        self.filter_button = self._icon_button('fa5s.filter', '按类型或分箱筛选', self._show_filter_menu)
        self.filter_button.setObjectName('mediaPoolFilterButton')
        tools.addWidget(self.filter_button)
        self.thumbnail_button = self._icon_button('fa5s.th-large', '缩略图（Ctrl+滚轮调大小）', lambda: self._presentation(True))
        self.list_button = self._icon_button('fa5s.list', '列表', lambda: self._presentation(False))
        for button in (self.thumbnail_button, self.list_button):
            button.setCheckable(True); tools.addWidget(button)
        self.plus_button = self._icon_button('fa5s.plus', '导入素材，或新建调整图层 / 色块 / 渐变 / 分箱', self._show_plus_menu)
        self.plus_button.setObjectName('mediaPoolPlusButton')
        tools.addWidget(self.plus_button)
        layout.addLayout(tools)
        self.thumbnail_size = QSlider(Qt.Orientation.Horizontal, self._hidden_controls)
        self.thumbnail_size.setRange(CARD_MIN, 240); self.thumbnail_size.setValue(CARD_IDEAL)
        self.thumbnail_size.valueChanged.connect(lambda *_: self._presentation(self.assets.thumbnail_mode))
        self._organization_tools(hidden)

        self.assets = MediaPoolView(page, page.source_monitor.wave_cache)
        self.assets.setModel(self.proxy)
        self.assets.selectionModel().currentChanged.connect(lambda *_: self._sync_actions())
        # 2026-12-10 (user): a click previews the source in the source monitor on the left (play, scrub,
        # mark I / O); a double click adds it at the playhead, one undo step, like "+" and Enter.
        self.assets.clicked.connect(lambda *_: self._open_selected(focus=False))
        self.assets.doubleClicked.connect(lambda *_: self.add_to_timeline())
        self._keyboard_preview = QTimer(self); self._keyboard_preview.setSingleShot(True); self._keyboard_preview.setInterval(250)
        self._keyboard_preview.timeout.connect(lambda: self._open_selected(focus=False))
        self.assets.keyboard_moved.connect(self._keyboard_preview.start)
        self.assets.visible_assets.connect(self._queue_visible)
        self.assets.viewport().installEventFilter(self)
        layout.addWidget(self.assets, 1)

        self.asset_count = QLabel()
        self.asset_count.setObjectName("mediaPoolMeta")
        self.asset_count.setWordWrap(False)
        self.asset_count.setMinimumWidth(0)
        self.asset_count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.asset_count)
        self._notice_timer = QTimer(self); self._notice_timer.setSingleShot(True); self._notice_timer.setInterval(6000)
        self._notice_timer.timeout.connect(self._show_count)
        self._asset_total = 0

        self.preview_contract = QLabel("预览：最上方启用片段 · 不合成重叠视频", self._hidden_controls)
        self.preview_contract.setObjectName("mediaPoolPreviewContract")
        self._bound_project = None
        self._epoch = 0
        self._jobs = OrderedDict()
        self._probed = set()
        self._condition = threading.Condition()
        self._closed = False
        self._visible_metadata = []
        self._metadata_timer = QTimer(self, singleShot=True, interval=16)
        self._metadata_timer.timeout.connect(self._flush_visible_metadata)
        self.metadata_ready.connect(self._metadata_ready)
        self._worker = threading.Thread(target=self._metadata_work, name='pool-metadata', daemon=True)
        self._worker.start()

        self.add_asset_button = self._button("fa5s.plus", "添加素材", self._add_asset)
        self.relink_button = self._button("fa5s.link", "重新定位", self._relink_selected)
        self.remove_unused_button = self._button("fa5s.trash-alt", "移除未使用", self._remove_unused)
        self.track_selector = QComboBox()
        self.track_selector.setObjectName("mediaPoolTrackSelector")
        self.track_selector.currentIndexChanged.connect(self._track_selected)
        # Placement targets live beside the source range (source monitor);
        # new tracks come from the timeline's "+".
        self.track_selector.setToolTip('生成素材优先加入此轨；位置已占用时使用上方空轨')
        self.add_track_button = self._icon_button("fa5s.plus", "新建视频轨", self._add_track)
        # 2026-11-18: one-step add; preview (pick a range) is the second choice.
        self.quick_add_button = QPushButton("加到时间线")
        self.quick_add_button.setObjectName("studioPrimary")
        self.quick_add_button.clicked.connect(lambda: self.add_to_timeline())
        self.add_to_track_button = QPushButton("预览 / 选段")
        self.add_to_track_button.setObjectName("studioButton")
        self.add_to_track_button.clicked.connect(self._open_selected)
        for widget in (self.add_asset_button, self.relink_button, self.remove_unused_button, self.track_selector,
                       self.add_track_button, self.quick_add_button, self.add_to_track_button):
            hidden.addWidget(widget)
        self.canvas_guides = None; self.audio_panel = None
        if getattr(page, 'video_overlay_host', None) is not None:
            from .canvas_rulers_guides import install_guides
            host_layout = page.video_overlay_host.parentWidget().layout()
            # 2026-12-03 (design B): no switch row above the picture; the
            # workspace puts page.ruler_button on the transport bar.
            self.canvas_guides = install_guides(page)
            # 2026-12-03 (user): the loudness meter is a slim, hideable strip
            # beside the subtitle list rows instead of a bar over the video.
            from .live_audio_meter import install_cue_list_meter
            self.audio_panel = install_cue_list_meter(page, fallback=(host_layout, 0))
        self.assets.add_requested.connect(self.add_to_timeline)
        self.assets.preview_requested.connect(self._open_selected)
        self.assets.relink_requested.connect(lambda _asset_id: self._relink_selected())
        self._sync_actions()

    # -- organisation: filter state, bins, tags, generated media ----------

    _KINDS = (('', '全部类型'), ('video', '视频'), ('audio', '音频'), ('image', '图片'),
              ('adjustment', '调整图层'), ('matte', '色块'), ('shape', '形状图层'), ('text', '文字图层'), ('paint', '画笔图层'))

    def _organization_tools(self, hidden_layout):
        self.bins = QComboBox(); self.bins.setToolTip('按分箱显示素材')
        self.bins.currentIndexChanged.connect(self._bin_changed)
        hidden_layout.addWidget(self.bins)
        self.colors = ['#5777cf', '#eba67d']

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent
        if (event.type() == QEvent.Type.Wheel and self.assets.thumbnail_mode
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            step = 12 if event.angleDelta().y() > 0 else -12
            self.thumbnail_size.setValue(self.thumbnail_size.value() + step)
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _menu(self):
        from ..design.studio_theme import create_studio_menu
        return create_studio_menu(self)

    @staticmethod
    def _submenu(menu, icon, title):
        # An explicitly parented submenu, kept referenced by its parent: a
        # bare addMenu(icon, title) wrapper can be collected (and its C++
        # menu deleted) by Python's cycle GC while the menu is still open.
        sub = QMenu(title, menu); sub.setIcon(icon); menu.addMenu(sub)
        held = getattr(menu, '_submenus', None)
        if held is None:
            held = []; menu._submenus = held
        held.append(sub)
        return sub

    def _add_new_menu(self, menu):
        new = self._submenu(menu, themed_icon('fa5s.plus', 'primary'), tr('新建'))
        self._add_new_actions(new)
        new.setEnabled(bool(self.page.project))
        return new

    def _add_new_actions(self, new):
        enabled = bool(self.page.project)
        for icon, label, slot in (('fa5s.layer-group', '调整图层', lambda: self._generate('adjustment')),
                                  ('fa5s.square', '色块…', lambda: self._generate('matte')),
                                  ('fa5s.adjust', '渐变…', lambda: self._generate('matte', gradient=True)),
                                  ('fa5s.folder', '分箱…', self._new_bin)):
            new.addAction(themed_icon(icon, 'primary'), tr(label), slot).setEnabled(enabled)
        new.addAction(themed_icon('fa5s.font', 'primary'), tr('文字图层'), lambda: self._generate('text')).setEnabled(enabled)
        from ..playback import paint_store
        if paint_store.available():             # 2026-12-11 (M3): drawn by the kernel; without it there is nothing to draw with
            new.addAction(themed_icon('fa5s.paint-brush', 'primary'), tr('画笔图层'), lambda: self._generate('paint')).setEnabled(enabled)
        from . import puppet_entry                  # 2026-12-12: in the menu only while the puppet core pack can be downloaded
        puppet_entry.add_import(self.page, new)
        shapes = self._submenu(new, themed_icon('fa5s.shapes', 'primary'), tr('形状图层'))
        shapes.setEnabled(enabled)
        from .timeline_new_layer import SHAPES
        for icon, label, shape in SHAPES:
            shapes.addAction(themed_icon(icon, 'primary'), tr(label),
                             lambda shape=shape: self._generate('shape', shape=shape)).setEnabled(enabled)

    def _open_dependencies(self):
        if self.page.project is not None:
            from .media_dependencies_ui import DependencyDialog
            dialog = DependencyDialog(self.page)
            dialog.finished.connect(dialog.deleteLater)
            dialog.open()

    def _open_references(self, target=''):
        from .reference_browser_ui import open_browser
        return open_browser(self.page, target)

    def _dependency_action(self, menu):
        def handoff():
            from .handoff_merge_ui import open_handoff
            open_handoff(self.page)
        menu.addAction(themed_icon('fa5s.people-arrows', 'primary'), tr('同事交接与多版本交付…'),
                       handoff).setObjectName('teamHandoffAction')
        menu.addAction(themed_icon('fa5s.folder-open', 'primary'), tr('从其他工程引用…'),
                       lambda: self._open_references()).setEnabled(self.page.project is not None)
        menu.addAction(themed_icon('fa5s.link', 'primary'), tr('工程依赖、归档与重新链接…'),
                       self._open_dependencies).setEnabled(self.page.project is not None)

    def _add_pool_actions(self, menu):
        menu.addAction(themed_icon('fa5s.file-import', 'primary'), tr('导入素材…'), self._add_asset).setEnabled(
            bool(self.page.project) and self.add_asset_button.isEnabled())
        lottie_actions.add_import_action(menu, self.page)
        self._dependency_action(menu)
        menu.addAction(themed_icon('fa5s.music', 'primary'), tr('个人音效…'), self._show_sounds)
        remove = menu.addAction(themed_icon('fa5s.trash-alt', 'primary'), tr('移除未使用的素材'), self._remove_unused)
        remove.setEnabled(self.remove_unused_button.isEnabled())

    def build_context_menu(self, asset=None):
        """The pool's one menu: a card's actions first, then 新建 / 导入 / 移除."""
        menu = self._menu()
        if asset is not None:
            from .media_pool_view import source_capabilities
            video, audio = source_capabilities(asset)
            add = menu.addAction(themed_icon('fa5s.plus', 'primary'), tr('加到时间线（播放头处）'),
                                 lambda: self.add_to_timeline(asset.asset_id, 'auto'))
            add.setEnabled(not asset.offline)
            if video and audio:
                for mode, icon, label in (('video', 'fa5s.film', '只加画面'), ('audio', 'fa5s.music', '只加声音')):
                    action = menu.addAction(themed_icon(icon, 'primary'), tr(label),
                                            lambda mode=mode: self.add_to_timeline(asset.asset_id, mode))
                    action.setEnabled(not asset.offline)
            menu.addAction(themed_icon('fa5s.play', 'primary'), tr('预览 / 选段'), self._open_selected)
            menu.addSeparator()
            from ..media.reference_identity import origin
            if origin(asset):
                menu.addAction(themed_icon('fa5s.link', 'primary'), tr('预览引用更新…'),
                               lambda: self._open_references(asset.asset_id))
            relink = self.relink_button.text()
            menu.addAction(themed_icon('fa5s.link', 'primary'),
                           relink if relink == tr('取消检查') else tr('重新定位…'), self._relink_selected)
            self._add_tag_menu(menu, asset.asset_id)
            self._add_bin_menu(menu, asset.asset_id)
            menu.addSeparator()
        self._add_new_menu(menu)
        self._add_pool_actions(menu)
        return menu

    def show_context_menu(self, asset, global_pos):
        menu = self.build_context_menu(asset)
        menu.exec(global_pos); menu.deleteLater()

    def _show_sounds(self):
        from .sound_shelf_ui import show_sounds
        show_sounds(self)

    def _show_plus_menu(self):
        menu = self._menu()
        menu.addAction(themed_icon('fa5s.file-import', 'primary'), tr('导入素材…'), self._add_asset).setEnabled(
            bool(self.page.project) and self.add_asset_button.isEnabled())
        lottie_actions.add_import_action(menu, self.page)
        self._dependency_action(menu)
        menu.addAction(themed_icon('fa5s.music', 'primary'), tr('个人音效…'), self._show_sounds)
        menu.addSeparator()
        self._add_new_actions(menu)
        self._popup(menu, self.plus_button)

    @staticmethod
    def _popup(menu, button):
        menu.exec(button.mapToGlobal(button.rect().bottomLeft())); menu.deleteLater()

    def _theme_tags(self):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        return (('强调', theme.accent), ('通过', theme.success), ('注意', theme.warning), ('问题', theme.danger))

    def _add_tag_menu(self, menu, asset_id):
        from PySide6.QtGui import QColor, QIcon, QPixmap
        tags = self._submenu(menu, themed_icon('fa5s.tag', 'primary'), tr('标签色'))
        current = (self.proxy.organization or {}).get('tags', {}).get(asset_id)
        for name, color in self._theme_tags():
            swatch = QPixmap(12, 12); swatch.fill(QColor(color))
            action = tags.addAction(QIcon(swatch), tr(name), lambda color=color: self.organize('tags', asset_id, color))
            action.setCheckable(True); action.setChecked(str(current or '').lower() == color.lower())
        tags.addAction(tr('其他颜色…'), self._tag_asset)
        tags.addSeparator()
        tags.addAction(tr('清除标签'), lambda: self.organize('tags', asset_id, None)).setEnabled(bool(current))
        return tags

    def _add_bin_menu(self, menu, asset_id):
        bins = self._submenu(menu, themed_icon('fa5s.folder-open', 'primary'), tr('移至分箱'))
        organization = self.proxy.organization or {}
        current = organization.get('members', {}).get(asset_id) or ''
        for key, name in (('', tr('移出分箱')), *organization.get('bins', {}).items()):
            action = bins.addAction(name, lambda key=key: self.organize('members', asset_id, key or None))
            action.setCheckable(True); action.setChecked(key == current)
        bins.addSeparator()
        bins.addAction(tr('新建分箱并移入…'), lambda: self._new_bin(move=asset_id))
        return bins

    def _show_filter_menu(self):
        menu = self._menu()
        menu.addSection(tr('类型'))
        for kind, name in self._KINDS:
            action = menu.addAction(tr(name), lambda kind=kind: self._set_kind(kind))
            action.setCheckable(True); action.setChecked((self.proxy.kind or '') == kind)
        menu.addSection(tr('分箱'))
        for row in range(self.bins.count()):
            action = menu.addAction(self.bins.itemText(row), lambda row=row: self.bins.setCurrentIndex(row))
            action.setCheckable(True); action.setChecked(row == self.bins.currentIndex())
        self._popup(menu, self.filter_button)

    def _sync_filter_button(self):
        names = dict(self._KINDS)
        active = [tr(names.get(self.proxy.kind or '', ''))] if self.proxy.kind else []
        if self.bins.currentIndex() > 0:
            active.append(self.bins.currentText())
        self.filter_button.setIcon(themed_icon('fa5s.filter', 'accent' if active else 'primary'))
        self.filter_button.setProperty('filterActive', bool(active))
        self.filter_button.setToolTip(tr('筛选：') + ' · '.join(active) if active else tr('按类型或分箱筛选'))

    def _pick_color(self, index, title):
        from ..caption_style.studio_fill_editors import pick_colour
        value = pick_colour(self, self.colors[index], tr(title), tr('素材池 · 颜色图层'))
        if value is None:
            return False
        self.colors[index] = value.name()
        return True

    def _generate(self, kind, gradient=False, shape=''):
        from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
        project = self.page.project
        if not project: return
        if kind == 'matte':
            if not self._pick_color(0, '渐变起始色' if gradient else '色块颜色'): return
            if gradient and not self._pick_color(1, '渐变结束色'): return
        try:
            width, height = generator_size(self.page)
            spec = GeneratorSpec(kind, self.colors[0], self.colors[1] if gradient else '',
                                 width=width, height=height, shape=shape)
            command = CreateGeneratorCommand(project, spec, self.page.timeline.playhead_ms, self.selected_track_id())
            self.page.undo_stack.push(command)
            if hasattr(self.page, '_ensure_timeline_lane_space'): self.page._ensure_timeline_lane_space()
            self.refresh(project)
            if kind == 'text' and getattr(self.page, 'text_card', None) is not None:
                self.page.text_card.created(command.asset.asset_id)     # its words are ready to be typed over
            if kind == 'paint' and getattr(self.page, 'paint_card', None) is not None:
                self.page.paint_card.created(command.asset.asset_id)    # the brush is in the hand
            if kind == 'shape' and getattr(self.page, 'shape_card', None) is not None:
                self.page.shape_card.created(command.asset.asset_id, shape)     # its handles are on the picture
        except (ValueError, OSError) as error:
            self.page.source_monitor.set_status(str(error))
            self.page._show_studio_hint(str(error))     # also seen when the media pool is not

    def _set_kind(self, kind):
        self.proxy.kind = kind; self.proxy.invalidateFilter(); self.assets.timer.start()
        self._sync_filter_button()

    def _bin_changed(self):
        self._filter_bin()
        self._sync_filter_button()

    def _filter_bin(self):
        self.proxy.bin_id = self.bins.currentData() or ''; self.proxy.invalidateFilter()
        if hasattr(self, 'assets'): self.assets.timer.start()

    def _notice(self, text):
        """A transient message in the footer line; the count returns after a while."""
        self.preview_contract.setText(text)
        self.asset_count.setText(text); self.asset_count.setToolTip(text)
        self._notice_timer.start()

    def _show_count(self):
        bind_text(self.asset_count, '{value0} 个素材 · 右键素材或空白处：加到时间线、新建、导入', value0=self._asset_total)
        self.asset_count.setToolTip('')


    def _refresh_bins(self, project):
        previous = self.bins.currentData() if project is getattr(self, '_bin_project', None) else ''
        self._bin_project = project
        data = project.studio_state.get('media_organization', {}) if project else {}
        self.proxy.organization = data
        self.bins.blockSignals(True); self.bins.clear(); self.bins.addItem('全部分箱', '')
        for key, name in data.get('bins', {}).items(): self.bins.addItem(name, key)
        self.bins.setCurrentIndex(max(0, self.bins.findData(previous or ''))); self.bins.blockSignals(False)
        self._filter_bin()
        self._sync_filter_button()

    def organize(self, section, key, value):
        from PySide6.QtGui import QUndoCommand
        from ..projects.studio_runtime_state import DirtyDomain as D, state_for
        project = self.page.project
        if not project or not key: return
        old = project.studio_state.get('media_organization', {}).get(section, {}).get(key)
        if old == value: return
        def apply(item):
            with state_for(project).transaction(project, action_id='media_organization', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
                table = project.studio_state.setdefault('media_organization', {}).setdefault(section, {})
                if item is None: table.pop(key, None)
                else: table[key] = item
            if self.page.project is project: self._refresh_bins(project); self.assets.viewport().update()
        class Change(QUndoCommand):
            def studio_proposal(command, current):
                if current is not project:
                    raise ValueError('工程已切换')
                from copy import deepcopy
                state = project.studio_state
                bank = state.get('media_organization', {})
                if bank.get(section, {}).get(key) != old:
                    raise ValueError('分箱或标签已改变')
                after = deepcopy(bank)
                row = after.setdefault(section, {})
                if value is None:row.pop(key, None)
                else:row[key]=value
                return ([[['studio_state', 'media_organization'],
                          [bank] if 'media_organization' in state else [], [after]]], D.ASSET_CATALOG|D.AUTOSAVE)

            def redo(command): apply(value)
            def undo(command): apply(old)
        self.page.undo_stack.push(Change('整理素材分箱 / 标签'))

    def _new_bin(self, move=''):
        import uuid
        from PySide6.QtWidgets import QInputDialog
        if not self.page.project: return
        name, ok = QInputDialog.getText(self, tr('新建分箱'), tr('文件夹名称'))
        if ok and name.strip():
            key = uuid.uuid4().hex
            self.organize('bins', key, name.strip())
            if move: self.organize('members', move, key)

    def _move_bin(self):
        from PySide6.QtWidgets import QInputDialog
        asset = self.selected_asset_id()
        if not asset: return
        choices = [('','移出分箱'), *(self.proxy.organization or {}).get('bins', {}).items()]
        labels = [f'{idx}. {entry[1]}' for idx, entry in enumerate(choices)]
        value, ok = QInputDialog.getItem(self, '移动素材', '目标分箱', labels, 0, False)
        if ok: self.organize('members', asset, choices[labels.index(value)][0] or None)

    def _tag_asset(self):
        from ..caption_style.studio_fill_editors import pick_colour
        asset = self.selected_asset_id()
        if asset:
            current = ((self.proxy.organization or {}).get('tags') or {}).get(asset)
            value = pick_colour(self, current or '#F06597', tr('素材标签颜色'), tr('素材池 · 标签色'))
            if value is not None: self.organize('tags', asset, value.name())

    def _button(self, icon_name: str, label: str, callback) -> QPushButton:
        button = QPushButton(label)
        button.setObjectName("studioButton")
        button.setIcon(themed_icon(icon_name, "primary"))
        button.clicked.connect(callback)
        return button

    def _icon_button(self, icon_name: str, tooltip: str, callback) -> QToolButton:
        button = QToolButton()
        button.setObjectName("studioTool")
        button.setIcon(themed_icon(icon_name, "primary"))
        button.setToolTip(tooltip)
        button.clicked.connect(callback)
        return button

    @staticmethod
    def _target_signature(project):
        if project is None:
            return None
        return (tuple((t.id, t.name, t.locked) for t in project.video_tracks),
                tuple((t.id, t.name, t.locked) for t in project.audio_tracks),
                tuple((g.video_track_id, g.audio_track_id, g.linked) for g in project.av_track_groups))

    def refresh_edit(self, project):
        """Clip-only changes cannot alter bins or a monitor's input source."""
        if (project is None or self._bound_project is not project
                or getattr(self, '_last_targets', None) != self._target_signature(project)
                or len(project.media_pool) != len(self.model.items)
                or any(a is not b for a, b in zip(project.media_pool, self.model.items))):
            return self.refresh(project)
        # A surviving clip is a complete proof for a one-source edit. The
        # last clip disappearing or any extra source requires the full test.
        if len(project.media_pool) == 1:
            key = project.media_pool[0].asset_id
            if self.model.usage.get(key) and any(
                    track.clips and track.clips[0].asset_id == key
                    for track in (*project.video_tracks, *project.audio_tracks)):
                return
        usage = media_usage(project)
        if usage == self.model.usage:
            return
        # The proxy may filter on usage; only notify rows whose state changed.
        previous, self.model.usage = self.model.usage, usage
        if self.model.signature is not None:
            self.model.signature = tuple((*row[:-1], usage.get(row[0])) for row in self.model.signature)
        for row, asset in enumerate(self.model.items):
            if previous.get(asset.asset_id) != usage.get(asset.asset_id):
                index = self.model.index(row, 0)
                self.model.dataChanged.emit(index, index, [])
        self.remove_unused_button.setEnabled(not all(usage.values()))

    def refresh(self, project=None) -> None:
        # A queued probe can arrive between shutdown and Qt's deferred delete.
        # Never bind the meter or schedule new metadata work in that interval.
        if self._closed:
            return
        project = self.page.project if project is None else project
        self._last_targets = self._target_signature(project)
        selected_asset_id = self.selected_asset_id()
        selected_track_id = self.selected_track_id()
        if project is not self._bound_project:
            self._bound_project = project
            self._epoch += 1
            self._probed.clear()
            with self._condition:
                self._jobs.clear()
            if self.page.source_monitor.project is not None and self.page.source_monitor.project is not project:
                self.page.source_monitor.reset()
                self.page.source_tabs.setCurrentIndex(0)
            prefs = project.studio_state.get('media_pool_view', {}) if project else {}
            self.thumbnail_size.blockSignals(True)
            try:
                size = int(prefs.get('size', self.view_settings.value('studio/media_pool_thumb_size', CARD_IDEAL)))
            except (ValueError, TypeError):
                size = CARD_IDEAL
            self.thumbnail_size.setValue(size)
            self.thumbnail_size.blockSignals(False)
            mode = prefs.get('mode', self.view_settings.value('studio/media_pool_view', 'thumbnails'))
            self.assets.set_presentation(mode == 'thumbnails', self.thumbnail_size.value())
        if self.canvas_guides is not None: self.canvas_guides.bind(project)
        if self.audio_panel is not None: self.audio_panel.bind(project)
        self._refresh_bins(project)
        self.model.refresh(project)
        monitor = self.page.source_monitor
        if monitor.project is project and monitor.asset_id and monitor.asset is None:
            monitor.close_source()
        if monitor.asset is not None and monitor.source_path_at_open != monitor.asset.canonical_source:
            if monitor.isVisible():
                monitor.open_asset(monitor.asset_id)
            else:
                monitor.reset()
        if selected_asset_id:
            for row in range(self.proxy.rowCount()):
                index = self.proxy.index(row, 0)
                if index.data(Qt.ItemDataRole.UserRole) == selected_asset_id:
                    self.assets.setCurrentIndex(index); break
        self.track_selector.blockSignals(True)
        self.track_selector.clear()
        if project is None:
            self._asset_total = 0; self._show_count()
            self.track_selector.blockSignals(False)
            self._sync_actions()
            return
        for track in project.video_tracks:
            suffix = " · 已锁定" if track.locked else ""
            self.track_selector.addItem(f"{track.id}  {track.name}{suffix}", track.id)
        target_track = selected_track_id or str(
            project.studio_state.get("selected_video_track_id") or ""
        )
        index = self.track_selector.findData(target_track)
        if index < 0 and self.track_selector.count():
            index = next(
                (
                    row
                    for row, track in enumerate(project.video_tracks)
                    if not track.locked
                ),
                0,
            )
        self.track_selector.setCurrentIndex(index)
        self.track_selector.blockSignals(False)
        self._asset_total = len(project.media_pool)
        if not self._notice_timer.isActive(): self._show_count()
        self._apply_filter(self.search.text())
        self.list_button.setChecked(not self.assets.thumbnail_mode)
        self.thumbnail_button.setChecked(self.assets.thumbnail_mode)
        self.page.source_monitor.refresh_targets()
        self._sync_actions()

    def selected_asset_id(self) -> str:
        return str(self.assets.currentIndex().data(Qt.ItemDataRole.UserRole) or '')

    def selected_track_id(self) -> str:
        return str(self.track_selector.currentData() or "")

    def select_track(self, track_id: str) -> None:
        index = self.track_selector.findData(str(track_id))
        if index >= 0:
            self.track_selector.setCurrentIndex(index)
        self.page.source_monitor.select_video_target(track_id)

    def _apply_filter(self, query: str) -> None:
        selected = self.selected_asset_id()
        if selected:
            self._last_selected = selected
        self.proxy.setFilterFixedString(str(query or '').strip())
        for row in range(self.proxy.rowCount()):
            index = self.proxy.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole) == getattr(self, '_last_selected', ''):
                self.assets.setCurrentIndex(index); break
        self.assets.timer.start()
        self._sync_actions()

    def _sync_actions(self) -> None:
        project = self.page.project
        asset_id = self.selected_asset_id()
        track_id = self.selected_track_id()
        track = next(
            (item for item in project.video_tracks if item.id == track_id),
            None,
        ) if project else None
        self.relink_button.setEnabled(bool(project and asset_id))
        self.add_to_track_button.setEnabled(bool(project and asset_id))
        self.add_to_track_button.setToolTip('双击或点击打开源预览；设置入出点后选择音视频方式加入')
        self.quick_add_button.setEnabled(bool(project and asset_id))
        self.quick_add_button.setToolTip('把选中的素材加到播放头处：有空轨用空轨，没有就新建一条（Enter）。也可以直接拖到时间线')
        unused = (
            sum(1 for used in media_usage(project).values() if not used)
            if project else 0
        )
        self.remove_unused_button.setEnabled(unused > 0)

    def _track_selected(self, _index: int) -> None:
        project = self.page.project
        track_id = self.selected_track_id()
        if project is not None and track_id:
            project.studio_state["selected_video_track_id"] = track_id
            if hasattr(self.page, "timeline"):
                self.page.timeline.selected_video_track_id = track_id
                self.page.timeline.update()
        self._sync_actions()

    def _add_asset(self) -> None:
        paths, _selected = QFileDialog.getOpenFileNames(self, tr('添加素材'), '', MEDIA_FILTER)
        if paths:
            self.import_paths(paths)

    def import_paths(self, paths, *, insert_at=None, pip=False, insert_track='', dropped=False, selection=None):
        if self.page.project is None:
            return
        self.add_asset_button.setEnabled(False)
        self._notice(tr('正在后台读取素材信息…'))
        with self._condition:
            intent = '' if insert_at is None else ('vault', insert_at, pip, insert_track, dropped, selection)
            key = ('import', self._epoch, tuple(str(p) for p in paths), object() if intent else None)
            self._jobs[key] = (self._epoch, self.page.project, intent, tuple(str(p) for p in paths))
            self._jobs.move_to_end(key, last=False)
            self._condition.notify_all()

    @staticmethod
    def external_media_paths(mime):
        from ..design.studio_theme import STUDIO_MEDIA_SUFFIXES
        return tuple(dict.fromkeys(url.toLocalFile() for url in mime.urls()
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in STUDIO_MEDIA_SUFFIXES))

    def dragEnterEvent(self, event):
        if self.page.project is not None and self.external_media_paths(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        paths = self.external_media_paths(event.mimeData())
        if self.page.project is None or not paths:
            event.ignore()
            return
        self.import_paths(paths)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def _relink_selected(self) -> None:
        if self.relink_button.text() == '取消检查':
            self.page.media_availability.cancel_relink()
            return
        project = self.page.project
        asset_id = self.selected_asset_id()
        if project is None or not asset_id:
            return
        self.page.media_availability.choose_relink(asset_id)

    def _remove_unused(self) -> None:
        project = self.page.project
        if project is None:
            return
        unused = [asset for asset in project.media_pool if not media_usage(project).get(asset.asset_id)]
        if not unused:
            return
        answer = QMessageBox.question(
            self,
            tr('移除未使用素材'),
            tr('从当前工程移除 {value0} 个未使用素材？\n源文件不会被删除。', value0=len(unused)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.page.undo_stack.push(
            media_graph_command(project, "移除未使用素材", remove_unused_media)
        )

    def _add_track(self) -> None:
        if self.page.project is None:
            return
        self.page._add_video_track()

    def _add_selected_to_track(self):
        self._open_selected()

    def add_to_timeline(self, asset_id: str = '', mode: str = 'auto') -> bool:
        """The source at the playhead, on a free track or a new one; one undo step."""
        from .media_quick_add import add_source_at_playhead
        added, message = add_source_at_playhead(self.page, asset_id or self.selected_asset_id(), mode)
        if hasattr(self.page, 'save_state'):
            self.page.save_state.setText(message)
        self.page.source_monitor.set_status('' if added else message)
        notice = getattr(self.page, 'nested_notice', None)
        if notice is not None:
            notice('' if added else message)
        return added

    def _open_selected(self, *_, focus=True):
        asset_id = self.selected_asset_id()
        if self.page.project is None or not asset_id:
            return
        monitor = self.page.source_monitor
        if not focus and self.page.source_tabs.currentWidget() is monitor and monitor.is_showing(asset_id=asset_id):
            return          # a second click on the card that is already open keeps its playhead and play state
        self.page._set_major_panel_visible('cue_list', True)
        tabs = self.page.source_tabs
        tabs.setCurrentWidget(self.page.source_monitor)
        self.page.source_monitor.open_asset(asset_id)
        opened = next(a for a in self.page.project.media_pool if a.asset_id == asset_id)
        name = opened.display_name
        index = tabs.indexOf(self.page.source_monitor)
        tabs.setTabText(index, '源：'+(name[:10]+'…' if len(name)>10 else name))
        tabs.setTabToolTip(index, name + '\n' + opened.canonical_source)
        if focus:
            self.page.source_monitor.setFocus()

    def _presentation(self, thumbnails):
        self.assets.set_presentation(thumbnails, self.thumbnail_size.value())
        self.list_button.setChecked(not thumbnails); self.thumbnail_button.setChecked(thumbnails)
        self.view_settings.setValue('studio/media_pool_view', 'thumbnails' if thumbnails else 'list')
        self.view_settings.setValue('studio/media_pool_thumb_size', self.thumbnail_size.value())
        if self.page.project:
            self.page.project.studio_state['media_pool_view'] = dict(mode='thumbnails' if thumbnails else 'list', size=self.thumbnail_size.value())

    def retire_project(self):
        """Revoke work for the old bin without shutting down the reusable panel."""
        if self.sound_shelf is not None and self.sound_shelf.hidden_pool:
            self.sound_shelf.leave()
        self._bound_project = self._bin_project = None
        self._last_targets = None
        self._metadata_timer.stop()
        self._visible_metadata.clear()
        with self._condition:
            self._epoch += 1
            self._jobs.clear()
            self._probed.clear()
        if self.canvas_guides is not None:
            self.canvas_guides.bind(None)
        if not self._closed:
            self.add_asset_button.setEnabled(True)

    def _queue_visible(self, assets):
        project = self.page.project
        if self._closed or project is None or project is not self._bound_project:
            return
        with self._condition:
            for asset in assets:
                if asset.video_metadata.get('generator') or asset.video_metadata.get('projectReference'):
                    continue
                key = (self._epoch, asset.asset_id, asset.canonical_source)
                if key not in self._probed and not asset.offline:
                    self._probed.add(key)
                    self._jobs[key] = (self._epoch, project, asset.asset_id, (asset.canonical_source,))
                    self._jobs.move_to_end(key, last=False)
            probes = [key for key in self._jobs if key[0] != 'import']
            for key in probes[24:]:
                self._jobs.pop(key, None); self._probed.discard(key)
            self._condition.notify_all()

    def _metadata_work(self):
        while True:
            with self._condition:
                while not self._jobs and not self._closed:
                    self._condition.wait()
                if self._closed:
                    return
                _, (epoch, project, asset_id, paths) = self._jobs.popitem(last=False)
            results = []
            for path in paths:
                if self._closed or epoch != self._epoch:
                    break
                try:
                    results.append((path, probe_media_identity(path), ''))
                except Exception as exc:
                    results.append((path, {}, str(exc)))
            try:
                if not self._closed and epoch == self._epoch:
                    self.metadata_ready.emit((epoch, project, asset_id, results))
            except RuntimeError:
                return
            finally:
                # The receiver owns any queued payload. The idle thread must
                # not retain the entire document until another probe arrives.
                del project, asset_id, paths, results

    @staticmethod
    def _metadata_dicts(identity):
        return (dict(width=identity.get('width', 0), height=identity.get('height', 0),
                     fps=identity.get('fps', 0), has_video=bool(identity.get('has_video'))),
                dict(has_audio=bool(identity.get('has_audio')), streams=list(identity.get('audio_streams', [])),
                     sample_rate=identity.get('sample_rate', 0), channels=identity.get('channels', 0), stream_index=0,
                     source_start_ms=identity.get('source_start_ms', 0),
                     sample_timeline_origin_ms=identity.get('sample_timeline_origin_ms', 0)))

    def _metadata_ready(self, payload):
        epoch, project, asset_id, results = payload
        if self._closed or epoch != self._epoch or self.page.project is not project:
            return
        if isinstance(asset_id, tuple) and asset_id[0] == 'vault':
            from .asset_vault_ui import VaultInsert
            self.add_asset_button.setEnabled(True)
            for path, identity, error in results:
                try:
                    if error:
                        raise ValueError(error)
                    marks = asset_id[5] if len(asset_id) > 5 else None
                    personal = isinstance(marks, dict) and 'personal_sound' in marks
                    if personal:
                        from .sound_shelf_ui import validate_pick, note_use
                        panel = validate_pick(self.page, path, marks)
                    self.page.undo_stack.push(VaultInsert(project, path, identity, asset_id[1], asset_id[2], asset_id[3],
                                                          selection=marks))
                    if personal:
                        panel.say(tr('已加入播放头；Ctrl+Z 撤销'))
                        note_use(panel, marks['personal_sound'])
                    self._notice(tr('已加入时间线；Ctrl+Z 撤销') if asset_id[4] else tr('已加入播放头；Ctrl+Z 撤销'))
                except (ValueError, KeyError, OSError) as exc:
                    if self.sound_shelf is not None and self.sound_shelf.isVisible():
                        self.sound_shelf.say(str(exc))
                    self._notice(str(exc))
            return
        if not asset_id:
            self.add_asset_button.setEnabled(True)
            def add(working):
                from ..timeline.studio_media_pool import MediaAssetLookup
                lookup = MediaAssetLookup(working.media_pool)
                for path, identity, error in results:
                    if error:
                        continue
                    video, audio = self._metadata_dicts(identity)
                    add_media_asset(working, path, fingerprint=str(identity.get('fingerprint') or ''),
                        duration_ms=int(identity.get('duration_ms') or 0), video_metadata=video,
                        audio_metadata=audio, materialize_audio=False, lookup=lookup)
            if any(not error for _, _, error in results):
                command=media_pool_import_command(project, add)
                if command is not None:self.page.undo_stack.push(command)
            errors = [str(Path(path).name)+': '+error for path, _, error in results if error]
            self._notice('；'.join(errors) if errors else tr('已添加 {value0} 个素材；单击预览，双击或拖到时间线加入', value0=len(results)))
            if not hasattr(self.page, '_dispatch_state_delta'):
                self.refresh(project)
            self.assets.timer.start()
        elif results:
            self._visible_metadata.append(payload)
            if not self._metadata_timer.isActive():
                self._metadata_timer.start()

    def _flush_visible_metadata(self):
        stack = getattr(self.page, 'undo_stack', None)
        if getattr(stack, 'recording', False) or getattr(stack, 'macro_depth', 0):
            self._metadata_timer.start()                # not in the middle of a drag
            return
        batch, self._visible_metadata = self._visible_metadata, []
        project = self.page.project
        if self._closed or project is None:
            return
        assets = {(a.asset_id, a.canonical_source): a for a in project.media_pool}
        updates = []
        monitor = False
        for epoch, owner, asset_id, results in batch:
            if epoch != self._epoch or owner is not project:
                continue
            path, identity, error = results[0]
            asset = assets.get((asset_id, path))
            if not asset:
                continue
            if error:
                self._notice(tr('素材信息读取失败：') + error + tr('；可右键重新定位'))
                continue
            video, audio = self._metadata_dicts(identity)
            if (any(asset.video_metadata.get(k) != v for k, v in video.items()) or
                    any(asset.audio_metadata.get(k) != v for k, v in audio.items())):
                updates.append((asset, video, audio, identity.get('duration_ms')))
            monitor |= self.page.source_monitor.asset_id == asset_id
        if updates:
            from ..projects.studio_runtime_state import state_for, DirtyDomain as D
            from ..projects.unified_document import attached
            with state_for(project).transaction(project, action_id='source_metadata', dirty=D.MEDIA_POOL | D.AUTOSAVE):
                for asset, video, audio, duration in updates:
                    asset.video_metadata.update(video)
                    asset.audio_metadata.update(audio)
                    if attached(project) is None:
                        asset.duration_ms = int(duration or asset.duration_ms)
            # The length counts for the edit: a look at the card does not change the one the project was made with.
            unknown = {asset.asset_id: int(duration) for asset, _video, _audio, duration in updates
                       if duration and not asset.duration_ms}
            if unknown:
                from ..timeline.studio_media_commands import media_graph_command

                def measured(working):
                    for asset in working.media_pool:
                        asset.duration_ms = unknown.get(asset.asset_id, asset.duration_ms)
                self.page.undo_stack.push(media_graph_command(project, tr('读取素材长度'), measured))
            if not hasattr(self.page, '_dispatch_state_delta'):
                self.refresh(project)
        if monitor:
            self.page.source_monitor.refresh_metadata()
        self.assets.timer.start()

    def ensure_vault(self):
        """The 本机素材库 panel (made on first use): the 素材库 page's, or a hidden one without that page."""
        host = getattr(self.page, 'library_page', None)
        if host is not None:
            return host.ensure_panel()
        if self._vault_fallback is None:
            from .asset_vault_ui import VaultPanel
            self._vault_fallback = VaultPanel(self.page, parent=self)
            self._vault_fallback.hide()
        return self._vault_fallback

    @property
    def vault_panel(self):
        host = getattr(self.page, 'library_page', None)
        return host.panel if host is not None else self._vault_fallback

    def shutdown(self):
        self._closed = True
        self._epoch += 1
        if self.sound_shelf is not None:
            self.sound_shelf.shutdown()
        if self.audio_panel is not None: self.audio_panel.shutdown()
        if self.vault_panel is not None:
            self.vault_panel.shutdown()
        with self._condition:
            self._jobs.clear(); self._condition.notify_all()
        self.assets.shutdown()
