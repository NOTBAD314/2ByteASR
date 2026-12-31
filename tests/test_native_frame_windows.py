from fractions import Fraction

from twobyteasr.exports.foreground_ass import guarded_ass
from twobyteasr.exports.parallel_video_export import effect_partitions
from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.timeline.object_masks import ObjectMask, Shape
from dataclasses import replace


def test_rectangular_guard_limits_only_the_intersection_and_preserves_source(tmp_path):
    original = tmp_path/'source.ass'
    events = ('[Script Info]\nPlayResX: 1920\nPlayResY: 1080\n[Events]\n'
              'Format: Start, End, Effect, Text\nDialogue: 0:00:03.00,0:00:12.00,,line, with comma\n')
    original.write_bytes(events.encode())
    mask = replace(ObjectMask.new(4000,Shape.box('rect',(.25,.25,.75,.75)),8000),use='foreground')
    spec = dict(width=1920,height=1080,offset=Fraction(-1),mask=mask.to_dict())
    target = guarded_ass(original,tmp_path,spec)
    from pathlib import Path
    dialogue = [line for line in Path(target).read_text().splitlines() if line.startswith('Dialogue:')]
    assert dialogue == ['Dialogue: 0:00:03.00,0:00:05.00,,line, with comma',
        r'Dialogue: 0:00:05.00,0:00:09.00,,{\iclip(480,270,1440,810)}line, with comma',
        'Dialogue: 0:00:09.00,0:00:12.00,,line, with comma']
    assert original.read_bytes() == events.encode()
    original.write_text(events.replace('line, with comma',r'{\fad(300,0)}animated'))
    assert guarded_ass(original,tmp_path,spec) is None


def test_segment_edges_preserve_half_open_mask_with_nonzero_in():
    job = RenderJob('v','','out.mp4',start_seconds=18,duration_seconds=10,
                    export_context={'native_windows':{'mask':{'start_ms':20000,'end_ms':25000},'offset':0}})
    assert effect_partitions(job,Fraction(60),3) == [(0,120),(120,420),(420,600)]
    job.export_context['native_windows']['mask'] = dict(start_ms=20001,end_ms=20002)
    parts=effect_partitions(job,Fraction(60),4)
    assert [frame for a,b in parts for frame in range(a,b)] == list(range(600))


def test_diagnostic_disable_keeps_existing_renderer():
    from twobyteasr.exports.native_frame_windows import candidate
    job=RenderJob('input.mp4','','out.mp4',duration_seconds=2,export_context={'native_windows_disabled':True})
    assert candidate(job,{},'unused') is None


def test_constant_average_is_not_proof_of_regular_presentation(tmp_path):
    import struct
    from twobyteasr.exports.mp4_frame_clock import regular_video_samples
    def box(kind, payload):
        return struct.pack('>I4s',len(payload)+8,kind)+payload
    def movie(offsets):
        stts=box(b'stts',struct.pack('>IIII',0,1,4,256))
        ctts=box(b'ctts',struct.pack('>II',0,len(offsets))+b''.join(
            struct.pack('>II',length,delta) for length,delta in offsets))
        stbl=box(b'minf',box(b'stbl',stts+ctts))
        mdhd=box(b'mdhd',struct.pack('>IIII',0,0,0,15360))
        hdlr=box(b'hdlr',bytes(8)+b'vide')
        return box(b'moov',box(b'trak',box(b'mdia',mdhd+hdlr+stbl)))
    p=tmp_path/'samples.mp4'
    p.write_bytes(movie([(4,0)]))
    assert regular_video_samples(p,p.stat().st_size,60,4)
    p.write_bytes(movie([(2,256),(2,0)]))
    assert not regular_video_samples(p,p.stat().st_size,60,4)


def test_segment_caption_time_enters_next_event_at_exact_centisecond():
    from twobyteasr.exports.native_frame_windows import _caption_clock
    # The third sample in this segment is at the 1.25 second event boundary.
    # The previous float expression truncated 13/12 to a tick below its grid.
    # One tick of this time base past the exact 13/12 s, so that libass's truncation cannot fall below an edge.
    assert _caption_clock(Fraction(13,12),Fraction(12)) == 'settb=1/1000008,setpts=N*83334+1083343'
