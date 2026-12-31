"""Run with QT_QPA_PLATFORM=windows for a headed delivery check."""
import time
import pytest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tests.test_recognition_result_identity import (
    create, create_studio_outputs, cues, load_project, media, media_identity_for_task,
    owned_library, RuntimeContext, save_project, _library,
)


@pytest.mark.parametrize("saved,cut", [(False, False), (True, False), (False, True), (True, True)])
def test_live_full_result(tmp_path, monkeypatch, owned_library, saved, cut):
    import twobyteasr.projects.studio_project as storage
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.projects.persistence_queue import queue_for
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(storage, "studio_settings_path", lambda *a, **k: tmp_path / "studio_settings.json")
    source = media(tmp_path)
    path = Path(create(source, "home-job")["project"])
    original = load_project(path)
    if not saved or cut:
        original.cues = []
    if cut:
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        original.video_tracks[0].locked = sequence_of(original).video_track_locked = False
    save_project(original, path)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *a, **k: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *a, **k: None)
    page.open_project(path)
    page.resize(1400, 850)
    page.show()
    QTest.qWait(200)
    try:
        current = page.project
        before = [c.text for c in current.cues]
        snap = capture_recognition_snapshot(current, str(path))
        snap["merge_in_studio"] = True
        if cut:
            from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
            page.undo_stack.push(ripple_ranges_command(current, [(0, 80)], page=page))
        mode = page.canvas_background.mode
        mode.setCurrentIndex(mode.findData("blur"))
        mode.activated.emit(mode.currentIndex())
        assert current.studio_state["canvas_background"]["mode"] == "blur"
        assert not page.undo_stack.isClean()
        current.generation_metadata["visual_note"] = "retained"
        if saved:
            page.save()
            deadline = time.monotonic() + 6
            while queue_for(page).busy and time.monotonic() < deadline:
                QTest.qWait(15)
            assert page.undo_stack.isClean()
        target = path.parent / "recognition-results" / "studio-job" / "识别结果.2byteproj"
        identity = media_identity_for_task(source, RuntimeContext())
        identity["fingerprint"] = snap["fingerprint"]
        result = create_studio_outputs(source, cues("工作台识别"), txt_path="", target_project_path=str(target),
            generation_metadata={"job_id": "studio-job", "media_identity": identity, "visual_note": "stale"}, recognition_snapshot=snap)
        assert len(_library(tmp_path)) == 1
        window = SimpleNamespace(studio_page=page, _studio_recognition_context={"snapshot": snap})
        window._adopt_studio_recognition_result = lambda *a: MainWindow._adopt_studio_recognition_result(window, *a)
        MainWindow._finish_studio_recognition(window, str(target), result["result_ref_json"])
        QTest.qWait(150)
        assert page.project is current and page.cue_model.rowCount() == 1, page._recognition_status_sticky
        assert [c.text for c in current.cues] == ["工作台识别"]
        assert page.cue_table.isVisible() and not page.cue_zero_state.isVisible()
        from twobyteasr.projects.unified_document import attached
        held = attached(current) is not None    # then an unsaved project is not written, and the delivery is kept
        if cut:
            assert (current.cues[0].start_ms, current.cues[0].end_ms) == (20, 520)
            if saved or not held:
                assert load_project(path).cues[0].start_ms == (20 if saved else 100)
        assert page.undo_stack.isClean() == saved
        assert current.generation_metadata["visual_note"] == "retained"
        assert target.exists() == held and len(_library(tmp_path)) == 1
        assert ("canvas_background" in load_project(path).studio_state) == saved
        if app.platformName() == "windows":
            assert page.windowHandle().isExposed()
            assert page.screen().grabWindow(int(page.winId())).save(str(tmp_path / "merge.png"))
            print("Windows", tmp_path / "merge.png", page._recognition_status_sticky)
        page.undo_stack.undo()
        QTest.qWait(400)    # the panels follow a moment later
        assert [c.text for c in current.cues] == before and current.studio_state["canvas_background"]["mode"] == "blur"
        assert page.cue_zero_state.isVisible() == (not saved or cut)
        page.undo_stack.redo()
        QTest.qWait(400)
        assert page.cue_table.isVisible()
        page.save()
        deadline = time.monotonic() + 6
        while queue_for(page).busy and time.monotonic() < deadline:
            QTest.qWait(15)
        assert not queue_for(page).busy and page.undo_stack.isClean()
        reopened = load_project(path)
        assert reopened.studio_state["canvas_background"]["mode"] == "blur"
        assert [c.text for c in reopened.cues] == ["工作台识别"]
        assert reopened.speakers == current.speakers
        if cut:
            assert (reopened.cues[0].start_ms, reopened.cues[0].end_ms) == (20, 520)
    finally:
        page.close_page()
        page.hide()


def test_split_move_and_trim_do_not_match_a_repeated_source_by_name():
    from twobyteasr.studio.studio_full_recognition import _fit_sequence
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, EditSequenceRuntime, VideoSegment
    from twobyteasr.timeline.studio_caption_timeline import CLOCK

    old = VideoSegment("a", "movie.mp4", 0, 1000, 0, 1000)
    repeat = VideoSegment("b", "movie.mp4", 0, 1000, 1000, 2000)
    sequence = EditSequence(segments=[old, repeat])
    raw = SimpleNamespace(
        cues=[SimpleNamespace(id="cue", start_ms=100, end_ms=600)],
        render_settings={"_cue_domain": "timeline"},
        studio_state={"caption_timeline": {"instances": {"cue": {CLOCK: 0, "words": []}}}},
        generation_metadata={"timeline_recognition": {"sequence": sequence.to_dict()}})
    target = SimpleNamespace(render_settings=raw.render_settings, studio_state={},
                             _edit_sequence_runtime=EditSequenceRuntime(sequence))
    sequence.segments = [VideoSegment("a", "movie.mp4", 0, 300, 200, 500),
                         VideoSegment("right", "movie.mp4", 300, 700, 500, 900), repeat]
    sequence.segment_lineage = {"right": ["a"]}
    fitted, changed = _fit_sequence(raw, target)
    assert changed and [(c.start_ms, c.end_ms) for c in fitted.cues] == [(300, 800)]
    assert fitted.studio_state["caption_timeline"]["instances"]["cue"][CLOCK] == 200
    sequence.segments = sequence.segments[1:]
    fitted, changed = _fit_sequence(raw, target)
    assert [(c.start_ms, c.end_ms) for c in fitted.cues] == [(500, 800)]
    assert fitted.studio_state["caption_timeline"]["instances"]["cue"]["needs_review"]
    sequence.segments = [repeat]
    with pytest.raises(ValueError):
        _fit_sequence(raw, target)
    assert raw.cues[0].start_ms == 100
