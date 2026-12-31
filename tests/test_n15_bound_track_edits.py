"""Check the bound document using the actual timeline gestures and cached pixels."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests import test_assigning_into_a_locked_track as assign
from tests import test_the_solo_button_shows_what_is_heard as sound
from tests import test_typed_text_stays_protected_in_new_captions as split
from tests.test_workbench_edits_keep_locked_captions import _rows, _trim, studio
from twobyteasr.studio.unified_caption_lock import toggle
from twobyteasr.projects.unified_document import attached


@pytest.mark.parametrize("edit", assign.EDITS)
def test_unlock_via_header_then_assign(studio, edit):
    page = studio(**assign.INTO_LOCKED)
    assert attached(page.project)
    toggle(page.timeline, ("S01",), locked=True)
    assert "S01" not in page.timeline.locked_speakers
    original = _rows(page)
    edit(page)
    assert _rows(page)["b"][2] == "S01"
    page.undo_stack.undo()
    assert _rows(page) == original
    page.undo_stack.undo()
    assert "S01" in page.timeline.locked_speakers
    page.undo_stack.redo()
    page.undo_stack.redo()
    assert _rows(page)["b"][2] == "S01"


@pytest.mark.parametrize("locks", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}, {"locked_cue_ids": ["c"]}])
def test_trim_selected_subtitle_track(studio, locks):
    page = studio(**locks)
    before = _rows(page)
    page.timeline.selected_track_header = ("subtitle", "S02")
    page.save_state.setText("")
    _trim(page)
    if "c" not in locks.get("locked_cue_ids", []):
        assert _rows(page) == before and not page.undo_stack.canUndo()
        assert "锁定" in page.save_state.text()
        assert page.speaker.currentData() == "S02" and page.start_ms.value() == 3000
    else:
        assert _rows(page) == {**before, "b": (3500, *before["b"][1:])}
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert _rows(page) == before


@pytest.mark.parametrize("divide", split.DIVIDED)
def test_short_managed_split_keeps_manual_text(tmp_path, divide):
    app = QApplication.instance() or QApplication([])
    project, stack = split.start(tmp_path, split.OPENED)
    split.type_into(stack, project, "c10")
    assert split.row_by_row(project)
    before, text = split.content(project), split.cue(project, "c10").text
    assert split.protected(project) == {"c10"}
    command = divide(project)
    assert isinstance(command, split.CaptionSplitCommand) == (divide is split.split)
    stack.push(command)
    made = {key for key in split.ids(project) if key == "c10" or key.startswith("c10-")}
    assert len(made) >= (1 if "ripple" in divide.__name__ else 2)
    assert split.protected(project) == made
    assert split.remembered(project) == {key: split.cue(project, key).text for key in made}
    if divide.__name__.startswith(("split", "divided")):
        assert "".join(row.text for row in split.cues(project) if row.id in made) == text
    split.both_ways(stack, project, before, tmp_path)


@pytest.mark.parametrize("kept_as", ["V2", "lane"])
def test_solo_cached_pixels_and_sources(tmp_path, monkeypatch, kept_as):
    project = sound.with_music(sound.film(1))
    lane = sound.first_lane(project).id
    all_sources = {a.asset_id for a in project.media_pool}
    sound.listed(project, "V2" if kept_as == "V2" else lane)
    with sound.opened(sound.save_project(project, tmp_path / "listed.2byteproj"), monkeypatch) as page:
        timeline = page.timeline
        page._video_clip_selected("V2", "cx")

        def check(active, stage):
            QApplication.processEvents()
            timeline.update()
            image = timeline.grab().toImage()
            assert image.save(str(tmp_path / (stage + ".png")))
            dpr = image.devicePixelRatio()
            lit = set()
            for key, row in timeline._audio_track_rects().items():
                box = sound.button_rect("audio", "solo", row).toRect()
                counts = sum(image.pixelColor(round(x*dpr), round(y*dpr)).name() == "#3867c8"
                             for x in range(box.left(), box.right()+1)
                             for y in range(box.top(), box.bottom()+1))
                if counts > 12:
                    lit.add(key)
            assert lit == ({lane} if active else set())
            page._refresh_video_transform_panel()
            assert page.video_audio_solo.isChecked() == active
            for asset in page.project.media_pool:
                asset.offline = False  # Synthetic missing sources, same as the public test.
            assert sound.files(page.project) == ({"x"} if active else all_sources)

        def press():
            spot = sound.button_rect("audio", "solo", timeline._audio_track_rects()[lane]).center().toPoint()
            QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=spot)

        check(True, "legacy")
        press()
        check(False, "off")
        page.undo_stack.undo()
        check(True, "undo")
        page.undo_stack.redo()
        check(False, "redo")
        page.video_audio_solo.click()
        check(True, "panel")
        press()
        check(False, "lane")
