"""找回來的結果、量到的字詞時間、每句字幕拿到的那一段文字：都要是這一份、這一句自己的。"""
import copy
import json
import wave
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_a_lost_result_comes_back_from_what_was_saved import project as saved_project
from tests.test_a_lost_result_comes_back_from_what_was_saved import report
from tests.test_each_caption_gets_its_own_part_of_what_was_heard import caption, heard
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, shown, task  # noqa: F401  (fixture)
from tests.test_word_times_survive_a_bad_alignment import answer, three
from twobyteasr.projects.studio_project import load_project, save_project


# ---- 找回結果 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("identity, same", [({}, True), (dict(sha256="0" * 64), False), (dict(sha256=""), True)], ids=["unknown", "another recording", "not measured"])
def test_finished_parts_are_not_put_on_a_recording_that_changed(task, identity, same):  # noqa: F811
    running, folder = task
    shard(folder, running, 0, "第一段")
    running.event("task_cache_prepared", {"cache_dir": str(folder.parent), "identity": identity})
    if same:
        assert shown(results_of(running)) == [(0, 2000, "第一段")]
    else:
        with pytest.raises(ValueError, match="素材已经改变"):
            results_of(running)


def test_a_recovered_result_belongs_to_the_place_it_is_saved_now(tmp_path):
    """工程記著「這是哪次辨識的結果、存在哪裡」。找回後存到新位置，這張憑據要跟著更新，否則之後對不上。"""
    from twobyteasr.recognition.recognition_recovery import recover_report
    from twobyteasr.recognition.recognition_result import stamp_result
    kept = saved_project("第一句", "第二句")
    where = tmp_path / "checkpoint.2byteproj"
    before = stamp_result(kept, where, job_id="job-1", media_identity=dict(fingerprint="f" * 64))
    save_project(kept, where)
    found = recover_report(report(tmp_path, result=dict(outputs=dict(recovery_project=where.name))), recovery_root=tmp_path / "back")
    stamp = load_project(found).generation_metadata["recognition_result"]
    assert stamp["path"] == str(found.resolve()) != before["path"] and stamp["job_id"] == "job-1" and stamp["cue_count"] == 2


def test_a_result_that_could_not_be_saved_waits_in_its_own_place(tmp_path, monkeypatch):
    from twobyteasr import runtime_paths
    from twobyteasr.recognition.recognition_recovery import checkpoint_failed_delivery
    monkeypatch.setattr(runtime_paths, "user_data_root", lambda: tmp_path)
    one, two, third = saved_project("甲"), saved_project("乙"), saved_project("丙", job="job-9")
    one.generation_metadata.pop("job_id"), two.generation_metadata.pop("job_id")
    two.project_id = "另一份"
    places = [checkpoint_failed_delivery(made, tmp_path / "滿了.2byteproj", OSError("磁碟滿了")) for made in (one, two, third)]
    assert len(set(places)) == 3 and [load_project(place).cues[0].text for place in places] == ["甲", "乙", "丙"]
    third.project_id = "重新產生的編號"
    assert checkpoint_failed_delivery(third, tmp_path / "滿了.2byteproj", OSError("磁碟滿了")) == places[2], "同一次辨識的結果只留一份"


def test_when_there_is_nothing_but_the_recognized_sentences_they_are_used():
    from twobyteasr.recognition.last_good_result import finalized, recognized_lines
    said = [core.SpeechSegment(segment_id=n, start=n * 3., end=n * 3. + 2, text=text, confidence=.9, words=[], speaker="S00") for n, text in enumerate(("第一句話", "第二句話"), 1)]

    def broken():
        raise RuntimeError("這一步壞了")

    assert [cue.text for cue in finalized(broken, [], said, core)] == ["第一句話", "第二句話"]
    grouped = recognized_lines([core.SpeechSegment(segment_id=1, start=3., end=8., text="第一句話第二句話", confidence=.9, words=[], speaker="S00")])
    assert [cue.text for cue in finalized(broken, grouped, said, core)] == ["第一句話第二句話"], "已經斷好句的就用斷好的"
    with pytest.raises(RuntimeError, match="這一步壞了"):
        finalized(broken, [], [], core)


def test_old_parts_are_only_joined_when_it_is_known_which_is_which():
    from tests.test_shard_identity_preservation import result
    from twobyteasr.recognition.shard_identity import repair_terminal
    bounds = {"0": dict(start=0, end=50), "1": dict(start=50, end=150)}
    first, second = result(0, 1), result(1, 100)
    assert repair_terminal(first.segments + second.segments, first.cues + second.cues, {**bounds, "2": {}, "3": dict(start=150), "4": dict(end=9)}), "還沒開始的那幾段沒有時間，不影響"
    assert len({row.segment_id for row in first.segments + second.segments}) == 2
    first, second = result(0, 1), result(1, 100)
    second.cues[0].cue_id = 7_000_001
    with pytest.raises(ValueError, match="身份不明确"):
        repair_terminal(first.segments + second.segments, first.cues + second.cues, bounds)


# ---- 字詞時間 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("start, end, used", [(True, True, True), (True, False, False), (False, False, False)], ids=["both ends", "one end", "neither"])
def test_a_half_measured_answer_does_not_replace_complete_word_times(start, end, used):
    """重新對齊時只量到一半：先前量好的字詞時間留著，並註明這次沒有量完整。"""
    from twobyteasr.recognition.cue_forced_alignment import alignment_jobs, attach_results
    cues = three()
    jobs, runs = alignment_jobs(cues, language="English")
    attach_results(cues, runs, dict(model="old", results=[answer(job) for job in jobs]))
    before = copy.deepcopy(cues[1].forced_alignment)
    rows = [answer(job) for job in jobs]
    begin = jobs[1]["window_start_ms"]
    rows[1]["measurement"] = dict(state="measured", accepted=dict(start=dict(value_ms=begin + 100 if start else None), end=dict(value_ms=begin + 680 if end else None)))
    attach_results(cues, runs, dict(model="new", results=rows))
    now = cues[1].forced_alignment
    assert now["model"] == ("new" if used else "old") and bool(now.get("degraded")) is not used
    if not used:
        assert now["segments"] == before["segments"] and now["last_alignment_attempt"]["status"] == "partial" and now["last_alignment_attempt"]["model"] == "new"
    assert cues[0].forced_alignment["model"] == cues[2].forced_alignment["model"] == "new"


def test_spaces_moved_in_a_caption_move_every_measured_word():
    from twobyteasr.recognition.cue_forced_alignment import remap_whitespace_only
    piece = lambda start, end: dict(char_start=start, char_end=end, start_ms=start * 100, end_ms=end * 100)
    measured = dict(text="今天 去 山上", segments=[piece(0, 2), piece(3, 4), piece(5, 7)], second=dict(segments=[piece(0, 4), piece(5, 7)]),
                    boundaries=[dict(pos=0), dict(pos=3), dict(pos=5), dict(pos=7)], units_word=[["今天", 0, 2], ["去", 3, 4]], units_char=[["山", 5, 6]])
    kept = copy.deepcopy(measured)
    moved = remap_whitespace_only(measured, "今天去 山 上")
    read = lambda rows: [moved["text"][row["char_start"]:row["char_end"]] for row in rows]
    assert read(moved["segments"]) == ["今天", "去", "山 上"] and read(moved["second"]["segments"]) == ["今天去", "山 上"]
    assert [row["pos"] for row in moved["boundaries"]] == [0, 2, 4, 7]
    assert [moved["text"][row[1]:row[2]] for row in moved["units_word"] + moved["units_char"]] == ["今天", "去", "山"]
    assert [row["start_ms"] for row in moved["segments"]] == [0, 300, 500] and measured == kept, "時間不動，原本那份也不動"


# ---- 每句拿到的文字 --------------------------------------------------------------------------------------

LINE = "please wait here one two three four five six"


@pytest.mark.parametrize("low, high, words, expected", [
    (0, 3, "one two", "please wait here"),                      # 字幕上的字在這段聲音之後：不搬過來
    (3, 5, "please wait", "one two"),                           # 在這段聲音之前也一樣
    (0, 6, "here one", "here one"),                             # 在裡面，而且只出現一次：照字幕
    (0, 5, "?!", "please wait here one two"),                   # 沒有字可以比對：照時間
    (6, 9, "five six", "five six"),
])
def test_a_caption_takes_its_words_only_from_the_sound_it_covers(low, high, words, expected):
    from twobyteasr.recognition.cue_evidence_slice import slice_evidence
    assert slice_evidence(heard(LINE, letters=False), caption(low * 100, high * 100), "moss_text", caption=words) == expected


@pytest.mark.parametrize("inside", [1, 2, 4, 7])
def test_a_name_between_spaces_is_kept_whole_when_each_letter_has_its_own_time(inside):
    from twobyteasr.recognition.cue_evidence_slice import slice_evidence
    text = "go KeyPoint now"
    row, start = heard(text), len("go")
    before = slice_evidence(row, caption(0, (start + inside) * 100), "moss_text")
    after = slice_evidence(row, caption((start + inside) * 100, len("goKeyPointnow") * 100), "moss_text")
    assert (before, after) == ("go KeyPoint", "KeyPoint now")


@pytest.mark.parametrize("offset", [0, 4000])
def test_a_cut_is_moved_to_the_same_pause_wherever_the_sound_starts(offset):
    """只讀進後半段聲音時，切點要算在整部片的時間上，也不能往前挪到上一句已經量過的地方。"""
    from tests.test_a_cut_moves_only_to_a_real_pause import RATE, pair, sound
    from twobyteasr.recognition.cue_boundary_refine import propose_for_pair
    pcm = sound(10_000, (6700, 6900), (7400, 7440))
    left, right = pair(7080, start=5000, end=9000)
    part = pcm[offset * RATE // 1000:]
    change = propose_for_pair(left, right, part, RATE, offset_ms=offset)
    assert change is not None and abs(change.new_ms - 6900) <= 25 and change.old_ms == 7080
    assert propose_for_pair(left, right, part, RATE, offset_ms=offset, left_measured_end=6950) is None
