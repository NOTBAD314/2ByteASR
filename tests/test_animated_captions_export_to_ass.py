"""A caption that its animation writes in pieces (letters, words, lines) exports to ASS, and a lost piece is noticed."""
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.effect_dsl import EFFECT_TYPES, EffectValidationError, validate_effect
from twobyteasr.exports import studio_subtitle_export as exports
from twobyteasr.exports.studio_subtitle_export import (SubtitleExportArtifact, SubtitleExportOptions,
                                                       SubtitleVerificationError, export_language_layers,
                                                       export_subtitle_artifacts)
from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

ONE_LINE = "今天一起唱歌"
FAMILY = "你好\U0001f468\u200d\U0001f469\u200d\U0001f467世界"


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def effect(stage, name):
    parts = {"entry": {"type": "none"}, "exit": {"type": "none"}}
    parts[stage] = {"type": name, **({"terms": ["一起"]} if name == "emphasis" else {})}
    return validate_effect(parts)


def every_effect():
    for name in sorted(EFFECT_TYPES):
        for stage in ("entry", "exit", "loop"):
            try:
                yield f"{stage} {name}", effect(stage, name)
            except EffectValidationError:
                pass


def project_of(text, animation, *, duration=1500, words=(), other="另外一句话", state=()):
    """An animated caption and a still one; ``words``: (text, start, end) as they were recognised."""
    cues = [StudioCue("moving", 1000, 1000 + duration, text, speaker_id="S00", effect_id="fx"),
            StudioCue("still", 4000, 5500, other, speaker_id="S00", effect_id="none")]
    evidence = {}
    if words:
        cues[0].evidence_refs = ["heard"]
        evidence = {"heard": {"words": [dict(text=t, start_ms=a, end_ms=b) for t, a, b in words]}}
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=8000), cues=cues,
                              speakers=[StudioSpeaker("S00", "歌手")], asr_evidence=evidence)
    project.effects["fx"] = animation
    project.studio_state.update(state)
    project.validate()
    ensure_independent_captions(project)
    return project


def one_by_one(text, first=1000, step=180):
    return [(char, first + n * step, first + n * step + 150) for n, char in enumerate(c for c in text if c.strip())]


def written(project, folder, **options):
    made, = export_subtitle_artifacts(project, folder, "歌", SubtitleExportOptions(formats=frozenset({"ass"}), **options))
    return made.path.read_text("utf-8")


def letters(content, caption="moving"):
    """The pieces of one caption in the order of the file, without the drawings."""
    block = content.split(f"; CollisionCue={caption}\n")[1].split("; CollisionCue=")[0]
    found = []
    for piece in block.split("; CaptionPart=")[1:]:
        texts = {re.sub(r"\{[^}]*\}", "", row.split(",", 9)[9]) for row in piece.splitlines()[1:]
                 if row.startswith("Dialogue:") and not re.search(r"\\p[1-9]", row)}
        assert len(texts) == 1
        found.append(texts.pop())
    return found


# ---- the export goes through --------------------------------------------------------------

@pytest.mark.parametrize("options", [
    dict(text=ONE_LINE), dict(text="哈哈哈，今天"), dict(text="今天天气很好\n一起唱歌 now"), dict(text="今天\r\n一起"),
    dict(text="今天天气很好我们一起去公园唱歌跳舞然后再去吃火锅喝奶茶看电影直到很晚才回家休息睡觉明天继续再来一次"),
    dict(text=ONE_LINE, words=one_by_one(ONE_LINE)), dict(text="今天天气\n一起唱歌", words=one_by_one("今天天气一起唱歌")),
    dict(text=ONE_LINE, state={"show_speaker_names": True}), dict(text=r"a{b}c\Nd \ e"), dict(text=" 今天  一起 "),
    dict(text="שלום עולם abc"), dict(text=FAMILY), dict(text=ONE_LINE, duration=20)],
    ids=["one line", "same letters", "two lines", "crlf", "wrapped by itself", "measured words", "words on two lines",
         "speaker name", "braces", "spaces", "right to left", "joined emoji", "one frame"])
def test_every_animation_exports(tmp_path, options):
    options = dict(options)
    text, refused = options.pop("text"), []
    for name, animation in every_effect():
        try:
            assert "另外一句话" in written(project_of(text, animation, **options), tmp_path)
        except SubtitleVerificationError:
            refused.append(name)
    assert refused == []


@pytest.mark.parametrize("stage, name", [("entry", "char_pop"), ("entry", "typewriter"), ("exit", "shatter_out"),
                                         ("loop", "loop_wave")])
def test_the_file_holds_every_letter_once_and_in_order(tmp_path, stage, name):
    content = written(project_of("哈哈哈\n今天 天", effect(stage, name)), tmp_path)
    assert letters(content) == list("哈哈哈今天天")


@pytest.mark.parametrize("text", [ONE_LINE, "今天天气\n一起唱歌", FAMILY])
def test_the_real_export_process_writes_the_file_and_the_srt_beside_it(tmp_path, text):
    """That process has no Qt application: a joined emoji ended it."""
    task = SubtitleExportTask(SubtitleSnapshot.capture(project_of(text, effect("entry", "char_pop"))), tmp_path, "歌",
                              frozenset({"ass", "srt"}), (), "combined", True, export_subtitle_artifacts,
                              export_language_layers)
    task.start()
    assert task.done.wait(60) and task.error is None, task.details
    files = {item.format: item.path.read_text("utf-8") for item in task.artifacts}
    assert "".join(letters(files["ass"])) == text.replace("\n", "")
    assert text in files["srt"]


def test_a_word_said_after_the_caption_is_in_the_file_but_not_seen(tmp_path):
    """As in the preview, and as ``word_reveal`` writes a word that has yet to come."""
    content = written(project_of("今天一起", effect("entry", "word_pop"), duration=500,
                                 words=one_by_one("今天一起", step=200)), tmp_path)
    assert letters(content) == list("今天一起")
    unseen = [row for row in content.splitlines() if row.endswith(r"\alpha&HFF&}起")]
    assert len(unseen) == 1 and not any(row.endswith("}天") and r"\alpha&HFF&" in row for row in content.splitlines())


# ---- a lost letter is still noticed -------------------------------------------------------

def checked(project, folder, monkeypatch, damage):
    """The verdict of the read-back on the exported file after ``damage``."""
    check, seen = exports.verify_subtitle_artifact, []

    def watched(artifact, expected):
        seen.append(expected)
        return check(artifact, expected)
    with monkeypatch.context() as patch:
        patch.setattr(exports, "verify_subtitle_artifact", watched)
        content = written(project, folder)
    damaged = damage(content)
    assert damaged != content
    path = folder / "damaged.ass"
    path.write_text(damaged, "utf-8")
    return check(SubtitleExportArtifact(path, "ass", "", len(seen[0].cues)), seen[0])


def without_piece(number, *, note):
    def damage(content):
        pieces = content.split("; CaptionPart=")
        rest = pieces[number + 1].partition("; CollisionCue=")
        kept = "" if note else "; CaptionPart=" + rest[0].splitlines()[0] + "\n"
        pieces[number] += kept + rest[1] + rest[2]
        del pieces[number + 1]
        return "; CaptionPart=".join(pieces)
    return damage


def other_letter(old, new):
    return lambda content: re.sub("}" + old + "$", "}" + new, content, flags=re.M)


@pytest.mark.parametrize("stage, name", [("entry", "char_pop"), ("entry", "typewriter"), ("exit", "shatter_out")])
@pytest.mark.parametrize("text, damage", [
    (ONE_LINE, without_piece(0, note=False)), (ONE_LINE, without_piece(3, note=True)), (ONE_LINE, without_piece(5, note=True)),
    ("哈哈哈", without_piece(1, note=True)), ("今天\n一起", without_piece(3, note=True)),
    (ONE_LINE, other_letter("唱", "喝")), (ONE_LINE, other_letter("唱", "")), (ONE_LINE, other_letter("唱", "唱唱"))],
    ids=["rows of a letter", "a letter", "the last letter", "one of the same", "of the second line", "wrong", "empty", "twice"])
def test_a_caption_that_lost_a_letter_is_refused(tmp_path, monkeypatch, stage, name, text, damage):
    result = checked(project_of(text, effect(stage, name)), tmp_path, monkeypatch, damage)
    assert not result.valid and result.first_mismatch["cue_id"] == "moving"


def test_another_caption_with_the_same_text_does_not_stand_in(tmp_path, monkeypatch):
    project = project_of(ONE_LINE, effect("entry", "char_pop"), other=ONE_LINE)
    result = checked(project, tmp_path, monkeypatch, without_piece(2, note=True))
    assert not result.valid and result.first_mismatch["cue_id"] == "moving"


def test_the_letters_do_not_stand_in_for_a_still_caption(tmp_path, monkeypatch):
    project = project_of(ONE_LINE, effect("entry", "char_pop"), other="唱")

    def damage(content):
        head, still = content.split("; CollisionCue=still\n")
        return head + "; CollisionCue=still\n" + still.replace("唱", "")
    result = checked(project, tmp_path, monkeypatch, damage)
    assert not result.valid and result.first_mismatch["cue_id"] == "still"
