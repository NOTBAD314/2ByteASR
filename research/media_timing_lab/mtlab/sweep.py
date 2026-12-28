"""Hundreds of thousands of exact timing cases, no encoding.

Three kinds of result: the fast model against the exhaustive oracle; what each cutting rule does
to a cut in every position of a frame; and how far everyday conversions (milliseconds, floats,
rounded lengths) drift from the exact answer.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from fractions import Fraction
from functools import partial
import math
import random
import time

from . import oracle, pool
from .timebase import (AWAY, CEIL, FLOOR, MPEG, MS, NEAR_AWAY, NEAR_EVEN, RATES, ROUNDINGS, SAMPLE_RATES, TRUNC, US,
                       rescale, to_int)
from .timeline import CENTER, RULES, SNAP, START, TRIM, Plan, Source, Clip, Cue, ripple_delete, sequence, split, stored
from .video import VFR_PATTERNS, cfr, from_times, vfr_times

F = Fraction
SPEEDS = [F(1, 2), F(3, 4), F(9, 10), F(1), F(11, 10), F(5, 4), F(3, 2), F(2), F(5, 2), F(3)]


# ---------------------------------------------------------------- random plans

def random_source(rng, count=70) -> Source:
    base = rng.choice([None, None, MS, MPEG])
    if rng.random() < .3:
        track = from_times(vfr_times(rng.choice(VFR_PATTERNS), 2, rng.randrange(1000)), base or MPEG)
    else:
        track = cfr(rng.choice(list(RATES.values())), count, base=base, start=rng.choice([0, 0, F(49, 1000), F(7, 5)]))
    if rng.random() < .5:                      # the container may start before the first picture
        track = track.rebased(track.pts[0] * track.time_base - rng.choice([0, 0, F(1024, 48000), F(1, 10)]))
    return Source(track)


def random_plan(rng, sources, clips=6) -> Plan:
    fps, pieces = rng.choice(list(RATES.values())), []
    for _ in range(rng.randint(1, clips)):
        name = rng.choice(list(sources))
        track = sources[name].video
        stop = max(F(1, 4), track.stop)
        if rng.random() < .5:                  # on a picture edge, or a few milliseconds beside one
            begin = max(F(0), track.edge(rng.randrange(len(track))) + rng.choice([0, 0, 1, 2, 3, 5, -1, -2, -4]) * MS)
        else:
            begin = F(rng.randrange(int(stop * 1000) + 1), 1000)
        length = rng.choice([F(rng.randint(1, 40), 1000), F(rng.randint(20, 700), 1000), F(rng.randint(1, 30)) / fps])
        pieces.append((name, begin, begin + length, rng.choice(SPEEDS) if rng.random() < .4 else 1))
    plan = sequence(pieces, fps, gap=rng.choice([0, 0, 0, F(1, 250), F(1, 10)]))
    if rng.random() < .2:                      # a second layer over part of it
        begin = plan.duration * F(rng.randint(0, 8), 10)
        top = Clip(rng.choice(list(sources)), begin, begin + plan.duration / 5, F(1, 7), layer=1)
        plan = replace(plan, clips=plan.clips + (top,), duration=max(plan.duration, top.tl_out))
    if rng.random() < .3:                      # export only a part, from an instant between two frames
        first = plan.duration * F(rng.randint(1, 5), 10)
        plan = replace(plan, start=to_int(first / MS, NEAR_AWAY) * MS, duration=plan.duration - first)
    if rng.random() < .7:
        plan = stored(plan)
        if rng.random() < .3:                               # points that went through two roundings
            plan = replace(plan, quantum=2 * MS)
    return plan


def model_against_oracle(seed, seconds=12.):
    rng, stop = random.Random(seed), time.monotonic() + seconds
    out = Counter()
    differences = []
    while time.monotonic() < stop:
        sources = {name: random_source(rng) for name in 'AB'}
        plan = random_plan(rng, sources)
        if not plan.clips or plan.duration <= 0:
            continue
        out['plans'] += 1
        out['cuts'] += len(plan.clips)
        for rule in RULES:
            fast, slow = plan.pictures(sources, rule), oracle.pictures(plan, sources, rule)
            out['mappings'] += len(slow)
            if fast != slow:
                out['differences'] += 1
                if len(differences) < 3:
                    differences.append(dict(seed=seed, rule=rule, plan=str(plan)[:2000]))
    return dict(out, examples=differences)


# ---------------------------------------------------------------- editing keeps the picture

def edits_keep_content(seed, seconds=6.):
    """Razor cuts change nothing; a ripple delete shows exactly what stood after the hole."""
    rng, stop, out, wrong = random.Random(seed), time.monotonic() + seconds, Counter(), []
    while time.monotonic() < stop:
        sources = {name: random_source(rng) for name in 'AB'}
        plan = replace(random_plan(rng, sources), quantum=F(0))
        if not plan.clips or plan.duration < F(1, 10):
            continue
        plan = replace(plan, start=F(0))
        whole = plan.pictures(sources, START)
        cut = plan
        for _ in range(rng.randint(1, 5)):
            cut = split(cut, plan.duration * F(rng.randint(1, 999), 1000))
        same = [frame for _, frame in cut.pictures(sources, START)] == [frame for _, frame in whole]
        out['razor_mappings'] += len(whole)
        # Remove whole output frames, so that both lattices line up and can be compared one to one.
        count = plan.frame_count(START)
        a, b = sorted(rng.sample(range(count + 1), 2)) if count else (0, 0)
        if b - a < count and b > a:
            deleted = ripple_delete(plan, F(a) / plan.fps, F(b) / plan.fps)
            want = [frame for _, frame in whole[:a] + whole[b:]]
            got = [frame for _, frame in deleted.pictures(sources, START)]
            out['ripple_mappings'] += len(want)
            same = same and got[:len(want)] == want
        if not same:
            out['differences'] += 1
            if len(wrong) < 3:
                wrong.append(dict(seed=seed, plan=str(plan)[:2000], delete=[a, b]))
    return dict(out, examples=wrong)


# ---------------------------------------------------------------- one cut in every position of a frame

OFFSETS = [F(0), F(1, 10), F(1, 3), F(1, 2), F(2, 3), F(1), F(2), F(3), F(4), F(5)]      # ms after the edge
OFFSETS = sorted({-o for o in OFFSETS} | set(OFFSETS))


def boundary(rates):
    """Cuts at every offset from an edge, saved in milliseconds, judged under each rule.

    ``deleted``: a picture is shown that the exact cut does not contain at all.
    ``lost``: at equal rates, a picture that the exact cut keeps for more than half its time is not shown.
    ``sliver``: a picture is shown although less than a fifth of it was kept.
    """
    source_rate, project_rate = rates
    track = cfr(source_rate, 400)
    sources = {'S': Source(track)}
    equal, rows = source_rate == project_rate, []
    for offset in OFFSETS:
        for side in ('out', 'in'):
            tally = {rule: Counter() for rule in RULES}
            for k in range(12, 24):
                move = offset * MS
                if side == 'out':
                    first, second = (F(0), track.edge(k) + move), (track.edge(200), track.edge(210))
                else:
                    first, second = (F(0), track.edge(k)), (track.edge(200 + k) + move, track.edge(212 + k))
                exact = replace(sequence([('S', *first), ('S', *second)], project_rate), quantum=F(0))
                saved = stored(exact)
                for rule in RULES:
                    count = tally[rule]
                    count['cases'] += 1
                    shown = {(clip, frame) for clip, frame in saved.pictures(sources, rule) if clip >= 0}
                    for i, clip in enumerate(exact.clips):
                        mine = {frame for c, frame in shown if c == i}
                        share = {}
                        for frame in mine | set(range(max(0, track.held(clip.src_in) - 1), track.held(clip.src_out) + 2)):
                            low, high = track.interval(frame)
                            share[frame] = max(F(0), min(high, clip.src_out) - max(low, clip.src_in)) / (high - low)
                        count['deleted'] += any(share[f] == 0 for f in mine)
                        count['sliver'] += any(0 < share[f] < F(1, 5) for f in mine)
                        count['lost'] += equal and any(s > F(1, 2) and f not in mine for f, s in share.items())
            rows += [dict(source=str(source_rate), project=str(project_rate), offset_ms=float(offset), side=side,
                          rule=rule, **{k: tally[rule][k] for k in ('cases', 'deleted', 'lost', 'sliver')}) for rule in RULES]
    return rows


def boundary_table(rows) -> dict:
    """The boundary rows added up: by distance from the edge, and by frame rate for cuts on an edge."""
    fields, tables = ('cases', 'deleted', 'lost', 'sliver'), {}
    for row in rows:
        equal = row['source'] == row['project']
        keys = [('同幀率' if equal else '不同幀率', f"{row['offset_ms']:+.3g} ms", row['side'], row['rule'])]
        if equal and not row['offset_ms']:
            keys.append(('同幀率且切在邊緣', row['source'], row['side'], row['rule']))
        for table, *key in keys:
            total = tables.setdefault(table, {}).setdefault('|'.join(key), [0, 0, 0, 0])
            for i, name in enumerate(fields):
                total[i] += row[name]
    return dict(columns=fields, key='偏移或幀率|入點或出點|規則', **tables)


# ---------------------------------------------------------------- conversions and drift

def rescale_definition(seed, count=60_000):
    """``rescale`` against the defining inequalities of each rounding (no division involved)."""
    rng, wrong = random.Random(seed), 0
    bases = [MS, MPEG, US, F(1, 48000), F(1, 44100), F(1001, 30000), F(1001, 24000), F(1, 15360), F(1, 25)]
    for _ in range(count):
        ticks, source, target = rng.randrange(-10 ** 12, 10 ** 12) if rng.random() < .5 else rng.randrange(-5000, 5000), \
            rng.choice(bases), rng.choice(bases)
        mode = rng.choice(ROUNDINGS)
        got = rescale(ticks, source, target, mode)
        a, unit = ticks * source.numerator * target.denominator, source.denominator * target.numerator
        low, high = got * unit, got * unit
        ok = {FLOOR: low <= a < low + unit, CEIL: high - unit < a <= high,
              TRUNC: abs(low) <= abs(a) < abs(low) + unit and (low == 0 or (low < 0) == (a < 0)),
              AWAY: abs(high) - unit < abs(a) <= abs(high) and (high == 0 or (high < 0) == (a < 0)),
              NEAR_AWAY: 2 * abs(a - low) < unit or (2 * abs(a - low) == unit and abs(low) > abs(a)),
              NEAR_EVEN: 2 * abs(a - low) < unit or (2 * abs(a - low) == unit and got % 2 == 0)}[mode]
        wrong += not ok
    return dict(cases=count, differences=wrong)


def _chain(name, rate, frames, laps=20):
    """Send frame numbers through repeated conversions and report where they end up."""
    fps_text = float(f'{float(rate):.3f}')
    steps = {
        '毫秒四捨五入 → 格數四捨五入': lambda k: round(F(round(F(k * 1000) / rate)) * rate / 1000),
        '毫秒四捨五入 → 格數無條件捨去': lambda k: math.floor(F(round(F(k * 1000) / rate)) * rate / 1000),
        '毫秒無條件捨去 → 格數無條件捨去': lambda k: math.floor(F(math.floor(F(k * 1000) / rate)) * rate / 1000),
        '毫秒無條件進位 → 格數無條件捨去': lambda k: math.floor(F(math.ceil(F(k * 1000) / rate)) * rate / 1000),
        '浮點秒 int(t*fps)': lambda k: int(k / float(rate) * float(rate)),
        '浮點秒寫成 6 位小數再 int(t*fps)': lambda k: int(float(f'{k / float(rate):.6f}') * float(rate)),
        '幀率寫成 3 位小數，毫秒四捨五入': lambda k: round(round(k / float(rate) * 1000) / 1000 * fps_text),
        '90 kHz 四捨五入 → 格數四捨五入': lambda k: round(F(round(F(k * 90000) / rate)) * rate / 90000),
        '48 kHz 取樣四捨五入 → 格數四捨五入': lambda k: round(F(round(F(k * 48000) / rate)) * rate / 48000),
    }
    move = steps[name]
    first = worst = 0
    for k in frames:
        now = k
        for lap in range(laps):
            following = move(now)
            if lap == 0 and following != k:
                first += 1
            if following == now:
                break
            now = following
        worst = min(worst, now - k) if abs(now - k) > abs(worst) else worst
    return dict(chain=name, rate=str(rate), cases=len(frames), changed_once=first, worst_after_laps=worst, laps=laps)


CHAINS = ['毫秒四捨五入 → 格數四捨五入', '毫秒四捨五入 → 格數無條件捨去', '毫秒無條件捨去 → 格數無條件捨去',
          '毫秒無條件進位 → 格數無條件捨去', '浮點秒 int(t*fps)', '浮點秒寫成 6 位小數再 int(t*fps)',
          '幀率寫成 3 位小數，毫秒四捨五入', '90 kHz 四捨五入 → 格數四捨五入', '48 kHz 取樣四捨五入 → 格數四捨五入']


def chain(job):
    name, rate = job
    hours = int(6 * 3600 * RATES[rate])
    frames = list(range(0, 1200)) + list(range(hours - 600, hours)) + random.Random(name + rate).sample(range(hours), 700)
    return _chain(name, RATES[rate], frames)


def thousand_cuts(job):
    """Many short clips end to end: one shared lattice against rounding each clip's length."""
    rate, cuts, seed = job
    fps, rng = RATES[rate], random.Random(f'{rate}{cuts}{seed}')
    lengths = [F(rng.randint(40, 900), 1000) for _ in range(cuts)]
    now, lattice_worst, sums = F(0), F(0), {'round': 0, 'ceil': 0, 'floor': 0}
    worst = dict.fromkeys(sums, F(0))
    samples, sample_worst = 0, 0
    for length in lengths:
        now += length
        lattice_worst = max(lattice_worst, abs(F(to_int(now * fps, NEAR_AWAY)) / fps - now))
        for name, how in (('round', NEAR_AWAY), ('ceil', CEIL), ('floor', FLOOR)):
            sums[name] += to_int(length * fps, how)
            worst[name] = max(worst[name], abs(F(sums[name]) / fps - now))
        samples += to_int(length * 44100, NEAR_AWAY)
        sample_worst = max(sample_worst, abs(samples - now * 44100))
    ms = lambda value: round(float(value) * 1000, 2)
    return dict(rate=rate, cuts=cuts, cases=cuts * 5, seconds=round(float(now), 1), lattice_ms=ms(lattice_worst),
                rounded_ms=ms(worst['round']), ceiled_ms=ms(worst['ceil']), floored_ms=ms(worst['floor']),
                samples_44100=round(float(sample_worst), 2))


def speed_storage(job):
    """What saving a sped-up clip in milliseconds costs after repeated razor cuts."""
    speed, cuts = job
    rng, worst, source_steps = random.Random(f'{speed}{cuts}'), F(0), 0
    begin = F(rng.randint(0, 5000), 1000)
    now, chained = F(0), begin
    for _ in range(cuts):
        step = F(rng.randint(100, 900), 1000)
        now += step
        exact = begin + now * speed
        chained = to_int((chained + step * speed) / MS, NEAR_AWAY) * MS       # next piece starts where the last was saved
        worst = max(worst, abs(chained - exact))
        source_steps += 1
    once = max(abs(to_int((begin + t * speed) / MS, NEAR_AWAY) * MS - (begin + t * speed)) for t in (now, now / 3, now / 7))
    return dict(speed=str(speed), cuts=cuts, cases=source_steps, chained_ms=round(float(worst) * 1000, 2),
                from_origin_ms=round(float(once) * 1000, 2))


def container_clocks(job):
    """Error of storing a constant rate in a container clock, over six hours."""
    rate, base = job
    fps, hours = RATES[rate], int(6 * 3600 * RATES[rate])
    frames = list(range(0, 3000)) + list(range(hours - 3000, hours))
    worst = max(abs(F(rescale(k, 1 / fps, base)) * base - k / fps) for k in frames)
    return dict(rate=rate, base=str(base), cases=len(frames), worst_ms=round(float(worst) * 1000, 4),
                exact=all((k / fps / base).denominator == 1 for k in range(1, 5)))


def cue_edges(rate):
    """Captions saved as SRT (1 ms) or ASS (10 ms): how often the first visible frame moves."""
    fps, rows = RATES[rate], []
    rng = random.Random(rate)
    times = [F(k) / fps for k in range(1, 1500)]                          # cues that begin on a picture
    times += [F(rng.randrange(1, 10 ** 7), 1000) for _ in range(1500)]     # and anywhere
    for group, name in ((times[:1499], '對齊畫面的字幕'), (times[1499:], '任意毫秒的字幕')):
        for form, tick in (('SRT', MS), ('ASS', F(1, 100))):
            for how in (NEAR_AWAY, FLOOR):
                for rule in (START, SNAP):
                    plan = Plan(fps, (), 1)
                    early = late = 0
                    for time_ in group:
                        want = to_int(time_ * fps, CEIL)
                        got = plan.first_frame(to_int(time_ / tick, how) * tick, rule)
                        early += got < want
                        late += got > want
                    rows.append(dict(rate=rate, group=name, format=form, rounding=how, rule=rule, cases=len(group),
                                     early=early, late=late))
    return rows


# ---------------------------------------------------------------- everything

def ripple_phase(args):
    """Cut on the project's frames, delete, close up, save whole milliseconds: where is the end now?

    The sum of the rounded lengths replaces the sum of the true ones. Nothing is lost or repeated,
    but the clips behind drift against the project's frame times.
    """
    name, count, seed = args
    fps, rng, worst, total = RATES[name], random.Random(seed), Fraction(0), Fraction(0)
    laps = 20
    for _ in range(laps):
        off = Fraction(0)
        for _ in range(count):
            low = rng.randrange(0, 100000)
            high = low + rng.randrange(2, 400)
            off += (to_int(high / fps / MS, NEAR_AWAY) - to_int(low / fps / MS, NEAR_AWAY)) * MS - (high - low) / fps
        worst, total = max(worst, abs(off)), total + abs(off)
    return dict(fps=name, deletions=count, cases=laps * count, mean_ms=round(float(total / laps) * 1000, 3),
                worst_ms=round(float(worst) * 1000, 3), worst_frames=round(float(worst * fps), 3))


def run(seconds: float = 40., seed: int = 1) -> dict:
    """``seconds`` is the approximate total time; results depend only on seed and time spent."""
    count = pool.workers()
    share = max(2., seconds * .45)
    result, started = {}, time.monotonic()
    result['oracle'] = _total(pool.run(partial(model_against_oracle, seconds=share), [seed * 1000 + i for i in range(count)]))
    result['edits'] = _total(pool.run(partial(edits_keep_content, seconds=share / 3), [seed * 2000 + i for i in range(count)]))
    pairs = [(a, b) for a in RATES.values() for b in RATES.values()]
    result['boundary'] = [row for rows in _checked(pool.run(boundary, pairs)) for row in rows]
    result['rescale'] = _total(pool.run(rescale_definition, [seed * 3000 + i for i in range(count)]))
    result['chains'] = _checked(pool.run(chain, [(name, rate) for name in CHAINS for rate in RATES]))
    result['cuts'] = _checked(pool.run(thousand_cuts, [(rate, n, seed) for rate in RATES for n in (100, 1000, 5000)]))
    result['speed'] = _checked(pool.run(speed_storage, [(s, n) for s in SPEEDS for n in (10, 100, 1000)]))
    result['ripple'] = _checked(pool.run(ripple_phase, [(r, n, seed) for r in RATES for n in (10, 100, 1000)]))
    bases = (MS, MPEG, US, F(1, 10000), F(1, 15360))
    result['containers'] = _checked(pool.run(container_clocks, [(r, b) for r in RATES for b in bases]))
    result['cues'] = [row for rows in _checked(pool.run(cue_edges, list(RATES))) for row in rows]
    result['counts'] = dict(
        時間映射=result['oracle']['mappings'] + result['edits'].get('razor_mappings', 0) + result['edits'].get('ripple_mappings', 0),
        剪輯邊界=sum(r['cases'] for r in result['boundary']), 時間換算=result['rescale']['cases'] + sum(r['cases'] for r in result['chains'] + result['containers']),
        長剪輯=sum(r['cases'] for r in result['cuts'] + result['speed'] + result['ripple']), 字幕邊界=sum(r['cases'] for r in result['cues']))
    result['differences'] = result['oracle'].get('differences', 0) + result['edits'].get('differences', 0) + result['rescale']['differences']
    result['seconds'], result['seed'] = round(time.monotonic() - started, 1), seed
    return result


def _checked(rows):
    failed = [r for r in rows if isinstance(r, dict) and 'error' in r]
    if failed:
        raise RuntimeError(f'{len(failed)} 個計算工作失敗：{failed[0]["error"]}\n{failed[0].get("trace", "")}')
    return rows


def _total(rows):
    out, examples = Counter(), []
    for row in _checked(rows):
        examples += row.pop('examples', [])
        out.update(row)
    return dict(out, examples=examples)
