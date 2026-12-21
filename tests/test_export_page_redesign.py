"""Export page, design round 10 version 一 (2026-12-20): everything on the page, the picture as large as it goes."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, QSettings, Qt
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject


@pytest.fixture
def make(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    app = QApplication.instance() or QApplication([])
    ini = lambda *a: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(studio_export_ui, "QSettings", ini)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    made = []

    def create(project=None, size=(1640, 862)):
        project = project or SubtitleProject(media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=60_000,
                                                               width=1920, height=1080))
        window = studio_export_ui.StudioExportWorkspace(project, str(tmp_path / "preview.ass"))
        window.resize(*size)
        window.show()
        app.processEvents()
        made.append(window)
        return window
    yield app, create
    for window in made:
        window.close()
        window.deleteLater()
    app.processEvents()


def pick(combo, value):
    combo.setCurrentIndex(combo.findData(value))


def place(widget, window) -> QRect:
    return QRect(widget.mapTo(window, QPoint()), widget.size())


# ---- 影片 -----------------------------------------------------------------------------
def test_everything_is_on_the_page_without_scrolling(make):
    app, create = make
    window = create()
    for field in (window.filename, window.directory, window.extension, window.codec, window.resolution, window.fps,
                  window.quality, window.audio, window.parallel_segments, window.encoder, window.encoder_preset,
                  window.rate_control_choice, window.quality_value, window.profile, window.pixel_format):
        assert field.isVisible()
        assert window.rect().contains(place(field, window))
    assert window.settings_scroll.verticalScrollBar().maximum() == 0
    assert window.settings_scroll.horizontalScrollBar().maximum() == 0
    # Two numbers nobody needs for a normal export stay behind one word.
    assert not window.level.isVisible() and not window.gop.isVisible()
    window.expert_button.setChecked(True)
    app.processEvents()
    assert window.level.isVisible() and window.gop.isVisible()


@pytest.mark.parametrize("size", [(1640, 862), (1920, 1000), (2048, 1050)])
def test_the_picture_fills_its_frame_in_both_directions(make, size):
    _app, create = make
    window = create(size=size)
    host, panel = window.preview_host, window.preview_panel
    assert host.width() == panel.width() - 24                       # only the frame's own margin beside it
    assert abs(host.width() / host.height() - 16 / 9) < 0.05        # so nothing of it is black
    assert host.width() > window.width() * 0.55


def test_the_columns_share_their_edges(make):
    _app, create = make
    window = create()
    left = [place(card, window) for card in (window.file_card, window.picture_card, window.encoding_card)]
    assert len({(rect.left(), rect.right()) for rect in left}) == 1
    right = place(window.preview_panel, window)
    assert left[0].top() == right.top() and abs(left[-1].bottom() - right.bottom()) <= 1


def test_preset_tiles_follow_the_preset_dropdown(make):
    _app, create = make
    window = create()
    tiles = window.preset_chips
    assert [b.text() for b in tiles.buttons] == [window.preset.itemText(i) for i in range(window.preset.count())]
    high = window.preset.findData("high")
    tiles.buttons[high].click()
    assert window.preset.currentData() == "high" and tiles.buttons[high].isChecked()
    # A hand-made encoding change moves the dropdown with its signals blocked.
    window.bitrate.setValue(9000)
    custom = window.preset.findData("custom")
    assert window.preset.currentData() == "custom" and tiles.buttons[custom].isChecked()


def test_preset_tiles_stand_in_full_rows(make):
    _app, create = make
    window = create()
    tiles = [place(b, window) for b in window.preset_chips.buttons]
    rows = {}
    for rect in tiles:
        rows.setdefault(rect.top(), []).append(rect)
    assert len({(row[0].left(), row[-1].right()) for row in rows.values()}) == 1      # every row ends at the same edge


def test_numbers_come_out_where_they_belong(make):
    """2026-12-20: two limits chosen and 更多 opened in one go left a number floating over the heading."""
    app, create = make
    window = create()
    pick(window.quality, "custom")
    pick(window.rate_control, "limited")
    window.expert_button.setChecked(True)
    app.processEvents()
    assert window.quality_value._caption_host.isHidden()
    cells = [field._caption_host for field in (window.bitrate, window.max_bitrate, window.profile, window.pixel_format,
                                               window.level, window.gop)]
    boxes = [place(cell, window.encoding_card) for cell in cells]
    assert all(cell.isVisible() for cell in cells)
    assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[i + 1:])
    below = place(window.rate_control_choice, window.encoding_card).bottom()
    assert all(box.top() > below for box in boxes)
    assert window.rate_control_choice.buttons[window.rate_control.currentIndex()].isChecked()
    pick(window.audio, "aac")
    window.resolution.setCurrentIndex(window.resolution.count() - 1)  # 自定义
    app.processEvents()
    assert window.audio_bitrate.isVisible() and window.custom_resolution_width.isVisible()
    assert "kbps" in window.summary.text()


def test_unused_numbers_take_no_room(make):
    app, create = make
    window = create()
    row = window.audio_bitrate_host.parentWidget()
    assert row.isHidden()
    pick(window.audio, "aac")
    app.processEvents()
    assert row.isVisible()
    pick(window.audio, "copy")
    app.processEvents()
    assert row.isHidden()


def test_range_lives_under_the_picture(make):
    app, create = make
    window = create()
    clear = window.page.clear_range
    assert window.export_range_choice.buttons[0].isChecked() and not clear.isEnabled()
    window.preview_scrub.setValue(10_000)
    window._set_in()
    window.preview_scrub.setValue(40_000)
    window._set_out()
    app.processEvents()
    assert window.export_range.currentData() == "in_out"
    assert window.export_range_choice.buttons[1].isChecked() and clear.isEnabled()
    assert window.preview_scrub._range_start == 10_000 and window.preview_scrub._range_end == 40_000
    # How long it is stands in the bar; the line under the row is for problems only.
    status = window.project_range_bar.status
    assert "00:00:30" in status.text() and status.isHidden()
    assert "1920 × 1080" in window.summary.text() and "00:30" in window.summary.text()
    assert window.renderer_badge.text() == "无字幕处理"
    clear.click()
    app.processEvents()
    assert window.export_range.currentData() == "all" and not clear.isEnabled()


def test_audio_only_source_says_the_picture_is_black(make, tmp_path):
    _app, create = make
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "talk.mp3"), duration_ms=30_000),
                              media_pool=[MediaAsset("a1", str(tmp_path / "talk.mp3"),
                                                     video_metadata={"has_video": False})])
    window = create(project)
    assert window.source_pill.isVisible() and window.source_pill.text() == "源是音频 · 黑色画面"
    assert not create().source_pill.isVisible()


def test_file_name_well_shows_prefix_name_suffix_and_extension(make):
    app, create = make
    window = create()
    window.filename_prefix.setEditText("大饭包")
    pick(window.extension, "mkv")
    app.processEvents()
    assert window.filename_extension.text() == ".mkv"
    assert window.complete_name_preview.text() == "大饭包video.mkv"
    assert window.filename_prefix.property("empty") is False and window.filename_suffix.property("empty") is True
    assert window.status.text().endswith("大饭包video.mkv")


# ---- 音频 / 只要字幕 -------------------------------------------------------------------
def test_each_kind_shows_what_it_needs(make):
    app, create = make
    window = create()
    pick(window.output_kind, "audio")
    app.processEvents()
    assert window.audio_formats.isVisible() and window.audio_delivery.isVisible()
    assert not window.picture_card.isVisible() and not window.encoding_card.isVisible()
    assert window.preview_host.isVisible()          # the picture stays, to find the in and out points
    tiles = window.audio_formats.tiles
    assert [tile.text() for tile in tiles.buttons] == [window.extension.itemText(i) for i in range(window.extension.count())]
    flac = window.extension.findData("flac")
    tiles.buttons[flac].click()
    assert window.filename_extension.text() == ".flac"
    assert window.audio_delivery.bitrate._caption_host.isHidden() and not window.audio_delivery.depth._caption_host.isHidden()

    pick(window.output_kind, "subtitles")
    app.processEvents()
    assert window.subtitle_format_checks["srt"].isVisible() and not window.preview_host.isVisible()
    assert window.filename.isVisible() and not window.filename_extension.isVisible()

    pick(window.output_kind, "video")
    app.processEvents()
    assert window.picture_card.isVisible() and window.filename.isVisible() and window.filename_extension.isVisible()
    assert window.file_card.isAncestorOf(window.filename)


def test_each_kind_remembers_its_container(make):
    _app, create = make
    window = create()
    pick(window.extension, "mkv")
    pick(window.output_kind, "audio")
    pick(window.extension, "opus")
    pick(window.output_kind, "video")
    assert window.extension.currentData() == "mkv"
    pick(window.output_kind, "audio")
    assert window.extension.currentData() == "opus"


# ---- shared parts ----------------------------------------------------------------------
def test_segments_turn_into_a_list_when_the_words_get_longer(make):
    """The decision was taken but not carried out: the words ran out of the track and none looked chosen."""
    app, create = make
    from PySide6.QtWidgets import QComboBox
    from twobyteasr.exports.export_plates import ExportSegments
    combo = QComboBox()
    combo.addItems(["恒定", "目标", "限制"])
    track = ExportSegments(combo)
    track.resize(300, 42)
    track.show()
    app.processEvents()
    assert track.buttons[0].isVisible() and not combo.isVisible()
    for index, text in enumerate(("Constant quality", "Целевой битрейт потока", "Ограниченный битрейт потока")):
        track.buttons[index].setText(text)          # the language pass reaches the buttons first
        combo.setItemText(index, text)
    app.processEvents()
    assert combo.isVisible() and not any(button.isVisible() for button in track.buttons)
    track.resize(1200, 42)
    app.processEvents()
    assert not combo.isVisible() and all(button.isVisible() for button in track.buttons)
    track.close()


def test_a_long_choice_is_written_smaller_before_it_is_cut(make):
    app, create = make
    window = create()
    field = window.resolution
    assert field.inherits("QComboBox") and field.width() > 0
    before = field.font().pixelSize()
    field.setItemText(0, "Как в исходном видеофайле, без изменений")
    field.grab()                                    # painting leaves the widget's own font alone
    assert field.font().pixelSize() == before
    assert window.settings_scroll.horizontalScrollBar().maximum() == 0


@pytest.mark.parametrize("size", [(924, 392), (1000, 600), (1240, 690)])
def test_small_windows_keep_the_buttons(make, size):
    app, create = make
    window = create(size=size)
    for button in (window.queue_button, window.background_button, window.export_button, window.back_button):
        assert window.rect().contains(place(button, window))
        assert button.width() + 1 >= button.sizeHint().width() * 0.99 or button is window.export_button
    assert window.settings_scroll.horizontalScrollBar().maximum() == 0
    assert window.preview_scroll.horizontalScrollBar().maximum() == 0
    pick(window.output_kind, "subtitles")
    app.processEvents()
    assert window.page.subtitles.scroll.horizontalScrollBar().maximum() == 0
    assert window.rect().contains(place(window.subtitle_export_button, window))


def test_the_page_follows_a_theme(make):
    from twobyteasr.design.home_colours import home_colours
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    app, create = make
    window = create()
    kept = theme_key()
    try:
        seen = set()
        for key in ("bunny_night", "matcha", "bunny_day"):
            apply_theme(key, app)
            window.refresh_theme_palette()
            app.processEvents()
            frame = window.file_card.grab().toImage()
            ground = frame.pixelColor(frame.width() // 2, 4).name()
            assert ground.lower() == str(home_colours().calm.ground).lower()
            seen.add(ground)
        assert len(seen) == 3
    finally:
        apply_theme(kept, app)


def test_the_back_button_does_not_take_the_focus_by_a_click(make):
    _app, create = make
    window = create()
    assert window.back_button.focusPolicy() == Qt.FocusPolicy.TabFocus
