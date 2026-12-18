"""Offline Track 3 integration: real FFmpeg/PCM/undo, a tiny deterministic separator."""

import json
from pathlib import Path
import struct
import subprocess
import sys
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.media import vocal_separation_service as separation
from twobyteasr.media import vocal_studio_bridge as bridge
from twobyteasr.recognition.service import CancellationToken, CancelledError


CLI = r'''
import json, os, struct, sys, wave
from pathlib import Path
args = sys.argv[1:]
def arg(flag): return args[args.index(flag) + 1]
folder = Path(arg('--out-dir'))
mode = arg('--mode')
with Path(__file__).with_name('calls.jsonl').open('a', encoding='utf8') as log:
    print(json.dumps([args, os.environ['HF_HUB_OFFLINE'], os.environ['TRANSFORMERS_OFFLINE'], sys.dont_write_bytecode]), file=log)
data = Path(args[0]).read_bytes()
index = data.index(b'data')
size = struct.unpack_from('<I', data, index + 4)[0]
raw = data[index + 8:index + 8 + size]
frames = len(raw) // 6
negative = b''.join(max(-8388608, min(8388607, -int.from_bytes(raw[pos:pos+3], 'little', signed=True))).to_bytes(3, 'little', signed=True) for pos in range(0, len(raw), 3))
roles = ('vocal', 'music', 'sfx') if mode == 'three' else ('audio',) if mode == 'extract' else ('vocal', 'other')
for role in roles:
    with wave.open(str(folder / ('input_' + role + '.wav')), 'wb') as out:
        out.setparams((2, 3, 48000, 0, 'NONE', 'not compressed'))
        out.writeframes(negative if role == 'vocal' else bytes(len(raw)))
(folder / 'input_separation.json').write_text(json.dumps({'timeline': {'decoded': {'rate': 48000, 'frames': frames}}, 'placement': {'wav_start_relative_to_video_samples': 0}}))
'''


def write_wav(path, value=8192, frames=3200):
    with wave.open(str(path), 'wb') as output:
        output.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        output.writeframes(struct.pack('<h', value) * frames)
    return path


@pytest.fixture
def lab(tmp_path, monkeypatch):
    home = tmp_path / 'model-root' / 'vocal-studio'
    models = home / 'roformer'
    models.mkdir(parents=True)
    weights = models / 'fixture.ckpt'
    weights.write_bytes(b'not a real model')
    script = home / 'vocal_avg_fft.py'
    script.write_text(CLI, encoding='utf8')
    settings = dict(fast_models=['fixture'], quality_models=['fixture'], three_track_model='fixture', experiment_models=['fixture'])
    catalog = dict.fromkeys(('fixture', 'resurrection', 'beta6x'), {'family': 'roformer', 'weights': weights.name})
    for name, data in [('settings', settings), ('models', catalog)]:
        (home / (name + '.json')).write_text(json.dumps(data), encoding='utf8')
    for name in ('models.py', 'timeline.py', 'alignment.py'):
        (home / name).touch()
    for key in ('SCRIPT', 'PYTHON', 'MODELS', 'DEVICE', 'SEGMENT'):
        monkeypatch.delenv('TWOBYTEASR_VOCAL_' + key, raising=False)
    def discover(**options):
        return bridge.discover(paths=SimpleNamespace(model_root=home.parent), legacy_root=tmp_path / 'not-installed',
            config={'python': sys.executable, 'models': str(models), 'device': 'cpu', 'segment': 8}, **options)
    calls = home / 'calls.jsonl'
    service = separation.SeparationService(runtime=discover(fallback=False), cache_root=tmp_path / 'stem-cache')
    return SimpleNamespace(home=home, weights=weights, script=script, discover=discover, service=service,
        calls=lambda: [json.loads(line) for line in calls.read_text(encoding='utf8').splitlines()] if calls.exists() else [])


def test_discover_six_local_modes_and_missing_assets(lab):
    before = lab.discover(fallback=False)
    assert before.script == lab.script and before.models == lab.weights.parent
    assert before.engines == {**dict.fromkeys(bridge.MODES, 'vocal-studio'), 'extract': 'copy'}      # the track as it is needs no model
    assert lab.discover(fallback=False).identities == before.identities
    args = bridge.build_command(before, 'source.mp4', 'three', 'out', 'work', stream_index=2)
    assert args[args.index('--audio-track') + 1] == '2'
    lab.weights.unlink()
    unavailable = lab.discover(fallback=False)
    assert set(unavailable.engines) == {'extract'}
    with pytest.raises(ValueError):
        unavailable.engine('three')
    assert lab.discover(fallback=True).engine('fast') == 'htdemucs'
    assert not lab.weights.exists() and not lab.calls()


def test_cli_offline_and_cache_revalidates_every_stem(tmp_path, lab):
    source = write_wav(tmp_path / 'source.wav')
    original = source.read_bytes()
    weight = bridge.file_identity(lab.weights)
    make = lambda: lab.service.separate(source, mode='three', control=bridge.JobControl(timeout=5))
    first, hit = make(), make()
    assert not first.cached and hit.cached and hit.files == first.files
    assert set(first.files) == {'vocal', 'music', 'sfx'} and first.frames == 9600
    assert len(lab.calls()) == 1
    args, hf, transformers, no_pyc = lab.calls()[0]
    assert (hf, transformers, no_pyc) == ('1', '1', True)
    assert '--no-reference' in args
    for flag, expected in [('--mode', 'three'), ('--audio-track', '0'), ('--roformer-dir', str(lab.weights.parent)),
                           ('--segment', '8'), ('--device', 'cpu')]:
        assert args[args.index(flag) + 1] == expected
    hit.files['sfx'].write_bytes(b'corrupt')
    repaired = make()
    assert not repaired.cached and repaired.key == first.key and repaired.files != first.files
    assert len(lab.calls()) == 2 and bridge.pcm_geometry(repaired.files['sfx']) == (48000, 2, 24, 9600)
    assert source.read_bytes() == original and bridge.file_identity(lab.weights) == weight
    assert list(lab.weights.parent.iterdir()) == [lab.weights]


def test_offline_fallback_returns_aligned_vocal_and_residual(tmp_path, lab, monkeypatch):
    from twobyteasr.media import htdemucs_recording
    lab.weights.unlink()
    lab.service.runtime = lab.discover(fallback=True)
    source = write_wav(tmp_path / 'recording.wav')
    calls = []

    def separate(original, isolated, work, control, *, cpu_only):
        control.check()
        calls.append((original.stat().st_size, cpu_only))
        isolated.write_bytes(bytes(original.stat().st_size))

    monkeypatch.setattr(htdemucs_recording, 'separate_recording', separate)
    result = lab.service.separate(source, mode='fast', control=bridge.JobControl(timeout=5))
    assert calls == [(8820 * 4, True)] and not lab.calls()
    assert result.engine == 'htdemucs' and set(result.files) == {'vocal', 'other'}
    decoded, _frames = bridge.prepare_pcm(source, tmp_path, bridge.JobControl(timeout=5))
    assert all(bridge.pcm_geometry(path) == (48000, 2, 24, 9600) for path in result.files.values())
    assert bridge.pcm_fingerprint(decoded, bridge.JobControl()) == bridge.pcm_fingerprint(result.files['other'], bridge.JobControl())


@pytest.mark.parametrize('stop', ['cancel', 'timeout'])
def test_job_control_reaps_child(tmp_path, monkeypatch, stop):
    children = []
    start = bridge.popen_hidden_subprocess
    def spawn(*args, **kwargs):
        children.append(start(*args, **kwargs))
        return children[-1]
    monkeypatch.setattr(bridge, 'popen_hidden_subprocess', spawn)
    control = bridge.JobControl(cancel=lambda: stop == 'cancel' and bool(children), timeout=.35 if stop == 'timeout' else 3)
    with pytest.raises(CancelledError if stop == 'cancel' else TimeoutError):
        control.run([sys.executable, '-B', '-c', 'import time; time.sleep(5)'], tmp_path)
    assert len(children) == 1 and children[0].poll() is not None


@pytest.mark.parametrize('mode,roles', [('fast', ['vocal', 'other']), ('three', ['vocal', 'music', 'sfx'])])
def test_multitrack_drop_is_one_undo(tmp_path, lab, mode, roles):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import AudioTrack, StudioMedia, SubtitleProject
    app = QApplication.instance() or QApplication([])
    source = write_wav(tmp_path / 'original.wav')
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=500), audio_tracks=[AudioTrack('source', 'Original', [])])
    project.validate()
    initial = [lane.id for lane in project.audio_tracks]
    old_assets = [asset.asset_id for asset in project.media_pool]
    stems = lab.service.separate(source, mode=mode, control=bridge.JobControl(timeout=5))
    saved = separation.persist_stems(stems, str(tmp_path / 'original.2byteasr'))
    stack = QUndoStack(app)
    stack.push(separation.bind_stems_command(project, saved, start_ms=75, source_lane='source'))
    lanes = project.audio_tracks[len(initial):]
    ids = [lane.id for lane in lanes]
    assert stack.count() == 1 and len(set(ids)) == len(roles)
    assert project.studio_state['audio_stem_replacements'] == [{'source': 'source', 'lanes': ids, 'start': 75, 'end': 275}]
    assets = {asset.asset_id: asset for asset in project.media_pool}
    for lane, role in zip(lanes, roles):
        clip, = lane.clips
        asset = assets[clip.asset_id]
        assert (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (0, 200, 75, 275)
        assert asset.audio_metadata['stem_role'] == role and Path(asset.canonical_source) == saved.files[role]
    stack.undo()
    assert [lane.id for lane in project.audio_tracks] == initial and [asset.asset_id for asset in project.media_pool] == old_assets
    assert not project.studio_state.get('audio_stem_replacements')
    stack.redo()
    assert [lane.id for lane in project.audio_tracks[len(initial):]] == ids


def test_stem_range_routes_and_controls_each_lane_independently(tmp_path, lab):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
    from twobyteasr.playback.audio_playback_graph import set_audio_track_solo
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_track_gain import gain_command
    app = QApplication.instance() or QApplication([])
    source = write_wav(tmp_path / 'recording.wav')
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=200))
    project.validate()
    project.audio_tracks[0].locked = project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    source_id = project.audio_tracks[0].id
    result = lab.service.separate(source, mode='three', start_ms=40, end_ms=160, control=bridge.JobControl(timeout=5))
    stack = QUndoStack(app)
    stack.push(separation.bind_stems_command(project, result, start_ms=40, source_lane=source_id))
    vocal, music, sfx = project.audio_tracks[-3:]

    def audible(position):
        return {row['audio_track_id']: row['gain_db'] for row in preview_audio_layers(capture_audio_graph(project), position)}

    for outside in (0, 39, 160, 199):
        assert audible(outside) == {source_id: 0}
    for inside in (40, 100, 159):
        assert audible(inside) == {vocal.id: 0, music.id: 0, sfx.id: 0}
    music.muted = True
    stack.push(gain_command(project, sfx.id, -7))
    assert audible(80) == {vocal.id: 0, sfx.id: -7}
    set_audio_track_solo(project, sfx.id, True)
    assert audible(80) == {sfx.id: -7}
    set_audio_track_solo(project, sfx.id, False)
    stack.undo()
    assert audible(80) == {vocal.id: 0, sfx.id: 0}
    stack.undo()
    assert audible(80) == {source_id: 0}


def make_track_input(tmp_path, first_start_ms=100):
    from twobyteasr.recognition.audio_stream_choice import make_choice
    first = write_wav(tmp_path / 'first.wav', 8192)
    second = write_wav(tmp_path / 'second.wav', -12288)
    movie = tmp_path / 'two-tracks.mkv'
    subprocess.run([bridge.media_tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=c=black:s=16x16:r=10:d=0.4', '-itsoffset', str(first_start_ms / 1000), '-i', str(first),
        '-itsoffset', str((first_start_ms + 50) / 1000), '-i', str(second),
        '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'ffv1', '-c:a', 'pcm_s16le', str(movie)], check=True, timeout=5)
    rows = [{'ordinal': 0, 'index': 1, 'start_ms': first_start_ms},
            {'ordinal': 1, 'index': 2, 'start_ms': first_start_ms + 50}]
    return movie, make_choice(str(movie), rows, 1)


def make_snapshot_input(tmp_path):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot, prepare_recognition_input
    source = write_wav(tmp_path / 'recording.wav', -12288)
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=200, width=160, height=90))
    project.validate()
    project_path = tmp_path / 'edited.2byteasr'
    snapshot = capture_recognition_snapshot(project, project_path, range_ms=[50, 150])
    media = prepare_recognition_input(snapshot, tmp_path / 'mix-cache', bridge.media_tool('ffmpeg'), token=CancellationToken())
    snapshot['input_path'] = str(media)
    return Path(media), snapshot


@pytest.fixture
def recognize(tmp_path, lab, monkeypatch):
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition import cache, streaming_input, streaming_recognition
    from twobyteasr.recognition.run_context import RuntimeContext, local_runtime_context
    from twobyteasr.system import task_resources

    monkeypatch.setattr(separation, 'SeparationService', lambda: lab.service)
    monkeypatch.setattr(cache, 'CACHE_ROOT', str(tmp_path / 'asr-cache'))
    monkeypatch.setattr(pipeline, '_script_paths', lambda legacy: {'firered_vad': str(tmp_path / 'no-vad')})
    monkeypatch.setattr(pipeline, '_moss_stage_signature', lambda paths: {})
    monkeypatch.setattr(task_resources, 'task_budget', SimpleNamespace)
    monkeypatch.setattr(streaming_recognition, 'eligible', lambda *args: (False, 'short-clip'))

    class ConsumerReached(BaseException):
        pass

    def run(media, *, switches=None, choice=None, snapshot=None, raw=False):
        context = RuntimeContext(identity_task_active=True, cancellation_token=CancellationToken(), audio_stream=choice or {},
            recognition_snapshot=snapshot or {}, studio_project_path=(snapshot or {}).get('project_path', ''),
            asr_settings_snapshot={'switches': switches or {}})
        evidence = SimpleNamespace(events=[], outputs=[], stages=[])
        def vad(samples, _legacy):
            evidence.vad = np.array(samples)
            return [{'start': 0., 'end': len(samples) / 16000}]
        def primary(backend, path, regions, samples, seconds):
            evidence.pcm, evidence.path, evidence.seconds = np.array(samples), path, seconds
            raise ConsumerReached
        def stage(name, cache_context, compute, **kwargs):
            evidence.stages.append((name, cache_context))
            return compute()
        def outputs(path):
            evidence.outputs.append(path)
            return str(tmp_path / 'output.txt'), str(tmp_path / 'output.srt')
        def unexpected(*args, **kwargs):
            pytest.fail('An original-media reader ran after clean PCM was selected')
        from twobyteasr.recognition import incremental_asr
        monkeypatch.setattr(incremental_asr, 'IncrementalASRPipeline', unexpected)
        monkeypatch.setattr(streaming_input, 'create_live_input', (lambda *args: None) if raw else unexpected)
        monkeypatch.setattr(pipeline, 'detect_lightweight_vad', vad)
        legacy = SimpleNamespace(RUNTIME_SETTINGS={}, AUDIO_SAMPLE_RATE=16000,
            PRIMARY_ASR_BACKEND='paraformer' if raw else 'sensevoice', FIRERED_ASR_BACKEND='off',
            PARALLEL_GPU_ASR=False, PARALLEL_CPU_VAD=False, reset_review_items=lambda: None,
            output_paths_for_media=outputs, begin_media_report=lambda *args: None, detect_timeline_fps=lambda path: 25,
            media_cache_context=cache.media_cache_context, load_shared_audio=cache.load_shared_audio,
            run_timed_stage=lambda number, total, label, resource, compute: compute(), run_cached_stage=stage,
            record_run_event=lambda name, **info: evidence.events.append((name, info)), transcribe_primary_reference=primary)
        with local_runtime_context(context):
            with pytest.raises(ConsumerReached):
                pipeline.process_media(str(media), 1, 1, legacy, context)
            evidence.base = cache.media_cache_context(str(media))
        evidence.context = context
        return evidence
    return run


@pytest.mark.parametrize('entry', ['selected-track', 'studio-snapshot'])
def test_real_pipeline_consumes_cached_clean_pcm_and_keeps_identity(tmp_path, lab, recognize, entry):
    if entry == 'selected-track':
        media, choice = make_track_input(tmp_path)
        snapshot, samples, lead, mode = {}, 4000, 800, 'fast'
    else:
        media, snapshot = make_snapshot_input(tmp_path)
        choice, samples, lead, mode = {}, 1600, 0, 'three'
    original = media.read_bytes()
    fingerprint = snapshot.get('fingerprint')
    args = dict(choice=choice, snapshot=snapshot)
    raw = recognize(media, **args, raw=True)
    assert not lab.calls() and not any(name.startswith('pre_asr_vocals') for name, _ in raw.events)
    switches = {'pre_separate_vocals': True}
    if mode != 'fast':
        switches['pre_separate_vocals_mode'] = mode
    first, repeat = [recognize(media, switches=switches, **args) for _ in range(2)]
    assert len(lab.calls()) == 1 and media.read_bytes() == original
    assert first.path == raw.path == str(media) and first.outputs == raw.outputs == [str(media)]
    assert first.context.media_identity == raw.context.media_identity
    assert first.context.studio_project_path == snapshot.get('project_path', '')
    if snapshot:
        assert snapshot['fingerprint'] == fingerprint and snapshot['range_ms'] == [50, 150]
        assert snapshot['project']['media']['path'] != str(media)
    for index, run in enumerate((first, repeat)):
        ready, = [info for name, info in run.events if name == 'pre_asr_vocals_ready']
        assert ready['mode'] == mode and ready['cached'] == bool(index)
        np.testing.assert_array_equal(run.pcm, run.vad)
        np.testing.assert_array_equal(run.pcm, first.pcm)
        assert len(run.pcm) == len(raw.pcm) == samples and run.seconds == samples / 16000
        assert not run.pcm[:lead].any() and not raw.pcm[:lead].any()
        assert run.pcm[lead+50:-50].min() > .1 and raw.pcm[lead+50:-50].max() < -.1
        assert run.base == raw.base and all(stage['cache_dir'] != run.base['cache_dir'] for _, stage in run.stages)
        assert run.stages[-1][1]['cache_dir'] == first.stages[-1][1]['cache_dir']


def test_pre_asr_reuses_studio_video_stems_without_padding_twice(tmp_path, lab, recognize):
    media, choice = make_track_input(tmp_path, first_start_ms=0)
    stored = lab.service.separate(media, mode='fast', stream_index=1, control=bridge.JobControl(timeout=5))
    run = recognize(media, choice=choice, switches={'pre_separate_vocals': True})
    ready, = [info for name, info in run.events if name == 'pre_asr_vocals_ready']
    assert ready['cached'] and Path(ready['stem_path']) == stored.files['vocal'] and len(lab.calls()) == 1
    assert len(run.pcm) == 4000 and not run.pcm[:750].any() and run.pcm[850:-50].min() > .1


@pytest.mark.parametrize('studio_first', [True, False])
def test_studio_lane_and_asr_share_only_identical_pcm(tmp_path, lab, recognize, monkeypatch, studio_first):
    from twobyteasr.playback.audio_graph import capture_lane_audio_graph
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    source = tmp_path / 'stereo.wav'
    with wave.open(str(source), 'wb') as output:
        output.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        output.writeframes(struct.pack('<hh', -8192, -4096) * 9600)
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=200))
    project.validate()
    layers = capture_lane_audio_graph(project, project.audio_tracks[0].id)['segments']

    def studio(lane):
        return lab.service.separate(layers=lane, mode='fast', start_ms=0, end_ms=200, control=bridge.JobControl(timeout=5))

    def asr():
        run = recognize(source, switches={'pre_separate_vocals': True})
        assert len(run.pcm) == 3200 and run.pcm[50:-50].min() > .1
        ready, = [info for name, info in run.events if name == 'pre_asr_vocals_ready']
        return ready

    if studio_first:
        stored, ready = studio(layers), asr()
    else:
        ready, stored = asr(), studio(layers)
    assert stored.cached != studio_first and ready['cached'] == studio_first
    assert Path(ready['stem_path']) == stored.files['vocal'] and len(lab.calls()) == 1
    edited = studio([{**layer, 'gain_db': -6.0} for layer in layers])
    assert edited.key != stored.key and not edited.cached and len(lab.calls()) == 2
    monkeypatch.setattr(bridge, 'prepare_pcm', lambda *args, **kwargs: pytest.fail('known request decoded again'))
    monkeypatch.setattr(separation, 'render_lane', lambda *args, **kwargs: pytest.fail('known lane rendered again'))
    assert asr()['cached'] and studio(layers).files == stored.files


@pytest.mark.parametrize('policy', [{'reuse_candidates': True}, {'explicit_local_range': True, 'accepted_result_path': 'verified.json'}])
def test_pre_asr_replay_leaves_verified_pcm_untouched(lab, policy):
    from twobyteasr.recognition.pipeline_runtime import prepare_pre_asr_audio
    from twobyteasr.recognition.run_context import RuntimeContext
    context = RuntimeContext(pre_separate_vocals=True, recognition_snapshot={'language_recovery_policy': policy})
    cache_context = {'identity': {}}
    assert prepare_pre_asr_audio('not-read', cache_context, context, None, {}, {}) == (None, cache_context)
    assert not lab.calls()


@pytest.mark.parametrize('problem', ['missing', 'timeout', 'wrong-length', 'extract', 'cancel'])
def test_pre_asr_fallback_keeps_raw_route_except_cancellation(tmp_path, lab, recognize, monkeypatch, problem):
    from twobyteasr.recognition.pipeline_runtime import prepare_pre_asr_audio
    from twobyteasr.recognition.run_context import RuntimeContext
    source = write_wav(tmp_path / 'voice.wav')
    if problem == 'cancel':
        token = CancellationToken()
        def cancel(*args, **kwargs):
            token.cancel()
            raise OSError('backend stopping')
        monkeypatch.setattr(lab.service, 'separate', cancel)
        with pytest.raises(CancelledError):
            prepare_pre_asr_audio(str(source), {'cache_dir': str(tmp_path)}, RuntimeContext(cancellation_token=token),
                SimpleNamespace(record_run_event=lambda *a, **kw: pytest.fail('cancellation must not become fallback')),
                {'switches': {'pre_separate_vocals': True}}, {})
        return
    if problem == 'missing':
        lab.weights.unlink()
        lab.service.runtime = lab.discover(fallback=False)
    elif problem == 'timeout':
        def timeout(*args, **kwargs):
            raise TimeoutError('fixture runtime timeout')
        monkeypatch.setattr(lab.service, 'separate', timeout)
    elif problem == 'wrong-length':
        wrong = write_wav(tmp_path / 'misaligned.wav', -8192, 400)
        monkeypatch.setattr(lab.service, 'separate', lambda *args, **kwargs: SimpleNamespace(key='wrong', files={'vocal': wrong}))
    switches = {'pre_separate_vocals': True, 'pre_separate_vocals_mode': 'extract' if problem == 'extract' else 'fast'}
    run = recognize(source, switches=switches, raw=True)
    fallback, = [info for name, info in run.events if name == 'pre_asr_vocals_fallback']
    assert fallback['reason'] and len(lab.calls()) == 0
    assert run.pcm.min() > .1 and len(run.pcm) == 3200 and run.path == str(source)
    assert all(stage == run.base for _, stage in run.stages)
