"""對齊好的歌詞要真的進到工程裡；之後不管字幕搬到哪裡，每個字的時間都要跟著走。"""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

from tests.studio_layers import studio
from tests.test_w2e_object_mask_and_tracking import await_gui
from twobyteasr.projects.project_range import set_range
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio import studio_lyrics_alignment as lyrics
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand

LINE = "you and me again"
WORDS = ((0, 1000), (1000, 1200), (1200, 1400), (1400, 2000))            # 第一個字拖得很長
MEASURED = [dict(text=LINE, start_ms=0, end_ms=2000, words=[dict(start_ms=a, end_ms=b, posterior=.9) for a, b in WORDS])]

not_added = pytest.mark.xfail(strict=True, raises=(KeyError, AssertionError),
                              reason="已知缺陷：加入對齊好的歌詞時找不到檔案路徑就中斷，一句都沒有加進去")
left_behind = pytest.mark.xfail(strict=True, raises=AssertionError,
                                reason="已知缺陷：字幕搬動之後，重新對齊仍用搬動前的時間，前面的字全部擠成 0.01 秒")


def film():
    project = SubtitleProject(StudioMedia("D:/song.mp4", duration_ms=60_000), cues=[StudioCue("talk", 0, 1000, "大家好")])
    project.render_settings["_cue_domain"] = "timeline"
    project.validate()
    return project


def matched(project, start=20_000):
    request = SimpleNamespace(points=(start, start + 10_000), lines=(LINE,), enhance_voice=False)
    return lyrics._import_plan(project, request, MEASURED)


@not_added
def test_matched_lyrics_are_added_as_their_own_track_and_can_be_taken_back(tmp_path):
    project = film()
    command = ImportSubtitlesCommand(project, matched(project))
    command.redo()
    kept = load_project(save_project(project, tmp_path / "song.2byteproj"))
    assert [(cue.start_ms, cue.end_ms, cue.text) for cue in kept.cues] == [(0, 1000, "大家好"), (20_000, 22_000, LINE)]
    assert kept.cues[1].speaker_id != kept.cues[0].speaker_id
    command.undo()
    assert [cue.text for cue in project.cues] == ["大家好"]


@not_added
def test_the_window_puts_the_lyrics_on_the_timeline(tmp_path, monkeypatch):
    """真實工作室頁面：選範圍、貼歌詞、等對齊完成、按「新增歌词轨道」。"""
    (tmp_path / "model").mkdir()
    (tmp_path / "model" / "model.safetensors").write_bytes(b"x")
    monkeypatch.setattr(lyrics, "_model_dir", lambda: tmp_path / "model")
    monkeypatch.setattr(lyrics, "_draft_model_dir", lambda: None)
    measured = [dict(text=LINE, start_ms=0, end_ms=400, words=[dict(start_ms=a // 5, end_ms=b // 5, posterior=.9) for a, b in WORDS])]
    monkeypatch.setattr(lyrics, "_run_job", lambda *_args, **_kwargs: measured)

    def accept(dialog):
        box = dialog.findChild(QPlainTextEdit)
        if not box.isReadOnly():
            box.setPlainText(LINE)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, "exec", accept)
    with studio(tmp_path, monkeypatch) as page:
        set_range(page.project, 0, 800)
        settle(page)
        told = []
        monkeypatch.setattr(page, "_show_studio_hint", lambda *message, **_kwargs: told.append(message))
        lyrics.show(page)
        await_gui(lambda: not page._local_lyrics_busy, lambda: "still working", seconds=20)
        if told:
            pytest.fail(f"沒有走到加入歌詞那一步：{told}")
        assert [cue.text for cue in page.project.cues if cue.text == LINE] == [LINE]


def settle(page):
    """等開啟工程後的背景更新停下來；對齊途中工程有變化，視窗會要求重新對齊。"""
    seen, since = None, time.monotonic()
    while time.monotonic() - since < 1:
        QApplication.processEvents()
        time.sleep(.01)
        now = state_for(page.project).playback_revision
        if now != seen:
            seen, since = now, time.monotonic()


def with_lyrics():
    """已經有歌詞軌的工程（繞過上面的缺陷，讓下面檢查的是搬動之後的時間）。"""
    project = film()
    plan = matched(project)
    for instance in plan.instances.values():
        instance.setdefault("path", "song.lrc")
    ImportSubtitlesCommand(project, plan).redo()
    project.validate()
    return project, next(cue for cue in project.cues if cue.text == LINE)


def unit_times(project, cue):
    cue = next(item for item in project.cues if item.id == cue.id)
    timing = karaoke_timing.realign(project, cue)
    return [cue.start_ms + mark for mark in timing["marks"]], timing["source"]


def test_each_word_is_timed_as_it_was_sung():
    project, cue = with_lyrics()
    assert unit_times(project, cue) == ([20_000, 21_000, 21_200, 21_400, 22_000], "lyrics")


@left_behind
@pytest.mark.parametrize("shift", [-5000, -300, 300, 5000, 25_000])
def test_word_times_move_with_the_caption(shift):
    project, cue = with_lyrics()
    SetCueFieldsCommand(project, cue.id, {"start_ms": cue.start_ms + shift, "end_ms": cue.end_ms + shift}, "移动字幕").redo()
    assert unit_times(project, cue)[0] == [time + shift for time in (20_000, 21_000, 21_200, 21_400, 22_000)]


@left_behind
def test_word_times_move_when_something_before_the_song_is_cut():
    project, cue = with_lyrics()
    project.video_tracks[0].locked = False
    ripple_ranges_command(project, [(5000, 9000)]).redo()
    assert unit_times(project, cue)[0] == [time - 4000 for time in (20_000, 21_000, 21_200, 21_400, 22_000)]


def test_lyrics_without_word_times_are_spread_evenly_and_say_so():
    project, cue = with_lyrics()
    SetCueFieldsCommand(project, cue.id, {"text": "you and me once again"}, "修改文字").redo()
    times, source = unit_times(project, cue)
    assert source == "even" and times[0] == 20_000 and times[-1] == 22_000 and times == sorted(set(times))
