"""Speaker identity, retained dependencies, and realistic competing evidence."""
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio.highlight_links import event_trace, source_ranges
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights


def local(tmp_path,rows):
    p=SubtitleProject(media=StudioMedia(str(tmp_path/"missing.mkv"),duration_ms=rows[-1][0]+3200),
                      speakers=[StudioSpeaker(c,c) for c in "ABC"],
                      cues=[StudioCue(str(i),a,a+1850,t,s) for i,(a,s,t) in enumerate(rows)])
    p.validate()
    out=analyze_highlights(p,mode="local",runtime_settings={})
    return [c for c in out["candidates"] if c.clip_range]


def test_speaker_pronouns_cannot_turn_an_agreement_into_a_role_swap(tmp_path):
    same=[(0,"A","今天我负责保护你。"),(2300,"A","现在你负责保护我。"),(4520,"B","这个安排不对呀。")]
    assert len(local(tmp_path,same))==1
    agreement=[same[0],(2300,"B","现在你负责保护我。"),(4520,"A","好的，我们先出发。")]
    assert not local(tmp_path,agreement)


def test_keep_the_question_needed_to_understand_the_remote_commitment(tmp_path):
    rows=[(1200,"A","谁拿到金牌要做什么？"),(3300,"B","说好了，拿到金牌就请客。"),
          (20100,"A","我再看一眼地图。"),(282400,"C","还记得刚才的金牌吗？"),
          (284560,"B","结果金牌被我拿到了。"),(286880,"A","走，我来挑餐厅。")]
    clips=local(tmp_path,rows)
    linked=[c for c in clips if len(source_ranges(c))==2]
    assert len(linked)==1
    assert source_ranges(linked[0])==((1200,5150),(282400,288730))
    assert [r['text'] for r in linked[0].evidence if r.get('kind')=='subtitle']==[r[-1] for r in rows if r[0]!=20100]
    assert linked[0].key_moment_ms==284560


def test_ambiguous_repeated_promises_and_recycled_turns(tmp_path):
    rows=[(1200,"A","如果制服破了就得赔钱。"),
          (23200,"A","如果制服破了就得赔钱。"),
          (299500,"C","还记得那件制服吗？"),
          (301600,"B","结果制服真的破了。"),(303800,"A","这下钱包空了。")]
    assert not any(len(source_ranges(c))==2 for c in local(tmp_path,rows))


def test_new_term_does_not_join_an_older_negated_instruction(tmp_path):
    rows=[(0,"A","没有说过丢了车钥匙就要请客。"),
          (146000,"B","还记得那把车钥匙吗？"),
          (148000,"A","原来车钥匙在座椅底下。"),(150000,"C","就知道是这样。")]
    assert not any(len(source_ranges(c))==2 for c in local(tmp_path,rows))


def test_unrelated_distant_verdict_does_not_invent_a_return(tmp_path):
    rows=[(1200,"A","等下我一定要去把车修好。"),
          (146000,"C","今天的比赛终于结束了。"),(148000,"B","辛苦了。")]
    assert not any(len(source_ranges(c))==2 for c in local(tmp_path,rows))


def test_timeline_chapter_projection_of_applied_auto_plan_is_read_only(tmp_path):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of,store_sequence
    from twobyteasr.studio.highlight_story import arrange, timeline_chapters
    from twobyteasr.studio.highlight_drafts import confirm
    p=SubtitleProject(media=StudioMedia(str(tmp_path/"missing.mkv"),duration_ms=500000),
                      speakers=[StudioSpeaker(c,c) for c in "ABC"],
                      cues=[StudioCue(str(i),a,a+1850,t,s) for i,(a,s,t) in enumerate([
                          (500,"A","如果蛋糕被偷了，必须做一份更大的。"),
                          (65000,"B","我以为外面是海。"),(67100,"C","结果是蓝色的墙。"),
                          (69250,"B","怪不得浪都不动。"),
                          (315000,"C","还记得之前的蛋糕吗？"),
                          (317300,"A","结果蛋糕被我偷吃了。"),(319500,"C","那就再做一层吧。")])])
    p.validate()
    seq=sequence_of(p)
    seq.clip_candidates=analyze_highlights(p,mode="local",runtime_settings={})["candidates"]
    store_sequence(p,seq)
    assert len(seq.clip_candidates)==2
    plan=arrange(p,suggestions=list(seq.clip_candidates))
    assert len(plan.beats)==3
    stack=QUndoStack()
    stack.push(generate_edit_command(p,candidates=confirm(plan).candidates()))
    assert all(c.status=="suggested" for c in sequence_of(p).clip_candidates)
    chapters=timeline_chapters(p)
    assert len(chapters)==2 and chapters[0]["start_ms"]==0
    assert chapters[0]["end_ms"]==chapters[1]["start_ms"]
    assert chapters[1]["end_ms"]==plan.duration_ms
    assert all(c.status=="suggested" for c in sequence_of(p).clip_candidates)
    stack.undo()
    assert sequence_of(p).is_identity()


def test_a_captioned_laugh_can_end_a_link_but_cannot_start_one(tmp_path):
    setup=(1000,"A","谁找到灯笼就要上台唱歌。")
    ending=[(293000,"B","结果灯笼藏在我怀里！"),(295100,"A","哈哈哈哈！")]
    assert not [c for c in local(tmp_path,ending) if len(source_ranges(c))>1]
    linked=[c for c in local(tmp_path,[setup,*ending]) if len(source_ranges(c))>1]
    assert len(linked)==1
    assert source_ranges(linked[0])==((1000,2850),(293000,296950))
    assert linked[0].key_moment_ms==293000
    # Written "haha" is not a detected sound event.
    assert not event_trace(linked[0])["weights"]["laughter"]


def test_exact_replay_is_one_suggestion_while_a_different_response_survives(tmp_path):
    sentences = ("我以为面包店要开门了。","结果老板也在排队。","原来他也没钥匙。")
    rows = []
    for i,start in enumerate((1200,87200,218000)):
        for n,line in enumerate(sentences):
            text = "队首的人就是开锁师傅。" if i==2 and n==2 else line
            rows.append((start+2200*n,"ABC"[n],text))
    picked=local(tmp_path,rows)
    assert [c.key_moment_ms for c in picked]==[3400,220200]
