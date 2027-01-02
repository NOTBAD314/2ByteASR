"""A project keeps the sentences that got no caption, and only a person makes captions of them, each in one undo step."""
import copy
import json

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

import moss_firered_pipeline  # noqa: F401
from tests.test_studio_range_recognition import _project, _recognized
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.recognition import held_sentences as held, range_recognition as rr
from twobyteasr.recognition.recognition_input import attach_timeline_result, capture_recognition_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.timeline.hand_typed import KEY as TYPED
from twobyteasr.timeline.held_sentence_commands import (AddHeldSentencesCommand, DecideHeldSentencesCommand, PlaceHeldSentenceCommand,
                                                        likely_track, placement_problem)
from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence

PARTS = ("cues", "speakers", "studio_state", "asr_evidence", "generation_metadata")


def run_of(*sentences, duration=25.0, snapshot=None):
    """What one recognition leaves: (text, reason, start, end, exact[, more]) on its own clock."""
    ledger = held.Ledger(provider="synthetic", model="synthetic")
    for text, reason, start, end, exact, *more in sentences:
        ledger.hold(text, reason, start, end, exact=exact, request=(0, duration), **(more[0] if more else {}))
    context = RuntimeContext(recognition_snapshot=snapshot)
    with activate_runtime_context(context):
        held.note(ledger.rows())
    return held.project_state(context, duration)[held.KEY]


def on_track(key):
    return dict(audio_source=dict(source_key=key))


OUTSIDE = ("最后那句在外面", held.OUTSIDE, 16.0, 19.0, held.BETWEEN, dict(sent=[[43.0, 44.5]], speaker="GUEST"))
SILENT = ("谢谢观看", held.NO_VOICE, 23.0, 24.0, held.MEASURED, dict(sent=[[23.0, 24.0]]))
THAI = ("วันนี้อากาศดีมาก", held.UNSUPPORTED, 5.0, 7.0, held.MEASURED, dict(sent=[[5.0, 7.0]]))


@pytest.fixture
def project(tmp_path):
    QApplication.instance() or QApplication([])
    project = _project(tmp_path)
    project.generation_metadata[held.KEY] = run_of(OUTSIDE, SILENT, THAI)
    return project


def rows(project):
    return {row["text"]: row for row in held.view(project)}


def state(project):
    return {row["text"]: (row["status"], row["start_ms"], row["end_ms"]) for row in held.view(project)}


def parts(project):
    data = copy.deepcopy(project.to_dict())
    return {name: data[name] for name in PARTS}


def place(project, stack, text, start, end, speaker, locked=()):
    command = PlaceHeldSentenceCommand(project, rows(project)[text], start, end, speaker, locked)
    stack.push(command)
    return command.cue_id


def test_every_open_sentence_says_where_it_can_be_found(project):
    assert state(project) == {"วันนี้อากาศดีมาก": ("open", 5000, 7000), "最后那句在外面": ("open", 16000, 19000), "谢谢观看": ("open", 23000, 24000)}
    row = rows(project)["最后那句在外面"]
    assert row["sent"] == [[43.0, 44.5]] and row["request"] == [0.0, 25.0] and row["reason"] == held.OUTSIDE
    assert held.measured_range(row) is None, "a range is no time: the person has to say when"
    assert held.measured_range(rows(project)["谢谢观看"]) == (23000, 24000)


def test_placing_is_one_step_adds_one_caption_and_changes_no_other(project, tmp_path):
    before, stack = parts(project), QUndoStack()
    old = {cue.id: cue.to_dict() if hasattr(cue, "to_dict") else copy.deepcopy(vars(cue)) for cue in project.cues}
    cue_id = place(project, stack, "最后那句在外面", 16500, 18000, "GUEST")
    assert stack.count() == 1
    assert [cue.id for cue in project.cues] == ["a", "b", "c", "d", cue_id, "e"]
    cue = next(cue for cue in project.cues if cue.id == cue_id)
    assert (cue.start_ms, cue.end_ms, cue.text, cue.original_text, cue.speaker_id) == (16500, 18000, "最后那句在外面", "最后那句在外面", "GUEST")
    assert {cue.id: cue.to_dict() if hasattr(cue, "to_dict") else vars(cue) for cue in project.cues if cue.id != cue_id} == old
    assert project.studio_state[TYPED] == {cue_id: "最后那句在外面"}, "recognizing again leaves it alone"
    assert rows(project)["最后那句在外面"]["cue_id"] == cue_id and rows(project)["最后那句在外面"]["status"] == held.PLACED
    after = parts(project)
    # Saved and opened again: caption, protection and decision are there, the evidence is unchanged.
    opened = load_project(save_project(project, tmp_path / "again.2byteproj"))
    assert [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in opened.cues] == [
        (cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues]
    assert opened.studio_state[TYPED] == project.studio_state[TYPED]
    assert opened.generation_metadata[held.KEY] == project.generation_metadata[held.KEY] and state(opened) == state(project)
    stack.undo()
    assert parts(project) == before
    stack.redo()
    assert parts(project) == after


@pytest.mark.parametrize("text, start, end, speaker, locked, why", [
    ("最后那句在外面", None, None, "HOST", (), "先听一遍"), ("最后那句在外面", 17000, None, "HOST", (), "先听一遍"),
    ("最后那句在外面", 18000, 17000, "HOST", (), "结尾要在开头之后"), ("最后那句在外面", 24000, 26000, "HOST", (), "超出了时间轴"),
    ("最后那句在外面", 15000, 17000, "HOST", (), "已经有字幕"), ("最后那句在外面", 16500, 17000, "NOBODY", (), "先选一条字幕轨"),
    ("最后那句在外面", 16500, 17000, "GUEST", ("GUEST",), "已锁定")])
def test_it_is_not_placed_without_a_time_or_into_something_that_is_there(project, text, start, end, speaker, locked, why):
    before = parts(project)
    assert why in placement_problem(project, start, end, speaker, locked)
    with pytest.raises(ValueError, match=why):
        PlaceHeldSentenceCommand(project, rows(project)[text], start, end, speaker, locked)
    assert parts(project) == before


def test_the_track_is_the_named_speaker_or_the_nearest_one_that_is_open(project):
    listed = rows(project)
    assert likely_track(project, listed["最后那句在外面"]) == "GUEST"
    assert likely_track(project, listed["最后那句在外面"], {"GUEST"}) == "HOST"
    assert likely_track(project, listed["วันนี้อากาศดีมาก"]) == "HOST"
    assert likely_track(project, listed["谢谢观看"], {"GUEST", "HOST"}) == ""


def test_deleting_the_caption_lists_the_sentence_again(project):
    stack = QUndoStack()
    cue_id = place(project, stack, "谢谢观看", 23000, 24000, "GUEST")
    assert state(project)["谢谢观看"][0] == held.PLACED
    project.cues = [cue for cue in project.cues if cue.id != cue_id]
    assert state(project)["谢谢观看"][0] == held.OPEN


def test_a_caption_that_has_the_words_settles_it_but_the_same_words_said_twice_do_not(project):
    project.cues[4].text = "前面还有，谢谢观看！"
    project.cues[4].end_ms = 23500
    assert state(project)["谢谢观看"][0] == held.CAPTIONED
    data = project.generation_metadata[held.KEY]
    for row in data["runs"][0]["sentences"]:
        row.update(repeated=True)
    assert state(project)["谢谢观看"][0] == held.OPEN, "the service returned it twice; the other one is the caption"


def test_not_needed_and_listed_again_are_steps_of_their_own(project):
    before, stack = parts(project), QUndoStack()
    ids = [row["id"] for row in held.view(project) if row["text"] != "最后那句在外面"]
    stack.push(DecideHeldSentencesCommand(project, ids))
    assert {text: value[0] for text, value in state(project).items()} == {"วันนี้อากาศดีมาก": "dismissed", "最后那句在外面": "open", "谢谢观看": "dismissed"}
    assert [row["text"] for row in held.outstanding(project)] == ["最后那句在外面"]
    stack.push(DecideHeldSentencesCommand(project, ids[:1], dismiss=False))
    assert len(held.outstanding(project)) == 2
    stack.undo(), stack.undo()
    assert parts(project) == before


def recut(project, *kept):
    """The film after cutting: (from, to) of the source, one after the other."""
    segments, at = [], 0
    for index, (start, end) in enumerate(kept):
        segments.append(VideoSegment(f"part{index}", project.media.path, start, end, at, at + end - start))
        at += end - start
    sequence = EditSequence(source_path=project.media.path, source_duration_ms=25000, video_track_locked=False, segments=segments)
    store_sequence(project, sequence)
    sync_primary_video_track_from_sequence(project, sequence)


def test_the_range_follows_the_cut_and_a_part_that_was_cut_out_has_none(project):
    recut(project, (15000, 25000), (0, 6000))
    assert state(project)["最后那句在外面"] == ("open", 1000, 4000), "moved with its clip"
    assert state(project)["วันนี้อากาศดีมาก"] == ("open", 15000, 16000), "only the part that is still there"
    recut(project, (0, 10000))
    assert state(project)["最后那句在外面"] == ("cut", None, None)
    assert "超出了时间轴" in placement_problem(project, 23000, 24000, "GUEST")


# --- recognizing again --------------------------------------------------------

def test_a_stretch_heard_again_adds_its_sentences_on_the_timeline_clock(project, tmp_path):
    """The stretch 9.5-15.5 s: what it lost is listed there; the sentences of the first run stay."""
    snapshot = capture_recognition_snapshot(project, str(tmp_path / "studio.2byteproj"), range_ms=(9500, 15500))
    result = _recognized(6000)
    result.generation_metadata[held.KEY] = run_of(("这一段里漏的话", held.NO_ROOM, 1.5, 1.8, held.AROUND), duration=6.0, snapshot=snapshot)
    delivered = attach_timeline_result(result, snapshot)
    info = delivered.generation_metadata["timeline_recognition"]["range"]
    assert state(delivered)["这一段里漏的话"] == ("open", 11000, 11300), "also in the separate result project"
    plan = rr.splice_range(project, info["window_ms"], rr.payload_from_result(delivered, info), foreign_speakers=False)
    before, stack = parts(project), QUndoStack()
    stack.push(ReplaceRangeCuesCommand(project, plan, rr.history_entry(plan, (10000, 14000))))
    assert set(state(project)) == {"วันนี้อากาศดีมาก", "最后那句在外面", "谢谢观看", "这一段里漏的话"}
    assert state(project)["这一段里漏的话"] == ("open", 11000, 11300)
    stack.push(DecideHeldSentencesCommand(project, [rows(project)["这一段里漏的话"]["id"]]))
    opened = load_project(save_project(project, tmp_path / "heard-again.2byteproj"))
    assert state(opened) == state(project)
    stack.undo(), stack.undo()
    assert parts(project) == before
    stack.redo()
    assert state(project)["这一段里漏的话"][0] == held.OPEN
    stack.undo()
    project.generation_metadata.pop(held.KEY)
    stack2 = QUndoStack()
    stack2.push(ReplaceRangeCuesCommand(project, plan, rr.history_entry(plan, (10000, 14000))))
    assert "这一段里漏的话" in state(project)
    stack2.undo()
    assert held.KEY not in project.generation_metadata


def test_a_stretch_without_a_caption_still_gives_its_sentences(project, tmp_path):
    snapshot = capture_recognition_snapshot(project, str(tmp_path / "studio.2byteproj"), range_ms=(16000, 19000))
    result = _recognized(3000)
    result.cues = []
    result.generation_metadata[held.KEY] = run_of(("这段只有这句", held.OUTSIDE, 0, 3.0, held.BETWEEN), duration=3.0, snapshot=snapshot)
    delivered = attach_timeline_result(result, snapshot)
    assert [cue.text for cue in delivered.cues] == [cue.text for cue in project.cues]
    assert state(delivered)["这段只有这句"] == ("open", 16000, 19000)
    before, stack = parts(project), QUndoStack()
    stack.push(AddHeldSentencesCommand(project, delivered.generation_metadata[held.KEY]))
    assert len(state(project)) == 4
    command = AddHeldSentencesCommand(project, delivered.generation_metadata[held.KEY])
    assert command.before == command.after, "the same result a second time adds nothing"
    stack.undo()
    assert parts(project) == before


def test_the_whole_recording_again_keeps_not_needed_and_forgets_the_rest_of_the_old_run(project, tmp_path):
    ids = {row["text"]: row["id"] for row in held.view(project)}
    QUndoStack().push(DecideHeldSentencesCommand(project, [ids["谢谢观看"], ids["最后那句在外面"]]))
    result = _recognized(6000)
    result.generation_metadata[held.KEY] = run_of(SILENT, ("新的一句", held.NO_TIME, 1, 9, held.BETWEEN))
    delivered = attach_timeline_result(result, capture_recognition_snapshot(project, str(tmp_path / "studio.2byteproj")))
    assert {text: value[0] for text, value in state(delivered).items()} == {"谢谢观看": "dismissed", "新的一句": "open"}
    assert set(delivered.generation_metadata[held.KEY]["decisions"]) == {ids["谢谢观看"]}


def test_a_track_heard_again_replaces_only_the_sentences_of_that_track():
    both = run_of(("第一轨的话", held.OUTSIDE, 1, 2, held.BETWEEN), snapshot=on_track("A"))
    both["runs"] += run_of(("第二轨的话", held.OUTSIDE, 1, 2, held.BETWEEN), snapshot=on_track("B"))["runs"]
    metadata = {}
    held.add_runs(metadata, run_of(("第二轨新的话", held.OUTSIDE, 1, 2, held.BETWEEN), snapshot=on_track("B")))
    held.add_runs(metadata, held.of_tracks(both, lambda key: (key or "A") not in {"B"}))
    assert [row["text"] for run in metadata[held.KEY]["runs"] for row in run["sentences"]] == ["第二轨新的话", "第一轨的话"]


def test_two_tracks_of_a_real_file_keep_their_own_sentences_when_joined(tmp_path, monkeypatch):
    """Track 2 is heard again: its old sentence goes with its old captions, the one of track 1 stays."""
    from tests import test_multi_audio_tracks as tracks
    from twobyteasr.media.media_service import MediaService
    from twobyteasr.recognition.audio_lane_results import combine_lane_results
    from twobyteasr.recognition.recognition_input import lane_snapshots
    from twobyteasr.recognition.recognition_result import verify_result_reference
    media_service = MediaService(cache_root=tmp_path / "m")
    if not media_service.ffmpeg_path or not media_service.ffprobe_path:
        pytest.skip("needs the FFmpeg that comes with the app")
    monkeypatch.setattr(tracks, "FFMPEG", media_service.ffmpeg_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    media = tracks._tone_file(tmp_path)
    project = SubtitleProject(media=StudioMedia(path=str(media)))
    tracks.hydrate_media_contract(project, media_service.metadata(media).to_dict(), source_path=media)
    project.validate()

    def joined(project, lanes, sentences, name):
        snapshot = capture_recognition_snapshot(project, str(tmp_path / "p.2byteproj"), lanes=lanes)
        finished = []
        for index, (run, text) in enumerate(zip(lane_snapshots(snapshot), sentences)):
            path = tracks._lane_result(run, tmp_path, f"{name}{index}", [("1", 100 + 2000 * index, 900 + 2000 * index, "字幕", "S00")])
            lane = load_project(path)
            lane.generation_metadata[held.KEY] = run_of((text, held.OUTSIDE, 1, 2, held.BETWEEN), duration=5.0, snapshot=run)
            finished.append((run, save_project(lane, path)))
        combined = verify_result_reference(combine_lane_results(snapshot, finished, tmp_path / name / "识别结果.2byteproj", job_id=name))
        combined.validate()
        return combined

    lanes = tracks.recognizable_lanes(project)
    both = joined(project, lanes, ["第一轨的话", "第二轨的话"], "both")
    assert set(state(both)) == {"第一轨的话", "第二轨的话"}
    again = joined(both, lanes[1:], ["第二轨新的话"], "again")
    assert set(state(again)) == {"第一轨的话", "第二轨新的话"}


# --- other projects -----------------------------------------------------------

def test_a_project_without_any_stays_as_it_is(tmp_path):
    project = _project(tmp_path)
    assert held.view(project) == held.outstanding(project) == []
    assert held.KEY not in project.generation_metadata
    held.add_runs(project.generation_metadata, {})
    held.add_runs(project.generation_metadata, None)
    assert held.KEY not in project.generation_metadata


@pytest.mark.parametrize("damage", [None, [], "x", {}, dict(runs=None), dict(runs=[None, 3, {}]), dict(runs=[dict(sentences=[None, {}, dict(id="x")])])])
def test_a_damaged_list_does_not_keep_the_project_from_opening(project, tmp_path, damage):
    project.generation_metadata[held.KEY] = damage
    opened = load_project(save_project(project, tmp_path / "damaged.2byteproj"))
    assert held.view(opened) == [] and len(opened.cues) == 5


def test_the_evidence_is_plain_json_and_no_step_changes_it(project):
    sentences = json.dumps(project.generation_metadata[held.KEY]["runs"], sort_keys=True, allow_nan=False)
    stack = QUndoStack()
    place(project, stack, "谢谢观看", 23000, 24000, "GUEST")
    stack.push(DecideHeldSentencesCommand(project, [rows(project)["最后那句在外面"]["id"]]))
    place(project, stack, "วันนี้อากาศดีมาก", 5000, 7000, "HOST")
    assert json.dumps(project.generation_metadata[held.KEY]["runs"], sort_keys=True) == sentences
