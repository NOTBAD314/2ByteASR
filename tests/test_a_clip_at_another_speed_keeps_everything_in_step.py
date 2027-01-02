"""片段變速：字幕、逐字時間、K 軸、歌詞、標記、章節、音量曲線、聲音都跟著畫面走；來回變幾次速，回到原速一毫秒不差。

每個字該在哪裡，這裡用有理數從片段自己算，不問產品的換算函式。
"""
import copy
import random
from fractions import Fraction

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker,
                                                SubtitleProject, VideoClip, VideoTrack, load_project, save_project)
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.timeline.audio_keyframes import KEY as CURVES, GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.clip_speed import (TIMES, restore_speed_command, set_duration_command, set_speed_command,
                                            set_speed_pieces_command)
from twobyteasr.timeline.studio_caption_timeline import DISABLED_KEY, KEY, ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, merge_cues_command, split_cue_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, TimelineMarker, sequence_of
from twobyteasr.timeline.studio_transitions import set_transition

APP = QApplication.instance() or QApplication([])
LONG = 6 * 3_600_000
SPEEDS = ["1/10", "1/3", "1/2", "24000/25025", "3/2", "2", "30000/14999", "8", "20", "100/3", "100"]
# 每句 (說話人, 每個字的錄影時刻)；前兩句緊挨著，最後一句在六小時的尾巴。
LINES = [("S00", [1000, 1217, 1450, 1451, 2000]), ("S00", [2000, 2333, 3001]), ("S01", [2100, 2600, 2900]),
         ("S00", [3_600_017, 3_600_350, 3_601_001]), ("S01", [10_800_000, 10_800_333, 10_801_217]),
         ("S00", [LONG - 9_000, LONG - 8_417, LONG - 8_001, LONG - 7_001])]


def film(managed=None, pause=0, **extra):
    """六小時錄影、一首不跟畫面的音樂。``managed``：存到這個資料夾再從檔案打開。``pause``：每個字後面停這麼久。"""
    cues, evidence = [], {}
    for n, (speaker, edges) in enumerate(LINES):
        words = [dict(text=f"{chr(0x7530 + n)}{chr(0x5c71 + k)}", start_ms=a, end_ms=b - pause * (b < edges[-1]))
                 for k, (a, b) in enumerate(zip(edges, edges[1:]))]
        text, a, b = "".join(word["text"] for word in words), edges[0], edges[-1]
        evidence[f"segment:{n}"] = dict(start_ms=a, end_ms=b, text=text, speaker_id=speaker, primary_source="moss", moss_text=text,
                                        moss_start=a / 1000, moss_end=b / 1000, firered_text=text, firered_start=a / 1000,
                                        firered_end=b / 1000, words=words)
        cues.append(StudioCue(f"c{n}", a, b, text, speaker, evidence_refs=[f"segment:{n}"]))
    project = SubtitleProject(StudioMedia("D:/rec.mkv", duration_ms=LONG), cues=cues, asr_evidence=evidence,
                              speakers=[StudioSpeaker("S00", "甲"), StudioSpeaker("S01", "乙")], **extra)
    project.validate()
    project.media_pool.append(MediaAsset("music", "D:/music.flac", "music", "music", 600_000, {}, {"has_audio": True}))
    project.audio_tracks.append(AudioTrack("BGM", "BGM", [AudioClip("song", "music", 0, 600_000, 500, 600_500)]))
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    ensure_independent_captions(project)
    if managed:
        project = opened(save_project(project, managed / "film.2byteproj"))
    return project


def do(project, make, *args, **kwargs):
    command = make(project, *args, **kwargs)
    assert command is not None
    command.redo()
    return command


def clips(project):
    return [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in project.video_tracks[0].clips]


def main(project, number=0):
    return project.video_tracks[0].clips[number].id


def now(project, moment, *, end=False):
    """錄影的這一刻現在在時間軸的哪裡（精確值）；沒有在播就是 None。"""
    return next((start + Fraction((moment - a) * (stop - start), b - a) for a, b, start, stop in clips(project)
                 if (a < moment <= b if end else a <= moment < b)), None)


def words(project):
    return {word.text: (word.start_ms, word.end_ms) for cue in copy.copy(project).cues for word in cue_words(project, cue)[0]}


def in_step(project, *, skip=()):
    """每個完整留下的字都在它的聲音上。比一毫秒還短的字各佔一毫秒，會推開後面的字。"""
    found = words(project)
    for n, (speaker, edges) in enumerate(LINES):
        if speaker in skip:
            continue
        for k, (a, b) in enumerate(zip(edges, edges[1:])):
            start, stop = now(project, a), now(project, b, end=True)
            if start is None or stop is None:
                continue
            pushed = sum(1 for x, y in zip(edges, edges[1:]) if now(project, y, end=True) - now(project, x) < 2) if None not in map(
                lambda moment: now(project, moment, end=moment == edges[-1]), edges) else 1
            at = found[f"{chr(0x7530 + n)}{chr(0x5c71 + k)}"]
            assert at[0] < at[1]
            assert abs(at[0] - start) <= .5 + pushed and abs(at[1] - stop) <= .5 + pushed, (n, k, at, float(start), float(stop))
    for speaker in ("S00", "S01"):
        lane = [cue for cue in copy.copy(project).cues if cue.speaker_id == speaker]
        assert all(one.end_ms <= two.start_ms for one, two in zip(lane, lane[1:]))


def everything(project):
    saved = copy.deepcopy(project.to_dict())
    for name in ("updated_at", "created_at"):
        saved.pop(name)
    return saved


def seen(project):
    """看得到、聽得到的一切；不含變速自己留下的精確時刻。字的位移沒寫就是 0。"""
    saved = everything(project)
    for bank in (saved["studio_state"], *saved["studio_state"][KEY]["instances"].values()):
        bank.pop(TIMES, None)
        if bank.get("word_clock_offset_ms") == 0:
            del bank["word_clock_offset_ms"]
    return saved


# ---------------------------------------------------------------- 一段換速度

@pytest.mark.parametrize("speed", SPEEDS)
def test_every_word_goes_where_its_sound_plays_and_comes_back_exactly(speed):
    project = film()
    before, whole = everything(project), seen(project)
    command = do(project, set_speed_command, main(project), speed)
    assert clips(project) == [(0, LONG, 0, round(LONG / Fraction(speed)))]
    in_step(project)
    changed = everything(project)
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == changed
    do(project, restore_speed_command, main(project))
    assert seen(project) == whole


@pytest.mark.parametrize("seed", range(6))
def test_no_number_of_changes_adds_up(seed, tmp_path):
    """累積漂移：變十二次速，中間存檔重開，回到原速時每一個字都在辨識時的那一毫秒。"""
    pick, project = random.Random(seed), film(tmp_path if seed % 2 else None)
    whole = words(project)
    for step in range(12):
        do(project, set_speed_command, main(project), pick.choice([s for s in SPEEDS if clips(project)[0][3] != round(LONG / Fraction(s))]))
        in_step(project)
        if step % 4 == 3:
            path = save_project(project, tmp_path / "again.2byteproj")
            project = opened(path) if seed % 2 else load_project(path)
    do(project, restore_speed_command, main(project))
    assert words(project) == whole
    assert [(cue.start_ms, cue.end_ms) for cue in sorted(project.cues, key=lambda cue: cue.id)] == [(e[0], e[-1]) for _s, e in LINES]


def test_the_measured_times_are_never_rewritten():
    project = film()
    evidence, archive = copy.deepcopy(project.asr_evidence), copy.deepcopy(project.studio_state[KEY].get("source_archive"))
    for speed in ("100", "1/10", "7/3"):
        do(project, set_speed_command, main(project), speed)
    assert project.asr_evidence == evidence and project.studio_state[KEY].get("source_archive") == archive


def test_a_length_is_met_to_the_millisecond():
    for length in (1_000_001, 7_654_321, LONG + 1):
        project = film()
        do(project, set_duration_command, main(project), length)
        assert clips(project) == [(0, LONG, 0, length)]
        in_step(project)


def test_linked_sound_goes_with_the_picture_and_music_stays():
    project = film()
    do(project, playhead_edit_command, "split", 2_500_000)
    do(project, set_speed_command, main(project), "5/4")
    linked = [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms, s.playback_rate)
              for lane in project.audio_tracks for s in lane.clips if s.linked_video_clip_id]
    assert sorted(linked) == [(*row, c.playback_rate) for row, c in zip(clips(project), project.video_tracks[0].clips)]
    assert clips(project)[1][2] == 2_000_000 == clips(project)[0][3]
    song = next(s for lane in project.audio_tracks for s in lane.clips if s.id == "song")
    assert (song.timeline_in_ms, song.timeline_out_ms, song.playback_rate) == (500, 600_500, 1.0)
    in_step(project)


@pytest.mark.parametrize("still", ["locked_speakers", DISABLED_KEY])
def test_locked_captions_and_those_without_ripple_stay(still):
    project = film()
    project.studio_state[still] = ["S01"]
    where = lambda speaker: [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues if cue.speaker_id == speaker]
    before = where("S01")
    command = do(project, set_speed_command, main(project), 2)
    assert where("S01") == before and command.skipped_caption_speakers == {"S01"}
    in_step(project, skip=("S01",))


# ---------------------------------------------------------------- 一段裡有好幾種速度

@pytest.mark.parametrize("cuts", [
    [(0, 1300, 650), (1300, LONG, LONG - 1300)],                            # 接縫在字的中間
    [(0, 1450, 14_500), (1450, 1451, 1), (1451, LONG, (LONG - 1451) // 3)],     # 一毫秒的一段，三種速度相鄰
    [(0, 2000, 20), (2000, LONG, 10 * (LONG - 2000))]])                     # 100 倍緊接 0.1 倍
def test_a_word_plays_on_over_a_change_of_speed(cuts):
    project = film()
    whole = seen(project)
    command = do(project, set_speed_pieces_command, main(project), cuts)
    assert [(a, b, end - start) for a, b, start, end in clips(project)] == cuts
    assert all(one[3] == two[2] for one, two in zip(clips(project), clips(project)[1:]))
    in_step(project)
    command.undo()
    assert seen(project) == whole


def ramp(source, start, end, pieces):
    """倍率在時間軸上從 ``start`` 直線變到 ``end``：每一段的邊界各自由精確的二次式算出，不累加捨入。"""
    length = round(source / ((Fraction(start) + Fraction(end)) / 2))
    times = [round(Fraction(length * k, pieces)) for k in range(pieces + 1)]
    films = [round(Fraction(start) * t + (Fraction(end) - Fraction(start)) * t * t / (2 * length)) for t in times]
    films[-1] = source
    return [(a, b, stop - at) for a, b, at, stop in zip(films, films[1:], times, times[1:])]


@pytest.mark.parametrize("start, end", [("1/2", "4"), ("8", "1/4")])
def test_a_curve_made_of_many_pieces_stays_on_the_curve(start, end):
    project = film()
    do(project, playhead_edit_command, "split", 60_000)
    curve = ramp(60_000, start, end, 40)
    do(project, set_speed_pieces_command, main(project), curve)
    assert [(a, b, stop - at) for a, b, at, stop in clips(project)[:-1]] == curve
    in_step(project)
    for number in range(len(curve)):
        do(project, restore_speed_command, main(project, number))
    assert words(project) == words(film())


# ---------------------------------------------------------------- 和別的剪輯接在一起

def test_a_change_of_speed_after_cuts_splits_and_joins_and_cuts_after_it():
    project = film()
    do(project, playhead_edit_command, "ripple_start", 900)                 # Q
    do(project, set_speed_command, main(project), "3/2")
    in_step(project)
    do(project, playhead_edit_command, "split", 1000)
    do(project, set_speed_command, main(project, 1), "1/4")
    in_step(project)
    do(project, ripple_ranges_command, [(9_000, 9_700)])
    do(project, playhead_edit_command, "ripple_end", clips(project)[-1][3] - 20_000)     # W
    cue = next(cue for cue in project.cues if cue.id == "c0")
    two = cue_words(project, cue)[0][1]
    do(project, split_cue_command, "c0", two.start_ms, cue.text[:2], cue.text[2:])
    for number in range(len(clips(project))):
        if clips(project)[number][1] - clips(project)[number][0] != clips(project)[number][3] - clips(project)[number][2]:
            do(project, restore_speed_command, main(project, number))
    in_step(project)
    pieces = [cue.id for cue in project.cues if cue.speaker_id == "S00"][:2]
    do(project, merge_cues_command, pieces)
    do(project, set_speed_command, main(project), 20)
    do(project, restore_speed_command, main(project))
    in_step(project)
    assert words(project)["田山"] == (100, 317)


@pytest.mark.parametrize("speed, end", [("8", 3_600_350), ("100/3", 3_600_317)])
def test_a_caption_split_while_it_is_fast_meets_at_one_moment(speed, end):
    """快放時在停頓後拆成兩句：左句的結尾就是右句的起點，回到原速不把右句推開。33 倍時整段停頓不到一毫秒，左句停在自己
    最後一個字的結尾也是同一毫秒。"""
    project = film(pause=33)
    do(project, set_speed_command, main(project), speed)
    cue = next(cue for cue in project.cues if cue.id == "c3")
    two = cue_words(project, cue)[0][1]
    do(project, split_cue_command, "c3", two.start_ms, cue.text[:2], cue.text[2:])
    do(project, restore_speed_command, main(project))
    left, right = sorted((cue for cue in project.cues if cue.id.startswith("c3")), key=lambda cue: cue.start_ms)
    assert (left.start_ms, left.end_ms, right.start_ms, right.end_ms) == (3_600_017, end, 3_600_350, 3_601_001)
    assert words(project) == words(film(pause=33))


@pytest.mark.parametrize("speed", ["1/10", "1/3", "3/4", "3/2"])
@pytest.mark.parametrize("length", [37, 333])
def test_sixty_cuts_in_a_row_leave_the_captions_after_them_on_their_sound(speed, length):
    """每次波紋都把片段起點取整到整數毫秒；字幕離聲音永遠不到一毫秒錄影，不會一次一次加上去。"""
    project = film()
    do(project, set_speed_command, main(project), speed)
    for number in range(60):
        at = 60_000 + 1_700 * number
        do(project, ripple_ranges_command, [(at, at + length)])
        cue = next(cue for cue in project.cues if cue.id == "c3")
        assert abs(cue.start_ms - now(project, 3_600_017)) <= 1 / Fraction(speed) + 1


def highlight(*ranges):
    return [HighlightCandidate(id=str(n), title=f"精華 {n}", source_in_ms=a, source_out_ms=b, status="accepted") for n, (a, b) in enumerate(ranges)]


@pytest.mark.parametrize("speed", ["1/10", "7/3", "100"])
def test_the_full_recording_after_a_change_of_speed_has_every_word_in_its_place(speed):
    """返回完整錄播、再生成剪輯：都從錄影的時刻算，和之前變成幾倍無關。"""
    project = film()
    whole = words(project)
    do(project, set_speed_command, main(project), speed)
    do(project, restore_full_sequence_command)
    assert clips(project) == [(0, LONG, 0, LONG)] and words(project) == whole
    do(project, set_speed_command, main(project), speed)
    do(project, generate_edit_command, highlight((500, 5000), (3_600_000, 3_602_000)))
    assert clips(project) == [(500, 5000, 0, 4500), (3_600_000, 3_602_000, 4500, 6500)]
    in_step(project)
    do(project, set_speed_command, main(project, 1), speed)
    in_step(project)
    do(project, restore_full_sequence_command)
    assert words(project) == whole


def test_the_history_goes_to_every_step_and_back(tmp_path):
    project = film(tmp_path)
    _page, stack = workspace(project)
    kept = {head(project): content(project)}

    def step(command):
        stack.push(command)
        kept[head(project)] = content(project)
    step(set_speed_command(project, main(project), 20))
    step(generate_edit_command(project, highlight((500, 5000), (3_600_000, 3_602_000))))
    step(set_speed_pieces_command(project, main(project), [(500, 1300, 80), (1300, 5000, 9_000)]))
    step(playhead_edit_command(project, "ripple_start", 30))
    step(generate_edit_command(project, highlight((900, 2500))))
    step(set_duration_command(project, main(project), 777))
    step(restore_full_sequence_command(project))
    order = list(kept) * 2
    random.Random(4).shuffle(order)
    for node in order:
        if node != head(project):
            assert stack.checkout(node)
        assert content(project) == kept[node]


# ---------------------------------------------------------------- 跟著字幕走的

def test_karaoke_waits_while_it_does_not_fit_and_is_there_again():
    """K 軸每個單位至少 10 毫秒。快到放不下時先收著，慢回來就回來，一毫秒不差。"""
    project = film()
    cue = next(cue for cue in project.cues if cue.id == "c3")
    timing = karaoke_timing.realign(project, cue)
    do(project, SetCueFieldsCommand, "c3", {"transform": {karaoke_timing.KEY: timing}}, "K")
    of = lambda: next(cue for cue in project.cues if cue.id == "c3")
    do(project, set_speed_command, main(project), 2)
    slow = karaoke_timing.timing_of(of())
    assert karaoke_timing.status(of()) == "ok" and slow["marks"][-1] == of().end_ms - of().start_ms
    assert all(abs(of().start_ms + mark - now(project, 3_600_017 + was)) <= 1 for mark, was in zip(slow["marks"], timing["marks"]))
    do(project, set_speed_command, main(project), 100)
    assert karaoke_timing.status(of()) == "none"
    do(project, restore_speed_command, main(project))
    assert karaoke_timing.timing_of(of()) == timing


def lyrics(project, cue_id, times):
    """把字幕當成對齊好的歌詞：字的時間存在匯入回執裡。"""
    project.generation_metadata["subtitle_imports"] = {"version": 1, "cues": {cue_id: dict(role="lyrics", words=[
        dict(start_ms=a, end_ms=b, posterior=.9) for a, b in times])}}


def test_lyrics_are_sung_at_the_new_speed_and_moved_with_their_line():
    project = SubtitleProject(StudioMedia("D:/song.mp4", duration_ms=60_000), cues=[StudioCue("line", 20_000, 22_000, "you and me again")])
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    ensure_independent_captions(project)
    project.studio_state[KEY]["instances"]["line"]["evidence_clock_offset_ms"] = 0
    sung = [(20_000, 21_000), (21_000, 21_200), (21_200, 21_400), (21_400, 22_000)]
    lyrics(project, "line", sung)
    line = lambda: next(cue for cue in project.cues if cue.id == "line")
    at = lambda: [(line().start_ms + w.start_ms, line().start_ms + w.end_ms) for w in karaoke_timing.lyrics_words(project, line())]
    assert at() == sung
    do(project, set_speed_command, main(project), 4)
    assert at() == [(5000, 5250), (5250, 5300), (5300, 5350), (5350, 5500)]
    do(project, SetCueFieldsCommand, "line", {"start_ms": 5700, "end_ms": 6200}, "搬")
    assert at() == [(5700, 5950), (5950, 6000), (6000, 6050), (6050, 6200)]
    do(project, SetCueFieldsCommand, "line", {"start_ms": 5000, "end_ms": 5500}, "搬回來")
    do(project, ripple_ranges_command, [(1000, 2000)])
    assert at() == [(4000, 4250), (4250, 4300), (4300, 4350), (4350, 4500)]
    do(project, restore_full_sequence_command)
    assert at() == sung


def test_keys_of_a_caption_stay_on_their_moment():
    project = film()
    keys = {"original": {"keyframes": {"position_x": [[0, .1, "linear"], [333, .5, "linear"], [984, .9, "hold"]]}}}
    do(project, SetCueFieldsCommand, "c3", {"transform": {"language_layers": copy.deepcopy(keys)}}, "動畫")
    of = lambda: next(cue for cue in project.cues if cue.id == "c3").transform["language_layers"]["original"]["keyframes"]["position_x"]
    before = copy.deepcopy(of())
    do(project, set_speed_command, main(project), "1/2")
    assert [row[0] for row in of()] == [0, 666, 1968] and [row[1:] for row in of()] == [row[1:] for row in before]
    do(project, set_speed_command, main(project), 30)
    do(project, restore_speed_command, main(project))
    assert of() == before


# ---------------------------------------------------------------- 時間軸上其他的東西

def test_markers_chapters_and_the_chosen_range_go_with_the_film():
    from tests.test_chapters_move_with_the_cut import chapters, with_chapters
    project = with_chapters(film(), 0, 1217, 3_600_000, LONG)
    sequence = sequence_of(project)
    sequence.markers = [TimelineMarker(id="m1", time_ms=1451, label="一"), TimelineMarker(id="m2", time_ms=LONG - 1, label="二")]
    sequence.in_point_ms, sequence.out_point_ms = 1000, 3_600_017
    place = lambda: ([(m.id, m.time_ms) for m in sequence_of(project).markers], chapters(project),
                     sequence_of(project).in_point_ms, sequence_of(project).out_point_ms)
    before = place()
    do(project, set_speed_command, main(project), 7)
    at = lambda moment: round(Fraction(moment * clips(project)[0][3], LONG))
    assert place() == ([("m1", at(1451)), ("m2", at(LONG - 1))], [("A", 0, at(1217)), ("B", at(1217), at(3_600_000)), ("C", at(3_600_000), at(LONG))],
                       at(1000), at(3_600_017))
    for speed in ("100", "1/3"):
        do(project, set_speed_command, main(project), speed)
    do(project, restore_speed_command, main(project))
    assert place() == before


def test_a_volume_curve_stays_on_the_sound_it_was_drawn_over():
    project = film()
    lane = next(lane for lane in project.audio_tracks if any(clip.linked_video_clip_id for clip in lane.clips))
    for other in (lane.id, "BGM"):
        do(project, replace_curve_command, other, "manual", GainCurve([Keyframe(1000, 0.), Keyframe(2000, -12.), Keyframe(9000, -3.)]))
    curve = lambda which: GainCurve.from_rows(project.studio_state[CURVES][which]["manual"])
    before = curve(lane.id).rows()
    do(project, set_speed_command, main(project), 2)
    for moment in (1000, 1500, 2000, 5000, 9000):
        assert curve(lane.id).at(moment // 2) == pytest.approx(GainCurve.from_rows(before).at(moment), abs=.02)
    assert curve("BGM").rows() == before
    do(project, set_speed_command, main(project), 60)
    do(project, restore_speed_command, main(project))
    assert curve(lane.id).rows() == before


def test_a_colour_grade_changes_at_the_same_picture():
    from tests.test_a_graded_clip_keeps_its_colour_after_a_cut import recording, right
    project = recording()
    do(project, set_speed_command, main(project), "5/2")
    right(project)
    do(project, playhead_edit_command, "split", 2000)
    do(project, set_speed_command, main(project, 1), "1/2")
    right(project)
    do(project, set_speed_pieces_command, main(project, 1), [(5000, 6000, 100), (6000, 10_000, 4000)])
    right(project)


def test_a_picture_and_a_title_over_the_film_stay_over_the_same_moment():
    project = film()
    project.media_pool += [MediaAsset("cam", "D:/cam.mp4", "cam", "cam", 90_000, {"has_video": True}, {}),
                           MediaAsset("card", "D:/card.png", "card", "card", 3_600_000, {"has_video": True, "generator": {"kind": "freeze"}}, {})]
    project.video_tracks += [VideoTrack("V2", "V2", [VideoClip("cam", "cam", 0, 4000, 2000, 6000), VideoClip("late", "cam", 0, 4000, 3_600_000, 3_604_000)], z_index=1),
                             VideoTrack("V3", "V3", [VideoClip("title", "card", 0, 4000, 2000, 6000)], z_index=2)]
    project.validate()
    place = lambda: {c.id: (c.timeline_in_ms, c.timeline_out_ms, c.playback_rate) for t in project.video_tracks[1:] for c in t.clips}
    before = place()
    do(project, set_speed_command, main(project), 2)
    # 疊在上面的影片從同一刻開始，自己的速度不變；圖片和字卡連長度也跟著。
    assert place() == {"cam": (1000, 5000, 1.0), "late": (1_800_000, 1_804_000, 1.0), "title": (1000, 3000, 1.0)}
    do(project, restore_speed_command, main(project))
    assert place() == before


def test_only_the_clip_itself_changes_on_another_track():
    project = film()
    project.media_pool.append(MediaAsset("cam", "D:/cam.mp4", "cam", "cam", 90_000, {"has_video": True}, {}))
    project.video_tracks.append(VideoTrack("V2", "V2", [VideoClip("cam", "cam", 0, 4000, 2000, 6000)], z_index=1))
    project.validate()
    captions = [(cue.id, cue.start_ms, cue.end_ms) for cue in project.cues]
    do(project, set_speed_command, "cam", 4)
    cam = project.video_tracks[1].clips[0]
    assert (cam.timeline_in_ms, cam.timeline_out_ms, cam.playback_rate) == (2000, 3000, 4.0)
    assert clips(project) == [(0, LONG, 0, LONG)] and [(cue.id, cue.start_ms, cue.end_ms) for cue in project.cues] == captions


def test_a_transition_keeps_its_length_and_its_place_between_the_clips():
    """轉場幾毫秒是人定的，不隨片段快慢；切成幾種速度以後，仍在同樣兩個畫面之間、同樣的頭和尾。"""
    project = film()
    do(project, playhead_edit_command, "split", 60_000)
    do(project, playhead_edit_command, "split", 120_000)
    do(project, ripple_ranges_command, [(60_000, 62_000)])
    one, two, last = (clip.id for clip in project.video_tracks[0].clips)
    lane = project.video_tracks[0].id
    set_transition(project, "video", lane, one, two, "seam", 500)
    set_transition(project, "video", lane, last, "", "out", 900)
    shown = lambda: {(row["edge"], row["start_ms"], row["end_ms"]) for row in project.studio_state["clip_transitions"]}
    before = everything(project)
    assert shown() == {("seam", 59_750, 60_250), ("out", LONG - 2900, LONG - 2000)}
    commands = [do(project, set_speed_command, two, 2)]
    assert shown() == {("seam", 59_750, 60_250), ("out", LONG - 31_900, LONG - 31_000)}
    commands.append(do(project, set_speed_pieces_command, one, [(0, 50_000, 50_000), (50_000, 60_000, 2000)]))
    commands.append(do(project, set_speed_pieces_command, last, [(120_000, 130_000, 100_000), (130_000, LONG, LONG - 130_000)]))
    end = clips(project)[-1][3]
    assert shown() == {("seam", 51_750, 52_250), ("out", end - 900, end)}
    seam = next(row for row in project.studio_state["clip_transitions"] if row["edge"] == "seam")
    assert (seam["left_clip_id"], seam["right_clip_id"]) == (project.video_tracks[0].clips[1].id, two)
    for command in reversed(commands):
        command.undo()
    assert everything(project) == before


def test_a_separated_voice_is_heard_at_the_speed_of_the_film():
    from tests.test_a_script_cut_moves_sound_like_a_ripple import film as with_voice
    project = with_voice()
    place = lambda name: [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms, c.playback_rate)
                          for lane in project.audio_tracks if lane.id == name for c in lane.clips]
    music = place("music")
    do(project, set_speed_pieces_command, main(project), [(0, 20_000, 40_000), (20_000, 60_000, 500)])
    assert place("stem") == place("A1") == [(0, 20_000, 0, 40_000, .5), (20_000, 60_000, 40_000, 40_500, 80.)]
    assert project.studio_state["audio_stem_replacements"] == [dict(source="A1", lanes=["stem"], start=10_000, end=40_375)]
    assert place("music") == music


def test_every_sound_of_a_file_with_several_goes_along():
    from tests.test_a_nest_keeps_every_sound import film as with_sounds, rows
    project = with_sounds(3)
    do(project, set_speed_pieces_command, "cx", [(1000, 3000, 500), (3000, 7000, 8000)])
    assert rows(project) == [(stream, *place, 0., False) for stream in range(3) for place in ((10_000, 10_500, 1000), (10_500, 18_500, 3000))]


def talk():
    """九十句、兩個人，有的句子稍微疊在一起；識別時已經讓十二句提早收尾，讓給下一個人。"""
    from tests.test_overlapping_lines_are_handled_the_same_in_a_large_project import film as overlapping
    from twobyteasr.subtitle_rules.display_timing import apply_project_editorial_handoffs
    project = overlapping()
    apply_project_editorial_handoffs(project)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    ensure_independent_captions(project)
    return project


def said(project):
    """每句的起訖、讓位前的全長、K 軸和每個字，依時間排。"""
    from twobyteasr.subtitle_rules.display_timing import full_display_end_ms
    words = words_of(project)
    return sorted(((cue.start_ms, cue.end_ms, full_display_end_ms(cue), cue.speaker_id, cue.text, karaoke_timing.timing_of(cue), words[cue.id])
                   for cue in project.cues), key=lambda row: row[:5])


@pytest.mark.parametrize("reopened", [False, True], ids=["open", "reopened"])
def test_who_gives_way_to_the_next_speaker_does_so_again(reopened, tmp_path):
    """快慢改變重疊的長短，產品規則會把尾巴還給讓位的字幕；回到原速要再讓，否則兩人的字會疊在一起。打過 K 軸的也一樣。"""
    project = talk()
    giving = [cue for cue in project.cues if cue.transform.get("display_handoff")]
    timed = [cue.id for cue in giving[::2]]
    for key in timed:
        cue = next(cue for cue in project.cues if cue.id == key)
        do(project, SetCueFieldsCommand, key, {"transform": {**cue.transform, karaoke_timing.KEY: karaoke_timing.realign(project, cue)}}, "K")
    before, steps = said(project), []
    assert len(giving) == sum(row[1] != row[2] for row in before) == 12
    for speed, some in (("5/4", 12), ("1/2", 4), ("1/10", 0), ("7/3", 12), ("10", 0), (1, 12)):
        steps.append(do(project, set_speed_command, main(project), speed))
        after = said(project)
        assert sum(row[1] != row[2] for row in after) == some
        assert all(abs(row[2] - now(project, was[2], end=True)) <= .5 for was, row in zip(before, after))
        assert speed == "10" or all(karaoke_timing.status(cue) == "ok" for cue in project.cues if cue.id in timed)
        if reopened:
            steps.clear()
            project = opened(save_project(project, tmp_path / "film.2byteproj"))
    assert said(project) == before
    for command in reversed(steps):
        command.undo()
    assert said(project) == before


@pytest.mark.parametrize("speeds", [["10"], ["1/2"], ["10", "2"]], ids="-".join)
def test_a_cut_from_another_speed_is_the_cut_from_the_recording(speeds, tmp_path):
    straight, project = talk(), talk()
    for speed in speeds:
        do(project, set_speed_command, main(project), speed)
    project = opened(save_project(project, tmp_path / "film.2byteproj"))
    for each in (straight, project):
        do(each, generate_edit_command, highlight((2000, 30_000), (60_000, 152_000)))
    assert said(project) == said(straight)
    for each in (straight, project):
        do(each, restore_full_sequence_command)
    assert said(project) == said(straight)


def test_a_cut_made_in_slow_motion_is_the_same_cut():
    """慢八倍時剪掉一段，後面整排往前移；恢復原速後和直接在原速剪一樣，讓位的十二句也還是讓位。"""
    straight, project = talk(), talk()
    do(project, set_speed_command, main(project), "1/8")
    assert not any(row[1] != row[2] for row in said(project)[1:])
    do(project, ripple_ranges_command, [(8 * 12_000, 8 * 20_000)])
    do(straight, ripple_ranges_command, [(12_000, 20_000)])
    for clip in list(project.video_tracks[0].clips):
        do(project, restore_speed_command, clip.id)
    assert clips(project) == clips(straight)
    without = lambda rows: [(*row[:2], *row[3:]) for row in rows]           # 原速剪片後，讓位的全長不再記著；這裡還記得
    assert without(said(project)) == without(said(straight))
    assert sum(row[1] != row[2] for row in said(project)) == 12


@pytest.mark.parametrize("seed", range(4))
def test_a_detour_over_other_speeds_leaves_no_trace(seed):
    """同一串剪輯：一條線直接做，一條線每次先繞去別的倍率再回來。快到擠在一起的字幕也不能因此被推開。"""
    pick, straight, project = random.Random(seed), talk(), talk()
    for _ in range(3):
        for clip in list(project.video_tracks[0].clips):
            for speed in pick.sample(["1/10", "1/3", "5/4", "30000/14999", "20", "100"], 2):
                do(project, set_speed_command, clip.id, speed)
        for clip in list(project.video_tracks[0].clips):
            do(project, restore_speed_command, clip.id)
        assert clips(project) == clips(straight) and said(project) == said(straight)
        start = pick.randrange(500, clips(straight)[-1][3] - 25_000)
        cut = pick.choice([(ripple_ranges_command, [(start, start + pick.randrange(100, 20_000))]), (playhead_edit_command, "split", start)])
        for each in (straight, project):
            do(each, *cut)
        assert said(project) == said(straight)


def words_of(project):
    return {cue.id: [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]] for cue in project.cues}


def test_a_filled_pause_under_the_tail_goes_along():
    """讓出去的尾巴下面可能還蓋著一筆「補滿短空檔」；沒人接話，尾巴還給它，那一筆也要說得通。"""
    from twobyteasr.subtitle_rules.display_timing import handoff_mark
    project = film()
    of = lambda: next(cue for cue in project.cues if cue.id == "c3")
    cue = of()
    a, b = cue.start_ms, cue.end_ms
    filled = dict(version="gap", base_display_interval_ms=[a, b], display_interval_ms=[a, b + 300], speech_evidence_changed=False)
    cue.end_ms = b + 100
    cue.transform = {"display_handoff": handoff_mark({"display_handoff": filled}, [a, b + 300], b + 100, "c4")}
    project.validate()
    for speed in ("5/2", "100", "1/3", 1):
        do(project, set_speed_command, main(project), speed)
        start, words_end, end = (round(moment / Fraction(speed)) for moment in (a, b, b + 300))
        assert (of().start_ms, of().end_ms) == (start, end)
        assert of().transform["display_handoff"] == {**filled, "base_display_interval_ms": [start, words_end], "display_interval_ms": [start, end]}


def test_downloaded_captions_go_with_their_clip():
    from tests.test_downloaded_captions_follow_the_cut import times, words as heard
    from tests.test_link_import import bundle, media
    from twobyteasr.projects.link_import import LinkImportCommand
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, bundle(), media()).redo()
    before = times(project), heard(project)
    do(project, set_speed_command, main(project), 2)
    assert times(project) == {"hello world": (500, 1500), "yes": (1750, 2250)}
    assert heard(project) == [("hello", 500, 1000), ("world", 1000, 1500)]
    do(project, set_speed_command, main(project), 100)
    do(project, restore_speed_command, main(project))
    assert (times(project), heard(project)) == before
    assert not project.studio_state.get("link_import_clip_review")


def test_whoever_was_ignored_comes_back_at_the_new_speed():
    from tests.test_captions_set_aside_follow_the_film import named
    from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film as people, give
    straight, project = people(), people()
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        do(each, set_speed_command, main(each), "5/2")
        do(each, ripple_ranges_command, [(3000, 4000)])
        do(each, set_speed_command, main(each, 1), "1/2")
        do(each, restore_full_sequence_command)
        do(each, set_speed_command, main(each), "4/3")
    give(project, ("PASSER", OWN))
    assert named(project) == named(straight)


def test_sound_outside_a_nest_goes_with_it():
    from tests.test_the_sound_of_a_nest_follows_its_picture import film as nest_film, silent
    project = nest_film()
    do(project, set_speed_command, project.nest, 2)
    assert silent(project) == []
    do(project, set_speed_command, main(project), "1/2")
    assert silent(project) == []
    do(project, restore_speed_command, project.nest)
    assert silent(project) == []


# ---------------------------------------------------------------- 做不到就什麼都不動

@pytest.mark.parametrize("make, says", [
    (lambda p: set_speed_command(p, main(p), 0), "100"), (lambda p: set_speed_command(p, main(p), "x"), "数字"),
    (lambda p: set_speed_command(p, main(p), 101), "100"), (lambda p: restore_speed_command(p, main(p)), "没有改变"),
    (lambda p: set_duration_command(p, main(p), 5), "100"), (lambda p: set_speed_command(p, "nobody", 2), "时间轴"),
    (lambda p: set_speed_pieces_command(p, main(p), [(0, 1000, 500), (1100, LONG, 1000)]), "首尾相接")])
def test_what_cannot_be_done_changes_nothing(make, says):
    project = film()
    before = everything(project)
    with pytest.raises(ValueError, match=says):
        make(project)
    assert everything(project) == before


def test_a_locked_track_is_not_changed():
    project = film()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = True
    before = everything(project)
    with pytest.raises(ValueError):
        set_speed_command(project, main(project), 2)
    assert everything(project) == before


@pytest.mark.parametrize("rate", [.1, .123, 20., 100.])
def test_a_saved_speed_is_the_speed_that_opens_and_plays(rate, tmp_path):
    """超過 8 倍的片段存檔重開不能變長，慢於 0.125 倍的聲音不能快過畫面。"""
    from twobyteasr.playback import playback_clock
    project = film()
    do(project, set_speed_command, main(project), rate)
    again = load_project(save_project(project, tmp_path / "speed.2byteproj"))
    assert clips(again) == clips(project) and again.video_tracks[0].clips[0].playback_rate == rate
    assert playback_clock.decoder_speed(rate) == rate


@pytest.mark.parametrize("rate", [.05, 20., 100.])
def test_the_picture_is_decoded_as_fast_as_the_clip_plays(rate):
    """預覽的主畫面和疊加畫面照片段的速度解碼；停在 8 倍的話，更快的片段會聲畫分離。"""
    from types import SimpleNamespace
    from twobyteasr.playback.secondary_video_process import SecondaryVideoSource
    from twobyteasr.studio.canvas_clock import CanvasClockMixin
    assert CanvasClockMixin._decoder_speed(SimpleNamespace(_source_rate_multiplier=rate), 1.) == rate
    source, asked = SecondaryVideoSource(), []
    source._ensure_thread = lambda: None
    source._pipe = SimpleNamespace(request=lambda *args: asked.append(args) or 1, close=lambda *_: None)
    source.request_frame(5_000, paused=False, rate=rate)
    assert asked[0][-1] == rate


@pytest.mark.parametrize("length, speed", [(250, 20.), (0, 8.), (400, 8.), (5_000, 8.)])
def test_a_speed_over_eight_counts_when_the_clip_is_as_long_as_it_says(length, speed):
    """檔案裡憑空寫的倍率還是照舊收回 8 倍。"""
    clip = VideoClip("c", "film", 0, 5_000, 1_000, 1_000 + length if length else 0, playback_rate=20.)
    clip.validate()
    assert (clip.playback_rate, clip.timeline_out_ms - clip.timeline_in_ms) == (speed, 5_000 / speed)


def test_a_large_project_at_another_speed(tmp_path):
    """兩千句從檔案打開，變速、復原、再重做。"""
    import time
    project = opened(save_project(recognised(5, 2000), tmp_path / "large.2byteproj"))
    began = time.perf_counter()
    command = do(project, set_speed_command, main(project), "3/2")
    assert time.perf_counter() - began < 20
    after = content(project)
    command.undo()
    command.redo()
    assert content(project) == after
