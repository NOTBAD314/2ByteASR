"""The editor shows the plate of on-screen text (花字) where the exported file has it."""
import copy
import math
import os
import re
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style import caption_parents
from twobyteasr.caption_style.bilingual_layout import project_display_cues
from twobyteasr.caption_style.caption_keyframes import snapshot_pose
from twobyteasr.caption_style.style_recipe import RecipeRoute
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.projects.studio_project import StudioCue, SubtitleStyle
from twobyteasr.rendering.advanced_renderer import _native_segment_project
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.rendering.caption_playback_cache import PreparedCaption
from twobyteasr.rendering.caption_scene import SceneRasterizer

from .layer_parity import SIZE, write_movie
from .studio_layers import studio
from .test_caption_parents import film, keyed, null
from .test_caption_parents_canvas import until

WIDTH, HEIGHT = 960, 540                    # half of the project's 1920 x 1080
PLATE, WORDS = (0x11, 0x22, 0x33), (255, 255, 255)
ON_THE_WORDS = (556.56, 412.56, 1171.44, 559.44)     # the box below with its margin, in project pixels


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def onscreen(key="a", start=1000, end=3000, plate="#112233", **transform):
    words = dict(box=[.3, .4, .3, .1], frame_ms=start, plate="median", **({"plate_color": plate} if plate else {}))
    return StudioCue(key, start, end, "跟随父级", transform={**dict(
        position_x=864., position_y=486., alignment=5, position_locked=True, _canvas_transform=True, onscreen_text=words),
        **transform}, appearance_override=dict(font_size=60., shadow=0, outline_width=0, primary_color="#FFFFFF"))


def keys(**curves):
    return dict(language_layers={"original": {"keyframes": {
        name: [[0, first, "linear"], [2000, last, "linear"]] for name, (first, last) in curves.items()}}})


def carried(parent=None, moving=None, **transform):
    project = film(onscreen(**transform), effects=keyed(**moving) if moving else None)
    caption_parents.bind(project, ["a"], "null", 1000)
    for name, value in (parent or {}).items():
        setattr(null(project).transform, name, value)
    return project


def preview(project, ms, drag=None):
    """The picture the canvas shows, as RGBA, and what the scene says about each caption."""
    carriers = caption_parents.Carriers(project)
    items = []
    for cue in project_display_cues(project):
        snapshot = build_visual_cue_snapshot(project, cue.id, width=WIDTH, height=HEIGHT, resolved_cue=cue)
        items.append((cue.id, PreparedCaption(snapshot, snapshot.stable_hash(), RecipeRoute("native", ()),
                                              follow=carriers.of(cue.id), interaction_transform=drag)))
    renderer = SceneRasterizer()
    try:
        image, rows = renderer.frame(items, ms, WIDTH, HEIGHT)
    finally:
        renderer.close()
    assert [row["status"] for row in rows] == ["rendered"]*len(items), rows
    return pixels(image), rows


def pixels(image):
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.ndarray((image.height(), image.width(), 4), np.uint8, image.constBits(),
                      strides=(image.bytesPerLine(), 4, 1)).astype(int).copy()


def of_color(picture, color):
    return (np.abs(picture[..., :3]-np.array(color)).max(axis=2) < 6) & (picture[..., 3] > 40)


def bounds(mask):
    """Left, top, right, bottom in project pixels."""
    ys, xs = mask.nonzero()
    return tuple(2*int(value) for value in (xs.min(), ys.min(), xs.max()+1, ys.max()+1)) if len(xs) else None


def plate_in_the_file(project, ms):
    """The corners of the plate the ASS file draws at ``ms``, as bounds in project pixels, and its transparency."""
    for line in compile_ass(project, frame_rate=50).splitlines():
        if not line.startswith("Dialogue:") or r"\1c&H332211&" not in line:
            continue
        start, end = (round((int(h)*3600+int(m)*60+float(s))*1000) for h, m, s in
                      (value.split(":") for value in line.split(",")[1:3]))
        if start <= ms < end:
            def tag(name, default):
                found = re.findall(r"\\"+name+r"([-\d.]+)", line)
                return float(found[-1]) if found else default
            x, y = map(float, re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", line).groups())
            wide, high = map(float, re.search(r"l [\d.]+ 0 ([\d.]+) ([\d.]+) 0", line).groups())
            styles = {row[7:].split(",")[0]: row.split(",") for row in compile_ass(project).splitlines() if row.startswith("Style:")}
            style = styles[line.split(",")[3]]
            wide, high = wide*tag("fscx", float(style[11]))/100, high*tag("fscy", float(style[12]))/100
            angle = -math.radians(tag("frz", float(style[14])))
            corners = [(x+a*math.cos(angle)-b*math.sin(angle), y+a*math.sin(angle)+b*math.cos(angle))
                       for a, b in ((0, 0), (wide, 0), (0, high), (wide, high))]
            xs, ys = zip(*corners)
            return (min(xs), min(ys), max(xs), max(ys)), int(re.findall(r"\\1a&H([0-9A-F]{2})&", line)[-1], 16)
    return None, None


STANDING = {
    "as it was read": {}, "smaller": dict(scale_x=50., scale_y=50.), "larger": dict(scale_x=160., scale_y=160.),
    "turned": dict(rotation=20.), "moved away": dict(position_x=1200., position_y=800.)}
MOVING = {
    "keys for the place": lambda: film(onscreen(**keys(position_x=(800., 1200.)))),
    "keys for the size": lambda: film(onscreen(**keys(scale_x=(100., 180.), scale_y=(100., 180.)))),
    "keys for the size of a small caption": lambda: film(onscreen(
        scale_x=50., scale_y=50., **keys(scale_x=(50., 100.), scale_y=(50., 100.)))),
    "keys for the angle": lambda: film(onscreen(**keys(rotation=(0., 40.)))),
    "keys for the angle of a turned caption": lambda: film(onscreen(rotation=15., **keys(rotation=(15., 45.)))),
    "a parent that moved": lambda: carried(dict(position_x=.6)),
    "a parent that turned": lambda: carried(dict(rotation=20.)),
    "a parent that grew": lambda: carried(dict(scale_x=1.4, scale_y=1.4)),
    "a parent on the way": lambda: carried(None, dict(position_x=((0, .5), (4000, .8)))),
    "a turned parent of a small turned caption": lambda: carried(dict(rotation=20.), scale_x=60., scale_y=60., rotation=15.)}


@pytest.mark.parametrize("case", STANDING)
def test_the_plate_stays_on_the_words_of_the_picture(case):
    project = film(onscreen(**STANDING[case]))
    picture, _ = preview(project, 1500)
    assert bounds(of_color(picture, PLATE)) == pytest.approx(ON_THE_WORDS, abs=2.5)
    assert plate_in_the_file(project, 1500)[0] == pytest.approx(ON_THE_WORDS, abs=.5)


@pytest.mark.parametrize("case", MOVING)
@pytest.mark.parametrize("ms", [1000, 1760, 2900])
def test_a_plate_that_moves_is_where_the_file_has_it(case, ms):
    project = MOVING[case]()
    picture, _ = preview(project, ms)
    in_the_file, _ = plate_in_the_file(project, ms)
    if ms == 1000 and case.startswith("keys"):
        assert in_the_file == pytest.approx(ON_THE_WORDS, abs=.5) or "place" in case
    assert bounds(of_color(picture, PLATE)) == pytest.approx(in_the_file, abs=3.5)


def test_a_transparent_caption_has_a_plate_as_transparent_as_in_the_file():
    project = film(onscreen(caption_opacity=.4))
    picture, _ = preview(project, 1500)
    assert 255-picture[212, 290, 3] == pytest.approx(plate_in_the_file(project, 1500)[1], abs=2)


@pytest.mark.parametrize("animation", ["none", "soft_fade", "char_pop", "typewriter"])
def test_the_plate_is_there_from_the_first_moment_to_the_last(animation):
    project = film(onscreen())
    project.effects["fx"] = {"entry": {"type": animation}, "exit": {"type": "none"}}
    project.cues[0].effect_id = "fx"
    for ms in (1000, 1040, 1700, 2990):
        picture, _ = preview(project, ms)
        assert bounds(of_color(picture, PLATE)) == pytest.approx(ON_THE_WORDS, abs=2.5), ms
    assert of_color(picture, WORDS).sum() > 500                 # and the caption on it


@pytest.mark.parametrize("mode, texts", [("original", 1), ("translation", 1), ("bilingual", 2)])
def test_one_plate_under_both_languages_hides_neither(mode, texts):
    project = film(onscreen())
    project.generation_metadata["translations"] = {"a": "Sing today"}
    project.studio_state["bilingual"] = {"mode": mode, "order": "translation_first"}
    bare = copy.deepcopy(project)
    bare.cues[0].transform["onscreen_text"].pop("plate_color")
    picture, rows = preview(project, 1500)
    without, same_rows = preview(bare, 1500)
    assert len(rows) == texts
    assert bounds(of_color(picture, PLATE)) == pytest.approx(ON_THE_WORDS, abs=2.5)
    solid = of_color(without, WORDS) & (without[..., 3] == 255)
    assert solid.sum() > 500 and of_color(picture, WORDS)[solid].all()
    # The frame around a selected caption is that of its text, not of the plate.
    assert [row["bounds"] for row in rows] == [row["bounds"] for row in same_rows]


def test_a_translation_shown_without_its_original_brings_the_plate():
    project = film(onscreen())
    project.generation_metadata["translations"] = {"a": "Sing today"}
    project.studio_state["bilingual"] = {"mode": "bilingual", "order": "translation_first"}
    companion = next(cue for cue in project_display_cues(project) if cue.id == "a#tr")
    snapshot = build_visual_cue_snapshot(project, "a#tr", width=WIDTH, height=HEIGHT, resolved_cue=companion)
    image, _ = SceneRasterizer().frame([("a#tr", PreparedCaption(snapshot, snapshot.stable_hash(),
                                                                 RecipeRoute("native", ())))], 1500, WIDTH, HEIGHT)
    assert bounds(of_color(pixels(image), PLATE)) == pytest.approx(ON_THE_WORDS, abs=2.5)


@pytest.mark.parametrize("before, change", [
    ({}, dict(position_x=1100., position_y=800.)), ({}, dict(rotation=30.)), ({}, dict(scale_x=170., scale_y=170.)),
    (keys(rotation=(0., 40.)), dict(position_x=1100.))], ids=["place", "angle", "size", "place of a turning caption"])
def test_during_a_drag_the_plate_is_where_it_will_be_afterwards(before, change):
    project = film(onscreen(**copy.deepcopy(before)))
    after = film(onscreen(**copy.deepcopy(before), **change))
    shown = build_visual_cue_snapshot(project, "a", width=WIDTH, height=HEIGHT, resolved_cue=project_display_cues(project)[0])
    for ms in (1000, 2000):
        dragged, _ = preview(project, ms, {**snapshot_pose(shown, ms-1000), **change})
        there = bounds(of_color(dragged, PLATE))
        assert there and there == bounds(of_color(preview(after, ms)[0], PLATE))


def test_a_keyframe_made_by_a_drag_takes_the_plate_along():
    project = film(onscreen(**keys(position_x=(864., 864.))))
    shown = build_visual_cue_snapshot(project, "a", width=WIDTH, height=HEIGHT, resolved_cue=project_display_cues(project)[0])
    dragged, _ = preview(project, 2000, {**snapshot_pose(shown, 1000), "position_x": 964.})
    left, top, right, bottom = ON_THE_WORDS
    assert bounds(of_color(dragged, PLATE)) == pytest.approx((left+100, top, right+100, bottom), abs=2.5)


def test_only_a_caption_with_a_plate_gets_another_identity():
    project = film(onscreen())

    def snapshot(color):
        words = project.cues[0].transform["onscreen_text"]
        words["plate_color"] = color
        return build_visual_cue_snapshot(project, "a", width=WIDTH, height=HEIGHT, resolved_cue=project_display_cues(project)[0])
    dark, red, plain = snapshot("#112233"), snapshot("#AA0000"), snapshot("")
    assert plain.onscreen_plate is None and not of_color(preview(project, 1500)[0], PLATE).any()
    assert len({plain.stable_hash(), dark.stable_hash(), red.stable_hash()}) == 3
    assert replace(dark, onscreen_plate=None).stable_hash() == plain.stable_hash()


# ---- styles that ASS cannot show: their text is laid over the ASS layer, their plate has to be in it

GRADIENT = {"name": "g", "engine": "remotion", "motion": {"mode": "none"}, "colors": {"fill": {
    "type": "linear-gradient", "stops": [{"position": 0, "color": "#FFFF0000"}, {"position": 1, "color": "#FFFFFF00"}]}}}


def gradient(*cues, translated=False):
    project = film(*cues)
    project.styles.append(SubtitleStyle("g", "g", font_size=60.))
    project.style_recipes["g"] = copy.deepcopy(GRADIENT)
    for cue in project.cues:
        cue.style_id, cue.appearance_override = "g", {}
    if translated:
        project.generation_metadata["translations"] = {cue.id: "Sing today" for cue in cues}
        project.studio_state["bilingual"] = {"mode": "bilingual", "order": "translation_first"}
    project.validate()
    return project


def events(ass):
    return [line for line in ass.splitlines() if line.startswith("Dialogue:")]


@pytest.mark.parametrize("translated", [False, True], ids=["one language", "both languages"])
def test_a_burned_in_gradient_caption_has_its_plate_and_no_second_text(translated):
    project = gradient(onscreen(), onscreen("b", 4000, 5000, plate=""), translated=translated)
    drawn = events(compile_ass(_native_segment_project(project, 500, 9000)))
    assert len(drawn) == 1 and r"\1c&H332211&" in drawn[0] and drawn[0].split(",")[1:3] == ["0:00:00.50", "0:00:02.50"]
    assert compile_ass(_native_segment_project(project, 3500, 9000)).count("Dialogue:") == 0


def test_a_plate_beside_an_ordinary_caption_of_the_same_time():
    project = gradient(onscreen(), onscreen("b", 1000, 3000, plate=""))
    project.cues[1].style_id = "default"
    drawn = events(compile_ass(_native_segment_project(project, 0, 9000)))
    assert [r"\1c&H332211&" in line for line in drawn] == [True, False]


def test_a_plate_without_its_text_does_not_reach_the_whole_file_and_the_other_way_round():
    """An export keeps the rows it has compiled; both kinds of rows belong to the same caption."""
    from types import SimpleNamespace
    from twobyteasr.caption_style.resolved_caption_style import resolve_caption_style
    project = gradient(onscreen())
    project._export_caption_metrics = SimpleNamespace(ass_events={}, ass_styles={}, resolve=resolve_caption_style)
    below = copy.copy(project)
    below._plate_only_ids = frozenset({"a"})
    counts = [len(events(compile_ass(which, cues=project.cues))) for which in (project, below, project, below)]
    assert counts == [2, 1, 2, 1]


def test_a_saved_picture_of_a_gradient_caption_has_its_plate(tmp_path, monkeypatch):
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.system import processes
    movie = write_movie(tmp_path/"film.mkv")
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, "x", width=SIZE[0], height=SIZE[1]),
                              cues=[onscreen(start=0, end=900)], styles=[SubtitleStyle("g", "g", font_size=60.)])
    project.style_recipes["g"] = copy.deepcopy(GRADIENT)
    project.cues[0].style_id, project.cues[0].appearance_override = "g", {}
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=25)
    layers = []

    def libass(command, **_options):
        with open(os.path.join(os.path.dirname(command[-1]), "frame.ass"), encoding="utf-8-sig") as file:
            layers.append(file.read())
        QImage(command[command.index("-i")+1]).save(command[-1])
        return type("Done", (), dict(returncode=0, stderr=b""))()
    monkeypatch.setattr(processes, "run_hidden_subprocess", libass)
    save_project_frame(export_project_snapshot(project), capture_video_graph(project), 200, tmp_path, "saved", ffmpeg="ffmpeg")
    assert [(len(events(ass)), r"\1c&H332211&" in ass) for ass in layers] == [(1, True)]


def test_the_studio_page_shows_the_plate_and_leaves_it_while_the_caption_is_dragged(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, cues=[onscreen(start=0, end=900)]) as page:
        wide, high = (page.project.render_settings[name] for name in ("play_res_x", "play_res_y"))
        given = []          # what the page hands to the player, which these tests do not start

        def publish(overlay, image, _place, *, context=None, **_options):
            if overlay == page.video.ADVANCED_OVERLAY_ID:
                given.append((context["scene_token"], pixels(image)))
            return True
        monkeypatch.setattr(page.video, "publish_compositor_overlay", publish)

        def shown(color):
            scene = page._caption_scene
            assert until(lambda: given and given[-1][0] == scene.token), (scene.token, scene.failures)
            picture = given[-1][1]
            ys, xs = of_color(picture, color).nonzero()
            assert len(xs), "not on the canvas"
            across, down = picture.shape[1], picture.shape[0]
            return xs.min()/across, ys.min()/down, (xs.max()+1)/across, (ys.max()+1)/down
        page.select_cue("a")
        assert until(lambda: getattr(page, "_caption_scene", None) is not None)
        page._caption_scene.last_request = None
        page._present_caption_scene()
        margin = high*.1*.18
        expected = (.3-margin/wide, .4-margin/high, .6+margin/wide, .5+margin/high)
        assert shown(PLATE) == pytest.approx(expected, abs=.004)
        before = shown(WORDS)
        page.caption_transform_panel.sync_overlay()
        page._position_overlay_interaction_started()
        page._position_overlay_moved(200, 150)
        assert shown(PLATE) == pytest.approx(expected, abs=.004) and shown(WORDS) != before
        page._position_overlay_committed(200, 150)
        assert until(lambda: page.undo_stack.count() == 1)
        assert shown(WORDS) != before and shown(PLATE) == pytest.approx(expected, abs=.004)
        page.undo_stack.undo()
        assert until(lambda: shown(WORDS) == before) and shown(PLATE) == pytest.approx(expected, abs=.004)
