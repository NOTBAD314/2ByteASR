"""The plate of on-screen text (花字) hides the words of the picture whatever the caption's animation, and no text."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.effect_dsl import EFFECT_TYPES, EffectValidationError, validate_effect
from twobyteasr.exports.export_timeline import write_export_ass
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.rendering.advanced_renderer import _native_segment_project
from twobyteasr.rendering.ass_compiler import compile_ass, compile_ass_revision
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

PLATE = r"\1c&H332211&"             # '#112233' as ASS writes it
SOME = [("entry", "none"), ("entry", "soft_fade"), ("entry", "char_pop"), ("entry", "typewriter"), ("loop", "loop_sway")]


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


def onscreen(key, start, text, animation="fx", plate="#112233"):
    """A caption on the place of words in the picture, as ``onscreen_text.plan_track`` makes it."""
    words = dict(box=[.3, .4, .3, .1], frame_ms=start, plate="median")
    if plate:
        words["plate_color"] = plate
    return StudioCue(key, start, start + 1500, text, speaker_id="S00", effect_id=animation, transform=dict(
        position_x=864., position_y=486., alignment=5, position_locked=True, _canvas_transform=True, onscreen_text=words))


def project_of(animation, *cues, display="", independent=True):
    cues = list(cues) or [onscreen("words", 1000, "今天一起唱歌")]
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=cues[-1].end_ms + 3000), cues=cues,
                              speakers=[StudioSpeaker("S00", "画面文字（花字）")])
    project.effects["fx"] = animation
    if display:
        project.generation_metadata["translations"] = {cue.id: "Sing today" for cue in cues}
        project.studio_state["bilingual"] = {"mode": display, "order": "translation_first"}
    project.validate()
    if independent:
        ensure_independent_captions(project)
    return project


def rows(content, caption="words"):
    """The Dialogue rows of a caption in the order they are drawn, those of its translation included."""
    found, wanted = [], False
    for line in content.splitlines():
        if line.startswith("; CollisionCue="):
            wanted = line.partition("=")[2] in (caption, caption + "#tr")
        elif wanted and line.startswith("Dialogue:"):
            found.append(line)
    return found


def plate_problem(content, caption="words"):
    """'' when one plate lies under all text of the caption for all of its time."""
    drawn = rows(content, caption)
    plates = [at for at, row in enumerate(drawn) if PLATE in row]
    if len(plates) != 1 or len(drawn) < 2:
        return f"{len(plates)} plates in {len(drawn)} rows"
    layer, start, end = drawn[plates[0]].split(",")[:3]
    if plates[0] or layer != "Dialogue: 0":
        return "text under the plate"
    if start > min(row.split(",")[1] for row in drawn) or end < max(row.split(",")[2] for row in drawn):
        return f"plate only from {start} to {end}"
    return ""


@pytest.mark.parametrize("text", ["今天一起唱歌", "今天天气\n一起唱歌"], ids=["one line", "two lines"])
def test_every_animation_keeps_the_plate(text):
    wrong = {}
    for name, animation in every_effect():
        problem = plate_problem(compile_ass(project_of(animation, onscreen("words", 1000, text))))
        if problem:
            wrong[name] = problem
    assert wrong == {}


def burned_in(project, folder):
    write_export_ass(project, folder / "burn.ass", fps=30)
    return (folder / "burn.ass").read_text("utf-8-sig")


def exported(project, folder):
    made, = export_subtitle_artifacts(project, folder, "花字", SubtitleExportOptions(formats=frozenset({"ass"})))
    return made.path.read_text("utf-8")


@pytest.mark.parametrize("stage, name", SOME)
@pytest.mark.parametrize("way", [burned_in, exported, lambda project, _: compile_ass(_native_segment_project(project, 1500, 2200))],
                         ids=["burned-in video", "subtitle file", "part of a video"])
def test_the_plate_is_in_what_is_delivered(tmp_path, way, stage, name):
    assert plate_problem(way(project_of(effect(stage, name)), tmp_path)) == ""


@pytest.mark.parametrize("stage, name", SOME)
def test_the_player_gets_the_plate_too(stage, name):
    """Captions still tied to their source are shown by the player, from this ASS."""
    project = project_of(effect(stage, name), independent=False)
    assert plate_problem(compile_ass_revision(StudioRevisionStore(project).render)) == ""


@pytest.mark.parametrize("stage, name", SOME)
def test_with_both_languages_the_plate_covers_neither(stage, name):
    """Each language had a plate of its own, and the second one hid the text of the first."""
    content = compile_ass(project_of(effect(stage, name), display="bilingual"))
    assert plate_problem(content) == ""
    assert "; CollisionCue=words#tr" in content and content.rstrip().endswith("Sing today")


@pytest.mark.parametrize("stage, name", SOME)
def test_a_translation_alone_keeps_the_plate(stage, name):
    assert plate_problem(compile_ass(project_of(effect(stage, name), display="translation"))) == ""
    hidden = project_of(effect(stage, name), display="bilingual")
    hidden.studio_state["subtitle_track_visibility"] = {"S00": False}
    content = compile_ass(hidden)
    assert "; CollisionCue=words\n" not in content and plate_problem(content) == ""


@pytest.mark.parametrize("stage, name", SOME)
def test_the_plate_moves_with_a_caption_that_has_keyframes(stage, name):
    cue = onscreen("words", 1000, "今天一起唱歌")
    cue.transform["language_layers"] = {"original": {"keyframes": {"position_x": [[0, 800., "linear"], [400, 900., "linear"]]}}}
    places = {row.split(r"\pos(")[1].split(",")[0] for row in rows(compile_ass(project_of(effect(stage, name), cue)))
              if PLATE in row}
    assert len(places) > 5


def test_words_without_a_plate_colour_get_none():
    content = compile_ass(project_of(effect("entry", "char_pop"), onscreen("words", 1000, "今天一起唱歌", plate="")))
    assert len(rows(content)) > 1 and r"\p1" not in content


def test_a_large_bilingual_export_has_one_plate_for_each_caption(tmp_path):
    """Files of 3,200 captions and more are prepared by helper processes, a part of the captions each."""
    cues = [onscreen(f"c{at:04}", 1000 + at * 2000, f"第{at}句", "none") for at in range(3200)]
    content = exported(project_of(effect("entry", "none"), *cues, display="bilingual"), tmp_path)
    assert content.count(PLATE) == 3200
    assert [cue.id for cue in cues[::400] if plate_problem(content, cue.id)] == []
