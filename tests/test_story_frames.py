"""Exact PTS and fallback, independently checked by sequential VFR decoding."""
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

import av
import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from tests.story_fixture import BUDGET, source, write_vfr
from twobyteasr.cover import cover_frame_picker as picker
from twobyteasr.exports.output_collection import Collection
from twobyteasr.exports import story_chapters as chapters
from twobyteasr.studio import highlight_story
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def signature(image):
    return sha256(image.convert("RGB").tobytes()).hexdigest()


@pytest.fixture(scope="module")
def footage(tmp_path_factory):
    root=tmp_path_factory.mktemp("vfr")
    filename=root/"silent.mkv"
    labels=dict(write_vfr(filename))
    with av.open(str(filename)) as container:
        stream=container.streams.video[0]
        assert not container.streams.audio
        tick=stream.time_base
        origin=stream.start_time or 0
        images={frame.pts:signature(frame.to_image()) for frame in container.decode(stream)}
    assert len(set(np.diff(sorted(images))))>3
    return filename,labels,tick,origin,images


@pytest.mark.parametrize("mode",["time","event","target"])
def test_exact_frames_edges_and_manual_selection(footage, tmp_path, mode):
    app=QApplication.instance() or QApplication([])
    filename,labels,tick,origin,images=footage
    p=source(filename)
    book=Collection(p,tmp_path/"story.outputs.json")
    plan=highlight_story.arrange(p, mode=mode, target_ms=BUDGET)
    key=book.accept_story(plan)
    chapters.edit(book,"speed",1,1.5)
    segments=sequence_of(book.compose(key)).segments
    windows=chapters.frame_windows(book,key)
    assert len(windows)==len(segments)
    result=picker.event_frames(filename,windows)
    assert 3<=len(result)<=6
    assert len({frame.pts for frame in result})==len(result)
    assert len({images[frame.pts] for frame in result})==len(result)
    assert len({frame.event for frame in result})>=2
    for frame in result:
        ms=(frame.pts-origin)*tick*1000
        assert ms==frame.source_ms and labels[ms]=="moving"
        assert signature(picker.full_frame(filename,frame.pts))==images[frame.pts]
        segment=segments[frame.index]
        assert segment.source_in_ms<=ms<segment.source_out_ms
        expected=segment.timeline_in_ms+int((ms-segment.source_in_ms)*segment.duration_ms/segment.source_duration_ms)
        assert frame.timeline_ms==expected
        assert set(frame.signals)>={"sharpness","exposure","detail","space","distance"}
        assert frame.safe_side and frame.event
    # Both edges must come from the half-open source intervals. Never convert nominal FPS to a PTS.
    times={(pts-origin)*tick*1000:pts for pts in images}
    for seg in segments:
        valid=[ms for ms in times if seg.source_in_ms<=ms<seg.source_out_ms]
        assert valid
        for stamp in (min(valid),max(valid)):
            pts=times[stamp]
            assert signature(picker.full_frame(filename,pts))==images[pts]
    view=picker.FramePicker(filename,result)
    view.strip.setCurrentRow(len(result)-1)
    assert view.current is result[-1]
    assert "表情" in view.caption.text() and "标题" in view.caption.text()
    document=picker.event_document(filename,view.current,project_id=p.project_id,film_id=key)
    assert document.source["pts"]==result[-1].pts
    assert document.source["milliseconds"]==result[-1].source_ms
    assert document.source["film_id"]==key
    assert document.background_id and (document.width,document.height)==(320,180)
    assert app and sequence_of(p).is_identity()
    view.close()


def test_black_freeze_no_fill_shortfall_and_changed_source(footage,tmp_path):
    import shutil
    original,labels,tick,origin,images=footage
    path=tmp_path/"copy.mkv"
    shutil.copyfile(original,path)
    book=Collection(source(path),tmp_path/"pick.outputs.json")
    key=book.accept_ranges([(0,900),(3610100,3611800)])
    assert picker.event_frames(path,chapters.frame_windows(book,key))==[]
    key=book.accept_ranges([(3602000,3604000)])
    rows=picker.event_frames(path,chapters.frame_windows(book,key))
    assert rows and len(rows)<=6
    path.write_bytes(b"not the same recording")
    with pytest.raises(ValueError):
        picker.event_document(path,rows[0],project_id="old",film_id=key)


def test_classic_picker_is_unchanged(footage):
    app=QApplication.instance() or QApplication([])
    path=footage[0]
    old=picker.sample_frames(path,count=4)
    view=picker.FramePicker(path,old)
    assert "清晰度" in view.caption.text()
    assert "表情" not in view.caption.text()
    assert view.current.score==max(x.score for x in old)
    view.close()
    assert app



def test_fractional_pts_never_seeks_the_previous_frame():
    # 90 kHz clock, nonuniform spacing, with a 1/3 ms boundary between two samples.
    ticks = (0, 3003, 8010, 11011, 13814, 18001)
    stamps = [Fraction(n, 90) for n in ticks]
    for n, stamp in enumerate(stamps[:-1]):
        hit = picker._seek_millisecond(stamp, 200, stamps[n+1])
        assert stamp <= hit < stamps[n+1]
        assert max(pts for pts in stamps if pts<=hit)==stamp
    assert picker._seek_millisecond(Fraction(99_999,1000),100,101) is None
    assert picker._seek_millisecond(Fraction(2001,1000),10,Fraction(2003,1000)) is None


def test_transition_and_duplicate_exclusions_are_independent_of_black_threshold():
    from twobyteasr.cover.cover_event_signals import measure
    pixels=np.indices((120,200)).sum(axis=0)
    a=np.where(pixels%21<10,55,150).astype(np.uint8)
    before=Image.fromarray(a)
    after=Image.fromarray((a+50).astype(np.uint8))
    blend=Image.blend(before,after,.5)
    score=picker.sharpness_score(blend)
    assert score>10 and np.asarray(blend).mean()>50
    assert measure(before,blend,after,score) is None
    assert measure(before,before,before,score) is None
