"""Compare an export with ordinary footage, where no picture carries a number.

Each exported picture is matched with the source pictures around the expected one, by the blocks
in which those differ. Captions and stickers over a third of these blocks do not matter. In still
scenes neighbours look alike; those frames are counted as undecidable and never as correct.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction

import numpy as np

from .ff import run, tool
from .findings import Report
from .timeline import GAP, SNAP, Plan

W, H, BLOCK = 96, 54, 6
REACH = 4                                                   # source pictures tried on either side
TELLING = 3.                                                # grey levels by which a block must change to be of use
COVERED = 12.                                               # and by which it must miss every candidate to be left out


def _pictures(path, rect=None, begin=None, length=None) -> np.ndarray:
    crop = f'crop={rect[2]}:{rect[3]}:{rect[0]}:{rect[1]},' if rect else ''
    seek = [] if begin is None else ['-ss', f'{max(0., begin):.6f}', '-t', f'{length:.6f}']
    raw = run([tool('ffmpeg'), '-hide_banner', '-nostdin', '-v', 'error', *seek, '-i', path, '-map', '0:v:0',
               '-vf', f'{crop}scale={W}:{H}:flags=area,format=gray', '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1'], timeout=3600)
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W)


def _blocks(batch) -> np.ndarray:
    return batch.reshape(len(batch), H // BLOCK, BLOCK, W // BLOCK, BLOCK).mean((2, 4)).reshape(len(batch), -1)


def _distance(one, many) -> np.ndarray:
    """How unlike each candidate is, judged only where the candidates differ among themselves.

    A talking head moves a few blocks and leaves the rest still: over the whole picture every
    neighbour looks equally right. Blocks that fit none of the candidates are covered by a caption
    or a sticker and say nothing; if most are, the picture is something else (``inf``).
    """
    apart = _apart(one, many)
    telling = np.ptp(many, axis=0) >= TELLING
    covered = telling & (apart.min(axis=0) > COVERED)
    if covered.sum() > .6 * telling.sum():
        return np.full(len(many), np.inf)
    used = np.sort(apart[:, telling & ~covered], axis=1)
    if used.shape[1] < 4:
        return np.zeros(len(many))                           # a still scene: nothing to choose by
    return used[:, :max(3, round(used.shape[1] * .9))].mean(axis=1)


def _apart(one, many) -> np.ndarray:
    """Difference of every block, without a common change of brightness."""
    apart = many.astype(np.float32) - one
    return np.abs(apart - np.median(apart, axis=1, keepdims=True))


def analyse(plan: Plan, sources, export, *, rule: str = SNAP, rect=None, decisive=1.25) -> Report:
    report = Report(plan.name, str(export), rule)
    seen = _blocks(_pictures(export, rect))
    wanted = plan.pictures(sources, rule)
    if len(seen) != len(wanted):
        more = len(seen) - len(wanted)
        report.add('FRAME_EXTRA' if more > 0 else 'FRAME_MISSING', 'timing', len(wanted) / plan.fps, len(wanted), abs(more),
                   f'{more:+d} 格', f'總格數 {len(seen)}，應為 {len(wanted)}')
    offsets, undecided, unlike, cache = Counter(), 0, 0, {}
    for i, (owner, frame) in enumerate(wanted[:len(seen)]):
        if frame == GAP:
            continue
        clip = plan.clips[owner]
        track = sources[clip.source].video
        if clip.source not in cache:
            cache[clip.source] = _blocks(_pictures(sources[clip.source].path))
        low, high = max(0, frame - REACH), min(len(track), len(cache[clip.source]), frame + REACH + 1)
        near = cache[clip.source][low:high]
        gaps = _distance(seen[i], near)
        best = int(np.argmin(gaps))
        rivals = np.delete(gaps, best)
        if np.median(_apart(seen[i], near[best][None])) > COVERED or np.isinf(gaps[best]):
            unlike += 1                                      # an effect, a transition or another picture altogether
        elif len(rivals) and rivals.min() < max(gaps[best] * decisive, gaps[best] + .15):
            undecided += 1
        else:
            shift = low + best - frame
            offsets[shift] += 1
            if shift:
                first, last = plan.kept(clip, track, plan.quantum)
                outside = not first <= frame + shift <= last
                report.add('SEAM_DELETED_PICTURE' if outside else 'FRAME_WRONG', 'timing', Fraction(i) / plan.fps, i, 1,
                           f'{shift:+d} 格', f'看到來源 {clip.source} 第 {frame + shift} 格，應為第 {frame} 格')
    judged = sum(offsets.values())
    report.stats |= {'影格數': f'{len(seen)}（應為 {len(wanted)}）', '可判定': judged, '畫面太像而無法判定': undecided,
                     '與來源不像（特效或轉場）': unlike, '位移分布（格：次數）': {f'{k:+d}': v for k, v in sorted(offsets.items())}}
    if judged * 2 < sum(frame != GAP for _, frame in wanted):
        report.inconclusive = True
        report.notes.append('能判定的影格不到一半，不能算通過；請改用標準測試素材')
    report.notes.append('無標記素材只比對畫面，不檢查聲音與字幕；「無法判定」的格不算通過')
    return report
