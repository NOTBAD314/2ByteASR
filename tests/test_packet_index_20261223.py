"""An export no longer decodes the whole source before its first picture (2026-12-23).

The packet table has to give the pictures the full decode gives. Where it does not, the export
starts over with the full decode, and the film is the same.
"""
from fractions import Fraction
from pathlib import Path
import subprocess

import pytest

from twobyteasr.exports import export_media
from twobyteasr.exports.export_media import (ExportMediaError, SequentialExportDecoder, _build_probe, _packet_index,
                                             distrusted_table, probe_media)
from twobyteasr.system.platform_media import ffmpeg_tool


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(export_media, '_PROBE_CACHE', type(export_media._PROBE_CACHE)())
    monkeypatch.setattr(export_media, '_DISTRUSTED', set())
    from twobyteasr.exports import export_index_cache
    monkeypatch.setattr(export_index_cache, 'location', lambda key: tmp_path / 'none' / 'x.pts')


def film(tmp_path, name='film.mp4', *options, seconds=6):
    ffmpeg = ffmpeg_tool('ffmpeg')
    if not Path(ffmpeg).is_file():
        pytest.skip('no FFmpeg here')
    path = tmp_path / name
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=30:d={seconds}',
                    '-c:v', 'libx264', '-g', '30', '-bf', '2', '-pix_fmt', 'yuv420p', *options, str(path)],
                   check=True, timeout=60)
    return ffmpeg, path


@pytest.mark.parametrize('name,options', [('film.mp4', ()), ('film.mkv', ()), ('film.flv', ()), ('film.ts', ()),
                                          ('late.mp4', ('-output_ts_offset', '1.5'))])
def test_the_table_equals_the_full_decode(tmp_path, name, options):
    ffmpeg, path = film(tmp_path, name, *options)
    table, full = _packet_index(ffmpeg, str(path), None), _build_probe(ffmpeg, str(path), None)
    assert table is not None and table.basis == 'packets' and full.basis == 'decoded'
    assert (table.pts, table.origin, table.time_base, table.fps) == (full.pts, full.origin, full.time_base, full.fps)
    assert probe_media(ffmpeg, path).basis == 'packets'


def _spoil(path, tmp_path, at):
    """Break one picture's data in the middle of the file, leaving its packet where it was."""
    import av
    spoiled = tmp_path / ('spoiled' + path.suffix)
    with av.open(str(path)) as container:
        packets = [p for p in container.demux(container.streams.video[0]) if p.size]
    target = sorted(packets, key=lambda p: p.pts)[at]
    data = bytearray(path.read_bytes())
    # The length prefix stays: the packet is found, its picture cannot be decoded.
    data[target.pos + 4:target.pos + target.size] = b'\xff' * (target.size - 4)
    spoiled.write_bytes(data)
    return spoiled, target.pts


def test_a_damaged_tail_or_head_is_seen_before_the_start(tmp_path):
    ffmpeg, path = film(tmp_path)
    for at in (3, 175):
        spoiled, _ = _spoil(path, tmp_path, at)
        assert _packet_index(ffmpeg, str(spoiled), None) is None
        assert probe_media(ffmpeg, spoiled).basis == 'decoded'
        export_media._PROBE_CACHE.clear()


def test_a_damaged_middle_picture_asks_for_the_full_decode_once(tmp_path):
    ffmpeg, path = film(tmp_path)
    spoiled, pts = _spoil(path, tmp_path, 95)
    table = probe_media(ffmpeg, spoiled)
    assert table.basis == 'packets' and pts in table.pts
    reader = SequentialExportDecoder(table)
    broken = None
    try:
        for number in range(180):
            try:
                reader.read(Fraction(number, 30))
            except ExportMediaError as exc:
                broken = exc
                break
    finally:
        reader.close()
    assert broken is not None and distrusted_table(broken)
    again = probe_media(ffmpeg, spoiled)
    assert again.basis == 'decoded' and pts not in again.pts
    reader = SequentialExportDecoder(again)
    try:
        for number in range(180):
            reader.read(Fraction(number, 30))   # the damaged picture holds the one before it, as always
    finally:
        reader.close()


def test_the_export_starts_over_once_and_keeps_its_context(tmp_path):
    from twobyteasr.exports.export_validation import record_completion
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    job = RenderJob('film.mp4', '', str(tmp_path / 'out.mp4'), RenderSettings(), export_context={'delivery_mode': 'auto'})
    seen, said = [], []

    @record_completion
    def render(job, *, progress=None, cancelled=None):
        seen.append(dict(job.export_context))
        job.export_context['delivery_mode'] = 'full'
        if len(seen) == 1:
            try:
                raise ExportMediaError('FRAME_REQUEST', dict(index_basis='packets'), 'not where the table says')
            except ExportMediaError as exc:
                raise RuntimeError('composition failed') from exc
        return 'done'

    assert render(job, progress=said.append) == 'done'
    assert len(seen) == 2 and seen[1]['delivery_mode'] == 'auto'
    assert any('重新开始编码' in row.get('notice', '') for row in said)
    with pytest.raises(RuntimeError):
        @record_completion
        def other(job, *, progress=None, cancelled=None):
            raise RuntimeError('something else')
        other(job)


def test_every_damaged_file_of_a_film_gets_its_own_restart(tmp_path):
    from twobyteasr.exports.export_validation import record_completion
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    job = RenderJob('film.mp4', '', str(tmp_path / 'out.mp4'), RenderSettings())
    wrong, runs = ['a.mp4', 'b.mp4'], []

    @record_completion
    def render(job, *, progress=None, cancelled=None):
        runs.append(1)
        if len(runs) <= len(wrong):
            raise ExportMediaError('FRAME_REQUEST', dict(index_basis='packets', index_path=wrong[len(runs) - 1]), 'x')
        return 'done'
    assert render(job) == 'done' and len(runs) == 3
    runs.clear()
    wrong[1] = 'a.mp4'                                  # the same file again: starting over does not help
    with pytest.raises(ExportMediaError):
        render(job)
    assert len(runs) == 2


def test_a_source_that_is_gone_says_so_itself(tmp_path):
    ffmpeg, path = film(tmp_path)
    table = _packet_index(ffmpeg, str(path), None)
    reader = SequentialExportDecoder(table)
    try:
        reader.read(Fraction(0))
    finally:
        reader.close()
    path.unlink()
    export_media.distrust(table)                        # the file of the error is no error of its own
    assert not export_media._DISTRUSTED
