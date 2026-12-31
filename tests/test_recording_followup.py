"""A number in an independent reaction should not reclassify the entire exchange."""
import pytest
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights
from twobyteasr.studio.highlight_links import event_trace,source_ranges
from twobyteasr.projects.studio_project import StudioCue,StudioMedia,StudioSpeaker,SubtitleProject


def shortlist(tmp_path,first,second,reply,*,prior=None):
    cues=[(410000,"A",first),(412300,"B",second),(414650,"C",reply)]
    if prior:
        cues=[(1800,"C",prior),*[(11000+i*3600,"B","先沿着山路走。") for i in range(75)],*cues]
    p=SubtitleProject(media=StudioMedia(str(tmp_path/"none.mkv"),duration_ms=431000),
        speakers=[StudioSpeaker(x,x) for x in "ABC"],
        cues=[StudioCue(str(n),at,at+1780,s,who) for n,(at,who,s) in enumerate(cues)])
    p.validate()
    return [r for r in analyze_highlights(p,mode="local",runtime_settings={})["candidates"] if r.clip_range]


@pytest.mark.parametrize("reply",[
    "她把拖把也叫上台了。","她把三個拖把也叫上台了。",
    "拖把也要交一份入场费。","他们请拖把返场两次。","拖把独唱到七点。"])
def test_count_after_the_consequence_does_not_erase_it(tmp_path,reply):
    row,=shortlist(tmp_path,"我以为大家在等歌手。","原来在等清洁工开演唱会。",reply)
    assert row.key_moment_ms==412300
    assert row.clip_range==(410000,416430)
    assert row.evidence[-1]["text"]==reply and row.evidence[-1]["role"]=="反应"


@pytest.mark.parametrize("a,b,c",[
    ("我以为今天要买九份。","结果买五份。","我再检查一遍。"),
    ("我記得表格在上面。","結果在下面。","我重新填一次。"),
    ("我以为列车七点发车。","结果六点半就发车。","我再核对一下。"),
    ("我以为要寄到旧地址。","结果要寄到新地址。","先把标签贴好。"),
    ("我以为今天已经交付。","结果晚了一天。","我改一下表格。")])
def test_actual_factual_changes_still_abstain(tmp_path,a,b,c):
    assert not shortlist(tmp_path,a,b,c)


def test_question_then_reaction_count_keeps_distant_source(tmp_path):
    cases=[]
    for answer in ("他每天都这样喝水。","他每天都要喝七次水。"):
        rows=shortlist(tmp_path,"喷泉关掉了。","怎么连广场都渴得冒烟？",answer,
                       prior="我保证喷泉能让大家消暑。")
        c,=[r for r in rows if len(source_ranges(r))==2]
        assert event_trace(c)["speaker_turns"] and c.evidence[-1]["text"]==answer
        cases.append(source_ranges(c))
    assert cases==[((1800,3580),(410000,416430))]*2


@pytest.mark.parametrize("title",["原片标题","「原片标题」"])
def test_pending_memory_title_uses_one_pair_of_quotes(tmp_path,monkeypatch,title):
    from PySide6.QtWidgets import QApplication,QWidget
    from twobyteasr.glossary.creator_memory import CreatorMemory,Choice
    from twobyteasr.studio import creator_review
    app=QApplication.instance() or QApplication([])
    db=CreatorMemory(tmp_path)
    monkeypatch.setattr(creator_review,"storage",lambda:db)
    db.set_enabled(True)
    p=SubtitleProject(project_id="owner",media=StudioMedia(str(tmp_path/"preview.mkv"),duration_ms=4000))
    owner=QWidget()
    owner._project=p
    owner._taste_offer=({"title":title},)
    owner.pending_taste=lambda:Choice("highlight","story","dislike",p.project_id,"test-readonly")
    dialog=creator_review.CreatorReview(owner,p,None,"highlight")
    try:
        assert dialog.source.text()=="「原片标题」 · 已忽略，请选择原因"
        assert owner._taste_offer[0]["title"]==title
        assert not dialog.remember.isEnabled() and not db.inventory()
    finally:
        dialog.close()
        owner.close()
        owner.deleteLater()
        app.processEvents()
