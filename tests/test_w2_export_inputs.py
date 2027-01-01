"""Source version fences and dependency scope of the actual delta index."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import delta_export, render_digest
from twobyteasr.exports.export_request import ExportRequest
from twobyteasr.exports.parallel_video_export import SourceChanged
from twobyteasr.exports.render_inputs import render_inputs
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.exports.video_export import _raster_sources


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def prepared(tmp_path):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.exports.timeline_media import export_range_graph
    path = tmp_path/'active.mp4'
    path.write_bytes(b'active')
    project = SubtitleProject(StudioMedia(str(path), duration_ms=4000, width=320, height=180))
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, fps=30)
    project.media_pool[0].audio_metadata.update(has_audio=True)
    project.media_pool.append(replace(project.media_pool[0], asset_id='unused',
                                      canonical_source=str(tmp_path/'offline.mp4'), offline=True))
    project.validate()
    settings = RenderSettings(encoder='libx264', fps=30, incremental=True, audio_codec='aac')
    req = ExportRequest(project, tmp_path/'output.mp4', settings, 0., 2., 2., 'full', False, True, 1,
                        str(tmp_path/'bench.2byteproj'), 'libx264')
    job = req.build()
    graph = export_range_graph(job.video_graph, 0., 2.)
    return replace(job, direct_video_graph=graph)


def put(folder, name):
    path = folder/name
    path.write_bytes(name.encode())
    return str(path)


def test_used_original_proxy_sound_and_attached_files_survive_scoping(prepared, tmp_path):
    graph = prepared.direct_video_graph
    video, idle = graph['media_pool']
    clip = graph['video_tracks'][0]['clips'][0]
    original = put(tmp_path, 'original.mkv')
    video['original_source_path'] = original
    proxy, sound = put(tmp_path, 'proxy.wav'), put(tmp_path, 'song.wav')
    graph['audio_mix'][0].update(source_path=proxy, original_source_path=sound)
    # Files outside the chosen range, hidden tracks and idle media are offline.
    graph['audio_mix'].append(dict(graph['audio_mix'][0], timeline_in_ms=2000,
                                   source_path=str(tmp_path/'never.wav')))
    graph['video_tracks'][0]['clips'].append(dict(clip, id='later', timeline_in_ms=2000,
                                                 asset_id='unused', effects={}))
    graph['video_tracks'].append(dict(enabled=False, clips=[dict(clip, asset_id='unused')]))
    lut = put(tmp_path, 'active.cube')
    clip['effects'] = dict(colorGradeV1=dict(lut=dict(path=lut, strength=.5)))
    picture = put(tmp_path, 'bg.png')
    graph['canvas_background'] = dict(mode='image', image=picture)
    scope = render_inputs(graph, prepared)
    assert scope.picture == {video['canonical_source'], original, lut, picture}
    assert scope.audio == {proxy, sound}
    assert set(_raster_sources(replace(prepared, video_graph=graph))) == scope.picture | scope.audio
    assert not render_inputs(graph, replace(prepared, settings=replace(prepared.settings, audio_codec='none'))).audio
    assert scope.video_key(graph)['media_pool'] == [video]
    assert len(scope.video_key(graph)['video_tracks']) == 1
    assert len(scope.video_key(graph)['video_tracks'][0]['clips']) == 1


def test_idle_material_neither_scanned_nor_part_of_manifest_key(prepared, tmp_path, monkeypatch):
    tool = put(tmp_path, 'ffmpeg.exe')
    actual = delta_export.transfer
    verify = render_digest.verified_digest
    read, active_hits = [], []

    def observed(path, cancel, transfer, counts):
        before = counts['hits']
        result = verify(path, cancel, transfer, counts)
        if Path(path).name == 'active.mp4':
            active_hits.append(counts['hits'] - before)
        return result

    monkeypatch.setattr(render_digest, 'verified_digest', observed)

    def transfer(name, *args, **kwargs):
        read.append(Path(name).name)
        return actual(name, *args, **kwargs)
    monkeypatch.setattr(delta_export, 'transfer', transfer)
    first = delta_export.SegmentIndex(tool, prepared, None)
    assert 'offline.mp4' not in read
    assert read.count('active.mp4') == 1
    pool = prepared.direct_video_graph['media_pool']
    pool[1].update(canonical_source=put(tmp_path, 'new.mp4'), video_metadata={'height':99})
    second = delta_export.SegmentIndex(tool, prepared, None)
    assert 'new.mp4' not in read
    assert second.keys == first.keys
    # The aggregate also counts the tool and source modules. Check this
    # specific input, including when it was too new for the first cache fill.
    assert active_hits in ([0, 1], [0, 0])
    if active_hits[1]:
        assert read.count('active.mp4') == 1
    else:
        assert read.count('active.mp4') == 2
    source = Path(pool[0]['canonical_source'])
    source_key = str(source.resolve())
    assert first.inputs[0][source_key] == second.inputs[0][source_key] == sha256(b'active').hexdigest()
    before = source.stat()
    source.write_bytes(b'ACTIVE')
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(SourceChanged):
        second.finish([], None)
    assert delta_export.SegmentIndex(tool, prepared, None).keys != first.keys


@pytest.mark.parametrize('kind', ['add', 'edit', 'delete', 'replace'])
def test_font_catalog_reenumerated_and_verified_before_publish(prepared, tmp_path, kind):
    index = delta_export.SegmentIndex(put(tmp_path, 'ffmpeg.exe'), prepared, None)
    fonts = tmp_path/'fonts'
    fonts.mkdir()
    path = Path(put(fonts, 'face.otf'))
    index.fonts = [fonts]
    index.inputs = index.identities()
    before = path.stat()
    if kind == 'add':
        put(fonts, 'added.otf')
    elif kind == 'delete':
        path.unlink()
    else:
        target = path if kind == 'edit' else fonts/'new.otf'
        target.write_bytes(b'FACE.OTF')
        if target != path:
            target.replace(path)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(SourceChanged):
        index.finish([], None)


def test_untrusted_revision_and_cancel_do_not_return_stale_bytes(tmp_path, monkeypatch):
    path = Path(put(tmp_path, 'a.mp4'))
    counts = Counter()
    def digest(cancel=None):
        return render_digest.verified_digest(path, cancel, delta_export.transfer, counts)
    assert digest() == sha256(path.read_bytes()).hexdigest()
    with pytest.raises(InterruptedError):
        digest(lambda: True)
    monkeypatch.setattr(render_digest, 'change_time', lambda _: None)
    before = counts['scans']
    digest()
    path.write_bytes(b'other')
    assert digest() == sha256(b'other').hexdigest()
    assert counts['scans'] == before + 2


@pytest.mark.skipif(os.name != 'nt', reason='Windows open writer exclusion')
def test_open_writer_cannot_reuse_stale_version(tmp_path):
    path = Path(put(tmp_path, 'sound'))
    counts = Counter()
    digest = render_digest.verified_digest
    digest(path, None, delta_export.transfer, counts)
    with path.open('r+b') as stream:
        stream.write(b'other')
        stream.flush()
        with pytest.raises(SourceChanged):
            digest(path, None, delta_export.transfer, counts)
    assert digest(path, None, delta_export.transfer, counts) == sha256(b'other').hexdigest()


def test_cancel_during_final_recheck_remains_a_cancellation(prepared, tmp_path):
    index = delta_export.SegmentIndex(put(tmp_path, 'tool.exe'), prepared, None)
    index.cancelled = lambda: True
    with pytest.raises(InterruptedError):
        index.finish([], None)
    assert not Path(prepared.output_path).exists()


def test_tempo_scratch_names_do_not_invalidate_verified_audio_but_bytes_do(prepared, tmp_path):
    graph = prepared.direct_video_graph
    layer = graph['audio_mix'][0]
    tool = put(tmp_path, 'tool.exe')
    original = layer['source_path']
    first, next_path = tmp_path / 'first.wav', tmp_path / 'second.wav'
    first.write_bytes(b'staged')
    next_path.write_bytes(first.read_bytes())
    layer.update(original_source_path=original, source_path=str(first))
    before = delta_export.SegmentIndex(tool, prepared, None)
    layer.update(source_path=str(next_path))
    second = delta_export.SegmentIndex(tool, prepared, None)
    assert before.keys['audio'] == second.keys['audio']
    assert second.audio_files == {original, str(next_path)}
    next_path.write_bytes(b'altered')
    changed = delta_export.SegmentIndex(tool, prepared, None)
    assert changed.keys['audio'] != second.keys['audio']
    with pytest.raises(SourceChanged):
        second.finish([], None)
    layer.update(gain_db=-2)
    assert delta_export.SegmentIndex(tool, prepared, None).keys['audio'] != changed.keys['audio']


@pytest.mark.skipif(os.name != 'nt', reason='Windows FILETIME signature')
def test_a_closed_same_tick_rewrite_never_promotes_old_bytes(tmp_path, monkeypatch):
    """A real NTFS writer can leave both clocks unchanged, without ever being seen open."""
    from time import time_ns
    path = Path(put(tmp_path, 'sound'))
    before = path.stat()
    counts = Counter()
    clock = time_ns()
    filetime = 116444736000000000 + clock // 100
    monkeypatch.setattr(render_digest, 'change_time', lambda stream: filetime)
    monkeypatch.setattr(render_digest, 'time_ns', lambda: clock)

    def digest():
        return render_digest.verified_digest(path, None, delta_export.transfer, counts)

    assert digest() == sha256(b'sound').hexdigest()
    path.write_bytes(b'other')
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert digest() == sha256(b'other').hexdigest()
    clock += 1_000_000_000
    assert digest() == sha256(b'other').hexdigest()
    assert digest() == sha256(b'other').hexdigest()
    assert counts['scans'] == 3 and counts['hits'] == 1


@pytest.mark.skipif(os.name != 'nt', reason='Windows FILETIME signature')
def test_settled_file_keeps_warm_digest_and_evidence(tmp_path, monkeypatch):
    path = Path(put(tmp_path, 'stable'))
    # A source from well before this run, and no synthetic wait in the test.
    monkeypatch.setattr(render_digest, 'change_time', lambda stream: 116444736000000000)
    counts = Counter()
    for _ in range(2):
        assert render_digest.verified_digest(path, None, delta_export.transfer, counts) == sha256(b'stable').hexdigest()
    assert counts == Counter(scans=1, hits=1, read_bytes=len(b'stable'))
