"""Regression cases for apparently valid stale cache hits. No external files or models."""
from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path

import pytest
from PySide6.QtGui import QImage


def replace_preserving_stat(path, content):
    st = path.stat()
    assert st.st_size == len(content)
    other = path.with_suffix('.replacement')
    other.write_bytes(content)
    os.replace(other, path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert path.stat().st_mtime_ns == st.st_mtime_ns


def test_replacement_retires_every_file_derived_key(tmp_path):
    from twobyteasr.exports.render_chunks import source_stamp
    from twobyteasr.playback.waveform_cache import media_cache_key
    from twobyteasr.rendering.caption_asset_identity import file_digest
    from twobyteasr.storage.runtime_cache import CacheIdentity
    from twobyteasr.studio.source_media_cache import SourceWaveCache

    media = tmp_path / 'recording.avi'
    media.write_bytes(b'first')

    def keys():
        return [source_stamp(media), media_cache_key(media), file_digest(media),
                SourceWaveCache.key(media, 0, 0, 500),
                CacheIdentity.for_file('media-metadata', media).key,
                CacheIdentity.for_file('media-proxy', media).key]
    before = keys()
    assert before == keys()
    replace_preserving_stat(media, b'after')
    assert all(x != y for x, y in zip(before, keys()))


def test_publication_rechecks_bound_inputs(tmp_path):
    from twobyteasr.exports.export_validation import capture_source_versions, publish_output
    from twobyteasr.exports.parallel_video_export import SourceChanged
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings

    media, output, staged = (tmp_path / s for s in ('movie.avi', 'finished.mp4', 'staged.mp4'))
    media.write_bytes(b'first')
    output.write_bytes(b'keep')
    staged.write_bytes(b'do not commit')
    versions = capture_source_versions([str(media)], lambda: None)
    job = RenderJob(str(media), '', str(output), RenderSettings(), overwrite_existing=True,
                    export_context=dict(source_versions=versions))
    replace_preserving_stat(media, b'after')
    with pytest.raises(SourceChanged):
        publish_output(staged, output, job, {})
    assert output.read_bytes() == b'keep'


def test_displaced_still_bounds_are_not_valid_pixels(tmp_path, monkeypatch):
    from twobyteasr.rendering import static_export_cache as stills

    folder = tmp_path / 'overlay'
    folder.mkdir()
    monkeypatch.setattr('twobyteasr.rendering.advanced_renderer._overlay_cache_dir', lambda: folder)
    rgb = QImage(24, 16, QImage.Format_ARGB32)
    rgb.fill(0xffee8844)
    png = tmp_path / 'original.png'
    assert rgb.save(str(png))
    key = '4' * 64
    stills.store(key, png, (10, 10, 34, 26), 100, 80)
    assert stills.restore(key, tmp_path / 'good.png', 100, 80)[1] == (10, 10, 34, 26)
    _, receipt = stills._paths(key)
    original = json.loads(receipt.read_text('utf8'))
    receipt.write_text(json.dumps(dict(original, bounds=[12, 10, 36, 26])), encoding='utf8')
    assert stills.restore(key, tmp_path / 'bad.png', 100, 80) is None


def test_wrong_image_with_valid_dimensions_is_a_miss(tmp_path):
    from twobyteasr.rendering.caption_disk_cache import CaptionDiskCache

    cache = CaptionDiskCache(tmp_path)
    one, two = cache.key('left'), cache.key('right')
    for key, color in ((one, 0xffff0000), (two, 0xff0000ff)):
        img = QImage(96, 54, QImage.Format_ARGB32_Premultiplied)
        img.fill(color)
        cache.put(key, img, [dict(cue_id=key)])
        assert cache.get(key, expected_size=(96, 54))
    for ext in ('.png', '.json'):
        (tmp_path / (one + ext)).write_bytes((tmp_path / (two + ext)).read_bytes())
    assert cache.get(one, expected_size=(96, 54)) is None
    assert cache.get(two, expected_size=(96, 54)) is not None


def test_stale_writer_and_future_manifest(tmp_path):
    from twobyteasr.exports.delta_export import SegmentIndex, fingerprint
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings

    media = tmp_path / 'input'
    media.write_bytes(b'fixture')
    settings = RenderSettings(encoder='libx264', fps=30, audio_codec='none', incremental=True)

    def plan(revision, film):
        graph = dict(media_pool=[dict(canonical_source=str(media))], revision=revision)
        job = RenderJob(str(media), '', str(tmp_path / 'out.mp4'), settings, duration_seconds=1.,
                        direct_video_graph=graph, export_context=dict(output_collection_id=film))
        return SegmentIndex(media, job, None)

    old = plan(1, 'A')
    new = plan(2, 'A')
    other = plan(1, 'B')
    assert old.root == new.root != other.root
    new.finish([media], None)
    latest = new.index.read_bytes()
    old.finish([media], None)
    assert new.index.read_bytes() == latest
    body, _ = json.loads(latest)
    body['version'] = 999
    new.index.write_text(json.dumps([body, fingerprint(body)]), encoding='utf8')
    assert not plan(2, 'A').restore(0, tmp_path / 'unit-part')


def test_bad_manifest_cannot_redirect_proxy(tmp_path):
    from twobyteasr.media.media_service import MediaService, ProxyManifest, ProxySettings

    source = tmp_path / 'take.mp4'
    source.write_bytes(b'original')
    service = MediaService(cache_root=tmp_path / 'cache')
    settings = ProxySettings().normalized()
    identity = service._proxy_identity(source, settings)
    folder = service._proxy_dir(identity)
    folder.mkdir(parents=True)
    proxy, note = folder / 'proxy.mp4', folder / 'manifest.json'
    proxy.write_bytes(b'proxy')
    record = ProxyManifest(identity.key, {}, asdict(settings), 'READY', proxy_path=str(proxy))
    service._write_manifest(note, record)
    assert service.proxy_manifest(source).switch_ready
    raw = json.loads(note.read_text('utf8'))
    for change in (dict(schema_version=32), dict(proxy_path=str(source)), dict(identity_key='abc')):
        note.write_text(json.dumps(dict(raw, **change)), encoding='utf8')
        assert service.proxy_manifest(source) is None
    service._write_manifest(note, record)
    replace_preserving_stat(proxy, b'wrong')
    assert service.proxy_manifest(source) is None
