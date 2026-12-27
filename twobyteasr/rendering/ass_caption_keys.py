"""Sample cue geometry on the output frame grid. ASS event times use centiseconds."""
from fractions import Fraction
from math import ceil, cos, radians, sin
import re

from .ass_collision_layout import _ms
from .ass_compiler import _ass_number, _ass_time
from ..caption_style.caption_keyframes import sampled

_POSITION = re.compile(r'\\(pos|move)\(([^)]+)\)')
_EDGE = re.compile(r'\\([xy]?bord|[xy]?shad|blur|be)(-?[.\d]+)')
_ALPHA = re.compile(r'\\([1-4]?a(?:lpha)?)&H([0-9a-f]{1,2})&', re.I)


def _shift_event_clock(content, elapsed, duration):
    """Keep the original ASS animation clock when emitting a shorter event."""
    def fade(match):
        values = [int(v) for v in match[2].split(',')]
        if match[1] == 'fad':
            fade_in, fade_out = values
            values = [255,0,255,0,fade_in,duration-fade_out,duration]
        return r'\fade(' + ','.join(map(str, [*values[:3], *(v-elapsed for v in values[3:])])) + ')'

    def transition(match):
        numbers = [v.strip() for v in match[1].split(',') if v.strip()]
        if len(numbers) < 2:
            numbers = ['0',str(duration),*numbers]
        numbers[:2] = [str(round(float(v))-elapsed) for v in numbers[:2]]
        return r'\t(' + ','.join(numbers) + ','

    content = re.sub(r'\\(fade|fad)\(([-\d, ]+)\)', fade, content)
    return re.sub(r'\\t\(([-+.\d, ]*)(?=\\)', transition, content)


def _thickness(content, factor):
    """Grow edges with the glyphs. libass scales only the glyphs, not outline, shadow and blur."""
    return _EDGE.sub(lambda match: '\\'+match[1]+_ass_number(float(match[2])*factor), content)


def _pose_spans(first, last, rate, cue_start, base, curves, moving, carrier=None):
    if first >= last:
        return
    def at(frame):
        clock = float(Fraction(frame*1000,1)/rate)
        own = sampled(base,curves,clock-cue_start)
        if carrier is None:
            return own
        pose = carrier.pose(own, clock)
        return dict(pose, grown=(pose['scale_x']*pose['scale_y']/max(1e-9, own['scale_x']*own['scale_y']))**.5)
    begin = first
    pose = at(first)
    if moving or any(len(points)>1 for points in curves.values()) or carrier is not None and carrier.moving:
        for frame in range(first+1, last):
            next_pose = at(frame)
            if moving or next_pose != pose:
                yield begin, frame, pose
                begin, pose = frame, next_pose
    yield begin, last, pose


def apply_caption_keys(lines, keyed, rate):
    rate = Fraction(str(rate or 60)).limit_denominator(100100)
    target = None
    styles = {}
    pivot = None
    plate = False
    for line in lines:
        if line.startswith('Style: '):
            cols = line[7:].split(',')
            styles[cols[0]] = cols
        if line.startswith('; CollisionCue='):
            target = keyed.get(line.partition('=')[2])
            pivot = None
        if line.startswith('; CaptionPivot='):
            pivot = tuple(map(float,line.partition('=')[2].split(',')))
            continue
        if line == '; CaptionPlate':
            plate = True        # the next event
            continue
        if not target or not line.startswith('Dialogue:'):
            yield line
            continue
        cue, transform, carrier = target
        parts = line.split(',', 9)
        start, end = _ms(parts[1]), _ms(parts[2])
        curves = transform.get('caption_keys', {})
        style = styles[parts[3]]
        base = dict(scale_x=float(style[11]), scale_y=float(style[12]),
                    rotation=float(transform.get('rotation', -float(style[14]))), opacity=transform.get('caption_opacity', 1.))
        turned = 0.
        if plate:
            # The plate lies straight and keeps the size of the words in the picture. The angle the caption
            # has anyway and its scale are not for the plate, only what turns it on the way and its parents.
            turned = base['rotation']
            base.update(scale_x=100., scale_y=100.)
            curves = {key: points for key, points in curves.items() if key not in ('scale_x', 'scale_y')}
            plate = False
        text = parts[-1]
        position = _POSITION.search(text)
        # The compiler positions native events at their measured ink anchor.
        origin = list(map(float, position[2].split(','))) if position else [0., 0.]
        x0, y0 = pivot or (transform.get('position_x', origin[0]), transform.get('position_y', origin[1]))
        base.update(position_x=x0, position_y=y0)
        first = ceil(Fraction(max(cue.start_ms,start))*rate/1000)
        last = ceil(Fraction(min(cue.end_ms,end))*rate/1000)
        for frame, stop, pose in _pose_spans(first, last, rate, cue.start_ms, base, curves,
                                              position is not None and position[1] == 'move', carrier):
            clock = Fraction(frame*1000,1)/rate
            x, y = origin[:2]
            if position and position[1] == 'move':
                low, high = origin[4:6] if len(origin) == 6 else (0,end-start)
                phase = max(0.,min(1.,(float(clock)-start-low)/max(1.,high-low)))
                x += (origin[2]-x)*phase
                y += (origin[3]-y)*phase
            angle = radians(pose['rotation'] - base['rotation'])
            dx = (x-x0) * pose['scale_x']/max(.01,base['scale_x'])
            dy = (y-y0) * pose['scale_y']/max(.01,base['scale_y'])
            x = pose['position_x'] + dx*cos(angle)-dy*sin(angle)
            y = pose['position_y'] + dx*sin(angle)+dy*cos(angle)
            content = _POSITION.sub('',text)
            tags = rf'\pos({_ass_number(x)},{_ass_number(y)})'
            for key, tag, sign in (('scale_x','fscx',1),('scale_y','fscy',1),('rotation','frz',-1)):
                if key in curves or carrier is not None:
                    content = re.sub(r'\\'+tag+r'[-+.\d]+', '', content)
                    tags += '\\'+tag+_ass_number(sign*(pose[key] - (turned if key == 'rotation' else 0.)))
            if abs(pose.get('grown', 1.)-1.) > 1e-6:
                content = _thickness(content, pose['grown'])
                tags += _thickness(rf'\bord{style[16]}\shad{style[17]}', pose['grown'])
            if pose['opacity'] < 1.:
                def alpha(value):
                    return f'{round(255-(255-value)*pose["opacity"]):02X}'
                content = _ALPHA.sub(lambda m: '\\'+m[1]+'&H'+alpha(int(m[2],16))+'&', content)
                for channel, color in enumerate(style[3:7],1):
                    tags += rf'\{channel}a&H{alpha(int(color[2:4],16))}&'
            lo = int(clock//10)*10
            hi = int((Fraction(stop*1000,1)/rate)//10)*10
            if hi <= lo:
                continue
            # Temporal overrides still run against the original event clock.
            # Gate such an event for this frame without restarting its fade or karaoke.
            if re.search(r'\\[kK][fo]?\d',content):
                tags += rf'\clip(0,0,0,0)\t({lo-start},{lo-start},\clip(-32767,-32767,32767,32767))\t({hi-start},{hi-start},\clip(0,0,0,0))'
                yield ','.join([*parts[:9], '{'+tags+'}'+content])
            else:
                content = _shift_event_clock(content, lo-start, end-start)
                yield ','.join([parts[0],_ass_time(lo),_ass_time(hi),*parts[3:9],'{'+tags+'}'+content])
