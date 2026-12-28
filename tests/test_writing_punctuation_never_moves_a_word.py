"""把標點或空格寫進文稿時，每個字仍留在它被說出來的時間；文字真的改了就不能沿用舊時間。切開字幕、改說話人失敗也一樣要完整。"""
import copy
import os
import random
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_speaker_recovery import fixture_project
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.recognition.speaker_recovery import rebuild_selected_speakers
from twobyteasr.studio.studio_punctuation import WritePunctuationCommand
from twobyteasr.subtitle_rules.display_continuity import project_handoff_plan
from twobyteasr.subtitle_rules.punctuation_style import cue_end_mark
from twobyteasr.timeline.studio_caption_timeline import KEY, ensure_independent_captions
from twobyteasr.timeline.studio_commands import RecoverSpeakersCommand, SetCueFieldsCommand, split_cue_command


@pytest.fixture(autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project(texts, step=2000):
    """每個字（或每個英文詞）100 毫秒，每句隔兩秒；時間來自辨識結果。"""
    cues, evidence = [], {}
    for n, text in enumerate(texts):
        said = [dict(text=word, start_ms=n * step + 100 * i, end_ms=n * step + 100 * i + 100) for i, word in enumerate(re.findall(r"[A-Za-z]+|\w", text))]
        cues.append(StudioCue(f"c{n}", n * step, n * step + 1800, text, "A", evidence_refs=[f"segment:{n}"]))
        evidence[f"segment:{n}"] = dict(text="".join(w["text"] for w in said), start_ms=n * step, end_ms=n * step + 1800, final_timing_owner="FireRed", words=said,
                                        caption_arbitration=dict(acoustic_words=[dict(w, model="firered") for w in said]))
    made = SubtitleProject(media=StudioMedia("", duration_ms=len(texts) * step + 5000), speakers=[StudioSpeaker("A")], cues=cues, asr_evidence=evidence)
    made.validate()
    ensure_independent_captions(made)
    return made


def heard(made, number):
    cue = made.cues[number]
    return [(cue.text[w.char_start:w.char_end], w.start_ms, w.end_ms) for w in cue_words(made, cue, allow_realign=False)[0]]


@pytest.mark.parametrize("seed", range(20))
def test_every_letter_keeps_its_time(seed):
    pick = random.Random(seed)
    texts = [[pick.choice(["今", "天", "去", "看", "海", "邊", "Berlin", "OK"]) for _ in range(pick.randrange(1, 9))] for _ in range(4)]

    def dressed(words):
        line = ""
        for word in words:
            line += pick.choice([" ", "，", "、 "] if line[-1:].isascii() and line and word.isascii() else ["", "", " ", "，", "、 "]) + word
        return line + pick.choice(["", "。", "！"])
    before = [dressed(text) for text in texts]
    made = project(before)
    at_first = [heard(made, n) for n in range(4)]
    assert at_first == [[(word, n * 2000 + 100 * i, n * 2000 + 100 * i + 100) for i, word in enumerate(line)] for n, line in enumerate(texts)]
    after = [dressed(words) if pick.random() < .8 else text for words, text in zip(texts, before)]
    changes = [(cue.id, cue.text, text) for cue, text in zip(made.cues, after) if cue.text != text]
    if not changes:
        return
    kept = copy.deepcopy(made.studio_state[KEY])
    stack = QUndoStack()
    stack.push(WritePunctuationCommand(made, changes))
    assert [cue.text for cue in made.cues] == after and [heard(made, n) for n in range(4)] == at_first
    stack.undo()
    assert [cue.text for cue in made.cues] == before and [heard(made, n) for n in range(4)] == at_first and made.studio_state[KEY] == kept


@pytest.mark.parametrize("changed", ["今天去看山。", "天今去看海。", "今天去看海邊。", "今天看海。"])
def test_changed_words_never_borrow_old_times(changed):
    """字數一樣也不行：「海」的時間不是「山」的時間。"""
    made = project(["今天去看海", "明天見"])
    other = heard(made, 1)
    stack = QUndoStack()
    stack.push(WritePunctuationCommand(made, [("c0", "今天去看海", changed), ("c1", "明天見", "明天見。")]))
    assert heard(made, 0) == [] and heard(made, 1) == other
    receipt = made.studio_state[KEY]["instances"]["c0"]
    assert receipt.get("text") != changed or not receipt.get("words")
    stack.undo()
    assert len(heard(made, 0)) == 5


@pytest.mark.parametrize("both", [False, True])
def test_a_final_mark_can_be_deleted_and_typed_back(both):
    made, stack = project(["今天", "明天"]), QUndoStack()
    say = lambda text, mark: stack.push(SetCueFieldsCommand(made, "c0", dict(text=text) if both else {}, "編輯", end_mark=mark))
    marks = lambda: [cue_end_mark(cue) for cue in made.cues]
    say("今天嗎", False)
    assert marks() == [False, True]
    say("今天呢", True)
    assert marks() == [True, True] and made.cues[0].text == ("今天呢" if both else "今天")
    while stack.canUndo():
        stack.undo()
    assert marks() == [True, True] and made.cues[0].text == "今天"
    while stack.canRedo():
        stack.redo()
    assert marks() == [True, True] and made.cues[0].text == ("今天呢" if both else "今天")


@pytest.mark.parametrize("part", [0, 1])
def test_a_line_the_user_split_is_not_stretched_over_the_split(part):
    """自動補小空隙的功能，不能把使用者切開的地方又接起來。"""
    made, stack = project(["今天去看海", "明天見"]), QUndoStack()
    made.cues[1].start_ms = 1850
    made.cues[1].end_ms = 2600
    left, right = [cue for cue in made.cues][:2]
    assert project_handoff_plan(made) == {"c0": 1850}, "一般的小空隙會補"
    stack.push(split_cue_command(made, "c0" if part else "c1", 900 if part else 2200, "今天" if part else "明", "去看海" if part else "天見"))
    receipts = made.studio_state[KEY]["instances"]
    names = [cue.id for cue in made.cues]
    assert len(names) == 3
    cut = names[:2] if part else names[1:]
    assert receipts[cut[0]].get("protected_end") is True and receipts[cut[1]].get("protected_start") is True
    made.cues[names.index(cut[0])].end_ms -= 30
    assert cut[0] not in project_handoff_plan(made)


@pytest.mark.parametrize("fails", ["first", "undo", "redo"])
def test_a_failed_speaker_change_leaves_everything_as_it_was(fails):
    made, state = fixture_project()
    made.studio_state["speaker_track_order"] = ["S02"]
    result = rebuild_selected_speakers(made, state, dict(state["roles"], S02="main", S03="main"))
    result.studio_state["speaker_track_order"] = ["S03", "S02"]
    broken = [fails == "first"]

    def refresh():
        if broken[0]:
            raise RuntimeError("畫面更新失敗")
    whole = lambda: (made.to_dict(), copy.deepcopy(made.studio_state.get("speaker_track_order")))
    before, stack, command = whole(), QUndoStack(), RecoverSpeakersCommand(made, result, refresh)
    stack.push(command)
    if fails == "first":
        assert whole() == before and stack.count() == 0 and "畫面更新失敗" in command.error
        return
    after = whole()
    assert after != before and after[1] == ["S03", "S02"] and command.error == ""
    if fails == "redo":
        stack.undo()
        assert command.error == "" and made.studio_state["speaker_track_order"] == ["S02"] and [s.id for s in made.speakers] == ["S02"]
    now = whole()
    broken[0] = True
    stack.undo() if fails == "undo" else stack.redo()
    assert whole() == now and "畫面更新失敗" in command.error
