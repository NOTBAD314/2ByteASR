from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.playback.cue_audio_preview import caption_timeline_range
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.subtitle_import import read_subtitles
from twobyteasr.subtitle_rules.display_continuity import project_gap_plan
from twobyteasr.timeline.studio_commands import BridgeShortGapsCommand


def test_combined_hold_does_not_extend_per_speaker_exports_or_speech_reference(tmp_path):
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(path="sample.wav", duration_ms=8000),
        speakers=[StudioSpeaker("A", name="A"), StudioSpeaker("B", name="B")],
        cues=[StudioCue("first", 0, 1000, "第一句", "A"), StudioCue("second", 1400, 2200, "下一句", "B")])
    project.render_settings["_cue_domain"] = "timeline"
    plan = project_gap_plan(project)
    assert project_gap_plan(project, per_speaker=True) == []
    stack = QUndoStack()
    stack.push(BridgeShortGapsCommand(project, {"first":plan[0]["after"]}, audit=plan))
    assert project.cues[0].end_ms == 1400
    assert caption_timeline_range(project, "first", speech_reference=True)[1] == (0, 1000)
    outputs = export_subtitle_artifacts(project, tmp_path, "sample",
                                         SubtitleExportOptions(frozenset({"srt", "json"}), "both"))
    for output in outputs:
        if output.speaker_id == "B":
            continue
        first = read_subtitles(output.path).rows[0]
        assert first.text == "第一句"
        assert first.end_ms == (1000 if output.speaker_id else 1400)
    stack.undo()
    assert project.cues[0].end_ms == 1000 and not project.cues[0].transform
    stack.redo()
    for _ in range(100):
        assert project_gap_plan(project) == []
    assert project.cues[0].end_ms == 1400


def test_only_automatic_lyric_protection_can_be_overridden():
    from twobyteasr.recognition.background_lyrics import SPEAKER_ID

    project = SubtitleProject(media=StudioMedia(path="sample.wav", duration_ms=8000),
        speakers=[StudioSpeaker(SPEAKER_ID, name="歌词"), StudioSpeaker("B", name="B")],
        cues=[StudioCue("first", 0, 1000, "歌词", SPEAKER_ID, original_text="歌词"),
              StudioCue("second", 1300, 2200, "下一句", "B")])
    project.render_settings["_cue_domain"] = "timeline"
    project.generation_metadata["background_lyrics"] = {"lines": [{"text": "歌词"}]}
    pair = ("first", "second")
    row, = project_gap_plan(project)
    assert row["reason"] == "automatic_lyric_boundary" and row["overridable"]
    assert row["after"] == 1000
    row, = project_gap_plan(project, overrides=[pair])
    assert row["override"] and row["after"] == 1300
    for field in ("display_break", "manual_timing", "preserve_animation_timing"):
        project.cues[0].transform = {field: True}
        row, = project_gap_plan(project, overrides=[pair])
        assert row["after"] == 1000 and not row.get("overridable")


def test_only_timeline_ordinary_cut_can_be_overridden():
    project = SubtitleProject(media=StudioMedia(path="sample.wav", duration_ms=8000),
        speakers=[StudioSpeaker("B", name="B")],
        cues=[StudioCue("first", 0, 1000, "第一句", "B", transform={"source_clip_id": "clip-a"}),
              StudioCue("second", 1300, 2200, "下一句", "B", transform={"source_clip_id": "clip-b"})])
    pair = ("first", "second")
    row, = project_gap_plan(project, overrides=[pair])
    assert row["reason"] == "protected_clip_boundary" and not row["bridged"]
    project.render_settings["_cue_domain"] = "timeline"
    row, = project_gap_plan(project, overrides=[pair])
    assert row["reason"] == "ordinary_clip_boundary" and row["after"] == 1300
    project.studio_state["caption_timeline"] = {"instances": {"second": {"protected_start": True}}}
    row, = project_gap_plan(project, overrides=[pair])
    assert row["reason"] == "protected_start" and not row["bridged"]


def test_startup_native_recovery_preserves_focus_and_only_runs_once(monkeypatch):
    import os
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app import startup_window
    if os.name != "nt":
        return
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    calls = []
    state = dict(hwnd=101, visible=True, minimized=False, native_minimized=False,
                 native_cloaked=0, native_owner=None, native_visible=False)
    monkeypatch.setattr(startup_window, "window_state", lambda _window: state)
    monkeypatch.setattr(startup_window, "trace", lambda request, **payload: None)
    monkeypatch.setattr(startup_window.ctypes.windll.user32, "SetWindowPos",
                        lambda _hwnd, *args: calls.append(args[-1]) or 1)
    controller = startup_window.StartupWindow(window, lambda: None)
    controller.phase = startup_window.StartupPhase.PRESENTING
    controller.recovery_available = True
    controller._validate_native_visibility()
    controller._validate_native_visibility()
    assert calls == [0x57]
