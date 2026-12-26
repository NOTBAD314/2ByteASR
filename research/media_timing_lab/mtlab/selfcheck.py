"""Does the analyser see every deliberate mistake, and stay quiet about a correct file?"""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
from functools import partial
from pathlib import Path

from . import faults, pool
from .analyze import analyse
from .engines import Output, prepare
from .synth import EXTENSION, Picture, Recipe, Sound
from .timeline import Cue, sequence

RECIPES = {'A': Recipe('self-a', 10, 'mp4', Picture('30', b_frames=2)),
           'B': Recipe('self-b', 11, 'mp4', Picture('60', b_frames=2))}
OUTPUTS = {
    'h264+aac/mp4': Output(),
    'h264+pcm/mov': Output(Picture(codec='libx264', gop=30), Sound('pcm_s16le'), 'mov'),
    'vp9+opus/mkv': Output(Picture(codec='libvpx-vp9', gop=60), Sound('opus'), 'matroska'),
    'hevc+aac/mp4': Output(Picture(codec='libx265', gop=60, b_frames=3), Sound('aac', kbps=128), 'mp4'),
}
CASES = (('h264+aac/mp4', '60'), ('h264+pcm/mov', '30'), ('vp9+opus/mkv', '25'), ('hevc+aac/mp4', '30000/1001'))


def plan_for(fps):
    plan = sequence([('A', '0.4', '0.9'), ('B', '0.103', '0.507'), ('A', '1.2', '1.9')], fps, name='selfcheck')
    return replace(plan, cues=(Cue('0.2', '0.4', 0), Cue('0.6', '0.96', 1), Cue('1.2', '1.4', 2)))


def _one(job, folder):
    number, output, fps = job
    sources, plan = prepare(RECIPES, folder), plan_for(fps)
    item = faults.FAULTS[number] if number >= 0 else None
    form = OUTPUTS[output]
    path = Path(folder) / f'self-{number}-{output.replace("/", "-")}.{EXTENSION[form.container]}'
    faults.build(item, plan, sources, path, form)
    report = analyse(plan, sources, path)
    path.unlink()
    expect, also = (item.expect, item.also) if item else (frozenset(), frozenset())
    serious = {f.symptom for f in report.findings if f.serious}
    missed, extra = expect - report.symptoms(), serious - expect - also
    cause = item.cause if item else None
    if cause == 'container' and 'aac' not in output:
        cause = 'timing'                    # 1024 samples mean nothing to a codec that is not AAC
    right_cause = not item or cause in {f.cause for f in report.findings if f.symptom in expect}
    return dict(fault=item.name if item else 'none', title=item.title if item else '沒有錯誤', output=output, fps=str(Fraction(fps)),
                ok=not missed and not extra and right_cause, missed=sorted(missed), false_alarms=sorted(extra),
                right_cause=right_cause, findings=[f.line() for f in report.findings])


def run(folder, cases=CASES):
    Path(folder).mkdir(parents=True, exist_ok=True)
    prepare(RECIPES, folder)
    jobs = [(i, output, fps) for output, fps in cases for i in range(-1, len(faults.FAULTS))]
    return pool.run(partial(_one, folder=str(folder)), jobs)
