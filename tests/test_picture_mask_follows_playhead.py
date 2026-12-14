"""对象蒙版 on a picture: with a mask that moves, the tool shows and edits the playhead's moment (2026-12-12)."""
from dataclasses import replace

import pytest

from twobyteasr.timeline.object_masks import EFFECT_KEY, Key, ObjectMask, Shape
from .test_w2e_object_mask_and_tracking import await_gui, movie  # noqa: F401 - fixture


def _box(left):
    return Shape.box('rect', (left, .2, left + .2, .6))


@pytest.fixture
def picture(movie, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip,
                                                    VideoTrack)
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    app = QApplication.instance() or QApplication([])
    still = tmp_path / 'still.png'
    image = QImage(144, 88, QImage.Format.Format_RGB888)
    image.fill(QColor('#406080'))
    assert image.save(str(still))
    moving = replace(ObjectMask.new(0, _box(.1), 800), use='mosaic').with_keys([Key(600, _box(.7))])
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 900, 'mask-clip', width=144, height=88),
                              cues=[StudioCue('cue', 0, 900, '图片蒙版')])
    project.render_settings.update(play_res_x=1440, play_res_y=880)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=144, height=88, fps=10)
    project.media_pool.append(MediaAsset('still', str(still), duration_ms=5000,
                                         video_metadata=dict(has_video=True, width=144, height=88)))
    clip = VideoClip('picture', 'still', source_out_ms=900, timeline_out_ms=900)
    clip.effects = {EFFECT_KEY: [moving.to_dict()]}
    project.video_tracks.append(VideoTrack('V2', 'V2', [clip]))
    path = save_project(project, tmp_path / 'picture.2byteproj')
    monkeypatch.setattr(MpvCanvas, 'load', lambda *_args, **_kwargs: None)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page, '_generate_waveform', lambda *_args, **_kwargs: None)
    try:
        page.resize(1520, 900)
        page.show()
        opened = []
        page.open_project(path, on_ready=lambda: opened.append(True))
        await_gui(lambda: opened and page.object_mask_button.isVisible(), 'the project never opened', seconds=15)
        page._video_clip_selected('V2', 'picture')
        page.object_mask_button.click()
        control = page.video.object_masks
        await_gui(lambda: control.frame is not None and control.target and control.target[1].id == 'picture',
                  lambda: (control.target and control.target[1].id, control.frame), seconds=8)
        yield page, control
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def _masks(page):
    clip = next(c for t in page.project.video_tracks for c in t.clips if c.id == 'picture')
    return [ObjectMask.from_dict(item) for item in clip.effects[EFFECT_KEY]]


def test_the_frame_follows_the_playhead_and_a_new_shape_is_a_key_there(picture):
    page, control = picture
    page.timeline.set_playhead(300)
    page._sync_video_compositor(300)
    control.refresh()
    await_gui(lambda: control.frame is not None and control.frame.ms == 300,
              lambda: (control.frame and control.frame.ms, control.target_token), seconds=8)
    control.selected = _masks(page)[0].id
    control.commit_shape(_box(.4))
    assert [key.ms for key in _masks(page)[0].keys] == [0, 300, 600]
