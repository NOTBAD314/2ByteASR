"""Apply an opaque rectangular text guard directly to simple static ASS events."""
from fractions import Fraction
from pathlib import Path
import math
import re

from .cut_frames import HALF


def _timestamp(centiseconds):
    hours, rest = divmod(centiseconds,360000)
    minutes, rest = divmod(rest,6000)
    seconds, fraction = divmod(rest,100)
    return f'{hours}:{minutes:02}:{seconds:02}.{fraction:02}'


def _read_time(value):
    match = re.fullmatch(r'(\d+):(\d\d):(\d\d)\.(\d\d)',value.strip())
    if not match:
        raise ValueError(value)
    h,m,s,f = map(int,match.groups())
    return ((h*60+m)*60+s)*100+f


def guarded_ass(path, folder, spec):
    mask = spec['mask']
    if (not path or not mask or mask['use']!='foreground' or mask.get('expand') or mask.get('feather')
            or mask.get('invert') or not mask['keys']):
        return None
    shape = mask['keys'][0]['shape']
    if shape['kind']!='rect' or any(k['shape']!=shape for k in mask['keys']):
        return None
    times = [Fraction(str(mask[key]))/10-spec['offset']*100 for key in ('start_ms','end_ms')]
    if any(abs(t-round(t)) > HALF*100 or t<0 for t in times):
        return None
    begin, end = map(round,times)
    width,height = spec['width'],spec['height']
    edges = [math.ceil(v*d-.5) for v,d in zip(shape['coords'],(width,height,width,height))]
    # A chroma sample straddling the guard edge would differ from RGB shielding.
    if any(v%2 for v in edges):
        return None
    guard = r'{\iclip('+','.join(map(str,edges))+')}'
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except (OSError,UnicodeError):
        return None
    sizes = dict(re.findall(r'(?im)^PlayRes([XY]):\s*(\d+)\s*$',text))
    if sizes != {'X':str(width),'Y':str(height)}:
        return None
    result = []
    section = ''
    fields = []
    previous = 0
    for line in text.splitlines():
        if line.startswith('['):
            section = line.lower().strip()
        if section=='[events]' and line.lower().startswith('format:'):
            fields = [s.strip().lower() for s in line.partition(':')[2].split(',')]
        if section!='[events]' or not line.lower().startswith('dialogue:'):
            result.append(line)
            continue
        if not fields or fields[-1]!='text' or not {'effect','start','end'} <= set(fields):
            return None
        parts = line.partition(':')[2].lstrip().split(',',len(fields)-1)
        if len(parts)!=len(fields) or parts[fields.index('effect')].strip() or '{' in parts[-1]:
            return None
        left,right = fields.index('start'),fields.index('end')
        try:
            a,b = _read_time(parts[left]),_read_time(parts[right])
        except ValueError:
            return None
        if a<previous or b<=a:
            return None
        previous = b
        cuts = sorted({a,b, max(a,min(b,begin)),max(a,min(b,end))})
        for low,high in zip(cuts,cuts[1:]):
            row = parts.copy()
            row[left],row[right] = _timestamp(low),_timestamp(high)
            if begin<=low<end:
                row[-1] = guard+row[-1]
            result.append('Dialogue: '+','.join(row))
    target = Path(folder)/'foreground.ass'
    target.write_bytes(('\n'.join(result)+'\n').encode('utf8'))
    return str(target)

def dialogue_intervals(path):
    """Return event lifetimes for standard ASS files, or None to keep libass."""
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except (UnicodeError, OSError):
        return None
    section = ''
    fields = []
    spans = []
    seen = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('['):
            section = line.lower()
            seen |= section == '[events]'
            continue
        if section == '[script info]' and line.lower().startswith('timer:'):
            try:
                if Fraction(line.partition(':')[2].strip()) != 100:
                    return None
            except (ValueError,ZeroDivisionError):
                return None
        if section != '[events]' or not line or line.startswith(';'):
            continue
        kind, sep, value = line.partition(':')
        if kind.lower() == 'format':
            fields = [field.strip().lower() for field in value.split(',')]
        elif kind.lower() == 'comment':
            continue
        elif sep and kind.lower() == 'dialogue' and fields and fields[-1] == 'text':
            row = value.split(',', len(fields)-1)
            try:
                spans.append((_read_time(row[fields.index('start')]), _read_time(row[fields.index('end')])))
            except (IndexError,ValueError):
                return None
        else:
            return None
    return spans if seen and fields else None
