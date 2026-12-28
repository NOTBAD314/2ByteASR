"""做到一半的結果、只刪一半的片段、只聽一條聲音：拿到的是最完整而且沒壞的那份，不該動的那一半不動。"""
import copy
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

import subtitle_core as core
from tests.studio_layers import studio
from tests.test_clip_menu_20261216 import MENUS, _menus_go_before_the_program_ends, opened_menu  # noqa: F401  (fixture)
from tests.test_link_word_onsets import imported
from tests.test_only_lines_that_belong_together_are_refined_together import work
from tests.test_studio_av_placement import _asset, app, project  # noqa: F401  (fixture)
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, shown, task  # noqa: F401  (fixture)
from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
from twobyteasr.projects.studio_project import load_project
from twobyteasr.subtitle_rules.sentence_refine import CueRefineAction
from twobyteasr.subtitle_rules.sentence_refine_ranges import input_version, make_ranges, rebind_speaker_only
from twobyteasr.timeline.link_timing import cue_start_anchors
from twobyteasr.timeline.studio_commands import split_cue_command
from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command


# ---- 中斷的任務 --------------------------------------------------------------------------------------------------

def finished(running, texts, translation=None):
    """辨識全部做完、只差寫出成品時留下的那一份。"""
    segments = [core.SpeechSegment(segment_id=number + 1, start=number * 3., end=number * 3. + 2, text=text, confidence=.9, words=[], speaker="S00") for number, text in enumerate(texts)]
    cues = [core.SubtitleCue(cue_id=number + 1, start=number * 3., end=number * 3. + 2, text=text, speaker="S00") for number, text in enumerate(texts)]
    rows = core.serialize_segments(segments)
    for number, row in enumerate(rows):
        row["caption_arbitration"] = {"由來": texts[number]}
    return running.publish("delivery:0", dict(arguments=dict(cues=core.serialize_cues(cues), segments=rows), context={}, report={}, translation=translation), {"設定": 1})


def test_a_task_that_only_missed_the_last_step_shows_everything(task):
    """已有完整一份時用完整的，不去拼湊分片；譯文與每句的由來都跟著。"""
    running, folder = task
    shard(folder, running, 0, "只有第一段")
    finished(running, ["第一句", "第二句", "第三句"], {"translations": {"1": "One"}})
    saved = load_project(results_of(running).results[0].project_path)
    assert [cue.text for cue in saved.cues] == ["第一句", "第二句", "第三句"]
    assert saved.generation_metadata["translations"] == {"1": "One"}
    kept = [row["caption_arbitration"]["由來"] for row in sorted(saved.asr_evidence.values(), key=lambda row: row["start_ms"]) if "由來" in (row.get("caption_arbitration") or {})]
    assert kept == ["第一句", "第二句", "第三句"]


@pytest.mark.parametrize("fault", ["changed on disk", "another step"])
def test_a_complete_copy_that_is_damaged_is_not_shown(task, fault):
    running, folder = task
    shard(folder, running, 0, "第一段")
    path = finished(running, ["第一句", "第二句"])
    row = json.loads(path.read_text("utf-8"))
    if fault == "changed on disk":
        row["payload"]["arguments"]["cues"][0]["text"] = "被改過"
    else:
        row["key"] = "alignment:0"
    path.write_text(json.dumps(row, ensure_ascii=False), "utf-8")
    assert shown(results_of(running)) == [(0, 2000, "第一段")]


# ---- 只刪一半、只聽一條 ------------------------------------------------------------------------------------------

def dual(project):
    """有兩條音軌的影片：一個畫面片段跟著兩個聲音片段。"""
    from twobyteasr.timeline.studio_media_pool import apply_placement, placement_plan
    asset = _asset(project, "dual.mkv")
    apply_placement(project, placement_plan(project, asset, timeline_in_ms=70_000))
    picture = next(clip for lane in project.video_tracks for clip in lane.clips if clip.asset_id == asset)
    sounds = [clip for lane in project.audio_tracks for clip in lane.clips if clip.linked_video_clip_id == picture.id]
    return picture, sounds


def test_half_of_a_film_with_several_sound_tracks_is_never_deleted(project):
    picture, sounds = dual(project)
    assert len(sounds) == 2
    before = copy.deepcopy((project.video_tracks, project.audio_tracks, project.av_track_groups))
    for chosen in (ClipSelection({picture.id}, set(), set()), ClipSelection(set(), {sounds[0].id}, set()), ClipSelection(set(), {sounds[1].id}, set()), ClipSelection({picture.id}, {sounds[0].id}, set())):
        chosen.alone = True
        with pytest.raises(ValueError, match="多音轨素材暂不支持"):
            delete_selection_command(project, chosen).redo()
        assert (project.video_tracks, project.audio_tracks, project.av_track_groups) == before


@pytest.mark.parametrize("linked", [True, False])
def test_listening_to_one_sound_track_plays_only_that_track(project, linked):
    """獨聽聲音軌：還連動著畫面時聽到的是那段影片的聲音，已分離時只聽到那條聲音軌。"""
    track = create_video_track(project)
    clip = add_video_clip(project, track.id, _asset(project, "clip.mp4"), timeline_in_ms=0)
    group = next(group for group in project.av_track_groups if group.video_track_id == track.id)
    sound = next(lane for lane in project.audio_tracks if lane.id == group.audio_track_id)
    if not linked:
        group.linked = False
        for item in sound.clips:
            item.linked_video_clip_id = item.link_group_id = ""
        clip.audio_enabled = False
    heard = lambda: {(layer["track_id"], layer["asset_id"]) for layer in preview_audio_layers(capture_audio_graph(project), 500)}
    everything = heard()
    sound.soloed = True
    assert len(everything) > 1 and heard() == {(track.id if linked else sound.id, clip.asset_id)}


# ---- 說話人合併時還在跑的斷句 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("locked", [(), ("S2",), ("S3",)])
def test_a_late_line_break_never_reaches_a_speaker_that_is_locked(locked):
    """斷句送出後把甲併進乙：結果仍可用在併過去的字幕上，但乙是鎖定的就不行。"""
    project = work()
    project.studio_state["locked_speakers"] = list(locked)
    unit, = make_ranges(project.cues, project, "zh", combine=True)
    expected = input_version(project.cues, project)
    current = [copy.copy(cue) for cue in project.cues]
    for cue in current:
        cue.speaker_id = "S2"
    action = CueRefineAction(unit.cue.id)
    assert rebind_speaker_only(unit, current, project, expected, action) is None, "沒有合併紀錄，就不能當作同一個人"
    project.generation_metadata["speaker_organization"] = {"current_speaker_ids": {"S1": "S2"}}
    rebound = rebind_speaker_only(unit, current, project, expected, action)
    if "S2" in locked:
        assert rebound is None
    else:
        assert rebound.cue.speaker_id == "S2" and rebound.cue.id == unit.cue.id and rebound.cue.text == unit.cue.text
    current[1].text = "使用者剛改的字"
    assert rebind_speaker_only(unit, current, project, expected, action) is None


# ---- 下載字幕的逐字起點 --------------------------------------------------------------------------------------------

def test_each_half_of_a_downloaded_line_keeps_the_starts_of_its_own_words():
    project, _ = imported()
    cue = project.cues[0]
    whole = cue_start_anchors(project, cue)
    assert len(whole) >= 4
    second = whole[2]
    split_cue_command(project, cue.id, second["start_ms"], cue.text[:second["char_start"]], cue.text[second["char_start"]:]).redo()
    a, b = project.cues[:2]
    assert (a.end_ms, b.start_ms) == (second["start_ms"],) * 2
    found = [(row["text"], row["start_ms"]) for half in (a, b) for row in cue_start_anchors(project, half)]
    assert found == [(row["text"], row["start_ms"]) for row in whole]
    assert [row["char_start"] for row in cue_start_anchors(project, b)][0] == 0


# ---- 鎖定的字幕軌選單 ----------------------------------------------------------------------------------------------

def test_a_locked_subtitle_track_offers_no_way_to_replace_or_retime_it(tmp_path, monkeypatch):
    from twobyteasr.timeline.studio_track_delete import track_menu
    names = ("导入字幕并替换此轨道…", "字幕轨道的说话人和语言…", "字幕时间同步…")
    with studio(tmp_path, monkeypatch) as page:
        speaker = page.project.cues[0].speaker_id
        for locked in (False, True):
            page.timeline.locked_speakers = {speaker} if locked else {"別人"}
            menu = opened_menu(monkeypatch, lambda: track_menu(page, "subtitle", speaker, None))
            assert [menu[name].isEnabled() for name in names] == [not locked] * 3
            assert menu["与外部字幕比较…"].isEnabled()
