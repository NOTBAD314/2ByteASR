"""导出 › 只要字幕: the files are named and shown before they are written (2026-12-20)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.exports.subtitle_file_preview import CAPTIONS, PreviewFile, file_text, first_captions
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject


def make_project(folder, count=30, translated=True):
    cues = [StudioCue(f"c{i}", i * 2000, i * 2000 + 1500, f"第{i}句，原文。", speaker_id="host" if i % 2 else "guest")
            for i in range(count)]
    media = folder / "video.mp4"
    media.write_bytes(b"x")
    return SubtitleProject(media=StudioMedia(path=str(media), duration_ms=count * 2000, width=1920, height=1080),
                           speakers=[StudioSpeaker("host", "主播"), StudioSpeaker("guest", "嘉宾")], cues=cues,
                           generation_metadata={"translations": {cue.id: f"line {i}" for i, cue in enumerate(cues)}}
                           if translated else {})


@pytest.fixture
def make(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    app = QApplication.instance() or QApplication([])
    ini = lambda *a: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(studio_export_ui, "QSettings", ini)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    made = []

    def create(project=None, kind="subtitles"):
        window = studio_export_ui.StudioExportWorkspace(project or make_project(tmp_path), str(tmp_path / "preview.ass"))
        window.resize(1640, 862)
        window.show()
        window.output_kind.setCurrentIndex(window.output_kind.findData(kind))
        app.processEvents()
        made.append(window)
        return window
    yield app, create
    for window in made:
        window.close()
        window.deleteLater()
    app.processEvents()


def wait(app, ready, seconds=10):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "timed out"
        app.processEvents()
        time.sleep(0.01)


# ---- the text itself -----------------------------------------------------------------------
@pytest.mark.parametrize("name", ["srt", "vtt", "txt", "json", "bcc", "fcpxml"])
def test_the_preview_is_the_beginning_of_the_real_file(tmp_path, name):
    QApplication.instance() or QApplication([])
    project = make_project(tmp_path, count=CAPTIONS)       # short enough to be previewed whole
    options = SubtitleExportOptions(formats=frozenset({name}))
    out = tmp_path / "out"
    written = next(item for item in export_subtitle_artifacts(project, out, "real", options) if item.format == name)
    from pathlib import Path
    real = Path(written.path).read_text("utf-8")
    shown = file_text(project, PreviewFile(name), options)
    if name in ("json", "fcpxml"):                          # they carry the file's own name
        real, shown = real.replace("real", "preview"), shown
    assert shown.split() == "\n".join(real.splitlines()[:400]).split()


def test_only_the_first_captions_are_written(tmp_path):
    project = make_project(tmp_path, count=200)
    assert len(first_captions(project)) == CAPTIONS
    assert [cue.id for cue in first_captions(project, "host", limit=2)] == ["c1", "c3"]
    text = file_text(project, PreviewFile("srt"), SubtitleExportOptions(formats=frozenset({"srt"})))
    assert text.count("-->") == CAPTIONS and text.startswith("1\n")


def test_a_language_and_a_speaker_have_a_file_of_their_own(tmp_path):
    project = make_project(tmp_path)
    options = SubtitleExportOptions(formats=frozenset({"srt"}), language_layers=("original", "translation"))
    original = file_text(project, PreviewFile("srt", layer="original"), options)
    translation = file_text(project, PreviewFile("srt", layer="translation"), options)
    assert "第0句" in original and "line 0" not in original
    assert "line 0" in translation and "第0句" not in translation
    host = file_text(project, PreviewFile("srt", speaker_id="host"), SubtitleExportOptions(formats=frozenset({"srt"})))
    assert "第1句" in host and "第0句" not in host


def test_previewing_leaves_the_document_and_the_disk_alone(tmp_path):
    project = make_project(tmp_path)
    before, files = project.to_dict(), sorted(tmp_path.rglob("*"))
    for name in ("srt", "ass", "jianying", "txt"):
        file_text(project, PreviewFile(name), SubtitleExportOptions(formats=frozenset({name})))
    assert project.to_dict() == before and sorted(tmp_path.rglob("*")) == files


# ---- the page --------------------------------------------------------------------------------
def test_the_page_names_and_shows_every_file(make):
    app, create = make
    window = create()
    page = window.page.subtitles
    wait(app, lambda: "-->" in page.text.toPlainText())
    assert "第0句" in page.text.toPlainText()
    window.subtitle_format_checks["vtt"].setChecked(True)
    window.subtitle_speaker_modes["both"].setChecked(True)
    app.processEvents()
    shown = {page.choice.itemData(i) for i in range(page.choice.count())}
    assert shown == {(item.format, item.speaker_id, item.layer) for item in page._planned}
    assert str(len({item.name for item in page._planned})) in page.names.text()
    page.choice.setCurrentIndex(next(i for i in range(page.choice.count()) if page.choice.itemData(i)[0] == "vtt"))
    wait(app, lambda: page.text.toPlainText().startswith("WEBVTT"))
    # Every file of the list can be looked at, one after the other, from the same copy of the document.
    for row in range(page.choice.count()):
        name, speaker, layer = page.choice.itemData(row)
        page.choice.setCurrentIndex(row)
        wanted = "第1句" if layer != "translation" and speaker != "guest" else "第0句" if layer != "translation" else "line "
        page.text.setPlainText("")
        page._ask()
        wait(app, lambda: wanted in page.text.toPlainText())
        assert page.quiet.format_name == name


def test_one_file_has_nothing_to_switch(make, tmp_path):
    app, create = make
    window = create(make_project(tmp_path, translated=False))
    page = window.page.subtitles
    assert page.choice.count() == 1 and page.files.isHidden() and page.right.note.text() == "SRT"
    window.subtitle_format_checks["txt"].setChecked(True)
    app.processEvents()
    assert page.files.isVisible() and page.right.note.text() == ""


def test_no_format_says_so_and_writes_nothing(make):
    app, create = make
    window = create()
    for tile in window.subtitle_format_checks.values():
        tile.setChecked(False)
    app.processEvents()
    page = window.page.subtitles
    assert page.names.text() == "至少选择一种字幕格式" and page._planned == ()
    window.subtitle_export_button.click()
    app.processEvents()
    assert window.subtitle_export_status.text() == "至少选择一种字幕格式"
    wait(app, lambda: page.text.toPlainText() == "")


def test_the_folder_shown_is_where_the_files_go(make, tmp_path):
    app, create = make
    window = create()
    page = window.page.subtitles
    assert page.folder.text() == str(tmp_path)                      # beside the video
    window.subtitle_custom_directory.setText(str(tmp_path / "elsewhere"))
    window.subtitle_destination_modes["custom"].setChecked(True)
    app.processEvents()
    assert page.folder.text() == str(tmp_path / "elsewhere")
    window.subtitle_export_button.click()
    wait(app, lambda: window._subtitle_task is None and bool(window._last_subtitle_artifacts))
    written = {os.path.basename(str(item.path)) for item in window._last_subtitle_artifacts}
    assert written == {item.name for item in page._planned}
    on_disk = {path.name for path in (tmp_path / "elsewhere").iterdir() if not path.name.endswith(".2byte.json")}
    assert on_disk == written
    assert window.subtitle_open_folder.isVisible()


def test_a_page_that_was_left_gets_no_answer(make):
    app, create = make
    window = create()
    page = window.page.subtitles
    page._ask()
    window.output_kind.setCurrentIndex(window.output_kind.findData("video"))
    kept = page.text.toPlainText()
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert page.text.toPlainText() == kept and page.engine._copy == (None, None)


def test_an_edit_is_shown_the_next_time(make):
    app, create = make
    window = create()
    page = window.page.subtitles
    wait(app, lambda: "第0句" in page.text.toPlainText())
    window.output_kind.setCurrentIndex(window.output_kind.findData("video"))
    window.project.cues[0].text = "改过的第一句"
    window.output_kind.setCurrentIndex(window.output_kind.findData("subtitles"))
    wait(app, lambda: "改过的第一句" in page.text.toPlainText())
