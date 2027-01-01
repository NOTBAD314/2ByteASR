"""A valid video and one intact audio stream cannot vouch for the next stream."""
from types import SimpleNamespace

import pytest

from twobyteasr.exports.export_validation import output_validation_options, validate_output
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


def make(target, *, duration=4, delay=0, hole=False):
    ffmpeg = ffmpeg_tool()
    command = [str(ffmpeg), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
               'testsrc2=size=160x90:rate=30:duration=4', '-f', 'lavfi', '-i',
               'sine=frequency=440:sample_rate=48000:duration=4',
               '-itsoffset', str(delay), '-f', 'lavfi', '-i',
               f'sine=frequency=740:sample_rate=48000:duration={duration}',
               '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'libx264', '-preset', 'ultrafast',
               '-c:a', 'aac']
    if hole:
        command += ['-filter:a:1', "aselect='not(between(t,1,2))'"]
    run_hidden_subprocess(command+[str(target)], purpose='verify planned audio fixture', timeout=20,
                          capture_output=True, check=True)
    return ffmpeg


def job(source, layers=None, separate=False):
    return SimpleNamespace(media_path=str(source), start_seconds=0, duration_seconds=4,
        settings=SimpleNamespace(audio_codec='copy', audio_sample_rate=0), direct_video_graph=None,
        video_graph={'audio_mix': layers} if layers is not None else None,
        export_context={'expected_output_audio': True, 'preserve_audio_streams': separate})


@pytest.mark.parametrize('mode,extension', [('quick', 'mp4'), ('smart', 'mp4'), ('full', 'mp4'),
                                             ('quick', 'mkv'), ('full', 'mkv')])
def test_second_track_two_seconds_short_cannot_pass_on_its_own_duration(tmp_path, mode, extension):
    path = tmp_path / ('truncated.' + extension)
    ffmpeg = make(path, duration=2)
    with pytest.raises(RuntimeError, match='音轨 2'):
        validate_output(ffmpeg, path, duration=4, fps=30, mode=mode, expected_audio=True)


@pytest.mark.parametrize('mode', ['quick', 'full'])
def test_matching_start_and_end_do_not_hide_an_audio_hole(tmp_path, mode):
    path = tmp_path / 'hole.mp4'
    ffmpeg = make(path, hole=True)
    with pytest.raises(RuntimeError, match='音轨 2'):
        validate_output(ffmpeg, path, duration=4, fps=30, mode=mode, expected_audio=True)


def test_separate_sources_and_mixed_outputs_have_different_plans(tmp_path):
    full = tmp_path / 'source.mp4'
    ffmpeg = make(full)
    options = output_validation_options(job(full))
    assert len(options['expected_audio_tracks']) == 2
    layers = [dict(timeline_in_ms=0, timeline_out_ms=4000, stream_index=i) for i in range(2)]
    mix = output_validation_options(job(full, layers))
    assert len(mix['expected_audio_tracks']) == 1
    separate = output_validation_options(job(full, layers, True))
    checked = validate_output(ffmpeg, full, duration=4, fps=30, **separate)
    receipt = checked['validation']['audio_tracks']
    assert [row['samples'] for row in receipt] == [192000, 192000]
    assert all(row['start_seconds'] == 0 and row['end_seconds'] == 4 for row in receipt)
    with pytest.raises(RuntimeError, match='音轨数量'):
        validate_output(ffmpeg, full, duration=4, fps=30, **mix)
    shorter = tmp_path / 'short.mp4'
    make(shorter, duration=2)
    with pytest.raises(RuntimeError, match='音轨 2'):
        validate_output(ffmpeg, shorter, duration=4, fps=30, **options)
    # Mapping a genuinely short source is different from losing part of a planned full track.
    own = output_validation_options(job(shorter))
    assert validate_output(ffmpeg, shorter, duration=4, fps=30, **own)['validation']['audio_tracks'][1]['samples'] == 96000


def test_delayed_audio_needs_a_matching_source_plan(tmp_path):
    path = tmp_path / 'delayed.mp4'
    ffmpeg = make(path, duration=3, delay=1)
    with pytest.raises(RuntimeError, match='音轨 2'):
        validate_output(ffmpeg, path, duration=4, expected_audio=True)
    expected = output_validation_options(job(path))
    assert expected['expected_audio_tracks'][1]['start_seconds'] > .95
    result = validate_output(ffmpeg, path, duration=4, **expected)
    assert result['validation']['audio_tracks'][1]['start_seconds'] > .95


def test_explicit_sample_plan_rate_and_count_are_checked(tmp_path):
    path = tmp_path / 'samples.mp4'
    ffmpeg = make(path)
    for wrong, reason in [({'sample_rate': 44100}, '采样率'), ({'samples': 170000}, '采样数')]:
        with pytest.raises(RuntimeError, match=reason):
            validate_output(ffmpeg, path, duration=4, expected_audio_tracks=[{}, wrong])


@pytest.mark.parametrize('extension', ['mp4', 'mkv'])
def test_direct_mapping_infers_the_original_tracks_without_a_context_flag(tmp_path, extension):
    full, broken = (tmp_path / (name + '.' + extension) for name in ('source', 'short'))
    ffmpeg = make(full)
    make(broken, duration=2)
    source_job = job(full)
    source_job.export_context = {}
    plan = output_validation_options(source_job)
    assert plan['expected_audio'] is True and len(plan['expected_audio_tracks']) == 2
    with pytest.raises(RuntimeError, match='音轨 2'):
        validate_output(ffmpeg, broken, duration=4, **plan)
    own = output_validation_options(job(broken))
    result = validate_output(ffmpeg, broken, duration=4, **own)
    assert 1.95 < result['validation']['audio_tracks'][1]['end_seconds'] < 2.06
    one = tmp_path / ('one.' + extension)
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', str(full), '-map', '0:v:0', '-map', '0:a:0',
                           '-c', 'copy', str(one)], purpose='missing output track', capture_output=True,
                          timeout=20, check=True)
    with pytest.raises(RuntimeError, match='音轨数量'):
        validate_output(ffmpeg, one, duration=4, **plan)


def test_preserved_lanes_use_original_sample_rates(tmp_path):
    full, changed = tmp_path / 'source.mp4', tmp_path / 'resampled.mp4'
    ffmpeg = make(full)
    layers = [dict(stream_index=i, source_path=str(full)) for i in range(2)]
    options = output_validation_options(job(full, layers, separate=True))
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', str(full), '-map', '0',
                           '-c', 'copy', '-c:a:1', 'aac', '-ar:a:1', '44100', str(changed)],
                          purpose='unplanned audio rate', capture_output=True, timeout=20, check=True)
    with pytest.raises(RuntimeError, match='音轨 2 采样率'):
        validate_output(ffmpeg, changed, duration=4, **options)


def test_edited_silent_source_and_raw_picture_do_not_require_an_audio_track(tmp_path):
    source, silent = tmp_path / 'src.mp4', tmp_path / 'silent.mp4'
    ffmpeg = make(source)
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', str(source), '-an', '-c:v', 'copy',
                           str(silent)], purpose='silent source fixture', timeout=20, capture_output=True, check=True)
    source_job = job(silent)
    source_job.export_context = {}
    source_job.edit_segments = ((0, 4),)
    assert output_validation_options(source_job)['expected_audio'] is False
    source_job.export_context['raw_video_input'] = {'audio': False}
    assert output_validation_options(source_job)['expected_audio'] is False
    source_job.export_context['raw_video_input'] = {'audio': True}
    source_job.settings.audio_sample_rate = 44100
    assert output_validation_options(source_job)['expected_audio_tracks'][0]['sample_rate'] == 44100


def test_real_publication_rejects_a_short_second_track_and_preserves_destination(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_render
    source, broken, destination = (tmp_path / name for name in ('source.mp4', 'short.mp4', 'final.mp4'))
    ffmpeg = make(source)
    make(broken, duration=2)
    destination.write_bytes(b'previous output')
    planned = studio_render.RenderJob(str(source), '', str(destination),
        studio_render.RenderSettings(encoder='libx264', fps=30), duration_seconds=4, overwrite_existing=True)
    def short_encoder(executable, staged):
        return [str(executable), '-v', 'error', '-y', '-i', str(broken), '-map', '0', '-c', 'copy',
                '-progress', 'pipe:1', staged.output_path]
    monkeypatch.setattr(studio_render, 'build_render_command', short_encoder)
    with pytest.raises(RuntimeError, match='音轨 2'):
        studio_render.run_render_job(ffmpeg, planned)
    assert destination.read_bytes() == b'previous output'
    assert 'output_path' not in planned.completion_metadata
