"""A keyboard razor must publish every audio stream, including muted followers."""
from copy import deepcopy

import pytest

from tests.test_multi_audio_tracks import _project_with, _three_stream_rows
from tests.writer_desk import Desk, needs_writer
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.studio.history_drawer_ui import _whole
from twobyteasr.timeline.razor_splice import RazorSplice
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command


def record(streams=2, default=0):
    project = _project_with(_three_stream_rows(default)[:streams])
    project.render_settings['_cue_domain'] = 'timeline'
    project.cues = [StudioCue('a', 500, 2100, '保留人工文字。'),
                    StudioCue('b', 5100, 7600, '这句跨过切点。')]
    project.audio_tracks[1].clips[0].gain_db = -6.5
    project.validate()
    return project.to_dict()


def agree(desk):
    shown = desk.fields()
    accepted = desk.session.client.request('studio_snapshot')
    for key in ('video_tracks', 'audio_tracks', 'av_track_groups', 'edit_sequence'):
        assert _whole(shown[key], key) == _whole(accepted[key], key), key
    expected = [(v.id, v.timeline_in_ms, v.timeline_out_ms) for v in desk.project.video_tracks[0].clips]
    for track in desk.project.audio_tracks:
        assert [(c.linked_video_clip_id, c.timeline_in_ms, c.timeline_out_ms) for c in track.clips] == expected
    recovery = capture_background(desk.page, desk.project, 7, storage=True)
    assert recovery.for_recovery() is not None


@pytest.mark.parametrize('streams,default', [(2, 0), (3, 0), (3, 1)])
def test_razor_with_linked_streams(tmp_path, streams, default):
    needs_writer()
    d = Desk(record(streams, default), tmp_path / 'input.2byteproj', rust=True)
    try:
        agree(d)
        previous = deepcopy(d.project.audio_tracks)
        d.key('split', 6200)
        agree(d)
        assert [c.gain_db for c in d.project.audio_tracks[1].clips] == [-6.5, -6.5]
        for old, new in zip(previous, d.project.audio_tracks):
            assert old.muted == new.muted and old.enabled == new.enabled
            assert [c.stream_index for c in new.clips] == [old.clips[0].stream_index] * 2
        d.stack.undo()
        agree(d)
        assert previous == d.project.audio_tracks
        d.stack.redo()
        agree(d)
        d.key('split', 8000)
        agree(d)
        d.save()
        d.reopen()
        agree(d)
        assert len(d.project.audio_tracks) == streams
        assert len(d.project.audio_tracks[1].clips) == 3
        assert d.project.cues[1].text == '这句跨过切点。'
    finally:
        d.close()


@pytest.mark.parametrize('action', ['ripple_start', 'ripple_end'])
def test_ripple_immediately_after_razor(tmp_path, action):
    needs_writer()
    d = Desk(record(), tmp_path / 'cut.2byteproj', rust=True)
    try:
        d.key('split', 6200)
        d.key(action, 8800)
        assert d.stack.index() == 2
        agree(d)
        d.stack.undo()
        agree(d)
        d.stack.redo()
        agree(d)
        d.save()
        d.reopen()
        agree(d)
    finally:
        d.close()


def test_locked_stream_is_not_changed():
    from twobyteasr.projects.studio_project import SubtitleProject
    p = SubtitleProject.from_dict(record())
    p.audio_tracks[1].locked = True
    before = deepcopy(p.audio_tracks)
    with pytest.raises(ValueError):
        playhead_edit_command(p, 'split', 6200)
    assert p.audio_tracks == before


def test_single_stream_keeps_razor_path():
    project = _project_with(_three_stream_rows()[:1])
    project.render_settings['_cue_domain'] = 'timeline'
    assert isinstance(playhead_edit_command(project, 'split', 6200), RazorSplice)
