"""Export running page (2026-12-07, second pass 12-08): nothing moves while progress arrives, the picture
box has the video's own aspect ratio, a portrait video gets its own arrangement, the stages are one
segmented bar along the bottom, the speed has its own card, and the subtitle roll follows the encoder."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.studio_render import STAGE_ENCODE, STAGE_MUX
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


def _project(tmp_path, width=1920, height=1080):
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=755_000,
                                                width=width, height=height))
    project.cues = [StudioCue(id=f"c{n}", start_ms=1000 + n * 2000, end_ms=2500 + n * 2000, text=f"第 {n} 句")
                    for n in range(40)]
    return project


@pytest.fixture
def make(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    app = QApplication.instance() or QApplication([])
    ini = lambda *a: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(studio_export_ui, "QSettings", ini)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    made = []

    def create(width=1920, height=1080, size=(1600, 852)):
        project = _project(tmp_path, width, height)
        window = studio_export_ui.StudioExportWorkspace(project, str(tmp_path / "preview.ass"))
        window._export_project = project
        window.resize(*size)
        window.show()
        window.pages.setCurrentWidget(window.exporting_page)
        window.exporting_page.begin_run()
        app.processEvents()
        made.append(window)
        return window
    yield app, create
    for window in made:
        window.close()
        window.deleteLater()
    app.processEvents()


def _encode_update(app, window, seconds):
    window._progress_target = int(seconds / 755 * 100)
    window._stage_percent = seconds / 755 * 100
    window._paint_progress_copy({"stage": STAGE_ENCODE, "frame": str(int(seconds * 60)), "fps": "222.39", "speed": "3.71x",
                                 "out_time_ms": str(int(seconds * 1_000_000))})
    app.processEvents()


def _geometry(window):
    names = ("render_preview_host", "render_percent", "progress", "processing_info", "eta_label", "subtitle_roll",
             "speed_card")
    return {name: getattr(window, name).geometry().getRect() for name in names} | {
        f"stage{index}": row.geometry().getRect() for index, row in enumerate(window.render_stage_labels) if not row.isHidden()}


def test_progress_updates_do_not_move_anything(make):
    app, create = make
    window = create()
    _encode_update(app, window, 1)
    before = _geometry(window)
    # ffmpeg reports about twice a second: 300 updates is two and a half minutes of encoding.
    for step in range(2, 302):
        _encode_update(app, window, step * 0.25)
    assert _geometry(window) == before


@pytest.mark.parametrize("width,height", [(1920, 1080), (1080, 1920), (2560, 1080)])
def test_picture_box_has_the_videos_aspect_ratio(make, width, height):
    app, create = make
    window = create(width, height)
    host = window.render_preview_host
    assert abs(host.width() / host.height() - width / height) < 0.02
    assert host.geometry().bottom() <= window.render_body.height()


def test_picture_box_follows_the_first_processed_frame(make):
    app, create = make
    window = create()
    assert window.render_body.arrangement() == "wide"
    window.render_preview.setPixmap(QPixmap(720, 1280))
    app.processEvents()
    host = window.render_preview_host
    assert abs(host.width() / host.height() - 720 / 1280) < 0.02
    assert window.render_body.arrangement() == "tall"


def test_landscape_puts_the_roll_beside_the_picture_and_the_stages_under_both(make):
    app, create = make
    window = create()
    body, page = window.render_body, window.exporting_page
    picture, strip = window.render_preview_host.geometry(), page.strip.geometry()
    assert body.arrangement() == "wide"
    assert body.lower.geometry().left() > picture.right() and body.speed.geometry().left() > picture.right()
    assert body.speed.geometry().bottom() < body.lower.geometry().top()
    assert strip.top() > picture.bottom() and strip.top() > body.lower.geometry().bottom()
    assert strip.left() == 0 and strip.width() == body.width()


def test_portrait_video_gets_its_own_arrangement(make):
    app, create = make
    window = create(1080, 1920)
    body, page = window.render_body, window.exporting_page
    picture = window.render_preview_host.geometry()
    assert body.arrangement() == "tall"
    # The picture uses the page's height; everything else is to its right, so it is not a thin strip
    # in the middle of an empty column.
    assert picture.left() == 0 and picture.height() > body.height() * 0.9
    for part in (body.summary, body.speed, body.lower, page.strip, body.footer):
        assert part.geometry().left() > picture.right()
    assert body.summary.geometry().right() < body.speed.geometry().left()      # side by side
    assert page.strip.geometry().top() > body.lower.geometry().bottom()


def test_stage_bar_is_cut_where_the_stage_names_are(make):
    app, create = make
    window = create()
    _encode_update(app, window, 412.4)
    bar = window.progress
    shown = [cell for cell in window.render_stage_labels if not cell.isHidden()]
    segments = bar.segments()
    assert [state for _l, _r, state, _f in segments] == ["complete", "complete", "running", "waiting", "waiting"]
    assert [(round(left), round(right)) for left, right, _s, _f in segments] == [
        (cell.geometry().left(), cell.geometry().left() + cell.width()) for cell in shown]
    left, right, _state, fraction = segments[2]
    assert abs(fraction - 0.5462) < 0.001 and right - left > 4 * (segments[0][1] - segments[0][0])   # encoding gets the room
    # 兔白 sits where the fill ends, not at the whole-run percentage of the width.
    assert abs(bar.head_share() - (left + (right - left) * fraction) / bar.width()) < 0.001
    assert all("○" not in cell.text() and "●" not in cell.text() for cell in shown)


def test_speed_card_shows_the_encoder_figures(make):
    app, create = make
    window = create()
    card = window.speed_card
    assert card.reading() == {"speed": None, "tags": [], "points": 0}
    _encode_update(app, window, 30)
    reading = card.reading()
    assert reading["speed"] == 3.71 and reading["points"] == 1
    assert reading["tags"][0] == "222 FPS" and "1800" in reading["tags"][1]
    assert window.processing_info.text() == ""         # the figures are on the card, not repeated as a text line
    window._export_notice = "导出预览已停止，成片继续编码；预览错误已保存在诊断信息中。"
    _encode_update(app, window, 31)
    assert window.processing_info.text() == window._export_notice and window.processing_info.isVisible()
    window.exporting_page.begin_run()
    assert card.reading()["speed"] is None


def test_roll_follows_the_encoder(make):
    app, create = make
    window = create()
    roll, page = window.subtitle_roll, window.exporting_page
    # Before the first encoded picture nothing is being burned in: only how many there are (2026-12-23).
    assert roll.count() == 40 and roll.started_count() == 0 and page.roll_count.text() == "共 40 条"
    assert page.roll_title.text() == "要压入的字幕"
    _encode_update(app, window, 21.5)            # inside cue 10 (21.0 s to 22.5 s)
    assert roll.current_index() == 10 and page.roll_count.text() == "11 / 40"
    assert page.roll_title.text() == "正在压入字幕"
    assert roll.scroll_offset() == (10 - roll.LEAD_ROWS) * roll.ROW
    _encode_update(app, window, 22.8)            # between cue 10 and cue 11
    assert roll.current_index() == -1 and roll.started_count() == 11
    window._paint_progress_copy({"stage": STAGE_MUX, "percent": "50"})
    assert roll.started_count() == 40 and window.position_rail.value() == 1000


def test_remaining_time_and_stage_rows(make):
    app, create = make
    window = create()
    _encode_update(app, window, 412.4)
    assert "01:32" in window.eta_label.text()   # (755 - 412.4) / 3.71 = 92 s
    rows = {key: row for row, (key, _name) in zip(window.render_stage_labels, window._stage_specs)}
    encode = rows[STAGE_ENCODE]
    assert encode.state() == "running" and encode.detail() == "54.62%"
    assert "视频编码" in encode.text() and "视频编码" in window.current_stage_title.text()
    waiting = rows[STAGE_MUX]
    assert waiting.state() == "waiting" and waiting.detail() == "等待"
    assert rows[next(iter(rows))].state() == "complete"


def test_details_button_swaps_the_roll_for_the_log(make):
    app, create = make
    window = create()
    page = window.exporting_page
    assert page.roll_panel.isVisible() and not window.running_log.isVisible()
    window.running_details_button.click()
    app.processEvents()
    assert window.running_log.isVisible() and not page.roll_panel.isVisible()
    window.running_details_button.click()
    app.processEvents()
    assert page.roll_panel.isVisible() and not window.running_log.isVisible()


def test_audio_export_has_no_picture_and_no_roll(make):
    app, create = make
    window = create()
    window.render_preview_host.hide()
    window.exporting_page.roll.set_cues([])
    window.exporting_page._sync_lower()
    app.processEvents()
    assert not window.exporting_page.roll_panel.isVisible()
    assert window.render_body.sizes()[0] == 0 and window.render_percent.isVisible()
