"""2026-12-04 (user): object mask selection, display, default use and tracking speed.

1. while editing, the selection is laid over the picture in translucent red / blue;
2. a new mask is a selection only (use 'none'): nothing is blurred until a use is picked;
3. SAM 2.1 masks keep every part of the object, a new box drops old points, and the worker
   reuses a picture's encoded features;
4. tracking writes a key every N frames and no longer waits for the window on each frame;
5. the SAM 2.1 process survives closing a project and is loaded ahead of the first selection;
6. 「抠出到新轨道」 starts under the captions, says what happened and can be shown alone.
"""
from collections import OrderedDict
from contextlib import nullcontext
from dataclasses import replace
import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.media import sam2_engine, smart_object_mask as som
from twobyteasr.timeline.object_masks import EFFECT_KEY, Key, ObjectMask, Shape
from .test_sam2_object_masks import stand_in
from .test_w2e_object_mask_and_tracking import (Sequence, await_gui, drag, iou, movie, moving_scene,
                                                on_canvas, studio_masks)


# ---------------------------------------------------------------- 2. use 'none'
def test_a_new_mask_is_a_selection_only_and_old_projects_keep_their_use():
    from PySide6.QtGui import QColor, QImage
    from twobyteasr.exports.video_export import _without_unused_masks
    from twobyteasr.playback.masked_picture import masked_picture
    mask = ObjectMask.new(0, Shape.box('rect', (.2, .2, .8, .8)), 1000)
    assert mask.use == 'none' and not mask.edits_picture and not mask.shields_text
    assert ObjectMask.from_dict(mask.to_dict()) == mask
    image = QImage(80, 40, QImage.Format_ARGB32)
    image.fill(QColor(30, 120, 220))
    assert masked_picture(image, [mask], 10) is image                       # not one pixel is touched
    blurred = masked_picture(image, [replace(mask, use='cover')], 10)
    assert blurred.pixelColor(40, 20) == QColor('black') and blurred.pixelColor(2, 2) == QColor(30, 120, 220)
    # A project saved before today has 'mosaic' written in it and still means it.
    legacy = dict(mask.to_dict(), use='mosaic')
    assert ObjectMask.from_dict(legacy).use == 'mosaic' and ObjectMask.from_dict(legacy).edits_picture
    assert replace(mask, use='foreground').shields_text and not replace(mask, use='foreground').edits_picture
    # The export never sees a selection without a use; other masks and effects are left as they are.
    used = replace(ObjectMask.new(0, Shape.box('rect', (0, 0, .5, .5)), 1000), use='grade').to_dict()
    tracks = [dict(clips=[dict(effects={EFFECT_KEY: [mask.to_dict()], 'blendMode': 'screen'}),
                          dict(effects={EFFECT_KEY: [mask.to_dict(), used]}), dict(effects={})])]
    clips = _without_unused_masks(tracks)[0]['clips']
    assert clips[0]['effects'] == {'blendMode': 'screen'} and clips[1]['effects'] == {EFFECT_KEY: [used]}


# ---------------------------------------------------------------- 3. SAM 2.1 masks
def test_a_model_mask_keeps_wings_fills_pinholes_and_does_not_move_its_edge():
    plane = np.zeros((120, 200), np.uint8)
    plane[30:90, 40:120] = 255                    # the body
    plane[20:40, 140:170] = 255                   # a wing the model returned as its own island
    plane[50:54, 60:64] = 0                       # a pinhole inside the body
    plane[60:75, 80:100] = 0                      # a real opening in the object
    plane[5:7, 5:8] = 255                         # a 6-pixel speck
    box = (36, 16, 174, 94)
    expected = plane > 0
    expected[50:54, 60:64] = True
    expected[5:7, 5:8] = False
    cleaned = som.clean_model_alpha(plane, [], box)
    assert np.array_equal(cleaned > 127, expected)            # wing kept, pinhole closed, opening kept, speck gone
    assert cleaned[30, 150] > 200 and cleaned[67, 90] == 0 and cleaned[6, 6] == 0
    # The older cleaning, kept for the colour method, is what dropped the wing.
    assert som.clean_alpha(plane, [], box)[30, 150] == 0
    # A box drawn a few pixels differently selects the same thing.
    assert np.array_equal(som.clean_model_alpha(plane, [], (42, 20, 180, 98)) > 127, expected)
    # A negative point inside a hole means the hole is wanted.
    assert som.clean_model_alpha(plane, [(61, 51, False)], box)[52, 62] < 64
    # Something the model lit up far outside the box is not this selection, unless it was clicked.
    stray = plane.copy()
    stray[100:112, 2:22] = 255
    assert som.clean_model_alpha(stray, [], box)[105, 10] == 0
    assert som.clean_model_alpha(stray, [(10, 105, True)], box)[105, 10] > 200
    assert not som.clean_model_alpha(np.zeros((40, 60), np.uint8), [], None).any()


def test_the_model_answer_reaches_the_project_with_all_its_islands(stand_in, monkeypatch):
    engine = stand_in()
    body = np.zeros((90, 160), np.uint8)
    body[20:70, 40:100] = 255
    body[25:40, 110:130] = 255                    # second island
    monkeypatch.setattr(engine, 'segment', lambda image, points, box: body)
    result = som.Segmenter().segment(np.zeros((90, 160, 3), np.uint8), [], (36, 16, 134, 74))
    assert result.backend == 'SAM 2.1' and np.array_equal(result.alpha > 127, body > 0)


def test_the_worker_encodes_a_picture_once_and_every_request_starts_clean():
    script = Path(sam2_engine.__file__).resolve().parents[2] / 'scripts' / 'sam2_mask_worker.py'
    spec = importlib.util.spec_from_file_location('sam2_mask_worker_under_test', script)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    encoded, prompts = [], []

    class Predictor:
        device = 'test'

        def _get_image_feature(self, state, frame_idx, batch_size):
            if frame_idx not in state['cached_features']:          # what SAM 2's own _get_image_feature does
                encoded.append(state['images'][frame_idx])
                state['cached_features'] = {frame_idx: (state['images'][frame_idx][None], 'features')}

        def add_new_points_or_box(self, state, frame_idx, obj_id, clear_old_points, **prompt):
            assert not state['point_inputs_per_obj'] and not state['temp_output_dict_per_obj']
            self._get_image_feature(state, frame_idx, 1)
            state['point_inputs_per_obj'][0] = prompt
            prompts.append(prompt)
            return None, None, 'logits'

    from types import SimpleNamespace
    masks = object.__new__(worker.Masks)
    event = lambda **kwargs: SimpleNamespace(record=lambda: None, synchronize=lambda: None, elapsed_time=lambda other: 1.)
    masks.torch = SimpleNamespace(cuda=SimpleNamespace(Event=event))
    masks.predictor, masks.state, masks.index, masks.still, masks.cached = Predictor(), None, 0, None, False
    masks.kept, masks.keep_stills = OrderedDict(), 3                   # the last few pictures stay encoded (2026-12-23)
    masks._run = lambda: (nullcontext(), nullcontext())
    masks.full_side = 1024
    masks._set_side = lambda side: None
    masks._image = lambda rgb, width, height, guided: (np.frombuffer(rgb, np.uint8).copy(), 'guide')
    masks._guided_alpha = lambda logits, guide: logits
    masks._bytes = lambda logits: b'mask'
    first, second = bytes(4 * 3 * 3), bytes([7]) * (4 * 3 * 3)
    masks._segment(first, 4, 3, (), None, prepare=True)
    assert not masks.cached and len(encoded) == 1 and not prompts
    assert masks.segment(first, 4, 3, [], [0, 0, 2, 2]) == b'mask' and masks.cached
    masks.segment(first, 4, 3, [[1, 1, True]], [0, 0, 3, 2])          # the box nudged, a point added
    assert masks.cached and len(encoded) == 1 and len(prompts) == 2
    masks.segment(second, 4, 3, [], [0, 0, 2, 2])                      # another frame: encoded again
    assert not masks.cached and len(encoded) == 2
    masks.segment(first, 3, 4, [], [0, 0, 2, 2])                       # same bytes, another size: not the same picture
    assert not masks.cached and len(encoded) == 3
    masks.segment(first, 4, 3, [], [0, 0, 2, 2])                       # back to a frame seen a moment ago: still encoded
    assert masks.cached and len(encoded) == 3 and np.array_equal(masks.still[1][0][0], encoded[0])
    masks.segment(bytes([9]) * (4 * 3 * 3), 4, 3, [], [0, 0, 2, 2])    # a fourth picture: the one unused longest goes
    assert not masks.cached and len(encoded) == 4 and len(masks.kept) == 3
    masks.segment(second, 4, 3, [], [0, 0, 2, 2])
    assert not masks.cached and len(encoded) == 5


# ---------------------------------------------------------------- 4. tracking every N frames
def test_tracking_writes_a_key_every_n_frames_plus_the_last_and_hand_made_ones(stand_in):
    source = Sequence()
    seed = moving_scene(0)[1] * np.uint8(255)
    mask = ObjectMask.new(0, Shape.bitmap(seed))
    engine = stand_in()
    asked = []
    ask = engine.next
    engine.next = lambda rgb: (asked.append(1), ask(rgb))[1]
    every = som.propagate(source, 0, mask, 'forward', 0, 800)
    assert [key.ms for key in every.keys] == list(range(80, 800, 80)) and len(asked) == 9     # the default is every frame
    del asked[:]
    third = som.propagate(source, 0, mask, 'forward', 0, 800, step=3)
    assert [key.ms for key in third.keys] == [240, 480, 720] and len(asked) == 3              # the model saw 3 frames, not 9
    assert third.backend == 'SAM 2.1' and not third.lost
    fifth = som.propagate(source, 0, mask, 'forward', 0, 800, step=5)
    assert [key.ms for key in fifth.keys] == [80, 480, 720]                                   # adaptive draft seeds early and always includes the end
    # Both ways from the middle: each direction counts from the anchor and ends on its boundary frame.
    middle = ObjectMask.new(320, Shape.bitmap(moving_scene(4)[1] * np.uint8(255)))
    both = som.propagate(source, 320, middle, 'both', 0, 800, step=3)
    assert [key.ms for key in both.keys] == [0, 80, 560, 720]
    # A hand-made key between samples is always visited (it re-seeds the tracker) and never replaced.
    fixed = Key(160, Shape.bitmap(moving_scene(2)[1] * np.uint8(255)))
    seeded = []
    seed_engine = engine.seed
    engine.seed = lambda rgb, alpha, **kw: (seeded.append(1), seed_engine(rgb, alpha, **kw))[1]
    manual = som.propagate(source, 0, mask.with_keys([fixed]), 'forward', 0, 800, step=3)
    assert [key.ms for key in manual.keys] == [240, 480, 720] and len(seeded) == 2            # the anchor and the hand-made key
    # Paused part-way: what was written so far is kept.
    seen = []
    stopped = som.propagate(source, 0, mask, 'forward', 0, 800, step=3, cancel=lambda: len(seen) >= 1,
                            progress=lambda count, ms: seen.append(ms))
    assert stopped.cancelled and [key.ms for key in stopped.keys] == [240]


def test_the_local_method_still_follows_every_frame_and_the_frames_between_keys_are_interpolated():
    source = Sequence()
    mask = ObjectMask.new(0, Shape.bitmap(moving_scene(0)[1] * np.uint8(255)))
    sparse = som.propagate(source, 0, mask, 'forward', 0, 800, step=3, use_sam2=False)
    assert sparse.backend == 'local' and [key.ms for key in sparse.keys] == [240, 480, 720] and not sparse.lost
    tracked = mask.with_tracked(sparse.keys, 0)
    for index in range(1, 10):                       # keyed frames and the ones between them
        assert iou(tracked.alpha(index * 80, (144, 88), ignore_range=True), moving_scene(index)[1]) > .8, index
    # Tracking again with another step replaces the earlier run's keys instead of mixing with them...
    dense = mask.with_tracked(som.propagate(source, 0, mask, 'forward', 0, 800, use_sam2=False).keys, 0)
    assert len(dense.keys) == 10
    again = dense.with_tracked(sparse.keys, 0)
    assert [key.ms for key in again.keys] == [0, 240, 480, 720]
    # ...but never a hand-made key, and never keys outside the stretch that was tracked.
    hand = dense.with_keys([Key(160, dense.keys[2].shape)])
    part = hand.with_tracked([key for key in sparse.keys if key.ms <= 480], 0)
    assert [key.ms for key in part.keys] == [0, 160, 240, 480, 560, 640, 720]
    assert next(key for key in part.keys if key.ms == 160).manual
    assert mask.with_tracked((), 0) is mask


# ---------------------------------------------------------------- 5. the SAM 2.1 process
def test_the_engine_is_kept_for_half_an_hour_can_be_loaded_ahead_and_released(stand_in, monkeypatch):
    assert sam2_engine.IDLE_SECONDS == 1800
    engine = stand_in()
    assert not engine.ready and not sam2_engine.loaded()
    assert sam2_engine.warm() and engine.ready and engine.device == 'stand-in'       # loaded before any selection
    process = engine.process
    monkeypatch.setattr(sam2_engine, '_engine', engine)
    assert sam2_engine.loaded()
    image = np.zeros((40, 60, 3), np.uint8)
    engine.segment(image, [], (10, 10, 30, 30))
    assert engine.process is process                                                 # the selection used the warm process
    assert engine._reaper is not None and engine._reaper.interval == 1800
    sam2_engine.shutdown()                                                           # 「释放显存」
    assert not sam2_engine.loaded() and not engine.ready and process.poll() is not None
    with pytest.raises(sam2_engine.EngineError):
        engine.prepare(image)  # a late task cannot resurrect the retired process
    assert engine.process is None
    # A machine that cannot run it is found out by the warm-up too, quietly.
    refused = stand_in('--refuse')
    assert sam2_engine.warm() is False and sam2_engine._refused == 'no-gpu' and refused.process is None
    monkeypatch.setattr(sam2_engine, '_refused', '')
    monkeypatch.setattr(sam2_engine, 'shared', lambda: None)
    assert sam2_engine.warm() is False


def test_closing_a_project_leaves_the_engine_and_the_mask_page_warms_and_releases_it(studio_masks, monkeypatch):
    from twobyteasr.studio import object_mask_ui as mask_ui
    page, control = studio_masks
    state = dict(status='ready', loaded=False)
    calls = []
    monkeypatch.setattr(sam2_engine, 'status', lambda: state['status'])
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: state['loaded'])
    monkeypatch.setattr(sam2_engine, 'preheat_block', lambda observe, stage: ('', '') if state['status'] == 'ready' else ('missing', ''))
    monkeypatch.setattr(sam2_engine, 'prewarm', lambda urgent=False, gentle=None: (calls.append('warm'), state.update(loaded=True))[0] is None)
    monkeypatch.setattr(sam2_engine, 'shutdown', lambda: (calls.append('shutdown'), state.update(loaded=False))[0])
    assert mask_ui._quit_hooked                              # it goes with the application, not with the project
    unload = control.panel.controls['unload']
    assert unload.isHidden()
    control._model_checked = (0., False)
    page.object_mask_button.click()                          # leave the mask page ...
    page.object_mask_button.click()                          # ... and come back: SAM 2.1 starts loading by itself
    # 「释放显存」 sits in 更多设置 (folded) since the 2026-12-04 panel: it is offered, not necessarily on screen.
    await_gui(lambda: calls == ['warm'] and not control._warming and not unload.isHidden(), lambda: calls)
    for _ in range(3):                                       # back and forth: it is loaded, nothing is started again
        page.object_mask_button.click()
        page.object_mask_button.click()
    await_gui(lambda: not control._warming)
    assert calls == ['warm'] and control.model_selects()
    unload.click()
    await_gui(lambda: calls == ['warm', 'shutdown'] and unload.isHidden(), lambda: (calls, control.panel.status.text()))
    assert '已释放' in control.panel.status.text()
    del calls[:]
    state['status'] = 'no-model'                             # without the weights nothing is started
    control._model_checked = (0., False)
    page.object_mask_button.click()
    page.object_mask_button.click()
    await_gui(lambda: control.frame is not None)
    assert calls == []
    page.close_page()                                        # switching project / going home
    assert calls == []


# ---------------------------------------------------------------- 1, 2, 3. the panel and the canvas
def test_selection_shows_in_translucent_colour_and_nothing_is_applied_until_a_use_is_picked(studio_masks):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio.object_mask_ui import GUIDE_SLOT, TINTS, USES
    page, control = studio_masks
    buttons = control.panel.controls
    scene = page.video_compositor
    assert control.defaults['use'] == 'none' and not any(buttons[use].isChecked() for use in USES)
    control.set_tool('rect')                    # the default tool is AI 框选 since 2026-12-04
    drag(control, (30, 20), (90, 60))
    mask = control.current()
    assert mask.use == 'none' and '只是选区' in control.panel.status.text()
    assert not any(buttons[use].isChecked() for use in USES)
    layers = page._multitrack_preview_layers(0)
    assert not scene._picture(layers)                        # the picture is left alone

    inside, outside = on_canvas(control, 60, 40), on_canvas(control, 120, 75)

    def guide(point):
        await_gui(lambda: not control.preview_timer.isActive() and not control._outlines_busy and GUIDE_SLOT in control.rasters)
        return control.rasters[GUIDE_SLOT].pixelColor(point)

    colour = guide(inside)
    assert buttons['tint_red'].isChecked() and not buttons['tint_blue'].isChecked()
    assert 85 <= colour.alpha() <= 105 and colour.red() > 230 and colour.blue() < 130     # rgba(255, 68, 96, 95)
    assert guide(outside).alpha() == 0
    buttons['tint_blue'].click()
    colour = guide(inside)
    assert control.tint == 'blue' and buttons['tint_blue'].isChecked() and not buttons['tint_red'].isChecked()
    assert 85 <= colour.alpha() <= 105 and colour.blue() > 230 and colour.red() < 100     # rgba(64, 156, 255, 95)
    edge = control.rasters[GUIDE_SLOT].pixelColor(on_canvas(control, 30, 40))
    assert edge.alpha() > 200                                # the outline is drawn solid on top
    buttons['tint_blue'].click()                             # pressed again: outline only
    assert control.tint is None and guide(inside).alpha() == 0
    buttons['tint_red'].click()
    assert guide(inside).red() > 230

    # A use takes effect when it is clicked, and comes off when clicked again.
    undo = page.undo_stack.index()
    buttons['mosaic'].click()
    assert control.current().use == 'mosaic' and buttons['mosaic'].isChecked() and page.undo_stack.index() == undo + 1
    assert scene._picture(page._multitrack_preview_layers(0)) and '打码' in control.panel.status.text()
    buttons['grade'].click()
    assert control.current().use == 'grade' and buttons['grade'].isChecked() and not buttons['mosaic'].isChecked()
    buttons['grade'].click()
    assert control.current().use == 'none' and not any(buttons[use].isChecked() for use in USES)
    assert not scene._picture(page._multitrack_preview_layers(0))
    QTest.keyClick(control.canvas, Qt.Key_Z, Qt.ControlModifier)
    assert control.current().use == 'grade' and buttons['grade'].isChecked()

    # Playing, or leaving the mask page, takes the highlight away and leaves the effect.
    control.sync(control.layers, int(page.timeline.playhead_ms), False)
    control.paint_layers()
    assert GUIDE_SLOT not in control.rasters
    control.refresh()
    # With a use in force only the outline is drawn, so the effect can be seen (2026-12-04 panel).
    assert guide(inside).alpha() > 80 and guide(on_canvas(control, 30, 40)).alpha() > 200
    page.object_mask_button.click()
    await_gui(lambda: GUIDE_SLOT not in control.rasters)
    assert set(TINTS) == {'red', 'blue'}


def test_with_the_model_a_drag_shows_only_the_box_and_a_new_box_forgets_old_points(studio_masks, monkeypatch):
    from PySide6.QtTest import QTest
    page, control = studio_masks
    control.panel.controls['box'].click()
    control.canvas.points[:] = [(.3, .4, 1), (.8, .7, 0)]    # left from an earlier selection
    monkeypatch.setattr(control, 'model_selects', lambda: True)

    def dragging():
        QTest.qWait(90)                                      # longer than the old 32 ms preview timer
        assert control.canvas.draft_alpha is None and not control.canvas.drag_timer.isActive()
        assert control.canvas.start and control.canvas.end   # the box itself is still drawn

    initial = page.undo_stack.index()
    drag(control, (20, 15), (70, 60), dragging)
    assert control.canvas.points == [] and control.canvas.box is not None
    await_gui(lambda: control.seg_job is None and page.undo_stack.index() == initial + 1, control.panel.status.text)
    assert control.current().use == 'none'


def test_studio_tracks_every_frame_without_seeking_on_each_one(studio_masks, monkeypatch):
    page, control = studio_masks
    controls = control.panel.controls
    assert control.track_step == 1 and control.panel.step_box.currentData() == 'standard'
    assert [control.panel.step_box.itemData(index) for index in range(control.panel.step_box.count())] == [1, 'standard', 5]
    control.commit_shape(Shape.bitmap(moving_scene(0)[1].astype('uint8') * 255))
    seeks = []
    seek = page._seek
    monkeypatch.setattr(page, '_seek', lambda *args, **kwargs: (seeks.append(args), seek(*args, **kwargs))[1])
    start = page.undo_stack.index()
    controls['forward'].click()
    assert control.track_timer.isActive()
    await_gui(lambda: control.tracking is None, control.panel.status.text, seconds=40)
    tracked = control.current()
    assert [(key.ms, key.manual) for key in tracked.keys] == [(i*100, i==0) for i in range(9)]
    assert len(seeks) == 1 and not control.track_timer.isActive()           # one seek, when tracking ends
    assert page.undo_stack.index() == start + 1 and page.timeline.playhead_ms == 800
    status = control.panel.status.text()
    assert status.startswith('追踪完成：已追踪 0.8 秒（8 个轮廓关键帧，用时 ') and status.endswith(' 倍速） · 基础追踪')   # 2026-12-08: the speed is said
    assert control.panel.track_range == '00:00.0–00:00.8' and '00:00.0–00:00.8' in control.panel.track_bar.toolTip()   # 2026-12-08 draft C: the bar says it
    assert '轮廓 9 个' in control.panel.keys_summary.text() and control.track_span[:2] == (0, 800)
    for index in range(1, 9):                                               # the frames between keys follow too
        assert iou(tracked.alpha(index * 100, (144, 88)), moving_scene(index)[1]) > .8, index
    control.panel.step_box.setCurrentIndex(control.panel.step_box.findData(5))
    assert control.track_step == 5


# ---------------------------------------------------------------- 6. cut out to a new track
def test_cut_out_starts_under_the_captions_says_so_and_can_be_shown_alone(studio_masks):
    page, control = studio_masks
    controls = control.panel.controls
    scene = page.video_compositor
    assert controls['solo_cutout'].isHidden()
    control.set_tool('rect')                    # the default tool is AI 框选 since 2026-12-04
    drag(control, (22, 22), (56, 48))
    source = control.target[1]
    controls['extract'].click()
    from PySide6.QtWidgets import QMessageBox
    dialog = control.panel.findChild(QMessageBox)
    assert dialog is None
    await_gui(lambda: len(page.project.video_tracks) == 2, lambda: control.panel.status.text())
    track = page.project.video_tracks[1]
    clip = track.clips[0]
    cutout = ObjectMask.from_dict(clip.effects[EFFECT_KEY][0])
    assert cutout.use == 'cutout' and not cutout.above_text and not cutout.shields_text
    assert '透明静态图片' in control.panel.status.text()
    assert clip.asset_id != source.asset_id and clip.timeline_out_ms == 3000       # not the one frame it came from (2026-12-23)
    # Mask editing stays open on the new layer (selecting a clip used to leave for its 变换 page).
    assert page.object_mask_button.isChecked() and control.panel.isVisible()
    await_gui(lambda: control.target is not None and control.target[1].id == clip.id and control.current() is not None,
              lambda: (control.target and control.target[1].id, control.selected))
    assert control.current().id == cutout.id
    solo = controls['solo_cutout']
    assert solo.isVisible() and not solo.isChecked() and not controls['above_text'].isChecked()
    layers = page._multitrack_preview_layers(0)
    assert {layer['clip_id'] for layer in layers} == {source.id, clip.id}
    assert scene.solo_clip is None and len(scene._without_hidden(layers)) == 2
    solo.click()
    assert scene.solo_clip == clip.id and solo.isChecked()
    assert [layer['clip_id'] for layer in scene._without_hidden(layers)] == [clip.id]      # the original track is not drawn
    assert [layer['clip_id'] for layer in control.layers] == [clip.id]
    from twobyteasr.exports.video_export import capture_video_graph
    graph = capture_video_graph(page.project)                # preview only: the project and the export are whole
    assert len(graph['video_tracks']) == 2 and all(track['enabled'] for track in graph['video_tracks'])
    solo.click()
    assert scene.solo_clip is None and not solo.isChecked()
    assert len(scene._without_hidden(layers)) == 2
    solo.click()
    assert scene.solo_clip == clip.id
    page.object_mask_button.click()                          # leaving the mask page ends it
    assert scene.solo_clip is None


# ---------------------------------------------------------------- a chosen use shows while paused
def test_the_first_composed_picture_is_not_cancelled_by_removing_the_empty_handles():
    """Paused, a mask that starts to change the picture makes the compositor publish one picture.
    The same pass used to take the (empty) transform handles away afterwards; taking a video overlay
    away starts a new publication epoch, so the picture just queued was thrown away by the
    publisher thread and the chosen use stayed invisible until something repainted."""
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.playback.studio_mpv import VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    app = QApplication.instance() or QApplication([])

    class Owner(QWidget):                     # the Studio video canvas, as far as publishing goes
        epoch = 0

        def __init__(self):
            super().__init__()
            self.queued, self.removed = [], []

        def publish_compositor_overlay(self, slot, image, rect, **_options):
            self.queued.append((int(slot), self.epoch))
            return True

        def remove_compositor_overlay(self, slot, **_options):
            self.removed.append(int(slot))
            self.epoch += 1                   # pictures queued before this are no longer valid
            return True

    owner = Owner()
    scene = VideoCompositionScene(owner)
    try:
        owner.resize(320, 180)
        scene.setGeometry(0, 0, 320, 180)
        owner.show()
        scene.show()
        app.processEvents()
        picture = QImage(320, 180, QImage.Format_ARGB32_Premultiplied)
        picture.fill(0xff336699)
        # Handles were shown before. (2026-12-06: a slot that never held a picture is no longer
        # asked to be removed, so there has to be something to take away.)
        scene._native_frames = (picture, picture)
        scene._publish_native_frames()
        owner.queued.clear(), owner.removed.clear()
        scene._published_handles_signature = None          # as after the scene was hidden
        scene._native_frames = (picture, QImage())         # a picture, and no handles to show
        scene._publish_native_frames()
        assert owner.removed == [VIDEO_TRANSFORM_OVERLAY_ID]
        assert owner.queued == [(VIDEO_OVERLAY_ID, owner.epoch)]    # still valid when the pass ends
        scene._native_frames = (picture, QImage())         # unchanged handles are left alone
        scene._publish_native_frames()
        assert owner.removed == [VIDEO_TRANSFORM_OVERLAY_ID] and owner.queued[-1] == (VIDEO_OVERLAY_ID, owner.epoch)
    finally:
        owner.close()
        owner.deleteLater()
        app.processEvents()


def test_prewarm_skips_pressure_and_missing_telemetry(monkeypatch):
    from twobyteasr.system import memory_budget
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'ready')
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: False)
    monkeypatch.setattr(memory_budget, 'memory_status', lambda: dict(available=12*1024**3))
    gpu = dict(free_vram_bytes=8*1024**3, gpu_percent=12, encoder_percent=0, decoder_percent=0)
    assert sam2_engine.can_prewarm(lambda: gpu)
    for observation in ({}, dict(gpu, encoder_percent=45), dict(gpu, free_vram_bytes=512*1024**2)):
        assert not sam2_engine.can_prewarm(lambda: observation)
    # 2026-12-23: encoding the frame on screen no longer asks these questions (the next box encodes that
    # frame anyway); and what a busy card puts off now has an end, see test_sam2_preheat_20261223.
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: True)
    assert not sam2_engine.can_prewarm(lambda: gpu)


def test_prepare_does_not_commit_and_rejects_obsolete_frame(studio_masks, monkeypatch):
    page, c = studio_masks
    requests = []
    monkeypatch.setattr(sam2_engine, 'loaded', lambda: True)
    monkeypatch.setattr(c, '_work', lambda kind, token, fn: requests.append((kind, token)) if kind == 'prepare' else None)
    initial = page.undo_stack.index()
    for _ in range(8):
        c._schedule_prepare()
    assert c._prepare_timer.isActive() and not requests
    await_gui(lambda: requests)
    kind, stale = requests.pop()
    c._cancel_prepare()
    assert stale[-1].is_set()
    c._receive(kind, stale, True, '')
    assert c._prepared_frame is None
    await_gui(lambda: requests)
    kind, current = requests.pop()
    c._receive(kind, current, True, '')
    assert c._prepared_frame == (c.target_token, id(c.frame))
    c._schedule_prepare()
    assert not c._prepare_timer.isActive() and page.undo_stack.index() == initial
    c.set_warm_policy('demand')
    c._schedule_prepare()
    assert not c._prepare_timer.isActive()


def test_sam_does_not_scan_onnx_on_success(monkeypatch):
    monkeypatch.setattr(som, 'discover_models', lambda roots: pytest.fail('unexpected file scan'))
    monkeypatch.setattr(som, '_sam2_segment', lambda *a: (np.full((4, 3), 255, np.uint8), ''))
    assert som.Segmenter().segment(np.zeros((4, 3, 3), np.uint8), box=(0,0,3,4)).backend == sam2_engine.LABEL


def test_fixed_mask_stays_on_original_and_range_tracks_source(studio_masks):
    page, control = studio_masks
    control.set_tool('rect')
    drag(control, (22,22), (56,48))
    index = page.undo_stack.index()
    control.canvas.dock.buttons['fixed'].click()
    fixed = control.current()
    assert fixed.use == 'cutout' and len(fixed.keys) == 1 and fixed.active_at(899)
    assert control.tracking is None and len(page.project.video_tracks) == 1
    assert control.scene.solo_clip is None
    control.set_range('end_ms', 500)
    assert control.track_bounds(control.current()) == (0,500)
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page.undo_stack.index() == index and control.current().use == 'none'


def test_source_range_is_mapped_when_extracting_tracked_clip(tmp_path):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.timeline.object_masks import extract_command, Key
    project = SubtitleProject(media=StudioMedia(str(tmp_path/'movie.mkv'), duration_ms=1800000))
    project.validate()
    track = project.video_tracks[0]
    source = track.clips[0]
    source.source_in_ms, source.playback_rate = 400, 2.
    source.timeline_in_ms, source.timeline_out_ms = 1500, 901300
    shape = Shape.box('rect', (.2,.2,.5,.5))
    matte = ObjectMask.new(800, shape, 1600).with_keys([Key(1500, shape, False)])
    source.effects[EFFECT_KEY] = [matte.to_dict()]
    cmd, lane, key = extract_command(project, track.id, source.id, matte.id)
    cmd.redo()
    layer = project.video_tracks[1].clips[0]
    assert (layer.id, layer.timeline_in_ms, layer.timeline_out_ms) == (key, 1700, 2100)
    assert (layer.source_in_ms, layer.source_out_ms) == (800,1600)
    cmd.undo()
    assert len(project.video_tracks) == 1 and source.effects[EFFECT_KEY]

    project.media_pool[0].video_metadata['fps'] = 10
    source.effects[EFFECT_KEY] = [replace(matte, range_locked=True, start_ms=400, end_ms=1800000).to_dict()]
    cmd, _, _ = extract_command(project, track.id, source.id, matte.id)
    cmd.redo()
    layer = project.video_tracks[1].clips[0]
    assert (layer.source_in_ms, layer.source_out_ms) == (800,1600)
