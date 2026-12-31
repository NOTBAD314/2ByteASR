"""A cut may change IDs, but holding a different source would be a stale frame."""
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.video_compositor import VideoCompositionScene


@pytest.mark.parametrize("changed", ["time", "path", "source", "epoch", "size", "gap", "replacement"])
def test_pending_cut_is_confined_to_one_picture(changed):
    app = QApplication.instance() or QApplication([])
    scene = VideoCompositionScene()
    scene.resize(192, 108)
    scene._composes_base = True
    scene._layers = [dict(clip_id="left", source_path="a.mp4", source_ms=1000, transform={}, effects={})]
    image = QImage(192, 108, QImage.Format_ARGB32)
    image.fill(0xff2499be)
    scene._players = {"left": SimpleNamespace(image=image, pts_ms=1000, generation=1, frame_age_ms=0)}
    try:
        scene._render_composition()
        original = scene._rendered_frames[0]
        scene._players.clear()
        scene._layers[0]["clip_id"] = "right"
        scene._render_composition()
        assert scene._rendered_frames[0].cacheKey() == original.cacheKey()
        if changed == "time":
            scene._project_ms += 100
        elif changed == "path":
            scene._layers[0]["source_path"] = "b.mp4"
        elif changed == "source":
            scene._layers[0]["source_ms"] += 250
        elif changed == "epoch":
            scene._render_model_epoch = object()
        elif changed == "size":
            scene.resize(200, 120)
        elif changed == "gap":
            scene._layers.clear()
        else:
            image.fill(0xffef2362)
            scene._players["right"] = SimpleNamespace(image=image, pts_ms=1000, generation=2, frame_age_ms=0)
        scene._render_composition()
        actual = scene._rendered_frames[0]
        if changed == "replacement":
            assert actual.pixelColor(96, 54).red() == 239
        else:
            assert actual.isNull()
    finally:
        scene._players.clear()
        scene.close()


def test_media_usage_changes_notify_only_affected_rows():
    from twobyteasr.studio.media_pool_view import MediaPoolModel
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, MediaAsset
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(StudioMedia("first.mp4", duration_ms=10000))
    project.validate()
    project.media_pool.append(MediaAsset("second", "second.mp4", duration_ms=10000))
    model = MediaPoolModel()
    model.refresh(project)
    events = []
    model.modelReset.connect(lambda: events.append("reset"))
    model.dataChanged.connect(lambda start, *_: events.append(start.row()))
    panel = SimpleNamespace(_bound_project=project, model=model,
                            _target_signature=StudioMediaPoolPanel._target_signature,
                            _last_targets=StudioMediaPoolPanel._target_signature(project),
                            remove_unused_button=SimpleNamespace(setEnabled=lambda value: None))
    StudioMediaPoolPanel.refresh_edit(panel, project)
    assert not events
    project.video_tracks[0].clips[0].asset_id = "second"
    StudioMediaPoolPanel.refresh_edit(panel, project)
    assert 1 in events and "reset" not in events
    model.refresh(project)
    assert "reset" not in events
