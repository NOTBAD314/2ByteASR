"""FCPXML and 剪映 files carry the film's own frame rate, and captions that touch still touch on its frames (2026-12-26)."""
import json
import random
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.exports import subtitle_formats_extra as extra
from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                                VideoClip, _set_asset_probe_metadata)

RATES = [23.976, 24, 25, 29.97, 30, 50, 59.94, 60]


def make_project(fps, rows=((1000, 2000), (2000, 3500)), *, path="film.mp4", size=(1080, 1920)):
    cues = [StudioCue(f"c{number}", start, end, f"第{number}句", speaker_id="S00")
            for number, (start, end) in enumerate(rows)]
    project = SubtitleProject(media=StudioMedia(path=path, duration_ms=600_000, width=size[0], height=size[1]),
                              cues=cues, speakers=[StudioSpeaker("S00", "主播")])
    project.validate()
    probe(project.media_pool[0], fps, size)
    return project


def probe(asset, fps, size):
    """What importing a film writes down about it."""
    _set_asset_probe_metadata(asset, {"has_video": True, "width": size[0], "height": size[1], "fps": fps})


def written(project, folder, kind):
    options = export.SubtitleExportOptions(frozenset({kind}))
    return export.export_subtitle_artifacts(project, folder, "片", options)[0].path.read_text(encoding="utf-8")


def seconds(value):
    return Fraction(value.rstrip("s"))


def fcpxml_root(content):
    return ET.fromstring(content.split("<!DOCTYPE fcpxml>")[1])


def described(content, kind):
    """(width, height, frames per second) of the project the editing program will make."""
    if kind == "jianying":
        draft = json.loads(content)
        return draft["canvas_config"]["width"], draft["canvas_config"]["height"], draft["fps"]
    form = fcpxml_root(content).find("resources/format")
    return int(form.get("width")), int(form.get("height")), float(1 / seconds(form.get("frameDuration")))


def title_frames(content):
    """[(first frame, frame after the last)] of every title, all of them whole."""
    root = fcpxml_root(content)
    frame = seconds(root.find("resources/format").get("frameDuration"))
    found = []
    for title in root.iter("title"):
        start, length = seconds(title.get("offset")) / frame, seconds(title.get("duration")) / frame
        assert start.denominator == length.denominator == 1
        found.append((int(start), int(start + length)))
    return found, frame


@pytest.mark.parametrize("kind", ["fcpxml", "jianying"])
@pytest.mark.parametrize("fps", [*RATES, 24000 / 1001, 30000 / 1001, 60000 / 1001])
def test_the_file_has_the_size_and_rate_of_the_film(tmp_path, fps, kind):
    assert described(written(make_project(fps), tmp_path, kind), kind) == (1080, 1920, pytest.approx(fps, abs=0.001))


@pytest.mark.parametrize("kind", ["fcpxml", "jianying"])
def test_a_film_behind_an_opening_picture_gives_both_size_and_rate(tmp_path, kind):
    project = make_project(30, path="cover.png", size=(640, 480))
    film = MediaAsset("film", "film.mp4", duration_ms=600_000)
    probe(film, 25, (1920, 1080))
    project.media_pool.append(film)
    track = project.video_tracks[0]
    track.clips = [VideoClip("k0", project.media_pool[0].asset_id, 0, 3000, 0, 3000),
                   VideoClip("k1", "film", 0, 597_000, 3000, 600_000)]
    assert described(written(project, tmp_path, kind), kind) == (1920, 1080, 25)


@pytest.mark.parametrize("kind", ["fcpxml", "jianying"])
@pytest.mark.parametrize("fps", [0, None, "?", float("nan")])
def test_a_film_that_does_not_say_its_rate_is_written_at_30(tmp_path, fps, kind):
    project = make_project(0)
    project.media_pool[0].video_metadata["fps"] = fps
    assert described(written(project, tmp_path, kind), kind)[2] == 30


@pytest.mark.parametrize("fps", RATES)
def test_captions_that_touch_still_touch_on_whole_frames(tmp_path, fps):
    rows, start = [], 0
    for number in range(120):                                   # one person speaking without a pause
        rows.append((start, start + 400 + number * 13))
        start = rows[-1][1]
    content = written(make_project(fps, rows), tmp_path, "fcpxml")
    found, _ = title_frames(content)
    assert len(found) == 120 and [right[0] - left[1] for left, right in zip(found, found[1:])] == [0] * 119
    read_back = extra.parse_fcpxml(content)[0]
    assert all(left.end_ms == right.start_ms for left, right in zip(read_back, read_back[1:]))


@pytest.mark.parametrize("fps", RATES)
def test_both_ends_sit_on_the_nearest_frame_and_read_back(fps):
    dice = random.Random(20261226)
    cues = []
    for number in range(400):
        start = dice.randrange(3_600_000)
        cues.append(StudioCue(f"c{number}", start, start + dice.choice([1, 5, 17, 40, 300, 2000, 9999]), "字"))
    content = extra.compile_fcpxml(cues, name="片", fps=fps)
    found, frame = title_frames(content)
    for (first, after), cue in zip(found, cues, strict=True):
        assert abs(first * frame - Fraction(cue.start_ms, 1000)) <= frame / 2
        assert after > first                                    # never shorter than one frame
        assert after == first + 1 or abs(after * frame - Fraction(cue.end_ms, 1000)) <= frame / 2
    whole = seconds(fcpxml_root(content).find(".//gap").get("duration"))
    assert whole == seconds(fcpxml_root(content).find(".//sequence").get("duration")) == max(row[1] for row in found) * frame
    expected = [extra.Row(cue.start_ms, cue.end_ms, cue.text) for cue in cues]
    assert extra.verify_rows("fcpxml", content, expected) == (400, [], True)


def test_only_29_97_and_59_94_count_in_drop_frame():
    """Drop-frame timecode exists for these two rates only; a 23.976 film counts every frame."""
    kinds = {fps: fcpxml_root(extra.compile_fcpxml([StudioCue("a", 0, 1000, "字")], name="片", fps=fps))
             .find(".//sequence").get("tcFormat") for fps in RATES}
    assert kinds == {fps: "DF" if fps in (29.97, 59.94) else "NDF" for fps in RATES}


@pytest.mark.parametrize("fps", RATES)
def test_a_caption_shorter_than_a_frame_does_not_stop_the_export(tmp_path, fps):
    """Its start may round up and it still lasts a whole frame, so its end lies past the end in the project."""
    rows = [(1000 + number * 211, 1001 + number * 211) for number in range(60)]
    found, _ = title_frames(written(make_project(fps, rows), tmp_path, "fcpxml"))
    assert len(found) == 60 and all(after == first + 1 for first, after in found)


def test_the_read_back_notices_a_title_one_frame_too_long():
    rows = [extra.Row(1000, 2000, "一"), extra.Row(2000, 3000, "二")]
    content = extra.compile_fcpxml([StudioCue("a", 1000, 2000, "一"), StudioCue("b", 2000, 3000, "二")], name="片", fps=25)
    assert extra.verify_rows("fcpxml", content, rows) == (2, [], True)
    longer = content.replace('duration="2500/2500s"', 'duration="2600/2500s"', 1)
    assert longer != content
    assert [item["field"] for item in extra.verify_rows("fcpxml", longer, rows)[1]] == ["timestamps"]
