"""Main-track keyframe motion applied by mpv itself, one video frame at a time (2026-12-09).

User: a keyframed video still moved 一卡一卡 during playback. The main-track picture is
mpv's own; its keyframed position and scale reached mpv from the GUI thread's 16 ms
playhead tick as four separate IPC commands, so the values landed at arbitrary moments
between video frames (and every GUI stall froze the motion, then jumped it).

Now, while playing, the GUI samples the clip's keyframes once for the next few seconds at
the clip's own frame times (``bake``) and hands the table to a small Lua script inside mpv
(``LUA``). Whenever mpv moves to a new frame (``time-pos``) the script sets the values that
changed for that frame's time, so the motion no longer depends on the GUI thread being free.
Paused, scrubbing or editing, the GUI posts the exact value as before.

Measured with mpv's GPU output (2026-12-09): mpv has usually drawn the new frame before the
script hears of it, so about two frames in three get their value one frame late (never
more); with ``--vo=null`` none are late. Exact alignment would need the value inside mpv's
render pass (a user shader reading the frame's PTS), not a property set.

The table is only used for motion mpv can show by itself: position and scale keys, no
rotation, no opacity (``steady``). That is decided from the keys, not from the value of the
moment, so a clip does not switch between mpv and the compositor in the middle of a move.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

SCRIPT_NAME = 'twobyteasr_motion'
WINDOW_MS = 6000          # how far ahead one table reaches
REFRESH_MS = 2000         # a new table is sent this long before the old one runs out
STEADY_FIELDS = frozenset({'position_x', 'position_y', 'scale_x', 'scale_y'})
STEADY_GROUPS = frozenset({'position', 'scale'})

LUA = r'''-- 2ByteASR: main-track keyframe motion, set on every video frame (twobyteasr/playback/mpv_motion.py)
local utils = require 'mp.utils'
local motion = nil
local last = nil
local names = {'video-scale-x', 'video-scale-y', 'video-pan-x', 'video-pan-y'}

local function apply(seconds)
    if motion == nil or seconds == nil then return end
    local i = (seconds * 1000 - motion.t0) / motion.dt
    if i < -1 or i > motion.n then return end
    if i < 0 then i = 0 end
    if i > motion.n - 1 then i = motion.n - 1 end
    local a = math.floor(i)
    local b = math.min(a + 1, motion.n - 1)
    local f = i - a
    local s = motion.s
    local values = {}
    local same = last ~= nil
    for k = 1, 4 do
        local x = s[a * 4 + k]
        local y = s[b * 4 + k]
        values[k] = x + (y - x) * f
        if same and math.abs(values[k] - last[k]) > 1e-7 then same = false end
    end
    if same then return end
    -- Only what changed: each set waits on mpv's core, and a late set shows on the next frame.
    for k = 1, 4 do
        if last == nil or math.abs(values[k] - last[k]) > 1e-7 then mp.set_property_number(names[k], values[k]) end
    end
    last = values
end

mp.register_script_message('table', function(payload)
    local data = utils.parse_json(payload)
    if type(data) ~= 'table' or type(data.s) ~= 'table' or (data.n or 0) < 1 then return end
    motion = data
    last = nil
    apply(mp.get_property_number('time-pos'))
end)

mp.register_script_message('off', function()
    motion = nil
    last = nil
end)

local paused = false
mp.observe_property('pause', 'bool', function(_, value) paused = value end)
mp.observe_property('time-pos', 'number', function(_, seconds)
    if motion ~= nil and not paused then apply(seconds) end
end)
'''


def script_path(root: str | Path | None = None) -> Path | None:
    """The script on disk (written when missing or out of date); None when it cannot be written."""
    try:
        if root is None:
            from ..projects.studio_project import studio_data_root
            root = studio_data_root() / 'mpv-scripts'
        path = Path(root) / f'{SCRIPT_NAME}.lua'
        data = LUA.encode('utf-8')
        if not path.is_file() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.tmp')
            temporary.write_bytes(data)
            temporary.replace(path)
        return path
    except (OSError, RuntimeError, ValueError):
        logging.getLogger(__name__).warning('mpv motion script unavailable', exc_info=True)
        return None


def steady(transform, effects) -> bool:
    """Keys that mpv can play by itself: position and scale only, upright and opaque."""
    from ..timeline import keyframe_modifiers
    from ..timeline.video_keyframes import MOTION
    curves = {key: points for key, points in ((effects or {}).get(MOTION) or {}).items() if points}
    if not curves or not set(curves) <= STEADY_FIELDS:
        return False
    if not set(keyframe_modifiers.modifiers_of(effects)) <= STEADY_GROUPS:
        return False
    transform = transform or {}
    if transform.get('follow'):       # a parent moves it: not in its own keys
        return False
    return (float(transform.get('rotation', 0.) or 0.) == 0. and float(transform.get('opacity', 1.)) == 1.
            and str(transform.get('fit_mode', 'contain') or 'contain') == 'contain')


def geometry(transform, width, height, source_w, source_h):
    """mpv's (video-scale-x, video-scale-y, video-pan-x, video-pan-y) for ``transform``."""
    width, height = max(1, width), max(1, height)
    source_w, source_h = source_w or width, source_h or height
    fit = min(width / source_w, height / source_h)
    sx, sy = max(.01, transform.get('scale_x', 1.)), max(.01, transform.get('scale_y', 1.))
    return (sx, sy,
            (.5 - transform.get('anchor_x', .5)) + (transform.get('position_x', .5) - .5) * width / (fit * source_w * sx),
            (.5 - transform.get('anchor_y', .5)) + (transform.get('position_y', .5) - .5) * height / (fit * source_h * sy))


def signature(transform, effects) -> str:
    from ..timeline import keyframe_modifiers
    from ..timeline.video_keyframes import MOTION
    effects = effects or {}
    return json.dumps([transform or {}, effects.get(MOTION) or {}, effects.get(keyframe_modifiers.KEY) or {}],
                      sort_keys=True, default=str)


def bake(transform, effects, *, start_ms, end_ms, fps, width, height, source_w, source_h) -> dict:
    """Geometry at each frame time from ``start_ms`` to ``end_ms`` (source time)."""
    from ..timeline.video_keyframes import sampled_transform
    step = 1000. / max(10., min(120., float(fps or 30.)))
    count = max(1, int((end_ms - start_ms) / step) + 2)
    values = []
    for index in range(count):
        sample = sampled_transform(transform, effects, start_ms + index * step)
        values.extend(round(value, 6) for value in geometry(sample, width, height, source_w, source_h))
    return {'t0': round(float(start_ms), 3), 'dt': round(step, 6), 'n': count, 's': values}


class MotionTable:
    """What the compositor handed to mpv, and the next table being sampled.

    Sampling six seconds of keys can take tens of milliseconds (55 ms measured with
    an elastic modifier at 60 fps), so it runs on a worker thread; until its table
    is in mpv the GUI keeps posting each tick's value as before.
    """

    def __init__(self):
        self.key = None              # the table mpv has (as far as we sent it)
        self.start = self.end = 0.
        self.pending = None          # the key being sampled
        self._lock = threading.Lock()

    def covers(self, key, source_ms) -> bool:
        return key == self.key and self.start <= source_ms <= self.end

    def due(self, key, source_ms, clip_end_ms) -> bool:
        if key == self.pending:
            return False
        if not self.covers(key, source_ms):
            return True
        return self.end < clip_end_ms and source_ms > self.end - REFRESH_MS

    def build(self, key, base, transform, effects, width, height):
        """(payload, start, end) for ``base`` from its playhead on."""
        fps = float(base.get('fps') or 30.)
        source_ms = float(base.get('source_ms') or 0.)
        clip_end = float(base.get('source_out_ms') or source_ms + WINDOW_MS)
        start = max(float(base.get('source_in_ms') or 0.), source_ms - 2000. / max(10., fps))
        end = max(start, min(clip_end, start + WINDOW_MS))
        payload = bake(transform, effects, start_ms=start, end_ms=end, fps=fps, width=width, height=height,
                       source_w=float(base.get('source_w') or 0.), source_h=float(base.get('source_h') or 0.))
        return json.dumps(payload, separators=(',', ':')), start, end

    def request(self, key, base, transform, effects, width, height, send, *, wait=False):
        """Sample on a worker thread and ``send(payload)`` from there (``wait``: tests)."""
        with self._lock:
            self.pending = key
        base, transform, effects = dict(base), dict(transform or {}), dict(effects or {})

        def work():
            try:
                payload, start, end = self.build(key, base, transform, effects, width, height)
            except Exception:
                logging.getLogger(__name__).warning('motion table not built', exc_info=True)
                with self._lock:
                    if self.pending == key:
                        self.pending = None
                return
            with self._lock:
                if self.pending != key:
                    return               # paused, cleared or superseded meanwhile
                self.pending = None
                if send(payload):
                    self.key, self.start, self.end = key, start, end

        worker = threading.Thread(target=work, daemon=True, name='mpv-motion-table')
        worker.start()
        if wait:
            worker.join(10)

    def clear(self):
        with self._lock:
            self.key = self.pending = None
            self.start = self.end = 0.
