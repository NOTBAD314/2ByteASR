import pytest
from PySide6.QtWidgets import QApplication
from twobyteasr.exports.output_collection import Collection
from twobyteasr.exports.output_collection_ui import OutputPanel
from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,AudioTrack,AudioClip,MediaAsset
from twobyteasr.exports.output_segments import format_ms,parse_ms


def test_long_time():
    for t in (0, 3600000, 3600100, 86400001):
        assert parse_ms(format_ms(t)) == t
    assert format_ms(3600100) == '60:00.100'
    with pytest.raises(ValueError):
        parse_ms("02:60.000")


def test_visual_order_and_undo(tmp_path):
    app=QApplication.instance() or QApplication([])
    project=SubtitleProject(StudioMedia("long.mp4",duration_ms=21600000,width=320,height=180))
    book=Collection(project,tmp_path/"long.outputs.json")
    key=book.accept_ranges([(3599700,3600300),(5000,6000)])
    panel=OutputPanel(book,"ffmpeg",tmp_path,None)
    ed=panel.more
    assert "60:00.300" in ed.list.item(0).text()
    ed.actions["下移"].click()
    assert ed.rows[0]==[5000,6000]
    ed.actions["上移"].click()
    ed.actions["删除段"].click()
    ed.a.setValue(21000000)
    ed.b.setValue(21001200)
    ed.actions["新增段"].click()
    ed.b.setValue(21001400)
    ed.actions["修改"].click()
    panel.buttons["应用设置"].click()
    assert book.settings(key)["more"]==[[21000000,21001400]]
    assert book.settings(key)["cover"]==5000
    book.undo()
    assert book.settings(key)["start"]==3599700
    book.accept_ranges([(i*1000,i*1000+500) for i in range(200)],True)
    with pytest.raises(ValueError):
        book.accept_ranges([(120,160)], True)
    assert len(book.settings(key)["more"])==201
    panel.close()


def test_projected_music_offsets_and_layout(tmp_path):
    app=QApplication.instance() or QApplication([])
    p=SubtitleProject(StudioMedia(str(tmp_path/"v.mp4"),duration_ms=6000,width=320,height=180))
    p.validate()
    p.media_pool.append(MediaAsset("m",str(tmp_path/"b.wav"),duration_ms=6000))
    p.audio_tracks.append(AudioTrack("B","BGM",[AudioClip("b","m",500,4500,1000,5000,gain_db=-7)]))
    book=Collection(p,tmp_path/"v.outputs.json")
    key=book.accept_ranges([(4000,5500),(0,2000),(4000,5500)])
    book.edit(width=180,height=320,layout="fit")
    cut=book.compose(key)
    assert cut.studio_state["portrait_canvas"]["ratio"]=="9:16"
    clips=next(t.clips for t in cut.audio_tracks if t.id=="B")
    assert [(c.source_in_ms,c.source_out_ms,c.timeline_in_ms) for c in clips]==[
            (3500,4500,0),(500,1500,2500),(3500,4500,3500)]
    assert all(c.gain_db==-7 for c in clips)
    with pytest.raises(ValueError):
        book.edit(layout="dual")
    assert p.media.width==320
