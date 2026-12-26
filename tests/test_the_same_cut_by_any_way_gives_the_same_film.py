"""同一段刪除，不管用 Q/W、波紋刪除還是文稿粗剪來做，畫面、聲音、字幕、入出點與標記都要一樣，而且都能一步復原。"""
import copy
import random
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit, QWidget

from tests.test_a_long_row_of_edits_leaves_a_sound_project import film as long_film
from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import film
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.studio.ai_rough_cut import get_rough_cut_marks, set_cue_cut_mark
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of, store_sequence
from twobyteasr.timeline.timeline_markers import add_or_edit

APP = QApplication.instance() or QApplication([])


def captions(project):
    """每句字幕與逐字時間；被切成兩半的後半句編號是隨機的，不比。"""
    shown = project.generation_metadata.get("translations", {})
    return [(cue.start_ms, cue.end_ms, cue.text, cue.speaker_id, shown.get(cue.id),
             [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]]) for cue in project.cues]


def pieces(tracks):
    return [sorted((clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in track.clips) for track in tracks]


def look(project):
    sequence = sequence_of(project)
    return dict(captions=captions(project), picture=pieces(project.video_tracks), sound=pieces(project.audio_tracks),
                points=(sequence.in_point_ms, sequence.out_point_ms))


def notes(project):
    return [(marker.id, marker.time_ms) for marker in sequence_of(project).markers]


def put(project, *times, points=(None, None)):
    sequence = sequence_of(project)
    sequence.in_point_ms, sequence.out_point_ms = points
    sequence.markers = [TimelineMarker(f"at {time}", time, "标记") for time in times]
    store_sequence(project, sequence)
    return project


def with_music(seed):
    """長片加一條和畫面沒有連結的配樂，並設好入出點。"""
    project = put(long_film(random.Random(seed)), points=(3000, 40_000))
    project.audio_tracks.append(AudioTrack("bgm", "音乐", clips=[AudioClip("song", project.media_pool[0].asset_id, 1000, 50_000, 2000, 51_000)]))
    return project


# ---------------------------------------------------------------- 幾個入口，同一個結果

@pytest.mark.parametrize("seed", range(12))
def test_ripple_delete_and_the_script_cut_agree(seed):
    rng = random.Random(seed)
    edges = sorted(rng.sample(range(500, 59_000), 2 * rng.randrange(1, 4)))
    ranges = list(zip(edges[::2], edges[1::2]))
    gone = sum(end - start for start, end in ranges)
    by_key, by_script, one_by_one = (with_music(seed) for _ in range(3))
    before = copy.deepcopy(by_script.to_dict())
    ripple_ranges_command(by_key, ranges, include_independent_audio=True).redo()
    command = rough_cut_apply_command(by_script, ranges)
    command.redo()
    for start, end in reversed(ranges):
        ripple_ranges_command(one_by_one, [(start, end)], include_independent_audio=True).redo()
    assert look(by_key) == look(by_script) == look(one_by_one)
    picture = look(by_script)["picture"][0]
    assert picture[-1][1] == 60_000 - gone and all(left[1] == right[0] for left, right in zip(picture, picture[1:]))
    command.undo()
    assert not differences(before, by_script.to_dict())


@pytest.mark.parametrize("action, at, removed", [("ripple_start", 7000, (0, 7000)), ("ripple_end", 41_000, (41_000, 60_000))])
def test_trimming_at_the_playhead_is_the_same_as_deleting_that_stretch(action, at, removed):
    trimmed, deleted = film(), film()
    for project in (trimmed, deleted):
        put(project, points=(3000, 42_000))
    playhead_edit_command(trimmed, action, at).redo()
    ripple_ranges_command(deleted, [removed]).redo()
    assert look(trimmed) == look(deleted)
    assert sequence_of(trimmed).in_point_ms == (0 if action == "ripple_start" else 3000)
    assert sequence_of(trimmed).out_point_ms == (35_000 if action == "ripple_start" else 41_000)


# ---------------------------------------------------------------- 時間軸上的標記

NOTES = (0, 5000, 9000, 20_000, 44_000)
LEFT_BEHIND = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "Q、W、波紋刪除之後，時間軸上的標記留在原來的時間，指到別的畫面；用文稿粗剪刪同一段、或插入定格時，標記會跟著移"))


@pytest.mark.parametrize("cut", [
    lambda project: rough_cut_apply_command(project, [(8000, 10_000), (25_000, 28_000)]),
    pytest.param(lambda project: ripple_ranges_command(project, [(8000, 10_000), (25_000, 28_000)], include_independent_audio=True),
                 marks=LEFT_BEHIND)], ids=["script cut", "ripple delete"])
def test_a_note_stays_on_the_moment_it_was_put_on(tmp_path, cut):
    project = put(film(), *NOTES)
    before = notes(project)
    command = cut(project)
    command.redo()
    moved = [("at 0", 0), ("at 5000", 5000), ("at 9000", 8000), ("at 20000", 18_000), ("at 44000", 39_000)]
    assert notes(project) == moved
    project.media.path = ""
    assert notes(load_project(save_project(project, tmp_path / "a.2byteproj"))) == moved
    command.undo()
    assert notes(project) == before


@LEFT_BEHIND
def test_a_note_follows_when_the_beginning_is_trimmed():
    project = put(film(), 20_000)
    playhead_edit_command(project, "ripple_start", 5000).redo()
    assert next(cue for cue in project.cues if cue.id == "pass2").start_ms == 15_000
    assert notes(project) == [("at 20000", 15_000)]


def test_marks_of_other_captions_survive_a_script_cut():
    """只剪「看这边」那一句：另一句的待剪標記要留著；復原後兩個標記都回來。"""
    project = put(film(), *NOTES)
    for key in ("pass1", "pass3"):
        set_cue_cut_mark(project, key, marked=True)
    before = copy.deepcopy(project.to_dict())
    command = rough_cut_apply_command(project, [(5000, 5750)], cue_ids=["pass1"])
    command.redo()
    assert set(get_rough_cut_marks(project)) == {"pass3"} and "pass1" not in {cue.id for cue in project.cues}
    after = copy.deepcopy(project.to_dict())
    command.undo()
    assert set(get_rough_cut_marks(project)) == {"pass1", "pass3"} and not differences(before, project.to_dict())
    command.redo()
    assert not differences(after, project.to_dict())


# ---------------------------------------------------------------- 按 M 加標記、再按一次改名稱與顏色

@pytest.fixture
def page():
    widget = QWidget()
    widget.project, widget.undo_stack = film(), QUndoStack()
    widget.timeline = SimpleNamespace(playhead_ms=20_000)
    widget._sequence_changed = lambda *_: None
    yield widget
    widget.undo_stack.clear()
    widget.deleteLater()


def test_pressing_the_key_twice_names_the_same_note(page):
    assert add_or_edit(page) is True
    page.timeline.playhead_ms = 20_001
    assert add_or_edit(page) is True                         # 隔一毫秒就是另一個標記
    page.timeline.playhead_ms = 20_000
    dialog = add_or_edit(page)
    assert isinstance(dialog, QDialog) and page.undo_stack.count() == 2
    dialog.findChild(QLineEdit).setText(" 笑点 ")
    dialog.findChild(QComboBox).setCurrentText("绿色")
    next(button for button in dialog.findChildren(QWidget) if button.metaObject().className() == "QDialogButtonBox").accepted.emit()
    first, second = sequence_of(page.project).markers
    assert (first.time_ms, first.label, first.kind) == (20_000, "笑点", "#48be94") and (second.time_ms, second.label) == (20_001, "标记")
    page.undo_stack.undo()
    assert [marker.label for marker in sequence_of(page.project).markers] == ["标记", "标记"]


@pytest.mark.parametrize("meanwhile", ["taken back", "another project"])
def test_a_note_that_went_while_naming_it_is_not_brought_back(page, meanwhile):
    add_or_edit(page)
    dialog = add_or_edit(page)
    dialog.findChild(QLineEdit).setText("笑点")
    first = page.project
    if meanwhile == "taken back":
        page.undo_stack.undo()
    else:
        page.project = put(film(), 20_000)
    steps = page.undo_stack.count()
    next(button for button in dialog.findChildren(QWidget) if button.metaObject().className() == "QDialogButtonBox").accepted.emit()
    assert page.undo_stack.count() == steps
    assert [marker.label for marker in sequence_of(page.project).markers] == ([] if meanwhile == "taken back" else ["标记"])
    assert "笑点" not in [marker.label for marker in sequence_of(first).markers]
