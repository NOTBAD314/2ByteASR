"""Many cuts at once give what cut after cut gives, without costing cuts times captions."""
import copy
import marshal
import random
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
from twobyteasr.timeline.caption_interval_tree import _walk
from twobyteasr.timeline.caption_revision import CaptionRevision, editable
from twobyteasr.timeline.studio_caption_timeline import CLOCK, KEY, ensure_independent_captions, shift_caption
from twobyteasr.timeline import caption_moves, caption_revision
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of

WORDS = 'term_word_overrides'


def build(independent=True):
    p=SubtitleProject(StudioMedia("test.mp4",duration_ms=81000),
        cues=[StudioCue(str(i),i*1000,i*1000+850,"词语",speaker_id="A" if i%2 else "B",
                        evidence_refs=[str(i)]) for i in range(80)])
    p.asr_evidence={str(i):{"words":[{"text":"词","start_ms":i*1000,"end_ms":i*1000+350},
                                   {"text":"语","start_ms":i*1000+450,"end_ms":i*1000+800}]}
                    for i in range(80)}
    p.validate()
    if independent:
        ensure_independent_captions(p)
    p.video_tracks[0].locked=False
    sequence_of(p).video_track_locked=False
    return p


def damage(p):
    """Captions whose words cannot simply be carried along: each kind keeps its own rule."""
    rows=p.studio_state[KEY]["instances"]
    rows["79"]["words"][0]["evidence_ref"]="missing"        # found again in the evidence, but later
    rows["79"][CLOCK]=0
    rows["75"]["words"]=[]                                  # no words at all
    rows["71"]["words"][0]["start_ms"]+=.4
    rows["69"]["text"]="别的"                               # words of another text
    rows["65"]["words"][1]["note"]="dropped by a move"
    del rows["61"]                                          # never written
    for word in rows["5"]["words"]:                         # ends up before zero on the way
        word["start_ms"]-=4300
    rows["73"]["words"][0]["start_ms"]=float(rows["73"]["words"][0]["start_ms"])
    p.studio_state[WORDS]={i:dict(text="词语",alignment_provenance="case_only",words=copy.deepcopy(rows[i]["words"]))
                           for i in ("67","59")}
    p.studio_state[WORDS]["67"]["words"][0]["start_ms"]+=.6
    p.studio_state[WORDS]["59"]["alignment_provenance"]="term_local_mapping"


def cut_by_cut(root):
    """The rule as it reads: every cut moves every caption after it, one cut after the other."""
    steps=[]
    node=root
    while node.parent is not None:
        steps.append(node)
        node=node.parent
    state=marshal.loads(node.base_state)
    mini=SimpleNamespace(studio_state=state,render_settings={'_cue_domain':'timeline'},asr_evidence=root.evidence)
    for step in reversed(steps):
        for speaker,tree in step.parent.tree.lanes.items():
            if tree is None or speaker in step.locked:
                continue
            for row in _walk(tree,step.end,float('inf')):
                if row.start_ms>=step.end:
                    shift_caption(mini,editable(row),step.start-step.end)
        for identity,packed in step.boundaries.items():
            receipt,override=marshal.loads(packed)
            if receipt is not None:
                state[KEY]['instances'][identity]=receipt
            if override is None:
                state.get(WORDS,{}).pop(identity,None)
            else:
                state.setdefault(WORDS,{})[identity]=override
        if step.statuses:
            state.setdefault('cue_statuses',{}).update(step.statuses)
    return state


def assert_same_as_cut_by_cut(root):
    expected=cut_by_cut(root)
    assert root.field("studio_state")==expected
    for row in root.tree:
        receipt,override=root.row_state(row.id)
        assert receipt==expected[KEY]["instances"].get(row.id), row.id
        assert override==expected.get(WORDS,{}).get(row.id), row.id


@pytest.mark.parametrize("locked",[set(),{"B"}])
@pytest.mark.parametrize("damaged",[False,True])
def test_moved_words_equal_the_cuts_made_one_by_one(damaged,locked):
    p=build()
    if damaged:
        damage(p)
    root=CaptionRevision.capture(p)
    assert root is not None
    # Last cut first, with cuts inside a caption, over whole captions and at the very start.
    for a,b in [(68400,70500),(67340,67600),(43000,44000),(35500,35700),(23000,24450),(1900,3600),(100,350),(0,60)]:
        root=root.cut(a,b,locked)
    assert_same_as_cut_by_cut(root)


@pytest.mark.parametrize("seed",range(6))
def test_cuts_in_any_order_equal_the_cuts_made_one_by_one(seed):
    rng=random.Random(seed)
    p=build()
    damage(p)
    root=CaptionRevision.capture(p)
    for turn in range(14):
        a=rng.randrange(0,max(c.end_ms for c in root.tree))
        root=root.cut(a,a+rng.choice([40,300,2100]),rng.choice([set(),set(),{"A"}]))
        if turn%5==2:
            root.row_state(rng.choice(list(root.tree)).id)       # what was read before must not change what comes
    assert_same_as_cut_by_cut(root)


def test_edits_between_cuts_equal_the_cuts_made_one_by_one():
    """Splitting, retiming and undo write captions themselves; the moves around them start again there."""
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.timeline.managed_caption_splice import prepare_intervals
    from twobyteasr.timeline.managed_caption_split import prepare_split
    app=QApplication.instance() or QApplication([])
    p=build()
    own_loaded_project(p)
    bind_studio_reader(p)
    stack=QUndoStack()
    def row(identity):
        return caption_revision.current(p).tree.get_by_id(identity)
    def cut(*ranges):
        stack.push(ripple_ranges_command(p,ranges))
    cut((10000,10500),(20100,20300))
    cut((30000,31500))
    line=row("50")
    split=prepare_split(p,"50",line.start_ms+400,"词","语",None)
    assert split is not None
    stack.push(split)
    cut((5000,5200),(6000,7100),(40000,40010))
    line=row("60")
    retimed=prepare_intervals(p,{"60":(line.start_ms+20,line.end_ms-10,None)},"times")
    assert retimed is not None
    stack.push(retimed)
    cut((100,200))
    cut((3000,3400),(15000,15900))
    stack.undo()
    cut((2000,2600),(2700,2800))
    root=caption_revision.current(p)
    assert root is not None
    assert_same_as_cut_by_cut(root)
    assert app is not None


@pytest.mark.parametrize("seed",range(6))
def test_an_added_caption_does_not_leave_the_next_one_behind(seed):
    """Adding one gives the caption after it a new place in the tree. A cut that ends between the two moved it, and the
    whole document still read its words at their old times: every save after that was refused (2026-12-25)."""
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.timeline.managed_caption_splice import prepare
    app=QApplication.instance() or QApplication([])
    rng=random.Random(seed)
    p=build()
    own_loaded_project(p)
    bind_studio_reader(p)
    stack=QUndoStack()
    for turn in range(10):
        rows=list(caption_revision.current(p).tree) if caption_revision.current(p) else p.cues
        before,after=rng.choice([pair for pair in zip(rows,rows[1:]) if pair[1].start_ms-pair[0].end_ms>=140])
        at=before.end_ms+10
        added=prepare(p,'add',(),StudioCue(f"new{turn}",at,at+60,"新的",speaker_id=after.speaker_id),None)
        assert added is not None
        stack.push(added)
        stack.push(ripple_ranges_command(p,[(at+65,after.start_ms-rng.choice([0,5]))]))
        if turn%4==3:
            stack.undo()
    root=caption_revision.current(p)
    assert_same_as_cut_by_cut(root)
    assert app is not None


def test_a_caption_is_not_moved_once_for_each_cut(monkeypatch):
    p=build()
    cues=len(p.cues)
    root=CaptionRevision.capture(p)
    for i in reversed(range(60)):
        root=root.cut(i*1000+870,i*1000+960,set())
    moves=[]
    monkeypatch.setattr(caption_moves,"shift_caption",lambda *a,**k: moves.append(a[1].id) or shift_caption(*a,**k))
    root.field("studio_state")
    assert len(moves)<=2*cues                                   # cut by cut this is more than 3000
    moves.clear()
    root.row_state("79")
    assert len(moves)<=2
    monkeypatch.undo()
    assert_same_as_cut_by_cut(root)


def test_rigid_runs_equal_sequential_receipts_including_crossings_and_locks():
    root=CaptionRevision.capture(build())
    for a,b in [(68400,70500),(67340,67600),(43000,44000),(35500,35700),(23000,24450),(100,350)]:
        root=root.cut(a,b,{"B"})
    reference = cut_by_cut(root)
    assert root.field("studio_state") == reference


def test_detached_ripple_installs_only_once_and_undo_restores(monkeypatch):
    p=build()
    available=caption_revision.available
    monkeypatch.setattr(caption_revision,"available",lambda x:None if x is p else available(x))
    visits=[]
    install=CaptionRevision.install
    def counted(self,project,*args):
        visits.append(id(project))
        return install(self,project,*args)
    monkeypatch.setattr(CaptionRevision,"install",counted)
    def state():
        return [(c.id,c.text,c.start_ms,c.end_ms) for c in p.cues]
    old=state()
    original_receipts=copy.deepcopy(p.studio_state["caption_timeline"])
    cmd=ripple_ranges_command(p,[(1000,2000),(3000,4000),(5200,5650),(8000,9000)])
    assert len(visits)==1
    cmd.redo()
    assert state()!=old
    edited=copy.deepcopy(p.studio_state["caption_timeline"])
    cmd.undo()
    assert state()==old
    assert p.studio_state["caption_timeline"]==original_receipts
    cmd.redo()
    assert p.studio_state["caption_timeline"]==edited


@pytest.mark.parametrize("downloaded",[False,True])
def test_other_projects_are_cut_in_one_go_with_the_same_result(monkeypatch,downloaded):
    """Captions still on the picture's clock, and captions that came with a downloaded video."""
    import uuid
    ranges=[(0,300),(1000,2000),(3400,4000),(5200,5250),(8000,9000),(20500,20900),(66000,68200)]
    def result(at_once):
        rng=random.Random(1)                                    # a caption cut in two gets a new ID
        cuts=[]
        with monkeypatch.context() as patch:
            patch.setattr(uuid,"uuid4",lambda:uuid.UUID(int=rng.getrandbits(128),version=4))
            p=build(independent=downloaded)
            if downloaded:
                p.studio_state["link_imports"]=[{"id":"made-up"}]
            cut=CaptionRevision.cut
            patch.setattr(CaptionRevision,"cut",lambda *a:cuts.append(a[1:3]) or cut(*a))
            if not at_once:                                     # the way that settles every cut by itself
                patch.setattr(caption_revision,"available",lambda x:None)
                patch.setattr(CaptionRevision,"capture",classmethod(lambda *a,**k:None))
            command=ripple_ranges_command(p,ranges)
        assert len(cuts)==(len(ranges) if at_once else 0)
        def now():
            state=copy.deepcopy(dict(p.studio_state))
            return [(c.id,c.text,c.start_ms,c.end_ms,c.speaker_id) for c in p.cues],state.get(KEY),state.get(WORDS)
        before=now()
        command.redo()
        after=now()
        command.undo()
        assert now()==before
        command.redo()
        assert now()==after
        return after
    assert result(True)==result(False)

def test_invalid_legacy_reference_can_recover_words_on_second_shift():
    from twobyteasr.timeline.studio_caption_timeline import KEY, CLOCK
    p=build()
    receipt=p.studio_state[KEY]["instances"]["79"]
    receipt["words"][0]["evidence_ref"]="missing"
    receipt[CLOCK]=0
    root=CaptionRevision.capture(p)
    for a,b in [(32000,33000),(2000,3000),(0,1000)]:
        root=root.cut(a,b,set())
    expected = cut_by_cut(root)[KEY]["instances"]["79"]
    assert root.field("studio_state")[KEY]["instances"]["79"] == expected
    assert expected["words"]



def test_published_rough_plan_and_worker_cut_keep_the_original_root(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.projects.project_snapshot import pin_edit
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.studio.ai_rough_cut import plan_project_rough_cut, set_cue_cut_mark
    from twobyteasr.studio.studio_autocut import rough_cut_apply_command
    from twobyteasr.studio.studio_cut_flow import _pin_captions
    app = QApplication.instance() or QApplication([])
    path = save_project(recognised(42), tmp_path / "source.2byteproj")
    p, plain = opened(path), opened(path, managed=False)
    original = published_root(p)
    for doc in (p, plain):
        set_cue_cut_mark(doc, "c3", marked=True)
    from twobyteasr.recognition import cue_word_alignment
    calls = []
    align = cue_word_alignment.cue_words

    def measured(*a, **kw):
        calls.append(1)
        return align(*a, **kw)

    monkeypatch.setattr(cue_word_alignment,"cue_words",measured)
    expected = plan_project_rough_cut(plain)
    assert plan_project_rough_cut(p) == expected
    cost = len(calls)
    assert plan_project_rough_cut(p) == expected and len(calls) == cost
    assert _pin_captions(p) is original and original is not None
    ranges = [(i*2400+250, i*2400+900) for i in (3, 5, 15, 24, 37, 40, 46, 75)]
    checks = iter([True, True, False])
    def cancel():
        if not next(checks):
            raise InterruptedError()
    with pytest.raises(InterruptedError):
        rough_cut_apply_command(pin_edit(p)(), ranges, detached_check=cancel, pinned_captions=original)
    assert published_root(p) is original
    cmd = rough_cut_apply_command(pin_edit(p)(), ranges, detached_check=lambda: None,
                                  pinned_captions=original)
    assert published_root(p) is original
    cmd.project = p
    cmd.redo()
    changed = published_root(p)
    assert changed is cmd.caption_roots[1]
    assert changed.field("studio_state", history=False) == cut_by_cut(changed)
    assert changed.field("generation_metadata")["translations"]["c2"] == "line 2"
    cmd.undo()
    assert published_root(p) is original
    cmd.redo()
    assert published_root(p) is changed


def test_a_razor_reads_the_same_map_as_from_the_whole_lane():
    from twobyteasr.projects.studio_project import VideoClip
    from twobyteasr.timeline.studio_clip_edit import _split, asset_by_id, split_origin
    from twobyteasr.timeline.studio_edit_sequence import VideoSegment, caption_continuous_segments
    def from_the_whole_lane(p,track,clip):
        sequence=sequence_of(p)
        lane=copy.copy(sequence)
        lane.segments=[VideoSegment(c.id,asset_by_id(p,c.asset_id).canonical_source,c.source_in_ms,c.source_out_ms,
                                    c.timeline_in_ms,c.timeline_out_ms)
                       for c in sorted(track.clips,key=lambda c:(c.timeline_in_ms,c.id))]
        return next((s for s in caption_continuous_segments(lane)
            if (s.id==clip.id or s.id in sequence.segment_lineage.get(clip.id,[]))
            and s.timeline_in_ms<=clip.timeline_in_ms<clip.timeline_out_ms<=s.timeline_out_ms
            and s.source_in_ms<=clip.source_in_ms<clip.source_out_ms<=s.source_out_ms),clip)
    def span(s):
        return s.id,s.source_in_ms,s.source_out_ms,s.timeline_in_ms,s.timeline_out_ms
    rng=random.Random(3)
    joined=0
    for overlapping in (False,True):
        p=build()
        track=p.video_tracks[0]
        for _ in range(12):
            clip=rng.choice([c for c in track.clips if c.timeline_out_ms-c.timeline_in_ms>200])
            _split(p,track,clip,rng.randrange(clip.timeline_in_ms+50,clip.timeline_out_ms-50))
            track.clips.sort(key=lambda c:(c.timeline_in_ms,c.id))
        fast=track.clips[-1]                                    # twice the speed
        fast.source_out_ms=fast.source_in_ms+2*((fast.source_out_ms-fast.source_in_ms)//4)
        fast.timeline_out_ms=fast.timeline_in_ms+(fast.source_out_ms-fast.source_in_ms)//2
        for clip in track.clips[7:]:                            # a gap
            clip.timeline_in_ms+=900
            clip.timeline_out_ms+=900
        gone=track.clips.pop(3)                                 # a cut that is already closed
        for clip in track.clips[3:]:
            clip.timeline_in_ms-=gone.timeline_out_ms-gone.timeline_in_ms
            clip.timeline_out_ms-=gone.timeline_out_ms-gone.timeline_in_ms
        if overlapping:
            middle=track.clips[5]
            track.clips.append(VideoClip(id="over",asset_id=middle.asset_id,source_in_ms=0,source_out_ms=3000,
                timeline_in_ms=middle.timeline_in_ms-500,timeline_out_ms=middle.timeline_in_ms+2500))
        for clip in track.clips:
            origin=split_origin(p,track,clip)
            assert span(origin)==span(from_the_whole_lane(p,track,clip)), clip.id
            joined+=span(origin)!=span(clip)
    assert joined>4                                             # the made-up lane really has joined pieces
