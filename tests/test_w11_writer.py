"""Invoke with the matching document worker through scripts/unified_sandbox.py."""
from tests.writer_desk import Desk, needs_writer, same
from tests.test_w11_director import episode, movie, scene_book, screenplay
from twobyteasr.projects.studio_project import PROJECT_SUFFIX
from twobyteasr.studio.director_agent import parse_plan
from twobyteasr.studio.director_commands import apply_selected
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.video_keyframes import MOTION


def test_real_document_writer_accepts_all_four_actions_and_restores_them(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    original = episode(movie(tmp_path))
    original.generation_metadata["asr_nextgen"] = {"picture": {"cuts_ms": [4000]},
                                                   "voices": {"S99": {"status": "candidate", "score": .65}}}
    original.generation_metadata["live_ingest"] = {"complete": True, "duration_ms": 8000, "chunk_count": 4}
    desk = Desk(original.to_dict(), tmp_path / ("director" + PROJECT_SUFFIX), rust=True)
    try:
        assert desk.session is not None
        book = scene_book(desk.project)
        plan = parse_plan(book, screenplay(book))
        receipt = apply_selected(desk.project, desk.stack, plan, [item.id for item in plan.items])
        assert receipt.count == 4 and desk.stack.index() == 1
        assert len(sequence_of(desk.project).clip_candidates) == 1
        assert MOTION in desk.project.video_tracks[0].clips[0].effects
        desk.save()
        same(desk.writer(), desk.meaning(), "after save")
        desk.stack.undo()
        assert desk.stack.index() == 0
        same(desk.writer(), desk.meaning(), "after undo")
        assert len(sequence_of(desk.project).markers) == 1
        assert not sequence_of(desk.project).clip_candidates
        assert MOTION not in desk.project.video_tracks[0].clips[0].effects
        desk.stack.redo()
        assert MOTION in desk.project.video_tracks[0].clips[0].effects
        same(desk.writer(), desk.meaning(), "after redo")
        desk.copies_agree()
        desk.save(generation=2)
        desk.reopen()
        assert len(sequence_of(desk.project).markers) == 1 + receipt.markers
        assert sequence_of(desk.project).clip_candidates[0].clip_range == (100, 4000)
        assert MOTION in desk.project.video_tracks[0].clips[0].effects
        same(desk.writer(), desk.meaning(), "reopened")
        for key in ("asr_nextgen", "live_ingest"):
            assert desk.project.generation_metadata[key] == original.generation_metadata[key]
    finally:
        desk.close()

def test_real_document_writer_adopts_visual_edges_and_spelling_in_one_step(tmp_path, monkeypatch):
    from tests.test_w11_picture_ui import scan
    from twobyteasr.caption_style.caption_layer_transform import GeometryBatch
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.studio.director_picture_actions import apply_choices, choices

    needs_writer()
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    source = movie(tmp_path)
    original = SubtitleProject(StudioMedia(str(source), duration_ms=8000),
                               cues=[StudioCue("a", 0, 920, "拿到月影箭了"),
                                     StudioCue("b", 920, 1840, "走吧")])
    original.validate()
    desk = Desk(original.to_dict(), tmp_path / ("picture" + PROJECT_SUFFIX), rust=True)
    try:
        desk.page._changed = lambda *args: None
        def rendered_y(project):
            return round(GeometryBatch(project).values(project.cues[0], "original")["position_y"])

        before = rendered_y(desk.project)
        context = scan(desk.project)
        approved = choices(desk.page, context)
        assert {"timing", "text", "position"} == {item.kind for item in approved}
        assert apply_choices(desk.page, context, approved) == len(approved)
        assert desk.stack.index() == 1
        assert rendered_y(desk.project) < before and desk.project.cues[0].text == "拿到月影剑了"
        assert desk.project.cues[0].end_ms == desk.project.cues[1].start_ms == 1000
        same(desk.writer(), desk.meaning(), "after screen correction")
        desk.stack.undo()
        assert desk.project.cues[0].text == "拿到月影箭了" and rendered_y(desk.project) == before
        same(desk.writer(), desk.meaning(), "after undo")
        desk.stack.redo()
        desk.save()
        desk.reopen()
        assert desk.project.cues[0].text == "拿到月影剑了" and rendered_y(desk.project) < before
        same(desk.writer(), desk.meaning(), "after reopen")
    finally:
        desk.close()

def test_two_checked_voice_transcripts_use_the_actual_writer(tmp_path, monkeypatch):
    from twobyteasr.studio.director_voice_actions import Lane, adopt
    needs_writer()
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    original = episode(movie(tmp_path))
    desk = Desk(original.to_dict(), tmp_path / ("voices" + PROJECT_SUFFIX), rust=True)
    try:
        desk.page._changed = lambda *args: None
        rows = list(desk.project.cues)[:2]
        before = [cue.text for cue in rows]
        lanes = [Lane(cue.speaker_id, cue.text, cue.text + "在这边", cue.id) for cue in rows]
        assert adopt(desk.page, lanes)
        assert desk.stack.index() == 1
        assert [cue.text for cue in desk.project.cues[:2]] == [lane.after for lane in lanes]
        same(desk.writer(), desk.meaning(), "two checked voice lanes")
        desk.stack.undo()
        assert [cue.text for cue in desk.project.cues[:2]] == before
        same(desk.writer(), desk.meaning(), "voice undo")
        desk.stack.redo()
        desk.save()
        desk.reopen()
        assert [cue.text for cue in desk.project.cues[:2]] == [lane.after for lane in lanes]
        same(desk.writer(), desk.meaning(), "voice reopen")
    finally:
        desk.close()
