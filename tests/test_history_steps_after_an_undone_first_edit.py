"""第一次用到某個功能、復原，再走別條路：歷史裡的每一步仍然都跳得到，內容和當時一模一樣。

復原第一次的動作後，工程裡常留下「空的清單」「空的譯文」這類痕跡，說的和「沒有」一樣，不能當成有人在歷史之外改過。
校對採用的文字、換了先後的片段，也要記得和實際內容相同，否則那一步回不去。短工程和 64 句以上的長工程各走一次。
"""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.edit_journal_replay import replay, unchanged
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand, set_manual_translation
from twobyteasr.studio.subtitle_text_targets import entry_lookup
from twobyteasr.studio.text_edit_submission import submit_text_changes
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.studio_caption_timeline import SetCaptionRippleCommand
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import detach_clip_audio
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, move_selection_command

LONG = 3_600_000
SIZES = pytest.mark.parametrize("captions", [6, 80], ids=["short", "long"])


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


class Desk:
    """A saved project, opened, with the undo stack of the real page."""

    def __init__(self, folder, captions):
        asset = sp.MediaAsset("film", "/lab/film.mp4", duration_ms=LONG, video_metadata={"width": 100, "height": 100},
                              audio_metadata={"has_audio": True, "streams": [{"index": 0, "codec_type": "audio"}]})
        project = sp.SubtitleProject(media=sp.StudioMedia("/lab/film.mp4", duration_ms=LONG), media_pool=[asset],
                                     render_settings={"_cue_domain": "timeline"})
        project.video_tracks = [sp.VideoTrack("V1", "V1", [
            sp.VideoClip(f"v{n}", "film", at, at + 3000, at, at + 3000) for n, at in enumerate((0, 4000, 8000))])]
        project.cues = [sp.StudioCue(f"c{n}", n * 2000, n * 2000 + 1500, f"第{n}句原文", speaker_id="s") for n in range(captions)]
        project.speakers = [sp.StudioSpeaker("s", "甲")]
        project.validate()
        self.path = sp.save_project(project, folder / "work.2byteproj")
        self.open()

    def open(self):
        self.project = sp.load_project(self.path)
        bind_studio_reader(self.project)
        self.page, self.stack = workspace(self.project)
        self.page.undo_stack = self.stack
        self.page._changed = lambda *_args, **_kwargs: None
        self.page.session = SimpleNamespace(project=self.project, undo_stack=self.stack)

    def reopen(self):
        sp.save_project_revision(capture_manual_save(self.page, self.project, 0), self.path)
        self.open()

    @property
    def head(self):
        return head(self.project)

    def content(self):
        return bare(content(self.project))

    def adopt(self, key, text):
        """What the proofreading window does with a confirmed correction."""
        seen = entry_lookup(self.project, cue_ids={key}, mode="original")
        target, = seen
        result = submit_text_changes(self.page, {target: text}, seen, label="校對", review_receipt={"source": "user_confirmed"})
        assert result.changed and not result.error

    def translated(self, key, text):
        """A translation arrives from the service."""
        source, original = st.translation_source(self.project), read_cue_by_id(self.project, key).text
        result = st.TranslationResult(
            source.target_at_start, "lab", "lab", project_instance=source.project_instance, project_id=source.project_id,
            content_revisions=dict(source.content_revisions), revisions=dict(source.revisions), baseline_records=dict(source.records),
            target_at_start=source.target_at_start, requested=(key,), sources={key: original})
        result.translations[key] = st.TranslatedItem(key, text, original, st.source_sha(original), "")
        before, after = st.apply_translation_result(self.project, result, commit=False)
        self.stack.push(ApplyTranslationSnapshotCommand(self.project, before, after, [key], label="AI 翻譯"))


def bare(value):
    """空的清單、空的對照表、空的文字，和沒寫一樣；第一次看到的譯文上下文由開檔補上，不是編輯。"""
    if isinstance(value, dict):
        rows = {key: bare(part) for key, part in value.items()}
        if rows.get("source_context_basis") == st.OBSERVED_CONTEXT or not rows.get("source_context_identity"):
            for key in ("source_context_identity", "source_context_cues", "source_context_basis"):
                rows.pop(key, None)
        return {key: part for key, part in rows.items() if part not in ("", [], {}, None)}
    return [bare(part) for part in value] if isinstance(value, list) else value


def switch(desk):
    desk.stack.push(SetCaptionRippleCommand(desk.project, "s", False))


def swap(desk):
    """The first clip goes behind the others: another order in the list."""
    desk.stack.push(move_selection_command(desk.project, ClipSelection({"v0"}), 20_000))


def loose_sound(desk):
    """Released sound gets a new name, and with it another place among sounds that start together."""
    desk.stack.push(media_graph_command(desk.project, "分離聲音", lambda working: detach_clip_audio(working, "V1", "v1")))


def divided(desk):
    row = read_cue_by_id(desk.project, "c1")
    desk.stack.push(commands.split_cue_command(desk.project, "c1", row.start_ms + 700, row.text[:3], row.text[3:]))


FIRSTS = {
    "correction": lambda desk: desk.adopt("c0", "校對過的一句"),
    "switch": switch,
    "clip order": swap,
    "sound released": loose_sound,
    "typed translation": lambda desk: set_manual_translation(desk.page, "c2", "手打的譯文"),
    "translation": lambda desk: desk.translated("c2", "送回來的譯文"),
    "text": lambda desk: desk.stack.push(commands.SetCueFieldsCommand(desk.project, "c0", {"text": "打過的一句"}, "字幕")),
    "time": lambda desk: desk.stack.push(commands.SetCueFieldsCommand(desk.project, "c0", {"start_ms": 200, "end_ms": 1700}, "時間")),
    "split": divided,
}


def walk(desk, seen):
    """From every step to every other, and back with undo."""
    for source in list(seen):
        for target in list(seen):
            if desk.head != source:
                assert desk.stack.checkout(source)
            assert desk.content() == seen[source]
            if target == source:
                continue
            assert desk.stack.checkout(target), (source, target)
            assert desk.content() == seen[target]
            desk.stack.undo()
            assert desk.head == source and desk.content() == seen[source]


@SIZES
@pytest.mark.parametrize("first", FIRSTS)
def test_the_first_time_undone_and_done_again_on_another_branch(tmp_path, captions, first):
    desk = Desk(tmp_path, captions)
    seen = {desk.head: desk.content()}
    for _ in range(2):
        FIRSTS[first](desk)
        assert desk.head not in seen, "這個動作要是歷史裡的一步"
        seen[desk.head] = desk.content()
        desk.stack.undo()
    assert len(seen) == 3
    walk(desk, seen)
    desk.reopen()
    walk(desk, seen)


@SIZES
def test_all_of_them_on_branches_of_one_project(tmp_path, captions):
    desk = Desk(tmp_path, captions)
    root = desk.head
    seen = {root: desk.content()}
    names = list(FIRSTS)
    for shift in range(3):
        for name in names[shift::3]:
            FIRSTS[name](desk)
            seen[desk.head] = desk.content()
        assert desk.stack.checkout(root) and desk.content() == seen[root]
    assert len(seen) == 1 + len(names)
    walk(desk, seen)
    desk.reopen()
    for target in list(seen) + [root]:
        if desk.head != target:
            assert desk.stack.checkout(target)
        assert desk.content() == seen[target]


@SIZES
def test_a_translation_of_a_copied_half_without_one(tmp_path, captions):
    """The copied right half holds an empty translation; undoing a typed one leaves none at all."""
    desk = Desk(tmp_path, captions)
    set_manual_translation(desk.page, "c1", "first")          # 一個字，拆開後只歸左半
    divided(desk)
    halves = {cue for cue in ids(desk) if cue.startswith("c1") or "part" in cue}
    before = ids(desk)
    desk.stack.push(copy_selection_command(desk.project, ClipSelection(cue_ids=halves), 900_000))
    copied = [key for key in ids(desk) if key not in before]
    texts = content(desk.project)["generation_metadata"]["translations"]
    without = next(key for key in copied if not texts.get(key))
    seen = {desk.head: desk.content()}
    set_manual_translation(desk.page, without, "後半句的譯文")
    seen[desk.head] = desk.content()
    desk.stack.undo()
    desk.stack.undo()
    seen[desk.head] = desk.content()
    walk(desk, seen)


def ids(desk):
    return [cue["id"] for cue in content(desk.project)["cues"]]


@pytest.mark.parametrize("path, held, recorded", [
    (["studio_state", "caption_ripple_disabled_speakers"], ["s"], []),
    (["studio_state", "subtitle_track_visibility"], {"s": False}, {}),
    (["audio_tracks", 0, "stream_ordinal"], 1, -1),
    (["generation_metadata", "translations", "c0"], "別的譯文", ""),
    (["speakers", 0, "name_bold"], True, False),
])
def test_what_somebody_did_outside_the_history_is_still_not_overwritten(path, held, recorded):
    """只有「空的」和「沒有」算一樣；真的有內容就照舊擋下。"""
    assert not unchanged(path, held, recorded) and not unchanged(path, recorded, held)
    data = held
    for part in reversed(path):
        data = [data] if isinstance(part, int) else {part: data}
    for old in ([], [recorded]):
        with pytest.raises(ValueError):
            replay(data, [path, old, ["新的值"]], False)
    for part in path:
        data = data[part]
    assert data == held


def test_a_switch_that_hides_a_track_is_not_the_same_as_none():
    """「看得到」是預設，寫著「看不到」就是有人關掉了。"""
    path = ["studio_state", "subtitle_track_visibility"]
    assert not unchanged(path, {"s": False}, {}) and unchanged(path, {}, {})
