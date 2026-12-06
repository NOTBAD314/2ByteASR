"""Built-in looks for the 调色 page (2026-12-05).

User: "如果本身能直接加上 looks 插件就更好了". Third-party plugins (Magic Bullet Looks and the
like) are not supported; a look here is a preset of the grade parameters the engine already
has (basic, wheels, HSL, curves). Applying one blends it over the clip's current grade by a
strength, so the project format does not change: what is stored is the ordinary grade.
"""
from __future__ import annotations

from copy import deepcopy

from .color_grading_engine import BASIC, CHANNELS, HUES, WHEELS

# (id, name, partial grade). Values are within the engine's ranges.
LOOKS = (
    ('film-warm', '胶片暖调', {
        'temperature': .25, 'tint': .04, 'contrast': .12, 'highlights': -.15, 'shadows': .1, 'blacks': .06,
        'saturation': -.08, 'lift': [.025, .012, -.01]}),
    ('teal-orange', '青橙电影', {
        'temperature': .08, 'contrast': .2, 'saturation': .08, 'lift': [-.02, .01, .045],
        'gain': [1.06, 1.0, .92], 'hsl': {'yellow': [0, .12, 0], 'cyan': [0, .15, 0], 'blue': [-10, .05, 0]}}),
    ('faded-vintage', '褪色复古', {
        'temperature': .15, 'contrast': -.2, 'blacks': .2, 'saturation': -.3, 'lift': [.06, .05, .03],
        'curves': {'blue': [[0., .06], [1., .93]]}}),
    ('cold-blue', '冷峻蓝调', {
        'temperature': -.35, 'tint': -.05, 'contrast': .15, 'saturation': -.15, 'gain': [.96, 1.0, 1.06]}),
    ('mono-punch', '黑白高反', {
        'saturation': -1., 'vibrance': -1., 'contrast': .4, 'whites': .15, 'blacks': -.15}),
    ('fresh-japan', '日系清新', {
        'exposure': .3, 'contrast': -.15, 'highlights': -.1, 'shadows': .25, 'saturation': -.15,
        'temperature': -.08, 'tint': -.05, 'lift': [0., .02, .03], 'hsl': {'green': [15, -.1, .05]}}),
    ('cyber-neon', '赛博霓虹', {
        'tint': .25, 'contrast': .25, 'vibrance': .4, 'saturation': .2, 'lift': [.02, -.02, .06],
        'gain': [1.05, .95, 1.1], 'hsl': {'blue': [0, .3, 0], 'magenta': [0, .3, 0]}}),
)
BY_ID = {look_id: (name, spec) for look_id, name, spec in LOOKS}


def _clamp(value, low, high):
    return max(low, min(high, float(value)))


def blend(base: dict, look: dict, strength: float) -> dict:
    """``base`` grade with ``look`` laid over it at ``strength`` (0–1). Returns a new draft."""
    s = _clamp(strength, 0., 1.)
    out = deepcopy(base or {})
    for name, (low, high) in BASIC.items():
        if name in look:
            value = float(out.get(name, 0.)) + s * float(look[name])
            if abs(value) < 1e-6:
                out.pop(name, None)
            else:
                out[name] = round(_clamp(value, low, high), 4)
    for name, (neutral, low, high) in WHEELS.items():
        if name in look:
            current = list(out.get(name) or [neutral] * 3)
            out[name] = [round(_clamp(c + s * (float(v) - neutral), low, high), 4) for c, v in zip(current, look[name])]
    for hue, values in (look.get('hsl') or {}).items():
        if hue not in HUES:
            continue
        current = list((out.get('hsl') or {}).get(hue) or [0., 0., 0.])
        bounds = ((-180, 180), (-1, 1), (-1, 1))
        mixed = [round(_clamp(c + s * float(v), *b), 4) for c, v, b in zip(current, values, bounds)]
        out.setdefault('hsl', {})[hue] = mixed
    for channel, points in (look.get('curves') or {}).items():
        if channel not in CHANNELS:
            continue
        # The look's curve, pulled toward the diagonal by the strength.
        out.setdefault('curves', {})[channel] = [[float(x), round(float(x) + s * (float(y) - float(x)), 4)]
                                                 for x, y in points]
    return out
