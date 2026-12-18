"""Decode small real video fixtures, never a user project."""
from fractions import Fraction
from pathlib import Path
import os

import av
import numpy as np
import pytest

from twobyteasr.media import shot_detection as shots, footage_index

A, B, BLACK, WHITE = (215, 55, 25), (23, 110, 220), (0, 0, 0), (255, 255, 255)


def movie(path, colors, fps=30, pts=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('ffv1', rate=fps)
        stream.width, stream.height, stream.pix_fmt = 128, 72, 'yuv420p'
        stream.codec_context.time_base = Fraction(1,1000) if pts else Fraction(1,fps)
        for n, color in enumerate(colors):
            frame = av.VideoFrame.from_ndarray(np.full((72,128,3), color, dtype=np.uint8), format='rgb24')
            frame.pts = pts[n] if pts else n
            frame.time_base = stream.codec_context.time_base
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return path


@pytest.mark.parametrize('fps',[24,30,60])
def test_presentation_clock_and_actual_cuts(tmp_path, fps):
    path = movie(tmp_path/'样例.mkv', [A]*fps+[B]*fps+[BLACK]*4+[A]*fps, fps)
    ratios = []
    result = shots.scan_source(path, cache_root=tmp_path/'cache', progress=ratios.append)
    assert ratios[-1] == 1 and ratios == sorted(ratios)
    assert len(result.pts_ms) == fps*3+5
    assert result.pts_ms[fps] == 1000
    assert abs(result.pts_ms[-1]-round(3000+4000/fps)) <= 1
    assert [(e.kind,e.start_ms,e.frame_count) for e in result.events] == [('cut',1000,1),('black',2000,4)]
    assert all(0 < e.score <= 1 and e.end_ms > e.start_ms for e in result.events)


@pytest.mark.parametrize('length',[1,2,3,4])
@pytest.mark.parametrize('center',[WHITE,B])
def test_return_flash_vs_real_scene(tmp_path,length,center):
    path=movie(tmp_path/'原片.mkv',[A]*6+[center]*length+[A]*7)
    result=shots.scan_source(path,cache_root=tmp_path/'cache')
    events=[(e.kind,e.start_ms,e.end_ms,e.frame_count) for e in result.events]
    if length<=3:
        assert events == [('flash',200,result.pts_ms[6+length],length)]
    else:
        assert [e.kind for e in result.events]==['cut','cut']


def test_vfr_native_times_and_black_edges(tmp_path):
    pts=[1100,1140,1180,1260,1290,1330,1500,1640,1680,1740,1760]
    path=movie(tmp_path/'时间戳.mkv',[BLACK]+[A]*4+[B]*5+[BLACK],pts=pts)
    result=shots.scan_source(path,cache_root=tmp_path/'cache')
    assert list(result.pts_ms[:-1])==[p-1100 for p in pts]
    assert [(e.kind,e.start_ms) for e in result.events]==[('black',0),('cut',230),('black',660)]


def test_cache_stamp_corruption_and_names(tmp_path):
    first=movie(tmp_path/'甲'/'cut.mkv',[A]*5+[B]*8)
    other=movie(tmp_path/'乙'/'cut.mkv',[B]*13)
    root=tmp_path/'cache'
    scan=lambda path,**kw: shots.scan_source(path, cache_root=root, **kw)
    a=scan(first)
    assert not a.cache_hit and scan(first).cache_hit
    entry,=[p for p in root.rglob('*') if p.is_file()]
    entry.write_bytes(b'corrupt')
    assert not scan(first).cache_hit
    b=scan(other)
    assert not b.cache_hit and b.source_stamp!=a.source_stamp and not b.events
    assert not scan(first,sensitivity=.5).cache_hit
    movie(first,[B]*13)
    assert not scan(first).cache_hit and not scan(first).events


def test_cancel_decode_and_cache_hit(tmp_path):
    root=tmp_path/'cache'
    source=movie(tmp_path/'a.mkv',[A]*180)
    calls=[]
    def cancelled():
        calls.append(True)
        return len(calls)>20
    with pytest.raises(InterruptedError):
        shots.scan_source(source,cache_root=root,cancelled=cancelled)
    assert not any(p.is_file() for p in root.rglob('*'))
    source=source.rename(tmp_path/'b.mkv')
    shots.scan_source(source,cache_root=root)
    with pytest.raises(InterruptedError):
        shots.scan_source(source,cache_root=root,cancelled=lambda:True)


def test_footage_folder_bound_to_source_and_ocr(tmp_path):
    a,b=[tmp_path/d/'same.mp4' for d in ('a','b')]
    for path in (a,b):
        path.parent.mkdir()
        path.write_bytes(b'1'*256)
    get=lambda source,ocr=False:footage_index.index_folder(tmp_path/'cache',source,ocr=ocr)
    first=get(a)
    assert first!=get(b) and first!=get(a,True)
    old=a.stat()
    a.write_bytes(b'2'*256)
    os.utime(a,ns=(old.st_atime_ns,old.st_mtime_ns))
    assert get(a)!=first


def test_two_real_footage_indexes_do_not_cross_or_replace(tmp_path, monkeypatch):
    first = movie(tmp_path/'a'/'film.mkv',[A]*32+[WHITE]*64)
    second = movie(tmp_path/'b'/'film.mkv',[A]*96)
    out = tmp_path/'footage'
    a, meta = footage_index.prepare_index(out,first)
    assert a == out/'film' and meta['path']==str(first) and meta['cuts_ms']
    original = (a/'index.json').read_bytes()
    b, other = footage_index.prepare_index(out,second)
    assert b != a and other['path']==str(second) and not other['cuts_ms']
    assert (a/'index.json').read_bytes() == original
    monkeypatch.setattr(footage_index, 'decode_pass', lambda *a,**kw:pytest.fail('decoded cached footage'))
    assert footage_index.prepare_index(out,first)[0] == a
    assert footage_index.prepare_index(out,second)[0] == b


def test_footage_cancellation_owns_only_staging(tmp_path):
    source=movie(tmp_path/'a.mkv',[A]*80)
    out=tmp_path/'footage'
    after=[]
    with pytest.raises(InterruptedError):
        footage_index.prepare_index(out,source,progress=after.append,cancelled=lambda:bool(after))
    assert not list(out.iterdir())



def test_white_flash_over_scene_change_and_smooth_fade(tmp_path):
    path=movie(tmp_path/'白光.mkv',[A]*6+[WHITE]*2+[B]*8)
    result=shots.scan_source(path,cache_root=tmp_path/'cache')
    assert [(e.kind,e.frame_count) for e in result.events] == [('flash',2)]
    fade=movie(tmp_path/'渐变.mkv',[(i,i,i) for i in range(40,220,5)])
    assert not shots.scan_source(fade,cache_root=tmp_path/'cache').events


def test_damaged_or_failed_ocr_does_not_create_repeated_copies(tmp_path, monkeypatch):
    source=movie(tmp_path/'a.mkv',[A]*65)
    out=tmp_path/'footage'
    def fail(*a,**kw):
        raise RuntimeError('offline')
    monkeypatch.setattr(footage_index,'screen_text',fail)
    a,record=footage_index.prepare_index(out,source,ocr=True)
    assert record['text_error']=='offline'
    b,_=footage_index.prepare_index(out,source,ocr=True)
    assert a==b and len(list(out.iterdir()))==1
    monkeypatch.setattr(footage_index,'screen_text',lambda *a,**kw: ([(0,100,'画面')],'local'))
    c,record=footage_index.prepare_index(out,source,ocr=True)
    assert a==c and '画面' in (c/'index.md').read_text('utf8') and not record.get('text_error')



@pytest.mark.parametrize("before,after", [
    ([(60,)*3]*6, [(218,)*3]*6),
    ([], [(60,)*3]*6),
    ([(60,)*3]*6, [BLACK]*6),
    ([(60,)*3]*6, []),
    ([BLACK]*6, [(218,)*3]*6),
])
def test_short_white_run_is_independent_of_neighboring_cuts(tmp_path,before,after):
    path = movie(tmp_path/'white.mkv', before+[WHITE]+after)
    result = shots.scan_source(path, cache_root=tmp_path/'cache')
    n = len(before)
    assert [(e.kind,e.start_ms,e.end_ms,e.frame_count) for e in result.events if e.kind!='black'] == [
        ('flash',result.pts_ms[n],result.pts_ms[n+1],1)]
    assert [e.frame_count for e in result.events if e.kind=='black'] == ([6] if BLACK in before+after else [])
