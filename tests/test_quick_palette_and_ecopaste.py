import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QImage, QUndoCommand
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QLineEdit, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio.clipboard_history import CAPTION_MIME, SOURCE_MIME, STYLE_MIME, ClipboardDrawer, ClipboardStore
from twobyteasr.studio.history_drawer_ui import HistoryDrawer, HistoryStack, journal
from twobyteasr.studio.quick_command_palette import Catalog, Hit, QuickPalette


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_cross_provider_order_and_keyboard(app):
    done = []
    hits = [Hit(kind, title, kind, lambda kind=kind: done.append(kind)) for kind, title in
            [('字幕', '烟花'), ('命令', 'yh'), ('工程', 'anyhistory'), ('字效', '效果'), ('术语', '术语')]]
    dialog = QuickPalette(Catalog(hits)); dialog.show()
    dialog.query.setText('yh'); assert [hit.kind for hit in dialog.hits] == ['命令', '字幕', '工程']
    QTest.keyClick(dialog.query, Qt.Key.Key_Down); QTest.keyClick(dialog.query, Qt.Key.Key_Space)
    assert dialog.details.text() == '字幕' and not done
    QTest.keyClick(dialog.query, Qt.Key.Key_Return); assert done == ['字幕'] and dialog.result() == QDialog.Accepted
    dialog.show(); QTest.keyClick(dialog.query, Qt.Key.Key_Escape); assert not dialog.isVisible() and done == ['字幕']


def test_palette_is_frameless_groups_and_marks_best_match(app):
    from twobyteasr.studio.quick_command_palette import BEST, HEADER, ROLE, highlight_indices
    noop = lambda: None
    hits = [Hit('工程', '绝区零新版本', 'p1', noop, note='12-02 · 1,206 条字幕'),
            Hit('工程', '蓝原新剧情', 'p2', noop),
            Hit('命令', '在播放头分割所有未锁视频轨', 'c', noop, ident='split_at_playhead', shortcut='Ctrl+K', note='剪辑'),
            Hit('命令', '切换吸附', 'c', noop, ident='toggle_snap', shortcut='S'),
            Hit('字幕', '这个 boss 我直接切人打它', 's', noop, note='12:41.320')]
    dialog = QuickPalette(Catalog(hits)); dialog.show(); app.processEvents()
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    kinds = [dialog.results.item(row).data(ROLE) for row in range(dialog.results.count())]
    assert [entry[1] for entry in kinds if entry[0] == HEADER] == ['最近工程', '常用命令']
    assert [hit.title for hit in dialog.hits] == ['绝区零新版本', '蓝原新剧情', '在播放头分割所有未锁视频轨']
    # Arrow keys skip the group header between projects and commands.
    QTest.keyClick(dialog.query, Qt.Key.Key_Down); QTest.keyClick(dialog.query, Qt.Key.Key_Down)
    assert dialog.current_index() == 2
    QTest.keyClick(dialog.query, Qt.Key.Key_Up); assert dialog.current_index() == 1
    dialog.query.setText('qie')
    first = dialog.results.item(0).data(ROLE)
    assert first[0] == BEST and dialog.hits[0].title == '切换吸附' and dialog.current_index() == 0
    assert dialog.count.text() == f'{len(dialog.hits)} 项'
    assert highlight_indices('这个 boss 我直接切人打它', 'qie') == {11}
    assert highlight_indices('切换吸附', 'qh') == {0, 1} and highlight_indices('Boss 战', 'boss') == {0, 1, 2, 3}
    image = dialog.grab().toImage()
    assert image.pixelColor(2, 2).alpha() == 0   # the shadow margin's corner stays transparent
    dialog.reject()


class Paint(QUndoCommand):
    def __init__(self, project, color):
        super().__init__(color)
        self.project, self.color, self.before = project, color, dict(project.studio_state)

    def redo(self):
        self.project.studio_state = {**self.before, 'test_color': self.color}

    def undo(self):
        self.project.studio_state = dict(self.before)


def test_history_native_undo_fork_checkout_star_save_reopen(app, tmp_path):
    page = QWidget(); page.project = SubtitleProject(StudioMedia('test.mp4', duration_ms=1000)); page.project.validate()
    stack = page.undo_stack = HistoryStack(page)
    stack.push(Paint(page.project, 'red')); first = journal(page.project)['head']
    stack.push(Paint(page.project, 'yellow')); second = journal(page.project)['head']
    stack.undo(); assert journal(page.project)['head'] == first
    stack.push(Paint(page.project, 'blue')); alternate = journal(page.project)['head']
    graph = journal(page.project); assert graph['nodes'][alternate]['parent'] == graph['nodes'][second]['parent'] == first
    stack.star(second); assert stack.checkout(second) and page.project.studio_state['test_color'] == 'yellow'
    stack.undo(); assert page.project.studio_state['test_color'] == 'blue'
    stack.redo(); path = save_project(page.project, tmp_path / 'history.2byteasr')
    page.project = load_project(path); stack.clear()
    assert journal(page.project)['nodes'][second]['star'] and stack.checkout(alternate)
    assert page.project.studio_state['test_color'] == 'blue'
    drawer = HistoryDrawer(page); drawer.query.setText('★'); assert drawer.rows.count() == 1
    assert 'yellow' in drawer.info.toPlainText()
    page.project.studio_state['test_color'] = 'external'
    with pytest.raises(ValueError):
        stack.checkout(second)
    assert journal(page.project)['head'] == alternate and page.project.studio_state['test_color'] == 'external'


def test_history_merging_at_undo_limit_retains_correct_route(app):
    class MergePaint(Paint):
        def id(self):
            return 42

        def mergeWith(self, other):
            self.color = other.color
            return True

    page = QWidget(); page.project = SubtitleProject(StudioMedia('test.mp4', duration_ms=1000)); page.project.validate()
    stack = HistoryStack(page); stack.setUndoLimit(2)
    stack.push(Paint(page.project, 'red')); red = journal(page.project)['head']
    stack.push(MergePaint(page.project, 'green')); green = journal(page.project)['head']
    stack.push(MergePaint(page.project, 'blue')); blue = journal(page.project)['head']
    assert stack.count() == 2 and journal(page.project)['nodes'][blue]['parent'] == green
    stack.undo(); assert journal(page.project)['head'] == red and page.project.studio_state['test_color'] == 'red'
    stack.redo(); assert journal(page.project)['head'] == blue and page.project.studio_state['test_color'] == 'blue'
    stack.push(Paint(page.project, 'white')); stack.undo(); stack.undo()
    assert journal(page.project)['head'] == red and stack.checkout(green)
    assert page.project.studio_state['test_color'] == 'green'


def test_clipboard_nine_keys_pin_search_and_multimodal(app, tmp_path):
    store = ClipboardStore(tmp_path / 'history.db'); ids = []
    for index in range(9):
        mime = QMimeData(); mime.setText(f'template {index}'); ids.append(store.record(mime))
    store.pin(ids[0]); store = ClipboardStore(store.path)
    expected = [row['id'] for row in store.rows('template')]; assert expected[0] == ids[0]
    chosen = []
    dialog = ClipboardDrawer(store, chosen.append); dialog.query.setText('template')
    for index in range(9):
        dialog.show(); QTest.keyClick(dialog.query, str(index+1)); assert dialog.result() == QDialog.Accepted
    assert chosen == expected
    mime = QMimeData(); mime.setText('#FA0044'); assert store.mime(store.record(mime))[0] == 'color'
    mime.setData('ExcludeClipboardContentFromMonitorProcessing', b''); assert store.record(mime) is None
    image = QImage(7,9,QImage.Format.Format_ARGB32); image.fill(Qt.GlobalColor.yellow)
    mime = QMimeData(); mime.setImageData(image); assert store.mime(store.record(mime))[1].imageData() == image
    for fmt, payload in [(STYLE_MIME, {'style':{'name':'工作'}}), (CAPTION_MIME, {'rows':[{'cue':{'text':'测试'}}]}),
                         (SOURCE_MIME, {'asset_id':'v','source_in_ms':0,'source_out_ms':400})]:
        mime = QMimeData(); encoded = json.dumps(payload).encode(); mime.setData(fmt, encoded)
        assert bytes(store.mime(store.record(mime))[1].data(fmt)) == encoded


@pytest.fixture
def workbench(app, tmp_path, monkeypatch):
    from twobyteasr.studio import shortcut_registry
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    monkeypatch.setattr(shortcut_registry, 'settings_path', lambda: tmp_path / 'shortcuts.json')
    monkeypatch.setenv('TWOBYTEASR_EDITOR_TOOLS_DIR', str(tmp_path / 'editor-tools'))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, 'load', lambda *args, **kwargs: None)
    monkeypatch.setattr(page.video, 'visual_position', lambda: page.timeline.playhead_ms / 1000)
    monkeypatch.setattr(page, '_generate_waveform', lambda *args, **kwargs: None)
    project = SubtitleProject(StudioMedia(str(tmp_path / 'sample.mp4'), duration_ms=10000),
                              cues=[StudioCue('cue-1', 1200, 1750, '烟花验收')])
    page.resize(1180, 780)
    page.open_project(save_project(project, tmp_path / 'shortcuts.2byteproj'))
    assert page.project is not None and page._project_view_state == 'open'
    page.show()
    page._prepare_find_dialog()
    page.activateWindow(); page.timeline.setFocus(); app.processEvents()
    try:
        yield page
    finally:
        for dialog in page.findChildren(QDialog):
            if dialog.isVisible():
                dialog.reject()
        page.close_page(); page.close(); page.deleteLater(); app.processEvents()


def _evidence(widget, name):
    if directory := os.environ.get('T4_VISUAL_EVIDENCE'):
        assert widget.grab().save(str(Path(directory) / (name + '.png')))


def test_rebinding_pin_chord_releases_it_before_next_event(workbench, monkeypatch):
    from twobyteasr.studio import shortcut_registry
    page = workbench
    received = []
    monkeypatch.setattr(page.timeline, 'select_all_clips', lambda: received.append('select'))
    shortcut_registry.save_values({'select_all': 'Ctrl+Shift+A'})
    assert not page._shortcut_values['screen_pin']
    page._command_callbacks['screen_pin'] = lambda: received.append('pin')
    QTest.keyClick(page.timeline, Qt.Key.Key_A, Qt.ControlModifier | Qt.ShiftModifier)
    assert received == ['select']


def test_double_control_only_in_focused_workbench(app, workbench):
    page = workbench
    gesture = page.double_control
    assert not gesture.enabled
    for _ in range(2):
        QTest.keyClick(page.timeline, Qt.Key.Key_Control)
    assert app.activeModalWidget() is None
    gesture.set_enabled(True)
    other = QLineEdit()
    try:
        other.show(); other.activateWindow(); other.setFocus(); app.processEvents()
        for _ in range(2):
            QTest.keyClick(other, Qt.Key.Key_Control)
        assert app.activeModalWidget() is None
        other.close(); page.activateWindow(); page.timeline.setFocus(); app.processEvents()
        QTest.keyClick(page.timeline, Qt.Key.Key_Control)
        assert app.activeModalWidget() is None
        QTest.keyClick(page.timeline, Qt.Key.Key_Control)
        assert isinstance(page._quick_palette, QuickPalette)
        page._quick_palette.reject()
    finally:
        other.close(); gesture.set_enabled(False)


def test_workbench_key_focus_dialogs_and_marker_history(app, workbench):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    page = workbench
    page.cue_text.setFocus(); app.processEvents()
    QTest.keyClick(page.cue_text, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    palette = page._quick_palette
    assert isinstance(palette, QuickPalette)
    palette.query.setText('烟花验收'); QTest.keyClick(palette.query, Qt.Key.Key_Space)
    assert '1.200' in palette.details.text()
    _evidence(palette, 'palette')
    QTest.keyClick(palette.query, Qt.Key.Key_Return); app.processEvents()
    assert page.selected_cue_id == 'cue-1'

    page.activateWindow(); page.timeline.setFocus(); page._seek(2.3); app.processEvents()
    QTest.keyClick(page.timeline, Qt.Key.Key_M); app.processEvents()
    marker, = sequence_of(page.project).markers
    assert marker.time_ms == 2300
    added = journal(page.project)['head']
    assert page.timeline.hasFocus() and page.timeline.playhead_ms == 2300
    QTest.keyClick(page.timeline, Qt.Key.Key_M); app.processEvents()
    edit = app.activeModalWidget(); assert edit.windowTitle() == '编辑播放头标记'
    edit.findChild(QLineEdit).setText('转场'); edit.findChild(QComboBox).setCurrentIndex(1)
    edit.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click(); app.processEvents()
    updated, = sequence_of(page.project).markers
    assert updated.id == marker.id and (updated.label, updated.kind) == ('转场', '#f46e70')
    renamed = journal(page.project)['head']
    page.undo_stack.undo(); assert sequence_of(page.project).markers[0].label == '标记'
    page.timeline.set_playhead(3500); page.timeline.setFocus(); page.activateWindow(); app.processEvents()
    QTest.keyClick(page.timeline, Qt.Key.Key_M); app.processEvents()
    fork = journal(page.project)['head']; assert fork != renamed and journal(page.project)['nodes'][fork]['parent'] == added
    assert page.undo_stack.checkout(renamed)
    assert [(item.label, item.time_ms) for item in sequence_of(page.project).markers] == [('转场', 2300)]
    page._seek(3.5)
    assert page._command_callbacks['previous_marker']() and page.timeline.playhead_ms == 2300
    page.timeline.set_playhead(0)
    assert page._command_callbacks['next_marker']() and page.timeline.playhead_ms == 2300
    QTest.keyClick(page.timeline, Qt.Key.Key_H, Qt.ControlModifier | Qt.ShiftModifier); app.processEvents()
    history = app.activeModalWidget(); assert isinstance(history, HistoryDrawer)
    history.query.setText('标记'); assert history.rows.count() >= 3
    _evidence(history, 'history'); history.reject(); app.processEvents()
    page.activateWindow(); page.timeline.setFocus(); app.processEvents()
    QTest.keyClick(page.timeline, Qt.Key.Key_V, Qt.AltModifier); app.processEvents()
    drawer = app.activeModalWidget(); assert isinstance(drawer, ClipboardDrawer)
    drawer.reject(); app.processEvents()
    _evidence(page, 'workbench')


def test_workbench_six_search_sources_preview_and_insert(app, workbench, tmp_path, monkeypatch):
    from twobyteasr.studio.quick_command_palette import studio_catalog
    from twobyteasr.studio import studio_text_tools

    page = workbench
    monkeypatch.setattr(studio_text_tools, 'glossary_pairs', lambda project: [('兔子', '兔白验收')])
    monkeypatch.setattr(page, 'recent_project_records', lambda: [{'name': '历史验收', 'path': str(tmp_path / 'shortcuts.2byteproj')}])
    directory = tmp_path / '贴纸'; directory.mkdir()
    path = directory / '流星验收.png'
    image = QImage(40, 24, QImage.Format.Format_ARGB32); image.fill(Qt.GlobalColor.cyan)
    assert image.save(str(path))
    panel = page.media_pool_panel.ensure_vault(); panel.vault.mount(directory); panel.refresh()
    catalog = studio_catalog(page)
    assert {'术语', '工程', '字效', '命令', '功能', 'AI', '字幕动效', '画面效果', '过渡'} == {hit.kind for hit in catalog.hits}
    assert catalog.search('烟花验收')[0].kind == '字幕'
    assert catalog.search('兔子')[0].title == '兔白验收'
    assert catalog.search('历史验收')[0].kind == '工程'
    count = len(page.project.media_pool); index = page.undo_stack.index()
    page._seek(3.2)
    dialog = QuickPalette(catalog, page); dialog.open(); dialog.query.setText('lxys')
    assert dialog.hits[0].kind == '素材'
    QTest.keyClick(dialog.query, Qt.Key.Key_Space); app.processEvents()
    assert not dialog.player.image.pixmap().isNull() and page.undo_stack.index() == index
    assert dialog.player.image.height() >= dialog.player.image.pixmap().height()
    assert dialog.player.height() >= dialog.player.image.pixmap().height()
    visible = dialog.player.grab().toImage()
    cyan_height = sum(visible.pixelColor(visible.width() // 2, y).name() == '#00ffff' for y in range(visible.height()))
    assert cyan_height >= 100 * visible.devicePixelRatio()
    _evidence(dialog, 'vault-preview')
    QTest.keyClick(dialog.query, Qt.Key.Key_Return)
    page.timeline.set_playhead(4700)
    deadline = time.monotonic() + 6
    while page.undo_stack.index() == index and time.monotonic() < deadline:
        QTest.qWait(20)
    assert page.undo_stack.index() == index + 1, page.media_pool_panel.preview_contract.text()
    assert len(page.project.media_pool) == count + 1
    assert any(clip.timeline_in_ms == 3200 for track in page.project.video_tracks for clip in track.clips)
    page.undo_stack.undo()
    assert len(page.project.media_pool) == count
    assert not any(clip.timeline_in_ms == 3200 for track in page.project.video_tracks for clip in track.clips)


def test_workbench_snap_ripple_and_edit_focus(app, workbench):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    page = workbench
    snap = page.snap_toggle.isChecked()
    QTest.keyClick(page.timeline, Qt.Key.Key_S); assert page.snap_toggle.isChecked() != snap
    page.cue_text.setFocus(); app.processEvents(); QTest.keyClick(page.cue_text, Qt.Key.Key_S)
    assert page.snap_toggle.isChecked() != snap and 's' in page.cue_text.toPlainText()
    page.timeline.setFocus(); app.processEvents()
    page.timeline.selected_track_header = ('video', page.project.video_tracks[0].id)
    page.timeline.set_playhead(4000)
    for key, remaining in ((Qt.Key.Key_Q, 6000), (Qt.Key.Key_W, 4000)):
        QTest.keyClick(page.timeline, key); app.processEvents()
        assert sequence_of(page.project).timeline_duration_ms == remaining
        page.undo_stack.undo(); assert sequence_of(page.project).timeline_duration_ms == 10000
        page.timeline.set_playhead(4000)


def test_shuttle_clock_acceleration_reset_and_project_fence(app, workbench, monkeypatch):
    page, shuttle = workbench, workbench.editor_shuttle
    controller = page.video.controller
    monkeypatch.setattr(page.video, 'controller', SimpleNamespace(running=False))
    monkeypatch.setattr(page.video, 'set_paused', lambda paused: setattr(page.video, '_paused', paused))
    rates = []
    monkeypatch.setattr(page, '_apply_transport_rate', lambda rate, **kwargs: rates.append(rate))
    monkeypatch.setattr(page, '_seek', lambda seconds, **kwargs: page.timeline.set_playhead(round(seconds * 1000)))
    shuttle.clock = SimpleNamespace(start=lambda: None, elapsed=lambda: 120)
    page.timeline.set_playhead(5000)
    for expected in (1, 2, 4, 8, 8):
        QTest.keyClick(page.timeline, Qt.Key.Key_L); assert rates[-1] == expected and not page.video._paused
    QTest.keyClick(page.timeline, Qt.Key.Key_K); assert rates[-1] == 1 and page.video._paused
    for expected in (-1, -2):
        QTest.keyClick(page.timeline, Qt.Key.Key_J); assert shuttle.timer.isActive() and shuttle.reverse_rate == expected
    shuttle.tick(); assert page.timeline.playhead_ms == 4760
    shuttle.project = object(); shuttle.tick(); assert not shuttle.timer.isActive()
    QTest.keyClick(page.timeline, Qt.Key.Key_J); QTest.keyClick(page.timeline, Qt.Key.Key_K)
    assert page.video._paused and not shuttle.timer.isActive()
    page.video.controller = controller


def test_caption_macro_branch_replays_changed_rows_only(app,monkeypatch):
    from twobyteasr.studio import history_drawer_ui as h
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand,BatchTimingCommand
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand,capture_captions
    p=SubtitleProject(StudioMedia('test.mp4',duration_ms=5000),
                      cues=[StudioCue('a',10,710,'原文'),StudioCue('b',800,1200,'他')])
    p.validate()
    page=QWidget();page.project=p
    stack=HistoryStack(page)
    def forbidden(*args):raise AssertionError('local edit read a complete project')
    monkeypatch.setattr(h,'_capture',forbidden)
    stack.beginMacro('编辑')
    stack.push(SetCueFieldsCommand(p,'a',{'text':'手打?!'},'文本'))
    stack.push(BatchTimingCommand(p,{'b':(900,1400)}))
    stack.endMacro()
    first=journal(p)['head']
    command=PasteCaptionsCommand(p,capture_captions(p,{'a'}),1600)
    stack.push(command); second=journal(p)['head']
    assert len(p.cues)==3
    assert stack.checkout('root') and [(c.text,c.start_ms) for c in p.cues]==[('原文',10),('他',800)]
    assert 'manual_caption_text' not in p.studio_state
    assert stack.checkout(second)
    assert [(c.text,c.start_ms) for c in p.cues]==[('手打?!',10),('他',900),('手打?!',1600)]
    assert stack.checkout(first) and len(p.cues)==2
