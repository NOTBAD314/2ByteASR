"""精華沒收進去的字幕先收著，返回完整錄影時要連譯文一起回來；這期間錄影檔搬了家、重新連結過，也要認得回來。"""
import copy
import json

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, people, rows
from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_returning_to_the_whole_recording_keeps_every_caption import HIGHLIGHTS, highlight, saved, state
from tests.test_six_usage_fixes import _words
from twobyteasr.media.link_manifest import relocate_project_downloads, sha256
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, save_project
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.set_aside_captions import KEY as NOTED
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_video_clip, relink_media_asset
from twobyteasr.timeline.studio_edit_sequence import VideoSegment, sequence_of, store_sequence

APP = QApplication.instance() or QApplication([])
MOVED = "E:/moved/rec.flv"
RECORDS, SHOWN = "translation_records", "translations"


def whole(project):
    command = restore_full_sequence_command(project)
    command.redo()
    return command


def relink(project, path=MOVED, asset=0, **more):
    asset_id = project.media_pool[asset].asset_id
    command = media_graph_command(project, "重新链接素材", lambda draft: relink_media_asset(draft, asset_id, path, **more))
    command.redo()
    return command


def plain_texts_only(project):
    """舊專案：譯文只有一份「字幕編號 → 文字」，沒有來歷。"""
    del project.generation_metadata[RECORDS]
    return project


def made_by_an_older_version(project):
    """2026-12-27 以前收著的字幕只記路徑，不記是哪一份素材，也沒有譯文。"""
    for entry in project.studio_state.get(STASH_KEY, {}).get("entries", ()):
        entry.pop("translation", None)
        entry["anchor"].pop("asset_id", None)
    for edit in project.studio_state.get(NOTED, {}).get("edits", ()):
        edit.pop("assets", None)
    return project


def waiting(project):
    return [entry["cue"]["id"] for entry in project.studio_state.get(STASH_KEY, {}).get("entries", ())]


def same(before, project):
    return not [row for row in differences(before, project.to_dict()) if row[0] != "/updated_at"]


def back_and_forth(project, states, commands):
    for _ in range(2):
        for number in reversed(range(len(commands))):
            commands[number].undo()
            assert not getattr(commands[number], "error", "") and same(states[number], project)
        for number, command in enumerate(commands):
            command.redo()
            assert not getattr(command, "error", "") and same(states[number + 1], project)


# ---------------------------------------------------------------- 譯文

@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
@pytest.mark.parametrize("kind", ["records", "plain texts"])
def test_every_caption_comes_back_with_its_translation(tmp_path, kind, ranges, reopened):
    project = film() if kind == "records" else plain_texts_only(film())
    before = rows(project)
    assert all(row[5] for row in before)
    highlight(project, ranges)
    if reopened:
        project = saved(project, tmp_path / "cut.2byteproj")
    whole(project)
    assert rows(project) == before
    statuses = subtitle_translation.statuses(project)
    subtitle_translation.sync_render_view(project)          # 之後改任何一句譯文，都會照紀錄重列一次
    assert rows(project) == before
    if kind == "records":
        assert set(statuses.values()) == {subtitle_translation.MANUAL}


def test_a_translation_comes_back_with_everything_known_about_it():
    project = film()
    subtitle_translation.set_manual(project, "pass1", "second try")
    records = project.generation_metadata[RECORDS]["records"]
    records["pass3"].update(origin="ai", model="some-model", provider="somebody", glossary_digest="abc")
    records["guest1"].update(status=subtitle_translation.FAILED, text="", error="timeout")
    del project.generation_metadata[SHOWN]["guest1"]
    before, shown, statuses = copy.deepcopy(records), rows(project), subtitle_translation.statuses(project)
    assert before["pass1"]["previous"]
    highlight(project, [(11_000, 13_500)])
    assert project.generation_metadata[RECORDS]["records"].keys() == {"host2"}       # 不在時間軸上的，不算在這支片裡
    whole(project)
    assert project.generation_metadata[RECORDS]["records"] == before
    assert rows(project) == shown and subtitle_translation.statuses(project) == statuses


@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
@pytest.mark.parametrize("kind", ["records", "plain texts", "no translations"])
def test_each_step_goes_back_and_forward_exactly(kind, ranges):
    project = film() if kind == "records" else plain_texts_only(film())
    if kind == "no translations":
        del project.generation_metadata[SHOWN]
    states, commands = [state(project)], []
    for step in (lambda: highlight(project, ranges), lambda: relink(project), lambda: whole(project)):
        commands.append(step())
        states.append(state(project))
    assert kind != "no translations" or not {RECORDS, SHOWN} & project.generation_metadata.keys()
    back_and_forth(project, states, commands)


def test_a_translation_changed_in_the_highlight_is_kept():
    """「等一下说话」從中間剪開，剩下的那半句仍是同一句字幕；在精華裡改過的譯文不能被收著的舊譯文蓋掉。"""
    project = film()
    before = rows(project)
    highlight(project, [(19_000, 20_600)])
    assert [cue.id for cue in project.cues] == ["pass2"]
    subtitle_translation.set_manual(project, "pass2", "changed in the highlight")
    whole(project)
    assert [row[:5] for row in rows(project)] == [row[:5] for row in before]
    assert {row[0]: row[5] for row in rows(project)} == {
        **{row[0]: row[5] for row in before}, "pass2": "changed in the highlight"}


def test_the_rest_of_a_caption_is_deleted_in_the_highlight():
    project = film()
    before = rows(project)
    highlight(project, [(11_000, 20_600)])
    start = next(cue.start_ms for cue in project.cues if cue.id == "pass2")
    ripple_ranges_command(project, [(start - 50, start + 600)]).redo()
    assert [cue.id for cue in project.cues] == ["host2"]
    whole(project)
    assert rows(project) == before


def test_what_two_highlights_in_a_row_left_out():
    project = film()
    before = {row[0]: row for row in rows(project)}
    highlight(project, [(11_000, 46_000)])
    highlight(project, [(29_000, 32_000)])
    whole(project)
    assert {row[0]: row for row in rows(project)} == before


@pytest.mark.parametrize("kind", ["records", "plain texts"])
@pytest.mark.parametrize("order", ["cut role own whole", "cut role whole own", "role cut own whole", "role cut whole own"])
@pytest.mark.parametrize("role", ["ignore", "game", "merge:HOST"])
@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
def test_the_translations_of_a_speaker_who_was_away(ranges, role, order, kind):
    project = film() if kind == "records" else plain_texts_only(film())
    before, who = rows(project), people(project)
    states, commands = [state(project)], []
    for step in order.split():
        commands.append({"cut": lambda: highlight(project, ranges), "whole": lambda: whole(project),
                         "role": lambda: give(project, ("PASSER", role)), "own": lambda: give(project, ("PASSER", OWN))}[step]())
        states.append(state(project))
    assert rows(project) == before and people(project) == who
    subtitle_translation.sync_render_view(project)
    assert rows(project) == before
    assert kind != "records" or set(subtitle_translation.statuses(project).values()) == {subtitle_translation.MANUAL}
    project.generation_metadata.update(copy.deepcopy(states[-1]["generation_metadata"]))
    back_and_forth(project, states, commands)


@pytest.mark.parametrize("managed", [True, False])
def test_a_project_with_recognition_evidence(tmp_path, managed):
    source = recognised(5, 90)
    path = save_project(source, tmp_path / "a.2byteproj")
    project = opened(path, managed=managed)
    records = copy.deepcopy(dict(project.generation_metadata[RECORDS])["records"])
    shown = dict(project.generation_metadata[SHOWN])
    highlight(project, [(20_000, 60_000), (100_000, 130_000)])
    assert len(project.generation_metadata[SHOWN]) < len(shown)
    project = opened(save_project(project, path), managed=managed)
    relink(project, str(tmp_path / "elsewhere" / "sample.mp4"))
    whole(project)
    assert dict(project.generation_metadata[SHOWN]) == shown
    assert dict(project.generation_metadata[RECORDS])["records"] == records


# ---------------------------------------------------------------- 錄影檔搬了家

@pytest.mark.parametrize("path", [MOVED, "D:/converted.mp4"], ids=["other folder", "other name"])
@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
def test_the_recording_was_moved_after_the_highlight(tmp_path, ranges, reopened, path):
    project = film()
    before = rows(project)
    highlight(project, ranges)
    relink(project, path)
    if reopened:
        project = saved(project, tmp_path / "cut.2byteproj")
    whole(project)
    assert rows(project) == before
    assert STASH_KEY not in project.studio_state
    assert restore_full_sequence_command(project) is None


def test_the_recording_was_moved_and_moved_back():
    project = film()
    before = rows(project)
    highlight(project, HIGHLIGHTS["inside"])
    relink(project).undo()
    whole(project)
    assert rows(project) == before


def test_moved_twice_with_a_highlight_in_between():
    project = film()
    before = {row[0]: row for row in rows(project)}
    highlight(project, [(11_000, 46_000)])
    relink(project)
    highlight(project, [(29_000, 32_000)])
    relink(project, "F:/again/last.mkv")
    whole(project)
    assert {row[0]: row for row in rows(project)} == before


@pytest.mark.parametrize("order", ["role cut moved own whole", "role cut moved whole own", "role cut whole moved own",
                                   "cut role moved own whole", "cut moved role whole own", "role moved cut whole own"])
@pytest.mark.parametrize("older", [False, True], ids=["now", "older version"])
@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
def test_a_speaker_was_away_when_the_recording_moved(tmp_path, ranges, older, order):
    project = film()
    before, who = rows(project), people(project)
    for step in order.split():
        {"cut": lambda: highlight(project, ranges), "whole": lambda: whole(project), "moved": lambda: relink(project),
         "role": lambda: give(project, ("PASSER", "ignore")), "own": lambda: give(project, ("PASSER", OWN))}[step]()
        if older and step == "cut":
            made_by_an_older_version(project)
    if older:                                   # 舊版收著的字幕本來就沒有譯文可還；字幕本身要在
        assert [(*row[:5], row[6]) for row in rows(project)] == [(*row[:5], row[6]) for row in before]
    else:
        assert rows(project) == before
    assert people(project) == who and STASH_KEY not in project.studio_state


@pytest.mark.parametrize("path", [MOVED, "D:/converted.mp4"], ids=["other folder", "other name"])
def test_a_highlight_cut_by_an_older_version(path):
    project = film()
    before = [(*row[:5], row[6]) for row in rows(project)]
    highlight(project, HIGHLIGHTS["inside"])
    made_by_an_older_version(project)
    relink(project, path)
    whole(project)
    assert [(*row[:5], row[6]) for row in rows(project)] == before
    assert STASH_KEY not in project.studio_state


# ---------------------------------------------------------------- 不是同一份錄影，就不能放上去

def two_recordings():
    """主錄影後面接第二份錄影的前二十秒，上面有一句自己的字幕。"""
    project = film()
    project.media_pool.append(MediaAsset("second", "D:/second.flv", duration_ms=20_000,
                                         video_metadata=dict(has_video=True, width=1280, height=720)))
    sequence = sequence_of(project)
    track = next(track for track in project.video_tracks if track.clips)
    clip = add_video_clip(project, track.id, "second", timeline_in_ms=60_000)
    if clip.id not in {segment.id for segment in sequence.segments}:
        sequence.segments.append(VideoSegment(clip.id, "D:/second.flv", 0, 20_000, 60_000, 80_000))
    store_sequence(project, sequence)
    project.cues.append(StudioCue("other", 65_000, 65_750, "第二份", "HOST", original_text="第二份"))
    project.studio_state[KEY]["instances"]["other"] = dict(
        text="第二份", words=_words("第二份", 65_000, 250), word_alignment="exact_token_text")
    subtitle_translation.set_manual(project, "other", "line other")
    project.validate()
    return project


@pytest.mark.parametrize("moved", [(), (0,), (1,), (0, 1)], ids=["nothing", "the first", "the second", "both"])
@pytest.mark.parametrize("older", [False, True], ids=["now", "older version"])
def test_captions_of_another_recording_wait_for_that_one(tmp_path, moved, older):
    project = two_recordings()
    before = rows(project)
    highlight(project, HIGHLIGHTS["inside"])
    assert set(waiting(project)) == {"host1", "pass1", "pass3", "other"}
    if older:
        made_by_an_older_version(project)
    for asset in moved:
        relink(project, ["E:/moved/rec.flv", "E:/moved/second.flv"][asset], asset)
    whole(project)
    assert [row[:5] for row in rows(project)] == [row[:5] for row in before if row[0] != "other"]
    assert waiting(project) == ["other"]                             # 留著，不丟掉，也不放到別的錄影上
    assert restore_full_sequence_command(project) is None            # 沒有可以放回來的，再按不會多出一步
    project = saved(project, tmp_path / "two.2byteproj")
    assert waiting(project) == ["other"] and restore_full_sequence_command(project) is None


def test_an_unknown_old_path_is_kept_rather_than_guessed():
    """舊版沒記是哪一份素材；路徑已經不在、名字也對不上，專案裡又不只一份檔案時，不亂放。"""
    project = two_recordings()
    highlight(project, HIGHLIGHTS["inside"])
    made_by_an_older_version(project)
    relink(project, "E:/one.mkv", 0)
    relink(project, "E:/two.mkv", 1)
    left = waiting(project)
    whole(project)
    assert {cue.id for cue in project.cues} == {"host2", "pass2", "guest1"}
    assert waiting(project) == left


def test_a_downloaded_recording_found_beside_the_moved_project(tmp_path):
    """整個下載資料夾搬走後開啟專案，路徑會自動更新；收著的字幕和它們的來源紀錄也要跟著。"""
    old, new = tmp_path / "old", tmp_path / "new"
    new.mkdir()
    (new / "video.mp4").write_bytes(b"recording")
    link = dict(platform="site", video_id="v1", task_id="t1", manifest_name="download.json", media_sha256=sha256(new / "video.mp4"))
    project = film()
    relink(project, str(old / "video.mp4"))
    project.media_pool[0].video_metadata["link_source"] = link
    for receipt in project.studio_state[KEY]["instances"].values():
        receipt["source_path"] = str(old / "video.mp4")
    before = rows(project)
    highlight(project, HIGHLIGHTS["inside"])
    (new / "download.json").write_text(json.dumps(dict(
        schema_version=1, version=1, platform="site", video_id="v1", task_id="t1", subtitles=[],
        media=dict(path="video.mp4", sha256=link["media_sha256"], bytes=9))), encoding="utf-8")
    assert relocate_project_downloads(project, new / "a.2byteproj") == 1
    whole(project)
    assert rows(project) == before
    assert {receipt["source_path"] for receipt in project.studio_state[KEY]["instances"].values()} == {str(new / "video.mp4")}
