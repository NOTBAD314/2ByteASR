"""Product objects through the same serializers, route and binaries used by Studio."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import smart_render
from twobyteasr.exports.export_request import ExportRequest
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.projects.studio_project import (AudioClip, StudioCue, StudioMedia,
    SubtitleProject, detached_snapshot_payload)
from twobyteasr.studio.document_client import DocumentClient, executable


def _worker(path):
    if not path.is_file():
        if os.environ.get('TWOBYTE_REQUIRE_NATIVE_CONTRACT') == '1':
            pytest.fail(f'CI must build the matching worker: {path.name}')
        pytest.skip(f'build {path.name} with cargo build --release --locked')
    return path


@pytest.fixture
def project(tmp_path):
    app = QApplication.instance() or QApplication([])
    movie = tmp_path / '录制.mp4'
    # Only file identity and data contracts are exercised, no decoder is required.
    movie.write_bytes(bytes(range(256)) * 50)
    p = SubtitleProject(StudioMedia(str(movie), duration_ms=1000, width=320, height=180),
                        cues=[StudioCue('first', 50, 900, '原文')],
                        glossary_ids=['term-one'], render_settings={'width': 320},
                        original_outputs={'srt': '录制.srt'})
    p.validate()
    asset = p.media_pool[0]
    asset.video_metadata.update(width=320, height=180, has_video=True, fps=30.)
    asset.audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    p.audio_tracks[0].clips[0].gain_db = -3.25
    yield p
    assert app is QApplication.instance()


@pytest.mark.parametrize('serializer', [asdict, detached_snapshot_payload])
def test_document_round_trip_preserves_project_serializers(tmp_path, project, serializer):
    exe = _worker(executable())
    original = tmp_path / 'before.2byteproj'
    legacy = tmp_path / 'after.2byteproj'
    snapshot = serializer(project)
    original.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
    with DocumentClient(original, exe=exe) as doc:
        assert doc.request('get', id='cue:first')['text'] == '原文'
        doc.edit(op='text', id='cue:first', text='修订')
        doc.request('legacy', path=legacy)
    restored = json.loads(legacy.read_bytes())
    assert restored['cues'][0]['text'] == '修订'
    for key in ('glossary_ids', 'render_settings', 'original_outputs', 'audio_tracks'):
        assert restored[key] == snapshot[key]
    assert json.loads(original.read_bytes()) == snapshot


def _job(folder, p):
    settings = RenderSettings(encoder='libx264', preset='medium', quality_mode='vbr',
                              bitrate_kbps=4000, max_bitrate_kbps=5000, audio_codec='aac')
    source = export_project_snapshot(p, render_only=True, burn=False)
    request = ExportRequest(source, folder / 'new.mp4', settings, 0., 1., 1., 'auto', False,
                            False, 1, str(folder / 'film.2byteproj'), settings.encoder)
    job = request.build()
    clip = source.audio_tracks[0].clips[0]
    assert isinstance(clip, AudioClip)
    assert job.video_graph['audio_tracks'][0]['clips'][0] == asdict(clip)
    return job


def test_export_request_reaches_rust_without_dropping_settings(tmp_path, project):
    worker = _worker(smart_render.worker_path())
    job = _job(tmp_path, project)
    assert job.video_graph['audio_tracks'][0]['clips'][0]['effects'] == {}
    payload = smart_render.plan(job)
    assert payload['audio'][0][0]['gain_db'] == -3.25
    assert (payload['bitrate_k'], payload['maxrate_k']) == (4000, 5000)
    assert (payload['duration_ms'], payload['fps']) == (1000, 30)
    wire = tmp_path / 'job.json'

    def check():
        wire.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        return subprocess.run([worker, '--check-snapshot', wire], capture_output=True, timeout=15)

    checked = check()
    assert checked.returncode == 0, checked.stderr
    assert json.loads(checked.stdout)['event'] == 'valid'
    assert not (tmp_path / 'new.mp4').exists()
    before = Path(job.media_path).read_bytes()
    Path(job.media_path).write_bytes(bytes(len(before)))
    replaced = check()
    assert replaced.returncode != 0 and b'asset' in replaced.stderr
    Path(job.media_path).write_bytes(before)
    payload['audio'][0][0]['new_unhandled_field'] = True
    refused = check()
    assert refused.returncode != 0 and b'new_unhandled_field' in refused.stderr


@pytest.mark.parametrize('key, value', [('effects', {'future_audio': 1}), ('new_unhandled_field', False)])
def test_unknown_audio_never_takes_the_fast_route(tmp_path, project, key, value):
    job = _job(tmp_path, project)
    job.video_graph['audio_tracks'][0]['clips'][0][key] = value
    with pytest.raises(smart_render.Incompatible):
        smart_render.plan(job)

def test_rescue_adapter_refuses_unrendered_audio_effects(project):
    bridge = smart_render._adapter()
    project.audio_tracks[0].clips[0].effects = {'unrecognized_filter': {'enabled': True}}
    with pytest.raises(bridge.Unsupported, match='音訊效果'):
        bridge._guard(bridge._inputs(detached_snapshot_payload(project)))


@pytest.mark.parametrize('track', ['audio_tracks', 'video_tracks'])
@pytest.mark.parametrize('pitch', [{'mode': 'preserve'}, {'mode': 'natural', 'cents': 0},
                                   {'mode': 'custom', 'cents': 0, 'formant': False}])
def test_rescue_and_studio_agree_on_neutral_pitch(project, tmp_path, track, pitch):
    bridge = smart_render._adapter()
    clip = getattr(project, track)[0].clips[0]
    clip.effects = {'playbackPitchV1': dict(pitch)}
    doc = bridge._inputs(detached_snapshot_payload(project))
    bridge._guard(doc)
    assert doc[track][0]['clips'][0]['effects'] == clip.effects
    assert smart_render.plan(_job(tmp_path, project))['audio'][0][0]['gain_db'] == -3.25
    clip.effects = {'playbackPitchV1': {}}
    with pytest.raises(bridge.Unsupported, match='音訊效果'):
        bridge._guard(bridge._inputs(detached_snapshot_payload(project)))
    clip.effects = {'playbackPitchV1': {'mode': 'custom', 'cents': 100}}
    with pytest.raises(bridge.Unsupported, match='音訊效果'):
        bridge._guard(bridge._inputs(detached_snapshot_payload(project)))
    with pytest.raises(smart_render.Incompatible):
        smart_render.plan(_job(tmp_path, project))
