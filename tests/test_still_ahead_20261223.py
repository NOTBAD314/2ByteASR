"""2026-12-23 (user): 「抠为静态图片」 became slow. Most of the wait was reading the film from its last keyframe after
the click, and a 1080p still was read again and drawn several times because only small films gave the window a
picture at once. The picture is now read while the selection is looked at; the file is still whole and on the disk
before any project names it."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path

import numpy as np

from twobyteasr.projects.studio_project import MediaAsset
from twobyteasr.timeline import freeze_frame
from twobyteasr.timeline.freeze_frame import EDITOR_SIDE, PictureAhead, encoded_picture, frame_pixels, selection_picture
from twobyteasr.timeline.object_masks import ObjectMask, Shape

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, studio_masks  # noqa: F401


def _film(tmp_path, size=(1920, 1080)):
    rows, cols = np.indices(size[::-1])
    pixels = np.dstack([cols % 256, rows % 256, (rows//8+cols//8) % 256, np.full_like(rows, 255)]).astype(np.uint8)
    path = tmp_path/'film.mkv'
    path.write_bytes(encoded_picture(pixels))
    return MediaAsset('film', str(path), 'film.mkv', 'f', 3_600_000, dict(has_video=True, width=size[0], height=size[1]),
                      dict(has_audio=False)), pixels


def test_a_large_still_brings_its_own_picture_and_a_ready_one_is_not_read_again(tmp_path, monkeypatch):
    asset, pixels = _film(tmp_path)
    mask = ObjectMask.new(0, Shape.box('ellipse', (.2, .2, .7, .8)), 3_600_000)
    ahead, made = PictureAhead(), tmp_path/'made'
    ahead.prepare(asset, {}, 0)
    assert ahead.made and not made.exists()                         # looking at a selection leaves no file
    order = []
    sync, replace = os.fsync, os.replace
    monkeypatch.setattr(freeze_frame.os, 'fsync', lambda fd: (order.append('on disk'), sync(fd))[1])
    monkeypatch.setattr(freeze_frame.os, 'replace', lambda a, b: (order.append('named'), replace(a, b))[1])
    with monkeypatch.context() as patch:
        patch.setattr(freeze_frame, 'frame_pixels', lambda *a, **k: (_ for _ in ()).throw(AssertionError('read again')))
        picture, held, (frame, shown) = selection_picture(asset, {}, 0, mask, 0, directory=made, preview=True, ahead=ahead)
    assert order == ['on disk', 'named'] and [p.suffix for p in made.iterdir()] == ['.mkv']
    np.testing.assert_array_equal(frame_pixels(picture.canonical_source, 0, clear=True)[0], pixels)    # the file keeps every pixel
    assert (picture.video_metadata['width'], picture.video_metadata['height']) == (1920, 1080)
    assert frame.rgb.shape == (EDITOR_SIDE*1080//1920, EDITOR_SIDE, 3) and shown.width() == EDITOR_SIDE
    assert shown.pixelColor(10, 10).alpha() == 0 and shown.pixelColor(648, 405).alpha() == 255
    # another moment, a changed file, a closed editor: what was read ahead does not belong to them
    assert ahead.take(asset, {}, 0)[2] and ahead.take(asset, {}, 40)[2] is None
    stat = os.stat(asset.canonical_source)
    os.utime(asset.canonical_source, ns=(stat.st_atime_ns, stat.st_mtime_ns+10**9))
    assert ahead.take(asset, {}, 0)[2] is None
    ahead.drop()
    assert ahead.made is None


def test_the_click_uses_the_picture_read_ahead_and_undo_and_redo_find_its_file(studio_masks, monkeypatch):  # noqa: F811
    page, control = studio_masks
    control.set_tool('rect')
    drag(control, (26, 23), (51, 54))
    await_gui(lambda: control.still_ahead.made, lambda: (control.panel.status.text(), control._ahead_wanted, control.still_ahead.wanted))
    monkeypatch.setattr(freeze_frame, 'frame_pixels', lambda *a, **k: (_ for _ in ()).throw(AssertionError('read again')))
    assert control.freeze_selection()
    await_gui(lambda: control.on_still() and control.current(), control.panel.status.text)
    clip, asset = control.target[1:]
    assert clip.timeline_out_ms-clip.timeline_in_ms == 3000 and Path(asset.canonical_source).stat().st_size > 100
    page.undo_stack.undo()
    assert all(a.asset_id != asset.asset_id for a in page.project.media_pool)
    page.undo_stack.redo()
    assert any(a.asset_id == asset.asset_id for a in page.project.media_pool) and Path(asset.canonical_source).is_file()
    page.object_mask_button.setChecked(False)                       # the editor closes: nothing large is kept
    await_gui(lambda: control.still_ahead.made is None, lambda: control._ahead_wanted)
