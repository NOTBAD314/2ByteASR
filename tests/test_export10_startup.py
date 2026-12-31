"""Measure each displayed row once. Speculative recording reads cannot become full scans."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import export_source_warmup, export_media, export_index_cache
from twobyteasr.exports.export_timeline import export_project_snapshot, write_snapshot_ass


@pytest.mark.parametrize('reordered,overlap', [(False,False),(True,False),(False,True)])
def test_layout_matches_original_ass_and_uses_only_exact_rows(tmp_path, monkeypatch, reordered, overlap):
    from twobyteasr.caption_style import resolved_caption_style
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    app = QApplication.instance() or QApplication([])
    styles = [SubtitleStyle('default','Base',font_size=58), SubtitleStyle('z','Other',font_size=44)]
    p = SubtitleProject(media=StudioMedia('film.mp4', duration_ms=4000, width=1920, height=1080),
        styles=styles[::-1] if reordered else styles,
        cues=[StudioCue(f'cue-{i}',i*900,i*900+(1000 if overlap else 800),f'字幕 {i}',style_id='z') for i in range(4)])
    snap = export_project_snapshot(p, width=1080, height=1920)
    expected = compile_ass(snap)
    calls = []
    original = resolved_caption_style.resolve_caption_style
    def counted(styles,speakers,cue,*args,**kwargs):
        calls.append(cue.id)
        return original(styles,speakers,cue,*args,**kwargs)
    monkeypatch.setattr(resolved_caption_style, 'resolve_caption_style', counted)
    path = tmp_path/'film.ass'
    write_snapshot_ass(snap, path, require_layout_fit=True)
    assert path.read_text('utf-8-sig') == expected
    # Stacking a colliding pair also needs independent visual obstacle snapshots.
    assert len(calls) == 4*(1 + int(overlap))
    assert app is not None


def test_no_speculative_demux_or_full_decode(tmp_path, monkeypatch):
    import av
    path = tmp_path/'recording.mp4'
    path.touch()
    stream = SimpleNamespace(codec_context=SimpleNamespace(name='h264'),time_base=1,
                             average_rate=30, frames=60000)
    container = SimpleNamespace(streams=SimpleNamespace(video=[stream]),start_time=0,duration=1000000,
                                demux=lambda *_: pytest.fail('no demux'))
    monkeypatch.setattr(av, 'open', lambda *_: nullcontext(container))
    monkeypatch.setattr(export_media, '_mp4_table', lambda *_: None)
    monkeypatch.setattr(export_media, '_build_probe', lambda *_: pytest.fail('no full decode'))
    monkeypatch.setattr(export_index_cache,'restore',lambda *_:None)
    assert export_media._probe('tool', str(path), 0, path.stat().st_mtime_ns, None, warm={}) is None


def test_only_used_single_source_and_cancelled_work_is_joined(tmp_path,monkeypatch):
    from twobyteasr.exports import cuda_effect_route
    import threading
    opened, closed = threading.Event(), threading.Event()
    def observe(path,ffmpeg,cancelled):
        assert path == tmp_path/'recording.mp4'
        opened.set()
        while not cancelled():
            if closed.wait(.01):
                pytest.fail('early close')
        closed.set()
    monkeypatch.setattr(cuda_effect_route,'_fixed_disk',lambda *_:True)
    monkeypatch.setattr(export_source_warmup,'_observe',observe)
    clips = [dict(asset_id='video'),dict(asset_id='hidden')]
    graph = dict(video_tracks=[dict(clips=clips)],
                 media_pool=[dict(asset_id='video', canonical_source=tmp_path/'recording.mp4'),
                             dict(asset_id='hidden', canonical_source=tmp_path/'hidden.mp4')])
    assert export_source_warmup.start_warmup(graph,'tool',None) is None
    clips[1]['asset_id']='video'
    warm = export_source_warmup.start_warmup(graph,'tool',None)
    try:
        assert opened.wait(2)
    finally:
        warm.close()
    assert closed.is_set()


def test_changed_source_is_not_admitted_to_probe_cache(tmp_path,monkeypatch):
    path = tmp_path/'movie.mp4'
    path.touch()
    def read(*args,**kwargs):
        path.write_bytes(b'changed')
        return SimpleNamespace(basis='packets')
    monkeypatch.setattr(export_media,'_packet_index',read)
    monkeypatch.setattr(export_index_cache,'restore',lambda *_:None)
    key=('tool',str(path),0,path.stat().st_mtime_ns)
    with pytest.raises(ValueError,match='changed'):
        export_media._probe(*key,None,warm={})
    assert key not in export_media._PROBE_CACHE
