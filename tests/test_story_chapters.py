"""A film clock is the composed timeline. Source seconds are never the description clock."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from tests.story_fixture import BUDGET, intervals, source
from twobyteasr.exports.output_collection import Collection
from twobyteasr.exports.output_delivery import length_ms, ranges
from twobyteasr.exports import story_chapters as chapters
from twobyteasr.studio import highlight_story
from twobyteasr.timeline.studio_edit_sequence import sequence_of, projected_cues


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def book_for(tmp_path, mode="event"):
    p = source(tmp_path/"source.mkv")
    book = Collection(p, tmp_path/"story.outputs.json")
    key = book.accept_story(highlight_story.arrange(p, mode=mode, target_ms=BUDGET))
    return book, key, p


def test_each_film_final_clock_one_history_and_reopen(app, tmp_path):
    p = source(tmp_path/"source.mkv")
    sidecar = tmp_path/"films.outputs.json"
    book = Collection(p, sidecar)
    saved = {}
    for mode, starts in [
        ("time", [0, 3601000, 3605000, 3609000, 3613000, 3615000, 3619000]),
        ("event", [0, 3601000, 3613000]),
        ("target", [0, 3601000]),
    ]:
        plan = highlight_story.arrange(p, mode=mode, target_ms=BUDGET)
        key = book.accept_story(plan)
        cut = book.compose(key)
        actual = sequence_of(cut).segments
        assert [(s.source_in_ms,s.source_out_ms) for s in actual] == [c.clip_range for c in plan.candidates()]
        rows = chapters.outline(book, key)
        assert [r["start_ms"] for r in rows] == starts
        assert [r["end_ms"] for r in rows] == starts[1:]+[plan.duration_ms]
        assert length_ms(book.settings(key)) == actual[-1].timeline_out_ms == plan.duration_ms
        assert len({r["id"] for r in rows}) == len(rows)
        name = f"我的 {mode} 标题"
        chapters.edit(book, "rename", 1, name)
        chapters.edit(book, "lock", 1)
        assert chapters.outline(book, key)[1]["locked"]
        original = book.settings(key)
        with pytest.raises(ValueError):
            chapters.edit(book, "rename", 1, "覆盖")
        with pytest.raises(ValueError):
            chapters.edit(book, "split", 1, 3601500)
        with pytest.raises(ValueError):
            chapters.edit(book, "merge", 1, 0)
        assert book.settings(key)==original
        book.undo()
        assert not chapters.outline(book,key)[1]["locked"]
        book.redo()
        saved[key] = chapters.outline(book,key)
        text = chapters.plain_text(saved[key])
        assert text.splitlines()[0].startswith("00:00 ")
        assert text.splitlines()[1] == "01:00:01 "+name
    assert len(book.ids)==3
    assert sequence_of(p).is_identity()
    again = Collection(p, sidecar)
    for key in again.ids:
        again.switch(key)
        assert chapters.outline(again, key) == saved[key]
        assert chapters.outline(again,key)[1]["manual"]
        assert chapters.outline(again,key)[1]["locked"]


def test_split_merge_speed_delete_reorder_lock_no_title_drift(app,tmp_path):
    book, key, p = book_for(tmp_path)
    def rows():
        return chapters.outline(book, key)
    chapters.edit(book, "rename", 1, "第 92 章")  # user title resembles generated title
    chapters.edit(book, "split", 1, 3601750)
    assert rows()[1]["title"]=="第 92 章"
    assert rows()[2]["start_ms"]==3601750
    chapters.edit(book, "speed", 1, 1.5)
    assert rows()[2]["start_ms"]==3601500
    assert rows()[-1]["start_ms"]==3612333
    seq=sequence_of(book.compose(key))
    assert seq.segments[1].duration_ms==1333
    assert seq.timeline_duration_ms==length_ms(book.settings(key))
    assert abs(book.compose(key).video_tracks[0].clips[1].playback_rate - 1.5)<.001
    chapters.edit(book, "merge", 2, 1)
    assert len(rows())==3 and rows()[1]["title"]=="第 92 章"
    chapters.edit(book, "lock", 1)
    # Drop the original opening, and put the bridge before the door.
    old = ranges(book.settings(key))
    new = old[7:]+old[1:7]
    with pytest.raises(ValueError, match="钉选"):
        book.edit(start=new[0][0],end=new[0][1],more=new[1:],cover=new[0][0])
    chapters.edit(book, "pin", 0)  # author unpins the opening before deleting it
    book.edit(start=new[0][0],end=new[0][1],more=new[1:],cover=new[0][0])
    assert [r["start_ms"] for r in rows()]==[0,12000]
    assert rows()[1]["title"]=="第 92 章" and rows()[1]["locked"]
    assert sequence_of(book.compose(key)).segments[6].duration_ms==1333
    assert length_ms(book.settings(key))==23333
    before = book.path.read_bytes()
    with pytest.raises(ValueError):
        book.edit(more=new[1:6])
    assert book.path.read_bytes()==before
    book.undo()
    assert rows()[1]["start_ms"]==3601000 and rows()[1]["title"]=="第 92 章"
    book.redo()
    assert chapters.outline(Collection(p, book.path), key)==rows()


def test_previous_sidecar_is_opt_in_repeated_ranges_keep_identity(app,tmp_path):
    p=source(tmp_path/"source.mkv",long=False)
    book=Collection(p,tmp_path/"legacy.outputs.json")
    key=book.accept_ranges([(1000,3000),(3000,5000),(1000,3000)])
    assert "story" not in book.settings(key)
    raw=book.path.read_bytes()
    assert [r["start_ms"] for r in chapters.outline(book,key)]==[0,2000,4000]
    assert book.path.read_bytes()==raw
    chapters.edit(book,"rename",0,"首次")
    chapters.edit(book,"rename",2,"第二次")
    book.edit(_part_order=[2,1,0])
    titles=[r["title"] for r in chapters.outline(book,key)]
    assert titles[0]=="第二次" and titles[2]=="首次"
    with pytest.raises(ValueError):
        book.edit(_part_order=[1,1,2])
    with pytest.raises(ValueError):
        book.edit(more=[[3000,5000]])
    book.undo()
    assert chapters.outline(book,key)[0]["title"]=="首次"


def test_bounds_conflict_and_atomic_recovery(app,tmp_path):
    book,key,p=book_for(tmp_path)
    other=Collection(p,book.path)
    before=other.settings(key)
    chapters.edit(book,"rename",1,"我保留的门")
    committed=book.path.read_bytes()
    with pytest.raises(RuntimeError):
        chapters.edit(other,"rename",1,"过期窗口")
    assert other.settings(key)==before
    for op,i,v in [("rename",1," \n"),("speed",0,0),("speed",1,float("nan")),
                   ("split",1,3601001),("split",1,500),("merge",0,2),("lock",-1,None)]:
        with pytest.raises(ValueError):
            chapters.edit(book, op, i, v)
    assert book.path.read_bytes()==committed
    data=json.loads(committed)
    data["films"][key]["now"]["story"]["parts"].pop()
    path=tmp_path/"bad.outputs.json"
    path.write_text(json.dumps(data),"utf8")
    with pytest.raises(ValueError):
        Collection(p,path)
    assert sequence_of(p).is_identity()


def test_description_clock_floors_only_once():
    assert chapters.plain_text([
        dict(start_ms=0,title="  开\n 始  "),dict(start_ms=3599999,title="差一毫秒"),
        dict(start_ms=3600000,title="刚满一小时"),dict(start_ms=360000000,title="一百小时")
    ])=="00:00 开 始\n59:59 差一毫秒\n01:00:00 刚满一小时\n100:00:00 一百小时"
    # Keep every manual title even when two chapter starts share a displayed second.
    assert chapters.plain_text([dict(start_ms=0,title="甲"),dict(start_ms=500,title="乙")])=="00:00 甲\n00:00 乙"


def test_two_manual_titles_merge_requires_explicit_choice(app,tmp_path):
    book,key,_=book_for(tmp_path)
    chapters.edit(book,"rename",1,"第 92 章")
    chapters.edit(book,"rename",2,"吊桥")
    before=book.settings(key)
    with pytest.raises(ValueError):
        chapters.edit(book,"merge",2,1)
    assert book.settings(key)==before
    chapters.edit(book,"rename",2,"第 92 章")
    chapters.edit(book,"merge",2,1)
    assert len(chapters.outline(book,key))==2
    assert chapters.outline(book,key)[1]["title"]=="第 92 章"


def test_corrected_cue_and_audio_follow_speed(app,tmp_path):
    from twobyteasr.projects.studio_project import MediaAsset, AudioClip, AudioTrack
    p=source(tmp_path/"recording.mkv",long=False)
    p.media_pool.append(MediaAsset("bgm",str(tmp_path/"bed.wav"),duration_ms=24000,
                                   audio_metadata={"has_audio":True}))
    p.audio_tracks.append(AudioTrack("B","BGM",[AudioClip("sound","bgm",500,5500,2500,7500,gain_db=-7)]))
    book=Collection(p,tmp_path/"mixed.outputs.json")
    key=book.accept_ranges([(3000,5000),(1000,3000)])
    book.correct("line-g0","保留本片的手改字")
    chapters.edit(book,"speed",0,2.)
    chapters.edit(book,"speed",1,.5)
    cut=book.compose(key)
    mapped=next(t for t in cut.audio_tracks if t.id=="B").clips
    assert [(c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms) for c in mapped]==[
        (1000,3000,0,1000),(500,1000,4000,5000)]
    assert [(c.playback_rate,c.gain_db) for c in mapped]==[(2.,-7),(.5,-7)]
    cue=next(c for c in projected_cues(cut) if c.text=="保留本片的手改字")
    assert (cue.start_ms,cue.end_ms)==(100,750)
    assert not any(c.text=="保留本片的手改字" for c in p.cues)
    assert length_ms(book.settings(key))==5000


def test_visual_chapter_bar_is_explicit_and_film_local(app,tmp_path):
    book,key,p=book_for(tmp_path)
    original=deepcopy(p.studio_state.get("chapter_bar"))
    assert book.compose(key).studio_state.get("chapter_bar")==original
    chapters.edit(book,"rename",1,"蓝门回放")
    chapters.edit(book,"speed",1,2.)
    chapters.edit(book,"bar",value=True)
    actual=book.compose(key).studio_state["chapter_bar"]
    assert actual["enabled"]
    assert actual["chapters"][1]["title"]=="蓝门回放"
    assert actual["chapters"][-1]["start_ms"]==3612000
    assert p.studio_state.get("chapter_bar")==original
    again=Collection(p,book.path)
    assert again.compose(key).studio_state["chapter_bar"]==actual
    again.undo()
    assert again.compose(key).studio_state.get("chapter_bar")==original
