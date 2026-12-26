"""How far mpv's preview is from the correct pictures, for a plain and for a guarded EDL."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import partial
from pathlib import Path

from . import mpv, pool
from .analyze import _observed, _tokens
from .engines import prepare
from .scenes import all_scenes
from .synth import build
from .timeline import SNAP

GROUPS = ('boundary', 'conversion', 'short', 'reuse', 'sources', 'tail', 'start', 'edits')
VARIANTS = {'毫秒 EDL': '0', '護欄 EDL（2 ms）': '1/500'}


def _one(job, folder):
    name, variant, points = job
    scene = {s.id: s for s in all_scenes()}[name]
    plan, sources = scene.plan, prepare(scene.recipes, folder)
    path = Path(folder) / f'mpv-{name}-{list(VARIANTS).index(variant)}.mkv'
    mpv.record(plan, sources, path, VARIANTS[variant])
    # A picture that changes within 3.5 ms of a frame's start is nobody's mistake: either one counts.
    want = _tokens(plan, sources, SNAP)
    early, late = (_observed(mpv.on_lattice(plan, path, Fraction(ms, 2000)).pictures) for ms in (1, 7))
    got = [a if a == w else b for w, a, b in zip(want, early, late)]
    path.unlink()
    owners = [i for i, _ in plan.pictures(sources)]
    kept = [plan.kept(c, sources[c.source].video, plan.quantum) for c in plan.clips]
    playing = Counter()
    for owner, a, b in zip(owners, want, got):
        playing['對' if a == b else '已刪除的畫面' if not _inside(plan, sources, kept, owner, b) else '差一格以上'] += 1
    count = len(want)
    frames = sorted({0, count - 1, *range(0, count, max(1, count // points)), *(i for i in range(1, count) if owners[i] != owners[i - 1])})
    if len(frames) > points:
        frames = frames[::-(-len(frames) // points)]
    rows = mpv.scrub(plan, sources, folder, frames, guard=VARIANTS[variant])
    wrong = [r for r in rows if r[2] != r[3]]
    return dict(scene=name, group=scene.group, edl=variant, frames=count, playing=dict(playing), seeks=len(rows),
                seeks_wrong=len(wrong), seeks_next=sum(r[3] == (r[2][0], r[2][1] + 1) for r in wrong), examples=[dict(frame=f, asked=round(t, 6), expected=e, seen=s, mpv_time=m)
                                                  for f, t, e, s, m in wrong[:3]])


def _inside(plan, sources, kept, owner, token) -> bool:
    clip = plan.clips[owner]
    low, high = kept[owner]
    return token[0] == sources[clip.source].key and low <= token[1] <= high


def run(folder, only='', points=40) -> list:
    scenes = [s for s in all_scenes() if s.group in GROUPS and not mpv.unsupported(s.plan, [r.container for r in s.recipes.values()]) and only in s.id]
    pool.run(partial(build, folder=str(folder)), list({r.id: r for s in scenes for r in s.recipes.values()}.values()))
    return pool.run(partial(_one, folder=str(folder)), [(s.id, v, points) for s in scenes for v in VARIANTS])


def table(rows) -> dict:
    """Totals per kind of EDL."""
    out = {}
    for row in rows:
        total = out.setdefault(row.get('edl', '錯誤'), Counter())
        total['場景'] += 1
        if 'edl' in row:
            total.update({'影格': row['frames'], **{f'播放：{k}': v for k, v in row['playing'].items()},
                          '跳轉': row['seeks'], '跳轉取錯': row['seeks_wrong'], '其中只是下一格': row['seeks_next']})
    return {k: dict(v) for k, v in out.items()}
