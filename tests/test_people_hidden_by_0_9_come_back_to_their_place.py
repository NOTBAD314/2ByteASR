"""0.9 版建立工程時，會自動藏起話很少的人。現在的版本打開這種工程，會把他們的字幕放回來：
用預設辨識（MOSS）做的工程也要打得開；藏起來之後剪過片，字幕要落在剪後的位置，和沒被藏的人一樣。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.speaker_recovery import apply_candidate_role, candidate_snapshot
from twobyteasr.timeline.set_aside_captions import KEY as NOTED
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

APP = QApplication.instance() or QApplication([])
TALK = ["HOST", "SHY", "HOST", "PASSER", "HOST", "SHY", "HOST", "GUEST", "HOST", "PASSER"]
FILM = "D:/rec.flv"
CUTS = {"前面剪掉一段": [(500, 2500)], "剪掉兩段": [(6000, 9000), (18_500, 20_500)],
        "剪掉有他說話的一段": [(2800, 5200)], "剪掉結尾": [(26_500, 30_000)], "剪到只剩中間": [(0, 8000), (22_000, 30_000)]}


def film(source="moss"):
    """三十秒的錄影：主播、來賓，以及話很少的兩個人。"""
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who) for rank, who in enumerate(TALK)]
    project = SubtitleProject(StudioMedia(FILM, duration_ms=30_000), cues=cues, speakers=[
        StudioSpeaker("HOST", "主播"), StudioSpeaker("SHY", "小声的人", color="#33AAFF"),
        StudioSpeaker("PASSER", "路人", color="#FFAA33"), StudioSpeaker("GUEST", "来宾")])
    project.generation_metadata["speaker_recovery"] = candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in cues], source=source)
    project.validate()
    return project


def hide(project, *labels):
    """0.9 版做的事：從自己的字幕軌藏起來，不管是哪一種辨識；旁邊沒有任何剪輯記錄。"""
    recovery = project.generation_metadata["speaker_recovery"]
    recovery["cue_cache"] = {label: [dict(copy.deepcopy(vars(cue))) for cue in project.cues if cue.speaker_id == label] for label in labels}
    recovery["roles"].update(dict.fromkeys(labels, "ignore"))
    recovery["role_decisions"] = dict.fromkeys(labels, "low_share")
    organization = project.generation_metadata.setdefault("speaker_organization", {})
    organization["original_speakers"] = {speaker.id: dict(vars(speaker)) for speaker in project.speakers if speaker.id in labels}
    organization["low_share_policy"] = {"version": "low-share-speakers-v1", "ignored": {label: {"cues": 2} for label in labels}}
    project.cues = [cue for cue in project.cues if cue.speaker_id not in labels]
    project.speakers = [speaker for speaker in project.speakers if speaker.id not in labels]
    project.validate()
    return project


def cut(project, ranges):
    ripple_ranges_command(project, ranges).redo()
    project.studio_state.pop(NOTED, None)           # 0.9 版沒有這份記錄
    return project


def lines(project):
    return [(cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in project.cues]


def reopened(project, path):
    return load_project(save_project(project, path))


@pytest.mark.parametrize("source", ["moss", "native", "nemotron", "filetrans", "diarizen"])
def test_the_project_opens_whatever_recognized_it(tmp_path, source):
    opened = reopened(hide(film(source), "SHY", "PASSER"), tmp_path / "old.2byteproj")
    assert lines(opened) == lines(film())
    recovery = opened.generation_metadata["speaker_recovery"]
    assert recovery["roles"] == film(source).generation_metadata["speaker_recovery"]["roles"]
    assert {speaker.id: (speaker.name, speaker.color, speaker.is_host, speaker.hidden) for speaker in opened.speakers} == {
        speaker.id: (speaker.name, speaker.color, speaker.is_host, speaker.hidden) for speaker in film().speakers}
    assert lines(reopened(opened, tmp_path / "new.2byteproj")) == lines(film())


@pytest.mark.parametrize("ranges", CUTS.values(), ids=CUTS)
@pytest.mark.parametrize("source", ["moss", "native"])
def test_a_film_cut_after_they_were_hidden(tmp_path, source, ranges):
    old = cut(hide(film(source), "SHY", "PASSER"), ranges)
    opened = reopened(old, tmp_path / "old.2byteproj")
    assert lines(opened) == lines(cut(film(source), ranges))
    assert NOTED not in opened.studio_state
    again = reopened(opened, tmp_path / "new.2byteproj")
    assert lines(again) == lines(opened) and again.studio_state == opened.studio_state


def test_several_cuts_one_after_the_other(tmp_path):
    old, plain = hide(film(), "SHY", "PASSER"), film()
    for project in (old, plain):
        for ranges in ([(24_100, 26_900)], [(0, 1500)], [(9000, 10_600), (12_000, 13_000)]):
            cut(project, ranges)
    assert lines(reopened(old, tmp_path / "old.2byteproj")) == lines(plain)


def test_the_user_can_go_on_cutting_afterwards(tmp_path):
    old = reopened(cut(hide(film(), "SHY"), [(500, 2500)]), tmp_path / "old.2byteproj")
    assert lines(cut(old, [(6000, 7000)])) == lines(cut(cut(film(), [(500, 2500)]), [(6000, 7000)]))


def test_recognized_on_a_film_that_was_already_cut(tmp_path):
    """先剪好再辨識：那時記下的時間已經是剪後的，不能再搬一次；之後又剪的才要跟著搬。"""
    for later in ([], [(500, 2500)]):
        old, plain = film(), film()
        for project in (old, plain):
            cues, project.cues = project.cues, []
            cut(project, [(0, 4000)])
            project.cues = [cue for cue in cues if cue.end_ms <= 26_000]
            project.render_settings.pop("_cue_domain", None)
            from twobyteasr.timeline.studio_edit_sequence import sequence_of
            project.generation_metadata["timeline_recognition"] = {"sequence": sequence_of(project).to_dict()}
            project.studio_state.pop("caption_timeline", None)
        hide(old, "SHY", "PASSER")
        for project in (old, plain):
            project.render_settings["_cue_domain"] = "timeline"
            if later:
                cut(project, later)
        assert lines(reopened(old, tmp_path / "old.2byteproj")) == lines(plain)


def test_hidden_on_a_film_that_was_already_cut_stays_where_it_was(tmp_path):
    """剪過之後才藏起來：記下的就是剪後的時間，不動。"""
    old = hide(cut(film(), [(500, 2500)]), "SHY")
    assert lines(reopened(old, tmp_path / "old.2byteproj")) == lines(cut(film(), [(500, 2500)]))


def test_pieces_in_another_order_leave_the_saved_times_alone(tmp_path):
    """片段順序調換過，或中間留了空隙：畫面和字幕不是一起走的，照存下來的時間放回去，不猜。"""
    old = cut(hide(film(), "SHY"), [(6000, 9000)])
    first, second = old.video_tracks[0].clips
    first.timeline_in_ms, first.timeline_out_ms = 21_000, 27_000
    second.timeline_in_ms, second.timeline_out_ms = 0, 21_000
    old.video_tracks[0].clips = [second, first]
    old.edit_sequence = {}
    vars(old).pop("_edit_sequence_runtime", None)
    opened = reopened(old, tmp_path / "old.2byteproj")
    assert [(cue.start_ms, cue.end_ms) for cue in opened.cues if cue.speaker_id == "SHY"] == [(3000, 5000), (15_000, 17_000)]


def test_someone_the_user_hid_stays_hidden(tmp_path):
    old = film("native")
    old = apply_candidate_role(old, old.generation_metadata["speaker_recovery"], "PASSER", "ignore")
    saved = copy.deepcopy(old.generation_metadata["speaker_recovery"]["cue_cache"]["PASSER"])
    hide(old, "SHY")
    recovery = old.generation_metadata["speaker_recovery"]
    recovery["cue_cache"]["PASSER"], recovery["role_decisions"]["PASSER"] = saved, "manual"
    opened = reopened(cut(old, [(500, 2500)]), tmp_path / "old.2byteproj")
    assert lines(opened) == [row for row in lines(cut(film(), [(500, 2500)])) if row[3] != "PASSER"]
    assert opened.generation_metadata["speaker_recovery"]["cue_cache"]["PASSER"] == saved and NOTED not in opened.studio_state
