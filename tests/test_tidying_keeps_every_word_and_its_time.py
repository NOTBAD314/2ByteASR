"""整理下載字幕：標籤拿掉、重新斷句，但每個字和它的時間都要留著；沒選到的不動，復原後一模一樣。"""
import copy
import json
import random
from dataclasses import asdict

import pytest

from PySide6.QtGui import QUndoStack

from twobyteasr.media.link_subtitles import parse_subtitles
from twobyteasr.media.media_ingest import MediaIngestResult
from twobyteasr.projects.link_import import LinkImportCommand
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.subtitle_consistency import validate_project
from twobyteasr.recognition.cue_word_alignment import DOWNLOADED_WORD_ONSETS, cue_words
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.timeline.caption_tidy import TidySplice, apply_caption_tidy, plan_caption_tidy, prepare_cleanup_command
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

LABELS = ("[Music]", ">>", "♪", "[Applause]")
PLENTY = "we went to the old market this morning because my sister wanted fresh fish and the man there told us a story about his boat that nobody believed".split()


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def downloaded(rows, language="en"):
    """rows：[(開始, 長度, [(字, 偏移)...])]，和 YouTube 自動字幕一樣的內容，舊版匯入時沒整理過。"""
    events = [dict(tStartMs=start, dDurationMs=length, wWinId=1, segs=[dict(utf8=("" if number == 0 else " ") + word, tOffsetMs=offset) for number, (word, offset) in enumerate(words)]) for start, length, words in rows]
    parsed = parse_subtitles(json.dumps({"events": events}).encode("utf-8"), source="automatic")
    captions = [dict(start_ms=c.start_ms, end_ms=c.end_ms, text=c.text, events=c.events, anchors=c.anchors, precision=c.precision) for c in parsed.captions]
    track = dict(track_id="primary", platform="Youtube", video_id="v", language=language, source="automatic")
    bundle = dict(manifest_path="/d/x.json", media_path="/video.mp4", manifest=dict(task_id="t", platform="Youtube", video_id="v", source_url="", primary_track_id="primary", translation_track_id="", subtitles=[dict(track=track)]), captions={"primary": dict(parser_version="2", captions=captions)})
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, bundle, MediaIngestResult(generation=0, project_token="", source_path="/video.mp4", duration_ms=90_000, has_video=True, has_audio=True, width=320, height=240)).redo()
    project.validate()
    return project


def talk(seed):
    pick, now, rows, at = random.Random(seed), 500, [], 0
    for _row in range(9):
        words, offset = [], 0
        for _word in range(pick.randrange(1, 7)):
            word = pick.choice(LABELS) if pick.random() < .2 else PLENTY[at % len(PLENTY)] + ("." if pick.random() < .15 else "")
            at += word not in LABELS
            words.append((word, offset))
            offset += pick.randrange(90, 420)
        rows.append((now, offset + pick.randrange(50, 300), words))
        now += offset + pick.choice((300, 400, 2600))
    return rows


def spoken(project, cues=None):
    """畫面上每個字和它開始的時間（標籤不算）。"""
    return [(word.text, word.start_ms) for cue in (cues or project.cues) for word in cue_words(project, cue)[0] or () if word.text.strip("[]♪>") and not word.text.startswith("[")]


@pytest.mark.parametrize("regroup", [True, False], ids=["new breaks", "labels only"])
@pytest.mark.parametrize("seed", range(10))
def test_no_word_is_lost_moved_or_repeated(seed, regroup):
    rows = talk(seed)
    project, stack = downloaded(rows), QUndoStack()
    original, before = copy.deepcopy([asdict(cue) for cue in project.cues]), copy.deepcopy(project.studio_state["caption_timeline"])
    expected = [(word, start + offset) for start, _length, words in rows for word, offset in words if word not in LABELS]
    plan = plan_caption_tidy(project, [cue.id for cue in project.cues], regroup=regroup)
    assert plan.labels_removed == sum(word in LABELS for _s, _l, words in rows for word, _o in words) and plan.regrouped is regroup
    assert [asdict(cue) for cue in project.cues] == original                                    # 只是預覽
    if plan.changed:
        assert apply_caption_tidy(stack, project, plan) == len(plan.splices) and stack.count() == 1
    assert len(project.cues) == plan.captions_after and plan.captions_before == len(rows) == len(original)
    assert " ".join(cue.text for cue in project.cues).split() == [word for word, _start in expected]
    assert spoken(project) == expected and validate_project(project).ok
    for cue, after in zip(project.cues, [*project.cues[1:], None]):
        words, reason = cue_words(project, cue)
        assert reason == DOWNLOADED_WORD_ONSETS and cue.start_ms == words[0].start_ms and cue.end_ms > words[-1].start_ms and (after is None or cue.end_ms <= after.start_ms)
        assert all(word.end_ms > word.start_ms and cue.text[word.char_start:word.char_end] == word.text for word in words)
    now = [asdict(cue) for cue in project.cues]
    while stack.canUndo():
        stack.undo()
    assert [asdict(cue) for cue in project.cues] == original and project.studio_state["caption_timeline"] == before
    while stack.canRedo():
        stack.redo()
    assert [asdict(cue) for cue in project.cues] == now


def test_only_the_chosen_lines_are_tidied():
    line = lambda start, *words: (start, 380 * len(words), [(word, number * 380) for number, word in enumerate(words)])
    rows = [line(0, "[Music]", "we", "went", "to"), line(1600, "the", "old", "market"), line(2800, "this", "morning", "♪"), line(4100, "because", "my", "sister"), line(9000, "[Music]")]
    project = downloaded(rows)
    texts = [cue.text for cue in project.cues]
    keep = asdict(project.cues[2])
    plan = plan_caption_tidy(project, [cue.id for cue in project.cues if cue.text != texts[2]])
    assert {cue.id for splice in plan.splices for cue in splice.removed}.isdisjoint({keep["id"]})
    apply_caption_tidy(QUndoStack(), project, plan)
    assert keep in [asdict(cue) for cue in project.cues] and " ".join(cue.text for cue in project.cues) == "we went to the old market this morning ♪ because my sister"
    clean = downloaded([line(0, "hello.")])
    empty = plan_caption_tidy(clean, [cue.id for cue in clean.cues])
    assert not empty.changed and apply_caption_tidy(QUndoStack(), clean, empty) == 0 and plan_caption_tidy(project, []).captions_before == 0


def test_two_speakers_are_never_joined():
    line = lambda start, *words: (start, 380 * len(words), [(word, number * 380) for number, word in enumerate(words)])
    rows = [line(0, "we", "went", "to"), line(1200, "the", "old", "market")]
    together, apart, far = downloaded(rows), downloaded(rows), downloaded([rows[0], (rows[0][1] + 2000, *rows[1][1:])])
    apart.cues[1].speaker_id = "S9"
    together.cues[0].appearance_override = {"text_marks": [dict(start=0, end=2, bold=True)]}
    splice, = plan_caption_tidy(together, [cue.id for cue in together.cues]).splices
    assert [cue.appearance_override["text_marks"] for cue in splice.inserted] == [[]] * len(splice.inserted)
    count = lambda project: len(plan_caption_tidy(project, [cue.id for cue in project.cues]).splices)
    assert count(together) == 1 and count(apart) == 0 and count(far) == 0


def plain(*texts):
    """使用者自己打的字幕，沒有逐字時間。"""
    project = SubtitleProject(media=StudioMedia("沒有.mp4", duration_ms=30_000), cues=[StudioCue(f"c{number}", number * 2000, number * 2000 + 1500, text) for number, text in enumerate(texts)])
    project.validate()
    ensure_independent_captions(project)                                                          # 工作室開啟工程時的第一步
    return project


def test_lines_without_word_times_only_lose_their_labels():
    project, stack = plain("[Music] hello ♪ there", "[Music]", "plain words", ">> [laughs]", "bye ♪"), QUndoStack()
    marks = {"text_marks": [dict(start=0, end=3, bold=True)]}                                      # 有幾個字被標成粗體
    project.cues[0].appearance_override, project.cues[2].appearance_override = copy.deepcopy(marks), copy.deepcopy(marks)
    before = [asdict(cue) for cue in project.cues]
    plan = plan_caption_tidy(project, [cue.id for cue in project.cues])
    assert plan.labels_removed == 6 and plan.word_timed == 0 and plan.captions_after == 3
    apply_caption_tidy(stack, project, plan)
    assert [(cue.id, cue.text, cue.start_ms, cue.end_ms) for cue in project.cues] == [("c0", "hello there", 0, 1500), ("c2", "plain words", 4000, 5500), ("c4", "bye", 8000, 9500)]
    assert asdict(project.cues[1]) == before[2] and project.cues[0].appearance_override["text_marks"] == []     # 字換了位置，舊的粗體不能留在別的字上
    stack.undo()
    assert [asdict(cue) for cue in project.cues] == before
    assert not plan_caption_tidy(project, [cue.id for cue in project.cues], labels=False).changed


# ---------------------------------------------------------------- AI 清理＋本地整理一起套用

def test_a_mixed_cleanup_is_one_step_and_keeps_the_translations():
    project, stack = plain("umm hello there", "[Music]", "plain words", "bye ♪", "last line"), QUndoStack()
    for number in range(5):
        translation.set_manual(project, f"c{number}", f"譯文{number}")
    before, said = [asdict(cue) for cue in project.cues], copy.deepcopy(project.generation_metadata["translations"])
    plan = plan_caption_tidy(project, [cue.id for cue in project.cues])
    command = prepare_cleanup_command(project, {"c0": "hello there", "c4": "last  line!"}, plan.splices, ("labels",))
    assert [asdict(cue) for cue in project.cues] == before and project.generation_metadata["translations"] == said     # 還沒套用
    stack.push(command)
    assert stack.count() == 1 and [(cue.id, cue.text) for cue in project.cues] == [("c0", "hello there"), ("c2", "plain words"), ("c3", "bye"), ("c4", "last  line!")]
    assert project.generation_metadata["translations"]["c2"] == "譯文2" and "c1" not in project.generation_metadata["translations"]
    after = [asdict(cue) for cue in project.cues], copy.deepcopy(project.generation_metadata["translations"])
    stack.undo()
    assert [asdict(cue) for cue in project.cues] == before and project.generation_metadata["translations"] == said
    stack.redo()
    assert ([asdict(cue) for cue in project.cues], project.generation_metadata["translations"]) == after


def test_a_line_edited_by_ai_is_tidied_from_its_new_text():
    project = plain("[Music] umm hello", "bye ♪")
    plan = plan_caption_tidy(project, ["c0", "c1"])
    prepare_cleanup_command(project, {"c0": "[Music] hello"}, plan.splices, ("labels",)).redo()
    assert [cue.text for cue in project.cues] == ["hello", "bye"]
    project = plain("[Music] umm hello", "bye ♪")
    prepare_cleanup_command(project, {"c0": "[Music] hello"}, plan_caption_tidy(project, ["c0", "c1"]).splices, ()).redo()
    assert [cue.text for cue in project.cues] == ["[Music] hello", "bye"]                        # 沒選「去標籤」


def test_a_preview_that_no_longer_fits_changes_nothing():
    def fresh():
        project = plain("[Music] one", "two ♪", "three")
        return project, plan_caption_tidy(project, ["c0", "c1", "c2"]).splices

    def text(project, splices):
        project.cues[0].text = "使用者剛剛改過"

    def order(project, splices):
        project.cues.reverse()

    def shorter(project, splices):
        del project.cues[1:]

    def twice(project, splices):
        splices.append(splices[0])

    def negative(project, splices):
        splices.append(TidySplice(-1, [project.cues[-1]], []))

    def nothing(project, splices):
        splices.append(TidySplice(2, [], []))
    for change in (text, order, shorter, twice, negative, nothing):
        project, splices = fresh()
        splices = [TidySplice(item.index, copy.deepcopy(item.removed), item.inserted, item.words, item.alignment) for item in splices]
        change(project, splices)
        before = [asdict(cue) for cue in project.cues]
        with pytest.raises(ValueError):
            prepare_cleanup_command(project, {}, splices, ("labels",))
        assert [asdict(cue) for cue in project.cues] == before, change.__name__
    project, splices = fresh()
    with pytest.raises(ValueError):
        prepare_cleanup_command(project, {"gone": "x"}, splices, ("labels",))
