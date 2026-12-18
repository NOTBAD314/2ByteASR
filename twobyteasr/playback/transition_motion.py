"""How transitions move in time, and how the 运镜 camera transitions move the picture (2026-12-18).

User (12-18): the transitions were stiff, ugly and flickered. Every preset ran at constant speed; the camera moves
drew the leaving picture over an unmoved copy of itself (a still strip showed at the edges), the centred moves
cross-faded two pictures for the whole transition, and the arriving picture started as a small box.

Now:

* ``ease`` gives every other preset a curve (dissolves and wipes ease in and out, sweeps accelerate and settle).
* The camera transitions in ``MOTIONS`` describe each side as a ``Pose`` (scale, rotation, offset, aspect, light) at
  a moment. A picture is the average of the poses at a few moments around the current one: motion blur that follows
  the real path, as long as the move is fast. What the move uncovers shows the picture's mirror image, never a still
  copy; a card that turns or recedes shows what is behind it. Moves through the centre change picture at their
  fastest point (a short cross-fade there); slides keep both pictures side by side.

``video_effects_engine`` (CPU: export, fallback) and ``effect_shaders`` (GPU preview, ``t:motion``) take their numbers
from ``spec``, so both draw the same transition. One pose is read bilinearly; a blurred picture reads each of its
taps at the nearest pixel (the average hides the steps, and the CPU stays fast enough for export).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

# Presets whose own curves bounce or step: they keep plain time.
LINEAR = frozenset(('blinds_switch',))
SLIDES = frozenset(('impact_push', 'impact_whip', 'stretch_slide', 'travel_motion', 'tween_transition', 'roll_slide',
                    'film_roll'))
CENTRED = frozenset(('impact_spin', 'impact_zoom', 'pull_motion', 'motion_camera'))
ENTRANCES = frozenset(('spring_motion', 'pop_motion'))
CARDS = ENTRANCES | frozenset(('flip_motion', 'spin_3d', 'spinback_3d'))       # show what is behind them
FOLDS = frozenset(('roll_3d', 'fold_motion'))       # two faces of a turning box, side by side
MOTIONS = SLIDES | CENTRED | CARDS | FOLDS | frozenset(('shake_transition', 'elastic_zoom_cut'))
OLD_DEFAULT_ANGLE = 18.     # until 2026-12-18 every 运镜 transition was saved with 18°, which pushed on a slant
MOST_TAPS = 8
SHARP_TAPS = 1              # one pose is read bilinearly; taps of a blur at the nearest pixel, after a box blur
TAPS_PER_WIDTH = 48.        # taps follow the move as a share of the picture: the same count at every size
MOST_BLUR = 48.             # pixels of box blur at most (a face turned almost edge-on)


def smooth(p):
    return p * p * (3 - 2 * p)


def sigmoid(p, steep):
    """0 → 0, 1 → 1; ``steep`` sets how much of the travel happens in the middle."""
    return .5 + .5 * math.tanh(steep * (p - .5)) / math.tanh(steep * .5)


def ease(name, family, p):
    """The progress a non-camera preset draws at (keyframed parameters are still read at plain time)."""
    if name in MOTIONS or name in LINEAR or p <= 0. or p >= 1.:
        return p
    if family == 'move':
        return sigmoid(p, 7. if name == 'rgb_whip' else 5.)
    if family == 'wipe':
        return sigmoid(p, 4.)
    return smooth(p)


def angle(values):
    """The 角度 in radians; the old 18° default counts as straight."""
    value = float(values.get('angle', 0.) or 0.)
    return math.radians(0. if value == OLD_DEFAULT_ANGLE else value)


def swap(p, middle=.5, width=.12):
    """The arriving picture's share when a move changes picture at its fastest point."""
    return smooth(min(1., max(0., (p - middle + width / 2) / width)))


@dataclass(frozen=True)
class Pose:
    scale: float = 1.
    rotation: float = 0.
    x: float = 0.
    y: float = 0.
    aspect: float = 1.
    light: float = 1.

    def numbers(self):
        return (self.scale, self.rotation, self.x, self.y, self.aspect)

    def mixed(self, other, k):
        return Pose(*(a + (b - a) * k for a, b in zip(self.numbers(), other.numbers())), self.light)


@dataclass(frozen=True)
class Spec:
    first: Pose
    last: Pose
    taps: int
    mask: float
    mirror: bool
    light: float
    blur: tuple = (0., 0.)      # box blur before the taps (radius in pixels, x and y)

    def poses(self):
        if self.taps <= 1:
            return [self.first]
        return [self.first.mixed(self.last, (k + .5) / self.taps) for k in range(self.taps)]


def _bounce(p, amount):
    """Drops in by a fifth of the time, overshoots once (drawn as a stretch) and is still by about 60 %.

    2026-12-18: the first version overshot slowly and stayed past its place for half the transition, leaving a
    strip of the old picture that looked like a fault. The bounce is now short, its height follows the strength
    (about 14 % of the picture at the default), and there is no second swing that would open a strip below."""
    springy = 1 - math.exp(-4.5 * p) * math.cos(8. * p) * (1 - p ** 4)
    if p < math.pi / 16:            # still falling into place
        return springy
    return 1 + amount * max(0., springy - 1)


def _back(p, amount):
    over = 1.1 + .9 * amount
    q = p - 1
    return 1 + (over + 1) * q ** 3 + over * q ** 2


def pose(name, incoming, p, values):
    """Where one side is at progress ``p`` (clamped to 0–1)."""
    power = float(values.get('amount', .72))
    p = min(1., max(0., p))
    if name in SLIDES:
        e = sigmoid(p, 8. + 4. * power if name == 'impact_whip' else 5.5)
        t = e - 1 if incoming else e
        turn = angle(values) + math.radians({'travel_motion': 35., 'film_roll': -90.}.get(name, 0.))
        dx, dy = math.cos(turn), math.sin(turn)
        reach = max(abs(dx), abs(dy))           # on a slant too, the picture starts and ends wholly outside
        dx, dy = dx / reach, dy / reach
        bump = math.sin(math.pi * e)
        if name == 'travel_motion':
            return Pose(scale=1 - .16 * power * bump, x=t * dx, y=t * dy)
        if name == 'tween_transition':
            s = 1 - .24 * power * bump
            return Pose(scale=s, x=t * dx * s, y=t * dy * s)
        if name == 'stretch_slide':
            return Pose(x=t * dx, y=t * dy, aspect=1 + .55 * power * bump)
        if name == 'roll_slide':
            return Pose(x=t * dx, y=t * dy, rotation=t * (.5 + .7 * power), scale=1 - .12 * bump)
        return Pose(x=t * dx, y=t * dy)
    if name in CENTRED:
        e = sigmoid(p, 6.)
        t = e - 1 if incoming else e
        if name == 'impact_spin':
            return Pose(rotation=t * (1.2 + 1.4 * power), scale=1 + .3 * power * math.sin(math.pi * e))
        reach = .9 + .9 * power
        # the side that would shrink below its frame travels less: fewer mirrored copies around it
        if name == 'impact_zoom':
            return Pose(scale=math.exp(t * reach * (.45 if incoming else 1.)))
        if name == 'pull_motion':
            return Pose(scale=math.exp(-t * reach * (1. if incoming else .45)))
        return Pose(scale=math.exp(t * reach * (.36 if incoming else .8)), rotation=t * (.25 + .45 * power), x=t * .05)
    if name in ENTRANCES:
        q = min(1., p / .65)
        if not incoming:
            return Pose(light=1 - .4 * smooth(q))       # it only darkens: no edge shows around it
        if name == 'spring_motion':
            drop = _bounce(p, power)
            if drop <= 1:
                return Pose(y=drop - 1)
            # past its place it stretches downwards from the top edge and springs back (squash and stretch):
            # moving past would uncover a strip of the old picture
            return Pose(scale=drop, aspect=1 / drop, y=(drop - 1) / 2)
        return Pose(scale=.45 + .55 * _back(q, power))
    if name == 'spinback_3d':
        e = sigmoid(p, 5.)
        if not incoming:
            return Pose(rotation=-1.7 * e, scale=1 - .55 * e, light=1 - .45 * e)
        q = min(1., max(0., (p - .38) / .62))
        return Pose(rotation=1.7 * (1 - smooth(min(1., q / .7))), scale=.45 + .55 * _back(q, power))
    if name in FOLDS:
        e = sigmoid(p, 5.)
        share = max(.004, e if incoming else 1 - e)
        place = (1 - share) / 2 if incoming else -e / 2
        light = .55 + .45 * share
        if name == 'roll_3d':
            return Pose(scale=share, aspect=1 / share, y=place, light=light)
        return Pose(aspect=share, x=place, light=light)
    if name == 'shake_transition':
        reach = (.025 + .05 * power) * math.sin(math.pi * p) ** .7
        return Pose(x=reach * math.sin(p * 57.), y=reach * .6 * math.cos(p * 73. + 1.),
                    rotation=reach * .6 * math.sin(p * 41. + .5), scale=1 + 2.2 * reach)
    if name in ('flip_motion', 'spin_3d'):
        e = sigmoid(p, 5.)
        turn = math.pi * (max(e, .5) - 1 if incoming else min(e, .5))
        if name == 'spin_3d':
            return Pose(aspect=max(.015, abs(math.cos(turn))), scale=1 - .22 * math.sin(math.pi * e),
                        rotation=.1 * power * math.sin(2 * turn), light=.45 + .55 * abs(math.cos(turn)))
        return Pose(aspect=max(.015, abs(math.cos(turn))), scale=1 - .1 * math.sin(math.pi * e),
                    light=.55 + .45 * abs(math.cos(turn)))
    if name == 'elastic_zoom_cut':
        if incoming:
            settle = min(1., max(0., (p - .45) / .55))
            return Pose(scale=1 + (.45 + .3 * power) * math.exp(-4.5 * settle) * abs(math.cos(10 * settle)))
        return Pose(scale=1 + (.9 + .6 * power) * p * p)
    raise KeyError(name)


def mask(name, p):
    """How much of the arriving side shows."""
    if name in SLIDES or name in FOLDS or name == 'spring_motion':
        return 1.
    if name == 'pop_motion':
        return smooth(min(1., p / .12))
    if name == 'spinback_3d':
        return smooth(min(1., max(0., (p - .38) / .14)))
    if name in ('flip_motion', 'spin_3d'):
        return swap(sigmoid(p, 5.), width=.02)
    if name == 'elastic_zoom_cut':
        return smooth(min(1., max(0., (p - .45) / .06)))
    return swap(p)


def mirrored(name, incoming):
    """What the move uncovers: the picture's mirror image (True) or what lies behind it."""
    if name in CARDS:
        return False
    return not (incoming and (name in SLIDES or name in FOLDS))


def _shutter(name, values):
    power = float(values.get('amount', .72))
    if name == 'impact_whip':
        return .025 + .02 * power
    if name == 'shake_transition':
        return .012
    return .012 + .01 * power


def coefficients(size, item):
    """PIL's AFFINE numbers for a pose (output pixel → source pixel)."""
    width, height = size
    cosine, sine = math.cos(item.rotation), math.sin(item.rotation)
    centre_x, centre_y = width * (.5 + item.x), height * (.5 + item.y)
    first, second = cosine / (item.scale * item.aspect), sine / (item.scale * item.aspect)
    third, fourth = -sine / item.scale, cosine / item.scale
    return (first, second, width / 2 - first * centre_x - second * centre_y,
            third, fourth, height / 2 - third * centre_x - fourth * centre_y)


def _reach(size, item):
    """Where the picture's corners read from."""
    a, b, c, d, e, f = coefficients(size, item)
    return [(a * x + b * y + c, d * x + e * y + f) for x in (0, size[0]) for y in (0, size[1])]


def _shown(size, item):
    """Where the picture's corners and centre land on screen."""
    a, b, c, d, e, f = coefficients(size, item)
    det = a * e - b * d
    width, height = size
    return [((e * (x - c) - b * (y - f)) / det, (a * (y - f) - d * (x - c)) / det)
            for x, y in ((0, 0), (width, 0), (0, height), (width, height), (width / 2, height / 2))]


def spec(name, incoming, p, values, size):
    """The numbers both renderers use for one side at progress ``p``."""
    gap = _shutter(name, values)
    first, last = pose(name, incoming, p - gap, values), pose(name, incoming, p + gap, values)
    moved = max(math.hypot(x1 - x2, y1 - y2) for (x1, y1), (x2, y2) in zip(_shown(size, first), _shown(size, last)))
    taps = max(1, min(MOST_TAPS, math.ceil(moved / max(1, size[0]) * TAPS_PER_WIDTH)))
    middle = pose(name, incoming, p, values)
    if taps == 1:
        first = last = middle
    blur = (0., 0.)
    if taps > SHARP_TAPS:
        # what lies between two taps on screen, in the picture's own pixels: along a slide's way,
        # a little all round for turns and zooms
        radius = max(.5, (moved / taps - 1) / 2)
        wide, tall = middle.scale * middle.aspect, middle.scale
        if name in SLIDES:
            turn = angle(values) + math.radians({'travel_motion': 35., 'film_roll': -90.}.get(name, 0.))
            reach = (radius * abs(math.cos(turn)) / wide, radius * abs(math.sin(turn)) / tall)
        else:
            reach = (radius * .6 / wide, radius * .6 / tall)
        blur = tuple(round(min(MOST_BLUR, r), 2) if r >= .25 else 0. for r in reach)
    return Spec(first, last, taps, mask(name, p), mirrored(name, incoming), middle.light, blur)


def covers(spec_, size):
    """Whether an opaque picture stays opaque: every tap reads inside the mirrored picture."""
    if not spec_.mirror:
        return False
    width, height = size
    return all(-width < x < 2 * width - 1 and -height < y < 2 * height - 1
               for item in (spec_.first, spec_.last) for x, y in _reach(size, item))


def opaque(image):
    return image.mode == 'RGB' or image.getchannel('A').getextrema()[0] == 255


def render(image, spec_):
    """The CPU picture for one side (RGBA in, RGBA of the same size out)."""
    from PIL import Image, ImageFilter
    width, height = image.size
    poses = spec_.poses()
    premultiplied = image.convert('RGBa')
    if any(spec_.blur) and opaque(image):
        # the GPU's 'box' pass has the same weights (whole pixels, then the fraction one further)
        premultiplied = premultiplied.filter(ImageFilter.BoxBlur(spec_.blur))
    if spec_.mirror:
        xs, ys = zip(*(point for item in poses for point in _reach(image.size, item)))
        left = min(width, max(0, math.ceil(-min(xs)) + 2))
        right = min(width, max(0, math.ceil(max(xs) - width) + 2))
        top = min(height, max(0, math.ceil(-min(ys)) + 2))
        bottom = min(height, max(0, math.ceil(max(ys) - height) + 2))
        if left or right or top or bottom:
            premultiplied = Image.frombuffer('RGBa', (width + left + right, height + top + bottom), np.ascontiguousarray(
                np.pad(np.asarray(premultiplied), ((top, bottom), (left, right), (0, 0)), mode='symmetric')),
                'raw', 'RGBa', 0, 1)
        shift = (left, top)
    else:
        shift = (0, 0)
    sampling = Image.Resampling.BILINEAR if len(poses) <= SHARP_TAPS else Image.Resampling.NEAREST
    total = None
    for item in poses:
        a, b, c, d, e, f = coefficients(image.size, item)
        moved = np.asarray(premultiplied.transform(image.size, Image.Transform.AFFINE,
                                                   (a, b, c + shift[0], d, e, f + shift[1]), sampling))
        total = moved.astype(np.uint16) if total is None else np.add(total, moved, out=total, casting='unsafe')
    count = len(poses)
    alpha = total[..., 3]
    out = np.empty((height, width, 4), np.uint8)
    colour = total[..., :3].astype(np.float32)
    if int(alpha.min()) == 255 * count:
        colour *= np.float32(spec_.light / count)
        out[..., 3] = 255
    else:
        colour *= (np.float32(255. * spec_.light) / np.maximum(alpha, 1).astype(np.float32))[..., None]
        out[..., 3] = alpha.astype(np.float32) / np.float32(count) + np.float32(.004)
    colour += np.float32(.004)
    np.minimum(colour, 255, out=colour)
    out[..., :3] = colour
    return Image.fromarray(out, 'RGBA')


def uniforms(spec_):
    """``t:motion``'s numbers: both poses, taps, mask, mirror, light."""
    return (*spec_.first.numbers(), *spec_.last.numbers(), float(spec_.taps), float(spec_.mask), float(spec_.mirror),
            float(spec_.light))


# HLSL: u[0..4] first pose, u[5..9] last pose, u[10] taps, u[11] mask, u[12] mirror, u[13] light, u[23] incoming.
# A mirrored picture is read as numpy's 'symmetric' padding by its own size on every side, as ``render`` pads it.
SHADER = '''float n=max(1.,u[10]);bool m=u[12]>.5;float2 W=size,lo=m?-W:(float2)0.,hi=m?2.*W:W,p=(float2)P+.5;
  int2 l=(int2)lo,h=(int2)hi-1;float4 s=(float4)0.;
  for(int k=0;k<8;k++){if(float(k)>=n)break;float t=n>1.?(float(k)+.5)/n:0.;
    float sc=mix(u[0],u[5],t),r=mix(u[1],u[6],t),ox=mix(u[2],u[7],t),oy=mix(u[3],u[8],t),ap=mix(u[4],u[9],t);
    float c=cos(r),e=sin(r),cx=W.x*(.5+ox),cy=W.y*(.5+oy),a1=c/(sc*ap),b1=e/(sc*ap),d1=-e/sc,e1=c/sc;
    float2 q=float2(a1*p.x+b1*p.y+W.x/2.-a1*cx-b1*cy,d1*p.x+e1*p.y+W.y/2.-d1*cx-e1*cy);
    if(q.x<lo.x||q.y<lo.y||q.x>=hi.x||q.y>=hi.y)continue;
    if(n>1.){s+=floor(part(at(src,mirrored(int2(floor(q)))))+.5);continue;}
    float2 g=q-.5,f=g-floor(g);int2 i=(int2)floor(g);
    float4 v00=part(at(src,mirrored(clamp(i,l,h)))),v10=part(at(src,mirrored(clamp(i+int2(1,0),l,h)))),
           v01=part(at(src,mirrored(clamp(i+int2(0,1),l,h)))),v11=part(at(src,mirrored(clamp(i+1,l,h))));
    s+=floor(mix(mix(v00,v10,f.x),mix(v01,v11,f.x),f.y));}
  if(s.a<=0.)return show((float4)0.,u[11]);
  return show(float4(cut(s.rgb*255.*u[13]/max(s.a,1.)),cut(s.a/n)),u[11]);'''
MIRROR_HELPER = '''int2 mirrored(int2 i){return int2(i.x<0?-1-i.x:i.x>=S.x?2*S.x-1-i.x:i.x,i.y<0?-1-i.y:i.y>=S.y?2*S.y-1-i.y:i.y);}
'''
