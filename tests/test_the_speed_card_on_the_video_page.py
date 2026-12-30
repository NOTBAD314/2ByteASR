"""「視頻」頁的速度卡：在真的 Studio 頁面上點、打字、套用，再剪、存、重開、撤銷。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fractions import Fraction

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.speed_page import CUTS, LONG, WORDS, spans, speed_page, word_times
from tests.studio_layers import opened
from twobyteasr.timeline.clip_speed_batch import EACH, SPEED, TOTAL, too_fast_for_older_versions

CTRL, SHIFT, PLAIN = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier
START = [(0, 6_000), (6_000, 13_000), (13_000, 20_000)]


@pytest.fixture
def page(tmp_path, monkeypatch):
    with speed_page(tmp_path, monkeypatch) as page:
        unfold(page)
        yield page


def settle():
    for _ in range(6):
        QApplication.processEvents()


def undo(page):
    page._undo_interactive()
    settle()


def redo(page):
    page._redo_interactive()
    settle()


def unfold(page):
    page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
    page.selection_center_toggle.setChecked(False)                      # 不然播放頭在正中間，後半部在畫面外
    page.timeline_fit_button.click()
    settle()
    if not page.speed_card.card.is_expanded():
        QTest.mouseClick(page.speed_card.card.header, Qt.MouseButton.LeftButton, pos=QPoint(30, 12))
    assert page.speed_card.card.is_expanded()


def click(page, number, keys=PLAIN, track="V1"):
    """這一段在時間軸上的中間點一下。"""
    timeline = page.timeline
    clip = next(item for item in page.project.video_tracks if item.id == track).clips[number]
    where = QPoint(round(timeline._time_to_x((clip.timeline_in_ms + clip.timeline_out_ms) // 2)),
                   round(timeline._video_track_rects()[track].center().y()))
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, keys, where)
    settle()


def press(widget):
    assert widget.isEnabled() and not widget.isHidden()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(12, widget.height() // 2))
    settle()


def type_in(field, text, *, enter=False):
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, text)
    if enter:
        QTest.keyClick(field, Qt.Key.Key_Return)
    settle()


def lock_row(page, action, kind, key):
    """在軌道頭上點鎖。"""
    from twobyteasr.studio.studio_track_header import action_at
    row = next(rect for k, name, rect in page.timeline._row_layout()[3] if (k, name) == (kind, key))
    place = next(QPoint(x + 3, y + 3) for y in range(int(row.top()), int(row.bottom())) for x in range(0, 260)
                 if action_at(action, x, y, row) == "lock")
    QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, PLAIN, place)
    settle()


def where_a_save_is(page, request, finished, failed):
    """存檔沒有回報時，說清楚停在哪一步。"""
    import sys
    import traceback
    from twobyteasr.projects.persistence_queue import queue_for
    queue = queue_for(page)
    writer = queue.worker_thread
    stack = sys._current_frames().get(writer.ident) if writer is not None and writer.is_alive() else None
    return dict(request=request, finished=finished, state=page.save_state.text(), why=page.save_state.toolTip(),
                clean=page.undo_stack.isClean(), jobs=queue.jobs_started, failed=failed,
                active=getattr(queue.active, "kind", None), pending=getattr(queue.pending, "kind", None),
                editors=[name for name in ("_canvas_editor", "_list_inline_editor", "_save_conflict", "_style_application_busy")
                         if getattr(page, name, None)],
                writer=traceback.format_stack(stack) if stack is not None else None)


def said(page):
    """卡片現在說的話。"""
    return {name: line.text() for name, line in page.speed_card.lines.items() if not line.isHidden()}


def heard_at(project, moment):
    """錄影的這一刻在時間軸的哪裡：從片段自己算。"""
    clip = next(clip for clip in project.video_tracks[0].clips if clip.source_in_ms <= moment < clip.source_out_ms)
    return clip.timeline_in_ms + Fraction((moment - clip.source_in_ms) * (clip.timeline_out_ms - clip.timeline_in_ms),
                                          clip.source_out_ms - clip.source_in_ms)


def in_step(project, extra=0):
    found = word_times(project)
    for name, edges in WORDS.items():
        for number, (a, b) in enumerate(zip(edges, edges[1:])):
            assert abs(found[name][number][0] - heard_at(project, a)) <= .5 + extra
            assert abs(found[name][number][1] - heard_at(project, b)) <= .5 + extra


# ---------------------------------------------------------------- 一段

def test_a_typed_speed_shows_the_difference_first_and_enter_writes_one_step(page):
    card = page.speed_card
    click(page, 0)
    assert card.speed.value() == 1 and card.length.text() == "00:00:06.000" and not card.use.isEnabled() and not card.restore.isEnabled()
    type_in(card.speed, "2")
    assert card.length.text() == "00:00:03.000"
    assert said(page) == {"length": "时长 00:06.000 → 00:03.000，短了 00:03.000", "after": "后面的内容提前 00:03.000"}
    assert spans(page.project) == START and page.undo_stack.count() == 0            # 只是算給人看
    type_in(card.speed, "2", enter=True)
    assert spans(page.project) == [(0, 3_000), (3_000, 10_000), (10_000, 17_000)] and page.undo_stack.count() == 1
    in_step(page.project)
    assert card.card.summary.text().replace("…", "") in "2× · 00:03.000"
    assert "00:06.000 → 00:03.000" in page.save_state.text()
    assert page.timeline.selected_video_clip_id == page.project.video_tracks[0].clips[0].id
    after = word_times(page.project)
    undo(page)
    assert spans(page.project) == START and word_times(page.project)["c3"] == [(14_000, 15_000), (15_000, 16_000)]
    assert card.speed.value() == 1 and card.length.text() == "00:00:06.000"
    redo(page)
    assert spans(page.project)[0] == (0, 3_000) and word_times(page.project) == after and card.speed.value() == 2


def test_the_playhead_stays_on_the_same_picture(page):
    """播放頭停在錄影的哪一刻，變速後還是那一刻；沒開波紋時，後面的不動，播放頭也不動。"""
    card = page.speed_card
    for ripple, at, then in ((True, 4_000, 2_000), (True, 15_000, 12_000), (False, 4_000, 2_000), (False, 15_000, 15_000)):
        click(page, 0)
        if card.ripple.isChecked() != ripple:
            press(card.ripple)
        page.timeline.set_playhead(at)
        type_in(card.speed, "2", enter=True)
        assert spans(page.project)[0] == (0, 3_000) and page.timeline.playhead_ms == then
        undo(page)


def test_coming_back_to_the_window_leaves_the_playhead_where_it_is(page):
    """沒有播放器時，播放器的時間一直是 0：視窗回到前面（或頁面動畫結束）不可以把播放頭拉回片頭。"""
    assert not page.video.controller
    page.timeline.set_playhead(4_000)
    page._queue_foreground_transport_restore()
    settle()
    assert page.timeline.playhead_ms == 4_000


def test_coming_back_to_the_window_moves_the_time_line_at_once_and_not_under_the_next_drag(page):
    """視窗回到前面時，時間軸當場捲到播放頭；晚半秒才捲，會從剛要拖動的滑鼠底下滑走（12-30，GitHub 上拖動聲音的測試）。"""
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)                       # 播放頭在正中間，是預設
    timeline.set_playhead(4_000)
    timeline.set_visible_window(0, 20_000)
    timeline._manual_view_hold, timeline._follow_suspended_until = False, 0
    settle()
    assert timeline.visible_start_ms == 0
    page._queue_foreground_transport_restore()
    QApplication.processEvents()
    assert (timeline.visible_start_ms, timeline.playhead_ms) == (-6_000, 4_000)
    settle()
    page._apply_project_playhead(timeline.playhead_ms)
    assert (timeline.visible_start_ms, timeline.playhead_ms) == (-6_000, 4_000)


def test_a_page_without_a_picture_says_so_at_once_and_not_over_what_comes_next(page):
    """視窗回到前面時就說「視頻預覽不可用」；晚一點才說，會蓋掉後來的訊息（12-30，GitHub 上木偶下載的測試）。"""
    page.video._playback_source_dead = False
    page._queue_foreground_transport_restore()
    QApplication.processEvents()
    assert page.video._playback_source_dead and page.save_state.text() == "视频预览不可用"
    page.save_state.setText("木偶核心包已就绪")
    settle()
    page.video._reconcile_position()
    assert page.save_state.text() == "木偶核心包已就绪"


@pytest.mark.parametrize("chosen, speed", [((0, 1, 2), "2"), ((0, 1, 2), "0.5"), ((2,), "2"), ((0,), "0.5")])
def test_a_film_that_plays_from_end_to_end_at_another_speed_keeps_its_place(page, chosen, speed):
    """整部影片都還在、片段相接，只是速度不同：播放器回報的是錄影的時間，播放頭要換算過，不能照抄。

    2026-12-30 以前這樣的影片被當成原速：2 倍速時點 2.51 秒，播放頭跳到 5.03 秒，切割也切在那裡。
    """
    def lands(moment):
        """點在有這個畫面的地方，然後播放器說它停在錄影的這一刻。"""
        there = heard_at(page.project, moment)
        page.timeline.set_playhead(round(there))
        page._position_changed(moment / 1000)
        settle()
        return abs(page.timeline.playhead_ms - there) <= 1

    moments = (0, 1_000, 5_020, 9_000, 14_500, 19_900)
    assert all(map(lands, moments))
    for number in chosen:
        click(page, number, CTRL if number != chosen[0] else PLAIN)
    type_in(page.speed_card.speed, speed, enter=True)
    assert page.undo_stack.count() == 1 and [clip.playback_rate != 1 for clip in page.project.video_tracks[0].clips] == [k in chosen for k in range(3)]
    assert [moment for moment in moments if not lands(moment)] == []
    undo(page)
    assert all(map(lands, moments))


def test_a_typed_length_and_the_button_and_back_to_the_first_speed(page):
    card = page.speed_card
    click(page, 1)
    type_in(card.length, "0:09.333")
    assert card.speed.value() == .75 and said(page)["after"] == "后面的内容延后 00:02.333"
    press(card.use)
    assert spans(page.project) == [(0, 6_000), (6_000, 15_333), (15_333, 22_333)]
    in_step(page.project)
    press(card.restore)
    assert spans(page.project) == START and page.undo_stack.count() == 2 and not card.restore.isEnabled()
    assert word_times(page.project) == {name: [(a, b) for a, b in zip(edges, edges[1:])] for name, edges in WORDS.items()}


def test_leaving_the_field_or_enter_without_a_change_writes_nothing(page):
    """4/3 倍的片段欄位上寫 1.333：在欄位裡按 Enter 不是要把它改成 1.333。"""
    card = page.speed_card
    click(page, 0)
    type_in(card.length, "4.5", enter=True)
    rate = page.project.video_tracks[0].clips[0].playback_rate
    assert rate == 6 / 4.5 and card.speed.value() == 1.333
    for _ in range(2):
        card.speed.setFocus()
        QTest.keyClick(card.speed, Qt.Key.Key_Return)
    card.length.setFocus()
    QTest.keyClick(card.length, Qt.Key.Key_Return)
    settle()
    assert page.undo_stack.count() == 1 and page.project.video_tracks[0].clips[0].playback_rate == rate
    assert not card.use.isEnabled()


@pytest.mark.parametrize("text", ["", "abc", "1:2:3:4", "-3", "0"])
def test_a_length_that_is_none_is_not_written(page, text):
    click(page, 0)
    type_in(page.speed_card.length, text or " ", enter=True)
    assert "refused" in said(page) and not page.speed_card.use.isEnabled()
    assert spans(page.project) == START and page.undo_stack.count() == 0


def test_a_draft_is_for_the_clips_it_was_typed_for(page):
    click(page, 0)
    type_in(page.speed_card.speed, "3")
    page._refresh_video_transform_panel()                               # 頁面自己重畫：打到一半的還在
    assert page.speed_card.speed.value() == 3 and page.speed_card.use.isEnabled()
    click(page, 1)
    assert page.speed_card.speed.value() == 1 and not page.speed_card.use.isEnabled()
    assert spans(page.project) == START


# ---------------------------------------------------------------- 多選

def test_clips_chosen_with_ctrl_and_shift_change_in_one_step(page):
    card = page.speed_card
    click(page, 0)
    assert card.share_segments.isHidden()
    click(page, 2, CTRL)
    assert card.card.summary.text() and card.chosen() == {page.project.video_tracks[0].clips[n].id for n in (0, 2)}
    assert card.length.text() == "00:00:13.000" and not card.share_segments.isHidden()
    press(card.quick[2])                                                # 2×
    assert said(page) == {"length": "时长 00:13.000 → 00:06.500，短了 00:06.500", "after": "后面的内容提前 00:06.500"}
    press(card.use)
    assert spans(page.project) == [(0, 3_000), (3_000, 10_000), (10_000, 13_500)] and page.undo_stack.count() == 1
    in_step(page.project)
    click(page, 0)
    click(page, 2, SHIFT)
    assert len(card.chosen()) == 3 and card.speed.value() == 0 and card.speed.text() == "—"     # 三段速度不同
    type_in(card.length, "10")
    press(card.use)
    assert spans(page.project)[-1][1] == 10_000 and page.undo_stack.count() == 2
    assert {round(clip.playback_rate, 2) for clip in page.project.video_tracks[0].clips} == {2.}
    in_step(page.project)
    page._undo_interactive()
    undo(page)
    assert spans(page.project) == START


def test_each_clip_can_get_the_same_length(page):
    card = page.speed_card
    click(page, 0)
    click(page, 2, SHIFT)
    card.share.setCurrentIndex(card.share.findData(EACH))
    card.share.activated.emit(card.share.currentIndex())
    assert card.length.text() == ""                                     # 三段不一樣長
    type_in(card.length, "4", enter=True)
    assert spans(page.project) == [(0, 4_000), (4_000, 8_000), (8_000, 12_000)]
    in_step(page.project)
    press(card.restore)
    assert spans(page.project) == START


# ---------------------------------------------------------------- 字幕與後面

def test_without_ripple_the_rest_stays_and_the_card_says_what_stays_empty(page):
    card = page.speed_card
    click(page, 1)
    press(card.ripple)
    press(card.quick[2])
    assert said(page)["after"] == "后面的内容不动，空出 00:03.500"
    press(card.use)
    assert spans(page.project) == [(0, 6_000), (6_000, 9_500), (13_000, 20_000)]
    in_step(page.project)
    assert word_times(page.project)["c3"] == [(14_000, 15_000), (15_000, 16_000)]
    type_in(card.speed, "0.5")
    assert "后面只空着 00:03.500，放慢需要 00:10.500" in said(page)["refused"] and not card.use.isEnabled()
    press(card.ripple)
    assert "refused" not in said(page) and card.use.isEnabled()          # 打開波紋就行了
    press(card.ripple)
    press(card.restore)
    assert spans(page.project) == START and word_times(page.project)["c2"] == [(7_000, 8_500), (8_500, 9_000)]


def test_a_clip_on_a_track_above_changes_alone_and_ripple_is_not_offered_as_a_way_out(tmp_path, monkeypatch):
    with speed_page(tmp_path, monkeypatch, over=[(2_000, 4_000), (5_000, 9_000)]) as page:
        unfold(page)
        card, words = page.speed_card, word_times(page.project)
        click(page, 0, track="V2")
        type_in(card.speed, "0.5")
        assert not card.use.isEnabled() and "后面只空着 00:01.000，放慢需要 00:02.000" in said(page)["refused"]
        assert "波纹" not in said(page)["refused"]                       # 波紋開著也不會推叠加軌的後段
        type_in(card.speed, "0.8")
        assert said(page)["after"] == "叠加轨道上的片段只改自己，后面的片段不动"
        press(card.use)
        above = next(track for track in page.project.video_tracks if track.id == "V2").clips
        assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in above] == [(2_000, 4_500), (5_000, 9_000)]
        assert spans(page.project) == START and word_times(page.project) == words
        undo(page)
        assert [clip.timeline_out_ms for clip in next(track for track in page.project.video_tracks if track.id == "V2").clips] == [4_000, 9_000]


def test_captions_left_behind_are_left_and_the_card_warns(page):
    card, before = page.speed_card, word_times(page.project)
    click(page, 0)
    press(card.captions)
    press(card.quick[2])
    assert said(page)["captions"] == "字幕留在原来的时间，会和变速后的声音错开"
    press(card.use)
    assert spans(page.project)[0] == (0, 3_000) and word_times(page.project) == before
    undo(page)
    press(card.captions)
    press(card.quick[2])
    press(card.use)
    in_step(page.project)


# ---------------------------------------------------------------- 舊版只認到 8 倍

def test_more_than_eight_times_cannot_be_written_and_the_card_says_why(page):
    card = page.speed_card
    click(page, 0)
    for field, text in ((card.speed, "8.5"), (card.speed, "100"), (card.length, "0.7")):
        type_in(field, text, enter=True)
        assert "1.3.3" in said(page)["refused"] and "8 倍" in said(page)["refused"] and "00:00.750" in said(page)["refused"]
        assert not card.use.isEnabled() and page.undo_stack.count() == 0 and spans(page.project) == START
    press(card.fix)                                                     # 改用 00:00.750
    assert card.length.text() == "00:00:00.750" and card.use.isEnabled()
    type_in(card.speed, "20")
    press(card.fix)                                                     # 改用 8 倍
    assert card.speed.value() == 8
    press(card.use)
    assert page.project.video_tracks[0].clips[0].playback_rate == 8 and spans(page.project)[0] == (0, 750)
    in_step(page.project)


def test_a_project_that_already_has_a_faster_clip_says_so_and_offers_a_way_back(page):
    from twobyteasr.timeline.clip_speed import set_speed_command
    card = page.speed_card
    page.undo_stack.push(set_speed_command(page.project, page.project.video_tracks[0].clips[2].id, 20, page=page))
    click(page, 0)
    click(page, 2, SHIFT)
    assert said(page)["refused"].startswith("1 个片段比 8 倍快") and not card.fix.isHidden()
    press(card.fix)
    press(card.use)
    assert spans(page.project) == [(0, 6_000), (6_000, 13_000), (13_000, 13_875)]       # 另外兩段沒動
    assert not too_fast_for_older_versions(page.project.video_tracks) and "refused" not in said(page)


# ---------------------------------------------------------------- 鎖住的軌

def test_a_locked_caption_track_is_named_and_stays(page):
    card = page.speed_card
    lock_row(page, "subtitle", "speaker", "S01")
    assert page.project.studio_state["locked_speakers"] == ["S01"]
    click(page, 0)
    press(card.quick[2])
    assert said(page)["behind"].endswith("：乙")
    lock_row(page, "subtitle", "speaker", "S01")
    assert "behind" not in said(page) and card.use.isEnabled()           # 解鎖後馬上不說了，打到一半的還在
    lock_row(page, "subtitle", "speaker", "S01")
    press(card.use)
    found = word_times(page.project)
    assert found["c1"] == [(5_000, 5_500), (5_500, 5_900)] and found["c0"] == [(500, 1_000), (1_000, 1_500)]
    assert "锁定" in page.save_state.text()


def test_a_locked_video_track_takes_no_speed_until_it_is_unlocked(page):
    card = page.speed_card
    click(page, 0)
    page._video_track_action("V1", "locked")
    settle()
    assert not card.speed.isEnabled() and not card.use.isEnabled() and not card.restore.isEnabled()
    assert "锁定" in said(page)["left_out"] and not page.video_unlock_button.isHidden()
    press(page.video_unlock_button)
    assert card.speed.isEnabled() and "left_out" not in said(page)
    type_in(card.speed, "2", enter=True)
    assert spans(page.project)[0] == (0, 3_000)


def test_nothing_chosen_says_what_to_do(page):
    page.timeline.selected_segment_ids = set()
    page.timeline.selected_video_clip_id = ""
    page.timeline.segment_selection_changed.emit(set())
    assert said(page) == {"hint": "先在时间轴上选中视频片段"} and not page.speed_card.speed.isEnabled()


# ---------------------------------------------------------------- 再剪、存、重開、撤銷

def test_cut_trimmed_saved_reopened_and_taken_back(tmp_path, monkeypatch):
    from tests.test_w2e_object_mask_and_tracking import await_gui
    from twobyteasr.diagnostics import event_log
    from twobyteasr.projects.studio_project import load_project
    with speed_page(tmp_path, monkeypatch) as page:
        unfold(page)
        card, path = page.speed_card, page.project_path
        states = [(spans(page.project), word_times(page.project))]

        def step():
            in_step(page.project, 1)
            states.append((spans(page.project), word_times(page.project)))
            assert page.undo_stack.count() == len(states) - 1
        click(page, 1)
        type_in(card.speed, "2", enter=True)
        step()
        assert spans(page.project) == [(0, 6_000), (6_000, 9_500), (9_500, 16_500)]
        page.timeline.set_playhead(8_000)
        page._command_callbacks["split_at_playhead"]()                  # Ctrl+K
        settle()
        step()
        assert spans(page.project) == [(0, 6_000), (6_000, 8_000), (8_000, 9_500), (9_500, 16_500)]
        click(page, 2)
        type_in(card.length, "6", enter=True)                           # 剪開的後半段再變速
        step()
        assert spans(page.project)[2:] == [(8_000, 14_000), (14_000, 21_000)]
        finished, failed, emit = [], [], event_log.emit
        monkeypatch.setattr(event_log, "emit", lambda name, **fields: (
            failed.append((name, fields.get("error"))) if "failed" in name else None, emit(name, **fields))[1])
        request = page.save(on_finished=lambda *result: finished.append(result))
        await_gui(lambda: finished and page.undo_stack.isClean(),
                  lambda: where_a_save_is(page, request, finished, failed), seconds=20)
        assert spans(load_project(path)) == states[-1][0] and word_times(load_project(path)) == states[-1][1]
        press(card.restore)
        step()
        for state in reversed(states[:-1]):
            undo(page)
            assert (spans(page.project), word_times(page.project)) == state
        for state in states[1:]:
            redo(page)
            assert (spans(page.project), word_times(page.project)) == state
        undo(page)                                                      # 停在存檔時的樣子
        assert page.undo_stack.isClean()
    with opened(path, monkeypatch, seconds=30) as page:
        unfold(page)
        assert (spans(page.project), word_times(page.project)) == states[3]
        click(page, 2)
        assert page.speed_card.length.text() == "00:00:06.000"
        press(page.speed_card.restore)
        click(page, 1)
        press(page.speed_card.restore)
        assert spans(page.project) == [(0, 6_000), (6_000, 10_000), (10_000, 13_000), (13_000, 20_000)]
        assert word_times(page.project) == states[0][1]


# ---------------------------------------------------------------- 找得到

def test_the_search_of_the_app_opens_the_card(page):
    from twobyteasr.studio.palette_places import PLACES
    page.speed_card.card.set_expanded(False)
    page.context_drawer.setCurrentIndex(0)
    place = next(place for place in PLACES if place.title == "速度")
    place.open(page)
    settle()
    assert page.speed_card.card.is_expanded() and page.context_drawer.currentIndex() == page.video_transform_tab_index
    assert page.speed_card.speed.isEnabled()                            # 沒選就選播放頭處的那一段


def test_every_sentence_of_the_card_is_translated():
    import ast
    import json
    from pathlib import Path
    import twobyteasr
    root = Path(twobyteasr.__file__).parent
    said_there = set()
    for name in ("studio/clip_speed_card.py", "timeline/clip_speed_batch.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        notes = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}         # docstrings
        said_there |= {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                       and id(node) not in notes and any("\u4e00" <= sign <= "\u9fff" for sign in node.value)}
    for language in ("en", "ja", "zh-Hant"):
        table = json.loads((root / "locales" / f"{language}.json").read_text(encoding="utf-8"))
        assert not {text for text in said_there if text not in table}, language
