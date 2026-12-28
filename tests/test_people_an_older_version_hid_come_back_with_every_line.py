"""舊版會自動藏起話少的人。用現在的版本打開舊工程，他們的字幕要全部回來；使用者自己藏的不動。
另外：確認全片只有一人時，已經刪掉的樣式、先前忽略過的人、做不成的情況，都不能弄丟東西。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.low_share_speakers import apply_low_share_policy
from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, load_project, save_project
from twobyteasr.recognition.speaker_recovery import apply_candidate_role, candidate_snapshot
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

APP = QApplication.instance() or QApplication([])
TALK = ["HOST", "SHY", "HOST", "PASSER", "HOST", "SHY", "HOST", "GUEST", "HOST", "PASSER"]


def film():
    """三十秒的錄影：主播、來賓，以及話很少的兩個人。每人的名稱、顏色都不同。"""
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who) for rank, who in enumerate(TALK)]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=30_000), cues=cues, speakers=[
        StudioSpeaker("HOST", "主播", color="#AA3344"), StudioSpeaker("SHY", "小声的人", color="#33AAFF"),
        StudioSpeaker("PASSER", "路人", color="#FFAA33"), StudioSpeaker("GUEST", "来宾", color="#66CC66")])
    project.generation_metadata["speaker_recovery"] = candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in cues], source="filetrans")
    project.validate()
    return project


def hidden_by_the_old_version(*labels, by_hand=()):
    """舊版第一次打開時做的事：把話少的人藏起來，並記下是系統藏的。"""
    project = film()
    for label, source in [(label, "low_share") for label in labels] + [(label, "manual") for label in by_hand]:
        project = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], label, "ignore", decision_source=source)
    project.generation_metadata.setdefault("speaker_organization", {})["low_share_policy"] = {
        "version": "low-share-speakers-v1", "ignored": {label: {"cues": 2} for label in labels}}
    return project


def lines(project):
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in project.cues]


def shown(project):
    """匯出字幕檔裡的每一句。"""
    return sorted(line.split(":", 1)[1].split(",", 9)[1:3] + [line.rsplit(",", 1)[1]]
                  for line in compile_ass(project).splitlines() if line.startswith("Dialogue:"))


@pytest.mark.parametrize("labels", [("SHY",), ("SHY", "PASSER"), ("PASSER", "SHY", "GUEST")])
def test_everyone_the_old_version_hid_is_back_when_the_film_is_opened(tmp_path, labels):
    old = hidden_by_the_old_version(*labels)
    assert len(old.cues) < len(TALK)
    opened = load_project(save_project(old, tmp_path / "old.2byteproj"))
    assert lines(opened) == lines(film()) and shown(opened) == shown(film())
    people = {speaker.id: (speaker.name, speaker.color, speaker.hidden) for speaker in opened.speakers}
    assert people == {speaker.id: (speaker.name, speaker.color, False) for speaker in film().speakers}
    again = load_project(save_project(opened, tmp_path / "new.2byteproj"))                    # 再開一次不會多出或少掉
    assert lines(again) == lines(film()) and again.studio_state == opened.studio_state


def test_people_who_come_back_follow_the_next_cut(tmp_path):
    """回來的字幕要和一般字幕一樣，跟著之後的剪輯移動。"""
    opened = load_project(save_project(hidden_by_the_old_version("SHY", "PASSER"), tmp_path / "old.2byteproj"))
    plain = load_project(save_project(film(), tmp_path / "plain.2byteproj"))
    for project in (opened, plain):
        command = ripple_ranges_command(project, [(6000, 9000)])                               # 剪掉主播的第三句
        command.redo()
    assert [row[1:] for row in lines(opened)] == [row[1:] for row in lines(plain)]
    assert [start for _key, start, *_ in lines(opened)] == [0, 3000, *range(6000, 27_000, 3000)]


def test_someone_the_user_hid_stays_hidden(tmp_path):
    old = hidden_by_the_old_version("SHY", by_hand=["PASSER"])
    old.generation_metadata["speaker_organization"]["low_share_policy"]["ignored"]["PASSER"] = {"cues": 2}   # 系統藏過，使用者之後又自己藏
    opened = load_project(save_project(old, tmp_path / "old.2byteproj"))
    assert [cue.id for cue in opened.cues] == [f"c{rank}" for rank, who in enumerate(TALK) if who != "PASSER"]
    assert opened.generation_metadata["speaker_recovery"]["roles"]["PASSER"] == "ignore"


def test_someone_whose_lines_are_gone_does_not_return_as_an_empty_track(tmp_path):
    """使用者已經把那個人的字幕刪光：不要憑空多出一條空的字幕軌，也不要用原始辨識結果補字幕。"""
    old = hidden_by_the_old_version("SHY", "PASSER")
    old.generation_metadata["speaker_recovery"]["cue_cache"]["PASSER"] = []
    opened = load_project(save_project(old, tmp_path / "old.2byteproj"))
    assert [cue.id for cue in opened.cues] == [f"c{rank}" for rank, who in enumerate(TALK) if who != "PASSER"]
    assert "PASSER" not in {speaker.id for speaker in opened.speakers}


@pytest.mark.parametrize("harm", [
    lambda data: data.update(speaker_organization=["?"]), lambda data: data.update(speaker_organization=None),
    lambda data: data["speaker_organization"].update(low_share_policy=5), lambda data: data["speaker_organization"].update(low_share_policy=None),
    lambda data: data["speaker_organization"]["low_share_policy"].update(ignored=["SHY"]), lambda data: data.pop("speaker_recovery"),
], ids=["list", "nothing", "number", "no-policy", "list-of-people", "no-record"])
def test_a_damaged_note_about_hidden_people_never_keeps_a_film_closed(tmp_path, harm):
    old = hidden_by_the_old_version("SHY")
    harm(old.generation_metadata)
    opened = load_project(save_project(old, tmp_path / "old.2byteproj"))
    assert lines(opened) == lines(old)


def test_looking_at_who_speaks_little_changes_nothing():
    """現在的版本只記錄誰話少，不動任何字幕；看一眼也不能改到開著的工程。"""
    project = film()
    before = copy.deepcopy(({**project.to_dict(), "updated_at": None}, project.studio_state, project.generation_metadata))
    noted = apply_low_share_policy(project)
    assert ({**project.to_dict(), "updated_at": None}, project.studio_state, project.generation_metadata) == before
    assert lines(noted) == lines(project) and shown(noted) == shown(project)


# ---- 確認全片只有一人 ----

def looks(project):
    """每一句實際用的字體、大小、顏色。"""
    text = compile_ass(project).splitlines()
    styles = dict(line.split(":", 1)[1].strip().split(",", 1) for line in text if line.startswith("Style:"))
    return [(row[1], styles[row[3]]) for row in sorted(line.split(":", 1)[1].split(",", 9) for line in text if line.startswith("Dialogue:"))]


@pytest.mark.parametrize("style, base", [("gone", "red"), ("red", "gone"), ("gone", "gone")])
@pytest.mark.parametrize("own", ["blue", "gone"])
def test_a_line_whose_style_was_deleted_looks_the_same_under_one_name(style, base, own):
    project = film()
    project.styles = [SubtitleStyle("default", "默认"), SubtitleStyle("red", "红", primary_color="#FF0000"), SubtitleStyle("blue", "蓝", font_size=70)]
    for speaker in project.speakers:
        speaker.style_id = own if speaker.id != "HOST" else "default"
    for cue in project.cues:
        cue.style_id, cue.base_preset_id = style, base
    before = looks(project)
    command = confirm_single_speaker_command(project)
    command.redo()
    assert not command.error and {cue.speaker_id for cue in project.cues} == {"HOST"}
    assert looks(project) == before


@pytest.mark.parametrize("earlier", [None, "ignore", "merge:HOST"])
def test_someone_split_off_again_has_their_own_name_and_colour(tmp_path, earlier):
    """包括確認之前就已經忽略、或已經併入主播的人。"""
    project = film()
    if earlier:
        project = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], "PASSER", earlier)
    confirm_single_speaker_command(project).redo()
    project = load_project(save_project(project, tmp_path / "one.2byteproj"))
    for who in ("SHY", "PASSER", "GUEST"):
        project = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], who, "unconfirmed")
    assert {speaker.id: (speaker.name, speaker.color) for speaker in project.speakers} == {
        speaker.id: (speaker.name, speaker.color) for speaker in film().speakers}


def test_someone_ignored_before_stays_ignored_and_can_still_come_back():
    """使用者忽略的人不算在「只有一人」裡：確認之後仍是忽略，之後還是能把他的字幕找回來。"""
    project = film()
    project = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], "PASSER", "ignore")
    before = copy.deepcopy((lines(project), project.generation_metadata, project.studio_state))
    command = confirm_single_speaker_command(project)
    command.redo()
    assert not command.error
    roles = project.generation_metadata["speaker_recovery"]["roles"]
    assert roles == {"HOST": "main", "SHY": "merge:HOST", "PASSER": "ignore", "GUEST": "merge:HOST"}
    back = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], "PASSER", "unconfirmed")
    assert lines(back) == [(*row[:4], "PASSER" if row[4] == "PASSER" else "HOST") for row in lines(film())]
    command.undo()
    assert (lines(project), project.generation_metadata, project.studio_state) == before
    back = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], "PASSER", "unconfirmed")
    assert lines(back) == lines(film())


def test_what_cannot_be_done_leaves_everything_and_says_so():
    """復原時有一句字幕已經不在工程裡：整個動作要取消，不能停在一半，畫面要重畫；字幕回來之後，再復原一次就成功。"""
    drawn = []
    project = film()
    command = confirm_single_speaker_command(project, changed=lambda: drawn.append(1))
    command.redo()
    lost = project.cues.pop(0)
    before = copy.deepcopy((lines(project), [speaker.id for speaker in project.speakers], project.generation_metadata, project.studio_state))
    drawn.clear()
    command.undo()
    assert command.error
    assert (lines(project), [speaker.id for speaker in project.speakers], project.generation_metadata, project.studio_state) == before
    assert drawn
    project.cues.insert(0, lost)
    command.undo()
    assert not command.error and lines(project) == lines(film())


def test_a_film_without_people_is_refused_with_a_reason():
    project = film()
    project.speakers = []
    with pytest.raises(ValueError, match="没有说话人"):
        confirm_single_speaker_command(project)
