"""「改了什么」 in the 「AI 剪辑」 window: every edit of the AI's in a row, a click goes there, 「撤掉」 takes it back."""
import copy
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import load_project
from twobyteasr.studio.ai_cut_ui import AiCutDialog
from twobyteasr.studio import ai_edit_list
from twobyteasr.timeline import edit_ledger as el
from twobyteasr.timeline.edit_ledger_commands import Writing
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_video_clip, create_audio_track, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.timeline.studio_transitions import set_transition

from .studio_layers import planted, studio, write as step
from .test_ai_cut_studio import CUES, sheet_for
from .test_edit_ledger import change_clip, clip_of, write
from .test_w2e_object_mask_and_tracking import await_gui

ACCESSIBLE = Qt.ItemDataRole.AccessibleTextRole


def layer(start_ms, length_ms=200):
    """The film again on a track of its own, as a picture the AI put there."""
    def mutate(working):
        track = create_video_track(working, '图片')
        add_video_clip(working, track.id, working.media_pool[0].asset_id, timeline_in_ms=start_ms, source_in_ms=0,
                       source_out_ms=length_ms, audio_enabled=False)
    return mutate


def sound(start_ms):
    def mutate(working):
        track = create_audio_track(working)
        add_audio_clip(working, track.id, working.media_pool[0].asset_id, timeline_in_ms=start_ms, source_in_ms=0,
                       source_out_ms=200)
    return mutate


def edit(page, mutate, what, why='', about='', **note):
    return write(page.project, page.undo_stack, mutate, what, why, about, **note)


def notes(page, count, first=0):
    """Rows without a clip, as a cut leaves them: enough of them to scroll."""
    page.undo_stack.beginMacro('删几段')
    writing = Writing(page.project, page.undo_stack.push)
    for n in range(first, first + count):
        writing.note(f'删掉第 {n} 段', '没说话', span=(n * 10, n * 10 + 5), fixed=True)
    writing.close()
    page.undo_stack.endMacro()


class Window:
    """The window open on 「改了什么」, and what a person sees and presses there."""

    def __init__(self, page):
        self.page = page
        self.dialog = AiCutDialog(page, page.project_path)
        self.dialog.resize(1240, 800)
        self.dialog.show()
        self.dialog.edits_tab.click()
        self.dialog.desk.open_all(True)                 # 「全部 N 处」: since 2026-12-23 the desk is there first
        self.list = self.dialog.edits
        self.settle()

    def settle(self):
        for _ in range(3):
            QApplication.processEvents()

    def rows(self):
        return [self.list.model().rows[n]['what'] for n in range(self.list.model().rowCount())]

    def row(self, what):
        return self.rows().index(what)

    def says(self, what, column=0):
        return str(self.list.model().index(self.row(what), column).data(ACCESSIBLE))

    def button(self, what):
        """The button's rectangle; None when the row has none."""
        return self.list.button_rect(self.row(what))

    def click(self, what):
        self.list.scrollTo(self.list.model().index(self.row(what), 0))
        QTest.mouseClick(self.list.viewport(), Qt.MouseButton.LeftButton,
                         pos=self.list.visualRect(self.list.model().index(self.row(what), 0)).center())
        self.settle()

    def press(self, what):
        QTest.mouseClick(self.list.viewport(), Qt.MouseButton.LeftButton, pos=self.button(what).center().toPoint())
        self.settle()


def close_windows(page):
    """The picture was in the window: back in the page for one turn of the event loop. Offscreen Qt crashes when a native child
    (any, not only the player) has changed windows and its page is hidden and deleted before that."""
    for dialog in page.findChildren(AiCutDialog):
        dialog.close()
    QApplication.processEvents()


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, cues=CUES) as page:
        yield page
        close_windows(page)


def test_the_text_of_a_row_runs_up_to_its_own_button_and_the_reason_takes_two_lines_where_it_is_narrow(page):
    edit(page, layer(100), '压低一句喊叫 4 dB：为什么要这样喊', '这一句比前后大声很多，戴耳机的人会被吓到，压低以后还是听得出在喊')
    window = Window(page)
    window.list.resize(420, 400)
    first = window.list.free(0)
    assert first == window.list.button_rect(0).left() > window.list.columnWidth(0) and window.list.rowHeight(0) == ai_edit_list.TALL
    window.list.resize(900, 400)
    assert window.list.rowHeight(0) == ai_edit_list.ROW
    font = ai_edit_list._font(13)
    first, second = ai_edit_list.in_two(font, '一二三四五六七八九十', 70)
    assert first + second == '一二三四五六七八九十' and 0 < len(first) < 10
    assert ai_edit_list.in_two(font, '一二', 200) == ['一二'] and ai_edit_list.in_two(font, 'too fast here', 60)[0] == 'too fast'


def test_every_edit_has_a_row_and_a_click_goes_there(page):
    second = edit(page, layer(600), '放一张图', '说到这里')['parts'][0]['id']
    first = edit(page, layer(200), '推近到 1.3 倍', '先给脸')['parts'][0]['id']
    hit = edit(page, sound(400), '重击一声')['parts'][0]['id']
    notes(page, 1, first=90)
    edit(page, layer(850), '两行\n的话', '第一行\n第二行')
    window = Window(page)
    assert window.rows() == ['推近到 1.3 倍', '重击一声', '放一张图', '两行 的话', '删掉第 90 段']      # in film order
    assert window.says('推近到 1.3 倍') == '0:00.2，推近到 1.3 倍，先给脸'
    assert window.says('推近到 1.3 倍', 1) == '撤掉：推近到 1.3 倍'
    assert window.says('删掉第 90 段', 1) == '只能用 Ctrl+Z 退回' and window.button('删掉第 90 段') is None

    steps = page.undo_stack.count()
    window.click('放一张图')
    assert page.timeline.playhead_ms == 600 and page.timeline.selected_video_clip_id == second
    window.click('推近到 1.3 倍')
    assert page.timeline.playhead_ms == 200 and page.timeline.clip_selection().video_ids == {first}
    window.click('重击一声')
    assert page.timeline.playhead_ms == 400 and page.timeline.clip_selection().audio_ids == {hit}
    assert page.undo_stack.count() == steps


def test_a_click_goes_to_the_piece_that_is_there_now(page):
    """The clip was cut after the AI moved the picture on it; and a transition is selected as itself, not the clip that
    was selected before."""
    main = page.project.video_tracks[0]
    whole = main.clips[0].id
    edit(page, lambda working: setattr(clip_of(working, whole).transform, 'opacity', .5), '调淡', span=(700, 800))
    page.undo_stack.push(clip_edit_command(page.project, main.id, 'split', clip_id=whole, time_ms=500))
    left, right = [clip.id for clip in page.project.video_tracks[0].clips]
    joined = edit(page, lambda working: set_transition(working, 'video', main.id, left, right, duration_ms=200), '转场')
    window = Window(page)
    window.click('调淡')
    assert page.timeline.playhead_ms == 700 and page.timeline.selected_video_clip_id == right
    window.click('转场')
    assert page.timeline.selected_transition_id == joined['parts'][0]['id'] and not page.timeline.clip_selection().video_ids


def test_withdrawing_from_the_list(page):
    before = el.capture(page.project).rows
    edit(page, layer(600), '震动 0.3 秒', '打中了', about='effect:impact_shake')
    window = Window(page)
    window.press('震动 0.3 秒')
    assert el.capture(page.project).rows == before
    assert window.rows() == ['震动 0.3 秒'] and window.says('震动 0.3 秒', 1) == '已撤掉'      # still there, in grey
    assert window.button('震动 0.3 秒') is None
    assert '撤掉过' in el.refusal(page.project, el.read(page.project), 'effect:impact_shake', 700)
    page.undo_stack.undo()
    window.settle()
    assert el.capture(page.project).rows != before and window.says('震动 0.3 秒', 1) == '撤掉：震动 0.3 秒'
    assert el.refusal(page.project, el.read(page.project), 'effect:impact_shake', 700) == ''


@pytest.fixture
def changed(page):
    """One edit of the AI's whose size a person changed, in the open window; (window, clip id)."""
    clip_id = edit(page, layer(600), '放一张图', '说到这里')['parts'][0]['id']
    edit(page, layer(200), '另一张图')
    change_clip(page.project, page.undo_stack, clip_id, lambda clip: setattr(clip.transform, 'scale_x', .5))
    return Window(page), clip_id


def test_a_row_the_person_changed_asks_first(page, changed):
    window, clip_id = changed
    assert '你改过：大小' in window.says('放一张图') and '你改过' not in window.says('另一张图')
    before, steps = el.capture(page.project).rows, page.undo_stack.count()
    window.press('放一张图')
    assert el.capture(page.project).rows == before and page.undo_stack.count() == steps
    assert window.says('放一张图', 1) == '连我改的一起撤：放一张图，你后来改过大小'
    window.press('放一张图')
    assert ('video', clip_id) not in el.capture(page.project).rows and page.undo_stack.count() == steps + 1
    assert window.says('放一张图', 1) == '已撤掉'


def test_the_question_goes_away_by_itself_or_with_a_click_elsewhere(page, changed):
    window, _clip_id = changed
    asks = '连我改的一起撤：放一张图，你后来改过大小'
    window.press('放一张图')
    assert window.says('放一张图', 1) == asks
    QTest.mouseClick(window.dialog.status, Qt.MouseButton.LeftButton)
    assert window.says('放一张图', 1) == '撤掉：放一张图'
    window.press('放一张图')
    window.click('另一张图')
    assert window.says('放一张图', 1) == '撤掉：放一张图'
    assert window.list.ASKS_MS == 6000
    window.list.ASKS_MS = 1500
    window.press('放一张图')
    assert window.says('放一张图', 1) == asks
    await_gui(lambda: window.says('放一张图', 1) == '撤掉：放一张图', lambda: window.says('放一张图', 1))


def test_a_double_click_does_not_answer_its_own_question(page, changed):
    window, clip_id = changed
    QTest.mouseDClick(window.list.viewport(), Qt.MouseButton.LeftButton, pos=window.button('放一张图').center().toPoint())
    window.settle()
    assert ('video', clip_id) in el.capture(page.project).rows


def test_the_question_stays_through_a_refresh(page, changed):
    window, _clip_id = changed
    window.press('放一张图')
    edit(page, layer(0), '最前面的一张')
    window.settle()
    assert window.rows() == ['最前面的一张', '另一张图', '放一张图']
    assert window.says('放一张图', 1).startswith('连我改的一起撤')
    window.press('放一张图')
    assert window.says('放一张图', 1) == '已撤掉'


def test_what_cannot_be_taken_back_says_why(page):
    clip_id = edit(page, layer(600), '放一张图')['parts'][0]['id']

    def fade(value):
        return lambda working: setattr(clip_of(working, clip_id).transform, 'opacity', value)
    edit(page, fade(.6), '压暗')
    edit(page, fade(.3), '再压暗')
    window = Window(page)
    window.press('压暗')                                    # nobody but the AI changed it: there is nothing to ask
    assert window.says('压暗', 1) == '撤掉：压暗，AI 后来又改过这里，请先撤掉后面那一处'
    assert clip_of(page.project, clip_id).transform.opacity == .3

    def turn_and_fade(working):
        clip = clip_of(working, clip_id)
        clip.transform.opacity, clip.transform.rotation = .2, 5.
    edit(page, turn_and_fade, '转一点')
    edit(page, fade(.1), '几乎看不见')
    change_clip(page.project, page.undo_stack, clip_id, lambda clip: setattr(clip.transform, 'rotation', 9.))
    window.settle()
    window.press('转一点')                                  # changed by both: the AI's later edit goes first
    assert window.says('转一点', 1) == '撤掉：转一点，AI 后来又改过这里，请先撤掉后面那一处'
    page.undo_stack.push(delete_selection_command(page.project, ClipSelection(video_ids={clip_id})))
    window.settle()
    for what in ('放一张图', '压暗', '再压暗'):
        assert window.says(what, 1) == '你删掉了' and window.button(what) is None
    table = el.read(page.project)
    table['changes'][0]['state'] = 'old'
    page.project.studio_state[el.KEY] = table
    window.list.refresh()
    assert window.says('放一张图', 1) == '太久以前，只能手动改' and window.button('放一张图') is None
    planted(page)


def test_the_list_follows_the_project(page, monkeypatch):
    """A tool adds one while the window is open: one row more, and what was being read stays where it was."""
    from PySide6.QtCore import QObject
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    owner = QObject()
    owner.studio_page = page
    monkeypatch.setattr(common, 'settings_root', lambda: page.project_path.parent / 'settings')
    bridge = McpBridge(owner)
    bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
    bridge._page()
    notes(page, 60, first=20)
    window = Window(page)
    bar, count = window.list.verticalScrollBar(), len(window.rows())
    bar.setValue(bar.maximum() // 2)
    window.settle()
    reading = window.list.rowAt(0)
    what, place = window.rows()[reading], window.list.rowViewportPosition(reading)
    clip = page.project.video_tracks[0].clips[0]
    try:
        bridge._production_call('set_clip_transform', dict(project_id=page.project.project_id, revision=bridge.revision,
                                                           clip_id=clip.id, scale_x=1.2))
    finally:
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')
    window.settle()
    assert len(window.rows()) == count + 1 and window.row(what) == reading + 1               # it is above this one
    assert window.list.rowViewportPosition(window.row(what)) == place
    bar.setValue(0)
    edit(page, layer(0), '最前面的一张')
    window.settle()
    assert bar.value() == 0                                                                  # at the top it is seen coming


def test_the_keys_walk_jump_and_take_back(page, changed):
    window, clip_id = changed
    window.list.setFocus()
    QTest.keyClick(window.list, Qt.Key.Key_Down)
    QTest.keyClick(window.list, Qt.Key.Key_Down)
    assert window.list.current()['what'] == '放一张图' and page.timeline.playhead_ms == 0
    QTest.keyClick(window.list, Qt.Key.Key_Return)
    assert page.timeline.playhead_ms == 600 and page.timeline.selected_video_clip_id == clip_id
    QTest.keyClick(window.list, Qt.Key.Key_Delete)
    window.settle()
    assert window.says('放一张图', 1).startswith('连我改的一起撤')
    QTest.keyClick(window.list, Qt.Key.Key_Delete)
    window.settle()
    assert window.says('放一张图', 1) == '已撤掉' and window.list.current()['what'] == '放一张图'
    QTest.keyClick(window.list, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)          # the row says Ctrl+Z
    window.settle()
    assert ('video', clip_id) in el.capture(page.project).rows
    QTest.keyClick(window.list, Qt.Key.Key_Up)
    QTest.keyClick(window.list, Qt.Key.Key_Delete)
    window.settle()
    assert window.says('另一张图', 1) == '已撤掉'


def test_another_project_behind_the_window_is_read_first(page):
    """Its edits have the same numbers: a click meant for the one that was listed must not reach them."""
    edit(page, layer(200), '放一张图')
    window = Window(page)
    other = load_project(page.project_path)
    page.session.project = other
    write(other, QUndoStack(), layer(500), '别的工程的图')
    before = el.capture(other).rows
    window.press('放一张图')
    assert window.rows() == ['别的工程的图'] and el.capture(other).rows == before
    window.press('别的工程的图')
    assert window.says('别的工程的图', 1) == '已撤掉'


def test_it_opens_on_what_the_ai_changed_when_there_are_no_shots(page):
    dialog = AiCutDialog(page, page.project_path)
    assert dialog.shots_tab.isChecked()                             # nothing yet: how to begin
    dialog.close()
    notes(page, 2)
    dialog = AiCutDialog(page, page.project_path)
    assert dialog.edits_tab.isChecked() and dialog.desk.isVisibleTo(dialog)
    dialog.close()


def test_the_switch_keeps_the_filters_with_the_shots(page):
    window = Window(page)
    dialog = window.dialog
    assert window.list.isVisible() and not dialog.board.isVisible() and not dialog.count.isVisible()
    assert '列在这里' in window.list.empty() and window.rows() == []
    dialog.shots_tab.click()
    assert dialog.board.isVisible() and dialog.count.isVisible() and not window.list.isVisible()
    dialog.edits_tab.click()
    assert dialog.show_sheet(sheet_for(page))                       # 「看一下右边」: the new sheet comes to the front
    assert dialog.board.isVisible() and dialog.filter_buttons['all'].isVisible() and not window.list.isVisible()


def test_it_reads_the_project_only_while_it_is_seen_and_once_for_many_changes(page, monkeypatch):
    from twobyteasr.studio import ai_edit_list
    read = []
    monkeypatch.setattr(ai_edit_list, 'listed', lambda project, listed=ai_edit_list.listed: read.append(1) or listed(project))
    window = Window(page)
    assert len(read) == 1
    edit(page, layer(200), '一')
    edit(page, layer(400), '二')
    page.undo_stack.undo()
    window.settle()
    assert len(read) == 2 and window.rows() == ['一']
    window.dialog.shots_tab.click()
    page.undo_stack.redo()
    window.settle()
    assert len(read) == 2
    window.dialog.edits_tab.click()
    assert len(read) == 3 and window.rows() == ['一', '二']


def test_a_long_list_opens_and_follows_without_a_wait(page):
    """600 edits: the window is never held, neither when it opens, nor after a change, nor while it scrolls."""
    project = page.project
    base, table, clips = project.video_tracks[0].clips[0], el.read(project), []
    for n in range(600):
        clip = copy.deepcopy(base)
        clip.id, clip.timeline_in_ms, clip.timeline_out_ms = f'clip-{n:04}', n*40, n*40 + 40
        clip.source_in_ms, clip.source_out_ms = 0, 40
        clips.append(clip)
        table['touched'][clip.id] = {'t.opacity': 1.}
        table['changes'].append({'id': f'e{n + 1}', 'start_ms': n*40, 'end_ms': n*40 + 40, 'source_ms': None, 'shot': '',
                                 'what': f'第 {n} 处', 'why': '为什么要这样', 'state': 'on',
                                 'parts': [{'kind': 'video', 'id': clip.id, 'field': 't.opacity', 'before': .5, 'after': 1.}]})

    def many(working):
        working.video_tracks[0].clips[:] = clips
        working.studio_state[el.KEY] = table
    step(page, many)
    project = page.project

    def spent(work):
        began = time.perf_counter()
        work()
        window.list.viewport().repaint()
        return (time.perf_counter() - began)*1000
    opened, followed = [], []
    for _ in range(3):
        window = Window(page)
        window.dialog.shots_tab.click()
        window.list.model().show([])
        window.list.changed()
        opened.append(spent(window.dialog.edits_tab.click))
        assert len(window.rows()) == 600
        window.dialog.close()
    window = Window(page)
    for value in (.9, .8, .7):
        change_clip(project, page.undo_stack, 'clip-0300', lambda clip: setattr(clip.transform, 'opacity', value))
        followed.append(spent(window.list.refresh))
    assert '你改过：透明度' in window.says('第 300 处')
    bar = window.list.verticalScrollBar()
    scrolled = sorted(spent(lambda: bar.setValue(at)) for at in range(0, bar.maximum(), bar.maximum()//40))[20]
    print(f'open {min(opened):.0f} ms, follow {min(followed):.0f} ms, a scroll step {scrolled:.0f} ms')
    assert min(opened) < 100 and min(followed) < 150 and scrolled < 40
