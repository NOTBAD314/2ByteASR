"""Make an AI drawing's numbers fit before the strict validators read them.

``precision_vector.number`` refuses a whole drawing for one value out of range, which is right for the last
gate and wrong for the first: a layer written with ``opacity: 0.03`` used to throw away a paid answer
(2026-12-31, 「opacity 必须在 0.06–1 之间」). Here a finite number is moved to the nearest allowed value and an
unreadable one falls back to the tool's own default. Counts, budgets, paths, colours and names stay with the
validators: those protect the renderer, and no nearest value says what the author meant.
"""
from __future__ import annotations

import math
import re

from .precision_geometry import component

VISIBLE = .06           # the validators' floor for any layer
READABLE = .16          # validate_layers: below this a layer is not the subject
SUBJECT = .5            # focus_design.classify: a main outline fainter than this is only decoration
# name: (low, high). The same limits as precision_vector, precision_geometry, precision_paint and precision_score;
# a radius starts at 3 because the default half-width is taken from it.
LAYER = {'r': (3, 570), 'inner': (0, 570), 'width': (.5, 360), 'sweep': (.5, 359.99), 'line': (.45, 12),
         'opacity': (VISIBLE, 1), 'x': (-560, 560), 'y': (-215, 215), 'bevel': (0, 1)}
ASSEMBLY = {'r': (2, 240), 'width': (2, 570), 'curl': (.4, 1.2), 'falloff': (0, 1.25), 'tines': (1, 4), 'gap': (5, 38),
            'pitch': (6, 26), 'mesh': (0, 1), 'cut': (0, 1), 'rake': (0, 38), 'asym': (-.3, .3), 'brow': (0, 1),
            'antenna': (0, 1), 'taper': (.25, 1.35), 'reach': (.65, 1.3), 'offset': (-60, 60), 'notch': (0, 1),
            'splay': (28, 68), 'sweep': (40, 300)}
COUNTS = {'vault': (3, 9), 'crystal': (4, 10), 'lattice': (6, 24), 'chronograph': (12, 96)}
STYLE = {'tilt': (-18, 18), 'edge': (1, 7), 'size': (58, 142), 'spacing': (-3, 25), 'zoom': (.65, 1.24),
         'angle': (-80, 160), 'stress': (1, 8)}
SCORE = {'build': (600, 1600), 'resolve': (360, 1000), 'textAt': (.08, .56), 'drift': (-145, 145),
         'pulseMs': (900, 2350), 'ignition': (.36, .5)}
PART = {'at': (0, .84), 'span': (.1, 1), 'turn': (-3600, 3600)}
WHOLE = {'n', 'tines', 'stress'}
SHARE = {'at', 'span', 'textAt', 'ignition'}        # may arrive as a percentage
MILLISECONDS = {'build', 'resolve', 'pulseMs'}      # may arrive in seconds
_CODE = re.compile(r'[(){}<>;:\\]')
_TEXT = re.compile(r'\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*(%|ms|s|deg|px|em|°|度)?\s*', re.I)


def finite(value):
    """The number written in ``value``, or None. ``"0.5"``, ``"12px"`` and ``"80%"`` are numbers an AI means."""
    if isinstance(value, str):
        found = _TEXT.fullmatch(value)
        if not found:
            return None
        value = float(found[1])*({'%': .01, 's': 1000}.get((found[2] or '').lower(), 1))
        if value.is_integer():
            value = int(value)
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    return value


def _fit(row, key, low, high, where, notes):
    if key not in row:
        return
    given = row[key]
    value = finite(given)
    if value is None:
        if isinstance(given, str) and _CODE.search(given):
            return      # Not a clumsy number but something else: the validator refuses it.
        del row[key]
        notes.append(dict(path=where+key, given=str(given)[:40], used='默认值'))
        return
    if key in SHARE and 5 <= value <= 100:
        value /= 100
    elif key in MILLISECONDS and 0 < value < 20:
        value *= 1000
    if key in WHOLE:
        value = round(value)
    row[key] = value = min(high, max(low, value))
    if value != given:
        notes.append(dict(path=where+key, given=given if type(given) in (int, float) and math.isfinite(given) else str(given)[:40], used=value))


def _turned(row, key, half, where, notes):
    """A direction keeps its bearing: 400° is 40°, not the limit."""
    value = finite(row.get(key))
    if key in row and value is not None and abs(value) > half:
        turned = math.fmod(value, 360)
        if abs(turned) > half:
            turned -= math.copysign(360, turned)
        notes.append(dict(path=where+key, given=value, used=turned))
        row[key] = turned
    else:
        _fit(row, key, -half, half, where, notes)


def _path(text, where, notes):
    """Points beyond the picture come back to its outer edge (±700 against a ±600 canvas)."""
    if not isinstance(text, str) or len(text) > 500:
        return text
    moved = []

    def near(match):
        value = float(match[0])
        if 700 < abs(value) <= 2100:
            moved.append(value)
            return ('-' if value < 0 else '+' if match[0][0] == '+' else '')+'700'
        return match[0]
    result = re.sub(r'[+-]?(?:\d+\.?\d*|\.\d+)', near, text)
    if moved:
        notes.append(dict(path=where, given=moved[0], used=math.copysign(700, moved[0])))
    return result


def _pitch(row, where, notes):
    """Dots keep their count and fit the canvas; the grid changes, never the drawing."""
    pitch = row.get('pitch', 12)
    if row['kind'] == 'compound':
        low, high = 6, 70
        need = max(low, row.get('r', 120)/10.4)
        fitted = min(high, max(need, pitch))
    else:
        bits = row.get('bits')
        low, high = 4, 60
        if isinstance(bits, list) and bits and all(isinstance(line, str) for line in bits):
            high = min(high, 480/len(bits), 1200/max(1, *(len(line) for line in bits)))
        fitted = max(low, min(high, pitch))
    if fitted != pitch:
        row['pitch'] = fitted
        notes.append(dict(path=where+'pitch', given=pitch, used=fitted))


def tame_layer(row, notes=None):
    """One layer on its own, as a local edit sends it: too faint becomes the faintest that shows."""
    notes = [] if notes is None else notes
    row = _layer_numbers(row, 0, notes)
    if isinstance(row, dict):
        _fit(row, 'opacity', VISIBLE, 1, 'layers[0].', notes)
    return row


def _layer_numbers(row, index, notes):
    """A copy whose numbers the drawing tools accept. Anything but numbers is untouched."""
    if not isinstance(row, dict):
        return row
    row, where = dict(row), f'layers[{index}].'
    assembled = component(row)
    limits = dict(LAYER, **(ASSEMBLY if assembled else {}))
    kind = row.get('kind')
    for key, (low, high) in limits.items():
        if key == 'opacity':
            continue
        _fit(row, key, low, high, where, notes)
    _turned(row, 'angle', 360, where, notes)
    _turned(row, 'gradientAngle', 180, where, notes)
    _turned(row, 'hand', 180, where, notes)
    if assembled in COUNTS:
        _fit(row, 'n', *COUNTS[assembled], where, notes)
    elif kind in ('matrix', 'compound'):
        _fit(row, 'n', 1, 1, where, notes)
    else:
        _fit(row, 'n', 1, 96 if kind == 'ticks' else 24, where, notes)
    if kind in ('matrix', 'compound'):
        _fit(row, 'pitch', 0, 600, where, notes)
        _pitch(row, where, notes)
    if kind in ('filigree', 'branch', 'ray') and not assembled:
        outer = row.get('r', 120)
        if row.get('inner', 0) > outer-.1:
            notes.append(dict(path=where+'inner', given=row['inner'], used=outer-.1))
            row['inner'] = outer-.1
    if 'gradientAlpha' in row:
        alphas = row['gradientAlpha']
        values = [finite(a) for a in alphas] if isinstance(alphas, list) else [None]
        stops = row.get('gradient')
        if None in values or (isinstance(stops, list) and len(stops) != len(values)):
            del row['gradientAlpha']
            notes.append(dict(path=where+'gradientAlpha', given=str(alphas)[:40], used='默认值'))
        else:
            fitted = [min(1, max(0, a)) for a in values]
            if fitted != alphas:
                notes.append(dict(path=where+'gradientAlpha', given=str(alphas)[:40], used=fitted))
                row['gradientAlpha'] = fitted
    for key in ('d', 'clip'):
        if key in row:
            row[key] = _path(row[key], where+key, notes)
    return row


def _opacity(rows, revealed, focus, notes):
    """Which layers stay, and how clearly they show. The numbers decide only faintness, never the subject.

    ``opacity: 0`` on a layer with its own entrance means "it starts hidden", because the entrance is what
    shows it; on a layer without one it means the layer is not in the picture."""
    seen = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or 'opacity' not in row:
            seen.append(1.)
            continue
        value = finite(row['opacity'])
        if value is None:
            value = 1.
        elif 5 <= value <= 100:                 # written as a percentage
            value /= 100
        seen.append(max(0., min(1., value)))
    strongest = max(seen, default=0.)
    kept = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or 'opacity' not in row:
            kept.append(i)
            continue
        value = seen[i]
        if strongest < READABLE:
            # Nothing would be readable: keep the author's order of strength, at full strength.
            value = value/strongest if strongest > 0 else 1.
        elif value <= 0:
            if i != focus and i not in revealed:
                notes.append(dict(path=f'layers[{i}].opacity', given=row['opacity'], used='去掉看不见的图层'))
                continue
            value = 1.
        if i == focus and value < SUBJECT:
            value = SUBJECT
        value = max(VISIBLE, value)
        if type(row['opacity']) not in (int, float) or value != row['opacity']:
            notes.append(dict(path=f'layers[{i}].opacity', given=str(row['opacity'])[:40], used=round(value, 4)))
            row['opacity'] = value
        kept.append(i)
    return kept


def part_index(part, position, total):
    value = part.get('i', part.get('layer'))
    return value if type(value) is int and 0 <= value < total else position if value is None else None


def tame_layers(rows, parts=None, notes=None, *, one_subject=False):
    """``(rows, parts)`` with usable numbers. A dropped layer takes its movement along; the others keep theirs.

    ``one_subject``: the first layer is the subject when none says so (focus_design.classify's own rule)."""
    notes = [] if notes is None else notes
    if not isinstance(rows, list) or not rows:
        return rows, parts
    total = len(rows)
    rows = [_layer_numbers(row, i, notes) for i, row in enumerate(rows)]
    named = [i for i, row in enumerate(rows) if isinstance(row, dict) and row.get('role') == 'focus']
    if not named and one_subject:
        named = [i for i, row in enumerate(rows) if isinstance(row, dict) and row.get('kind') == 'visor'] or [0]
    listed = [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []
    revealed = {part_index(p, n, total) for n, p in enumerate(listed) if p.get('action')}
    revealed |= {i for i, row in enumerate(rows) if isinstance(row, dict) and row.get('action')}
    kept = _opacity(rows, revealed, named[0] if named else None, notes)
    if len(kept) == total:
        return rows, parts
    where = {old: new for new, old in enumerate(kept)}
    if listed and len(listed) == len(parts):
        moved = []
        for n, part in enumerate(parts):
            old = part_index(part, n, total)
            if old is None:
                moved.append(part)              # an invalid number is for the validator to name
            elif old in where:
                part = dict(part)
                for key in ('i', 'layer'):
                    if key in part:
                        part[key] = where[old]
                moved.append(part)
        parts = moved
    return [rows[i] for i in kept], parts


def tame_style(style, notes=None, ranges=()):
    """``ranges``: limits that differ from STYLE, for a design whose own code allows more."""
    notes = [] if notes is None else notes
    if not isinstance(style, dict):
        return style
    style = dict(style)
    for key, (low, high) in {**STYLE, **dict(ranges)}.items():
        _fit(style, key, low, high, 'style.', notes)
    return style


def _numbered(parts, total):
    """Layer numbers as whole numbers; a list counted 1…n against n layers is counted from 0."""
    parts = [dict(p) if isinstance(p, dict) else p for p in parts]
    for part in parts:
        for key in ('i', 'layer'):
            value = finite(part.get(key)) if isinstance(part, dict) else None
            if value is not None and value == int(value):
                part[key] = int(value)
    for key in ('i', 'layer'):
        given = [p.get(key) for p in parts if isinstance(p, dict)]
        if (total and len(given) == len(parts) and given and all(type(v) is int and 1 <= v <= total for v in given)
                and len(set(given)) == len(given) and max(given) == total):
            for part in parts:
                part[key] -= 1
    return parts


def tame_score(score, notes=None, total=0, ranges=()):
    """``total``: how many layers the movements belong to, when that is known."""
    notes = [] if notes is None else notes
    if not isinstance(score, dict):
        return score
    score = dict(score)
    for key, (low, high) in {**SCORE, **dict(ranges)}.items():
        _fit(score, key, low, high, 'score.', notes)
    if isinstance(score.get('parts'), list):
        parts = []
        for n, part in enumerate(_numbered(score['parts'], total)):
            if isinstance(part, dict):
                for key, (low, high) in PART.items():
                    _fit(part, key, low, high, f'score.parts[{n}].', notes)
            parts.append(part)
        score['parts'] = parts
    return score


def tame_scene(layers, style, score, notes=None):
    notes = [] if notes is None else notes
    score = tame_score(score, notes, len(layers) if isinstance(layers, list) else 0)
    if not isinstance(score, dict):
        return tame_layers(layers, None, notes)[0], tame_style(style, notes), score
    layers, parts = tame_layers(layers, score.get('parts'), notes)
    if parts is not score.get('parts'):
        score['parts'] = parts
    return layers, tame_style(style, notes), score


def summary(notes):
    """One line for the receipt: what was given and what is used instead."""
    return '；'.join(f"{n['path']} {n['given']} → {n['used']}" for n in notes[:12])
