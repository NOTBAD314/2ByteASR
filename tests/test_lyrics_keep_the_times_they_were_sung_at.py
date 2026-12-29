"""對齊好的歌詞加進工程之後，怎麼搬、怎麼剪，每個字都還在唱到它的那一刻；說不準的時候就平均分配，不亂猜。"""
import copy
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio import studio_lyrics_alignment as lyrics
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
from twobyteasr.timeline.studio_caption_timeline import KEY, ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand

LINES = ("you and me again", "sing it one more time")
SUNG = (((0, 1000), (1000, 1200), (1200, 1400), (1400, 2000)),                      # 第一個字拖得很長
        ((3000, 3100), (3100, 3300), (3300, 4500), (4500, 4600), (4600, 5000)))
MEASURED = [dict(text=line, start_ms=words[0][0], end_ms=words[-1][1],
                 words=[dict(start_ms=a, end_ms=b, posterior=.9) for a, b in words]) for line, words in zip(LINES, SUNG)]
AT = 20_000
FIRST = [20_000, 21_000, 21_200, 21_400, 22_000]
SECOND = [23_000, 23_100, 23_300, 24_500, 24_600, 25_000]


def film(opened=True):
    """``opened``：和工作室打開工程後一樣，字幕已經有自己的時間紀錄。"""
    project = SubtitleProject(StudioMedia("D:/song.mp4", duration_ms=60_000), cues=[StudioCue("talk", 0, 1000, "大家好")])
    if opened:
        ensure_independent_captions(project)
    else:
        project.render_settings["_cue_domain"] = "timeline"
    project.validate()
    return project


def add_lyrics(project):
    request = SimpleNamespace(points=(AT, AT + 10_000), lines=LINES, enhance_voice=False)
    command = ImportSubtitlesCommand(project, lyrics._import_plan(project, request, copy.deepcopy(MEASURED)))
    command.redo()
    return command


def line(project, text=LINES[0]):
    return next(cue for cue in project.cues if cue.text == text)


def sung_at(project, cue):
    timing = karaoke_timing.realign(project, cue)
    return [cue.start_ms + mark for mark in timing["marks"]], timing["source"]


def move(project, cue, start=0, end=0):
    command = SetCueFieldsCommand(project, cue.id, {"start_ms": cue.start_ms + start, "end_ms": cue.end_ms + end}, "調整字幕")
    command.redo()
    return command


@pytest.mark.parametrize("opened", [True, False])
def test_lyrics_go_in_come_out_and_go_in_again_without_a_trace(opened):
    project = film(opened)

    def everything():
        saved = copy.deepcopy(project.to_dict())
        saved.pop("updated_at")
        saved["generation_metadata"].pop("speaker_names", None)     # 每次存檔都會登記當時有哪些軌道名，復原也不拿掉；匯入字幕檔一樣
        return saved
    before = everything()
    command = add_lyrics(project)
    added = everything()
    assert [cue.text for cue in project.cues] == ["大家好", *LINES]
    command.undo()
    assert everything() == before
    command.redo()
    assert everything() == added


def test_adding_lyrics_leaves_the_words_of_other_captions_alone():
    """沒有時間紀錄的工程不會因為加了歌詞，讓別的字幕從此被當成「沒有字的時間」。"""
    project = film(opened=False)
    assert KEY not in project.studio_state
    add_lyrics(project)
    assert KEY not in project.studio_state


@pytest.mark.parametrize("opened", [True, False])
@pytest.mark.parametrize("text, times", [(LINES[0], FIRST), (LINES[1], SECOND)])
@pytest.mark.parametrize("way", [-18_000, -300, 0, 300, 25_000])
def test_every_line_keeps_its_words_wherever_it_is_put(opened, text, times, way):
    project = film(opened)
    add_lyrics(project)
    command = move(project, line(project, text), way, way)
    assert sung_at(project, line(project, text)) == ([time + way for time in times], "lyrics")
    command.undo()
    assert sung_at(project, line(project, text)) == (times, "lyrics")


@pytest.mark.parametrize("start, end, times", [
    (0, 500, [*FIRST[:-1], 22_000]), (0, -200, [*FIRST[:-1], 21_800]), (-400, 0, FIRST), (300, 0, [20_300, *FIRST[1:]])])
def test_a_line_that_is_moved_and_then_made_longer_or_shorter(start, end, times):
    """只改一邊的長度，字還是在原來唱的那一刻；先搬再改也一樣。"""
    for way in (0, 5000):
        project = film()
        add_lyrics(project)
        if way:
            move(project, line(project), way, way)
        move(project, line(project), start, end)
        assert sung_at(project, line(project)) == ([time + way for time in times], "lyrics")


def test_a_cut_before_the_song_and_a_saved_file_keep_the_times(tmp_path):
    project = film()
    add_lyrics(project)
    ripple_ranges_command(project, [(5000, 9000)]).redo()
    move(project, line(project), 700, 700)
    project = load_project(save_project(project, tmp_path / "song.2byteproj"))
    move(project, line(project), 0, 400)
    assert sung_at(project, line(project)) == ([time - 3300 for time in FIRST], "lyrics")
    assert sung_at(project, line(project, LINES[1])) == ([time - 4000 for time in SECOND], "lyrics")


def test_a_copy_is_sung_where_it_was_pasted():
    project = film()
    add_lyrics(project)
    move(project, line(project), 1000, 1000)
    data = capture_captions(project, {line(project).id})
    paste = PasteCaptionsCommand(project, data, 40_000)
    paste.redo()
    pasted = next(cue for cue in project.cues if cue.id in paste.ids)
    assert pasted.start_ms == 40_000 and sung_at(project, pasted) == ([time + 20_000 for time in FIRST], "lyrics")
    assert sung_at(project, line(project)) == ([time + 1000 for time in FIRST], "lyrics")


def test_a_line_whose_middle_was_cut_out_is_spread_evenly():
    """刀口兩邊的字不再是同一個時鐘，舊時間不能再用。"""
    project = film()
    add_lyrics(project)
    ripple_ranges_command(project, [(20_500, 21_300)]).redo()
    cue = line(project)
    times, source = sung_at(project, cue)
    assert (cue.start_ms, cue.end_ms) == (20_000, 21_200)
    assert source == "even" and times[0] == 20_000 and times[-1] == 21_200


def older_file(start, end):
    """1.1.5 到 1.2.1 加進去的歌詞：沒有搬動紀錄，只有當時量到的時間和字幕現在的位置。"""
    project = film(opened=False)
    add_lyrics(project)
    cue = line(project)
    cue.start_ms, cue.end_ms = start, end
    return sung_at(project, cue)


@pytest.mark.parametrize("start, end, times", [
    (30_000, 32_000, [time + 10_000 for time in FIRST]),           # 整句搬走
    (20_000, 22_600, FIRST), (19_500, 22_000, FIRST),              # 只改了一邊
    (19_900, 22_300, FIRST)])                                      # 兩邊都拉長，唱的那一段還完整在裡面
def test_lyrics_of_an_older_version_are_read_when_it_is_clear_what_happened(start, end, times):
    assert older_file(start, end) == (times, "lyrics")


def test_lyrics_of_an_older_version_are_not_guessed_at():
    times, source = older_file(30_000, 33_000)                      # 搬過也改過長度：不知道字在哪裡
    assert source == "even" and times == sorted(set(times)) and (times[0], times[-1]) == (30_000, 33_000)
