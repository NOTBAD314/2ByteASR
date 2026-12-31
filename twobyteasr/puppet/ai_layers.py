"""One picture of a character taken apart into layers, by the app's own SAM 2.1 (no Qt, no engine).

``decompose(rgba, wanted)`` cuts the pieces somebody asked for out of the picture and gives ``layers.Layer``s in
drawing order, ready for ``layers.document_from`` and ``auto_rig.rigged``; ``proposals`` says what to ask for in an
ordinary character picture. The agent's tools and the dialog (``studio/puppet_decompose.py``) call the same two.

A piece is ``{'name', 'tag', 'points': [[x, y, 1 | 0], …], 'box': [left, top, right, bottom]}``: places on the picture
in its pixels that belong to it (1) or do not (0), and/or a box around it. ``wanted`` is in drawing order, the piece at
the back first; ``in_order`` sorts pieces by what their tags usually are. A piece with ``'auto': True`` was guessed,
not asked for: it is left out with a note where it finds nothing, where anybody else's piece raises ``CannotDecompose``.

What each pixel goes to. A pixel several pieces claim goes to the smallest of them: an eye inside the face, a face
inside the head. What no piece claims is the rest (``_rest_named``), and crumbs and slivers of it go to the piece
beside them. So the layers on top of each other show the picture again. Where a piece covers another, the one behind
goes on under it, so that a few pixels of movement show no hole: ``REACH`` of the picture around it, and a face, an eye
or an ear to its whole shape. How far and with what colours is ``ai_fill``: flat in the piece's own colours, LaMa
remaking only the seam when the user has installed it (``Layers.filled_by``).

The masks come from ``media/sam2_engine.py``. Where it cannot run ``ModelMissing`` says why and what to do;
``studio/sam2_setup.download`` is the app's way to install it. Nothing here downloads anything.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Mapping

import numpy as np

from ..i18n import tr
from .ai_fill import _nearest_places, extents, painter
from .layers import Layer

MODEL_SIDE = 2048               # the longest side of the picture SAM 2.1 is shown
BEHIND = (128, 128, 128)        # what it sees where the picture is clear
REACH = .02                     # of the picture's longer side: how far a piece goes on under another, outside its outline
CRUMB = .0006                   # of what is drawn: a smaller patch on its own goes to its neighbour
LEAST = .0002                   # of what is drawn: a piece smaller than this is nothing
GUESS_SIDE = 640                # the longest side of the picture ``proposals`` looks at
SAME = .85                      # two pieces that cover each other this much are the same one
SOLID = 200                     # alpha from which a pixel is inside the figure, not on its edge
PLAIN = 14                      # how far from the border's colour a pixel of a plain background may be
# Boxes round the joints, in the width of the shoulders: with points alone on a sleeve or a trouser leg SAM 2.1 answered
# with the whole coat (97% of the full-body bunny) or both legs; in a box with the limb's joints, the sleeve (8%), one
# leg (14%), a boot, a hand (measured 12-13).
LIMB = .17                      # an arm's or a leg's box, on each side of its joints
HAND = .2                       # a hand's, round its knuckles and the way to its wrist
FOOT = .27                      # a foot's, round its ankle and toes
EYE = (.2, .14)                 # an eye's, round its middle, in the face's width (across, down)
MOUTH = (.18, .1)               # the mouth's
OUTSIDE = .25                   # of a guessed box's size: how far past it SAM 2.1's answer is kept

# Back to front. What has no tag stays where it was listed.
DEPTH = ('background', 'hair_back', 'tail', 'foot_l', 'foot_r', 'shin_l', 'shin_r', 'leg_l', 'leg_r', 'neck', 'body', 'skirt',
         'arm_l', 'arm_r', 'forearm_l', 'forearm_r', 'hand_l', 'hand_r', 'ear_l', 'ear_r', 'head', 'face', 'eyewhite_l',
         'eyewhite_r', 'iris_l', 'iris_r', 'eye_l', 'eye_r', 'lash_l', 'lash_r', 'nose', 'mouth', 'mouth_open',
         'brow_l', 'brow_r', 'hair_side', 'hair_front', 'accessory')
HEADS = ('head', 'face', 'hair_front', 'hair_side', 'hair_back', 'ear_l', 'ear_r')
_log = logging.getLogger(__name__)


class CannotDecompose(ValueError):
    """The pieces asked for cannot be cut out. Its text is a whole translated sentence for the user."""


class ModelMissing(CannotDecompose):
    """SAM 2.1 cannot run here. ``state`` is ``sam2_engine.status()``: 'no-model' (it can be downloaded,
    ``studio/sam2_setup.download``), 'no-runtime' or 'unsupported'."""

    def __init__(self, state):
        super().__init__({
            'no-model': tr('AI 拆层要先下载 SAM 2.1（约 309 MB，只下载一次）：右键图片片段，打开「AI 拆层…」，点「下载」'),
            'no-runtime': tr('AI 拆层要用本机识别的运行环境，请先在模型工坊里准备好它'),
        }.get(state, tr('这台电脑不能运行 SAM 2.1（要有 NVIDIA 显卡），可以改用「自动绑骨」，或者导入分层的 PSD')))
        self.state = state


class Layers(list):
    """``decompose``'s layers. ``filled_by``: 'lama' or 'opencv', what painted the hidden parts; ``notes``: sentences
    for the user about what was left out."""

    def __init__(self, layers=(), filled_by='opencv', notes=()):
        super().__init__(layers)
        self.filled_by, self.notes = filled_by, list(notes)


# ---------------------------------------------------------------- masks

def model_state() -> str:
    """'ready', or why SAM 2.1 cannot run (``sam2_engine.status``)."""
    from ..media import sam2_engine
    return sam2_engine.status()


def piece_mask(rgba, piece, *, stopped=lambda: False) -> np.ndarray:
    """What SAM 2.1 takes the piece for, (h, w) uint8, cleaned up and cut to what is drawn. The first call starts the
    model, some ten seconds; a later one on the same picture takes a fraction of a second. For a thread."""
    from ..media import sam2_engine
    with sam2_engine.using():       # from before the worker is asked for until it has answered
        mask = _asked(_shown(rgba), rgba.shape[:2], piece, stopped)
    return _cleaned(mask, piece, rgba[..., 3])


def _shown(rgba):
    """The picture as the model gets it: without its clear parts' hidden colours, not larger than it can use."""
    import cv2
    high, wide = rgba.shape[:2]
    share = min(1., MODEL_SIDE/max(high, wide))
    if share < 1:
        size = max(1, round(wide*share)), max(1, round(high*share))
        rgba = cv2.resize(rgba, size, interpolation=cv2.INTER_AREA)
    alpha = rgba[..., 3:].astype(np.float32)/255
    return (rgba[..., :3]*alpha+np.float32(BEHIND)*(1-alpha)+.5).astype(np.uint8)


def _asked(rgb, size, piece, stopped):
    """The model's own answer at the picture's size."""
    import cv2
    from ..media import sam2_engine
    engine = sam2_engine.shared()
    if engine is None:
        raise ModelMissing(sam2_engine.status())
    if stopped():
        raise InterruptedError
    high, wide = size
    kx, ky = rgb.shape[1]/wide, rgb.shape[0]/high
    points, box = prompts(piece, wide, high)
    single = box is None and len(points) == 1 and points[0][2] and not piece.get('auto')    # the user's one click
    try:
        with sam2_engine.lease(timeout=20):
            mask = engine.segment(rgb, [(x*kx, y*ky, on) for x, y, on in points],
                                  None if box is None else (box[0]*kx, box[1]*ky, box[2]*kx, box[3]*ky), candidates=single)
            if single:
                mask = part_of(mask, rgb, (points[0][0]*kx, points[0][1]*ky))
    except sam2_engine.EngineError as error:
        _log.warning('SAM 2.1 gave no mask for a puppet piece: %s', error)
        if 'no-gpu' in str(error):
            sam2_engine.refuse('no-gpu')
            raise ModelMissing('unsupported') from error
        raise CannotDecompose(tr('SAM 2.1 这次没有跑成，请再试一次；还不行就重新打开程序')) from error
    if stopped():
        raise InterruptedError
    mask = np.array(mask) if mask.shape == (high, wide) else cv2.resize(np.array(mask), (wide, high), interpolation=cv2.INTER_LINEAR)
    if box is not None and piece.get('auto'):
        # A guessed box is where the piece is: what the model gives beyond it is the next piece (the chin for a mouth).
        left, top, right, bottom = box
        room_x, room_y = OUTSIDE*(right-left), OUTSIDE*(bottom-top)
        kept = np.zeros_like(mask)
        rows = np.s_[max(0, int(top-room_y)):int(math.ceil(bottom+room_y)), max(0, int(left-room_x)):int(math.ceil(right+room_x))]
        kept[rows] = mask[rows]
        mask = kept
    return mask


WHOLE = .85                     # an answer covering this much of the drawn figure is the figure, not a part
RATED = .5                      # of the best predicted IoU, what an answer needs to be taken over it
NEAR = .015                     # of the picture's longer side: bits of an answer this close to the clicked one are of it


def part_of(candidates, rgb, spot=None) -> np.ndarray:
    """Of the model's answers to one click, the largest it rates at least half as well as its best that is not the
    whole figure; of each answer only what is joined to the clicked place (``at_spot``), as an answer for the face also
    holds the hands, the same colour, and one for a boot the other boot.

    SAM rates highest what it is surest of, and on flat colours that is often a bit of the part: a highlight on a hand,
    one strand. Measured on the sample bunny's PSD layers (one click in the middle of each of 15 parts), its own choice
    covered the part's visible pixels with a mean IoU of .51 and this one .57: hands and a foot from .3-.5 to .84-.95,
    the front hair .34 to .46, the face .53 to .34 (its answer takes in the eyes). A part inside a part still comes out
    on its own, as each pixel goes to the smallest piece. One character only: a guess where the model has no choice."""
    drawn = np.any(rgb != np.uint8(BEHIND), axis=2)
    if drawn.mean() > .98 and (colour := ground(rgb)) is not None:       # an opaque picture: its figure, not its ground
        figure = np.abs(rgb.astype(np.int16)-colour).max(axis=2) > PLAIN
        drawn = figure if figure.mean() >= .02 else drawn
    drawn = max(1, int(np.count_nonzero(drawn)))
    if spot is not None:
        candidates = [(at_spot(mask, spot), score) for mask, score in candidates]
    scores = [-1. if score is None else score for _mask, score in candidates]
    best = max(scores)
    sizes = [int(np.count_nonzero(np.asarray(mask) > 127)) for mask, _score in candidates]
    parts = [index for index, size in enumerate(sizes) if 0 < size <= WHOLE*drawn and scores[index] >= RATED*best]
    if not parts:
        return candidates[scores.index(best)][0]
    return candidates[max(parts, key=lambda index: sizes[index])][0]


def at_spot(mask, spot) -> np.ndarray:
    """What of ``mask`` is joined to ``spot`` (x, y), counting bits closer than ``NEAR`` as joined; the bit nearest it
    when the spot is outside."""
    import cv2
    mask = np.asarray(mask)
    inside = (mask > 127).astype(np.uint8)
    if not inside.any():
        return mask
    reach = max(3, round(NEAR*max(mask.shape)) | 1)
    count, labels = cv2.connectedComponents(cv2.dilate(inside, np.ones((reach, reach), np.uint8)))
    if count <= 2:
        return mask
    x = min(max(round(spot[0]), 0), mask.shape[1]-1)
    y = min(max(round(spot[1]), 0), mask.shape[0]-1)
    label = labels[y, x]
    if not label:
        ys, xs = np.nonzero(labels)
        label = labels[ys, xs][int(np.argmin((xs-x)**2+(ys-y)**2))]
    return np.where(labels == label, mask, 0).astype(mask.dtype)


def prompts(piece, width, height):
    """(points as (x, y, belongs), box or None) of a piece, checked and kept on the picture."""
    name = piece.get('name') or piece.get('tag') or ''
    points = []
    for point in piece.get('points') or ():
        if not isinstance(point, (list, tuple)) or len(point) not in (2, 3) or not all(_finite(value) for value in point):
            raise CannotDecompose(tr('「{name}」的点不对，每个点要写成 [x, y, 1 或 0]', name=name))
        points.append((min(max(float(point[0]), 0.), width-1.), min(max(float(point[1]), 0.), height-1.),
                       len(point) < 3 or bool(point[2])))
    box = piece.get('box')
    if box is not None:
        if not isinstance(box, (list, tuple)) or len(box) != 4 or not all(_finite(value) for value in box):
            raise CannotDecompose(tr('「{name}」的框不对，要写成 [左, 上, 右, 下]', name=name))
        left, right = sorted((min(max(float(box[0]), 0.), width), min(max(float(box[2]), 0.), width)))
        top, bottom = sorted((min(max(float(box[1]), 0.), height), min(max(float(box[3]), 0.), height)))
        box = (left, top, right, bottom) if right-left >= 2 and bottom-top >= 2 else None
    if box is None and not any(on for _x, _y, on in points):
        raise CannotDecompose(tr('「{name}」还没有点，请在图上点一下它', name=name))
    return points, box


def _finite(value):
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool) and math.isfinite(value)


def _cleaned(mask, piece, alpha):
    """Solid, without the model's grain: the parts somebody pointed at and the larger ones, their pinholes closed."""
    import cv2
    drawn = alpha > 8
    solid = ((mask > 127) & drawn).astype(np.uint8)
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(solid, connectivity=4)
    if count < 2:
        return np.zeros_like(solid)
    areas = stats[:, cv2.CC_STAT_AREA].copy()
    areas[0] = 0
    keep = areas >= .06*areas.max()
    for x, y, on in prompts(piece, alpha.shape[1], alpha.shape[0])[0]:
        if on and labels[int(y), int(x)]:
            keep[labels[int(y), int(x)]] = True
    keep[0] = False
    solid = keep[labels].astype(np.uint8)
    holes, labels, stats, _centres = cv2.connectedComponentsWithStats((1-solid) & drawn.astype(np.uint8), connectivity=4)
    small = stats[:, cv2.CC_STAT_AREA] < max(12, .004*solid.sum())
    small[0] = False
    if holes > 1:
        # A hole on the figure's own edge is no hole but what lies beside the piece.
        outside = cv2.dilate((~drawn).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        small[np.unique(labels[outside])] = False
        solid[small[labels]] = 1
    return solid*np.uint8(255)


# ---------------------------------------------------------------- the pieces and the rest

def in_order(wanted) -> list[dict]:
    """The pieces from back to front by what their tags usually are; one without a tag stays in front of the one
    listed before it."""
    depths, last = [], -1.
    for piece in wanted:
        tag = piece.get('tag') or ''
        last = float(DEPTH.index(tag)) if tag in DEPTH else last+.001
        depths.append(last)
    return [piece for _depth, _index, piece in sorted(zip(depths, range(len(depths)), wanted), key=lambda row: row[:2])]


def decompose(rgba, wanted, *, masks=None, progress=None, stopped=None, seams=True) -> Layers:
    """The layers of ``wanted`` (see the module's text) and of what nobody asked for, the back one first.

    ``masks``: one (h, w) uint8 mask for each piece, or None for a piece SAM 2.1 is to be asked about; without it the
    model is asked for all. ``progress(share 0..1, what is being done)``; ``stopped()`` true ends it with
    ``InterruptedError``. ``seams`` False leaves LaMa out: a second, not twenty (``ai_fill.painter``). Seconds, so for a
    thread."""
    progress, stopped = progress or (lambda share, words: None), stopped or (lambda: False)
    rgba = checked(rgba)
    alpha, pieces, notes = rgba[..., 3], [dict(piece) for piece in wanted], []
    drawn = int(np.count_nonzero(alpha > 8))
    if not drawn:
        raise CannotDecompose(tr('这张图是空的'))
    for number, piece in enumerate(pieces, 1):
        piece['name'] = str(piece.get('name') or '').strip() or tr('图层 {n}', n=number)
        piece['tag'] = str(piece.get('tag') or '')
    found, rgb = [], None
    from ..media import sam2_engine
    with sam2_engine.using():       # recognition that starts now does not take the model between two pieces
        for index, piece in enumerate(pieces):
            progress(.5*index/len(pieces), tr('正在找「{name}」', name=piece['name']))
            mask = masks[index] if masks is not None else None
            if mask is None:
                rgb = _shown(rgba) if rgb is None else rgb
                mask = _cleaned(_asked(rgb, alpha.shape, piece, stopped), piece, alpha)
            elif np.shape(mask) != alpha.shape:
                raise CannotDecompose(tr('「{name}」的蒙版和图片大小不一样', name=piece['name']))
            mask = np.asarray(mask) > 127
            twin = next((other for other, theirs in found if _overlap(mask, theirs) > SAME), None)
            if np.count_nonzero(mask & (alpha > 8)) < max(16, LEAST*drawn):
                words = tr('图上没有找到「{name}」，请换个位置点', name=piece['name'])
            elif twin is not None:
                words = tr('「{name}」和「{other}」选中的是同一块，请给其中一个多点几下', name=piece['name'], other=twin['name'])
            else:
                found.append((piece, mask))
                continue
            if not piece.get('auto'):
                raise CannotDecompose(words)
            notes.append(tr('没有单独拆出「{name}」', name=piece['name']))
    if stopped():
        raise InterruptedError
    if not found:
        raise CannotDecompose(tr('这张图没有拆出任何图层，请自己在图上点出要拆的部分'))
    progress(.52, tr('正在分开图层'))
    owner = _owners([mask for _piece, mask in found], alpha, guessed=all(piece.get('auto') for piece, _mask in found))
    order = [piece for piece, _mask in found]
    tagged = {piece['tag'] for piece in order}
    if ((owner == 0) & (alpha > 0)).any():
        rest, at = _rest_named(owner, alpha, order, tagged)
        order.insert(at, rest)
        # The rest was number 0; now each number is a place in the drawing order.
        numbers = np.array([at]+[index+(index >= at) for index in range(len(found))], np.int16)
    else:
        numbers = np.array([-1]+list(range(len(found))), np.int16)
    place = np.where(alpha > 0, numbers[owner], -1)
    layers, filled_by = _painted(rgba, place, order, lambda share, words: progress(.55+.45*share, words), stopped, seams)
    progress(1., tr('图层已拆好'))
    return Layers(layers, filled_by, notes)


def checked(rgba) -> np.ndarray:
    rgba = np.asarray(rgba)
    if rgba.ndim != 3 or rgba.shape[2] not in (3, 4) or rgba.dtype != np.uint8 or not rgba.size:
        raise ValueError('expected an RGBA uint8 picture')
    return rgba if rgba.shape[2] == 4 else np.dstack((rgba, np.full(rgba.shape[:2], 255, np.uint8)))


def _overlap(one, other):
    both = np.count_nonzero(one & other)
    return both/max(1, np.count_nonzero(one | other))


def _owners(masks, alpha, guessed=False):
    """(h, w) int16: which piece each drawn pixel goes to, 1 for the first mask, 0 for the rest. ``guessed``: nobody chose the pieces,
    so what is left over inside one (a shine on the hair, the glasses on a face) goes with it."""
    import cv2
    high, wide = alpha.shape
    grow = max(1, round(max(high, wide)/1100))
    round_ = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*grow+1, 2*grow+1))
    owner = np.zeros((high, wide), np.int16)
    for index in sorted(range(len(masks)), key=lambda index: -np.count_nonzero(masks[index])):
        owner[masks[index]] = index+1           # the largest first, so that a smaller one takes its pixels
    # Each is grown by a hair over what is behind it: the line around a piece is its own, and left behind it would
    # stay as a ghost where the piece was.
    for number in range(1, len(masks)+1):
        owner[(cv2.dilate((owner == number).astype(np.uint8), round_) > 0) & (owner < number)] = number
    drawn = alpha > 0
    # The figure's soft edge goes with the solid pixel beside it: the model's masks fade out there.
    solid = alpha >= SOLID
    rim = drawn & ~solid & (cv2.distanceTransform((alpha > 8).astype(np.uint8), cv2.DIST_L2, 3) <= 3+grow)
    if solid.any() and rim.any():
        owner[rim] = _nearest(owner, solid)[rim]
    # Crumbs and slivers of anything go to what lies beside them.
    least, loose = max(12, CRUMB*np.count_nonzero(drawn)), np.zeros_like(drawn)
    slim = max(3, round(.0045*max(high, wide)))
    thin = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*slim+1, 2*slim+1))
    for number in range(len(masks)+1):
        own = ((owner == number) & drawn).astype(np.uint8)
        count, labels, stats, _centres = cv2.connectedComponentsWithStats(own, connectivity=8)
        areas = stats[:, cv2.CC_STAT_AREA].copy()
        areas[0] = 0
        if count > 1:
            small = areas < (least*4 if number == 0 else min(least, .2*areas.max()))
            small[0] = False
            loose |= small[labels]
        if number == 0 and own.any():
            body = cv2.dilate(cv2.morphologyEx(own, cv2.MORPH_OPEN, thin), thin)
            loose |= (own > 0) & (body == 0)
    if guessed:
        loose |= _enclosed(owner, drawn)
    firm = drawn & ~loose
    if loose.any() and firm.any():
        owner[loose] = _nearest(owner, firm)[loose]
    if np.count_nonzero((owner == 0) & drawn) < .004*np.count_nonzero(drawn):
        some = (owner > 0) & drawn
        left = (owner == 0) & drawn
        owner[left] = _nearest(owner, some)[left]
    return owner


def _enclosed(owner, drawn):
    """The patches of the rest, and those a piece has besides its largest, that have one other piece nearly all around
    them and are smaller than that."""
    import cv2
    out = np.zeros_like(drawn)
    areas = np.bincount(owner[drawn])
    for own in range(len(areas)):
        count, labels, stats, _centres = cv2.connectedComponentsWithStats(((owner == own) & drawn).astype(np.uint8), connectivity=8)
        largest = int(stats[1:, cv2.CC_STAT_AREA].argmax())+1 if own and count > 1 else 0
        for number in range(1, count):
            x, y, across, down, area = stats[number]
            if number == largest:
                continue
            box = np.s_[max(0, y-3):y+down+3, max(0, x-3):x+across+3]
            patch = labels[box] == number
            ring = (cv2.dilate(patch.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~patch
            around = np.bincount(np.where(drawn[box][ring], owner[box][ring], 0), minlength=len(areas))
            around[[0, own]] = 0
            most = int(around.argmax())
            if around[most] >= .7*ring.sum() and area < areas[most]:
                out[box] |= patch
    return out


def _nearest(values, known):
    """``values`` everywhere as the nearest pixel of ``known`` has it."""
    rows, columns = _nearest_places(known)
    return values[rows, columns]


def _rest_named(owner, alpha, order, tagged):
    """(the piece of what nobody asked for, its place in the drawing order). Named after where it is."""
    rest = (owner == 0) & (alpha > 0)
    rows = np.flatnonzero(rest.any(axis=1))
    seen = np.flatnonzero((alpha > 8).any(axis=1))
    middle = (np.average(np.arange(rest.shape[0]), weights=rest.sum(axis=1))-seen[0])/max(1, seen[-1]-seen[0])
    if np.count_nonzero(alpha >= SOLID) > .98*alpha.size and 'background' not in tagged:
        return {'name': tr('背景'), 'tag': 'background'}, 0
    if 'body' not in tagged and tagged & set(HEADS) and (middle > .5 or rows[-1] >= seen[-1]-.05*len(alpha)):
        tag, name = 'body', tr('身体')
    elif not tagged & {'head', 'face'} and middle <= .5:
        tag, name = 'head', tr('头部')
    else:
        tag, name = '', tr('其余部分')
    depth = DEPTH.index(tag or 'body')
    at = next((index for index, piece in enumerate(order) if piece['tag'] not in DEPTH or DEPTH.index(piece['tag']) >= depth),
              len(order))
    return {'name': name, 'tag': tag}, at


# ---------------------------------------------------------------- the pictures of the layers

def _painted(rgba, place, order, progress, stopped, seams=True):
    """([Layer] for each number of ``place``, what painted the hidden parts)."""
    import cv2
    high, wide = place.shape
    alpha = rgba[..., 3]
    reach = max(4, round(REACH*max(high, wide)))
    inside = cv2.distanceTransform((alpha >= SOLID).astype(np.uint8), cv2.DIST_L2, 3) > 3
    reaches = extents(rgba, place, order, reach, inside)
    jobs = []
    for number, piece in enumerate(order):
        if reaches[number] is None:
            continue
        own = place == number
        under, guide = reaches[number]
        left, top, right, bottom = _bounds(own | under, 3)
        box = np.s_[top:bottom, left:right]
        open_ = place[box] < number
        if guide is not None:
            guide = (guide[0][box], guide[1][box])
        jobs.append((piece, box, own[box], under[box], guide, open_))
    paint, filled_by = painter(rgba, jobs, progress, stopped, seams)
    layers = []
    for index, (piece, box, own, under, _guide, _open) in enumerate(jobs):
        if stopped():
            raise InterruptedError
        progress(index/len(jobs), tr('正在补上被挡住的部分'))
        rgb = paint(index)
        # A pixel of softness around the piece where it ends inside the figure, with the picture's colours, so that at
        # rest nothing changes; the figure's own edge stays as it was.
        drawn = (alpha[box] > 0).astype(np.float32)
        whole = cv2.GaussianBlur((own | under).astype(np.float32)*drawn, (0, 0), .7)
        share = np.clip(whole/np.maximum(cv2.GaussianBlur(drawn, (0, 0), .7), 1e-3)/.72, 0, 1)
        share[share < .1] = 0
        own_alpha = np.where(share > 0, alpha[box], 0).astype(np.float32)
        out = np.dstack((rgb, np.clip(own_alpha*share+.5, 0, 255).astype(np.uint8)))
        layers.append(Layer(name=piece['name'], rgba=out, x=int(box[1].start), y=int(box[0].start), tag=piece['tag']))
    return layers, filled_by


def _bounds(mask, room):
    rows, columns = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    high, wide = mask.shape
    return (max(0, int(columns[0])-room), max(0, int(rows[0])-room), min(wide, int(columns[-1])+1+room),
            min(high, int(rows[-1])+1+room))


# ---------------------------------------------------------------- what to ask for

def proposals(rgba, joints=None) -> list[dict]:
    """The pieces an ordinary picture of a character has, from back to front, each marked ``'auto': True``. ``joints``:
    from ``ai_pose.joints``, or None: ``ai_pose.template_joints`` finds head and limbs by the outline and the skin."""
    import cv2
    from . import ai_pose
    rgba = checked(rgba)
    share = min(1., GUESS_SIDE/max(rgba.shape[:2]))
    if share < 1:           # a guess needs no more, and it has the menu's dialog waiting
        rgba = cv2.resize(rgba, (max(1, round(rgba.shape[1]*share)), max(1, round(rgba.shape[0]*share))),
                          interpolation=cv2.INTER_AREA)
        joints = {name: [x*share, y*share, sure] for name, (x, y, sure) in (joints or {}).items()}
    alpha, pieces = rgba[..., 3], []
    joints = dict(joints or ai_pose.template_joints(rgba))
    inner = _depth_inside(alpha)
    face, skin = ai_pose.face_spot(rgba, joints)
    full = np.count_nonzero(alpha >= SOLID) > .98*alpha.size

    def add(tag, name, points, box=None, against=()):
        points = [point for point in (_on_figure(inner, spot) for spot in points) if point is not None]
        if points or box is not None:
            away = [point for point in (_on_figure(inner, spot) for spot in against) if point is not None]
            spots = [(*spot, 1) for spot in points]+[(*spot, 0) for spot in away]
            pieces.append({'name': name, 'tag': tag, 'points': [[round(x/share, 1), round(y/share, 1), on] for x, y, on in spots],
                           **({'box': [round(float(value)/share, 1) for value in box]} if box else {}), 'auto': True})

    if full:        # no clear pixel around the figure: what is not the figure is the background
        high, wide = alpha.shape
        add('body', tr('身体'), [ai_pose.middle(joints, 'neck', 'hip') or (wide/2, high*.6)], figure_box(rgba, joints))
    sides = (('l', tr('左')), ('r', tr('右')))
    span = _span(joints, alpha.shape)
    sure = lambda name: joints.get(name) is not None and joints[name][2] >= .3      # noqa: E731
    legs = {}
    for side, word in sides:
        leg = [joints.get(f'{name}_{side}') for name in ('hip', 'knee', 'ankle')]
        if None not in leg and leg[2][1]-leg[0][1] > .12*alpha.shape[0] and leg[0][2] >= .3:
            legs[side] = (word, [_between(leg[0], leg[1], .45), _between(leg[1], leg[2], .4)], leg)
    for side, (word, spots, leg) in legs.items():
        other = legs.get('r' if side == 'l' else 'l')
        add(f'leg_{side}', tr('{side}腿', side=word), spots, _around([joint for joint in leg if joint[2] >= .3], LIMB*span),
            against=other[1] if other else ())
        if sure(f'ankle_{side}') and sure(f'toe_{side}'):
            ends = [joints[f'ankle_{side}'], joints[f'toe_{side}']]
            add(f'foot_{side}', tr('{side}脚', side=word), [_between(*ends, .5)], _around(ends, FOOT*span))
    arms = []
    for side, word in sides:
        arm = [joints.get(f'{name}_{side}') for name in ('shoulder', 'elbow', 'wrist')]
        if None not in arm and arm[0][2] >= .3 and arm[1][2] >= .3:
            spots = [_between(arm[0], arm[1], .5), _between(arm[1], arm[2], .5)]
            arms.append((f'arm_{side}', tr('{side}手臂', side=word), spots, _around([joint for joint in arm if joint[2] >= .3], LIMB*span)))
            if sure(f'wrist_{side}') and sure(f'hand_{side}'):
                # Not back over the wrist: a box round wrist and knuckles took in the coat's cuff strap.
                wrist, hand = joints[f'wrist_{side}'], joints[f'hand_{side}']
                add(f'hand_{side}', tr('{side}手', side=word), [hand], _beyond(_between(wrist, hand, .15), hand, HAND*span))
    chest = ai_pose.middle(joints, 'neck', 'hip')
    if chest is not None and not full and joints['neck'][2] >= .3:
        add('body', tr('身体'), [chest, _between(joints['neck'], joints['hip'], .25)],
            against=[arm[2][0] for arm in arms]+([face] if face else []))
    for tag, name, spots, box in arms:
        add(tag, name, spots, box, against=[chest] if chest is not None else [])
    ears = ai_pose.ears_on_top(alpha, joints)
    for (side, word), ear in zip(sides, ears):
        if ear is not None:
            add(f'ear_{side}', tr('{side}耳', side=word), [], ear)
    if face is not None:
        # A box says it best: one point finds the fringe or one lock, a point that says no makes the edges grainy.
        rows, columns = np.flatnonzero(skin.any(axis=1)), np.flatnonzero(skin.any(axis=0))
        room = .04*(columns[-1]-columns[0]+rows[-1]-rows[0])
        add('face', tr('脸'), [], (columns[0]-room, rows[0]-room, columns[-1]+1+room, rows[-1]+1+room))
        hair = _hair_box(rgba, inner, skin, joints)
        if hair is not None:
            add('hair_front', tr('头发'), [], hair)
        # Eyes and mouth only where the model saw them: they are what blinks and talks. In a small box each, a share of
        # the face's width: on the full-body bunny a point alone had the mouth take the face from the nose down.
        width = columns[-1]-columns[0]+1
        for part, word, (across, down) in (('eye_l', tr('左眼'), EYE), ('eye_r', tr('右眼'), EYE), ('mouth', tr('嘴'), MOUTH)):
            if joints.get(part) is not None and joints[part][2] >= .5:
                add(part, word, [joints[part][:2]], _around([joints[part]], across*width, down*width))
    elif joints.get('head') is not None:
        add('head', tr('头部'), [joints['head'][:2]])
    return in_order(pieces)


def _between(one, other, share):
    return one[0]+(other[0]-one[0])*share, one[1]+(other[1]-one[1])*share


def _around(joints, across, down=None):
    """[left, top, right, bottom] round ``joints``, ``across`` wider on each side and ``down`` taller."""
    xs, ys = [joint[0] for joint in joints], [joint[1] for joint in joints]
    down = across if down is None else down
    return [min(xs)-across, min(ys)-down, max(xs)+across, max(ys)+down]


def _beyond(start, end, room):
    """[left, top, right, bottom] from ``start`` on past ``end``: ``room`` more on every side but the one ``start`` is on."""
    left, top, right, bottom = _around([start, end], room)
    across, down = end[0]-start[0], end[1]-start[1]
    if abs(down) >= abs(across):
        top, bottom = (start[1], bottom) if down > 0 else (top, start[1])
    else:
        left, right = (start[0], right) if across > 0 else (left, start[0])
    return [left, top, right, bottom]


def _span(joints, shape):
    """How wide the shoulders are (or the hips, times 1.6), what the boxes round limbs are measured in; not less than
    6% of the picture's longer side, as a figure turned sideways has them close together."""
    least = .06*max(shape)
    for one, other, times in (('shoulder_l', 'shoulder_r', 1.), ('hip_l', 'hip_r', 1.6)):
        a, b = joints.get(one), joints.get(other)
        if a is not None and b is not None and min(a[2], b[2]) >= .3:
            return max(least, times*math.hypot(a[0]-b[0], a[1]-b[1]))
    return 2.5*least


def _depth_inside(alpha):
    import cv2
    return cv2.distanceTransform(np.pad((alpha >= SOLID).astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]


def _on_figure(inner, spot):
    """The place itself where the figure is solid, else the nearest one a few pixels inside it; None when it is far off."""
    high, wide = inner.shape
    x, y = min(max(float(spot[0]), 0.), wide-1.), min(max(float(spot[1]), 0.), high-1.)
    if inner[int(y), int(x)] >= 3:
        return round(x, 1), round(y, 1)
    room = max(12, round(.06*max(high, wide)))
    top, left = max(0, int(y)-room), max(0, int(x)-room)
    near = inner[top:int(y)+room+1, left:int(x)+room+1]
    rows, columns = np.nonzero(near >= 3)
    if not len(rows):
        return None
    best = np.argmin((rows+top-y)**2+(columns+left-x)**2)
    return float(columns[best]+left), float(rows[best]+top)


def _hair_box(rgba, inner, skin, joints):
    """The box around the hair that the face is in, by the commonest colour above the face; None when that is skin."""
    import cv2
    high, wide = inner.shape
    rows, columns = np.flatnonzero(skin.any(axis=1)), np.flatnonzero(skin.any(axis=0))
    size = max(rows[-1]-rows[0], columns[-1]-columns[0])+1
    top, bottom = max(0, round(rows[0]-size)), max(1, round(rows[0]+.25*size))
    left, right = max(0, round(columns[0]-.25*size)), min(wide, round(columns[-1]+.25*size))
    part = rgba[top:bottom, left:right, :3]
    own = (inner[top:bottom, left:right] > 2) & ~skin[top:bottom, left:right]
    if np.count_nonzero(own) < 50:
        return None
    coarse = (part >> 5).astype(np.int32)
    code = coarse[..., 0]*64+coarse[..., 1]*8+coarse[..., 2]
    colour = np.median(part[own & (code == np.bincount(code[own], minlength=512).argmax())], axis=0)
    # Its shades too: what is nearly as dark, and the same hue. Lines of the drawing split it, so they are closed.
    alike = (np.abs(rgba[..., :3].astype(np.float32)-colour).sum(-1) < 110) & (inner > 0)
    alike[:max(0, int(rows[0]-2.2*size))] = False
    alike[min(high, int(rows[-1]+1.6*size)):] = False
    alike[:, :max(0, int(columns[0]-1.3*size))] = alike[:, min(wide, int(columns[-1]+1.3*size)):] = False
    grain = max(3, round(.05*size)) | 1
    alike = cv2.morphologyEx(alike.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((grain, grain), np.uint8))
    _count, labels, stats, _centres = cv2.connectedComponentsWithStats(alike, connectivity=8)
    near = labels[top:bottom, left:right][own]
    near = near[near > 0]
    if not len(near):
        return None
    x, y, across, down, area = stats[np.bincount(near).argmax()]
    if area < .1*size*size:
        return None
    room = .03*size
    return max(0, x-room), max(0, y-room), min(wide, x+across+room), min(high, y+down+room)


def summary(layers) -> list[dict]:
    """What the layers are, for an agent or a log: name, tag and the box on the picture."""
    return [{'name': layer.name, 'tag': layer.tag,
             'box': [layer.x, layer.y, layer.x+layer.rgba.shape[1], layer.y+layer.rgba.shape[0]]} for layer in layers]


def piece(value: Mapping) -> dict:
    """A piece as ``decompose`` takes it, from what an agent or the dialog gives (only the fields it knows)."""
    return {key: value[key] for key in ('name', 'tag', 'points', 'box', 'auto') if value.get(key) is not None}


def foreground(rgba, joints, *, stopped=lambda: False):
    """Segment the subject before proposing its parts, preserving transparency at existing edges. SAM 2.1 is given a
    box round the figure (``figure_box``): with one round the whole picture it answers with the background (the
    user's full-body picture on a light grey ground: 0.000 of the figure, against 0.988 with the box)."""
    from . import ai_pose
    rgba = checked(rgba)
    h, w = rgba.shape[:2]
    alpha = rgba[..., 3]
    if np.count_nonzero(alpha < 16) > .025*alpha.size:
        return rgba
    chest = ai_pose.middle(joints, 'neck', 'hip') or (w/2, h*.55)
    mask = piece_mask(rgba, {'name': tr('主体'), 'points': [[*chest, 1]], 'box': figure_box(rgba, joints)}, stopped=stopped)
    inside = mask > 127
    border = np.concatenate([inside[0], inside[-1], inside[:, 0], inside[:, -1]])
    if np.count_nonzero(inside) < 16 or inside.all() or border.mean() > .5:        # nothing, everything, or the ground
        raise CannotDecompose(tr('没有分出主体，请手动点选或框选'))
    cut = rgba.copy()
    cut[..., 3] = np.minimum(alpha, mask)
    return cut


def figure_box(rgba, joints) -> list[float]:
    """[left, top, right, bottom] round the figure of an opaque picture: round what is not the colour of a plain border,
    else round the joints DWPose is sure of, else nearly the whole picture."""
    import cv2
    from . import ai_pose
    h, w = rgba.shape[:2]
    rgb = rgba[..., :3].astype(np.int16)
    if (colour := ground(rgb)) is not None:
        drawn = cv2.morphologyEx((np.abs(rgb-colour).max(axis=2) > PLAIN).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        rows, columns = np.nonzero(drawn)
        if len(rows):
            room = .02*max(h, w)
            return [max(0., columns.min()-room), max(0., rows.min()-room), min(float(w), columns.max()+1+room),
                    min(float(h), rows.max()+1+room)]
    sure = [(x, y) for x, y, score in (joints or {}).values() if score >= ai_pose.SURE]
    if len(sure) >= 5:
        xs, ys = [x for x, _y in sure], [y for _x, y in sure]
        return [max(0., min(xs)-.08*w), max(0., min(ys)-.08*h), min(float(w), max(xs)+.08*w), min(float(h), max(ys)+.03*h)]
    return [w*.025, h*.01, w*.975, h*.99]


def ground(rgb):
    """The colour of a plain border round the picture (nine in ten of its pixels within ``PLAIN`` of it), or None."""
    rgb = np.asarray(rgb).astype(np.int16)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    colour = np.median(border, axis=0)
    return colour if np.mean(np.abs(border-colour).max(axis=1) <= PLAIN) > .9 else None
