"""主線原本就有的錯：高倍率片段存檔重開會變長、慢片段的聲音跑得比畫面快、相接的兩段剪輯掉字，
AI 剪輯或對齊歌詞之後歷史跳不回去、不能再剪。這裡不用變速命令，每一項在修好之前都會失敗。"""
import copy
import re
from fractions import Fraction
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_highlights_make_the_cut_they_promise import pick
from twobyteasr.projects.studio_project import (AudioClip, StudioCue, StudioMedia, SubtitleProject, VideoClip, load_project,
                                                save_project)
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of

APP = QApplication.instance() or QApplication([])
EDGES = [1000, 1217, 1450, 1700, 2000]


def film(length=60_000):
    words = [dict(text=text, start_ms=a, end_ms=b) for text, a, b in zip(("天地", "山川", "日月", "星河"), EDGES, EDGES[1:])]
    text = "".join(word["text"] for word in words)
    evidence = dict(start_ms=1000, end_ms=2000, text=text, speaker_id="S00", primary_source="moss", moss_text=text, moss_start=1.,
                    moss_end=2., firered_text=text, firered_start=1., firered_end=2., words=words)
    project = SubtitleProject(StudioMedia("D:/rec.mkv", duration_ms=length), asr_evidence={"segment:0": evidence}, cues=[
        StudioCue("line", 1000, 2000, text, "S00", evidence_refs=["segment:0"])])
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    ensure_independent_captions(project)
    return project


@pytest.mark.parametrize("rate", [.01, .1, 8., 8.5, 20., 100.])
@pytest.mark.parametrize("kind", [VideoClip, AudioClip])
def test_a_fast_clip_is_as_long_when_it_is_opened_again(kind, rate):
    clip = kind("clip", "film", 0, 360_000, 500, 500 + round(360_000 / rate), playback_rate=rate)
    clip.validate()
    assert (clip.playback_rate, clip.timeline_out_ms) == (rate, 500 + round(360_000 / rate))


def test_a_fast_recording_is_as_long_after_saving(tmp_path):
    project = film(600_000)
    clip = project.video_tracks[0].clips[0]
    clip.playback_rate, clip.timeline_out_ms = 20., 30_000
    again = load_project(save_project(project, tmp_path / "fast.2byteproj")).video_tracks[0].clips[0]
    assert (again.playback_rate, again.timeline_out_ms, again.source_out_ms) == (20., 30_000, 600_000)


@pytest.mark.parametrize("rate", ["1/100", "1/10", "31/30", "8", "25/2", "100"])
def test_the_sound_is_decoded_as_fast_as_the_picture(rate):
    """一連串 atempo 乘起來要等於片段倍率；六小時的聲音差不到一毫秒。"""
    from twobyteasr.playback import audio_engine
    chain = audio_engine._atempo_chain(float(Fraction(rate)))
    product = Fraction(1)
    for value in re.findall(r"atempo=([0-9.]+)", chain):
        assert .5 <= float(value) <= 2
        product *= Fraction(value)
    six_hours = 6 * 3_600_000 if Fraction(rate) > 1 else 6 * 3_600_000 * Fraction(rate)
    assert abs(six_hours / product - six_hours / Fraction(rate)) < 1


@pytest.mark.parametrize("rate", ["1/100", "1/10", "1/3", "1/2", "8", "100"])
def test_the_playhead_stays_where_it_is_near_the_end_of_a_slow_clip(rate):
    """慢片段的最後幾毫秒捨入成來源終點，那已經是下一段；剪輯之後播放頭會跳到整條時間軸的末尾。"""
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    from twobyteasr.timeline.studio_sequence_mapper import map_playhead_between_sequences
    length = round(10_000 / Fraction(rate))
    sequence = EditSequence(source_path="D:/rec.mkv", source_duration_ms=60_000, segments=[
        VideoSegment("slow", "D:/rec.mkv", 0, 10_000, 0, length), VideoSegment("next", "D:/rec.mkv", 20_000, 50_000, length, length + 30_000)])
    for time in range(max(0, length - 200), length + 5):
        moved = map_playhead_between_sequences(sequence, copy.deepcopy(sequence), time)
        assert abs(moved.timeline_ms - time) <= 1 + 1 / Fraction(rate)


def test_two_highlights_that_touch_lose_no_word():
    """相接的兩段之間什麼都沒剪掉：跨在接縫上的字要在，還在它的聲音上。"""
    project = film()
    generate_edit_command(project, [pick("a", 900, 1300), pick("b", 1300, 3000)]).redo()
    assert "".join(cue.text for cue in project.cues) == "天地山川日月星河"
    words = [word for cue in copy.copy(project).cues for word in cue_words(project, cue)[0]]
    assert [(word.text, word.start_ms, word.end_ms) for word in words] == [
        (text, a - 900, b - 900) for text, a, b in zip(("天地", "山川", "日月", "星河"), EDGES, EDGES[1:])]


def test_the_history_goes_back_past_a_generated_edit():
    """再一次 AI 剪輯，選了時間軸上沒有的一段 → 跳回去：全新的片段沒寫效果，存進工程時才補成預設值，歷史記的要和它一樣。"""
    project = film()
    _page, stack = workspace(project)
    kept = {head(project): content(project)}
    for make in (lambda: generate_edit_command(project, [pick("a", 500, 5000), pick("b", 20_000, 30_000)]),
                 lambda: playhead_edit_command(project, "ripple_start", 300),
                 lambda: generate_edit_command(project, [pick("c", 40_000, 50_000)]),
                 lambda: restore_full_sequence_command(project)):
        stack.push(make())
        kept[head(project)] = content(project)
    nodes = list(kept)
    for target in (nodes[1], nodes[4], nodes[2], nodes[3], nodes[0], nodes[4]):
        assert stack.checkout(target)
        assert content(project) == kept[target]


def test_the_name_of_an_aligned_lyrics_track_can_be_kept_in_the_history():
    """帶翻譯來源的名稱進了編輯歷史，下一次剪片就會因為「工程裡有不能存的東西」而失敗。"""
    from twobyteasr.projects.studio_runtime_state import encode_snapshot
    from twobyteasr.studio import studio_lyrics_alignment as alignment
    rows = [dict(text="la la", start_ms=0, end_ms=200, words=[dict(start_ms=0, end_ms=100, posterior=.9),
                                                             dict(start_ms=100, end_ms=200, posterior=.9)])]
    request = SimpleNamespace(points=(5000, 6000), lines=("la la",), enhance_voice=False)
    speaker, = alignment._import_plan(film(), request, rows).speakers
    encode_snapshot({"speakers": [vars(speaker)]})
    assert type(speaker.name) is str
