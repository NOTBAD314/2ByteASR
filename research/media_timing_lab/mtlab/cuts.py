"""Real exports of the standard scenes by several engines, each judged by the analyser."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from functools import partial
from pathlib import Path
import time

from . import pool
from .analyze import analyse
from .engines import ENGINES, Output, prepare
from .scenes import all_scenes
from .synth import EXTENSION, Picture, Sound, build

H264 = Output()
OUTPUTS = {'h264-aac-mp4': H264,
           'hevc-pcm-mov': Output(Picture(codec='libx265', gop=48, b_frames=2), Sound('pcm_s16le'), 'mov'),
           'vp9-opus-mkv': Output(Picture(codec='libvpx-vp9', gop=60), Sound('opus'), 'matroska')}


NOT_FOR_FILTERGRAPH = {'layers', 'start-two-tracks'}       # it draws one layer and reads the first audio stream


def jobs(quick=False) -> list:
    """(scene id, engine, output). The reference must pass everywhere; the others show what goes wrong."""
    out = []
    for scene in all_scenes():
        if scene.heavy and quick:
            continue
        out.append((scene.id, 'reference', 'h264-aac-mp4'))
        if not scene.heavy:
            out.append((scene.id, 'reference', 'vp9-opus-mkv' if scene.group in ('speed', 'start', 'captions') else 'hevc-pcm-mov'))
        if scene.id not in NOT_FOR_FILTERGRAPH:
            out.append((scene.id, 'filtergraph', 'h264-aac-mp4'))
        if len(scene.plan.clips) <= 24 and scene.group in ('boundary', 'reuse', 'tail', 'conversion', 'start') \
                and scene.id != 'start-two-tracks':
            out.append((scene.id, 'seek', 'h264-aac-mp4'))
        if scene.id in ('same-source', 'razor-only', 'aligned-30', 'offsets-59_94', 'tail-source-end'):
            out.append((scene.id, 'copy', 'h264-aac-mp4'))
    return out


def _one(job, folder, encoder=None):
    name, engine, form = job
    scene = {s.id: s for s in all_scenes()}[name]
    sources, output, began = prepare(scene.recipes, folder), OUTPUTS[form], time.time()
    if encoder:
        output = replace(output, video=replace(output.video, codec=encoder))
    path = Path(folder) / f'cut-{name}-{engine}-{form}.{EXTENSION[output.container]}'
    plan = scene.plan
    if engine != 'reference' and plan.cues:
        plan = replace(plan, cues=())
    ENGINES[engine](plan, sources, path, output)
    rendered = time.time()
    report = analyse(plan, sources, path, captions=engine == 'reference')     # the other ways of cutting burn none
    size = path.stat().st_size
    path.unlink()
    return dict(scene=name, group=scene.group, engine=engine, output=form, clips=len(plan.clips), verdict=report.verdict,
                symptoms=dict(Counter(f.symptom for f in report.findings)),
                causes=dict(Counter(f.cause for f in report.findings)), stats=report.stats, notes=report.notes,
                first_findings=[f.line() for f in report.findings[:6]], bytes=size,
                seconds=[round(rendered - began, 2), round(time.time() - rendered, 2)])


def run(folder, quick=False, only=None, encoder=None) -> list:
    Path(folder).mkdir(parents=True, exist_ok=True)
    recipes = {r.id: r for s in all_scenes() for r in s.recipes.values()}
    pool.run(partial(build, folder=str(folder)), list(recipes.values()))
    chosen = [j for j in jobs(quick) if not only or only in j[0] or only == j[1]]
    if encoder:                                             # one MP4 per scene is enough for another encoder
        chosen = [j for j in chosen if j[1:] == ('reference', 'h264-aac-mp4')]
    chosen.sort(key=lambda j: j[0] != 'thousand-cuts')      # the long ones first, so they overlap with the rest
    return pool.run(partial(_one, folder=str(folder), encoder=encoder), chosen)


def table(rows) -> dict:
    out = {}
    for row in rows:
        out.setdefault(row.get('engine', 'error'), Counter())[row.get('verdict', 'error')] += 1
    return {k: dict(v) for k, v in out.items()}
