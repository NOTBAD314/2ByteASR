import json
from threading import Event
from types import SimpleNamespace

import pytest

from twobyteasr.playback.cut_preview import (
    CutRun, _probe, _write_source_pcm, describe_primary_cut_preview, eligible_automatic_cut_preview,
)
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.studio_project import (
    MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack,
)
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence


def project_for(path, ranges):
    media = StudioMedia(path=str(path), duration_ms=3000, width=320, height=180)
    asset = MediaAsset('local-source', str(path), duration_ms=3000,
        video_metadata={'has_video': True, 'width': 320, 'height': 180, 'fps': 60},
        audio_metadata={'has_audio': True, 'sample_rate': 48000})
    clips = []
    segments = []
    cursor = 0
    for i, (source_in, source_out) in enumerate(ranges):
        end = cursor + source_out - source_in
        ident = f'clip-{i}'
        clips.append(VideoClip(ident, asset.asset_id, source_in, source_out, cursor, end))
        segments.append(VideoSegment(ident, str(path), source_in, source_out, cursor, end))
        cursor = end
    project = SubtitleProject(media=media, media_pool=[asset],
                             video_tracks=[VideoTrack('V1', 'V1', clips=clips)])
    store_sequence(project, EditSequence(source_path=str(path), source_duration_ms=3000, segments=segments))
    project.validate()
    return project


def test_primary_plan_coalesces_contiguous_pictures_and_preserves_order(tmp_path):
    path = tmp_path / 'source.mkv'
    project = project_for(path, [(250, 500), (500, 750), (150, 250)])
    preview = describe_primary_cut_preview(project, playback_plan(project))
    assert preview is not None and preview.duration_ms == 600
    assert preview.runs == (CutRun(str(path), 250, 750, 0, 0.), CutRun(str(path), 150, 250, 0, 0.))


def test_zero_seek_razor_keeps_the_normal_source(tmp_path):
    project = project_for(tmp_path / 'source.mp4', [(100, 300), (300, 700)])
    assert describe_primary_cut_preview(project, playback_plan(project)) is None


@pytest.mark.parametrize('suffix,ranges,effects,expected', [
    ('.mp4', [(0, 300), (300, 700), (900, 1100)], {}, True),
    ('.mp4', [(0, 300), (300, 700)], {}, False),
    ('.mp4', [(900, 1100), (300, 700)], {}, False),
    ('.flv', [(0, 300), (900, 1100)], {}, False),
    ('.mp4', [(0, 300), (900, 1100)], {'opacity': 0.6}, False),
])
def test_automatic_preview_only_for_bounded_forward_deletions(tmp_path, suffix, ranges, effects, expected):
    project = project_for(tmp_path / ('test' + suffix), ranges)
    project.video_tracks[0].clips[0].effects.update(effects)
    plan = playback_plan(project)
    spec = describe_primary_cut_preview(project, plan)
    assert eligible_automatic_cut_preview(project, plan, spec) is expected


def test_flv_candidate_validates_timestamp_clock_in_worker(tmp_path, monkeypatch):
    path = tmp_path / 'source.flv'
    project = project_for(path, [(100, 300), (500, 700)])
    assert describe_primary_cut_preview(project, playback_plan(project)) is not None
    import twobyteasr.playback.avsync as avsync
    import twobyteasr.playback.cut_preview as preview

    metadata = {'format': {'start_time': '0.012'},
                'streams': [{'codec_type': 'video', 'pix_fmt': 'yuv420p', 'avg_frame_rate': '60/1',
                             'r_frame_rate': '60/1', 'width': 320, 'height': 180}]}
    monkeypatch.setattr(preview, 'run_hidden_subprocess',
                        lambda *_args, **_kwargs: SimpleNamespace(stdout=json.dumps(metadata)))
    monkeypatch.setattr(avsync, 'scan_timestamp_gaps',
                        lambda *_args, **_kwargs: SimpleNamespace(status='warning'))
    with pytest.raises(ValueError, match='timestamp gaps'):
        _probe(str(path), 'ffprobe', Event())


def test_packet_time_does_not_rebase_pcm_at_cuts(tmp_path):
    import shutil
    import subprocess
    import wave

    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('FFmpeg on PATH is required for PCM decode')
    source = tmp_path / 'source.wav'
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(bytes(range(256)) * 400)
    ref = subprocess.check_output([ffmpeg, '-v', 'error', '-i', str(source), '-map', '0:a:0',
                                   '-ac', '2', '-ar', '48000', '-f', 'f32le', '-'])
    a = tmp_path / 'head.pcm'
    b = tmp_path / 'another.pcm'
    _write_source_pcm(ffmpeg, str(source), 0, [(1792, 10240, a), (2264, 15040, b)], Event())
    assert a.read_bytes() == ref[1792:10240]
    assert b.read_bytes() == ref[2264:15040]


def test_completed_preview_adopts_the_current_equivalent_plan(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio import studio_cut_preview as transport

    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    owner.project = object()
    owner._close_requested = False
    owner._studio_trace = lambda *_args, **_kwargs: None
    previous = SimpleNamespace(revision=1)
    latest = SimpleNamespace(revision=2)
    spec = SimpleNamespace(runs=('first', 'second'))
    monkeypatch.setattr(transport, 'playback_plan', lambda _project: latest)
    monkeypatch.setattr(transport, 'describe_primary_cut_preview', lambda _project, _plan: spec)
    preview = transport.StudioCutPreview(owner)
    source = preview.requested = preview.worker = (previous, spec)
    preview.cancel = Event()
    restarted = []
    monkeypatch.setattr(preview, '_start', lambda: restarted.append(True))
    result = str(tmp_path/'completed.mov')
    preview._completed((source, result, ''))
    assert preview.ready == (latest, spec, result)
    assert not restarted
    owner.close()
