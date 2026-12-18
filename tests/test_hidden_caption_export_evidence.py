"""One committed eye controls actual preview and rendered MP4, not caption data."""
from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from tests.test_export_start_plain_payload import make_workspace
from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.exports.export_issues import export_issues
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.projects.recognition_evidence_store import EvidenceDirectory
from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker
from twobyteasr.rendering.advanced_renderer import project_requires_advanced
from twobyteasr.rendering.ass_compiler import compile_ass_revision
from twobyteasr.studio.studio_track_header import button_rect


def test_timeline_eye_with_lazy_asr_evidence_is_atomic_and_undoable(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 5000, 'VISIBLE', speaker_id='S00')])
    try:
        project = page.project
        evidence = EvidenceDirectory(dict(project.generation_metadata), {}, tmp_path)
        project.generation_metadata = evidence
        page.timeline.set_playhead(700)
        assert page._renderer_cue_at_playhead().id == 'a'

        def compiled_timeline_ass():
            # Independent captions use the overlay in source mode. The native
            # cut-preview DTO includes the timeline cue clock.
            with monkeypatch.context() as scoped:
                scoped.setattr(page, '_playback_mode', 'cut_preview')
                return compile_ass_revision(page._ass_preview_revision())

        assert 'VISIBLE' in compiled_timeline_ass()
        real_ass = page._ass_generation
        row = page.timeline._track_layout()[0]['S00']
        point = button_rect('subtitle', 'visibility', row).center().toPoint()
        QTest.mouseClick(page.timeline, Qt.MouseButton.LeftButton, pos=point)
        assert project.studio_state['subtitle_track_visibility'] == {'S00': False}
        assert 'S00' in page.timeline.hidden_speakers
        assert project.generation_metadata is evidence
        assert page._renderer_cue_at_playhead() is None
        assert page.video._native_subtitle_visible is False
        assert not page.advanced_cue_overlay.isVisible()
        assert page._ass_generation > real_ass
        assert 'Dialogue:' not in compiled_timeline_ass()
        assert export_project_snapshot(project).cues == []
        page.undo_stack.undo()
        assert 'S00' not in page.timeline.hidden_speakers
        assert page._renderer_cue_at_playhead().id == 'a'
        assert 'VISIBLE' in compiled_timeline_ass()
        page.undo_stack.redo()
        assert page._renderer_cue_at_playhead() is None
        assert [cue.text for cue in project.cues] == ['VISIBLE']
    finally:
        page.close_page(); page.deleteLater(); app.processEvents()


def test_frozen_native_subtitle_style_keeps_authored_latin_face():
    from twobyteasr.projects.studio_project import SubtitleStyle
    from twobyteasr.projects.studio_revisions import RenderStyleDTO
    style = SubtitleStyle('default', 'Default', latin_font_family='Arial')
    assert RenderStyleDTO.capture(style).to_dict()['latin_font_family'] == 'Arial'


def test_group_eye_not_lock_or_collapse_decides_render_and_preflight(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 3000, 'Main', speaker_id='S00'),
        StudioCue('b', 100, 2200, '', original_text='Second manuscript', speaker_id='S01')])
    try:
        from twobyteasr.recognition.speaker_roles import GROUP_KEY, decide
        project = page.project
        project.speakers = [StudioSpeaker('S00'), StudioSpeaker('S01')]
        project.studio_state['speaker_roles'] = decide(project, manual={'S00': 'main', 'S01': 'secondary'}, expanded=False)
        project.studio_state['locked_speakers'] = ['S01']
        project.cues[1].text, project.cues[1].original_text = '', 'Second manuscript'
        project.cues[1].style_id = 'advanced'
        project.style_recipes['advanced'] = dict(name='Advanced', engine='remotion', motion=dict(mode='none'))
        page.timeline.set_project(project)
        assert project_requires_advanced(project)
        assert any(issue.cue_id == 'b' and issue.code == 'empty_source' for issue in export_issues(project))
        page._subtitle_visibility_changed(GROUP_KEY, False)
        assert not project_requires_advanced(project)
        assert not any(issue.cue_id == 'b' for issue in export_issues(project))
        assert [cue.id for cue in export_project_snapshot(project).cues] == ['a']
        page.undo_stack.undo()
        assert project_requires_advanced(project)
    finally:
        page.close_page(); page.deleteLater(); app.processEvents()


def test_hidden_advanced_caption_mp4_has_no_ink_or_caption_route_but_retains_picture_layer(
        tmp_path, monkeypatch, make_workspace):
    import av
    from tests.test_direct_layered_export import FFMPEG, _project
    from twobyteasr.exports import export_run_log
    from twobyteasr.exports.studio_render import RenderSettings, run_render_job
    from twobyteasr.projects.studio_project import SubtitleStyle
    if not FFMPEG.is_file():
        pytest.skip('bundled FFmpeg required')
    project = _project(tmp_path, [dict(scale_x=.42, scale_y=.42, position_x=.75, position_y=.65)])
    ui = make_workspace(project)
    settings = RenderSettings(container='mp4', encoder='libx264', preset='ultrafast',
                              audio_codec='none', fps=10, quality=15, width=320, height=180)
    project.styles.append(SubtitleStyle('advanced', 'Advanced'))
    project.style_recipes['advanced'] = dict(name='Advanced', engine='remotion', motion=dict(mode='none'))
    paths = []
    receipts = []
    note = export_run_log.note_export
    def record(key, value):
        receipts.append((key, value))
        return note(key, value)
    monkeypatch.setattr(export_run_log, 'note_export', record)
    for mode in ('no-captions', 'hidden-advanced', 'visible-native'):
        if mode != 'no-captions':
            project.cues[:] = [StudioCue('a', 0, 2000, 'TEST SUBTITLE', speaker_id='S00',
                                         style_id='advanced' if mode == 'hidden-advanced' else 'default')]
            project.studio_state['subtitle_track_visibility'] = {'S00': mode == 'visible-native'}
        job = ui._job(tmp_path / f'{mode}.mp4', settings=replace(settings))
        assert bool(job.ass_path) == (mode == 'visible-native')
        assert not project_requires_advanced(ui._export_project)
        receipts.clear()
        paths.append(run_render_job(FFMPEG, job))
        assert any(key == 'export_route' and value.get('route') == 'direct_filtergraph' for key, value in receipts)
        if mode != 'visible-native':
            assert not any(key == 'caption_route' for key, _ in receipts)
    frames = []
    for path in paths:
        with av.open(str(path)) as container:
            decoded = list(container.decode(video=0))
            assert len(decoded) == 20
            frames.append([frame.to_ndarray(format='rgb24') for frame in decoded])
    clean, hidden, visible = frames
    assert all((a == b).all() for a, b in zip(clean, hidden))
    assert any((a != b).any() for a, b in zip(visible, hidden))
    # The independently composited blue picture was not discarded with the captions.
    assert int(hidden[5][117, 240, 2]) > 150 and int(hidden[5][117, 240, 0]) < 60
