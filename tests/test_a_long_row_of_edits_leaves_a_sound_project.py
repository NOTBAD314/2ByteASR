"""連著做十幾步剪輯、改字、換說話人：每一步之後工程都要存得了、匯得出，一路復原回到原點，再一路重做回到最後。"""
import copy
import json
import random
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_making_the_cut_again_brings_the_right_lines import recording
from tests.test_six_usage_fixes import _words
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.speaker_organization import organization_command, speaker_edit_command
from twobyteasr.projects.studio_project import (
    ProjectValidationError, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand
from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand, WritePunctuationCommand, permanent_changes
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, lane_gap, playhead_edit_command
from twobyteasr.timeline.studio_commands import (
    AssignSpeakerCommand, BatchReplaceTextCommand, EditCueIntervalsCommand, SetCueFieldsCommand, SetSpeakerCommand, SetSpeakersVisibilityCommand,
    delete_cues_command, merge_cues_command, split_cue_command,
)
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, expand_linked_selection, move_selection_command
from twobyteasr.timeline.studio_track_delete import AddSubtitleTrackCommand, DeleteSubtitleTracksCommand
from twobyteasr.timeline.timeline_cue_gesture import CueInterval

APP = QApplication.instance() or QApplication([])
SAID = "今天我们来玩一个新的游戏大家觉得怎么样呢这里有很多东西可以看看吧"


def film(rng):
    """一分鐘的錄影，三個人說話，每個字都有量過的時間。"""
    cues, clock = [], 1000
    while clock < 56_000:
        size = rng.randrange(2, 9)
        text = "".join(rng.choice(SAID) for _ in range(size))
        cues.append(StudioCue(f"q{len(cues)}", clock, clock + size * 250, text, rng.choice(["A", "B", "C"]), original_text=text))
        clock += size * 250 + rng.choice([0, 100, 400, 2000, 6000])
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=60_000), cues=cues,
                              speakers=[StudioSpeaker("A", "甲"), StudioSpeaker("B", "乙"), StudioSpeaker("C", "丙")])
    project.validate()
    project.render_settings["_cue_domain"] = "timeline"
    project.generation_metadata["language"] = {"code": "zh"}
    project.studio_state[KEY] = {"version": 1, "instances": {
        cue.id: dict(text=cue.text, words=_words(cue.text, cue.start_ms, 250), word_alignment="exact_token_text") for cue in cues}}
    project.asr_evidence = {"e": dict(text="".join(cue.text for cue in cues), start_ms=0, end_ms=60_000)}
    assert all(cue_words(project, cue)[1] == "exact_token_text" for cue in cues)
    sequence = sequence_of(project)
    sequence.video_track_locked = False
    for track in project.video_tracks:
        track.locked = False
    store_sequence(project, sequence)
    return project


class Hand:
    """像使用者一樣隨手選一步來做；選到做不了的（例如沒有空隙可刪）就換一步。"""

    def __init__(self, project, rng):
        self.project, self.rng, self.copied = project, rng, None

    def step(self):
        names = [name for name in dir(self) if name.startswith("do_")]
        while True:
            name = self.rng.choice(names)
            try:
                command = getattr(self, name)()
            except (ValueError, KeyError, IndexError):
                continue
            if command is not None:
                return name[3:], command

    @property
    def cue(self):
        return self.rng.choice(self.project.cues)

    def some(self, most):
        return self.rng.sample([cue.id for cue in self.project.cues], min(len(self.project.cues), self.rng.randrange(1, most + 1)))

    def someone(self):
        return self.rng.choice(self.project.speakers).id

    def moment(self):
        return self.rng.randrange(max(segment.timeline_out_ms for segment in sequence_of(self.project).segments))

    @property
    def track(self):
        return self.project.video_tracks[0]

    # 字幕
    def do_split(self):
        cue = self.cue
        at = self.rng.randrange(1, len(cue.text))
        return split_cue_command(self.project, cue.id, self.rng.randrange(cue.start_ms + 1, cue.end_ms), cue.text[:at], cue.text[at:])

    def do_merge(self):
        first = self.rng.randrange(len(self.project.cues) - 1)
        return merge_cues_command(self.project, [cue.id for cue in self.project.cues[first:first + 2]])

    def do_type(self):
        cue = self.cue
        return SetCueFieldsCommand(self.project, cue.id, {"text": cue.text + self.rng.choice(["啊", "，好"])}, "改字")

    def do_replace(self):
        old, new = self.rng.sample(sorted(set(SAID)), 2)
        return BatchReplaceTextCommand(self.project, {cue.id: cue.text.replace(old, new) for cue in self.project.cues if old in cue.text}, needle=old)

    def do_time(self):
        cue = self.cue
        return EditCueIntervalsCommand(self.project, {cue.id: CueInterval(max(0, cue.start_ms + self.rng.randrange(-300, 300)),
                                                                         cue.end_ms + self.rng.randrange(-100, 500), cue.speaker_id)})

    def do_delete(self):
        return delete_cues_command(self.project, self.some(2))

    def do_paste(self):
        if self.copied is None:
            self.copied = capture_captions(self.project, self.some(2))
            return None
        return PasteCaptionsCommand(self.project, self.copied, self.rng.randrange(60_000))

    def do_script(self):
        return ConvertChineseScriptCommand(self.project, self.rng.choice(["zh-Hans", "zh-Hant"]))

    def do_marks(self):
        if self.rng.random() < 0.5:
            return SetPunctuationStyleCommand(self.project, self.rng.choice(["remove", "keep", "add"]))
        changes = permanent_changes(self.project, "remove")
        return WritePunctuationCommand(self.project, changes) if changes else None

    # 說話人
    def do_assign(self):
        return AssignSpeakerCommand(self.project, self.some(3), self.someone())

    def do_one_person(self):
        first, second = self.rng.sample([speaker.id for speaker in self.project.speakers], 2)
        return speaker_edit_command(self.project, {first}, target=second)

    def do_organize(self):
        return organization_command(self.project, {self.someone()}, self.rng.choice(["background", "restore", "main", "single", "identity_delete"]))

    def do_drop_track(self):
        return DeleteSubtitleTracksCommand(self.project, [self.someone()]) if len(self.project.speakers) > 1 else None

    def do_hide(self):
        return SetSpeakersVisibilityCommand(self.project, {self.someone()})

    # 畫面
    def do_generate(self):
        picks, clock = [], self.rng.randrange(20_000)
        for number in range(self.rng.randrange(1, 4)):
            end = min(60_000, clock + self.rng.randrange(2000, 15_000))
            if end - clock > 500:
                picks.append(pick(f"h{number}", clock, end))
            clock = end + self.rng.randrange(9000)
        return generate_edit_command(self.project, picks)

    def do_whole_film(self):
        held = (self.project.studio_state.get(STASH_KEY) or {}).get("entries", ())
        if {entry["cue"]["speaker_id"] for entry in held} - {speaker.id for speaker in self.project.speakers}:
            return None                       # 已知缺陷，在這個檔案後面另有測試
        return restore_full_sequence_command(self.project)

    def do_ripple(self):
        return playhead_edit_command(self.project, self.rng.choice(["ripple_start", "ripple_end"]), self.moment())

    def do_razor(self):
        at = self.moment()
        clip = next(clip for clip in [*self.track.clips, None] if clip is None or clip.timeline_in_ms < at < clip.timeline_out_ms)
        return clip and clip_edit_command(self.project, self.track.id, "split", clip_id=clip.id, time_ms=at)

    def do_close_gap(self):
        gap = lane_gap(self.project, self.track.id, self.moment())
        return gap and clip_edit_command(self.project, self.track.id, "gap", start=gap[0], end=gap[1])

    def picked(self):
        return expand_linked_selection(self.project, ClipSelection(video_ids={self.rng.choice(self.track.clips).id}, cue_ids=set(self.some(3))))

    def do_move_picked(self):
        return move_selection_command(self.project, self.picked(), self.rng.choice([-3000, -500, 40, 700, 9000]))

    def do_delete_picked(self):
        return delete_selection_command(self.project, self.picked()) if len(self.track.clips) > 1 else None


BOOKKEEPING = {"updated_at", "appearance_generation", "display_interval", "word_base_alignment", "word_base_interval", "word_base_words",
               "speaker_names", "duration_ms"}       # 計數與快取；素材長度另有已知缺陷與測試


def written(project):
    """工程裡使用者在意的全部內容；沒有的欄位和空的欄位一樣，字詞時鐘沒寫就是沒有偏移。"""
    def plain(value):
        if isinstance(value, dict):
            kept = {key: plain(item) for key, item in value.items()
                    if key not in BOOKKEEPING and (key, item) != ("word_clock_offset_ms", 0)}
            return {key: item for key, item in kept.items() if item not in ({}, [], None)}
        return [plain(item) for item in value] if isinstance(value, list) else value
    return plain(json.loads(json.dumps(project.to_dict())))


def sound(project):
    copy.deepcopy(project).validate()
    assert {cue.speaker_id for cue in project.cues} <= {speaker.id for speaker in project.speakers}
    for cue in project.cues:
        words, how = cue_words(project, cue)
        if how == "exact_token_text":
            assert "".join(word.text for word in words) == "".join(char for char in cue.text if char.isalnum())
            assert [word.start_ms for word in words] == sorted(word.start_ms for word in words)
    assert written(SubtitleProject.from_dict(json.loads(json.dumps(project.to_dict())))) == written(project)


def exported(project, folder):
    export_subtitle_artifacts(project, folder, "out", SubtitleExportOptions(frozenset({"srt"})))
    return next(folder.glob("*.srt")).read_text("utf-8-sig")


@pytest.mark.parametrize("seed", range(16))
def test_every_step_is_sound_and_can_be_taken_back(tmp_path, seed):
    rng = random.Random(seed)
    project, stack = film(rng), QUndoStack()
    hand, states = Hand(project, rng), [written(project)]
    while stack.count() < 14 and len(project.cues) > 2:
        before = stack.count()
        _name, command = hand.step()
        stack.push(command)
        sound(project)
        if stack.count() > before:
            states.append(written(project))
        else:
            states[-1] = written(project)     # 連著改同一句會併成一步
    shown = {speaker.id for speaker in project.speakers if not speaker.hidden}
    if any(cue.speaker_id in shown for cue in project.cues):
        assert exported(project, tmp_path).count(" --> ") > 0
    for wanted in reversed(states[:-1]):
        stack.undo()
        assert not differences(written(project), wanted)
    for wanted in states[1:]:
        stack.redo()
        assert not differences(written(project), wanted)


# ---------------------------------------------------------------- 找到的產品缺陷

defect = lambda reason, *errors: pytest.mark.xfail(strict=True, raises=errors or AssertionError, reason="已知缺陷：" + reason)


def page_of(project):
    """新增字幕軌只需要頁面上的這幾樣東西。"""
    nothing = lambda *_a, **_k: None
    timeline = SimpleNamespace(selected_track_header=None, reindex_project=nothing, setFocus=nothing, update=nothing)
    return SimpleNamespace(project=project, timeline=timeline, _populate_speakers=nothing, ensure_active_subtitle_renderer=nothing)


FIRST = {"merge two people": lambda project: speaker_edit_command(project, {"B"}, target="A"),
         "delete a caption track": lambda project: DeleteSubtitleTracksCommand(project, ["B"]),
         "organize": lambda project: organization_command(project, {"B"}, "merge", "A"),
         "hide someone": lambda project: SetSpeakersVisibilityCommand(project, {"B"}),
         "one person only": lambda project: confirm_single_speaker_command(project)}
TWICE = defect("新增的字幕軌加進了前一步共用的名單，復原兩次再重做兩次就有兩條同號的軌，之後一直存不了檔", AssertionError, ProjectValidationError)


@pytest.mark.parametrize("first", [pytest.param(name, marks=TWICE) if number < 2 else name for number, name in enumerate(FIRST)])
def test_a_new_caption_track_comes_back_only_once(tmp_path, first):
    project, stack = film(random.Random(5)), QUndoStack()
    project.media.path = ""
    stack.push(FIRST[first](project))
    before = [speaker.id for speaker in project.speakers]
    stack.push(AddSubtitleTrackCommand(page_of(project)))
    after = [speaker.id for speaker in project.speakers]
    assert after[:-1] == before
    stack.undo()
    stack.undo()
    assert [speaker.id for speaker in project.speakers] == ["A", "B", "C"]
    stack.redo()
    stack.redo()
    saved = load_project(save_project(project, tmp_path / "a.2byteproj"))
    assert [speaker.id for speaker in saved.speakers] == [speaker.id for speaker in project.speakers] == after


def with_two_people():
    """60 秒錄影三句字幕，中間那句是乙說的；剪輯只留第一句。"""
    project = recording()
    project.speakers.append(StudioSpeaker("B", "乙"))
    project.cues[1].speaker_id = "B"
    project.validate()
    return project


GONE = {"merged into another": lambda project: speaker_edit_command(project, {"B"}, target="S01"),
        "organized into another": lambda project: organization_command(project, {"B"}, "merge", "S01"),
        "only one person": lambda project: confirm_single_speaker_command(project, target_id="S01"),
        "track deleted": lambda project: DeleteSubtitleTracksCommand(project, ["B"])}


@defect("剪成精彩片段時併掉或刪掉的說話人，返回完整錄影後字幕還掛在他名下，之後匯出與改名都被拒絕", AssertionError)
@pytest.mark.parametrize("how", GONE)
def test_the_whole_film_can_be_exported_after_a_speaker_went_during_the_cut(tmp_path, how):
    project = with_two_people()
    generate_edit_command(project, [pick("h", 9000, 13_000)]).redo()
    GONE[how](project).redo()
    restore_full_sequence_command(project).redo()
    texts = [cue.text for cue in project.cues]
    assert "第一句话" in texts and "跨越剪点" in texts and (how == "track deleted" or "中间一句" in texts)
    assert {cue.speaker_id for cue in project.cues} <= {speaker.id for speaker in project.speakers}
    assert "跨越剪点" in exported(project, tmp_path)
    SetSpeakerCommand(project, "S01", {"name": "新名字"}).redo()


def test_the_whole_film_can_be_exported_when_nobody_went(tmp_path):
    project = with_two_people()
    generate_edit_command(project, [pick("h", 9000, 13_000)]).redo()
    restore_full_sequence_command(project).redo()
    assert [(cue.text, cue.speaker_id) for cue in project.cues] == [("第一句话", "S01"), ("中间一句", "B"), ("跨越剪点", "S01")]
    text = exported(project, tmp_path)
    assert all(cue.text in text for cue in project.cues)
    SetSpeakerCommand(project, "S01", {"name": "新名字"}).redo()


def translated(project):
    """每句字幕目前的譯文與狀態，照影片順序。"""
    states, shown = subtitle_translation.statuses(project), project.generation_metadata.get("translations", {})
    return [(cue.text, shown.get(cue.id), states[cue.id]) for cue in project.cues]


@pytest.mark.parametrize("back", [
    "undo", pytest.param("return to the whole film", marks=defect("生成精彩剪輯時沒選到的字幕，譯文會被刪掉；返回完整錄影只拿回原文，花錢翻好的譯文就沒了"))])
@pytest.mark.parametrize("ranges", [[(9000, 13_000)], [(9000, 13_000), (40_000, 45_000)]], ids=["one part", "two parts"])
def test_translations_are_still_there_after_a_highlight_cut(tmp_path, ranges, back):
    project = recording()
    for cue, text in zip(project.cues, ["first line", "one in between", "across the cut"]):
        subtitle_translation.set_manual(project, cue.id, text)
    before = translated(project)
    assert [row[1:] for row in before] == [("first line", "manual"), ("one in between", "manual"), ("across the cut", "manual")]
    command = generate_edit_command(project, [pick(f"h{number}", *part) for number, part in enumerate(ranges)])
    command.redo()
    assert translated(project)[0][:2] == ("第一句话", "first line")
    if back == "undo":
        command.undo()
    else:
        restore_full_sequence_command(project).redo()
    assert translated(project) == before
    project.media.path = ""
    assert translated(load_project(save_project(project, tmp_path / "a.2byteproj"))) == before


@pytest.mark.parametrize("cut", [False, pytest.param(True, marks=defect("剪成精彩片段時轉成繁體，收起來的字幕沒有跟著轉；返回完整錄影後簡繁混在一起"))])
def test_the_whole_film_is_in_one_script(cut):
    project = recording()
    if cut:
        generate_edit_command(project, [pick("h", 9000, 13_000)]).redo()
    ConvertChineseScriptCommand(project, "zh-Hant").redo()
    if cut:
        restore_full_sequence_command(project).redo()
    assert [cue.text for cue in project.cues] == ["第一句話", "中間一句", "跨越剪點"]


@pytest.mark.parametrize("between", [
    "nothing", pytest.param("split", marks=defect("併過人之後切開的字幕，按「恢復原歸屬」時後半句還留在別人名下")),
    pytest.param("corrected by hand", marks=defect("第一次整理之後手動改過的說話人，再併一次、恢復一次就被改回最早的自動結果"))])
def test_giving_captions_back_returns_each_to_its_speaker(between):
    project = film(random.Random(5))
    owner = {cue.id: cue.speaker_id for cue in project.cues}
    second = next(cue for cue in project.cues if cue.speaker_id == "B" and len(cue.text) > 3)
    if between == "corrected by hand":
        organization_command(project, {"B"}, "background").redo()
        organization_command(project, {"GAME_BACKGROUND"}, "restore").redo()
        assert {cue.id: cue.speaker_id for cue in project.cues} == owner
        AssignSpeakerCommand(project, {second.id}, "C").redo()
        owner[second.id] = "C"
        organization_command(project, {"C"}, "background").redo()
        organization_command(project, {"GAME_BACKGROUND"}, "restore").redo()
    else:
        speaker_edit_command(project, {"B"}, target="A").redo()
        if between == "split":
            split_cue_command(project, second.id, (second.start_ms + second.end_ms) // 2, second.text[:2], second.text[2:]).redo()
            half = next(cue for cue in project.cues if cue.id not in owner)
            owner[half.id] = "B"
        organization_command(project, {"A"}, "restore").redo()
    assert {cue.id: cue.speaker_id for cue in project.cues} == owner
    assert {speaker.id: speaker.name for speaker in project.speakers} == {"A": "甲", "B": "乙", "C": "丙"}
