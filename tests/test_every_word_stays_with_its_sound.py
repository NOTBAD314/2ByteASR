"""不管字幕怎麼移動、切開、合併、波紋刪除、復原，每個字的時間都要跟著它原本的聲音走。

每個字都不一樣，因此可以記住「這個字的聲音現在在時間軸哪裡」，再跟產品給的逐字時間逐一比對。
"""
import json
import random

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (
    EditCueIntervalsCommand, cue_by_id, merge_cues_command, set_cues_timing_offset_command, split_cue_command)
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def spoken(pick, lines=6):
    """每句 4–8 個不重複的字，長短不一，字與字之間偶爾停頓。"""
    letters = iter(chr(0x4E00 + 37 * n) for n in range(400))
    cues, evidence, heard, at = [], {}, {}, 1000
    for number in range(lines):
        words, start = [], at
        for _ in range(pick.randint(4, 8)):
            length = pick.randint(90, 420)
            char = next(letters)
            words.append(dict(text=char, start_ms=at, end_ms=at + length))
            heard[char] = (at, at + length)
            at += length + pick.choice([0, 0, 0, 150])
        text = "".join(word["text"] for word in words)
        evidence[f"e{number}"] = dict(text=text, start_ms=start, end_ms=words[-1]["end_ms"], final_timing_owner="FireRed",
                                      caption_arbitration=dict(acoustic_words=[dict(word, model="firered") for word in words]))
        cues.append(StudioCue(f"c{number}", start, words[-1]["end_ms"], text, speaker_id="S1", evidence_refs=[f"e{number}"]))
        at += pick.choice([120, 600, 1500])
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=cues, speakers=[StudioSpeaker("S1", "甲"), StudioSpeaker("S2", "乙")])
    p.asr_evidence = evidence
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    ensure_independent_captions(p)
    return p, heard


def measured(p):
    """產品說的逐字時間：``{字: (開始, 結束)}``；同時檢查字的位置與字幕文字對得上。"""
    result = {}
    for cue in p.cues:
        words, reason = cue_words(p, cue)
        assert reason == "exact_token_text" and "".join(word.text for word in words) == cue.text, (cue.text, reason)
        for word in words:
            assert cue.text[word.char_start:word.char_end] == word.text
            result[word.text] = (word.start_ms, word.end_ms)
    return result


def everything(p):
    payload = json.loads(json.dumps(p.to_dict(), ensure_ascii=False))
    payload.pop("updated_at", None)
    for receipt in payload["studio_state"]["caption_timeline"]["instances"].values():
        receipt.pop("display_interval", None)  # 只有寫入、產品沒有任何地方讀它
        receipt.setdefault("word_clock_offset_ms", 0)  # 沒寫就是 0
    return payload


def edit(pick, p, heard):
    """做一種編輯；傳回 (命令, 之後每個字的聲音應該在哪裡)；做不了就傳回 None。"""
    kind = pick.choice(["shift", "shift", "drag", "split", "split", "merge", "ripple"])
    cue = pick.choice(p.cues)
    if kind == "shift":
        chosen = pick.sample(p.cues, pick.randint(1, min(3, len(p.cues))))
        by = pick.choice([-1, 1]) * pick.randint(1, 900)
        if any(item.start_ms + by < 0 for item in chosen):
            return None
        letters = "".join(item.text for item in chosen)
        return set_cues_timing_offset_command(p, [item.id for item in chosen], by), {
            char: (a + by, b + by) if char in letters else (a, b) for char, (a, b) in heard.items()}
    if kind == "drag":  # 整句拖走並換到另一位說話人
        by = pick.randint(1, 700)
        value = StudioCue(cue.id, cue.start_ms + by, cue.end_ms + by, cue.text, speaker_id=pick.choice(["S1", "S2"]))
        return EditCueIntervalsCommand(p, {cue.id: value}), {char: (a + by, b + by) if char in cue.text else (a, b) for char, (a, b) in heard.items()}
    if kind == "split":
        place = pick.randint(1, len(cue.text) - 1) if len(cue.text) > 1 else 0
        if not place:
            return None
        at = heard[cue.text[place]][0]
        if not cue.start_ms + 50 <= at <= cue.end_ms - 50:
            return None
        return split_cue_command(p, cue.id, at, cue.text[:place], cue.text[place:]), heard
    if kind == "merge":
        lane = [item for item in p.cues if item.speaker_id == cue.speaker_id]
        n = lane.index(cue)
        if n + 1 >= len(lane) or heard[lane[n + 1].text[0]][0] < heard[cue.text[-1]][1]:
            return None
        return merge_cues_command(p, [cue.id, lane[n + 1].id]), heard
    # 波紋刪除一段沒有字的時間：後面全部往前。
    edges = sorted(heard.values())
    quiet = [(a[1], b[0]) for a, b in zip(edges, edges[1:]) if b[0] - a[1] >= 100 and not any(c.start_ms < b[0] and c.end_ms > a[1] for c in p.cues)]
    if not quiet:
        return None
    a, b = pick.choice(quiet)
    return ripple_ranges_command(p, [(a, b)]), {char: (x, y) if y <= a else (x - (b - a), y - (b - a)) for char, (x, y) in heard.items()}


@pytest.mark.parametrize("seed", range(30))
def test_words_follow_their_sound_through_any_mix_of_edits(tmp_path, seed):
    pick = random.Random(seed)
    p, heard = spoken(pick)
    assert measured(p) == heard
    stack, history = QUndoStack(), [(everything(p), heard)]
    while len(history) < 13:
        prepared = edit(pick, p, heard)
        if prepared is None:
            continue
        command, heard = prepared
        stack.push(command)
        assert measured(p) == heard, stack.undoText()
        history.append((everything(p), heard))
        if pick.random() < .25:
            back = pick.randint(1, len(history) - 1)
            for _ in range(back):
                stack.undo()
            assert measured(p) == history[-1 - back][1]
            for _ in range(back):
                stack.redo()
            assert measured(p) == heard
    opened = load_project(save_project(p, tmp_path / "a.2byteproj"))
    assert measured(opened) == heard, "存檔重開後也一樣"
    for payload, words in reversed(history[:-1]):
        stack.undo()
        assert measured(p) == words
        assert everything(p) == payload


@pytest.mark.parametrize("seed", range(6))
def test_pulling_only_an_edge_never_moves_a_word(seed):
    pick = random.Random(seed)
    p, heard = spoken(pick)
    stack = QUndoStack()
    for cue in list(p.cues):
        for start, end in ((cue.start_ms - 80, cue.end_ms), (cue.start_ms, cue.end_ms + 60), (cue.start_ms + 40, cue.end_ms - 30)):
            now = cue_by_id(p, cue.id)
            stack.push(EditCueIntervalsCommand(p, {cue.id: StudioCue(cue.id, start, end, now.text, speaker_id="S1")}))
            words, _reason = cue_words(p, cue_by_id(p, cue.id))
            assert {word.text: (word.start_ms, word.end_ms) for word in words} == {char: heard[char] for char in cue.text}
    while stack.canUndo():
        stack.undo()
    assert measured(p) == heard
