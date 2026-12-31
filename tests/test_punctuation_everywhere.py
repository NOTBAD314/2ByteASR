"""One choice of 添加标点 / 去标点 gives the same marks everywhere, and every shown mark can be replaced (GitHub #27).

The issue's project and request log were not available: the captions here are rebuilt from the
sentences in the report and its screenshots.
"""
from __future__ import annotations

import json
import random

import pytest

from tests.test_add_mode_end_mark import _await, app, page  # noqa: F401
import subtitle_core  # noqa: F401  initialize the legacy facade before output modules
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.subtitle_rules.punctuation_style import (
    MODE_ADD, MODE_NONE, MODE_ORIGINAL, MODES, NO_END_MARK_KEY, cue_end_mark, editor_text, state_value, style_cues, style_text)

QUESTION = ["今天我们来看一下", "这个游戏的新角色", "到底值不值得抽"]


def _cues(rows, start=0):
    """(text, gap before, speaker) rows as captions of 1.2 s."""
    cues, at = [], start
    for index, row in enumerate(rows):
        text, gap, speaker = (*row, "S00")[:3] if isinstance(row, tuple) else (row, 100, "S00")
        cues.append(StudioCue(f"c{index}", at + gap, at + gap + 1200, text, speaker))
        at += gap + 1200
    return cues


def _project(rows, mode=MODE_ADD, language="zh", **metadata):
    cues = _cues(rows)
    project = SubtitleProject(StudioMedia("", duration_ms=cues[-1].end_ms + 1000), cues=cues,
                              generation_metadata=dict(language=language, **metadata))
    project.studio_state["punctuation"] = state_value(mode)
    project.validate()
    return project


def _shown(project):
    return [cue.text for cue in style_cues(project, project.cues)]


def _switch(project, mode=MODE_ADD):
    from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
    command = SetPunctuationStyleCommand(project, mode)
    command.redo()
    return command


# ------------------------------------------------------- where a sentence ends

@pytest.mark.parametrize("language,rows,expected", [
    ("zh", QUESTION, ["今天我们来看一下", "这个游戏的新角色", "到底值不值得抽。"]),
    ("zh", [("今天天气真不错", 0), ("我们出去玩吧", 200), ("太好了", 200), ("终于赢了", 200)],
     ["今天天气真不错。", "我们出去玩吧。", "太好了。", "终于赢了。"]),
    ("zh", [("如果今天下雨", 0), ("我们就不出门", 200), ("不过我们也可以", 100)],
     ["如果今天下雨", "我们就不出门。", "不过我们也可以。"]),
    ("zh", [("因为", 0), ("我们离真相又近了一步", 900), ("我们用", 900), ("OpenAI 的模型", 100)],
     ["因为", "我们离真相又近了一步。", "我们用", "OpenAI 的模型。"]),
    ("zh", [("这个值得抽", 0, "S00"), ("我也觉得", 100, "S01")], ["这个值得抽。", "我也觉得。"]),
    ("ja", [("行こう やみたいなの言ってたんで", 0), ("時計を見て", 900), ("急いで出た", 100)],
     ["行こう、やみたいなの言ってたんで", "時計を見て", "急いで出た。"]),
    ("ja", [("ホンライブ", 0), ("どれどれ", 900), ("いけないんですけど", 900), ("まあまあ…いいとこだったら", 900), ("そうなんだ", 900)],
     ["ホンライブ", "どれどれ", "いけないんですけど", "まあまあ…いいとこだったら", "そうなんだ。"]),
    ("ja", [("昨日買った", 0), ("ゲームが面白いです", 100), ("なんで", 900), ("さようなら", 900)],
     ["昨日買った", "ゲームが面白いです。", "なんで。", "さようなら。"]),
    ("en", [("so we went", 0), ("to the shop", 100), ("It was closed", 100)], ["so we went", "to the shop.", "It was closed."]),
])
def test_a_line_break_is_not_the_end_of_a_sentence_before_and_after_recognition(tmp_path, language, rows, expected):
    from twobyteasr.projects.studio_project import create_studio_outputs
    from twobyteasr.recognition.transcript_data import SubtitleCue
    # The choice made before recognition...
    source = [SubtitleCue(i + 1, c.start_ms / 1000, c.end_ms / 1000, c.text, speaker=c.speaker_id)
              for i, c in enumerate(_cues(rows))]
    create_studio_outputs(str(tmp_path / "a.wav"), source, txt_path="", generation_metadata={
        "subtitle_punctuation": {"mode": "add"}, "language": {"code": language}}, target_project_path=tmp_path / "a.2byteproj")
    recognized = load_project(tmp_path / "a.2byteproj")
    assert _shown(recognized) == expected
    # ... and the display setting in the workbench give the same marks, in one undo step.
    project = _project(rows, MODE_ORIGINAL, language)
    command = _switch(project)
    assert _shown(project) == expected
    assert [cue.text for cue in project.cues] == [cue.text for cue in recognized.cues]
    command.undo()
    assert all(NO_END_MARK_KEY not in cue.appearance_override for cue in project.cues)


def test_the_recognizers_own_marks_decide_before_the_guess():
    rows = [("这个角色我抽了", 0), ("三百次", 50), ("还是没有出", 50), ("算了", 50)]
    project = _project(rows, MODE_ORIGINAL)
    raw, text = "这个角色我抽了。三百次，还是没有出。算了。", "这个角色我抽了三百次还是没有出算了"
    parts, at = {}, 0
    for cue in project.cues:
        parts[cue.id] = {"parts": [dict(source_id="1", char_start=at, char_end=at + len(cue.text), raw_text=cue.text)]}
        at += len(cue.text)
    project.generation_metadata["segmentation_source_spans"] = {"cues": parts}
    project.asr_evidence["segment:1"] = dict(text=text, caption_arbitration=dict(provider_source=dict(raw_sentence_text=raw)))
    _switch(project)
    assert _shown(project) == ["这个角色我抽了。", "三百次", "还是没有出。", "算了。"]
    # A caption rewritten by hand no longer stands on that evidence.
    project.cues[1].text = "二百回"
    from twobyteasr.subtitle_rules.caption_sentence_ends import heard_marks
    assert "c1" not in heard_marks(project, project.cues) and heard_marks(project, project.cues)["c0"] == "end"


def test_a_shown_end_moved_to_the_next_caption_is_still_a_pause():
    project = _project([("今天我们来看一下", 0), ("这个游戏的新角色", 0)], MODE_ORIGINAL)
    first = project.cues[0]
    first.transform = {"display_handoff": dict(display_interval_ms=[0, 1200], base_display_interval_ms=[0, 400])}
    _switch(project)
    assert _shown(project) == ["今天我们来看一下。", "这个游戏的新角色。"]


def test_the_users_final_mark_wins_over_the_automatic_decision():
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    project = _project(QUESTION, MODE_ORIGINAL)
    _switch(project)
    SetCueFieldsCommand(project, "c0", {"text": QUESTION[0]}, "加句号", end_mark=True).redo()
    SetCueFieldsCommand(project, "c2", {"text": QUESTION[2]}, "删句号", end_mark=False).redo()
    chosen = ["今天我们来看一下。", "这个游戏的新角色", "到底值不值得抽"]
    assert _shown(project) == chosen
    _switch(project, MODE_ORIGINAL)
    _switch(project)
    assert _shown(project) == chosen
    # An older project shows what it always showed until 添加标点 is chosen again.
    old = _project(QUESTION)
    assert _shown(old) == [text + "。" for text in QUESTION]
    _switch(old)
    assert _shown(old) == ["今天我们来看一下", "这个游戏的新角色", "到底值不值得抽。"]


def test_split_and_merged_captions_keep_the_sentence_end():
    from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command
    project = _project([("今天我们来看一下这个游戏的新角色", 0)])
    split_cue_command(project, "c0", 600, "今天我们来看一下", "这个游戏的新角色").redo()
    assert _shown(project) == ["今天我们来看一下", "这个游戏的新角色。"]
    merge_cues_command(project, [cue.id for cue in project.cues]).redo()
    assert _shown(project) == ["今天我们来看一下这个游戏的新角色。"]
    two = _project([("我们走吧明天再来", 0)])
    split_cue_command(two, "c0", 600, "我们走吧", "明天再来").redo()
    assert _shown(two) == ["我们走吧。", "明天再来。"]


# ----------------------------------------------------------- the same everywhere

MIXED = ["今天 我们来看一下", "这个游戏的新角色", "共 1,000 次，胜率 3.14%！", "打到 1~3 层 用时 12:30", "看 https://example.com/a?b=1,2 吧"]
TRANSLATED = {"c2": "It took 1,000 tries, 3.14%!", "c3": "Floors 1~3, 12:30."}


@pytest.mark.parametrize("mode", MODES)
def test_list_editor_preview_exports_and_reopening_show_the_same_marks(app, tmp_path, mode):  # noqa: F811
    from twobyteasr.caption_style.bilingual_layout import project_display_cues
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.studio_subtitle_export import (
        SubtitleExportOptions, export_language_layers, export_subtitle_artifacts)
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.rendering.ass_compiler import compile_ass_revision
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.studio.studio_punctuation import permanent_changes
    rows = [*MIXED[:4], (MIXED[4], 900)]        # a real pause: whether 12:30 closes its sentence is not guessed here
    project = _project(rows, MODE_NONE if mode != MODE_NONE else MODE_ORIGINAL, translations=TRANSLATED)
    _switch(project, mode)
    expected = _shown(project)
    if mode == MODE_ADD:
        assert expected == ["今天，我们来看一下", "这个游戏的新角色", "共 1,000 次，胜率 3.14%！", "打到 1~3 层，用时 12:30。",
                            "看 https://example.com/a?b=1,2 吧。"]
    for number in ("1,000", "3.14%", "1~3", "12:30", "https://example.com/a?b=1,2"):
        assert any(number in text for text in expected), number
    project = load_project(save_project(project, tmp_path / "p.2byteproj"))
    assert [cue.text for cue in project.cues] == MIXED and _shown(project) == expected
    model = CueTableModel()
    model.set_project(project)
    assert [model.original_text(cue) for cue in project.cues] == expected
    if mode == MODE_ADD:
        assert [editor_text(project, cue) for cue in project.cues] == expected
    assert [cue.text for cue in export_project_snapshot(project).cues] == expected          # burned video
    assert [cue.text for cue in project_display_cues(project, project.cues)] == expected    # preview
    ass = compile_ass_revision(StudioRevisionStore(project).render)                          # mpv
    style = McpBridge._styler(None, project)
    assert [style(cue) for cue in project.cues] == expected
    files = export_subtitle_artifacts(project, tmp_path / "out", "字幕",
                                      SubtitleExportOptions(formats=frozenset({"srt", "ass", "txt", "vtt", "json"})))
    bodies = {a.format: a.path.read_text(encoding="utf-8-sig") for a in files}
    assert [row["text"] for row in json.loads(bodies.pop("json"))["cues"]] == expected
    layers = export_language_layers(project, tmp_path / "layers", "字幕", ("original", "bilingual")).artifacts
    bodies.update({str(a.path): a.path.read_text(encoding="utf-8-sig") for a in layers}, preview=ass)
    for name, body in bodies.items():
        lines = {line.strip() for line in body.replace("\\N", "\n").replace("}", "\n").replace(",,", "\n").splitlines()}
        for text in expected:
            assert text in lines, (name, text, body)
    written = {cue_id: text for cue_id, _old, text in permanent_changes(project)}
    assert [written.get(cue.id, cue.text) for cue in project.cues] == expected


def test_plain_text_export_reaches_captions_typed_by_hand(tmp_path):
    """去除标点（纯文字） left the marks of every caption the user had edited."""
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    project = _project(["你好，世界", "今天，1~3 层"], MODE_ORIGINAL)
    SetCueFieldsCommand(project, "c0", {"text": "你好，大家！"}, "编辑原文").redo()
    assert _shown(project)[0] == "你好，大家！"
    files = export_subtitle_artifacts(project, tmp_path, "纯文字", SubtitleExportOptions(
        formats=frozenset({"srt", "txt"}), punctuation_mode=MODE_NONE))
    for artifact in files:
        body = artifact.path.read_text(encoding="utf-8-sig")
        assert "你好 大家" in body and "，" not in body and "！" not in body and "1~3" in body, artifact.format
    assert [cue.text for cue in export_project_snapshot(project, punctuation_mode=MODE_NONE).cues] == ["你好 大家", "今天 1~3 层"]
    assert _shown(project)[0] == "你好，大家！"


# --------------------------------------------------------------- find and replace

def _replace(project, needle, replacement="", **options):
    from twobyteasr.studio.studio_text_tools import find_occurrences, values_from_occurrences
    hits = find_occurrences(project, [cue.id for cue in project.cues], needle, replacement, **options)
    values = values_from_occurrences(project, hits)
    return hits, [values.get(cue.id, cue.text) for cue in project.cues]


@pytest.mark.parametrize("mark", ["，", "、", "。", "！", "？", "：", "；", ",", ".", "!", "?", ":", ";", "…", "——", "「", "」",
                                  "『", "』", "（", "）"])
def test_every_mark_is_found_as_typed_and_removed(mark):
    text = f"前面{mark}后面 1,000 3.14 12:30 1~3 -0.5 v1.3.3"
    for options in ({}, dict(whole_word=True), dict(any_width=True)):
        hits, (after,) = _replace(_project([text]), mark, **options)
        assert [hit.original for hit in hits] == [mark], options
        assert after == text.replace(mark, "", 1) and _replace(_project([text]), mark, "＃")[1] == [text.replace(mark, "＃", 1)]


def test_full_and_half_width_are_one_mark_only_when_asked():
    rows = ["真的!是吗！", "对;好；", "一(二)（三）", "嗯...啊…", "OK.好。Ａ1"]
    for needle, exact, both in (("！", 1, 2), ("!", 1, 2), ("；", 1, 2), ("（", 1, 2), ("…", 1, 2), ("。", 1, 2), ("A", 0, 1)):
        project = _project(rows)
        assert len(_replace(project, needle)[0]) == exact, needle
        assert len(_replace(project, needle, any_width=True)[0]) == both, needle


def test_a_removed_mark_never_joins_two_numbers_or_words():
    rows = ["1、2、3", "hello，world", "三，，四", "9，。8", "第一，我们"]
    assert _replace(_project(rows, MODE_ORIGINAL), "[，、。]", regex=True)[1] == ["1 2 3", "hello world", "三 四", "9 8", "第一我们"]
    # Numbers are changed only when they are named: by their digits, or a pattern about digits.
    kept = ["1~3 层", "3–4 天", "-0.5 度", "12：30 开始"]
    for needle in ("~", "–", "-", "："):
        assert _replace(_project(kept, MODE_ORIGINAL), needle) == ([], kept)
    assert _replace(_project(kept), "：", ":")[1][3] == "12:30 开始"
    assert _replace(_project(kept), "1~3", "1到3")[1][0] == "1到3 层"
    assert _replace(_project(kept), r"(?<=\d)~(?=\d)", "到", regex=True)[1][0] == "1到3 层"


def test_glossary_names_keep_their_marks_in_find():
    project = _project(["漂泊者·男：你好", "Re:Zero: 开始"], MODE_ORIGINAL, canonical_terms=["漂泊者·男", "Re:Zero"])
    assert _replace(project, "·")[0] == []
    assert _replace(project, ":")[1] == ["漂泊者·男：你好", "Re:Zero 开始"]


NUMBERS = ["1,000", "12,345,678", "3.14", "1~3", "2～5", "3–4", "7—9", "12:30", "v1.3.3", "-0.5", "100%", "98.5%", "2026-12-23",
           "https://example.com/a?b=1&c=2,3", "example.com/a?b=1", "a.b@c.com", "Node.js", "AT&T", "16:9"]
MARKS = "，、。！？：；,.!?:;…「」『』（）"


@pytest.mark.parametrize("seed", range(4))
def test_random_numbers_versions_and_addresses_survive_every_removal(seed):
    from twobyteasr.studio.studio_text_tools import tidy_text
    from twobyteasr.subtitle_rules.chinese_punctuation import clean
    rng = random.Random(20261223 + seed)
    words = ["今天", "我们", "看一下", "角色", "ゲーム", "すごい", "出了", "层"]
    for _round in range(60):
        numbers, text = [], ""
        for _piece in range(rng.randint(2, 5)):
            number = rng.choice(NUMBERS)
            numbers.append(number)
            text += rng.choice(words) + rng.choice(["", "：", "「", " ", "……"]) + " " + number + " " + rng.choice(MARKS) + rng.choice(words)
        for mode in MODES:
            shown = style_text(text, mode).text
            assert all(number in shown for number in numbers), (mode, text, shown)
            assert style_text(shown, mode).text == shown, (mode, text)
        for changed in (clean(text), tidy_text(text, punctuation="cn"), tidy_text(text, pause="light_to_space")):
            assert all(number in changed for number in numbers), (text, changed)
        project = _project([text], MODE_ORIGINAL)
        needle = rng.choice([*MARKS, "~", "-", "—", "%"])
        for after in (_replace(project, needle, any_width=rng.random() < .5)[1][0],
                      _replace(project, f"[{MARKS}~—%-]", regex=True)[1][0]):
            assert all(number in after for number in numbers), (needle, text, after)


def test_replacing_a_word_does_not_bring_hidden_marks_back_but_a_typed_mark_is_seen():
    from types import SimpleNamespace
    from PySide6.QtGui import QUndoStack
    from twobyteasr.studio.studio_find_replace import apply_occurrences
    from twobyteasr.studio.studio_text_tools import find_occurrences
    from twobyteasr.studio.subtitle_text_targets import displayed_entries, iter_text_entries
    from twobyteasr.subtitle_rules import subtitle_translation as st

    def replace(project, needle, replacement):
        stack = QUndoStack()
        fake = SimpleNamespace(session=SimpleNamespace(project=project, undo_stack=stack), _changed=None)
        entries = displayed_entries(project, iter_text_entries(project, mode="both"))
        hits = find_occurrences(project, [cue.id for cue in project.cues], needle, replacement, entries=entries)
        apply_occurrences(fake, hits, title=needle, learn_pair=(needle, replacement) if replacement == "地球" else None)
        return stack

    for mode, before, after in ((MODE_NONE, "你好 世界", "你好 地球"), (MODE_ORIGINAL, "你好，世界", "你好，地球")):
        project = _project(["你好，世界！"], mode)
        st.set_manual(project, "c0", "哦，世界！", target="zh-Hans")
        _switch(project, MODE_ADD)
        _switch(project, mode)
        assert _shown(project) == [before]
        stack = replace(project, "世界", "地球")
        assert _shown(project) == [after] and project.cues[0].text == "你好，地球！"
        from twobyteasr.studio.studio_cue_table import CueTableModel
        model = CueTableModel()
        model.set_project(project)
        assert "地球" in model.translation_text(project.cues[0]) and "！" not in model.translation_text(project.cues[0])
        stack.undo()
        assert _shown(project) == [before] and stack.count() == 1
        replace(project, "世界", "世界？")
        assert _shown(project) == [before + "？"]


@pytest.mark.parametrize("mode,ids,count,after", [
    ("original", None, 3, (["今天我们走吧。", "真的吗", "到底值不值得"], ["Today, we go", "Really, now"])),
    ("translation", None, 2, (["今天，我们走吧。", "真，的吗", "到底，值不值得"], ["Today we go", "Really now"])),
    ("both", None, 5, (["今天我们走吧。", "真的吗", "到底值不值得"], ["Today we go", "Really now"])),
    ("both", ["c1"], 2, (["今天，我们走吧。", "真的吗", "到底，值不值得"], ["Today, we go", "Really now"])),
])
def test_marks_in_source_translation_both_and_a_range_go_and_come_back_in_one_step(mode, ids, count, after):
    from types import SimpleNamespace
    from PySide6.QtGui import QUndoStack
    from twobyteasr.studio.studio_find_replace import apply_occurrences
    from twobyteasr.studio.studio_text_tools import find_occurrences
    from twobyteasr.studio.subtitle_text_targets import displayed_entries, iter_text_entries
    from twobyteasr.subtitle_rules import subtitle_translation as st
    project = _project(["今天，我们走吧。", "真，的吗", "到底，值不值得"], MODE_ORIGINAL)
    for cue_id, text in (("c0", "Today, we go"), ("c1", "Really, now")):
        st.set_manual(project, cue_id, text)

    def texts():
        return ([entry.text for entry in iter_text_entries(project, mode="original")],
                [entry.text for entry in iter_text_entries(project, mode="translation")])

    before, stack = texts(), QUndoStack()
    entries = displayed_entries(project, iter_text_entries(project, mode=mode))
    hits = find_occurrences(project, ids or [cue.id for cue in project.cues], ",", "", entries=entries)
    assert len(hits) == count
    apply_occurrences(SimpleNamespace(session=SimpleNamespace(project=project, undo_stack=stack), _changed=None), hits, title=",")
    assert texts() == after and stack.count() == 1
    stack.undo()
    assert texts() == before
    stack.redo()
    assert texts() == after


def test_the_window_explains_drawn_marks_and_writes_them_in_one_step(app, page):  # noqa: F811
    from PySide6.QtTest import QTest
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    project, stack = page.session.project, page.session.undo_stack
    dialog = FindReplaceDialog(page, page)
    try:
        dialog.show()

        def find(text, count):
            dialog.find_edit.setText(text)
            QTest.qWait(300)
            _await(lambda: not dialog._search_pending and dialog._preview_query == dialog._query())
            assert len(dialog._preview_hits) == count, text

        find("。", 4)
        assert dialog.mark_note.isVisible() and dialog._mark_text.text().startswith("4 ")
        assert dialog.mark_style_button.isVisible() and dialog.mark_write_button.isVisible()
        before = [cue.text for cue in project.cues]
        dialog.mark_write_button.click()
        assert stack.count() == 1 and project.cues[1].text == "そうなんだ。"
        find("。", 4)
        assert not dialog.mark_note.isVisible()                       # now they are in the text
        dialog._do_apply_preview()
        _await(lambda: stack.count() == 2)
        assert [page.cue_model.original_text(cue) for cue in project.cues][1] == "そうなんだ" and not cue_end_mark(project.cues[1])
        stack.undo()
        stack.undo()
        assert [cue.text for cue in project.cues] == before
        # A regular expression says how many signs belong to numbers, and leaves them alone.
        project.cues[1].text = "1~3 です"
        dialog.regex_box.setChecked(True)
        find("~|、", 2)
        assert dialog._left_out == 1 and "1~3" in dialog._mark_text.text()
        dialog.regex_box.setChecked(False)
        dialog.width_box.setChecked(True)
        find("､", 2)
        # 去标点: the mark is in the text and the picture hides it.
        from twobyteasr.studio.studio_punctuation import apply_style
        assert apply_style(page, MODE_NONE)
        project.cues[3].text = "いいよ、ね"
        find("、", 1)
        assert dialog.mark_note.isVisible() and dialog.mark_style_button.isVisible() and not dialog.mark_write_button.isVisible()
    finally:
        dialog.close()


def test_a_caption_that_is_only_the_searched_word_can_be_emptied_and_brought_back(tmp_path):
    from types import SimpleNamespace
    from PySide6.QtGui import QUndoStack
    from twobyteasr.studio.studio_find_replace import apply_occurrences
    from twobyteasr.studio.subtitle_text_targets import entry_lookup
    from twobyteasr.studio.text_edit_submission import submit_text_changes
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.projects.studio_project import StudioCue, SubtitleProject
    project = SubtitleProject(StudioMedia('', duration_ms=3000), cues=[StudioCue('a', 0, 900, '嗯'), StudioCue('b', 1000, 2000, '我们走吧')])
    st.set_manual(project, 'b', 'Hello.')
    stack = QUndoStack()
    page = SimpleNamespace(session=SimpleNamespace(project=project, undo_stack=stack), project=project, undo_stack=stack,
                           _changed=lambda *_a, **_k: None)
    entries = {key: entry for key, entry in entry_lookup(project).items()}
    source = next(k for k, e in entries.items() if e.target.cue_id == 'a' and e.target.storage == 'cue')
    translated = next(k for k, e in entries.items() if e.target.cue_id == 'b' and e.target.storage == 'translation')
    for key, value, read in ((source, '', lambda: project.cues[0].text),
                             (translated, 'Hello ', lambda: st.records_of(project)['b']['text']),
                             (translated, '', lambda: (st.records_of(project).get('b') or {}).get('text', ''))):
        before, steps = read(), stack.index()
        result = submit_text_changes(page, {key: value}, entry_lookup(project), label='嗯')
        assert result.changed == {key} and stack.index() == steps+1 and read() == value.strip()
        stack.undo()
        assert read() == before


def test_an_edit_that_did_not_arrive_leaves_nothing_behind():
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import StudioCue, SubtitleProject
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand
    project = SubtitleProject(StudioMedia('', duration_ms=3000), cues=[StudioCue('a', 0, 900, '嗯')])
    for check in (lambda: False, lambda: 1/0):
        stack, command = QUndoStack(), BatchReplaceTextCommand(project, {'a': '好'})
        command.first_check = check
        stack.push(command)
        assert project.cues[0].text == '嗯' and not stack.count()


def test_units_inside_a_range_belong_to_the_amount():
    from twobyteasr.studio.find_marks import LexicalGuard
    from twobyteasr.subtitle_rules.punctuation_style import _PROTECTED
    held = lambda text, mark: any(m.start() <= text.index(mark) < m.end() for p in _PROTECTED for m in p.finditer(text))
    assert all(held(text, mark) for text, mark in (('5元~10元', '~'), ('10°C~20°C', '~'), ('三元～五元', '～'), ('10米/秒', '/')))
    assert not any(held(text, mark) for text, mark in (('好呀~我来了', '~'), ('一起~一起去', '~'), ('10米/不对', '/')))


def test_pieces_of_the_ai_line_breaker_end_as_a_cut_by_hand(monkeypatch):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.subtitle_rules import sentence_refine as refine
    from twobyteasr.subtitle_rules.punctuation_style import NO_END_MARK_KEY
    text = '今天我们来看一下这个游戏的新角色到底值不值得抽'
    cue = StudioCue('a', 0, 6000, text)
    action = refine.CueRefineAction('a', 'split', split_after_chars=[7, 15])
    monkeypatch.setattr(refine, 'allocate_split_times', lambda *_a, **_k: ([(0, 2000), (2000, 4000), (4000, 6000)], False))
    pieces = refine.build_replacement_cues(cue, action)
    assert ''.join(p.text for p in pieces) == text
    assert [bool((p.appearance_override or {}).get(NO_END_MARK_KEY)) for p in pieces] == [True, True, False]
