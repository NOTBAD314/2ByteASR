"""Non-track inputs, scoped to the requesting composition."""
from copy import deepcopy
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QImage

from twobyteasr.exports.export_validation import capture_source_versions, verify_source_versions
from twobyteasr.exports.parallel_video_export import SourceChanged
from twobyteasr.media.media_availability import export_sources
from twobyteasr.playback import canvas_background, chapter_progress_bar, color_grading_engine


def _swap(file, other):
    info = file.stat()
    assert other.stat().st_size == info.st_size
    os.replace(other, file)
    os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns))


def test_referenced_graphics_follow_their_controls_and_range(tmp_path):
    scene, muted, grade, plate, art = map(str, (tmp_path / name for name in
        ("picture.bmp", "muted.wav", "grade.cube", "plate.png", "background.bmp")))
    fx = {"colorGradeV1": {"lut": {"path": grade, "strength": .3}}}
    clip = dict(asset_id="A", effects=fx, timeline_in_ms=140, timeline_out_ms=960)
    graph = dict(media_pool=[dict(asset_id="A", canonical_source=scene),
                             dict(asset_id="B", canonical_source=muted)],
                 video_tracks=[dict(clips=[clip])],
                 audio_tracks=[dict(muted=True, clips=[dict(clip, asset_id="B")])],
                 canvas_background=dict(mode="image", image=art),
                 chapter_bar=dict(enabled=True, chapters=[{"start_ms": 0}], playhead="dot",
                                  playhead_image="not-used.png", plate_image=plate))
    original = deepcopy(graph)
    assert set(export_sources(graph, 140, 960)) == {scene, art, grade, plate}
    assert set(export_sources(graph, 0, 140)) == {art, plate}
    assert graph == original
    graph["canvas_background"]["mode"] = "color"
    graph["chapter_bar"]["enabled"] = False
    assert not export_sources(graph, 960, 1200)
    fx["colorGradeV1"]["lut"]["strength"] = 0.
    assert set(export_sources(graph)) == {scene}


def test_image_replacement_invalidates_both_readers_and_pending_delivery(tmp_path):
    files = [tmp_path / n for n in ("main.bmp", "later.bmp")]
    for path, rgb in zip(files, [0xffff0000, 0xff0000ff]):
        image = QImage(32, 18, QImage.Format_RGB32)
        image.fill(rgb)
        assert image.save(str(path), "BMP")
    path, other = files
    graph = dict(canvas_background=dict(mode="image", image=str(path)))
    observed = capture_source_versions(export_sources(graph), lambda: None)
    job = SimpleNamespace(export_context=dict(source_versions=observed))
    verify_source_versions(job)
    def rgb():
        return [pic.pixelColor(0, 0).name() for pic in (
            canvas_background._image(path), chapter_progress_bar.playhead_picture(path, 0))]
    assert rgb() == ["#ff0000", "#ff0000"]
    _swap(path, other)
    with pytest.raises(SourceChanged):
        verify_source_versions(job)
    assert rgb() == ["#0000ff", "#0000ff"]


def test_changed_lut_must_be_explicitly_reimported(tmp_path):
    a, b = tmp_path / "still.cube", tmp_path / "new.cube"
    for file, value in [(a, "1 0 0"), (b, "0 0 1")]:
        file.write_text("LUT_3D_SIZE 2\n" + 8 * (value + "\n"), encoding="utf8")
    expected = color_grading_engine.load_cube(a)[0]["sha256"]
    _swap(a, b)
    with pytest.raises(ValueError):
        color_grading_engine.load_cube(a, expected)
    assert color_grading_engine.load_cube(a)[0]["sha256"] == hashlib.sha256(a.read_bytes()).hexdigest()


def test_following_strokes_retain_project_local_paths(tmp_path):
    from twobyteasr.playback.paint_sources import bound_effects
    from twobyteasr.timeline import content_paint
    layer, item = content_paint.with_media(content_paint.new_layer(320, 180), tmp_path / "old.avi", "held")
    fx = {content_paint.KEY: layer}
    original = deepcopy(fx)
    first, second = tmp_path / "local-a.avi", tmp_path / "local-b.avi"
    for file in (first, second):
        file.write_bytes(file.name.encode())
    def project(file):
        effect = bound_effects(fx, {"held": dict(canonical_source=str(file))})
        return effect[content_paint.KEY]["doc"]["media"][item]
    a, b = project(first), project(second)
    assert Path(a["path"]) == first and Path(b["path"]) == second
    assert not a["asset"] and not b["asset"] and a["fingerprint"] != b["fingerprint"]
    assert fx == original
