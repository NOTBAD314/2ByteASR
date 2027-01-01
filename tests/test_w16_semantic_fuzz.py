"""Deterministic state machine over 100k authored captions. No decoder, ASR or translation service.

Each slot represents a non-overlapping use on a video lane. The independent
oracle stores only a source row number and the edit recipe, never the engine's
clock, transcript objects or projection. Undo/redo run through a real Qt stack.
Run with isolated_pytest.py -s tests/test_w16_semantic_fuzz.py.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction
import json
import math
import random
from time import perf_counter_ns

from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.timeline.semantic_provenance import (
    EditMapping, FrameGrid, SemanticCue, SemanticTimeline, SourceEvidence, SourceSpan, Use, Word,
)


N = 100_000
SEED = 0x16A51
SLOTS = 16
FPS = (24000, 30000, 60000)
APP = QApplication.instance() or QApplication([])


@dataclass(frozen=True)
class Recipe:
    row: int
    use: str
    left: int = 0
    right: int = 1000
    duration: int = 1000
    shape: str = ''
    variant: int = 0


def authored(row):
    media, tick = str(row % 4), (row // 4) * 1250
    terms = ('月影剑', 'Moonlight')
    words = (Word('月影', tick + 80, tick + 399, f'{row}/0'),
             Word('剑', tick + 400, tick + 651, f'{row}/1'),
             Word('！', tick + 651, tick + 920, f'{row}/2'))
    observed = SourceEvidence(str(row), SourceSpan(media, tick + 80, tick + 920),
                              str(row % 9), words, (f'audio-{row}', f'frame-{row}'))
    return SemanticCue(observed, f'月影剑！{row}', f'Moonlight {row}' if row % 7 else '',
                       terms, str(row % 9), 'glow', (tick + 80, tick + 420, tick + 920), True)


def placement(spec, slot):
    base = (spec.row // 4) * 1250
    span = SourceSpan(str(spec.row % 4), base + spec.left, base + spec.right)
    rate = Fraction(spec.right - spec.left, spec.duration)
    knots = ((0, rate/2, spec.shape), (spec.duration, 3*rate/2, spec.shape)) if spec.shape else ()
    return EditMapping(spec.use, span, slot * 3000 + 7, spec.duration, knots)


def vfr_clock():
    pts = [0]
    jitter = random.Random(303)
    while pts[-1] < SLOTS * 3000:
        pts.append(pts[-1] + jitter.choice((14, 16, 17, 22, 29, 34, 41, 47, 61)))
    return FrameGrid(pts_ms=tuple(pts))


class Change(QUndoCommand):
    """The draft holds placements by lane position, never a second mutable transcript."""
    def __init__(self, view, changes):
        super().__init__('剪辑')
        self.view = view
        self.old = {k: view[k] for k in changes}
        self.new = changes

    def redo(self):
        self.view.update(self.new)

    def undo(self):
        self.view.update(self.old)


def _source_before(spec, slot, project, source):
    # Independent forward oracle. Compare an integral at an actual PTS to a source
    # edge, using integer cross-products instead of the inverse used in production.
    local = project - (slot * 3000 + 7)
    if local < 0:
        return True
    if local > spec.duration:
        return False
    u, v = local.numerator, local.denominator * spec.duration
    if spec.shape == 'linear':
        value, scale = u * (v + u), 2 * v**2
    elif spec.shape == 'smooth':
        value, scale = u * v**3 + u**3 * (2 * v - u), 2 * v**4
    else:
        value, scale = u, v
    return value * (spec.right - spec.left) < (source - spec.left) * scale


def _verify(spec, slot, actual, grid, stats, mapping=None):
    if spec is None:
        assert not actual
        stats['deleted_checked'] += 1
        return
    a, b = max(80, spec.left), min(920, spec.right)
    if b <= a:
        assert not actual
        stats['deleted_checked'] += 1
        return
    row, = actual
    n = spec.row
    base = (n // 4) * 1250
    assert row.identity == (spec.use, str(n))
    assert (row.retained.media_id, row.retained.start_ms, row.retained.end_ms) == (str(n % 4), base+a, base+b)
    assert row.cue.evidence.refs == (f'audio-{n}', f'frame-{n}')
    assert row.cue.evidence.speaker == str(n % 9)
    assert row.cue.text == (f'手改{spec.variant}' if spec.variant else f'月影剑！{n}')
    assert row.cue.translation == (f'Moonlight {n}' if n % 7 else '')
    assert row.cue.confirmed and row.cue.terms == ('月影剑', 'Moonlight')
    assert row.cue.speaker == str(n % 9) and row.cue.style == 'glow'
    assert bool(row.review) == (a != 80 or b != 920)
    expected = [(lo, hi, f'{n}/{i}') for i, (lo, hi) in enumerate(((80,399), (400,651), (651,920)))
                if a <= lo and hi <= b]
    assert [w.ref for w in row.words] == [ref for _, _, ref in expected]
    edges = [(a, row.start_ms), (b, row.end_ms)]
    for word, (lo, hi, ref) in zip(row.words, expected):
        edges.extend(((lo, word.start_ms), (hi, word.end_ms)))
    keys = [t for t in (80,420,920) if a <= t <= b]
    assert len(row.key_times_ms) == len(keys)
    edges.extend(zip(keys, row.key_times_ms))
    for edge, observed in edges:
        # A boundary belongs to the first presentation timestamp at or after it.
        first = grid.first(observed)
        if mapping is not None and mapping.knots:
            assert mapping.frame_at(base + edge, grid) == first
        assert not _source_before(spec, slot, grid.time(first), edge), (spec, edge, observed, first)
        assert first == 0 or _source_before(spec, slot, grid.time(first-1), edge), (spec, edge, observed, first)
        if not spec.shape:
            assert observed == slot * 3000 + 7 + Fraction((edge - spec.left)*spec.duration, spec.right - spec.left)
        stats['edges'] += 1
    stats['unaffected' if not row.review else 'review'] += 1
    stats['source_checked'] += 1


def run(steps=N, seed=SEED):
    rng = random.Random(seed)
    sources = [authored(i) for i in range(N)]
    engine = SemanticTimeline(sources)
    grids = [FrameGrid(Fraction(fps, 1001)) for fps in FPS] + [vfr_clock()]
    expected = {slot: Recipe(rng.randrange(N), f'initial-{slot}') for slot in range(SLOTS)}
    actual = {slot: Use(placement(spec, slot)) for slot, spec in expected.items()}
    stack = QUndoStack()
    stack.setUndoLimit(128)
    history, future = [], []
    costs, stats, ops = [], Counter(), Counter()
    for step in range(steps):
        i = rng.randrange(SLOTS)
        j = (i + rng.randrange(1, SLOTS)) % SLOTS
        op = rng.choice(('add','move','copy','delete','trim','speed','curve','revise','undo','redo'))
        spec = expected[i]
        if (op == 'undo' and not history or op == 'redo' and not future
                or spec is None and op not in ('undo','redo')):
            op = 'add'
        grid = grids[step % len(grids)]
        ops[op] += 1
        if op == 'undo':
            old, new = history.pop()
            expected.update(old)
            future.append((old, new))
            dirty = old.keys()
            t = perf_counter_ns()
            stack.undo()
        elif op == 'redo':
            old, new = future.pop()
            history.append((old, new))
            expected.update(new)
            dirty = new.keys()
            t = perf_counter_ns()
            stack.redo()
        else:
            if op == 'add':
                next_rows = {i: Recipe(rng.randrange(N), f'new-{step}')}
            elif op == 'move':
                next_rows = {i: expected[j], j: spec}
            elif op == 'copy':
                next_rows = {j: replace(spec, use=f'copy-{step}')}
            elif op == 'delete':
                next_rows = {i: None}
            elif op == 'trim':
                left = rng.randint(0, 950)
                right = rng.randint(left + 1, 1000)
                next_rows = {i: replace(spec, left=left, right=right, duration=right-left, shape='')}
            elif op in ('speed', 'curve'):
                shape = rng.choice(('linear', 'smooth')) if op == 'curve' else ''
                next_rows = {i: replace(spec, duration=rng.randint(253, 2277), shape=shape)}
            else:
                next_rows = {i: replace(spec, variant=step+1)}
            previous = {k: expected[k] for k in next_rows}
            history.append((previous, next_rows))
            if len(history) > 128:
                del history[0]
            future.clear()
            expected.update(next_rows)
            dirty = next_rows.keys()
            t = perf_counter_ns()
            changed = {}
            for k, new_spec in next_rows.items():
                if new_spec is None:
                    changed[k] = None
                    continue
                source = i if op == 'copy' else (j if k == i else i) if op == 'move' else k
                old_use = actual[source]
                prior = old_use.overrides if op != 'add' and old_use else ()
                use = Use(placement(new_spec, k), prior)
                if op == 'revise':
                    use = use.revise(replace(sources[new_spec.row], text=f'手改{step+1}'))
                changed[k] = use
            stack.push(Change(actual, changed))
        seen = [(k, engine.project(actual[k]) if actual[k] else ()) for k in dirty]
        costs.append((perf_counter_ns()-t)/1e6)
        try:
            for k, rows in seen:
                _verify(expected[k], k, rows, grid, stats, actual[k].mapping if actual[k] else None)
            if step % 251 == 0:
                for k, use in actual.items():
                    _verify(expected[k], k, engine.project(use) if use else (), grid, stats)
        except AssertionError as exc:
            raise AssertionError((seed, step, op, str(exc))) from exc
    stack.clear()
    costs.sort()
    return dict(seed=seed, steps=steps, captions=N, operations=ops, checks=stats, source_errors=0,
                boundary_frame_errors=0, p50_ms=costs[math.ceil(steps*.50)-1],
                p95_ms=costs[math.ceil(steps*.95)-1], max_ms=costs[-1])


def test_100000_source_bound_edits():
    result = run()
    print(json.dumps(result, sort_keys=True))
    assert result['checks']['source_checked'] >= 80_000
    assert result['operations']['redo'] > 300
    assert result['p95_ms'] <= 30


def test_ramp_root_exactly_on_a_presentation_timestamp():
    cfr = EditMapping('ramp', SourceSpan('s', 0, 7007), 0, 7007,
                      ((0, .5, 'linear'), (7007, 1.5, 'linear')))
    assert cfr.project_at(572) == 1001
    for fps in FPS:
        grid = FrameGrid(Fraction(fps, 1001))
        assert grid.first(cfr.project_at(572)) == cfr.frame_at(572, grid) == fps // 1000
    vfr = EditMapping('vfr', SourceSpan('s', 0, 900), 0, 900,
                      ((0, .5, 'linear'), (900, 1.5, 'linear')))
    grid = FrameGrid(pts_ms=(0, 100, 199, 300, 410, 500, 900))
    assert vfr.project_at(200) == 300
    assert grid.first(vfr.project_at(200)) == vfr.frame_at(200, grid) == 3
