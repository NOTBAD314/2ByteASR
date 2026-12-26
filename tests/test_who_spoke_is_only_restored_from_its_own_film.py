"""從舊的說話人紀錄找回字幕：只用這部影片自己的紀錄，已經校對過的字不動，該請使用者確認身份時才請。"""
import copy
import json
import os

import pytest

from twobyteasr.projects.speaker_organization import BACKGROUND
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.speaker_recovery import candidate_snapshot, load_candidate_snapshot, rebuild_selected_speakers


def said(who, times, start=0.0, step=10.0, length=2.0, text="说了话"):
    return [dict(speaker=who, start=start + step * n, end=start + step * n + length, text=f"{who}{text}{n}") for n in range(times)]


# ---------------------------------------------------------------- 讀取舊紀錄

@pytest.fixture
def old(tmp_path):
    """一部真的在硬碟上的影片、它的舊辨識紀錄，和一個沒有保存說話人紀錄的工程。"""
    film = tmp_path / "film.mp4"
    film.write_bytes(b"picture and sound" * 100)
    stat = film.stat()
    identity = dict(path=str(film), size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    folder = tmp_path / "cache"
    folder.mkdir()
    project = SubtitleProject(StudioMedia(str(film), duration_ms=200_000), speakers=[StudioSpeaker("S01", "主播"), StudioSpeaker("S02", "来宾")],
                              cues=[StudioCue("a", 0, 2000, "大家好", "S01"), StudioCue("b", 5000, 7000, "你好", "S02")])
    project.validate()
    project.generation_metadata.pop("speaker_recovery", None)

    def store(rows, vad=None, **changed):
        (folder / "moss.json").write_text(json.dumps({"identity": {**identity, **changed}, "data": {"segments": rows}}), "utf-8")
        if vad is not None:
            (folder / "firered_vad.json").write_text(vad if isinstance(vad, str) else json.dumps(vad), "utf-8")
        return project, folder, film, identity
    return store


def test_the_record_of_this_film_is_used(old):
    rows = said("S01", 12) + said("S02", 3, start=5.0)
    project, folder, _film, _identity = old(rows)
    found = load_candidate_snapshot(project, folder)
    assert found["raw_segments"] == rows and found["utterance_counts"] == {"S01": 12, "S02": 3}
    assert found["retained_at_recognition"] == ["S01", "S02"] and not found["confirmed_by"]


@pytest.mark.parametrize("what", ["longer file", "edited later", "both"])
def test_a_film_that_was_changed_afterwards_is_refused(old, what):
    """同一個路徑換了內容：舊紀錄說的是另一部影片，用了會把別人的話放進來。"""
    project, folder, film, identity = old(said("S01", 2))
    if what != "edited later":
        film.write_bytes(film.read_bytes() + b"more")
    os.utime(film, ns=(identity["mtime_ns"] + (0 if what == "longer file" else 5_000_000_000),) * 2)
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(ValueError, match="媒体已变化"):
        load_candidate_snapshot(project, folder)
    assert project.to_dict() == before


def test_a_film_that_is_not_there_can_still_use_its_own_record(old):
    project, folder, film, _identity = old(said("S01", 2))
    film.unlink()
    assert load_candidate_snapshot(project, folder)["utterance_counts"] == {"S01": 2}


def test_an_empty_or_missing_record_says_so(old):
    project, folder, _film, _identity = old([])
    with pytest.raises(ValueError, match="没有 MOSS 段"):
        load_candidate_snapshot(project, folder)
    with pytest.raises(ValueError, match="没有缓存路径"):
        load_candidate_snapshot(project)


def test_the_report_leads_to_the_record_and_to_the_expected_number_of_people(old, tmp_path):
    project, folder, _film, _identity = old(said("S01", 12) + said("S02", 11, start=5.0))
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"cache": {"directory": str(folder)}, "settings": {"content_profile": {"expected_speakers": 3}}}), "utf-8")
    project.report_path = str(report)
    assert load_candidate_snapshot(project)["expected_speakers"] == 3
    report.write_text(json.dumps({"cache": {"directory": str(folder)}}), "utf-8")
    assert load_candidate_snapshot(project)["expected_speakers"] == 0


@pytest.mark.parametrize("whose", ["this film", "another film", "damaged", "wrong shape"])
def test_where_speech_was_heard_is_only_taken_from_the_same_film(old, whose):
    _project, _folder, _film, identity = old(said("S01", 2))
    heard = [[0, 2000], [10_000, 12_000]]
    record = {"this film": dict(identity=identity, data=heard), "another film": dict(identity={**identity, "size": 1}, data=heard),
              "damaged": '{"identity": ', "wrong shape": dict(identity=identity, data="all")}[whose]
    project, folder, *_ = old(said("S01", 2), vad=record)
    found = load_candidate_snapshot(project, folder)
    assert found.get("vad_intervals") == (heard if whose == "this film" else None) and len(found["raw_segments"]) == 2


@pytest.mark.parametrize("start, end", [(-0.5, 1.0), (2.0, 2.0), (3.0, 1.0), (0.0, float("nan")), (0.0, float("inf")), (float("-inf"), 1.0)])
def test_a_record_with_impossible_times_is_refused(start, end):
    with pytest.raises(ValueError, match="时间区间无效"):
        candidate_snapshot(said("S01", 2) + [dict(speaker="S02", start=start, end=end, text="坏的")])
    assert candidate_snapshot(said("S01", 1))["utterance_counts"] == {"S01": 1}        # 從 0 秒開始是正常的


# ---------------------------------------------------------------- 什麼時候要請使用者確認

@pytest.mark.parametrize("rows, kept, expected, source, asks", [
    (said("S01", 3), ["S01"], 0, None, False),                          # 只有一個人，字幕裡就是他
    (said("S01", 3), ["S01"], 1, None, False),
    (said("S01", 3), ["S01"], 2, None, True),                           # 使用者說有兩個人，只找到一個
    (said("S01", 3), [], 1, None, True),                                # 說有一個人，字幕裡卻沒有他
    (said("S01", 3), [], 0, None, False),                               # 只說過幾句，沒留在字幕裡也不用問
    (said("S01", 11), [], 0, None, True),                               # 說了很多句，字幕裡卻沒有他
    (said("S01", 11), ["S01"], 0, None, False),
    (said("S01", 3) + said("S02", 1, start=5.0), ["S01", "S02"], 2, None, True),
    (said("S01", 3), ["S01"], 1, "filetrans", True),                    # 編號不是人：一律要確認
    ([dict(row, speaker_evidence={"source": "nemotron"}) for row in said("S01", 1)] + said("S01", 1, start=5.0), ["S01"], 1, None, True),
])
def test_the_user_is_asked_exactly_when_the_people_are_unclear(rows, kept, expected, source, asks):
    assert candidate_snapshot(rows, kept, expected, source=source)["needs_confirmation"] is asks


def test_people_who_speak_more_than_ten_times_are_main_and_the_others_are_marked():
    found = candidate_snapshot(said("S01", 11) + said("S02", 10, start=5.0))
    assert found["roles"] == {"S01": "main", "S02": "game"} and set(found["reasons"]) == {"S02"}
    assert set(candidate_snapshot(said("S01", 11) + said("S02", 10, start=5.0), source="native")["roles"].values()) == {"unconfirmed"}
    assert candidate_snapshot(said("S01", 2))["reasons"] == {}          # 只有一個人時沒有「樣本不足」可說


# ---------------------------------------------------------------- 照選擇重建

def film():
    """主播有校對過的字幕；來賓和路人只在原始紀錄裡。"""
    rows = [dict(speaker="S01", start=0.0, end=2.0, text="大家豪"), dict(speaker="S02", start=3.0, end=5.0, text="你好啊"),
            dict(speaker="S03", start=6.0, end=8.0, text="让一让"), dict(speaker="S02", start=9.0, end=11.0, text="没问题"),
            dict(speaker="S01", start=12.0, end=14.0, text="开始吧")]
    project = SubtitleProject(StudioMedia("", duration_ms=20_000), speakers=[StudioSpeaker("S01", "主播", color="#AA3344")],
                              cues=[StudioCue("one", 0, 2000, "大家好", "S01"), StudioCue("two", 12_000, 14_000, "开始吧", "S01")])
    project.validate()
    state = candidate_snapshot(rows, ["S01"])
    state["cue_cache"] = {"S01": [dict(cue.to_dict() if hasattr(cue, "to_dict") else vars(cue)) for cue in copy.deepcopy(project.cues)]}
    project.generation_metadata["speaker_recovery"] = state
    return project, state


def words(project):
    return [(cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in project.cues]


HOST = [(0, 2000, "大家好", "S01"), (12_000, 14_000, "开始吧", "S01")]
GUEST = [(3000, 5000, "你好啊", "S02"), (9000, 11_000, "没问题", "S02")]
PASSER = [(6000, 8000, "让一让", "S03")]


@pytest.mark.parametrize("roles, expected", [
    ({"S01": "main", "S02": "main", "S03": "ignore"}, HOST + GUEST),
    ({"S01": "main", "S02": "main", "S03": "main"}, HOST + GUEST + PASSER),
    ({"S01": "main", "S02": "merge:S01", "S03": "ignore"}, HOST + [(*row[:3], "S01") for row in GUEST]),
    ({"S01": "main", "S02": "main", "S03": "game"}, HOST + GUEST + [(*row[:3], BACKGROUND) for row in PASSER]),
    ({"S01": "ignore", "S02": "main", "S03": "ignore"}, GUEST),
])
def test_each_choice_brings_back_exactly_those_lines(roles, expected):
    project, state = film()
    before = copy.deepcopy(project.to_dict())
    result = rebuild_selected_speakers(project, state, roles)
    assert words(result) == sorted(expected)
    assert {speaker.id for speaker in result.speakers} == {row[3] for row in expected}
    host = next((speaker for speaker in result.speakers if speaker.id == "S01"), None)
    assert host is None or (host.name, host.color) == ("主播", "#AA3344")
    assert project.to_dict() == before
    evidence = result.generation_metadata["speaker_recovery"]
    assert evidence["roles"] == roles and evidence["confirmed_by"] == "user" and not evidence["needs_confirmation"]


def test_corrections_made_after_the_record_was_saved_are_kept():
    project, state = film()
    project.cues[0].text = "大家晚上好"
    project.cues.append(StudioCue("mine", 15_000, 16_000, "自己加的", "S01"))
    result = rebuild_selected_speakers(project, state, {"S01": "main", "S02": "main", "S03": "ignore"})
    assert words(result) == sorted([(0, 2000, "大家晚上好", "S01"), HOST[1], (15_000, 16_000, "自己加的", "S01"), *GUEST])


@pytest.mark.parametrize("roles", [
    {"S01": "main", "S02": "main"},                                       # 少一個
    {"S01": "main", "S02": "main", "S03": "boss"},
    {"S01": "main", "S02": "merge:S03", "S03": "ignore"},                 # 併到不顯示的人
    {"S01": "main", "S02": "merge:S09", "S03": "ignore"},
    {"S01": "ignore", "S02": "ignore", "S03": "ignore"},                  # 一個都不留
])
def test_a_choice_that_makes_no_sense_changes_nothing(roles):
    project, state = film()
    before = copy.deepcopy((project.to_dict(), state))
    with pytest.raises(ValueError):
        rebuild_selected_speakers(project, state, roles)
    assert (project.to_dict(), state) == before


def test_someone_without_a_single_word_cannot_be_chosen():
    project, state = film()
    state["raw_segments"][2]["text"] = "  "
    with pytest.raises(ValueError, match="S03"):
        rebuild_selected_speakers(project, state, {"S01": "main", "S02": "main", "S03": "main"})
    state["allow_raw_recovery"] = False                                    # 正式字幕來自別的服務：不能拿原始聽寫蓋上去
    with pytest.raises(ValueError, match="S02"):
        rebuild_selected_speakers(project, state, {"S01": "main", "S02": "main", "S03": "ignore"})
