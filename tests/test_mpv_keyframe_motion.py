"""2026-12-09 (user): keyframed video moved 一卡一卡 during playback.

The main-track picture's keyframed position / scale now reaches mpv as a table of
per-frame values, applied by a Lua script on every frame (twobyteasr.playback.mpv_motion),
instead of four IPC commands per 16 ms GUI tick.
"""
from __future__ import annotations

import json
import os
import subprocess
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from twobyteasr.playback import mpv_motion  # noqa: E402
from twobyteasr.playback.studio_mpv import find_mpv_executable, mpv_startup_arguments  # noqa: E402
from twobyteasr.timeline.video_keyframes import sampled_transform  # noqa: E402

LINEAR = 'linear'


def _moving(**extra):
    transform = {'position_x': .5, 'position_y': .5, 'scale_x': 1., 'scale_y': 1., 'rotation': 0., 'opacity': 1.}
    effects = {'video_keyframes': {'position_x': [[0, .2, LINEAR], [2000, .8, LINEAR]],
                                   'scale_x': [[0, 1., LINEAR], [2000, 1.5, LINEAR]]}, **extra}
    return transform, effects


def test_steady_is_decided_by_the_keys_not_by_the_value_of_the_moment():
    transform, effects = _moving()
    assert mpv_motion.steady(transform, effects)
    fading = dict(effects, video_keyframes=dict(effects['video_keyframes'], opacity=[[0, 0., LINEAR], [900, 1., LINEAR]]))
    assert not mpv_motion.steady(transform, fading)          # also at 900 ms, where opacity is 1.0
    turning = dict(effects, video_keyframes={'rotation': [[0, 0., LINEAR], [900, 90., LINEAR]]})
    assert not mpv_motion.steady(transform, turning)
    assert not mpv_motion.steady(dict(transform, rotation=10.), effects)
    assert not mpv_motion.steady(dict(transform, follow={'parent': 'x'}), effects)
    assert not mpv_motion.steady(transform, {})
    from twobyteasr.timeline import keyframe_modifiers
    wiggle_turn = dict(effects, video_keyframe_modifiers={'rotation': keyframe_modifiers.default('wiggle', 'rotation')})
    assert 'rotation' in keyframe_modifiers.modifiers_of(wiggle_turn)
    assert not mpv_motion.steady(transform, wiggle_turn)


def test_bake_matches_the_geometry_the_gui_posts_at_each_frame_time():
    transform, effects = _moving()
    table = mpv_motion.bake(transform, effects, start_ms=0, end_ms=2000, fps=30, width=800, height=450,
                            source_w=1920, source_h=1080)
    assert table['dt'] == pytest.approx(1000 / 30, abs=1e-5)
    assert table['n'] * 4 == len(table['s'])
    for index in (0, 7, 30, 59):
        stamp = index * table['dt']
        expected = mpv_motion.geometry(sampled_transform(transform, effects, stamp), 800, 450, 1920, 1080)
        assert table['s'][index * 4:index * 4 + 4] == pytest.approx(expected, abs=1e-5)


def test_table_is_renewed_before_it_runs_out_and_when_the_keys_change():
    transform, effects = _moving()
    base = {'clip_id': 'c', 'source_ms': 1000, 'source_in_ms': 0, 'source_out_ms': 60_000, 'fps': 25.,
            'source_w': 1920., 'source_h': 1080.}
    table = mpv_motion.MotionTable()
    assert table.due('k', 1000, 60_000)
    sent = []
    table.request('k', base, transform, effects, 800, 450, lambda payload: sent.append(payload) or True, wait=True)
    payload = json.loads(sent[0])
    assert payload['t0'] == pytest.approx(1000 - 80)       # two frames before the playhead
    assert table.covers('k', 1000)
    assert not table.due('k', 1500, 60_000)
    assert table.due('k', table.end - mpv_motion.REFRESH_MS + 1, 60_000)
    assert table.due('other keys', 1500, 60_000)
    assert table.due('k', table.start - 1, 60_000)          # seeked back
    # Near the end of the clip the last table reaches the clip's end: no renewal.
    short = dict(base, source_out_ms=3000)
    table.request('k2', short, transform, effects, 800, 450, lambda payload: True, wait=True)
    assert table.end == 3000 and not table.due('k2', 2900, 3000)


class _Controller:
    instance_id = 'mpv-1'
    _subtitle_binding_epoch = 3
    motion_script_loaded = True

    def __init__(self):
        self.tables, self.geometries = [], []
        self.motion_table_active = False

    def post_video_geometry(self, geometry):
        self.geometries.append(tuple(geometry))
        return True

    def post_motion_table(self, payload):
        self.tables.append(payload)
        self.motion_table_active = payload is not None
        return True


def test_compositor_hands_playing_motion_to_mpv_and_takes_it_back_when_paused():
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    QApplication.instance() or QApplication([])
    owner = QWidget()
    owner.controller = _Controller()
    owner.resize(800, 450)
    scene = VideoCompositionScene(owner)
    scene.resize(800, 450)
    transform, effects = _moving()
    base = {'clip_id': 'c', 'source_ms': 1000, 'source_in_ms': 0, 'source_out_ms': 60_000, 'fps': 30.,
            'source_w': 1920., 'source_h': 1080., 'effects': effects,
            'transform': sampled_transform(transform, effects, 1000), 'keyframe_source': (transform, effects)}
    scene._motion_table_wait = True       # sample on the worker, but wait for it here
    try:
        scene._paused = False
        assert scene._native_motion([base], base)
        assert len(owner.controller.tables) == 1 and owner.controller.tables[0] is not None
        assert owner.controller.geometries == []               # mpv applies it, not the 16 ms tick
        for stamp in (1016, 1033, 1050):                        # later ticks: same table
            assert scene._native_motion([base], dict(base, source_ms=stamp))
        assert len(owner.controller.tables) == 1
        scene._paused = True
        assert scene._native_motion([base], base)
        assert owner.controller.tables[-1] is None              # off first ...
        assert owner.controller.geometries[-1] == pytest.approx(mpv_motion.geometry(base['transform'], 800, 450, 1920, 1080))
        # A clip that also fades never goes to mpv's table, whatever its opacity is right now.
        fading = dict(effects, video_keyframes=dict(effects['video_keyframes'], opacity=[[0, .5, LINEAR], [900, 1., LINEAR]]))
        scene._paused = False
        owner.controller.tables.clear()
        assert not scene._native_motion([base], dict(base, effects=fading, keyframe_source=(transform, fading)))
        assert owner.controller.tables == []
        # A paused tick while a table is being sampled drops that table.
        scene._motion_table_wait = False
        scene._paused = False
        scene._native_motion([base], base)
        scene._paused = True
        scene._native_motion([base], base)
        assert scene._motion_table.pending is None and scene._motion_table.key is None
    finally:
        scene.close(); owner.close()


def test_startup_loads_only_the_scripts_it_is_given():
    plain = mpv_startup_arguments("mpv.exe", 123, r"\\.\pipe\fixture")
    assert not any(arg.startswith("--script=") for arg in plain)
    loaded = mpv_startup_arguments("mpv.exe", 123, r"\\.\pipe\fixture", scripts=["C:/x/twobyteasr_motion.lua"])
    assert "--script=C:/x/twobyteasr_motion.lua" in loaded and "--no-config" in loaded


HARNESS = r'''
local utils = require 'mp.utils'
local seen = {}
mp.register_event('file-loaded', function()
    local s = {}
    for i = 0, 60 do
        local t = i * 1000 / 30
        table.insert(s, 1.0); table.insert(s, 1.0); table.insert(s, t / 2000); table.insert(s, 0.0)
    end
    mp.commandv('script-message-to', 'twobyteasr_motion', 'table',
        utils.format_json({t0 = 0, dt = 1000 / 30, n = 61, s = s}))
end)
mp.observe_property('video-pan-x', 'number', function(_, value)
    local t = mp.get_property_number('time-pos')
    if value ~= nil and t ~= nil then table.insert(seen, {t, value}) end
end)
mp.register_event('end-file', function()
    io.stdout:write('MOTION ' .. utils.format_json(seen) .. '\n')
end)
'''


def test_the_mpv_script_moves_the_picture_on_every_frame(tmp_path):
    mpv = find_mpv_executable()
    if mpv is None:
        pytest.skip("mpv is not in tools/mpv")
    console = mpv.with_suffix('.com') if mpv.with_suffix('.com').is_file() else mpv
    motion = mpv_motion.script_path(tmp_path)
    harness = tmp_path / 'harness.lua'
    harness.write_text(HARNESS, encoding='utf-8')
    result = subprocess.run(
        [str(console), '--no-config', '--vo=null', '--ao=null', '--idle=no', '--terminal=yes',
         '--msg-level=all=error', f'--script={motion}', f'--script={harness}',
         'av://lavfi:testsrc=duration=2:size=160x90:rate=30'],
        capture_output=True, text=True, timeout=60)
    line = next((row for row in result.stdout.splitlines() if row.startswith('MOTION ')), None)
    assert line is not None, result.stdout + result.stderr
    seen = json.loads(line[len('MOTION '):])
    assert len(seen) >= 45, f"the picture moved on {len(seen)} of ~60 frames"
    for seconds, pan in seen:
        assert pan == pytest.approx(seconds / 2, abs=1 / 30), (seconds, pan)
    values = [pan for _, pan in seen]
    assert values == sorted(values)
