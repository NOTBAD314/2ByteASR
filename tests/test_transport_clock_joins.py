"""Real MPEG-TS joins: offsets belong to a corroborated clock reset, never to a single stream."""
from pathlib import Path
import subprocess

import av
import pytest

from twobyteasr.media.transport_clock import continuous_source
from twobyteasr.system.platform_media import ffmpeg_tool


def make_segment(path, video_start=0., audio_start=0., video_duration=2., audio_duration=2.):
    # MPEG audio has 24 ms frames. Leave codec preroll in the measured clock.
    subprocess.run([
        str(ffmpeg_tool()), '-nostdin', '-loglevel', 'error', '-y',
        '-f','lavfi','-i',f'testsrc2=size=128x72:rate=50:duration={video_duration}',
        '-f','lavfi','-i',f'sine=frequency=440:sample_rate=48000:duration={audio_duration}',
        '-vf',f'setpts=PTS+{video_start}/TB','-af',f'asetpts=PTS+{audio_start}/TB',
        '-fps_mode','passthrough','-c:v','libx264','-threads','1','-preset','ultrafast','-bf','0',
        '-c:a','mp2','-muxdelay','0','-mpegts_copyts','1','-avoid_negative_ts','disabled',str(path),
    ], capture_output=True, check=True, timeout=12)


def clocks(path):
    spans, prev, resets = {}, {}, {}
    with av.open(str(path)) as src:
        for pkt in src.demux():
            k=pkt.stream.type
            if pkt.dts is None or pkt.pts is None or k not in ('audio','video'):
                continue
            dts=float(pkt.dts*pkt.time_base)
            if k in prev and dts<prev[k]:
                resets.setdefault(k,[]).append(prev[k]-dts)
            prev[k]=dts
            lo=float(pkt.pts*pkt.time_base)
            hi=float((pkt.pts+max(pkt.duration or 0,1))*pkt.time_base)
            a,b=spans.get(k,(lo,hi))
            spans[k]=(min(a,lo),max(b,hi))
    zero=min(a for a,b in spans.values())
    return {k:(round(a-zero,5), round(b-zero,5)) for k,(a,b) in spans.items()}, resets


@pytest.mark.parametrize('case,n,overlap', [
    ('single',1,0), ('global',2,0), ('global',3,0),
    ('audio-only',2,.028), ('audio-only',2,.10), ('audio-only',2,.208),
    ('video-only',2,1.00),
])
def test_remux_only_at_shared_av_joins(tmp_path,case,n,overlap):
    piece=tmp_path/'part.ts'
    make_segment(piece)
    joined=tmp_path/'recording.ts'
    if case=='global' or case=='single':
        joined.write_bytes(piece.read_bytes()*n)
    else:
        second=tmp_path/'part2.ts'
        v = 2-overlap if case=='video-only' else 2.
        a = 2-overlap if case=='audio-only' else 2.
        make_segment(second,v,a,4-v,4-a)
        joined.write_bytes(piece.read_bytes()+second.read_bytes())
    original,jumps=clocks(joined)
    if case.endswith('only'):
        assert set(jumps)=={case.split('-')[0]}, jumps
    repaired=continuous_source(joined,tmp_path/'cache')
    result,_=clocks(repaired)
    print(case,n,overlap,'input',original,'output',result,'jumps',jumps)
    assert bool(repaired!=joined) == (case=='global'), (original,result,jumps)
    for stream,(start,end) in result.items():
        assert abs(start-original[stream][0])<=.04
        want_end = (original[stream][1] + (n-1)*max(b for a,b in original.values())
                    if case=='global' else original[stream][1])
        assert abs(end-want_end)<=.04,(stream,result,want_end)
    assert max(abs(result['audio'][i]-result['video'][i]) for i in (0,1))<=.04


def test_independent_resets_at_different_joins_are_not_a_global_restart(tmp_path):
    source=tmp_path/'apart.ts'
    with source.open('wb') as output:
        for i,(v,a) in enumerate([(0,0),(2,0),(0,2)]):
            part=tmp_path/f'{i}.ts'
            make_segment(part,v,a)
            output.write(part.read_bytes())
    assert set(clocks(source)[1])=={'audio','video'}
    assert continuous_source(source,tmp_path/'cache')==source


def test_previous_uncorroborated_cached_copy_is_not_reused(tmp_path):
    import hashlib
    import json
    src=tmp_path/'single.ts'
    make_segment(src)
    stat=src.stat()
    old_key=hashlib.sha256(json.dumps((str(src),stat.st_size,stat.st_mtime_ns)).encode()).hexdigest()
    bad=tmp_path/'cache'/old_key[:2]/old_key/'continuous.ts'
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b'old')
    assert continuous_source(src,tmp_path/'cache')==src
