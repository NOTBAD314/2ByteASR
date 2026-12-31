"""The precise foreground case from the audio-drag fix, using the N15 inspector."""
import pytest
from PySide6.QtWidgets import QApplication
from tests.speed_page import speed_page


@pytest.fixture
def page(tmp_path, monkeypatch):
    with speed_page(tmp_path, monkeypatch) as window:
        window.selection_center_toggle.setChecked(False)
        window.timeline_fit_button.click()
        settle()
        yield window


def settle():
    for _ in range(6):
        QApplication.processEvents()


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



@pytest.mark.parametrize("state", ["MEDIA_OPENING", "RECOVERING"])
def test_loading_does_not_use_an_unattached_zero_clock(page, state):
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)
    timeline.set_playhead(4000)
    timeline.set_visible_window(0, 20000)
    timeline._manual_view_hold, timeline._follow_suspended_until = False, 0
    settle()
    page.video._startup_state = state
    page._queue_foreground_transport_restore()
    QApplication.processEvents()
    assert (timeline.visible_start_ms, timeline.playhead_ms) == (0, 4000)
