"""How long the main film is comes from its file, never from where its clips lie on the timeline.

2026-12-27: every save of a project whose main picture ended later on the timeline than the file is long
wrote the timeline's length over the film's, and reading the file again did not put it right.
"""
import json
import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import subtitle_core  # noqa: F401  the product's own import order: this first
from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, SubtitleProject,
                                                film_length_in_doubt, hydrate_media_contract, load_project, save_project)
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_commands import set_cues_timing_offset_command
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_video_clip
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command

LENGTH = 4000
PROBE = dict(duration_ms=LENGTH, width=640, height=360, has_video=True, has_audio=True)


@pytest.fixture
def film(tmp_path):
    path = tmp_path / "film.mp4"
    path.write_bytes(b"x")
    return str(path)


def recording(film):
    project = SubtitleProject(StudioMedia(film), cues=[StudioCue("a", 500, 1500, "one line")])
    hydrate_media_contract(project, PROBE)
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    project.render_settings["_cue_domain"] = "timeline"
    return project


def reopened(project, tmp_path, name="project"):
    return load_project(save_project(project, tmp_path / name))


def lengths(project):
    """Everything that says how long the main film is, the open project's own sequence included."""
    asset = next(asset for asset in project.media_pool if asset.canonical_source == project.media.path)
    return {project.media.duration_ms, asset.duration_ms, project.edit_sequence["source_duration_ms"],
            sequence_of(project).source_duration_ms}


def places(tracks):
    return [(clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms)
            for track in tracks for clip in track.clips]


def edit(project, action, clip=0, **change):
    clip_edit_command(project, "V1", action, clip_id=project.video_tracks[0].clips[clip].id, **change).redo()


def trimmed(project):
    edit(project, "trim", start=1000, end=3000)


def moved_later(project):
    edit(project, "move", start=3000)


def copied_behind(project):
    copy_selection_command(project, ClipSelection(video_ids={project.video_tracks[0].clips[0].id}), LENGTH).redo()


def parted(project):
    edit(project, "split", time_ms=2000)
    edit(project, "move", clip=1, start=5000)


EDITS = pytest.mark.parametrize("change", [trimmed, moved_later, copied_behind, parted])


@EDITS
def test_saving_an_edit_keeps_the_length_of_the_film_and_every_clip(film, tmp_path, change):
    project = recording(film)
    change(project)
    pictures, sounds = places(project.video_tracks), places(project.audio_tracks)
    for _ in range(2):
        project = reopened(project, tmp_path)
        assert lengths(project) == {LENGTH}
        assert (places(project.video_tracks), places(project.audio_tracks)) == (pictures, sounds)


@EDITS
def test_after_reopening_a_clip_reaches_the_end_of_its_file_and_no_further(film, tmp_path, change):
    project = recording(film)
    change(project)
    project = reopened(project, tmp_path)
    clip = project.video_tracks[0].clips[-1]
    start, end = clip.timeline_in_ms, clip.timeline_out_ms + LENGTH - clip.source_out_ms
    with pytest.raises(ValueError, match="超出"):
        edit(project, "trim", clip=-1, start=start, end=end + 1)
    if end > clip.timeline_out_ms:
        edit(project, "trim", clip=-1, start=start, end=end)
    assert project.video_tracks[0].clips[-1].source_out_ms == LENGTH


@EDITS
def test_the_full_recording_is_as_long_as_the_file(film, tmp_path, change):
    project = recording(film)
    change(project)
    project = reopened(project, tmp_path)
    restore_full_sequence_command(project).redo()
    assert places(project.video_tracks[:1]) == [(0, LENGTH, 0, LENGTH)]


# ---- what is about the timeline follows the timeline ------------------------------------------------------------

def with_captions_behind_the_film(film, tmp_path):
    """The film moved 3 s later; most captions now lie after the 4 s the file is long."""
    project = recording(film)
    moved_later(project)
    project.cues = [StudioCue("a", 3500, 4500, "one"), StudioCue("b", 5000, 6000, "two"), StudioCue("c", 6500, 7000, "three")]
    return reopened(project, tmp_path)


def test_captions_moved_together_may_go_as_far_as_the_moved_film(film, tmp_path):
    project = with_captions_behind_the_film(film, tmp_path)
    set_cues_timing_offset_command(project, ["a", "b", "c"], 300).redo()
    assert [(cue.start_ms, cue.end_ms) for cue in project.cues] == [(3800, 4800), (5300, 6300), (6800, 7000)]


def test_the_assistant_moves_captions_as_far_as_the_moved_film(film, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app import bunny_chat
    from twobyteasr.app.bunny_tools import run_turn
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(bunny_chat, "current_page", lambda _window: "字幕工作台")
    page, ready = SubtitleStudioPage(), []
    try:
        monkeypatch.setattr(page.video, "load", lambda *a, **k: None)
        monkeypatch.setattr(page, "_generate_waveform", lambda *a, **k: None)
        path = save_project(with_captions_behind_the_film(film, tmp_path), tmp_path / "assistant")
        page.open_project(path, on_ready=lambda: ready.append(True))
        deadline = time.monotonic() + 20
        while not (ready and page.project is not None) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        window = SimpleNamespace(built_page=lambda name: page if name == "studio" else None)
        result = run_turn(window, [("shift_timing", {"scope": "all", "ms": 300})])
        assert "成功" in result.receipts[0], result.receipts
        assert [(cue.start_ms, cue.end_ms) for cue in page.project.cues] == [(3800, 4800), (5300, 6300), (6800, 7000)]
    finally:
        page.close_page()


def test_captions_in_the_time_of_the_file_stay_inside_the_file(film):
    project = SubtitleProject(StudioMedia(film, duration_ms=LENGTH), cues=[StudioCue("a", 3000, 3900, "one")])
    project.validate()
    set_cues_timing_offset_command(project, ["a"], 300).redo()
    assert [(cue.start_ms, cue.end_ms) for cue in project.cues] == [(3300, LENGTH)]


def test_the_visible_captions_behind_a_moved_film_can_be_prepared(film, tmp_path, monkeypatch):
    from twobyteasr.studio import caption_range_preparation as preparation
    asked, chosen = [], []
    monkeypatch.setattr(preparation, "start_range_preparation", lambda page, start, end: asked.append((start, end)))
    page = SimpleNamespace(project=with_captions_behind_the_film(film, tmp_path),
                           timeline=SimpleNamespace(visible_start_ms=5000, visible_duration_ms=9000))
    preparation.add_preparation_action(page, SimpleNamespace(addAction=lambda text, act: chosen.append(act)))
    chosen[0]()
    assert asked == [(5000, 7000)]


# ---- projects already saved with too long a film ----------------------------------------------------------------

def damaged(film, tmp_path, *, sequence_too, pulled_to=0):
    """The project as earlier builds wrote it: its film 7 s long, its clip pulled out to ``pulled_to`` of the file."""
    project = recording(film)
    moved_later(project)
    path = save_project(project, tmp_path / "damaged")
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["media"]["duration_ms"] = saved["media_pool"][0]["duration_ms"] = 7000
    if sequence_too:
        saved["edit_sequence"]["source_duration_ms"] = 7000
    if pulled_to:
        for row in (saved["edit_sequence"]["segments"][0], saved["video_tracks"][0]["clips"][0], saved["audio_tracks"][0]["clips"][0]):
            row["source_out_ms"], row["timeline_out_ms"] = pulled_to, 3000 + pulled_to
    path.write_text(json.dumps(saved), encoding="utf-8")
    return load_project(path)


@pytest.mark.parametrize("sequence_too", [False, True])
def test_reading_the_file_again_puts_a_length_right_that_was_saved_too_long(film, tmp_path, sequence_too):
    project = damaged(film, tmp_path, sequence_too=sequence_too)
    hydrate_media_contract(project, PROBE)
    assert lengths(project) == {LENGTH}
    assert lengths(reopened(project, tmp_path)) == {LENGTH}


def test_a_clip_past_the_real_end_is_not_cut_and_can_only_get_shorter(film, tmp_path):
    project = damaged(film, tmp_path, sequence_too=True, pulled_to=7000)
    hydrate_media_contract(project, PROBE)
    project = reopened(project, tmp_path)
    assert lengths(project) == {LENGTH}
    assert places(project.video_tracks) == places(project.audio_tracks) == [(0, 7000, 3000, 10_000)]
    assert [(row.source_out_ms, row.timeline_out_ms) for row in sequence_of(project).segments] == [(7000, 10_000)]
    with pytest.raises(ValueError, match="超出"):
        edit(project, "trim", start=3000, end=10_001)
    edit(project, "trim", start=4000, end=10_000)
    assert places(project.video_tracks) == [(1000, 7000, 4000, 10_000)]
    edit(project, "move", start=5000)
    assert places(project.video_tracks) == [(1000, 7000, 5000, 11_000)]
    edit(project, "trim", start=5000, end=8000)
    assert places(project.video_tracks) == places(project.audio_tracks) == [(1000, LENGTH, 5000, 8000)]
    with pytest.raises(ValueError, match="超出"):
        edit(project, "trim", start=5000, end=8001)


def test_reading_another_file_leaves_the_length_of_the_film_alone(film, tmp_path):
    other = tmp_path / "other.mp4"
    other.write_bytes(b"y")
    project = recording(film)
    project.media_pool.append(MediaAsset("other", str(other)))
    hydrate_media_contract(project, dict(PROBE, duration_ms=9000), source_path=str(other), asset_id="other")
    assert next(asset for asset in project.media_pool if asset.asset_id == "other").duration_ms == 9000
    assert lengths(reopened(project, tmp_path)) == {LENGTH}


def test_reading_a_file_that_tells_no_length_keeps_the_saved_one(film, tmp_path):
    project = reopened(recording(film), tmp_path)
    hydrate_media_contract(project, dict(PROBE, duration_ms=0))
    assert lengths(project) == {LENGTH}


def opened_in_the_studio(path, monkeypatch, check):
    """Open ``path`` in the Studio page, let ``check(page)`` look, and tell which files were read for their length."""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio import studio_media_flow
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    read, ready = [], []
    monkeypatch.setattr(studio_media_flow, "probe_media_identity", lambda source: read.append(source) or dict(PROBE))
    page = SubtitleStudioPage()
    try:
        monkeypatch.setattr(page.video, "load", lambda *a, **k: None)
        monkeypatch.setattr(page, "_generate_waveform", lambda *a, **k: None)
        asked = []
        schedule = page._schedule_project_media_probe
        monkeypatch.setattr(page, "_schedule_project_media_probe", lambda *a: (asked.append(a), schedule(*a)))
        answered = []
        page.project_media_probe_ready_signal.connect(lambda *a: answered.append(a))
        page.open_project(path, on_ready=lambda: ready.append(True))
        deadline = time.monotonic() + 20
        while not (ready and page.project is not None and len(answered) == len(asked)) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert ready and len(answered) == len(asked)
        check(page)
    finally:
        page.close_page()
    return read


@pytest.mark.parametrize("sequence_too", [False, True])
def test_opening_a_project_saved_with_too_long_a_film_reads_the_file_again(film, tmp_path, monkeypatch, sequence_too):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert lengths(damaged(film, tmp_path, sequence_too=sequence_too, pulled_to=7000)) != {LENGTH}
    path = tmp_path / "damaged.2byteproj"
    on_disk = path.read_bytes()

    def repaired(page):
        assert lengths(page.project) == {LENGTH}
        assert places(page.project.video_tracks) == places(page.project.audio_tracks) == [(0, 7000, 3000, 10_000)]
        assert page.undo_stack.count() == 0 and path.read_bytes() == on_disk     # only a save writes it
        save_project(page.project, path)

    assert opened_in_the_studio(path, monkeypatch, repaired) == [film]
    assert opened_in_the_studio(path, monkeypatch, lambda page: None) == []       # saved since: nothing left in doubt


@EDITS
def test_a_project_whose_lengths_agree_is_not_in_doubt(film, tmp_path, change):
    project = recording(film)
    change(project)
    assert not film_length_in_doubt(project)
    assert not film_length_in_doubt(reopened(project, tmp_path))


def test_a_project_without_any_length_is_not_in_doubt(film, tmp_path):
    assert not film_length_in_doubt(SubtitleProject(StudioMedia(film)))
    assert not film_length_in_doubt(old_project(film, tmp_path, [cut("a", film, 0, 0, 0, 0)]))


# ---- another film on the main track -----------------------------------------------------------------------------

def test_the_full_recording_of_another_film_leaves_both_films_as_long_as_they_are(film, tmp_path):
    other = tmp_path / "other.mp4"
    other.write_bytes(b"y")
    project = recording(film)
    project.media_pool.append(MediaAsset("other", str(other), duration_ms=60_000,
                                         video_metadata=dict(has_video=True), audio_metadata=dict(has_audio=False)))
    for track in (*project.video_tracks, *project.audio_tracks):
        track.clips.clear()
    add_video_clip(project, "V1", "other", timeline_in_ms=0, source_out_ms=20_000)
    project = reopened(project, tmp_path)
    restore_full_sequence_command(project).redo()

    def as_they_are(project):
        assert {asset.asset_id == "other": asset.duration_ms for asset in project.media_pool} == {False: LENGTH, True: 60_000}
        assert project.media.duration_ms == LENGTH
        assert project.edit_sequence["source_duration_ms"] == sequence_of(project).source_duration_ms == 60_000
        assert places(project.video_tracks[:1]) == [(0, 60_000, 0, 60_000)]
        assert not film_length_in_doubt(project)

    project = reopened(project, tmp_path)
    as_they_are(project)
    hydrate_media_contract(project, PROBE)
    as_they_are(project)
    as_they_are(reopened(project, tmp_path))


# ---- projects so old that they saved no length ------------------------------------------------------------------

def cut(name, source, start, end, at, to):
    return dict(id=name, source_path=source, source_in_ms=start, source_out_ms=end, timeline_in_ms=at, timeline_out_ms=to)


def old_project(film, tmp_path, segments):
    path = tmp_path / "old.2byteproj"
    path.write_text(json.dumps(dict(schema_version=1, project_id="old", media=dict(path=film), cues=[],
                                    edit_sequence=dict(source_path=film, segments=segments))), encoding="utf-8")
    return load_project(path)


@pytest.mark.parametrize("rows, expected", [
    pytest.param([("", 0, 2500, 0, 2500), ("", 3000, LENGTH, 8000, 9000)], LENGTH, id="where its cuts end in the file"),
    pytest.param([("film", 1000, LENGTH, 0, 3000), ("other", 0, 9000, 3000, 12_000)], LENGTH, id="not cuts of another file"),
    pytest.param([("", 0, 0, 0, LENGTH)], LENGTH, id="a cut without a source range"),
    pytest.param([("other", 0, 9000, 0, 9000)], 0, id="only another file"),
])
def test_an_old_project_without_a_length_takes_it_from_the_cuts_of_its_film(film, tmp_path, rows, expected):
    sources = {"film": film, "other": str(tmp_path / "other.mp4"), "": ""}
    project = old_project(film, tmp_path, [cut(str(index), sources[row[0]], *row[1:]) for index, row in enumerate(rows)])
    assert lengths(project) == {expected}


def test_an_old_project_that_tells_nothing_opens_and_is_filled_when_its_file_is_read(film, tmp_path):
    project = old_project(film, tmp_path, [cut("a", film, 0, 0, 0, 0)])
    assert lengths(project) == {0} and places(project.video_tracks) == [(0, 0, 0, 0)]
    hydrate_media_contract(project, PROBE)
    assert lengths(project) == {LENGTH}
    assert places(project.video_tracks) == places(project.audio_tracks) == [(0, LENGTH, 0, LENGTH)]
    assert [(row.source_out_ms, row.timeline_out_ms) for row in sequence_of(project).segments] == [(LENGTH, LENGTH)]
