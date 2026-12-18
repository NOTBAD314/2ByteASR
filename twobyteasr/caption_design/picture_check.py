"""Whether a finished caption can be read, measured on the rendered picture (2026-12-16).

The first real designs had two faults a source check cannot see: a base, a sword or a light lying over
the words, and lettering in nearly the colour of its own outline. ``read_line`` measures one still line:
what covers which character, which characters hardly differ from what touches them, which are not there.
It judges no taste. The numbers come from three pictures of the same moment: as shown, with everything
but the text gone, and the bare letter shapes (``live_letter_frame`` in renderer/service.mjs).
"""
from __future__ import annotations

import base64
from io import BytesIO

MARKS = set('，。！？、；：·…—～“”‘’（）《》【】,.!?;:()[]"\'- ')
COVERED = .09           # this much of a character's strokes, or of its own outline and side, lies under something
CHANGED = .16           # a covered pixel differs by this much from the same letter with nothing over it
READABLE = 3.           # WCAG's contrast for large lettering
BOARD, SHORT_BOARD = 2.9, 8.      # opaque film hidden, in times the area of the words: for a full line, for two characters
WEAK = .45              # so much of the stroke edges stays below it: brown on brown .47 and up, outlined text .39 at most
SHREDDED = .4            # half the characters have this much of their face as dark as the outline: beads .52 and up, stone and bone .29 at most
GROUNDS = (('dark', '深色画面'), ('light', '亮色画面'), ('busy', '杂乱的中间色画面'))


def _picture(png):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(BytesIO(png)).convert('RGBA')).astype(np.float32)/255


def _ground(name, height, width):
    import numpy as np
    if name != 'busy':
        return np.full((height, width, 3), .08 if name == 'dark' else .92, np.float32)
    chance, cell = np.random.default_rng(7), 24
    shape = (height//cell+1, width//cell+1)
    value = chance.uniform(.25, .62, shape+(1,))+chance.uniform(-.06, .06, shape+(3,))
    return np.repeat(np.repeat(value, cell, 0), cell, 1)[:height, :width].astype(np.float32)


def _luminance(colour):
    import numpy as np
    linear = np.where(colour <= .04045, colour/12.92, ((colour+.055)/1.055)**2.4)
    return linear@np.array([.2126, .7152, .0722], np.float32)


def _slide(values, reach, pick):
    """The largest (or smallest, or summed) neighbour within ``reach``, one axis after the other."""
    import numpy as np
    for axis in (0, 1):
        width = [(0, 0), (0, 0)]
        width[axis] = (reach, reach)
        padded = np.pad(values, width, mode='edge')
        size = values.shape[axis]
        result = None
        for start in range(2*reach+1):
            part = padded[start:start+size] if axis == 0 else padded[:, start:start+size]
            result = part if result is None else pick(result, part)
        values = result
    return values


def _ratio(first, second):
    import numpy as np
    return (np.maximum(first, second)+.05)/(np.minimum(first, second)+.05)


def _side(mask):
    """Where the marked pixels lie in their cell, in one word."""
    import numpy as np
    ys, xs = np.nonzero(mask)
    down, right = (ys.mean()+.5)/mask.shape[0]-.5, (xs.mean()+.5)/mask.shape[1]-.5
    if max(abs(down), abs(right)) < .12:
        return '中间'
    return ('下边' if down > 0 else '上边') if abs(down) >= abs(right) else ('右边' if right > 0 else '左边')


def _cells(characters, letters, size):
    """(text, the character's box, its box with outline and side) for each character with strokes in the picture."""
    import numpy as np
    height, width = letters.shape
    for index, row in enumerate(characters):
        x, y, w, h = row['rect']
        box = (slice(max(0, int(y)), max(0, int(y+h)+1)), slice(max(0, int(x)), max(0, int(x+w)+1)))
        ys, xs = np.nonzero(letters[box])
        if len(ys) < 8:
            yield index, row['text'], box, None
            continue
        edge = round(.12*size)
        top, left = box[0].start+ys.min()-edge, box[1].start+xs.min()-edge
        yield index, row['text'], box, (slice(max(0, top), min(height, box[0].start+ys.max()+edge+1)),
                                        slice(max(0, left), min(width, box[1].start+xs.max()+edge+1)))


def covered(shown, text_only, letters, characters, size):
    """{index: (share, side)}: characters with something that is not text lying over them."""
    import numpy as np
    flat = [picture[..., :3]*picture[..., 3:]+.5*(1-picture[..., 3:]) for picture in (shown, text_only)]
    changed = np.abs(flat[0]-flat[1]).max(-1) > CHANGED
    own = text_only[..., 3] > .9            # below a soft shadow or a glow the picture may show through
    found = {}
    for index, text, box, around in _cells(characters, letters, size):
        if around is None:
            continue
        strokes, body = own[box]&letters[box], own[around]
        share = max((changed[box]&strokes).sum()/max(1, strokes.sum()), (changed[around]&body).sum()/max(1, body.sum()))
        if share >= COVERED and body.sum() > 20:
            found[index] = (float(share), _side(changed[around]&body))
    return found


def edges(shown, letters, characters, size):
    """How far each character's strokes stand off what touches them, on three kinds of film."""
    import numpy as np
    ys, xs = np.nonzero(letters)
    if not len(ys):
        return {}, {row: 1. for row in range(len(characters))}, None
    pad = round(.4*size)+4
    part = (slice(max(0, ys.min()-pad), ys.max()+pad), slice(max(0, xs.min()-pad), xs.max()+pad))
    strokes = letters[part]
    border = strokes & (_slide(strokes.astype(np.float32), 1, np.minimum) < .5)
    reach, inside = max(2, round(.09*size)), max(1, round(.05*size))
    weight = _slide(strokes.astype(np.float32), inside, np.add)
    weak, gone = {}, None
    picture = shown[part]
    for name, _words in GROUNDS:
        light = _luminance(picture[..., :3]*picture[..., 3:]+_ground(name, *strokes.shape)*(1-picture[..., 3:]))
        light = _slide(light, 1, np.add)/9
        face = _slide(np.where(strokes, light, 0), inside, np.add)/np.maximum(weight, 1e-6)
        darkest = np.minimum(_slide(np.where(strokes, 9, light), reach, np.minimum), face)
        lightest = np.maximum(_slide(np.where(strokes, -9, light), reach, np.maximum), face)
        stands = np.maximum(_ratio(face, darkest), _ratio(face, lightest))
        shares, unseen = [], []
        full = np.ones(letters.shape, np.float32)
        full[part] = stands
        line = np.zeros(letters.shape, bool)
        line[part] = border
        for index, _text, box, around in _cells(characters, letters, size):
            values = full[box][line[box]]
            shares.append(float((values < READABLE).mean()) if around is not None and len(values) else 0.)
            unseen.append(float((values < 1.35).mean()) if around is not None and len(values) else 1.)
        whole = full[line]
        weak[name] = (float((whole < READABLE).mean()), shares)
        if name != 'busy':              # the film's own patches would pass for strokes
            gone = unseen if gone is None else [min(a, b) for a, b in zip(gone, unseen)]
    solid = picture[..., 3] > .9
    near = (_slide(strokes.astype(np.float32), reach, np.maximum) > .5) & ~strokes & solid
    colours = ['#%02X%02X%02X' % tuple(int(round(v*255)) for v in picture[..., :3][mask].mean(0)) if mask.sum() > 20 else ''
               for mask in (strokes & solid, near)]
    return weak, dict(enumerate(gone)), colours


def shredded(shown, letters, characters, size):
    """How much of a character's own face is on the outline's side, in the middle of them: a pattern that eats the strokes."""
    import numpy as np
    light = _luminance(shown[..., :3]*shown[..., 3:]+.2*(1-shown[..., 3:]))
    strokes = letters.astype(np.float32)
    core, reach = letters & (_slide(strokes, 1, np.minimum) > .5), max(2, round(.09*size))
    shares = []
    for _index, text, _box, around in _cells(characters, letters, size):
        if around is None or text in MARKS:
            continue
        inside, near = core[around], (_slide(strokes[around], reach, np.maximum) > .5) & ~letters[around]
        if inside.sum() < 20 or near.sum() < 20:
            continue
        values, edge = light[around][inside], float(np.median(light[around][near]))
        face = float(np.percentile(values, 85 if np.median(values) >= edge else 15))
        middle = ((face+.05)*(edge+.05))**.5-.05
        shares.append(float(((values < middle) if face > edge else (values > middle)).mean()))
    return round(float(np.median(shares)), 2) if shares else 0.


def read_line(session, shown_png, *, again=None):
    """One still line. ``again()`` moves the clock on and returns that picture: a light that only passes is let go."""
    import numpy as np

    def probe(keep):
        answer = session._live_request({'type': 'live_letter_frame', 'keep': keep}, timeout=6)
        return _picture(base64.b64decode(answer['png_base64'])), answer['characters']
    shown, (text_only, _), (bare, characters) = _picture(shown_png), probe('text'), probe('glyphs')
    letters = bare[..., 3] > .5
    if not characters:
        return dict(characters='', covered=[], weak=[], missing=[], colours=None, board=0., hidden=0., shredded=0.)
    size = float(np.median([max(row['rect'][2:]) for row in characters])) or 1.
    words = [row['text'] for row in characters]
    over = covered(shown, text_only, letters, characters, size)
    if over and again is not None:
        later, (later_text, _), (later_bare, later_characters) = _picture(again()), probe('text'), probe('glyphs')
        still = covered(later, later_text, later_bare[..., 3] > .5, later_characters, size)
        over = {index: min(row, still[index]) for index, row in over.items() if index in still}
    weak, gone, colours = edges(shown, letters, characters, size)
    # A character is there when some copy of the line paints its strokes, or when it is cut out of something.
    painted = {index: float((text_only[box][..., 3][letters[box]] > .35).mean())
               for index, _text, box, around in _cells(characters, letters, size) if around is not None}
    plain = [index for index, text in enumerate(words) if text not in MARKS]
    faint = []
    for name, _words in GROUNDS:
        whole, shares = weak.get(name, (0., []))
        rows = [index for index in plain if index < len(shares) and shares[index] >= .55]
        if whole >= WEAK or len(rows) >= max(2, .25*len(plain)):           # or a stretch of it, as in a gradient
            faint.append(dict(ground=name, share=round(whole, 2), characters=[words[index] for index in rows]))
    solid = shown[..., 3] > .6
    cells = sum(row['rect'][2]*row['rect'][3] for row in characters)
    return dict(characters=''.join(words), colours=colours, board=round(float(solid.sum()/max(1., cells)), 1), hidden=round(float(solid.mean()), 2),
                shredded=shredded(shown, letters, characters, size),
                covered=[dict(text=words[index], share=round(share, 2), side=side) for index, (share, side) in sorted(over.items())],
                weak=faint, missing=[words[index] for index in plain if painted.get(index, 0.) < .5 and gone.get(index, 1.) > .4])


def _quoted(texts, most=8):
    return ''.join(f'「{text}」' for text in texts[:most])+(f'等 {len(texts)} 个字' if len(texts) > most else '')


def problems(lines) -> list[str]:
    """What to tell the author, one sentence for each fault. ``lines`` are (name, read_line result)."""
    found = []
    over = [(name, row['covered']) for name, row in lines if [c for c in row['covered'] if c['text'] not in MARKS or c['share'] > .4]]
    if over:
        places = '；'.join(f"{name}时{_quoted([c['text'] for c in rows])}的{max(rows, key=lambda c: c['share'])['side']}"
                          f"（最多 {max(c['share'] for c in rows):.0%}）" for name, rows in over[:3])
        found.append(f'有不是文字的东西压在正文上：{places}。把它放到正文和副本的后面一层（更低的 z-index），或让开位置；'
                     '字可以压着它，它不能压着字，换成两行和长句时也一样。')
    faint = [(name, row) for name, row in lines if row['weak']]
    if faint:
        name, row = max(faint, key=lambda pair: max(w['share'] for w in pair[1]['weak']))
        grounds = '、'.join(dict(GROUNDS)[w['ground']] for w in row['weak'])
        worst = max(row['weak'], key=lambda w: w['share'])
        pair = f"（字面约 {row['colours'][0]}，紧挨着的约 {row['colours'][1]}）" if row['colours'] and all(row['colours']) else ''
        found.append(f"字面和紧挨着它的颜色太接近{pair}：放在{grounds}上，{name}有 {worst['share']:.0%} 的笔画边缘对比不到 3:1。"
                     '把字面提亮，或者把贴着字的那一圈描边改成明显更深（字面深时改成更浅），材质和主题不变。')
    broken = [(name, row['shredded']) for name, row in lines if row['shredded'] >= SHREDDED]
    if broken:
        name, share = max(broken, key=lambda pair: pair[1])
        found.append(f'字面的纹理把笔画打碎了：{name}时字面有 {share:.0%} 的面积和描边一样深浅，缩小后认不出是什么字。'
                     '让字面大面积保持受光色和本色，深缝、暗珠和颗粒减细减少，合起来不超过字面的两成。')
    large = _too_large(lines)
    if large:
        name, row = max(large, key=lambda pair: pair[1]['board'])
        found.append(f"衬着字的那块东西太大：{name}时它盖住的画面是文字面积的 {row['board']:.1f} 倍，挡住视频。"
                     '让它由正文撑开、跟着句子长短变，四边只比字多出大半个字；做不到就去掉大块底，把材质留在字上。')
    return found+lost(lines)


def _too_large(lines):
    return [(name, row) for name, row in lines if row['board'] > (SHORT_BOARD if len(row['characters']) < 4 else BOARD)]


def lost(lines) -> list[str]:
    """Characters nobody can see while the line stands still; such a caption is not finished."""
    rows = [(name, row['missing']) for name, row in lines if row['missing']]
    return ['停住时有字看不见：'+'；'.join(f'{name}的{_quoted(texts)}' for name, texts in rows)+'。整句每个字在停住时都要完整。'] if rows else []


def weight(lines) -> tuple:
    """Smaller is better: characters gone, characters covered, lines that hardly stand off."""
    return (sum(len(row['missing']) for _, row in lines),
            sum(1 for _, row in lines for c in row['covered'] if c['text'] not in MARKS or c['share'] > .4),
            round(sum(max([w['share'] for w in row['weak']] or [0.])+(row['shredded'] if row['shredded'] >= SHREDDED else 0.)
                      for _, row in lines), 2), len(_too_large(lines)))


def plain_notes(lines) -> list[str]:
    """What is still wrong with a delivered design, for the person choosing."""
    notes = []
    if any(c['text'] not in MARKS or c['share'] > .4 for _, row in lines for c in row['covered']):
        notes.append('有装饰压住了部分文字，可以让 AI 把它移到字后面')
    if any(row['weak'] for _, row in lines):
        notes.append('字的颜色和描边太接近，放在视频上可能看不清')
    if any(row['shredded'] >= SHREDDED for _, row in lines):
        notes.append('字面花纹太碎，缩小后可能认不出字')
    if _too_large(lines):
        notes.append('衬着字的底板偏大，会挡住较多画面')
    return notes
