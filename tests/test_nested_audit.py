"""Nested editing must never publish an unrelated document."""
from types import SimpleNamespace as NS
from copy import deepcopy
import pytest
from PySide6.QtWidgets import QApplication, QWidget, QLabel
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from twobyteasr.projects import studio_project as sp
from twobyteasr.studio import nested_sequence_ui as ui
from twobyteasr.timeline import nested_sequences as nests


@pytest.fixture
def nested(tmp_path, monkeypatch):
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MpvCanvas, 'load', lambda *a, **k: None)
    monkeypatch.setattr(SubtitleStudioPage, '_generate_waveform', lambda *a, **k: None)
    main = QWidget()
    p = main.project = sp.SubtitleProject(sp.StudioMedia(str(tmp_path/'mock.mp4'), duration_ms=10000))
    p.validate()
    p.video_tracks.append(sp.VideoTrack('V2', 'V2', [sp.VideoClip('v2', p.media_pool[0].asset_id,
                               0, 5000, 0, 5000, audio_enabled=False)], z_index=1))
    p.validate()
    main.undo_stack = QUndoStack()
    main.save_state = QLabel()
    main.timeline = NS(playhead_ms=0)
    main._refresh_video_transform_panel = lambda: None
    main._sync_video_compositor = lambda *a: None
    render = dict(path=str(tmp_path/'n.mkv'), digest='test', width=320, height=180, fps=30.)
    command, info = nests.nest_command(p, ['v2'], render=lambda *_: render)
    main.undo_stack.push(command)
    main.show()
    win = ui.open_nested_sequence(main, info['track_id'], info['clip_id'])
    for _ in range(200):
        if win.ready:
            break
        QTest.qWait(20)
    try:
        assert win.ready
        yield main, win
    finally:
        win.finished = True
        win.page.close_page()
        win.close()
        main.close()
        app.processEvents()


def test_nested_rejects_foreign_project_and_obsolete_session(nested):
    main, win = nested
    child = win.page
    before = deepcopy(nests.record_of(main.project, win.sequence_id))
    assert not child.studio_open_button.isEnabled()
    child.open_project('unrelated.2byteproj', skip_dirty_guard=True)
    assert child.project_path == win.path
    child.session.generation += 1
    child.project.video_tracks[-1].clips[0].transform.rotation = 37
    assert not win.write_back()
    assert nests.record_of(main.project, win.sequence_id) == before
    foreign = sp.SubtitleProject(sp.StudioMedia('other', duration_ms=19000))
    foreign.validate()
    with pytest.raises(ValueError):
        nests.write_back_command(main.project, win.sequence_id, foreign, render=lambda *_: {})


def test_nested_caption_entry_points_stay_on_main(nested, tmp_path):
    main, win = nested
    page = win.page
    assert not page.add_subtitle_button.isEnabled()
    assert not page.cue_import_subtitles_button.isEnabled()
    assert '主序列' in page.add_subtitle_button.toolTip()
    page._add_subtitle_at_playhead()
    path = tmp_path/'try.srt'
    path.write_text('1\n00:00:00,000 --> 00:00:01,000\nwrong window\n', encoding='utf8')
    page._import_subtitle_files([path])
    assert '主序列' in page.save_state.text()
    assert not page.project.cues and not page.undo_stack.count()
    assert not win.changed()
