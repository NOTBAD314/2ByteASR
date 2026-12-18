"""Host-owned type choices for measured, editable word plates."""
from __future__ import annotations

from functools import lru_cache
import json

from .title_fonts import KEYS as TITLE_FACES


def read_skill():
    from ..runtime_paths import detect_install_root
    from .design_guidance import _document
    path = detect_install_root() / 'assets/design-skills/chinese-title-typography/SKILL.md'
    stat = path.stat()
    return _document(str(path), stat.st_mtime_ns, stat.st_size).decode('utf8').split('# 标题字设计')[-1].strip()


def shape_type(style, obj, text, mode):
    from .title_fonts import family_for
    from .precision_paint import FACES
    latin = text.isascii() and any(c.isalpha() for c in text)
    key = obj.get('titleFace', obj.get('face'))
    if not isinstance(key, str) or key not in TITLE_FACES:
        key = ('oxanium' if latin and mode == 'digital' else
               'xiaowei' if mode == 'ornamental' else style['face'])
    if key in ('orbitron','oxanium') and not latin:
        key = 'slant' if mode == 'digital' else 'xiaowei'
    if key in TITLE_FACES:
        family = family_for(key, text)
        key = next(k for k,v in FACES.items() if v == family)
    count = len(''.join(text.split()))
    index = obj.get('stress', 1)
    if type(index) is not int or not 1 <= index <= min(8,count):
        index = 1
    out = dict(style, face=key, stress=index, shortTitle=count <= 10)
    if key in ('orbitron','oxanium'):
        out.update(spacing=2, size=110, tilt=-9, edge=4)
    elif key in ('zhimang','mashan'):
        out.update(spacing=4, size=128, tilt=-3, edge=2.3)
    elif key in ('zhuque','xiaowei','wenkai'):
        out.update(spacing=10, size=123, tilt=-3, edge=2.6)
    return out


def typography(style):
    """Identical geometry on fill, rim, shine and ghost. No competing transforms."""
    k = style['face']
    technical = k in ('orbitron', 'oxanium')
    brush = k in ('zhimang', 'mashan')
    weight = (800 if k == 'oxanium' else 850) if technical else 400
    idx = style['stress']
    if type(idx) is not int or not 1 <= idx <= 8:
        raise ValueError('标题重音位置超出范围')
    size = (1.12 if technical else 1.21 if brush else 1.15) if style['shortTitle'] else 1.05
    css = f"""
.mg-type .wt-w:nth-child({idx}){{font-size:{size}em;line-height:1;vertical-align:-.035em;font-weight:{weight}}}
.mg-type .wt-w:last-child{{letter-spacing:0}}
.mg-sub{{font-weight:500;letter-spacing:.22em}}
"""
    if technical:
        css += '.mg-type .wt-w:first-child{letter-spacing:-.02em}.mg-type .wt-w:last-child{font-size:1.09em;line-height:1}'
    elif brush:
        css += '.mg-type .wt-w:nth-child(even){vertical-align:.046em}.mg-type .wt-w:last-child{font-size:1.12em}'
    return css, weight


@lru_cache(maxsize=6)
def _ranges(name):
    from .title_fonts import coverage_for
    runs = []
    for point in sorted(coverage_for(name)):
        if not runs or point > runs[-1][1]+1:
            runs.append([point, point])
        else:
            runs[-1][1] = point
    return runs


def protect_swaps(family):
    """SetCue swaps text without a Python roundtrip. Embed a compact cmap for the preview face."""
    if family != TITLE_FACES['zhuque']:
        return '', ''
    from .title_fonts import families_for
    options = list(families_for(family))
    data = json.dumps([(name,_ranges(name)) for name in options],ensure_ascii=True,separators=(',',':'))
    # Binary search over inclusive cmap ranges, before the old cue is detached.
    code = """
window.__titleFamily = function(s) {
  const fonts = """+data+""";
  const points=Array.from(s).filter(c=>!/\\s/u.test(c)).map(c=>c.codePointAt(0));
  for(const [name,ranges] of fonts) {
    if(points.every(p=>{
      let lo=0,hi=ranges.length;
      while(lo<hi){const m=(lo+hi)>>1;if(ranges[m][1]<p)lo=m+1;else hi=m;}
      return lo<ranges.length&&ranges[lo][0]<=p;
    }))return name;
  }
  throw new Error('找不到可以完整显示整句的字体');
};
"""
    return ','.join(options),code
