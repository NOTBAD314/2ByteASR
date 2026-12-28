"""譯文與副本：選單、快捷鍵、草稿、重翻與貼上，都只碰指定的那一句；做不成時原樣留著並說得出原因。"""
import copy
import json
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QMimeData, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QUndoStack
from PySide6.QtWidgets import QApplication, QMenu

from tests.test_clip_menu_20261216 import MENUS, entries
from tests.test_manual_translation_track import app, page, project  # noqa: F401  (fixtures)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle
from twobyteasr.studio import studio_translation_edit as edit
from twobyteasr.studio.shortcut_registry import normalize
from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
from twobyteasr.subtitle_rules import subtitle_translation as st


@pytest.fixture(autouse=True)
def tidy(app):  # noqa: F811
    yield
    MENUS.clear()
    app.clipboard().clear()  # 離屏時留在剪貼簿的內容會讓程式結束時當掉


def translated(made):
    return dict(made.generation_metadata.get("translations") or {})


def key(which, modifiers=Qt.KeyboardModifier.NoModifier, text=""):
    return QKeyEvent(QEvent.Type.KeyPress, which, modifiers, text)


# ---- 右鍵選單 --------------------------------------------------------------------------------------------

def built(page, cue_id):  # noqa: F811
    menu = QMenu()
    edit.build_menu(page, menu, cue_id)
    MENUS.append(menu)
    return entries(menu)


def test_the_menu_of_a_translation_offers_only_what_can_be_done(page):  # noqa: F811
    st.set_manual(page.project, "after", "後面")
    QApplication.clipboard().setText("貼上的")
    page.timeline.select_translation("171")
    empty = built(page, "171")
    assert "添加译文" in empty and "编辑译文" not in empty
    assert not empty["复制译文"].isEnabled() and empty["粘贴为译文"].isEnabled()
    page.timeline.translation_selected_ids = {"171", "after"}
    both = built(page, "after")
    assert "编辑译文" in both and both["复制译文"].isEnabled(), "選到的最後一句有譯文就能複製"
    assert not both["粘贴为译文"].isEnabled(), "選了兩句時不知道貼給誰"
    page.timeline.translation_selected_ids = {"171"}
    other = QMimeData()
    other.setData("application/x-other", b"1")
    QApplication.clipboard().setMimeData(other)
    assert not built(page, "171")["粘贴为译文"].isEnabled()


def test_an_empty_place_says_why_nothing_can_be_added_there(page):  # noqa: F811
    menu = built(page, "")
    assert [(name, action.isEnabled()) for name, action in menu.items()] == [("此处没有唯一原文，译文必须关联原文", False), ("选择关联原文并添加译文…", True)]


# ---- 快捷鍵 ----------------------------------------------------------------------------------------------

def test_other_keys_and_other_layers_are_left_to_the_rest_of_the_page(page):  # noqa: F811
    st.set_manual(page.project, "171", "譯文")
    page.timeline.select_translation("171")
    assert page.timeline.active_subtitle_layer == "translation"
    assert edit.handle_key(page, key(Qt.Key.Key_M, text="m")) is False and edit.handle_sequence(page, "M") is False
    assert edit.handle_sequence(page, "Ctrl+K, Ctrl+C") is False
    page.timeline.active_subtitle_layer = "original"
    assert edit.handle_key(page, key(Qt.Key.Key_Delete)) is False and edit.handle_sequence(page, "Del") is False
    assert translated(page.project) == {"171": "譯文"}
    page.timeline.active_subtitle_layer = "translation"
    assert edit.handle_sequence(page, "Del") is True and translated(page.project) == {}


def test_copied_translations_keep_their_order_and_their_own_times(page):  # noqa: F811
    for name, text in (("before", "前"), ("171", "中"), ("after", "後")):
        st.set_manual(page.project, name, text)
    page.project.cues.reverse()
    page.timeline.translation_selected_ids = {"before", "171", "after"}
    assert edit.copy_translation(page)
    copied = json.loads(bytes(QApplication.clipboard().mimeData().data(edit.MIME)))
    assert copied["entries"] == [dict(text="前", start_ms=635000, end_ms=638000), dict(text="中", start_ms=640333, end_ms=644625), dict(text="後", start_ms=644625, end_ms=649542)]


def test_a_long_line_that_starts_first_is_copied_first(page):  # noqa: F811
    page.project.cues.append(StudioCue("long", 640000, 650000, "over it all", speaker_id="S01"))
    for name, text in (("171", "短"), ("long", "長")):
        st.set_manual(page.project, name, text)
    page.timeline.translation_selected_ids = {"171", "long"}
    assert edit.copy_translation(page) and QApplication.clipboard().text() == "長\n\n短"


@pytest.mark.parametrize("chosen", [dict(selected_gap=("V1", 0, 1000)), dict(selected_segment_ids={"seg"}), dict(selected_audio_clip_ids={"a1"})], ids=["gap", "picture", "sound"])
def test_deleting_a_gap_or_a_clip_does_not_empty_a_translation(page, chosen):  # noqa: F811
    """Shift+Delete 是波紋刪除：選著空隙、畫面或聲音時要留給剪輯，不能清掉還選著的譯文。"""
    st.set_manual(page.project, "171", "譯文")
    page.timeline.select_translation("171")
    page._shortcut_lookup = {normalize("Shift+Del"): "ripple_delete"}
    page.timeline.selected_gap, page.timeline.selected_segment_ids, page.timeline.selected_audio_clip_ids = None, set(), set()
    for name, value in chosen.items():
        setattr(page.timeline, name, value)
    assert edit.handle_key(page, key(Qt.Key.Key_Delete, Qt.KeyboardModifier.ShiftModifier)) is False
    assert translated(page.project) == {"171": "譯文"}


def test_nothing_selected_copies_and_clears_nothing(page):  # noqa: F811
    st.set_manual(page.project, "171", "譯文")
    page.timeline.translation_selected_ids = set()
    assert edit.copy_translation(page) is False and edit.clear_translation(page) is False
    assert translated(page.project) == {"171": "譯文"} and page.undo_stack.count() == 0


def test_a_failed_translation_can_be_cleared_too(page):  # noqa: F811
    """翻譯失敗的那句沒有文字，按刪除要把失敗的記號也清掉，而且可以復原。"""
    st.set_manual(page.project, "171", "舊")
    record = page.project.generation_metadata[st.RECORDS_KEY]["records"]["171"]
    record.update(text="", status="failed", error="連線中斷")
    page.project.generation_metadata["translations"] = {}
    page.timeline.select_translation("171")
    assert edit.clear_translation(page) is True and page.undo_stack.count() == 1
    assert st.records_of(page.project)["171"].get("status") != "failed"
    page.undo_stack.undo()
    assert st.records_of(page.project)["171"]["status"] == "failed"


# ---- 草稿 ------------------------------------------------------------------------------------------------

def draft(page, name="171", text=""):  # noqa: F811
    editor = TranslationTextEdit(page, page.timeline)
    editor.bind(page.project, name, text)
    return editor


def test_escape_throws_the_draft_away_for_good(page):  # noqa: F811
    editor = draft(page)
    editor.setPlainText("打到一半")
    assert editor.dirty
    editor.keyPressEvent(key(Qt.Key.Key_Escape))
    assert not editor.dirty and editor.toPlainText() == ""
    assert editor.commit() is not True and translated(page.project) == {} and page.undo_stack.count() == 0


def test_leaving_the_box_keeps_what_was_typed_even_with_unfinished_input(page, monkeypatch):  # noqa: F811
    """輸入法還在選字就點到別的地方：先把選字定下來再存，不能掉字。"""
    from PySide6.QtGui import QFocusEvent
    editor = draft(page)
    editor.setPlainText("前半")
    QApplication.sendEvent(editor, QInputMethodEvent("後", []))
    assert editor.composing

    class Method:
        def commit(self):
            done = QInputMethodEvent()
            done.setCommitString("後")
            QApplication.sendEvent(editor, done)
    monkeypatch.setattr(QApplication, "inputMethod", staticmethod(lambda: Method()))
    editor.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
    assert not editor.composing and set(translated(page.project)["171"]) == set("前半後")
    assert page.undo_stack.count() == 1


def test_going_to_another_line_finishes_the_word_being_chosen_first(page, monkeypatch):  # noqa: F811
    editor = draft(page)
    editor.setPlainText("前半")
    QApplication.sendEvent(editor, QInputMethodEvent("後", []))

    class Method:
        def commit(self):
            done = QInputMethodEvent()
            done.setCommitString("後")
            QApplication.sendEvent(editor, done)
    monkeypatch.setattr(QApplication, "inputMethod", staticmethod(lambda: Method()))
    editor.bind(page.project, "after", "")
    assert set(translated(page.project)["171"]) == set("前半後") and editor.toPlainText() == "" and editor.binding[1] == "after"


def test_an_unfinished_choice_is_not_saved_as_it_is(page, monkeypatch):  # noqa: F811
    editor = draft(page)
    editor.setPlainText("前半")
    QApplication.sendEvent(editor, QInputMethodEvent("後", []))
    monkeypatch.setattr(QApplication, "inputMethod", staticmethod(lambda: None))
    assert editor.commit() is False and translated(page.project) == {}
    assert "候选" in page.save_state.text() and editor.dirty


def test_single_letter_shortcuts_do_not_fire_while_typing(page):  # noqa: F811
    editor = draft(page)
    pressed = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Q, Qt.KeyboardModifier.NoModifier, "q")
    pressed.ignore()
    assert editor.event(pressed) is True and pressed.isAccepted()


def test_the_first_letter_already_protects_the_line_from_a_running_translation(page):  # noqa: F811
    """開始打字的那一刻，正在跑的翻譯就不能再蓋掉這一句。"""
    from tests.test_manual_translation_track import pending
    running = pending(page.project)
    editor = draft(page)
    editor.insertPlainText("我")
    before, after = st.apply_translation_result(page.project, running, commit=False)
    assert "171" in running.discarded and before == after


def test_a_draft_that_could_not_be_saved_stays_in_the_box(page):  # noqa: F811
    editor = draft(page)
    editor.setPlainText("沒存成")
    real = page.cue_controller
    page.cue_controller = SimpleNamespace(set_translation=lambda *_args, **_kwargs: False)
    assert editor.commit() is False and editor.dirty and "草稿" in page.save_state.text() and editor.toPlainText() == "沒存成"
    page.cue_controller = real
    assert editor.commit() is True and not editor.dirty and translated(page.project) == {"171": "沒存成"}


# ---- 重翻這一句 ------------------------------------------------------------------------------------------

class Answers:
    model = name = "fake"

    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def complete(self, messages, **_options):
        self.asked.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        rows = json.loads(messages[-1]["content"])
        wanted = rows.get("lines") or rows.get("items") or rows.get("cues")
        return json.dumps(dict(translations=[dict(id=row["id"], text=self.reply) for row in wanted if not row.get("context")]), ensure_ascii=False)


def test_translating_the_last_line_again_uses_the_terms_the_project_was_translated_with(page):  # noqa: F811
    from twobyteasr.studio.translation_actions import _retranslate_single_cue
    page.project.generation_metadata.update(translation_context="海島冒險", translation_glossary=[["after", "之後鎮"]])
    page.project.cues[-1].text = page.project.cues[-1].original_text = "see you after the storm"
    provider = Answers("暴風雨後见")
    _retranslate_single_cue(page, "after", provider=provider, sync=True)
    said = json.dumps(provider.asked, ensure_ascii=False)
    assert provider.asked and "海島冒險" in said and "之後鎮" in said


def test_a_translation_that_failed_changes_nothing_and_says_why(page):  # noqa: F811
    from twobyteasr.studio.translation_actions import _apply_single_retranslation
    st.set_manual(page.project, "171", "原本的")
    before = copy.deepcopy(page.project.generation_metadata)
    page.session.generation = 3
    assert _apply_single_retranslation(page, page.project, 3, "171", RuntimeError("連線中斷")) is False
    assert "連線中斷" in page.save_state.text() and page.project.generation_metadata == before and page.undo_stack.count() == 0
    page.save_state.setText("")
    assert _apply_single_retranslation(page, page.project, 2, "171", RuntimeError("連線中斷")) is False
    assert page.save_state.text() == "", "已經換了工程，舊的結果不再說話"


def test_an_unknown_or_empty_line_is_not_sent_for_translation(page):  # noqa: F811
    from twobyteasr.studio.translation_actions import _retranslate_single_cue
    provider = Answers("不該出現")
    assert _retranslate_single_cue(page, "gone", provider=provider, sync=True) is False
    page.project.cues[1].text = "  "
    assert _retranslate_single_cue(page, "171", provider=provider, sync=True) is False
    assert not provider.asked and translated(page.project) == {}


# ---- 貼上字幕 --------------------------------------------------------------------------------------------

def world(cues, styles=(), name="p"):
    made = SubtitleProject(StudioMedia("", duration_ms=60_000), speakers=[StudioSpeaker("S1"), StudioSpeaker("S2")], cues=list(cues))
    made.styles.extend(styles)
    made.project_id = name
    made.validate()
    return made


def pasted(source, ids, target, at):
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
    known, stack = {cue.id for cue in target.cues}, QUndoStack()
    before = copy.deepcopy((target.cues, target.styles, target.speakers))
    stack.push(PasteCaptionsCommand(target, capture_captions(source, ids), at))
    rows = [cue for cue in target.cues if cue.id not in known]
    order = [(cue.start_ms, cue.end_ms) for cue in target.cues]
    assert order == sorted(order), "貼進去之後整份仍依時間排"
    return rows, stack, before


def test_pasted_lines_land_between_the_ones_already_there():
    made = world([StudioCue("a", 0, 900, "一", "S1"), StudioCue("b", 1000, 1900, "二", "S1"), StudioCue("c", 4500, 5000, "三", "S1"), StudioCue("d", 9000, 9900, "四", "S2")])
    rows, stack, before = pasted(made, ["d", "a", "b"], made, 4000)
    assert [(cue.text, cue.start_ms) for cue in rows] == [("一", 4000), ("二", 5000), ("四", 13000)]
    assert [cue.text for cue in made.cues] == ["一", "二", "一", "三", "二", "四", "四"]
    stack.undo()
    assert (made.cues, made.styles, made.speakers) == before


def test_a_pasted_line_brings_its_own_look_when_the_other_project_has_a_different_one():
    look = SubtitleStyle("big", "大字", font_size=90)
    source = world([StudioCue("a", 0, 900, "一", "S1", style_id="big", base_preset_id="big"), StudioCue("b", 1000, 1900, "二", "S1", style_id="big", base_preset_id="big")], [look])
    same, other = world([StudioCue("x", 0, 900, "原", "S1")], [copy.deepcopy(look)], "q"), world([StudioCue("x", 0, 900, "原", "S1")], [SubtitleStyle("big", "大字", font_size=20)], "r")
    rows, _stack, _before = pasted(source, ["a", "b"], same, 5000)
    assert {cue.style_id for cue in rows} == {"big"} and [style.font_size for style in same.styles if style.id == "big"] == [90]
    rows, stack, before = pasted(source, ["a", "b"], other, 5000)
    used = {cue.style_id for cue in rows} | {cue.base_preset_id for cue in rows}
    assert len(used) == 1 and used != {"big"}
    assert {style.id: style.font_size for style in other.styles if style.id in used | {"big"}} == {"big": 20, used.pop(): 90}
    stack.undo()
    assert (other.cues, other.styles, other.speakers) == before


def test_the_look_a_line_goes_back_to_is_brought_along_too():
    """字幕另外記著「回到哪個樣式」；另一個工程有同名但不同的樣式時，這個也要跟著複製。"""
    source = world([StudioCue("a", 0, 900, "一", "S1", style_id="big", base_preset_id="plain")], [SubtitleStyle("big", "大字", font_size=90), SubtitleStyle("plain", "原本", font_size=50)])
    other = world([StudioCue("x", 0, 900, "原", "S1")], [SubtitleStyle("plain", "別的", font_size=11)], "r")
    (line,), _stack, _before = pasted(source, ["a"], other, 5000)
    sizes = {style.id: style.font_size for style in other.styles}
    assert sizes[line.style_id] == 90 and sizes[line.base_preset_id] == 50 and sizes["plain"] == 11


def test_a_new_speaker_comes_along_once_for_all_lines():
    source = world([StudioCue("a", 0, 900, "一", "S9"), StudioCue("b", 1000, 1900, "二", "S9")])
    source.speakers.append(StudioSpeaker("S9", "來賓"))
    other = world([StudioCue("x", 0, 900, "原", "S1")], name="r")
    rows, stack, before = pasted(source, ["a", "b"], other, 5000)
    guests = [speaker for speaker in other.speakers if speaker.name == "來賓"]
    assert len(guests) == 1 and {cue.speaker_id for cue in rows} == {guests[0].id} and len(other.speakers) == len(before[2]) + 1
    stack.undo()
    assert (other.cues, other.styles, other.speakers) == before


def test_a_copy_of_a_shared_translation_is_its_own_group():
    """兩句共用一段譯文時，副本要自己一組；改副本不能動到原本那組。"""
    group = lambda order: dict(translation_group=dict(id="G1", text="共用", order=order))  # noqa: E731
    made = world([StudioCue("a", 0, 900, "一", "S1", appearance_override=group(0)), StudioCue("b", 1000, 1900, "二", "S1", appearance_override=group(1))])
    rows, _stack, _before = pasted(made, ["a", "b"], made, 5000)
    copies = {cue.appearance_override["translation_group"]["id"] for cue in rows}
    assert len(copies) == 1 and copies != {"G1"}
    assert {cue.appearance_override["translation_group"]["id"] for cue in made.cues if cue.id in "ab"} == {"G1"}
    assert {cue.appearance_override["translation_group"]["text"] for cue in made.cues} == {"共用"}


# ---- 主畫面軌鎖定 ----------------------------------------------------------------------------------------

def recording():
    from twobyteasr.timeline.studio_edit_commands import set_video_lock_command
    made = world([StudioCue("a", 0, 900, "一", "S1")])
    made.media.path = "/video.mp4"
    set_video_lock_command(made, True).redo()
    return made


def test_a_locked_picture_track_is_not_replaced_by_a_new_cut_or_the_whole_recording():
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command, sequence_of, set_video_lock_command
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate
    made, picks = recording(), [HighlightCandidate("h1", "精彩", 1000, 5000), HighlightCandidate("h2", "更精彩", 8000, 9000)]
    with pytest.raises(ValueError, match="锁定"):
        generate_edit_command(made, picks)
    set_video_lock_command(made, False).redo()
    generate_edit_command(made, picks).redo()
    assert sequence_of(made).timeline_duration_ms == 5000
    set_video_lock_command(made, True).redo()
    back = restore_full_sequence_command(made)
    back.redo()
    assert sequence_of(made).timeline_duration_ms == 60_000 and sequence_of(made).video_track_locked, "回到完整錄播，鎖定照舊"


def test_a_locked_picture_track_refuses_deleting_and_generating():
    from twobyteasr.timeline.studio_edit_commands import delete_video_segments_command, ripple_trim_command, sequence_of, set_video_lock_command
    made = recording()
    whole = [(part.source_in_ms, part.source_out_ms) for part in sequence_of(made).segments]
    name = sequence_of(made).segments[0].id
    delete_video_segments_command(made, [name]).redo()
    ripple_trim_command(made, "end", 1000).redo()
    assert [(part.source_in_ms, part.source_out_ms) for part in sequence_of(made).segments] == whole and sequence_of(made).video_track_locked
    set_video_lock_command(made, False).redo()
    ripple_trim_command(made, "end", 1000).redo()
    assert sequence_of(made).timeline_duration_ms == 1000
    with pytest.raises(ValueError):
        ripple_trim_command(made, "middle", 500)
    delete_video_segments_command(made, [name]).redo()
    assert not sequence_of(made).segments or sequence_of(made).timeline_duration_ms == 0
