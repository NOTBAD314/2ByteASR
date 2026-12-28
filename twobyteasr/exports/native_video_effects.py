"""FFmpeg expressions evaluated on the same source-time clock as Studio."""
import math

from .ffmpeg_paths import filter_value


def number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError('Invalid keyframe value')
    return format(value, '.15g')


def expression(points, clock, default):
    if not points:
        return number(default)
    # A sum of clamped ramps avoids deep nested if() stacks on long tracks.
    terms = [number(points[0][1])]
    for left, right in zip(points, points[1:]):
        delta = right[1] - left[1]
        if not delta:
            continue
        u = f'clip((({clock})-{number(left[0])})/{number(right[0]-left[0])},0,1)'
        if left[2] == 'ease-in':
            u = f'({u})^2'
        elif left[2] == 'ease-out':
            u = f'(1-(1-{u})^2)'
        elif left[2] == 'ease-in-out':
            u = f'if(lt({u},0.5),2*{u}^2,1-2*(1-{u})^2)'
        terms.append(f'({number(delta)})*{u}')
    return '(' + '+'.join(terms) + ')'


def native_mask(row):
    keys = row.get('keys') or []
    return ((row['use'] in ('mosaic', 'blur', 'grade', 'cover', 'replace') or
             row['use'] == 'adjust' and row.get('_grade_table')) and keys
            and keys[0]['shape']['kind'] in ('rect', 'ellipse')
            and all(k['shape']['kind'] == keys[0]['shape']['kind'] for k in keys))


def clock_expression(source, rate, time='t'):
    return f'({number(source*1000)}+{time}*{number(rate*1000)})'


def layer_steps(clip, transform, width, height, source, first, fps, tag):
    from .export_filtergraph import _scale_expression
    curves = (clip.get('effects') or {}).get('video_keyframes', {})
    rate = clip.get('playback_rate', 1)
    def value(key, time):
        return expression(curves.get(key), clock_expression(source, rate, time), transform[key])
    steps = []
    if 'opacity' in curves:
        opacity = value('opacity', 'T')
        command = f"0 [expr] colorchannelmixer@{tag} aa '{opacity}'"
        steps += ['format=rgba', f'sendcmd=c={filter_value(command)}', f'colorchannelmixer@{tag}=aa=1']
    magnified = any(max([transform[key], *(p[1] for p in curves.get(key, ()))]) > 3
                    for key in ('scale_x','scale_y'))
    off_centre = transform['anchor_x'] != .5 or transform['anchor_y'] != .5
    if magnified or 'rotation' in curves or (transform['rotation'] and
            (off_centre or curves.keys() & {'scale_x','scale_y'})):
        # A changing input size would reinitialise rotate downstream and reset its
        # frame clock. Map all four padded source corners into a fixed canvas.
        steps += ["scale=w='round(iw*sar)':h=ih", 'setsar=1', 'format=yuva444p',
                  'pad=iw+4:ih+4:2:2:color=black@0']
        if 'opacity' not in curves and transform['opacity'] < 1:
            steps.append(f"lut=a='val*{number(transform['opacity'])}'")
        time = f'((on-1)/{number(fps)})'
        angle = f"({value('rotation', time)}*PI/180)"
        fit = transform['fit_mode']
        factor = f"{'max' if fit == 'cover' else 'min'}({width}/(W-4),{height}/(H-4))"
        fw = str(width) if fit=='stretch' else f'((W-4)*{factor})'
        fh = str(height) if fit=='stretch' else f'((H-4)*{factor})'
        corners = []
        for i in range(4):
            u = 'W-2' if i%2 else '-2'
            v = 'H-2' if i//2 else '-2'
            dx = f"(({u})/(W-4)-{number(transform['anchor_x'])})*{fw}*{value('scale_x',time)}"
            dy = f"(({v})/(H-4)-{number(transform['anchor_y'])})*{fh}*{value('scale_y',time)}"
            x = f"W*({value('position_x',time)}+(({dx})*cos({angle})-({dy})*sin({angle}))/{width})"
            y = f"H*({value('position_y',time)}+(({dx})*sin({angle})+({dy})*cos({angle}))/{height})"
            corners.extend([f"x{i}='{x}'",f"y{i}='{y}'"])
        steps.extend(['perspective=sense=destination:eval=frame:'+':'.join(corners),
                      f'scale={width}:{height}', 'setsar=1'])
        return steps,'0','0'
    steps += [_scale_expression(transform, width, height,
              sx=value('scale_x', 't'), sy=value('scale_y', 't'), dynamic=bool(curves.keys() & {'scale_x','scale_y'})),
              'setsar=1', 'format=yuva420p']
    if 'opacity' not in curves and float(transform['opacity']) < 1:
        steps.append(f"lut=a='val*{number(transform['opacity'])}'")
    if float(transform['rotation']) % 360:
        angle = number(math.radians(float(transform['rotation'])))
        steps.append(f"rotate=a={angle}:ow='rotw({angle})':oh='roth({angle})':c=none")
    # Overlay t is relative to the selected sequence range, not the layer.
    local = f'(t-{number(first/fps)})'
    x = f"{value('position_x',local)}*W-{number(transform['anchor_x'])}*w"
    y = f"{value('position_y',local)}*H-{number(transform['anchor_y'])}*h"
    return steps, x, y


def spatial_filter(use, width, height, strength):
    from ..timeline.object_masks import effect_size
    amount = effect_size((width, height), strength, use)
    if use == 'blur':
        return f'avgblur=sizeX={amount}:sizeY={amount}'
    return (f'scale={math.ceil(width/amount)}:{math.ceil(height/amount)}:flags=area,'
            f'scale={width}:{height}:flags=neighbor')


def apply_masks(filters, prefix, clip, asset, source, fps, frames, tag, *, mattes=None):
    """Apply source-pixel effects only to their active output frames."""
    rows = (clip.get('effects') or {}).get('object_masks', ())
    if not rows:
        return prefix
    from fractions import Fraction
    from .cut_frames import HALF
    size = asset['video_metadata']
    width, height = int(size['width']), int(size['height'])
    rate = Fraction(str(clip.get('playback_rate', 1)))
    from ..timeline.object_masks import ObjectMask
    # Work on straight RGB and restore the source alpha once. Overwriting
    # a semi-transparent source with an overlay would apply its alpha twice.
    filters.append(f'{prefix},format=gbrap,split[{tag}rgb][{tag}rgba]')
    filters.append(f'[{tag}rgba]alphaextract[{tag}sourcealpha]')
    prefix = f'[{tag}rgb]format=gbrp'
    for i, record in enumerate(rows):
        row = ObjectMask.from_dict(record).to_dict()
        def boundary(ms):
            return math.ceil((Fraction(ms, 1000)-HALF-source)*fps/rate)
        a = max(0, boundary(row.get('start_ms',0)))
        b = min(frames, boundary(row.get('end_ms',2**31-1)))
        if a >= b:
            continue
        name = f'{tag}m{i}'
        keys = row['keys']
        static = all(k['shape']==keys[0]['shape'] for k in keys)
        if (static and not row.get('invert') and not row['feather'] and not row['expand'] and not row.get('edge')
                and keys[0]['shape']['kind']=='rect'
                and row['use'] in ('replace','cover')):
            edges = [math.ceil(v*extent-.5) for v,extent in
                     zip(keys[0]['shape']['coords'], (width,height,width,height))]
            x,y,r,bottom = edges
            if x<r and y<bottom:
                color = row['replacement_color'] if row['use']=='replace' else 'black'
                prefix += (f",drawbox=x={x}:y={y}:w={r-x}:h={bottom-y}:c={color}:t=fill:"
                           f"enable='gte(t,{number(a/fps-0.01/fps)})*lt(t,{number(b/fps-0.01/fps)})'")
            continue
        filters.append(f'{prefix},split[{name}base][{name}win]')
        prepared = (mattes or {}).get(clip['id'],{}).get(row['id'])
        split = (f'split[{name}original][{name}fx]' if prepared else
                 f'split=3[{name}original][{name}fx][{name}shape]')
        filters.append(f'[{name}win]trim=start_frame={a}:end_frame={b},setpts=PTS-STARTPTS,format=gbrp,{split}')
        use = row['use']
        if use in ('blur', 'mosaic'):
            effect = spatial_filter(use, width, height, row.get('strength', 32))
        elif use == 'adjust':
            from .adjustment_masks import grade_filter
            effect = grade_filter(record['_grade_table'])
        elif use == 'grade':
            effect = 'format=gray,format=gbrp'
        else:
            color = row.get('replacement_color','#20242a') if use == 'replace' else 'black'
            effect = f'drawbox=c={color}:t=fill'
        filters.append(f'[{name}fx]{effect}[{name}patch]')
        if prepared:
            from .ffmpeg_paths import filter_path
            path, begin, still = prepared
            skip = 0 if still else round((source+a/fps*rate-Fraction(begin))*fps/rate)
            filters.append(f'movie=filename={filter_path(path)},trim=start_frame={skip},'
                           f'settb=1/({fps}),setpts=N,format=gbrp[{name}alpha]')
        else:
            append_geometry_alpha(filters, name, keys, row, source+a/fps*rate, rate, static)
        filters.append(f'[{name}original][{name}patch][{name}alpha]maskedmerge,'
                       f'settb=1/({fps}),setpts=N+{a},settb=AVTB[{name}result]')
        filters.append(f"[{name}base][{name}result]overlay=eof_action=pass:format=auto:"
                       f"enable='gte(n,{a})*lt(n,{b})'[{name}out]")
        prefix = f'[{name}out]null'
    filters.append(f'{prefix},format=gbrp[{tag}maskedrgb]')
    return f'[{tag}maskedrgb][{tag}sourcealpha]alphamerge'


def append_geometry_alpha(filters, name, keys, row, source, rate, static):
    clock = clock_expression(source, rate, 'T')
    edges = []
    for axis, extent in enumerate(('W','H','W','H')):
        points = [(k['ms'], k['shape']['coords'][axis], k.get('ease','linear')) for k in keys]
        edges.append(f'({expression(points,clock,0)}*{extent})')
    l,t,r,bottom = edges
    if keys[0]['shape']['kind'] == 'rect':
        inside = f'gte(X+0.5,{l})*lt(X+0.5,{r})*gte(Y+0.5,{t})*lt(Y+0.5,{bottom})'
    else:
        inside = (f'gt({r},{l})*gt({bottom},{t})*lte(((2*X+1-{l}-{r})/({r}-{l}))^2+'
                  f'((2*Y+1-{t}-{bottom})/({bottom}-{t}))^2,1)')
    styling = []
    expansion = min(64,abs(round(row['expand'])))
    if expansion:
        styling.extend(['dilation' if row['expand'] > 0 else 'erosion'] * expansion)
    edge = row.get('edge', 0)
    if edge < 0:
        styling.append(f'gblur=sigma={number(-edge/32)}:steps=3')
    elif edge > 0:
        styling.append(f"lut=y='clip((val-127.5)*{number(1+edge/32)}+127.5,0,255)'")
    if row['feather'] > 0:
        styling.append(f"gblur=sigma={number(min(64,row['feather']))}:steps=3")
    if row['invert']:
        styling.append('negate')
    once = 'trim=end_frame=1,' if static else ''
    alpha_filter = ','.join([f"geq=lum='255*({inside})'", *styling, 'format=gbrp'])
    filters.append(f'[{name}shape]{once}format=gray,{alpha_filter}[{name}alpha]')
