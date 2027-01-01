"""A deleted track or speaker takes every setting kept under its number with it, and undo brings each one back."""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.studio_layers import studio
from tests.test_sound_settings_move_with_the_cut import recording
from tests.test_vocal_studio_bridge import write_wav
from twobyteasr.app import bunny_readback
from twobyteasr.caption_style.speaker_labels import SetSpeakerLabelCommand
from twobyteasr.caption_style.subtitle_visibility import layer_visible
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.playback.cue_audio_preview import caption_audio_lane
from twobyteasr.projects.speaker_organization import speaker_edit_command
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioSpeaker, load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.projects.studio_runtime_state import StateTransaction
from twobyteasr.recognition.speaker_roles import decide
from twobyteasr.studio.studio_speaker_roles import SetSpeakerRolesCommand
from twobyteasr.studio.subtitle_track_metadata import SetSubtitleTrackMetadataCommand
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command, track_curve
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions, independent_captions, set_caption_ripple_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_video_clip, create_audio_track, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand, DeleteTrackCommand
from twobyteasr.timeline.studio_track_gain import gain_command, track_gain_db

APP = QApplication.instance() or QApplication([])
FADE = GainCurve((Keyframe(0, -30.0), Keyframe(5000, 0.0)))


def named(value, ids, path=()):
    """Every place in a saved project that names one of ``ids``, as a key or as a value."""
    if isinstance(value, dict):
        return [found for key, item in value.items() for found in
                ([(*path, key)] if str(key).removeprefix("speaker:") in ids else []) + named(item, ids, (*path, key))]
    if isinstance(value, (list, tuple)):
        return [found for rank, item in enumerate(value) for found in named(item, ids, (*path, rank))]
    return [path] if isinstance(value, str) and value in ids else []


def content(project):
    record = copy.deepcopy(project.to_dict())
    record.pop("updated_at", None)
    record["studio_state"].pop(EDIT_JOURNAL_KEY, None)
    return record


# ---- tracks ----------------------------------------------------------------------------------------
def place_dub(project):
    """A new video track with a file that has two sound streams: the picture's own lane and one more below it."""
    def mutate(working):
        track = create_video_track(working)
        add_video_clip(working, track.id, "dub", timeline_in_ms=0)
    media_graph_command(project, "放入素材", mutate).redo()
    video = project.video_tracks[-1].id
    return video, [track.id for track in project.audio_tracks if track.linked_video_track_id == video]


@pytest.fixture(params=["captions on the project clock", "captions on the source clock"])
def film(tmp_path, request):
    project = recording(tmp_path)
    source = write_wav(tmp_path / "dub.wav", frames=160_000)
    streams = [dict(ordinal=rank, index=rank + 1, codec="aac", channels=2, title=f"dub {rank}", start_ms=0, default=rank == 0) for rank in range(2)]
    project.media_pool.append(MediaAsset("dub", str(source), "dub.mkv", "dub", 10_000,
                                         {"has_video": True, "width": 320, "height": 180}, {"has_audio": True, "streams": streams}))
    project.speakers = [StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "观众")]
    project.cues = [StudioCue("a", 0, 900, "第一句", "S00"), StudioCue("b", 1000, 1900, "第二句", "S01")]
    project.validate()
    if request.param == "captions on the project clock":
        ensure_independent_captions(project)
    assert independent_captions(project) == (request.param == "captions on the project clock")
    return project


def set_everything(project, video, lanes):
    """Every setting a sound lane or a video track can have."""
    for lane in lanes:
        gain_command(project, lane, -6.0).redo()
        replace_curve_command(project, lane, "manual", FADE).redo()
    state = project.studio_state
    state["audio_solo_track_ids"] = [*lanes]
    state["audio_stem_replacements"] = [dict(source=lane, lanes=["music"], start=0, end=1000) for lane in (*lanes, "A1")]
    state["speaker_audio_sources"] = {"S00": dict(lane_id="A1", ordinal=0), "S01": dict(lane_id=lanes[-1], ordinal=1)}
    state["audio_stream_lanes_collapsed"] = [video]


def test_a_deleted_video_track_takes_the_settings_of_all_its_sound_lanes_with_it(film, tmp_path):
    fresh = capture_audio_graph(film)["segments"]
    video, lanes = place_dub(film)
    assert len(lanes) == 2
    set_everything(film, video, lanes)
    before = content(film)
    command = DeleteTrackCommand(film, "video", video)
    command.redo()
    after = content(film)
    assert named(after, {video, *lanes}) == []
    assert after["studio_state"]["audio_stem_replacements"] == [dict(source="A1", lanes=["music"], start=0, end=1000)]
    assert after["studio_state"]["speaker_audio_sources"] == {"S00": dict(lane_id="A1", ordinal=0), "S01": dict(lane_id="", ordinal=1)}
    film.studio_state["audio_stem_replacements"] = []
    assert capture_audio_graph(film)["segments"] == fresh
    film.studio_state["audio_stem_replacements"] = after["studio_state"]["audio_stem_replacements"]
    command.undo()
    assert content(film) == before
    command.redo()
    assert content(film) == after
    command.undo()
    assert content(load_project(save_project(film, tmp_path / "again.2byteproj")))["studio_state"] == before["studio_state"]


def test_the_next_video_track_gets_a_lane_for_every_sound_stream(film):
    """The source notes which video tracks already have their lanes. A deleted track in that note left the
    second stream of the next track with the same number without a lane: not shown, not played, not recognized."""
    first = place_dub(film)
    set_everything(film, *first)
    DeleteTrackCommand(film, "video", first[0]).redo()
    video, lanes = place_dub(film)
    assert (video, lanes) == first
    assert [(track_gain_db(film, lane), track_curve(film, lane).points) for lane in lanes] == [(0.0, ()), (0.0, ())]
    assert video not in film.studio_state["audio_stream_lanes_collapsed"]
    assert caption_audio_lane(film, film.cues[1]) == ""           # recognized from the deleted lane, not from this one


def test_the_next_video_track_gets_its_lanes_when_the_last_one_went_with_its_last_clip(film):
    place_dub(film)
    clip = film.video_tracks[-1].clips[0].id
    delete_selection_command(film, ClipSelection(video_ids={clip})).redo()
    assert [track.id for track in film.video_tracks] == ["V1"]
    video, lanes = place_dub(film)
    assert [track.stream_ordinal for track in film.audio_tracks if track.id in lanes] == [-1, 1]


def test_a_lane_deleted_alone_leaves_the_video_track_as_it_is(film):
    video, (sound, further) = place_dub(film)
    set_everything(film, video, [sound, further])
    before = content(film)
    command = DeleteTrackCommand(film, "audio", further)
    command.redo()
    assert named(content(film), {further}) == []
    assert track_gain_db(film, sound) == -6.0 and track_curve(film, sound) == FADE
    film.validate()
    assert further not in [track.id for track in film.audio_tracks]      # and it does not come back by itself
    assert film.studio_state["audio_stream_lanes_collapsed"] == [video]
    command.undo()
    assert content(film) == before


def test_undo_keeps_what_was_folded_since(film):
    video, lanes = place_dub(film)
    film.studio_state["audio_stream_lanes_collapsed"] = [video]
    command = DeleteTrackCommand(film, "video", video)
    command.redo()
    folded = film.studio_state["audio_stream_lanes_collapsed"]
    film.studio_state["audio_stream_lanes_collapsed"] = sorted({*folded, "V1"})     # a click on V1's header: no undo step
    command.undo()
    assert film.studio_state["audio_stream_lanes_collapsed"] == ["V1", video]


def separated_lane(project):
    """A lane of its own with the second song, 0-3 s of it replaced by separated sounds."""
    media_graph_command(project, "新建音轨", create_audio_track).redo()
    lane = project.audio_tracks[-1].id
    media_graph_command(project, "放入素材", lambda working: add_audio_clip(working, lane, "song", timeline_in_ms=0)).redo()
    project.studio_state["audio_stem_replacements"] = [dict(source=lane, lanes=["music"], start=0, end=3000)]
    return lane


def test_a_lane_that_goes_with_its_last_clip_leaves_no_separation(film):
    lane = separated_lane(film)
    clip = film.audio_tracks[-1].clips[0].id
    before = content(film)
    command = delete_selection_command(film, ClipSelection(audio_ids={clip}))
    command.redo()
    assert lane not in [track.id for track in film.audio_tracks]
    assert named(content(film), {lane}) == []
    command.undo()
    assert content(film) == before


@pytest.mark.parametrize("way", ["a new empty track", "dragged from the media pool"])
@pytest.mark.parametrize("left", ["audio_stem_replacements", "audio_keyframes"])
def test_a_project_saved_with_leftovers_does_not_give_them_to_a_new_lane(film, left, way):
    """Projects from before the fix still carry the settings of tracks that were deleted in them."""
    rows = {"audio_stem_replacements": [dict(source="A2", lanes=["music"], start=0, end=3000)], "audio_keyframes": {"A2": {"manual": FADE.rows()}}}
    film.studio_state[left] = rows[left]
    if way == "a new empty track":
        media_graph_command(film, "新建音轨", create_audio_track).redo()
        lane = film.audio_tracks[-1].id
        media_graph_command(film, "放入素材", lambda working: add_audio_clip(working, lane, "dub", timeline_in_ms=0)).redo()
    else:
        SourceInsertCommand(film, SourceSelection("dub", 0, 10_000, "audio"), 0).redo()
    heard = [row for row in capture_audio_graph(film)["segments"] if row["asset_id"] == "dub"]
    assert sum(row["timeline_out_ms"] - row["timeline_in_ms"] for row in heard) == 10_000
    assert all(envelope["points"] == [] for row in heard for envelope in row["audio_envelopes"])


# ---- speakers --------------------------------------------------------------------------------------
def dress(project, speaker):
    """Every setting a caption track or its speaker can have."""
    project.studio_state["subtitle_track_visibility"] = {speaker: False, "speaker:" + speaker: False, "S02": False}
    SetSpeakerLabelCommand(project, speaker, False).redo()
    set_caption_ripple_command(project, speaker, False).redo()
    speaker_edit_command(project, {speaker, "S02"}, category="game").redo()
    SetSubtitleTrackMetadataCommand(project, speaker, "观众", "ja").redo()
    SetSubtitleTrackMetadataCommand(project, "S02", "路人", "en").redo()
    SetSpeakerRolesCommand(project, decide(project, manual={speaker: "secondary"}), "次要人物").redo()
    project.studio_state["speaker_audio_sources"] = {speaker: dict(lane_id="A1", ordinal=1), "S02": dict(lane_id="A1", ordinal=0)}
    project.studio_state["speaker_track_order"] = [speaker, "S00", "S02"]


@pytest.fixture
def talk(tmp_path):
    project = recording(tmp_path)
    project.speakers = [StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "观众"), StudioSpeaker("S02", "路人")]
    project.cues = [StudioCue(f"c{rank}", rank * 1000, rank * 1000 + 900, f"第{rank}句", f"S0{rank % 3}") for rank in range(9)]
    project.validate()
    ensure_independent_captions(project)
    return project


def settings_of(project, speaker):
    """Where the project names ``speaker``, apart from the reserved name (a new person brings their own) and
    the archive of the captions as they were recognized."""
    return [path for path in named(content(project), {speaker}) if path[:2] != ("generation_metadata", "speaker_names")
            and path[:3] != ("studio_state", "caption_timeline", "source_archive")]


def test_a_deleted_speaker_takes_every_setting_with_them(talk, tmp_path):
    dress(talk, "S01")
    talk.studio_state["locked_speakers"] = ["S02"]          # a locked track is not deleted at all here
    others = settings_of(talk, "S02")
    assert len({path[1] for path in settings_of(talk, "S01") if path[0] == "studio_state"}) == 7
    before = content(talk)
    command = DeleteSubtitleTracksCommand(talk, ["S01"])
    command.redo()
    after = content(talk)
    assert settings_of(talk, "S01") == []
    assert {path[:3] for path in settings_of(talk, "S02")} >= {path[:3] for path in others if path[0] in ("studio_state", "generation_metadata")
                                                             and not isinstance(path[2], int)}
    command.undo()
    assert content(talk) == before
    command.redo()
    assert content(talk) == after
    command.undo()
    again = content(load_project(save_project(talk, tmp_path / "again.2byteproj")))
    assert (again["studio_state"], again["speakers"]) == (before["studio_state"], before["speakers"])


def refuse(*_args):
    raise ValueError("the project does not pass its check")


def test_a_deletion_that_fails_leaves_every_setting(talk, monkeypatch):
    dress(talk, "S01")
    before = content(talk)
    command = DeleteSubtitleTracksCommand(talk, ["S01"])
    with monkeypatch.context() as patch:
        patch.setattr(StateTransaction, "_validate_and_commit", refuse)
        with pytest.raises(ValueError):
            command.redo()
    assert content(talk) == before
    command.redo()
    assert settings_of(talk, "S01") == []


def test_a_video_track_whose_deletion_fails_keeps_every_setting(film, monkeypatch):
    video, lanes = place_dub(film)
    set_everything(film, video, lanes)
    before = content(film)
    command = DeleteTrackCommand(film, "video", video)
    monkeypatch.setattr(StateTransaction, "_validate_and_commit", refuse)
    with pytest.raises(ValueError):
        command.redo()
    assert content(film) == before


def new_person(project, cue):
    page = SimpleNamespace(project=project, _speaker_structure_changed=None)
    person, command = bunny_readback.assign(page, cue, "嘉宾")
    command.redo()
    return person


@pytest.mark.parametrize("hidden", [True, False])
def test_a_new_person_does_not_get_the_number_of_a_merged_speaker(talk, hidden):
    """Merging keeps the old number and its settings: the recognition still goes by it."""
    if hidden:
        talk.studio_state["subtitle_track_visibility"] = {"S01": False}
    speaker_edit_command(talk, {"S01"}, target="S00").redo()
    person = new_person(talk, talk.cues[-1])
    assert person.id == "S03"
    assert layer_visible(talk, talk.cues[-1])
    assert settings_of(talk, person.id) and all(path[0] in ("cues", "speakers") or path[1] == "speaker_track_order"
                                                for path in settings_of(talk, person.id))


@pytest.mark.parametrize("left", [{"subtitle_track_visibility": {"S03": False}}, {"speaker_labels": {"S03": False}},
                                  {"caption_ripple_disabled_speakers": ["S03"]}])
def test_a_project_saved_with_leftovers_does_not_give_them_to_a_new_person(talk, left):
    talk.studio_state.update(left)
    assert new_person(talk, talk.cues[-1]).id == "S04"


def test_on_the_page_undo_and_the_history_bring_back_a_hidden_track(tmp_path, monkeypatch):
    lines = [StudioCue(f"c{i}", i * 200, i * 200 + 150, f"第{i}句", f"S0{i % 2}") for i in range(4)]
    with studio(tmp_path, monkeypatch, cues=lines) as page:
        project, stack = page.project, page.undo_stack
        project.speakers = [StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "观众"), StudioSpeaker("S02", "路人")]
        dress(project, "S01")
        page._subtitle_visibility_changed("S01", False)
        shown = lambda: ("S01" not in page.timeline.hidden_speakers, page._subtitle_track_visibility.get("S01", True),
                         project.studio_state["subtitle_track_visibility"].get("S01", True))
        assert shown() == (False, False, False)
        before, kept = content(project), stack.graph["head"]
        stack.push(DeleteSubtitleTracksCommand(project, ["S01"], page))
        after, deleted = content(project), stack.graph["head"]
        assert shown() == (True, True, True) and settings_of(project, "S01") == []
        stack.undo()
        assert shown() == (False, False, False) and content(project) == before
        stack.redo()
        assert shown() == (True, True, True) and content(project) == after
        # The history panel goes by what was written down about the step, not by the command.
        stack.checkout(kept)
        assert content(project) == before
        stack.checkout(deleted)
        assert content(project) == after
