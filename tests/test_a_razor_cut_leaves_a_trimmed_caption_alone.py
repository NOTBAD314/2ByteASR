"""切開片段不會移動任何畫面，所以下載的字幕也不能變：片段先修剪過、字幕只剩一部分時也一樣。

影片 0–6 秒；第一句 1–3 秒「hello big world」，第二句 3.5–4.5 秒「yes」。
"""
import copy

import pytest

from tests.test_downloaded_captions_follow_the_cut import CUT, edit, three_words, times, to_review, words
from tests.test_measured_words_of_a_download_follow_their_clip import SAID, TEXT, align, everything, later, receipt
from tests.test_each_part_of_a_cut_download_follows_its_own_words import at_speed
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.subtitle_consistency import validate_project
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


@pytest.fixture
def project():
    return align(three_words(1400, 1700))


def review(project):
    return receipt(project).get("review")


@pytest.mark.parametrize("start, end, shown", [(0, 2700, (1000, 2700)), (1040, 6000, (1040, 3000)), (1040, 2700, (1040, 2700))])
@pytest.mark.parametrize("cuts", [(1400,), (2000,), (2650,), (1400, 2000), (2000, 1400), (1100, 1500, 1900, 2300)])
def test_a_trimmed_line_keeps_its_time_and_words(project, start, end, shown, cuts):
    edit(project, "trim", start=start, end=end)
    before = everything(project)
    assert times(project)[TEXT] == shown and words(project) == SAID
    for cut in cuts:
        clips = project.video_tracks[0].clips
        edit(project, "split", clip=next(n for n, c in enumerate(clips) if c.timeline_in_ms < cut < c.timeline_out_ms), time_ms=cut)
        assert everything(project) == before, cut
    assert review(project) == CUT and validate_project(project).ok


def test_a_line_that_was_never_aligned_keeps_its_time_too():
    project = three_words(1400, 1700)
    edit(project, "trim", start=0, end=2700)
    before = everything(project)
    edit(project, "split", time_ms=1400)
    assert everything(project) == before and times(project)[TEXT] == (1000, 2700)


def test_undo_redo_and_reopening_keep_every_value(project, tmp_path):
    edit(project, "trim", start=0, end=2700)
    before = everything(project)
    command = edit(project, "split", time_ms=1400)
    for _ in range(2):
        command.undo()
        assert everything(project) == before and len(project.video_tracks[0].clips) == 1
        command.redo()
        assert everything(project) == before and len(project.video_tracks[0].clips) == 2
    reopened = load_project(save_project(project, tmp_path / "cut.2byteproj"))
    assert times(reopened) == times(project) and words(reopened) == SAID
    edit(reopened, "split", clip=1, time_ms=2000)
    assert times(reopened) == times(project) and words(reopened) == SAID


def test_the_line_goes_with_the_longest_stretch_that_still_plays_on(project):
    """切成三塊再拿走最後一塊：單看是它最長（900 毫秒），但前兩塊還相連、一共 1100 毫秒，字幕留在那裡。"""
    edit(project, "split", time_ms=1500)
    edit(project, "split", clip=1, time_ms=2100)
    edit(project, "move", clip=2, start=8000)
    assert times(project) == {TEXT: (1000, 2100), "yes": (9400, 10400)} and to_review(project) == {TEXT: CUT}


def test_cutting_the_longer_part_again_does_not_send_the_line_to_the_other_part(project):
    edit(project, "split", time_ms=1900)
    edit(project, "move", clip=1, start=8000)
    before = everything(project)
    assert times(project)[TEXT] == (8000, 9100)
    edit(project, "split", clip=1, time_ms=8500)
    assert everything(project) == before


@pytest.mark.parametrize("removed", [(200, 700), (1400, 1700), (1450, 1650), (900, 1500), (2200, 2650)])
def test_a_later_ripple_gives_the_same_line_with_or_without_the_razor_cut(project, removed):
    edit(project, "trim", start=0, end=2700)
    whole = copy.deepcopy(project)
    edit(project, "split", time_ms=1200)
    for each in (project, whole):
        ripple_ranges_command(each, [removed]).redo()
    assert [(cue.text, cue.start_ms, cue.end_ms) for cue in project.cues] == [(cue.text, cue.start_ms, cue.end_ms) for cue in whole.cues]
    assert [words(project, n) for n, _ in enumerate(project.cues)] == [words(whole, n) for n, _ in enumerate(whole.cues)]


def test_both_halves_moved_one_after_the_other_carry_the_line(project):
    edit(project, "trim", start=0, end=2700)
    edit(project, "split", time_ms=1040)
    edit(project, "move", clip=1, start=11040)
    assert times(project)[TEXT] == (11040, 12700) and words(project) == later(SAID, 10000)
    edit(project, "move", clip=0, start=10000)
    assert times(project)[TEXT] == (11000, 12700) and words(project) == later(SAID, 10000)


def assert_same_lines(project, before, rate):
    """變速時切點要取整到素材的一毫秒，後半段的畫面會因此偏一點；字幕跟著畫面，最多差兩次取整。"""
    assert [(text, spoken) for text, _, spoken in lines(project)] == [(text, spoken) for text, _, spoken in before]
    for (text, shown, _), (_, was, _) in zip(lines(project), before):
        assert shown == pytest.approx(was, abs=max(1, 1 / rate)), text


def lines(project):
    return [(cue.text, (cue.start_ms, cue.end_ms), [word for word, _, _ in words(project, n)]) for n, cue in enumerate(project.cues)]


@pytest.mark.parametrize("rate", [0.25, 0.3, 0.5, 0.75, 1.1, 1.5, 2, 3])
@pytest.mark.parametrize("trimmed", [False, True])
def test_a_razor_cut_does_not_shorten_a_line_at_another_speed(rate, trimmed):
    """慢速時一毫秒的素材佔好幾毫秒，兩半換算後的時間對不準；片段的邊緣仍然相連，字幕就不能變短。"""
    for cut in range(round(1500 / rate), round(1500 / rate) + 12):
        project = align(at_speed(rate), [(word, round(a / rate), round(b / rate)) for word, a, b in SAID])
        if trimmed:
            edit(project, "trim", start=0, end=round(2700 / rate))
        before = lines(project)
        edit(project, "split", time_ms=cut)
        assert_same_lines(project, before, rate)


@pytest.mark.parametrize("rate", [0.25, 0.3, 0.5])
def test_downloaded_word_starts_survive_a_razor_cut_in_a_slowed_clip(rate):
    for cut in range(round(1500 / rate), round(1500 / rate) + 12):
        project = at_speed(rate)
        before = lines(project)
        assert before[0][2] == ["hello", "big", "world"]
        edit(project, "split", time_ms=cut)
        edit(project, "split", clip=1, time_ms=cut + round(700 / rate) + 1)
        assert_same_lines(project, before, rate)
