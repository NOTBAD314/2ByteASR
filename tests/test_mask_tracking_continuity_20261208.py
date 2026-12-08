"""2026-12-08 (user): tracking "stops after a couple of seconds and cannot go on", is too slow, and
the first boxes after opening the tool "do nothing".

What changed, as far as it can be checked without the model: an object the model stops seeing is
hidden (an empty key) and looked for again instead of ending the run; the search gives up after
twenty seconds; 标准 infers every second frame only on fast sources; the worker is told about the
tracking model when it starts; and a selection that is waiting stays on the picture and says why.
The model's own behaviour (cut detection on real footage, speed) is measured on real clips; the
numbers are in docs/exec-plans/active/2026-12-08-mask-tracking-continuity-speed.md.
"""
import os
import sys
import textwrap

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.media import sam2_engine, smart_object_mask as som
from twobyteasr.timeline.object_masks import ObjectMask, Shape
from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui, moving_scene  # noqa: F401  (fixtures)

# Speaks the worker's pipe protocol. ``--away A B``: the object is not seen on steps A..B-1.
STAND_IN = textwrap.dedent(r"""
    import json, sys
    out, source = sys.stdout.buffer, sys.stdin.buffer
    def reply(header, payload=b''):
        out.write(json.dumps(dict(header, bytes=len(payload))).encode() + bytes([10]) + payload); out.flush()
    reply({'ok': True, 'device': ' '.join(sys.argv[1:])})
    first, last = (int(v) for v in sys.argv[sys.argv.index('--away') + 1:][:2]) if '--away' in sys.argv else (0, 0)
    steps = 0
    while True:
        line = source.readline()
        if not line: break
        message = json.loads(line); payload = source.read(message.get('bytes', 0))
        width, height = message.get('width', 0), message.get('height', 0)
        if message['op'] == 'quit': break
        if message['op'] == 'seed':
            held, steps = payload[width * height * 3:], 0; reply({'ok': True})
        elif message['op'] == 'next':
            steps += 1
            if first <= steps < last: reply({'ok': True, 'present': False}, bytes(width * height))
            else: reply({'ok': True, 'present': True}, held)
        else: reply({'ok': True})
""")


class Frames:
    """The same small picture every ``gap`` milliseconds."""
    def __init__(self, count, gap=80):
        self.gap = gap
        self.frames = [som.Frame(index * gap, moving_scene(4)[0]) for index in range(count)]

    def at(self, ms):
        return self.frames[ms // self.gap]

    def walk(self, anchor, direction, low, high, cancel):
        for frame in self.frames[::direction]:
            if low <= frame.ms < high and (frame.ms - anchor) * direction > 0 and not cancel():
                yield frame


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    script = tmp_path / 'stand_in_worker.py'
    script.write_text(STAND_IN, encoding='utf-8')
    engines = []

    def make(*extra):
        engine = sam2_engine.Engine([sys.executable, '-B', str(script), *extra])
        engines.append(engine)
        monkeypatch.setattr(sam2_engine, 'shared', lambda: engine)
        from contextlib import nullcontext
        monkeypatch.setattr(sam2_engine, 'lease', lambda **_: nullcontext())
        return engine
    yield make
    for engine in engines:
        engine.close()


def seeded():
    seed = moving_scene(4)[1] * np.uint8(255)
    return seed, ObjectMask.new(0, Shape.bitmap(seed))


def test_an_object_that_leaves_and_comes_back_is_hidden_while_away_and_followed_again(stand_in):
    seed, mask = seeded()
    stand_in('--away', '3', '6')                       # not seen on the frames at 240, 320 and 400 ms
    result = som.propagate(Frames(12), 0, mask, 'forward', 0, 960)
    assert not result.stops and not result.lost and not result.cancelled
    assert [key.ms for key in result.keys] == [80, 160, 240, 400, 480, 560, 640, 720, 800, 880]
    assert [key.ms for key in result.keys if not key.shape.data] == [240, 400]      # hidden from the first missed frame to the last
    assert result.absences == ((240, 400),) and result.final_ms == 880
    tracked = mask.with_tracked(result.keys, 0)
    size = seed.shape[::-1]
    for stamp, there in ((160, True), (240, False), (320, False), (400, False), (480, True), (880, True)):
        assert bool(np.any(tracked.alpha(stamp, size, styled=False) > 127)) is there, stamp
    # The empty keys are ordinary keys of the project format: they survive saving and loading.
    again = ObjectMask.from_dict(tracked.to_dict())
    assert not np.any(again.alpha(320, size, styled=False) > 127) and np.any(again.alpha(480, size, styled=False) > 127)


def test_one_or_two_missed_frames_are_bridged_without_hiding_anything(stand_in):
    seed, mask = seeded()
    stand_in('--away', '3', '5')
    result = som.propagate(Frames(10), 0, mask, 'forward', 0, 800)
    assert [key.ms for key in result.keys] == [80, 160, 400, 480, 560, 640, 720]
    assert all(key.shape.data for key in result.keys) and not result.absences and not result.stops
    assert np.any(mask.with_tracked(result.keys, 0).alpha(280, seed.shape[::-1], styled=False) > 127)


def test_the_search_for_a_lost_object_gives_up_after_twenty_seconds_and_says_where_to_resume(stand_in):
    seed, mask = seeded()
    stand_in('--away', '3', '999')
    source = Frames(40, gap=1000)                      # forty seconds of material
    walked = []
    walk = source.walk
    source.walk = lambda *args: (walked.append(frame.ms) or frame for frame in walk(*args))
    result = som.propagate(source, 0, mask, 'forward', 0, 40000)
    assert [key.ms for key in result.keys] == [1000, 2000, 3000] and result.keys[-1].shape.data == ''
    assert result.lost == (3000,) and result.final_ms == 3000
    assert len(result.stops) == 1 and '3000 ms 起 20 秒没有再出现' in result.stops[0] and '继续追' in result.stops[0]
    assert 23000 <= max(walked) <= 25000               # it stopped looking; the other fifteen seconds were not read


def test_a_frame_without_an_outline_cannot_start_a_track_and_says_what_to_do(stand_in):
    seed, mask = seeded()
    stand_in('--away', '3', '999')
    source = Frames(10)
    gone = mask.with_tracked(som.propagate(source, 0, mask, 'forward', 0, 800).keys, 0)
    result = som.propagate(source, 480, gone, 'forward', 0, 800)
    assert not result.keys and len(result.stops) == 1 and '没有轮廓' in result.stops[0] and '框选后再追' in result.stops[0]


def test_standard_infers_every_second_frame_only_on_sources_of_48_frames_a_second_and_up():
    assert som.stride(1, 'standard', 17) == 2 and som.stride(1, 'standard', 21) == 2      # 60 and 48 fps
    assert som.stride(1, 'standard', 33) == 1 and som.stride(1, 'standard', 40) == 1      # 30 and 25 fps: every frame
    assert som.stride(1, 'standard', 1) == 1                                              # a frame of unknown length
    assert som.stride(1, 'ultra', 17) == 1 and som.stride(5, 'fast', 17) == 5
    assert som.stride(1, 'standard', 17, use_sam2=False) == 1                             # the local method follows every frame


def test_the_worker_is_told_about_the_tracking_model_when_it_starts(stand_in):
    engine = stand_in()
    engine.light_source = lambda: 'weights-of-the-tracking-model.pt'
    engine.start()
    assert engine.device.endswith('--light weights-of-the-tracking-model.pt')
    engine.close()
    plain = stand_in()
    plain.start()
    assert '--light' not in plain.device


def test_a_small_object_is_tracked_in_a_square_around_it_and_a_large_one_in_the_whole_picture():
    small = np.zeros((1080, 1920), np.uint8)
    small[500:600, 900:960] = 255
    left, top, right, bottom = sam2_engine.Engine._view_box(small, small.shape)
    assert right - left == bottom - top == 250 and left <= 900 and right >= 960 and top <= 500 and bottom >= 600
    corner = np.zeros((1080, 1920), np.uint8)
    corner[1040:1080, 0:30] = 255
    assert sam2_engine.Engine._view_box(corner, corner.shape) == (0, 856, 224, 1080)        # kept inside the picture
    large = np.zeros((1080, 1920), np.uint8)
    large[200:700, 600:900] = 255
    assert sam2_engine.Engine._view_box(large, large.shape) is None
    assert sam2_engine.Engine._view_box(np.zeros((1080, 1920), np.uint8), (1080, 1920)) is None


def test_a_hard_cut_is_told_from_movement_within_a_shot():
    engine = sam2_engine.Engine(['unused'])
    rows, cols = np.mgrid[:360, :640]
    shot = np.stack(((rows * 2 + cols) % 256, (cols * 3) % 256, (rows + cols) % 256), 2).astype(np.uint8)
    moved = np.roll(shot, 3, axis=1)                   # the camera pans a little
    other = np.stack(((cols // 40 % 2) * 255, (rows // 40 % 2) * 255, np.zeros_like(rows)), 2).astype(np.uint8)
    assert engine._cuts([shot, moved, other, other, shot]) == [False, False, True, False, True]


def test_a_box_drawn_while_the_model_loads_stays_on_the_picture_and_says_it_will_be_used(studio_masks, monkeypatch):
    page, control = studio_masks
    canvas = control.canvas
    assert control.wait_note() is None and not control.selection_waiting()
    monkeypatch.setattr(control, 'model_selects', lambda: True)
    loaded = [False]
    monkeypatch.setattr(control, 'engine_loaded', lambda: loaded[0])
    canvas.box = (.25, .25, .75, .75)
    control.seg_job = ('a selection in flight',)
    control._watch_wait()
    assert control.selection_waiting() and control._wait_timer.isActive()
    note = control.wait_note()
    assert note.startswith('正在载入 SAM 2.1 模型 · 已等 ') and note.endswith('载入后自动选取，不用重画')
    control.paint_layers()
    from twobyteasr.studio.object_mask_ui import GUIDE_SLOT
    raster = control.rasters[GUIDE_SLOT]
    local, matrix = control.mapping()
    ratio = raster.devicePixelRatio()
    edge = matrix.map(local.topLeft() + type(local.topLeft())(.5 * local.width(), .25 * local.height()))
    band = [raster.pixelColor(int(edge.x() * ratio) + dx, int(edge.y() * ratio) + dy).alpha()
            for dx in range(-6, 7) for dy in range(-3, 4)]
    assert max(band) == 255                            # the top edge of the waiting box is drawn
    loaded[0] = True                                   # the model is in: the short wait for its answer says nothing at first
    assert control.wait_note() == ''
    control._wait_since -= 1
    assert control.wait_note() == '正在选取…'
    control.seg_job = None
    assert control.wait_note() is None
    control._wait_tick()
    assert not control._wait_timer.isActive() and control._wait_since is None
    # Waiting for the paused frame is said the same way.
    canvas.waiting_box = True
    assert control.wait_note() == '正在读取这一帧 · 已记下，读到后自动选取'
    canvas.clear_draft()
    assert control.wait_note() is None


def test_the_precision_choice_says_what_standard_does_on_fast_sources(studio_masks):
    page, control = studio_masks
    bar = control.panel.step_bar
    assert '48 帧以上的素材隔一帧推理' in bar.toolTip() and '超精固定使用 Base+，每一帧都推理' in bar.toolTip()
    assert [control.panel.step_box.itemText(index) for index in range(3)] == ['超精 · Base+ 逐帧', '标准 · 轻模型', '极速 · 轮廓插值']
