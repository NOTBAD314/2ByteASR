"""A project saved without media details must play after the details arrive (2026-12-08).

Opening such a project projects the zero-length placeholder segment onto V1. That used to set
the clip's speed to 0, and the later probe only stretched the clip: every position mapped to
source 0, the audio decoder ended at once and playback waited for sound until it gave up.
"""
from types import SimpleNamespace

from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.studio_project import hydrate_media_contract, project_from_runtime_cues
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import media_graph_duration_ms, sync_primary_video_track_from_sequence


def _opened_then_probed(tmp_path):
    media = tmp_path / 'talk.mp4'
    media.write_bytes(b'')
    cue = SimpleNamespace(cue_id='asr-0', start=1.0, end=2.0, text='一句话', speaker='API_S00')
    project = project_from_runtime_cues(media, [cue])
    assert media_graph_duration_ms(project) == 0          # nothing could read the media
    sync_primary_video_track_from_sequence(project, sequence_of(project))    # what opening does
    hydrate_media_contract(project, {'duration_ms': 300_000, 'has_video': True, 'has_audio': True},
                           source_path=media)             # the deferred probe
    return project


def test_clip_keeps_normal_speed(tmp_path):
    project = _opened_then_probed(tmp_path)
    clip = project.video_tracks[0].clips[0]
    assert (clip.timeline_out_ms, clip.source_out_ms, clip.playback_rate) == (300_000, 300_000, 1.0)
    assert [c.playback_rate for c in project.audio_tracks[0].clips] == [1.0]


def test_two_minutes_in_plays_from_two_minutes(tmp_path):
    project = _opened_then_probed(tmp_path)
    layer, = playback_plan(project).audio_at(120_000)
    assert (layer['source_ms'], layer['source_out_ms']) == (120_000, 300_000)


def test_open_edit_sequence_grows_with_the_clip(tmp_path):
    # Seeking reads the open sequence; left at zero length it sent every seek to 0.
    project = _opened_then_probed(tmp_path)
    sequence = sequence_of(project)
    assert sequence.source_duration_ms == 300_000
    assert [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms) for s in sequence.segments] == [
        (0, 300_000, 0, 300_000)]
