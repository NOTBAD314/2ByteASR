"""2026-12-10 (user): 本机素材库 is a tool page of its own (素材库, beside 素材), both pages are picture
grids about three a row, a click previews in the source monitor on the left, a double click adds at
the playhead, and the source monitor's transport lost its step buttons with I / O beside play.
Offscreen; the real-window proof is tmp/studio-feedback-20261210/c-library/verify_library_headed.py."""
from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import threading
import time
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage, QMouseEvent
from PySide6.QtWidgets import QApplication, QLayout, QTabWidget, QWidget

from tests.test_studio_source_monitor_ui import _lane_point, page as workbench  # noqa: F401 - fixture
from twobyteasr.studio import asset_vault_ui, studio_source_monitor
from twobyteasr.studio.asset_vault_grid import PAGE, PICTURE_TAG, VaultModel, VaultPictures
from twobyteasr.studio.local_asset_vault import AssetVault


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wait(condition, seconds=8.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(.01)
    QApplication.processEvents()
    return bool(condition())


def _png(path, color='#3fa7ff', size=(64, 36)):
    image = QImage(*size, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


def _wav(path, seconds=1.5, rate=8000):
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(1); handle.setsampwidth(2); handle.setframerate(rate)
        frames = b''.join(struct.pack('<h', round(12000 * math.sin(i * 2 * math.pi * 440 / rate) * (i % rate) / rate))
                          for i in range(round(seconds * rate)))
        handle.writeframes(frames)
    return path


def _mp4(path, seconds=2):
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    subprocess.run([str(GLOBAL_MEDIA_SERVICE.ffmpeg_path), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi',
                    '-i', f'testsrc=size=320x180:rate=25:duration={seconds}', '-pix_fmt', 'yuv420p', str(path)],
                   check=True, timeout=60, stdin=subprocess.DEVNULL)
    return path


def _layout_widgets(layout):
    found = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            found.append(item.widget())
        elif isinstance(item.layout(), QLayout):
            found.extend(_layout_widgets(item.layout()))
    return found


def _mouse(widget, kind, point, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.LeftButton):
    QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(point)),
                                               button, buttons, Qt.KeyboardModifier.NoModifier))


def _click(widget, point):
    _mouse(widget, QEvent.Type.MouseButtonPress, point)
    _mouse(widget, QEvent.Type.MouseButtonRelease, point, buttons=Qt.MouseButton.NoButton)
    QApplication.processEvents()


def _double_click(widget, point):
    """The events Windows sends (QTest.mouseDClick never reaches doubleClicked), back to back: the
    offscreen page has no media length, so a pass of its event loop pulls the playhead back to 0."""
    for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                          (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
                          (QEvent.Type.MouseButtonDblClick, Qt.MouseButton.LeftButton),
                          (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        _mouse(widget, kind, point, buttons=buttons)


# ---------------------------------------------------------------- the index and the grid's model
def test_browse_and_count_page_through_the_whole_library(tmp_path):
    root = tmp_path / '素材'
    (root / '音效').mkdir(parents=True); (root / '图片').mkdir()
    for index in range(130):
        (root / '音效' / f'叮{index:03d}.wav').touch()
    for index in range(40):
        (root / '图片' / f'背景{index:02d}.png').touch()
    vault = AssetVault(tmp_path / 'vault.db')
    vault.mount(root)
    assert vault.count() == 170 and vault.count(kind='sfx') == 130 and vault.count(kind='image') == 40
    seen = []
    for offset in range(0, 170, 60):
        seen.extend(row['id'] for row in vault.browse(offset=offset, limit=60))
    assert len(seen) == len(set(seen)) == 170                       # pages neither skip nor repeat a file
    first = vault.browse(kind='image', limit=5)
    assert [row['kind'] for row in first] == ['image'] * 5 and first == sorted(first, key=lambda row: row['name'])
    vault.edit(first[0]['id'], favorite=True)
    assert vault.count(favorite=True) == 1 and vault.browse(favorite=True)[0]['id'] == first[0]['id']


def test_grid_model_fetches_the_library_a_page_at_a_time(app, tmp_path):
    root = tmp_path / 'lib'; root.mkdir()
    for index in range(PAGE * 2 + 30):
        (root / f'clip{index:04d}.mp4').touch()
    vault = AssetVault(tmp_path / 'vault.db'); vault.mount(root)
    model = VaultModel(vault)
    model.load()
    assert model.rowCount() == PAGE and model.total == PAGE * 2 + 30 and model.canFetchMore()
    while model.canFetchMore():
        model.fetchMore()
    assert model.rowCount() == model.total and len({row['id'] for row in model.rows}) == model.total
    model.load('clip00')                                            # a typed query: its best matches, no paging
    assert 0 < model.rowCount() <= 200 and not model.canFetchMore()
    model.load(keep=PAGE * 2)                                       # a refresh keeps what was scrolled through
    assert model.rowCount() == PAGE * 2


def test_card_pictures_are_made_once_and_kept_in_the_index(app, tmp_path):
    root = tmp_path / 'lib'; (root / '贴纸').mkdir(parents=True)
    _png(root / '贴纸' / 'sticker 星星.png'); _wav(root / '叮 提示音.wav'); _mp4(root / '片头.mp4')
    vault = AssetVault(tmp_path / 'vault.db'); vault.mount(root)
    rows = vault.browse()
    assert {row['kind'] for row in rows} == {'sticker', 'sfx', 'video'}
    pictures = VaultPictures(vault)
    threads, accept = [], pictures._accept
    pictures._accept = lambda *made: (threads.append(threading.current_thread() is threading.main_thread()), accept(*made))
    try:
        pictures.want(rows)
        assert _wait(lambda: all(pictures.get(row)[0] is not None for row in rows), 30), pictures.failed
        assert threads and all(threads)                             # pictures become QPixmaps on the GUI thread only
        kinds = {row['kind']: pictures.get(row)[1] for row in rows}
        assert kinds == {'sticker': 'image', 'sfx': 'wave', 'video': 'frame'}
        sound = next(row for row in rows if row['kind'] == 'sfx')
        assert abs(pictures.duration(sound) - 1500) < 60          # the sound's length came with its waveform
        for row in rows:
            stored = QImage.fromData(vault.thumbnail(row['id']))
            assert not stored.isNull() and stored.text(PICTURE_TAG) == kinds[row['kind']]
    finally:
        pictures.close()
    # A second start reads the pictures back from the index; FFmpeg is not run again.
    again = VaultPictures(vault)
    try:
        again._start = lambda command: (_ for _ in ()).throw(AssertionError('FFmpeg ran for a cached picture'))
        again.want(vault.browse())
        assert _wait(lambda: all(again.get(row)[0] is not None for row in vault.browse()), 10), again.failed
    finally:
        again.close()


# ---------------------------------------------------------------- the 素材库 tool page
def test_library_is_a_tool_page_beside_media(app, workbench, monkeypatch, tmp_path):
    from twobyteasr.studio.tool_panel_pages import (DEFAULT_ORDER, LibraryPageHost, load_tab_layout, page_index,
                                                    show_tool_panel)
    page = workbench
    library, media = page_index('library'), page_index('media')
    assert page.context_drawer.count() == 9 and isinstance(page.context_drawer.widget(library), LibraryPageHost)
    assert page.context_drawer.tabToolTip(library) == '本机素材库'
    assert page.context_tools.buttons[library].text() == '素材库'
    visible = [index for index in DEFAULT_ORDER if index not in load_tab_layout(QSettings(str(tmp_path / 'a.ini'), QSettings.Format.IniFormat))[1]]
    assert visible.index(library) == visible.index(media) + 1
    # A saved order from before 素材库 meets it right after 素材.
    settings = QSettings(str(tmp_path / 'old.ini'), QSettings.Format.IniFormat)
    settings.setValue('studio/tool_tabs/order', 'media,ai,style,motion,mask,color,video,highlight')
    order = load_tab_layout(settings)[0]
    assert order[:2] == [media, library] and page_index('keyframes') not in order
    # The 素材 page has no 本工程素材 / 本机素材库 tabs any more.
    pool = page.media_pool_panel
    assert not hasattr(pool, 'vault_tabs') and not pool.findChildren(QTabWidget)
    monkeypatch.setenv('TWOBYTEASR_EDITOR_TOOLS_DIR', str(tmp_path / 'tools'))
    panel = show_tool_panel(page, 'library')
    assert panel is page.library_page.panel
    assert page.context_drawer.currentIndex() == library and pool.ensure_vault() is panel
    assert pool.vault_panel is panel and panel.grid.viewMode() == panel.grid.ViewMode.IconMode
    # Tools are one compact row, not six buttons: search, 仅收藏, type filter, folder menu.
    assert not [button for button in panel.findChildren(type(panel.mount_button)) if button.isVisible() and button.text()
                and button is not panel.mount_button]


def _mount(panel, tmp_path):
    root = tmp_path / '本机素材'; (root / '贴纸').mkdir(parents=True)
    _png(root / '贴纸' / 'sticker 星星.png', '#ffcc00')
    _wav(root / '叮 提示音.wav', 2.0)
    panel.vault.mount(root)
    panel.refresh()
    return root


def _card(panel, name):
    model = panel.grid.model()
    number = next(n for n, row in enumerate(model.rows) if row['path'].endswith(name))
    return panel.grid.visualRect(model.index(number, 0)).center()


def _library(page, monkeypatch, tmp_path):
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    monkeypatch.setenv('TWOBYTEASR_EDITOR_TOOLS_DIR', str(tmp_path / 'tools'))
    panel = show_tool_panel(page, 'library')
    QApplication.processEvents()
    root = _mount(panel, tmp_path)
    monitor = page.source_monitor
    monkeypatch.setattr(monitor, '_load_current', lambda: None)      # no mpv offscreen
    return panel, root, monitor


def test_click_previews_a_library_file_and_its_marks_go_into_the_timeline(app, workbench, monkeypatch, tmp_path):
    page = workbench
    panel, root, monitor = _library(page, monkeypatch, tmp_path)
    assert panel.grid.model().rowCount() == 2 and len(panel.findChildren(QTabWidget)) == 0
    pool_before = len(page.project.media_pool); undo_before = page.undo_stack.index()
    sound = root / '叮 提示音.wav'
    _click(panel.grid.viewport(), _card(panel, '叮 提示音.wav'))
    assert _wait(lambda: monitor.external is not None and monitor.asset is not None)
    assert page.source_tabs.currentWidget() is monitor
    assert monitor.asset.canonical_source == str(sound.resolve()) and abs(monitor.asset.duration_ms - 2000) < 60
    assert monitor.origin_chip.text() == '素材库'
    # Previewing touches neither the project's media nor its undo history nor its saved source state.
    assert len(page.project.media_pool) == pool_before and page.undo_stack.index() == undo_before
    assert monitor.asset_id not in page.project.studio_state.get('source_monitor', {})
    monitor.set_boundary('in_ms', 400); monitor.set_boundary('out_ms', 1400)
    assert monitor.range_ms() == (400, 1400) and monitor.external_state['in_ms'] == 400
    # A second click on the open card keeps its playhead and marks.
    monitor.seek(900)
    _click(panel.grid.viewport(), _card(panel, '叮 提示音.wav'))
    assert monitor.position_ms == 900 and monitor.range_ms() == (400, 1400)
    page.timeline.playhead_ms = 5000
    monitor.insert()
    assert _wait(lambda: page.undo_stack.index() == undo_before + 1, 15), monitor.status.text()
    clips = [c for t in page.project.audio_tracks for c in t.clips
             if any(a.asset_id == c.asset_id and a.canonical_source == str(sound.resolve()) for a in page.project.media_pool)]
    assert len(page.project.media_pool) == pool_before + 1 and len(clips) == 1
    assert (clips[0].source_in_ms, clips[0].timeline_in_ms, clips[0].timeline_out_ms - clips[0].timeline_in_ms) == (400, 5000, 1000)
    page.undo_stack.undo()                                           # one step takes both away
    assert len(page.project.media_pool) == pool_before and not [c for t in page.project.audio_tracks for c in t.clips
                                                                 if c.asset_id == clips[0].asset_id]


def test_double_click_adds_a_library_file_at_the_playhead_in_one_step(app, workbench, monkeypatch, tmp_path):
    page = workbench
    panel, root, _monitor = _library(page, monkeypatch, tmp_path)
    pool_before = len(page.project.media_pool); undo_before = page.undo_stack.index()
    page.timeline.playhead_ms = 2000
    _double_click(panel.grid.viewport(), _card(panel, 'sticker 星星.png'))
    assert _wait(lambda: page.undo_stack.index() == undo_before + 1, 15), panel.status.text()
    star = next(a for a in page.project.media_pool if a.canonical_source.endswith('sticker 星星.png'))
    placed = [c for t in page.project.video_tracks for c in t.clips if c.asset_id == star.asset_id]
    assert len(placed) == 1 and placed[0].timeline_in_ms == 2000 and len(page.project.media_pool) == pool_before + 1
    QApplication.processEvents()
    assert page.undo_stack.index() == undo_before + 1                 # one insert, not two
    page.undo_stack.undo()
    assert len(page.project.media_pool) == pool_before


def test_library_preview_drags_its_marks_onto_the_timeline(app, workbench, monkeypatch, tmp_path):
    page = workbench
    panel, root, monitor = _library(page, monkeypatch, tmp_path)
    sound = root / '叮 提示音.wav'
    studio_source_monitor.open_source_file(page, sound)
    assert _wait(lambda: monitor.external is not None)
    monitor.set_boundary('in_ms', 200); monitor.set_boundary('out_ms', 1200)
    drags = []

    class Recorder:
        def __init__(self, owner):
            self.mime = None
            drags.append(self)

        def setMimeData(self, mime):
            self.mime = mime

        def setPixmap(self, *_args):
            pass

        def setHotSpot(self, *_args):
            pass

        def exec(self, _operation):
            return Qt.DropAction.CopyAction

    monkeypatch.setattr(asset_vault_ui, 'QDrag', Recorder)
    monitor.start_drag(monitor.mode_buttons['audio'], 'audio')
    mime = drags[-1].mime
    assert bytes(mime.data(asset_vault_ui.VAULT_MIME)).decode() == str(sound.resolve())
    marks = json.loads(bytes(mime.data(asset_vault_ui.VAULT_RANGE_MIME)))
    assert (marks['in_ms'], marks['out_ms'], marks['mode']) == (200, 1200, 'audio')
    undo_before = page.undo_stack.index()
    timeline = page.timeline
    point = timeline.mapFrom(page, _lane_point(page, 'video', page.project.video_tracks[-1].id, 8000))
    options = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier
    for event in (QDragEnterEvent(point, *options), QDragMoveEvent(point, *options), QDropEvent(QPointF(point), *options)):
        QApplication.sendEvent(timeline, event)
    assert _wait(lambda: page.undo_stack.index() == undo_before + 1, 15)
    asset = next(a for a in page.project.media_pool if a.canonical_source == str(sound.resolve()))
    clip = next(c for t in page.project.audio_tracks for c in t.clips if c.asset_id == asset.asset_id)
    assert clip.source_in_ms == 200 and clip.timeline_out_ms - clip.timeline_in_ms == 1000
    assert abs(clip.timeline_in_ms - 8000) < 300
    page.undo_stack.undo()


# ---------------------------------------------------------------- 素材 page: click previews, double click adds
def test_pool_click_previews_and_double_click_adds_at_the_playhead(app, workbench, monkeypatch):
    page = workbench
    monitor = page.source_monitor
    monkeypatch.setattr(monitor, '_load_current', lambda: None)
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    show_tool_panel(page, 'media'); QApplication.processEvents()
    view = page.media_pool_panel.assets
    model = view.model()
    row = next(r for r in range(model.rowCount()) if model.index(r, 0).data(Qt.ItemDataRole.UserRole + 1).display_name == 'clip.mp4')
    asset = model.index(row, 0).data(Qt.ItemDataRole.UserRole + 1)
    rect = view.visualRect(model.index(row, 0))
    point = QPoint(rect.left() + 20, rect.top() + 20)                  # the picture, away from "+"
    undo_before = page.undo_stack.index()
    _click(view.viewport(), point)
    assert monitor.asset_id == asset.asset_id and monitor.external is None
    assert page.source_tabs.currentWidget() is monitor and page.undo_stack.index() == undo_before
    page.timeline.playhead_ms = 12_000
    _double_click(view.viewport(), point)
    assert page.undo_stack.index() == undo_before + 1
    assert any(c.asset_id == asset.asset_id and c.timeline_in_ms == 12_000 for t in page.project.video_tracks for c in t.clips)
    page.undo_stack.undo()


# ---------------------------------------------------------------- source monitor transport
def test_transport_has_no_step_buttons_and_the_points_sit_beside_play(app, workbench, monkeypatch):
    page = workbench
    monitor = page.source_monitor
    monkeypatch.setattr(monitor, '_load_current', lambda: None)
    studio_source_monitor.open_source_monitor(page, next(a.asset_id for a in page.project.media_pool if a.display_name == 'clip.mp4'))
    QApplication.processEvents()
    row = _layout_widgets(monitor.transport_layout)
    assert monitor.transport_buttons == (monitor.play_button,)
    assert not [w for w in row if w.toolTip().startswith(('后退 1 帧', '前进 1 帧'))]
    play = row.index(monitor.play_button)
    assert row[play - 1] is monitor.point_buttons['in_ms'] and row[play + 1] is monitor.point_buttons['out_ms']
    assert row.index(monitor.nudge_buttons['in_ms', 1]) < row.index(monitor.point_buttons['in_ms'])
    assert row.index(monitor.nudge_buttons['out_ms', -1]) > row.index(monitor.point_buttons['out_ms'])
    # ← / → still step a frame.
    monkeypatch.setattr(monitor, 'owns_focus', lambda: True)
    monitor.setFocus(); monitor.seek(1000)
    assert monitor.dispatch('Right') and monitor.position_ms == 1040


def test_tab_bar_never_squeezes_the_three_character_label(app):
    """素材库 is the first three-character tab label. Every entry keeps room for its whole bold label
    (measured: text width + 4 draws it without "…"); the row holds all 8 entries down to the width the
    labels need, not the buttons' wider size hints, and below that it wraps into two rows."""
    from PySide6.QtGui import QFont, QFontMetrics
    from twobyteasr.studio.tool_tab_bar import ToolTabSelector

    def whole(button):
        font = QFont(button.font()); font.setBold(True)
        return button.width() >= QFontMetrics(font).horizontalAdvance(button.text()) + 4
    drawer = QTabWidget()
    for name in ('AI设计', '样式', '动效', '视频', '剪辑助手', '素材', '蒙版', '调色', '素材库'):
        drawer.addTab(QWidget(), name)
    host = QWidget()                     # inside a panel, as in the page: a window would keep its minimum
    host.resize(500, 200)
    selector = ToolTabSelector(drawer, host, manage=True)
    selector.set_layout([0, 1, 2, 7, 3, 4, 5, 8], {6})
    drawer.setCurrentIndex(8)
    host.show()
    try:
        rows = {}
        need = selector.sizeHint().width()
        assert need < sum(selector.buttons[i].sizeHint().width() for i in selector.visible_order())
        for width in (440, need, need - 20):
            selector.setGeometry(0, 0, width, selector.height()); QApplication.processEvents()
            shown = [selector.buttons[i] for i in selector.visible_order()]
            assert all(whole(button) for button in shown), width
            assert all(selector.rect().contains(button.geometry()) for button in shown), width
            rows[width] = len({button.geometry().top() for button in shown})
        assert list(rows.values()) == [1, 1, 2]
    finally:
        host.close(); host.deleteLater(); drawer.deleteLater(); QApplication.processEvents()
