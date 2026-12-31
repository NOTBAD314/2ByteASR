"""Opt-in, lane-aware mixing on the existing duck envelope. No transport changes."""
from collections import defaultdict
from math import log10
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..playback.audio_ducking import ducking_curve, window_power
from ..playback.audio_graph import capture_audio_graph, audio_graph_signature
from ..timeline.audio_keyframes import GainCurve, Keyframe, track_curve, replace_curve_command


def measure(pcm, rate, settings, voice):
    """Normalized floating PCM, before project gain, including existing lane automation."""
    if not len(pcm) or pcm.dtype.kind != 'f':
        raise ValueError('需要非空浮点音频')
    peak = max(abs(float(pcm.min())), abs(float(pcm.max())))
    if not np.isfinite(peak):
        raise ValueError('音频含非有限值')
    block = max(1, rate//20)
    peaks = np.empty((len(pcm)+block-1)//block)
    for offset in range(0, len(peaks), 1024):
        chunk = pcm[offset*block:(offset+1024)*block]
        peaks[offset:offset+1024] = np.maximum.reduceat(
            np.abs(chunk).reshape(len(chunk), -1).max(axis=1), np.arange(0, len(chunk), block))
    if not voice:
        return peaks, 0., GainCurve()
    power = window_power(pcm, max(1, rate//50))
    active = power[power >= 10**(settings.threshold_db/10)]
    gain = float(np.clip(-18.-10*log10(float(np.median(active))), -9., 6.)) if len(active) else 0.
    return peaks, gain, ducking_curve(pcm, rate, settings)


def plan(stats, voice, background, master_db=0.):
    if voice == background or not {voice, background} <= stats.keys():
        raise ValueError('请选两条不同且可听的对白和背景音轨')
    if not np.isfinite(master_db):
        raise ValueError('总音量无效')
    # Sum per-lane maxima in 50 ms blocks. A gain ramp is bounded by the
    # quieter of both neighbouring limits at each edge, even during attack.
    bound = sum(peaks*10**(gain/20) for peaks, gain, _ in stats.values())
    limit = np.minimum(0., -1.5-master_db-20*np.log10(np.maximum(1e-12, bound)))
    # Round attenuation outwards, reducing point churn in dense material.
    limit = np.floor(limit*2)/2
    edge = np.minimum(np.r_[limit[0], limit], np.r_[limit, limit[-1]])
    changes = np.flatnonzero(np.diff(edge))
    guard = GainCurve(tuple(Keyframe(int(i)*50, float(edge[i]))
                            for i in np.unique(np.r_[0, changes, changes+1])))
    curves = {}
    for lane, (_, gain, _) in stats.items():
        curve = stats[voice][2] if lane == background else GainCurve()
        if not gain and not changes.size and not edge[0] and not curve.points:
            continue
        times = sorted(set(guard.times) | set(curve.times))
        curves[lane] = GainCurve(tuple(Keyframe(t, curve.at(t)+gain+guard.at(t)) for t in times))
    return curves, float(limit.min())


def commit(project, stack, curves, *, disable=False, previous=None):
    from .rehearsal import one_step
    from ..timeline.studio_track_gain import audio_track_locked
    if not curves:
        return
    # Validate every target before touching history, including linked video locks.
    for lane, curve in curves.items():
        existing = track_curve(project, lane, 'duck')
        expected = curve if disable else (previous or {}).get(lane, GainCurve())
        if existing != expected:
            raise ValueError('已有或改过的闪避包络，未覆盖。请先核对音轨。')
        if not any(track.id == lane for track in project.audio_tracks) or audio_track_locked(project, lane):
            raise ValueError('音轨已锁定或移除，未修改混音')
    with one_step(stack, project, '关闭智能混音' if disable else '应用智能混音') as step:
        for lane, curve in curves.items():
            step.push(replace_curve_command(step.project, lane, 'duck', GainCurve() if disable else curve))


def current(page, project):
    saved = getattr(page, '_smart_curves', None)
    if not saved or saved[:2] != (id(project), project.project_id):
        return None
    curves = saved[2]
    return curves if any(track_curve(project, lane, 'duck').points for lane in curves) else None


def start(dialog, settings, root):
    from ..media.vocal_separation_service import render_lane
    from ..playback.project_loudness import project_gain_db
    project = dialog.project
    voice, bg = dialog.dialogue.currentData(), dialog.target.currentData()
    stack = dialog.page.undo_stack
    prior = current(dialog.page, project)
    if prior:
        commit(project, stack, prior, disable=True)
        dialog.smart_mix.setText('智能混音')
        dialog.reload_editor()
        dialog.say('已关闭智能混音')
        return
    lanes = defaultdict(list)
    for layer in capture_audio_graph(project)['segments']:
        lanes[layer['audio_track_id']].append(layer)
    if not {voice, bg} <= lanes.keys() or voice == bg:
        raise ValueError('请在当前可听混音中选择不同的对白轨和背景轨')
    if any(track_curve(project, lane, 'duck').points for lane in lanes):
        raise ValueError('已有闪避包络，请先确认并清除，未覆盖')
    signature = audio_graph_signature(project)
    duration = dialog.duration()
    master = project_gain_db(project)

    def analyze(control):
        stats = {}
        root.mkdir(exist_ok=True, parents=True)
        for i, (lane, layers) in enumerate(lanes.items()):
            control.check()
            control.progress(int(i*95/len(lanes)), f'分析音轨 {lane}')
            with TemporaryDirectory(dir=root) as tmp:
                path, _ = render_lane(layers, 0, duration, Path(tmp), control, dialogue=True)
                pcm = np.memmap(path, dtype='<f4', mode='r').reshape(-1, 2)
                try:
                    stats[lane] = measure(pcm, 16000, settings, lane == voice)
                finally:
                    del pcm
        control.check()
        return plan(stats, voice, bg, master)

    def done(result):
        if (dialog.page.project is not project or dialog.duration() != duration
                or signature != audio_graph_signature(project)):
            raise ValueError('混音已改变，未应用')
        curves, trim = result
        if not curves:
            dialog.say('没有需要调整的音量')
            return
        commit(project, stack, curves)
        dialog.page._smart_curves = (id(project), project.project_id, curves)
        dialog.smart_mix.setText('关闭智能混音')
        dialog.kind.setCurrentIndex(dialog.kind.findData('duck'))
        dialog.reload_editor()
        dialog.say(f'人声平衡与背景闪避已应用，峰值余量调整 {trim:.1f} dB · Ctrl+Z 整批撤销')

    dialog.start_job(analyze, done)
