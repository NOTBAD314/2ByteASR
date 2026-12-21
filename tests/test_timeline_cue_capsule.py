"""The 当前字幕 commands. 2026-11-12 (user, draft B split in two): a pill left of the transport, locate /
start / end icons on its right. 2026-12-20 (user, toolbar layout 甲): they are in 更多; 居中 stays on the bar."""
from PySide6.QtWidgets import QLabel
from twobyteasr.projects.studio_project import StudioCue
from tests.test_review_replay_and_window_bounds import _page


def _groups(page):
    return {group.property('commandGroup'): widgets
            for group, widgets in zip(page._timeline_group_widgets, page._timeline_command_groups)}


def test_cue_commands_left_the_bar_for_more_and_the_capture_menu(tmp_path, monkeypatch):
    """2026-12-20 (user, toolbar layout 甲): the 当前字幕 pill, 字幕起点 / 终点 and 保存当前帧 / 制作封面 left the
    bar; 更多 names the subtitle and lists what the pill held, 截图 under the picture has the frame and the cover."""
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 10000, 13000, '甲'), StudioCue('b', 14000, 16000, '乙')])
    try:
        roles = [group.property('commandGroup') for group in page._timeline_group_widgets]
        groups = _groups(page)
        assert roles == ['editing', 'layers', 'more', 'transport', 'navigation', 'view', 'display']
        pill = (page.cue_capsule_badge, *page._cue_capsule_buttons[2:])     # the first two are 起点 / 终点
        assert page._cue_capsule_buttons[:2] == (page.cue_start_button, page.cue_end_button)
        assert [w.property('commandSource') for w in pill[1:]] == [
            '波纹向前合并 ({key})', '波纹向后合并 ({key})', '删除当前字幕 ({key})']
        moved = (*pill, page.cue_start_button, page.cue_end_button, page.save_frame_button, page.make_cover_button)
        assert all(widget.parentWidget() is page and not widget.isVisible() for widget in moved)
        assert groups['navigation'] == [page.selection_center_toggle] and page.selection_center_toggle.isVisible()
        assert page.selection_center_toggle.accessibleName() == '播放头持续居中'
        assert page.selection_center_toggle.isCheckable() and page.selection_center_toggle.text() == '居中'
        assert roles.index('navigation') > roles.index('transport')
        assert not page.cue_boundary_button.isVisible()
        assert not any(label.text() == '时间轴' for label in page._timeline_command_bar.findChildren(QLabel))
        assert 'Alt+J' in page.cue_start_button.toolTip() and 'Alt+J' in page.cue_end_button.toolTip()
        page.select_cue('b'); app.processEvents()
        more = page.cue_more_button.menu()
        more.aboutToShow.emit()
        texts = [action.text() for action in more.actions()]
        assert texts[0] == '当前字幕 #2'
        tail = texts.index('')                              # the group ends at the first separator
        for button in page._cue_capsule_buttons:
            assert button.toolTip() in texts[1:tail], button.toolTip()
        capture = page.capture_menu_button
        assert capture.isVisible() and capture.parentWidget() is page.preview_foot_bar
        capture.menu().aboutToShow.emit()
        shown = [action.text() for action in capture.menu().actions()]
        assert shown[0].startswith('保存当前帧') and '制作封面' in shown
        assert shown[shown.index('制作封面') + 1:] == [action.text() for action in page.make_cover_button.menu().actions()]
        page.frame_capture.busy = True                      # the button's own handler answers, nothing is saved
        capture.menu().actions()[0].trigger()
        assert '正在保存已捕获的帧' in page.save_state.text()
    finally:
        page.frame_capture.busy = False
        page.close_page(); page.deleteLater(); app.processEvents()


def test_pill_names_the_selection_and_jumps_to_start_and_end(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 10000, 13000, '甲'), StudioCue('b', 14000, 16000, '乙')])
    calls = []

    def seek(seconds, **kwargs):
        calls.append(seconds); page.timeline.set_playhead(round(seconds * 1000))

    monkeypatch.setattr(page, '_seek', seek)
    try:
        page.cue_controller.cancel_selection(); app.processEvents()
        assert page.cue_capsule_badge.text() == '#—'
        assert not any(button.isEnabled() for button in page._cue_capsule_buttons)
        assert page.selection_center_toggle.isEnabled()
        page.select_cue('b'); app.processEvents()
        assert page.cue_capsule_badge.text() == '#2'
        assert all(button.isEnabled() for button in page._cue_capsule_buttons)
        # An older pinned E target must not disagree with the pill's selected
        # subtitle. The toggle command itself retains its editor ownership.
        monkeypatch.setattr(page,'_subtitle_navigation_cue',lambda:(page.timeline._timeline_cue_by_id['a'],'original'))
        page.cue_end_button.click(); page.cue_end_button.click()
        page.cue_start_button.click()
        assert calls == [16.0, 16.0, 14.0] and page.selected_cue_id == 'b'
        # 2026-12-20: the same jumps from 更多, where the two buttons went.
        more = page.cue_more_button.menu(); more.aboutToShow.emit()
        rows = {action.text(): action for action in more.actions()}
        rows[page.cue_end_button.toolTip()].trigger(); rows[page.cue_start_button.toolTip()].trigger()
        assert calls == [16.0, 16.0, 14.0, 16.0, 14.0] and page.selected_cue_id == 'b'
        del calls[3:]
        before = (len(calls), page.timeline.visible_duration_ms)
        page.selection_center_toggle.click()
        assert (len(calls), page.timeline.visible_duration_ms) == before
        page.timeline.set_playhead(10000)
        page.cue_boundary_button.click()
        assert calls[-1]==13.0  # clicked(bool) still executes the Alt+J toggle
        page.select_cue('b')
        page._cue_capsule_buttons[-1].click(); app.processEvents()  # delete
        assert [cue.id for cue in page.project.cues] == ['a']
    finally:
        page.close_page(); page.deleteLater(); app.processEvents()
