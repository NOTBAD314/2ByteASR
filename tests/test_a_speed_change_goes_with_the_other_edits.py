"""變速夾在別的操作中間：歌詞、有兩條聲音的片段換軌、剪過又合併的字幕、拆開說話人、清空的字幕、0.9 版藏起來的人。

先變速再做別的，和先做別的再變速，結果要一樣；回到原速就和從沒變過速一樣；歷史跳得到每一步。
"""
import copy
import sys
from fractions import Fraction

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from tests import test_a_history_jump_keeps_the_cut_mark as joined
from tests import test_lyrics_keep_the_times_they_were_sung_at as song
from tests import test_people_hidden_by_0_9_come_back_to_their_place as hidden
from tests import test_split_after_one_person_gives_the_lines_back as people
from tests.speed_page import speed_page
from tests.sync_marks import document, film as film_with_two_sounds, view
from tests.test_a_clip_at_another_speed_keeps_everything_in_step import do, film, in_step, main, seen, words
from tests.test_every_sound_goes_to_the_other_track import drag, heard, second
from tests.test_history_returns_to_every_step import BOTH
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.clip_speed import restore_speed_command, set_duration_command, set_speed_command
from twobyteasr.timeline.clip_speed_batch import SPEED, TOTAL, plan, speed_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.studio_edit_sequence import sequence_of

APP = QApplication.instance() or QApplication([])


def unlocked(project):
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    return project


# ---------------------------------------------------------------- 剪過、合併、再剪：歷史跳轉

def quick(speed, number=0):
    return lambda project: set_speed_command(project, unlocked(project).video_tracks[0].clips[number].id, speed)


def slow_all(project):
    return speed_command(project, plan(unlocked(project), [clip.id for clip in project.video_tracks[0].clips], SPEED, "3/4"))


def back(project):
    return speed_command(project, plan(unlocked(project), [clip.id for clip in project.video_tracks[0].clips], SPEED, 1))


HISTORY = {
    "fast, joined to a cut one": (quick("3/2"), *joined.WAYS["joined to a cut one"]),
    "joined, fast, then cut": (joined.through, joined.join, quick("2"), joined.most),
    "joined and cut, then slow and back": (*joined.WAYS["joined to a cut one"], slow_all, back),
    "a speed between every two": (joined.through, slow_all, joined.join, quick("5/3"), joined.most, back),
    "two clocks and a speed": (joined.pause, quick("4/3"), joined.join, joined.most, back),
}


@BOTH
@pytest.mark.parametrize("name", HISTORY)
def test_every_step_is_reached_with_a_speed_in_between(tmp_path, name, managed):
    project, stack, steps = joined.edited(tmp_path, managed, HISTORY[name])
    assert len(steps) == len(HISTORY[name]) + 1
    joined.reaches_every_step(project, stack, steps)
    if managed:
        project = opened(save_project(project, tmp_path / "again.2byteproj"))
        joined.reaches_every_step(project, joined.workspace(project)[1], steps)


# ---------------------------------------------------------------- 有兩條聲音的片段換軌

def x(project):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == "x")


def sounds_of_x(project):
    """每一條聲音現在在哪裡、放來源的哪一段、多快、多大聲。"""
    return sorted((max(lane.stream_ordinal or 0, 0), clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms,
                   clip.playback_rate, clip.gain_db) for lane in project.audio_tracks for clip in lane.clips if clip.linked_video_clip_id == "x")


@pytest.mark.parametrize("target", ["V3", ""], ids=["to a track", "to a new track"])
@pytest.mark.parametrize("speed", ["1/2", "5/2", "8"])
def test_both_sounds_go_to_the_other_track_at_the_speed_of_the_picture(tmp_path, speed, target):
    first, then = film_with_two_sounds(tmp_path), film_with_two_sounds(tmp_path)
    for project in (first, then):
        project.video_tracks[1].clips = [clip for clip in project.video_tracks[1].clips if clip.id == "x"]     # 後面留空位給慢放
        for lane in project.audio_tracks:
            lane.clips = [clip for clip in lane.clips if clip.asset_id != "z"]
        project.validate()
        second(project).clips[0].gain_db = -9.
    before = document(first)
    commands = [do(first, set_speed_command, "x", speed), drag(first, target=target)]
    drag(then, target=target)
    do(then, set_speed_command, "x", speed)
    length = round(6000 / Fraction(speed))
    assert sounds_of_x(first) == sounds_of_x(then) == [(0, 11_500, 11_500 + length, 1000, 7000, float(Fraction(speed)), 0.),
                                                       (1, 11_500, 11_500 + length, 1000, 7000, float(Fraction(speed)), -9.)]
    assert heard(first) == heard(then) and {stream for stream, _at in heard(first)} == {0, 1}
    after = document(first)
    for command in reversed(commands):
        command.undo()
    assert document(first) == before
    for command in commands:
        command.redo()
    assert document(first) == after
    assert heard(load_project(save_project(first, tmp_path / "saved.2byteproj"))) == heard(then)
    do(first, restore_speed_command, "x")
    plain = film_with_two_sounds(tmp_path)
    second(plain).clips[0].gain_db = -9.
    drag(plain, target=target)
    assert heard(first) == heard(plain)


def test_both_sounds_and_the_picture_move_on_together_when_the_film_below_changes(tmp_path):
    project = film_with_two_sounds(tmp_path)
    drag(project)
    start = x(project).timeline_in_ms
    do(project, set_speed_command, project.video_tracks[0].clips[0].id, 2)
    assert x(project).timeline_in_ms == start // 2 and x(project).playback_rate == 1
    assert [row[:3] for row in sounds_of_x(project)] == [(stream, start // 2, start // 2 + 6000) for stream in (0, 1)]


# ---------------------------------------------------------------- 對齊好的歌詞

def sing(project, *steps):
    for step in steps:
        step(project)
    return [song.sung_at(project, song.line(project, text)) for text in song.LINES]


def lyrics_at(speed):
    return lambda project: do(project, set_speed_command, unlocked(project).video_tracks[0].clips[0].id, speed)


def close(found, wanted, off=.51):
    for (times, source), right in zip(found, wanted):
        assert source == "lyrics" and all(abs(time - want) <= off for time, want in zip(times, right)), (times, [float(w) for w in right])


@pytest.mark.parametrize("speed", ["1/3", "3/2", "2", "8"])
def test_aligned_lyrics_are_sung_at_the_new_speed_moved_or_not(speed, tmp_path):
    ratio = Fraction(speed)
    project = song.film()
    song.add_lyrics(project)
    close(sing(project, lyrics_at(speed)), [[time / ratio for time in times] for times in (song.FIRST, song.SECOND)])
    song.move(project, song.line(project), -700, -700)                      # 搬開一句，再換一次速度，再回原速
    moved = [time / ratio - 700 for time in song.FIRST]
    close(sing(project), [moved, [time / ratio for time in song.SECOND]])
    project = load_project(save_project(project, tmp_path / "song.2byteproj"))
    close(sing(project, lyrics_at(1)), [[time * ratio for time in moved], song.SECOND], off=.51 + float(ratio))


@pytest.mark.parametrize("speed", ["1/2", "3"])
def test_lyrics_added_to_a_clip_at_another_speed_come_back_with_it(speed):
    """在變速過的片段上對齊：量到的就是那時時間軸上的時刻；回到原速，跟著聲音走。"""
    ratio = Fraction(speed)
    project = unlocked(song.film())
    if ratio < 1:
        lyrics_at(speed)(project)
        song.add_lyrics(project)
        close(sing(project), [song.FIRST, song.SECOND])
        close(sing(project, lyrics_at(1)), [[time * ratio for time in times] for times in (song.FIRST, song.SECOND)])
        return
    do(project, playhead_edit_command, "split", 57_000)                     # 前半快三倍，歌在原速的後半
    do(project, set_duration_command, project.video_tracks[0].clips[0].id, round(57_000 / ratio))
    song.add_lyrics(project)
    close(sing(project), [song.FIRST, song.SECOND])
    do(project, restore_speed_command, project.video_tracks[0].clips[0].id)
    later = 57_000 - round(57_000 / ratio)
    close(sing(project), [[time + later for time in times] for times in (song.FIRST, song.SECOND)])


def test_lyrics_go_in_and_out_between_two_speeds_and_the_history_keeps_its_steps(tmp_path):
    """歌詞軌的名稱進了歷史也存得了檔、撤銷得了。登記過的軌道名，復原也不拿掉，和匯入字幕檔一樣，所以不比。"""
    def content(project):
        saved = joined.content(project)
        saved["generation_metadata"].pop("speaker_names", None)
        return saved
    project = unlocked(song.film())
    _page, stack = joined.workspace(project)
    steps = {joined.head(project): content(project)}
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand

    def add(project):
        request = song.SimpleNamespace(points=(song.AT, song.AT + 10_000), lines=song.LINES, enhance_voice=False)
        return ImportSubtitlesCommand(project, song.lyrics._import_plan(project, request, copy.deepcopy(song.MEASURED)))
    for step in (quick("3/2"), add, quick("1/2"), lambda project: ripple_ranges_command(project, [(1000, 5000)]), back):
        stack.push(step(project))
        steps[joined.head(project)] = content(project)
    for node in (*reversed(steps), *steps, *list(steps)[::2], *list(steps)[1::2]):
        assert joined.head(project) == node or stack.checkout(node)
        assert content(project) == steps[node]
    while stack.canUndo():
        stack.undo()
        assert content(project) == steps[joined.head(project)]
    save_project(project, tmp_path / "song.2byteproj")


# ---------------------------------------------------------------- Q、W 夾在兩次變速中間

@pytest.mark.parametrize("managed", [False, True], ids=["plain", "from file"])
@pytest.mark.parametrize("first, then", [("3/2", "1/2"), ("1/3", "5"), ("8", 1)])
def test_q_and_w_between_two_speeds(first, then, managed, tmp_path):
    """切點選在來源也是整數毫秒的地方；來源只存整數毫秒，切在別處會差不到一毫秒的播放時間。"""
    project = film(tmp_path if managed else None)
    before, commands = document(project), []
    for step in (lambda: do(project, set_speed_command, main(project), first),
                 lambda: do(project, playhead_edit_command, "split", 876_000),
                 lambda: do(project, playhead_edit_command, "ripple_start", 882_000),
                 lambda: do(project, playhead_edit_command, "ripple_end", 870_000),
                 lambda: do(project, speed_command, plan(project, [clip.id for clip in project.video_tracks[0].clips], SPEED, then))):
        commands.append(step())
        in_step(project)
    after = document(project)
    for command in reversed(commands):
        command.undo()
    assert document(project) == before
    for command in commands:
        command.redo()
    assert document(project) == after


# ---------------------------------------------------------------- 說話人拆開、清空、藏起來

def test_whoever_is_split_off_after_a_speed_has_their_lines_where_they_are_said():
    project, plain = unlocked(people.film()), unlocked(people.film())
    people.confirm(project)
    for each in (project, plain):
        do(each, set_speed_command, main(each), "5/4")
        do(each, ripple_ranges_command, [(9000, 9900)])
    people.split(project, "GUEST")
    people.split(project, "PASSER")
    assert [(cue.start_ms, cue.end_ms, cue.speaker_id) for cue in project.cues] == [
        (cue.start_ms, cue.end_ms, cue.speaker_id) for cue in plain.cues]
    do(project, set_speed_command, main(project), 1), do(plain, set_speed_command, main(plain), 1)
    assert [(cue.start_ms, cue.end_ms) for cue in project.cues] == [(cue.start_ms, cue.end_ms) for cue in plain.cues]


def test_whoever_is_ignored_after_the_confirmation_comes_back_at_the_new_speed():
    project, plain = unlocked(people.film()), unlocked(people.film())
    people.confirm(project)
    people.split(project, "GUEST", "ignore")
    for each in (project, plain):
        do(each, set_speed_command, main(each), "2")
        do(each, ripple_ranges_command, [(200, 900)])
        do(each, set_speed_command, main(each, 1), "2/3")
    people.split(project, "GUEST")
    people.split(project, "PASSER")
    assert [(cue.start_ms, cue.end_ms, cue.speaker_id) for cue in project.cues] == [
        (cue.start_ms, cue.end_ms, cue.speaker_id) for cue in plain.cues]


@pytest.mark.parametrize("managed", [False, True], ids=["plain", "from file"])
def test_a_caption_that_was_emptied_goes_along_and_has_its_words_again(managed, tmp_path):
    project, plain = (film(folder) for folder in ((_new(tmp_path, "a"), _new(tmp_path, "b")) if managed else (None, None)))
    empty = do(project, SetCueFieldsCommand, "c3", {"text": ""}, "清空")
    fast = [do(each, set_speed_command, main(each), "3/2") for each in (project, plain)][0]
    assert [(cue.start_ms, cue.end_ms) for cue in view(project).cues] == [(cue.start_ms, cue.end_ms) for cue in view(plain).cues]
    fast.undo()
    empty.undo()
    do(project, set_speed_command, main(project), "3/2")
    assert words(project) == words(plain) and same(project) == same(plain)
    in_step(project)


def same(project):
    """兩個工程各有自己的編號；外觀的代數每改一次字就加一，復原也不減。"""
    saved = seen(project)
    saved.pop("project_id")
    saved["generation_metadata"].pop("speaker_names", None)
    for cue in saved["cues"]:
        cue.pop("appearance_generation", None)
    return saved


def _new(folder, name):
    (folder / name).mkdir()
    return folder / name


def test_people_hidden_by_0_9_follow_a_speed_once_they_are_back(tmp_path):
    ranges = [(500, 2500)]
    old = hidden.reopened(hidden.cut(hidden.hide(hidden.film(), "SHY", "PASSER"), ranges), tmp_path / "old.2byteproj")
    plain = hidden.cut(hidden.film(), ranges)
    for project in (old, plain):
        unlocked(project)
        clips = [clip.id for clip in project.video_tracks[0].clips]
        speed_command(project, plan(project, clips, TOTAL, 9_333)).redo()
        do(project, ripple_ranges_command, [(4000, 4500)])
    assert hidden.lines(old) == hidden.lines(plain)
    assert hidden.lines(hidden.reopened(old, tmp_path / "new.2byteproj")) == hidden.lines(plain)


# ---------------------------------------------------------------- 關掉頁面

@pytest.mark.parametrize("fast", [False, True], ids=["another edit", "a speed"])
def test_a_page_that_is_closed_goes_away_without_an_error(tmp_path, monkeypatch, fast):
    """頁面收掉時，撤銷堆疊還會說一次「步數變了」；速度卡那時不能再去問它。"""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: errors.append(error))
    with speed_page(tmp_path, monkeypatch) as page:
        clips = [clip.id for clip in page.project.video_tracks[0].clips]
        page.undo_stack.push(speed_command(page.project, plan(page.project, clips, SPEED, 2)) if fast
                             else SetCueFieldsCommand(page.project, "c0", {"text": "改過"}, "字幕"))
        assert page.undo_stack.index() == 1
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    assert errors == []
