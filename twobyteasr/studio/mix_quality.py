"""Explain measured mixing risks. Labels and roles are user evidence, never ASR predictions."""
from __future__ import annotations

from dataclasses import dataclass, field
import re

import numpy as np

from .mix_quality_scan import HOP, Measurement

ROLES = {'voice': '人声', 'game': '游戏', 'music': '配乐', 'effect': '音效', 'other': '只检查'}
BACKGROUND = {'music', 'game', 'effect'}
CEILING = -1.


def suggest_role(project, track):
    assets = {asset.asset_id: asset for asset in project.media_pool}
    labels = {assets[c.asset_id].audio_metadata.get('stem_role') for c in track.clips if c.asset_id in assets}
    if len(labels) == 1:
        role = {'vocal': 'voice', 'music': 'music', 'sfx': 'effect'}.get(next(iter(labels)))
        if role:
            return role
    for role, pattern in (
        ('effect', r'音效|效果音|\b(?:sfx|effects?)\b'),
        ('game', r'游戏|遊戲|\bgame(?:play)?\b'),
        ('music', r'配乐|配樂|音乐|音樂|\bbgm\b|\bmusic\b'),
        ('voice', r'主持|人声|人聲|对白|對白|配音|旁白|说话人|說話人|麦克风|麥克風|\b(?:mic|voice|dialogue|vocal|chat)\b'),
    ):
        if re.search(pattern, track.name, re.I):
            return role
    return 'other'


@dataclass(frozen=True)
class Risk:
    kind: str
    start: int
    end: int
    lanes: tuple[str, ...]
    title: str
    reason: str
    advice: str
    urgent: bool = False


@dataclass(frozen=True)
class Speaker:
    lane: str
    name: str
    db: float
    spans: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Report:
    measured: Measurement
    roles: dict[str, str]
    risks: tuple[Risk, ...]
    speakers: tuple[Speaker, ...]
    voice: np.ndarray
    background: np.ndarray
    margin_db: float | None
    notices: tuple[str, ...]
    # Kept only with this measured bus and role assignment, never in a project.
    duck_cache: dict = field(default_factory=dict, init=False, repr=False, compare=False)


def db(power):
    return 10*np.log10(np.maximum(1e-12, power))


def spans(mask, *, minimum=1, bridge=0):
    """Join short holes but never count them toward the required duration."""
    edges = np.flatnonzero(np.diff(np.asarray(mask, bool), prepend=False, append=False))
    start = stop = total = 0
    for a, b in zip(edges[::2].tolist(), edges[1::2].tolist()):
        if not total or a-stop > bridge:
            if total >= minimum:
                yield start, stop
            start, total = a, 0
        total += b-a
        stop = b
    if total >= minimum:
        yield start, stop


def _talkers(measured, voices):
    """Use non-overlapping subtitle turns only on a single assigned dialogue stem."""
    snap = measured.snapshot
    turns = {}
    overlap = False
    if len(voices) == 1 and len({s for _, _, s in snap.speech}) > 1:
        # Sparse sweep over labels. No matrix of every person by every time bin.
        changes = {}
        n = len(measured.mix.power)
        for a, b, speaker in snap.speech:
            left, right = max(0, a//HOP), min(n, (b+HOP-1)//HOP)
            if right > left:
                changes.setdefault(left, []).append((speaker, 1))
                changes.setdefault(right, []).append((speaker, -1))
        live = {}
        last = 0
        for edge in sorted(changes):
            if len(live) == 1:
                turns.setdefault(next(iter(live)), []).append((last, edge))
            elif live:
                overlap = True
            for name, direction in changes[edge]:
                live[name] = live.get(name, 0) + direction
                if live[name] == 0:
                    del live[name]
            last = edge
        if not turns:
            return [], True
    speakers = []
    for lane in voices:
        levels = db(measured.tracks[lane].power)
        source = turns or {snap.labels[lane]: [(0, len(levels))]}
        for name, intervals in source.items():
            samples, runs = [], []
            for a, b in intervals:
                part = levels[a:b]
                on = part >= -50
                for first, stop in spans(on, minimum=3, bridge=9):
                    runs.append(((a+first)*HOP, min(snap.duration, (a+stop)*HOP)))
                    samples.append(part[first:stop][on[first:stop]])
            if samples and sum(map(len, samples)) >= 12:
                level = float(np.percentile(np.concatenate(samples), 65))
                speakers.append(Speaker(lane, name, level, tuple(runs)))
    return speakers, overlap


def _participants(measured, start, end):
    rows = {lane: float(v.peak[start:end].max()) for lane, v in measured.tracks.items()}
    # A bed 40 dB below the event should not be blamed for a foreground spike.
    floor = max(.0001, max(rows.values(), default=0.) * .01)
    return tuple(k for k, value in rows.items() if value >= floor) or tuple(rows)


def _cuts(measured):
    snapshot = measured.snapshot
    together = {}
    for lane, time in snapshot.cuts:
        together.setdefault(time, []).append(lane)
    for t, lanes in together.items():
        idx = round(t/HOP)
        first, stop = max(0, idx-12), min(len(measured.mix.power), idx+12)
        if min(idx-first, stop-idx) < 4:
            continue
        # A switch between two tracks has silence on opposite sides on each.
        # Measure the pair together as well as any single-track cut.
        targets = [((lane,), measured.tracks[lane].power) for lane in lanes]
        if len(lanes)>1:
            targets.append((tuple(lanes), sum(power for _, power in targets)))
        found = False
        for keys, power in targets:
            left, right = (float(db(np.mean(part))) for part in (power[first:idx], power[idx:stop]))
            if min(left, right) > -55 and abs(right-left) >= 8 and not (found and len(keys)>1):
                found = True
                yield Risk('cut', max(0, t-240), min(snapshot.duration, t+240), keys, '剪点音量跳变',
                           f'切换片段时音量{"升高" if right>left else "降低"}了 {abs(right-left):.1f} dB。',
                           '听一听接缝。短淡化可减轻咔哒声，持续音量差请调片段音量。')


def _burst_mask(levels):
    """Use a local prior, so that a single loud part cannot set its own baseline."""
    n = len(levels)
    groups = (n+4)//5
    coarse = np.pad(levels, (0, groups*5-n), mode='edge').reshape(-1, 5)
    med = np.median(coarse, axis=1)
    prior = np.lib.stride_tricks.sliding_window_view(np.pad(med, (10, 0), mode='edge'), 10)
    reference = np.repeat(np.median(prior, axis=1), 5)[:n]
    # A loud impulse after silence warrants review, but not an ordinary opening.
    return ((levels >= -12) & (reference > -55) & (levels-reference >= 12)
            | ((levels >= -7) & (reference <= -55)))


def _bus_risks(measured, silence_ms):
    mix = measured.mix
    levels = db(mix.power)
    loud = levels > -50
    mono_loss = db(mix.power) - db(mix.mono)
    side = db(mix.left) - db(mix.right)
    tp = 20 * np.log10(np.maximum(1e-9, mix.tp))
    # Fast edges with a high crest factor. A sustained, clean high-frequency tone has
    # large slopes too and is reported under headroom only.
    pop = (mix.step > .55) & (mix.step > 6 * np.sqrt(mix.power))
    if mix.impulse is not None:
        pop |= mix.impulse
    masks = [
        ('clip', mix.rail, 1, 6),
        ('peak', tp > CEILING, 1, 10),
        ('pop', pop, 1, 5),
        ('silent', levels < -60, max(1, (silence_ms+HOP-1)//HOP), 0),
        ('side', loud & (np.abs(side) >= 15), 25, 3),
        ('mono', loud & (mono_loss >= 9), 15, 3),
        ('burst', _burst_mask(levels), 1, 8),
    ]
    duration = measured.snapshot.duration
    for kind, mask, minimum, bridge in masks:
        for a, b in spans(mask, minimum=minimum, bridge=bridge):
            start, end = a*HOP, min(duration, b*HOP)
            if kind == 'silent':
                if end-start < silence_ms:
                    continue
                info = '长时间没声音', f'成片连续 {(end-start)/1000:.1f} 秒几乎无声。', '检查静音、空隙和素材。刻意留白可以保留。'
            elif kind == 'mono':
                loss = float(np.median(mono_loss[a:b]))
                info = ('合成单声道会变小', f'左右合并后下降约 {min(90.,loss):.1f} dB，可能互相抵消。',
                        '用单声道复听，核对左右声道极性或选用正常的一边。')
            elif kind == 'side':
                direction = '左' if np.median(side[a:b]) > 0 else '右'
                diff = min(90., float(np.median(np.abs(side[a:b]))))
                info = '声音偏向一边', f'{direction}边约大 {diff:.1f} dB。', '检查声道分配和单边录音，确认是否刻意偏向一边。'
            elif kind == 'clip':
                info = ('可能已削波', f'样本超限或连续贴顶，峰值约 {tp[a:b].max():+.1f} dBTP。',
                        '降低过响音轨，检查原素材。削掉的声音无法靠降音量还原。')
            elif kind == 'peak':
                if mix.rail[a:b].any():
                    continue
                info = '峰值余量不足', f'还原波形后峰值约 {tp[a:b].max():+.1f} dBTP。', '导出前留出至少 1 dB 余量，并复测成片。'
            elif kind == 'pop':
                info = '疑似爆音', '音量在极短时间内突变，可能听到啪声。', '检查录音尖峰或接缝。接缝可用短淡化。'
            else:
                info = '声音突然很大', '比刚才明显变响，可能是提示音或游戏爆炸。', '检查音效或片段音量，降低突出的部分。'
            lanes = _participants(measured, a, b)
            if kind == 'pop':
                lanes = tuple(k for k in lanes if measured.tracks[k].step[a:b].max() > .55) or lanes
            yield Risk(kind, start, end, lanes, *info, kind in ('clip', 'peak', 'pop', 'mono'))


def _hidden_faults(measured, bus):
    """An intact music bed can hide a missing voice on phone speakers."""
    if len(measured.tracks) < 2:
        return
    covered = {key: np.zeros(len(measured.mix.power), dtype=bool) for key in ('mono', 'side', 'clip')}
    for risk in bus:
        if risk.kind in covered:
            covered[risk.kind][risk.start//HOP:(risk.end+HOP-1)//HOP] = True
    for lane, data in measured.tracks.items():
        active = data.power > 1.e-5
        for kind, mask, count, title, reason, advice in (
            ('mono', active & (data.mono < .1259*data.power), 15, '单轨合并后变小',
             '这条轨的左右声道相互抵消，其他轨道仍有声音。', '单独听这条轨，核对两边的极性或选用一边。'),
            ('side', active & (np.abs(db(data.left)-db(data.right)) >= 15), 25, '单轨偏向一边',
             '这条轨的左右音量相差至少 15 dB。', '检查声道分配。刻意的音效方向可以保留。'),
            ('clip', data.rail, 1, '单轨可能削波',
             '混音前这条轨的样本超限或连续贴顶。', '单独检查这段录音，试着降低片段音量。'),
        ):
            for a, b in spans(mask & ~covered[kind], minimum=count, bridge=3):
                yield Risk(kind, a*HOP, min(b*HOP, measured.snapshot.duration), (lane,),
                           title, reason, advice, kind != 'side')


def diagnose(measured, roles, *, silence_ms=3000, margin=3.):
    """Fast reclassification on existing energies; changing roles does not decode audio."""
    if not 200 <= silence_ms <= 60000 or not -6 <= margin <= 20:
        raise ValueError('检查范围无效')
    roles = {key: roles.get(key, 'other') for key in measured.tracks}
    if any(name not in ROLES for name in roles.values()):
        raise ValueError('未知音轨用途')
    risks = list(_bus_risks(measured, silence_ms))
    risks.extend(_hidden_faults(measured, tuple(risks)))
    risks.extend(_cuts(measured))
    voices = [key for key, value in roles.items() if value == 'voice']
    beds = [key for key, value in roles.items() if value in BACKGROUND]
    speakers, overlap = _talkers(measured, voices)
    notices = []
    if not voices:
        notices.append('请指定独立人声轨。混在一条轨的声音无法分别比较。')
    elif not speakers:
        notices.append('没有足够的独立人声片段，未调整说话人。')
    elif not beds:
        notices.append('没有指定游戏、配乐或音效轨，未比较背景。')
    if overlap:
        notices.append('同轨多人同时说话的部分不做个人音量平衡。')
    if len(voices) > 1:
        notices.append('按独立人声轨比较，每条轨按一人处理。')
    reference = float(np.median([s.db for s in speakers])) if speakers else -20.
    for speaker in speakers:
        difference = speaker.db-reference
        relative = abs(difference) >= 4.
        if not relative and -29. <= speaker.db <= -13.:
            continue
        low = (difference < 0) if relative else speaker.db < -29.
        reason = (f'比说话人中间水平{"低" if low else "高"} {abs(difference):.1f} dB。' if relative
                  else '主要发声时的音量偏离常用对白范围。')
        for start, end in speaker.spans:
            risks.append(Risk('speaker_low' if low else 'speaker_high', start, end, (speaker.lane,),
                              speaker.name + (' 太小声' if low else ' 太大声'), reason,
                              '开启说话人平衡，试听音量差。也可以单独调整该轨。'))

    def energy(lanes):
        return sum((measured.tracks[key].power for key in lanes), np.zeros_like(measured.mix.power))

    voice, background = energy(voices), energy(beds)
    simultaneous = (voice >= 1e-5) & (background >= 1e-6)
    difference = db(voice) - db(background)
    middle = float(np.median(difference[simultaneous])) if simultaneous.any() else None
    for a, b in spans(simultaneous & (difference < margin), minimum=45, bridge=10):
        relative = float(np.median(difference[a:b][simultaneous[a:b]]))
        involved = tuple(key for key in voices + beds if measured.tracks[key].power[a:b].max() >= 1e-6)
        risks.append(Risk('mask', a*HOP, min(b*HOP, measured.snapshot.duration), involved,
                          '人声可能被盖住', f'说话时人声比背景{"低" if relative < 0 else "只高"} {abs(relative):.1f} dB。',
                          '让背景在说话时轻一些。对照耳机和小音箱复听。'))
    return Report(measured, roles, tuple(sorted(risks, key=lambda r: (r.start, not r.urgent, r.kind))),
                  tuple(speakers), voice, background, middle, tuple(notices))
