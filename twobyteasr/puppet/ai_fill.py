"""What the layers of AI 拆层 get where a piece in front hides them (no Qt, no engine).

Where (``extents``). A piece goes on under what covers it as far as it would be seen if that moved a little (``reach``
around it, ``_reached``). A piece that is one thing goes on to its whole shape, the convex hull of what is seen of it:
the face under the eyes and the fringe, an ear under the hair; an eye under its lashes, but no farther than that (before
12-13 an eye spread its red four times as far as it was hidden). The back hair fills the back of the head behind the
face. An eye or an ear much more hidden than its twin takes the twin's mirrored outline and colours where they fit what
is seen of it (``_mirrored``).

What (``painter``). The colours of the piece itself, flat, the way Live2D artists paint under a piece: its palette
(k-means of the pixels inside its line), each hidden pixel the colour of the patch nearest it, smoothed into patches
with soft edges; the face all skin, a hand its commonest colour, the back hair its own darker colour. A long piece (an
ear, a sleeve, a trouser leg, a lock) carries its seen colours on along its length (``_swept``): an ear's pink rim goes
on round its white inside down to its root. Where the piece has a line round it, the line goes on along the
edge of what was painted. Next to what is seen the paint fades in from the edge's own colours, and LaMa (when it is
installed, the anime model first) gives that seam its grain, on the flat colours: given a whole piece with most of it a
hole it painted grey, and taken whole even in the seam its colours drifted (measured 12-13 on the sample bunny, off
the artist's colours: flat 1.07, its seam 1.31, its grain 1.16).
"""
from __future__ import annotations

import logging
import math

import numpy as np

from ..i18n import tr

PALETTE = 6                     # colours of a piece's palette at most
MARGIN = .004                   # of the picture's longer side: how far a shaped piece goes past its hull
SEAM = .012                     # of the piece's longer side, at least 3 px: next to what is seen, where the paint fades in
SMOOTH = .03                    # of the piece's longer side: the patches of palette are no smaller than this
TWIN = .75                      # of the smaller twin's own pixels, how many its mirrored twin must cover
LINE = 12                       # how much darker (L of Lab) a piece's rim must be than its inside to be a line
LONG = 1.5                      # a piece this many times longer than wide goes on along its length (``_swept``)
CARRY = .5                      # of its seen length: how far it goes on
SOFT = .015                     # of the piece's longer side: how soft the edges between its patches of colour are

# Its whole shape and what is seen if the piece in front moves: an ear goes on into the head, a hand into the sleeve.
WHOLE = frozenset({'face', 'head', 'ear_l', 'ear_r', 'hand_l', 'hand_r'})
# Its whole shape and no farther, with its line round it.
SHAPED = frozenset({'eye_l', 'eye_r', 'eyewhite_l', 'eyewhite_r', 'iris_l', 'iris_r', 'mouth', 'mouth_open', 'nose',
                    'brow_l', 'brow_r', 'lash_l', 'lash_r'})
TORSO = frozenset({'body', 'neck', 'skirt'})
ONE_COLOUR = WHOLE | {'neck'}                # painted in its commonest colour: skin, the inside of an ear
SKULL = frozenset({'head', 'face', 'hair_front'})            # what the back hair is behind
# Round pieces: the ellipse their seen outline draws is where they end under what covers them.
ROUND = frozenset({'face', 'head', 'eye_l', 'eye_r', 'eyewhite_l', 'eyewhite_r', 'iris_l', 'iris_r', 'mouth', 'mouth_open'})
ROUNDER = 2.5                   # an ellipse more than this times the seen piece is not its shape
TWINS = (('eye_l', 'eye_r'), ('eyewhite_l', 'eyewhite_r'), ('iris_l', 'iris_r'), ('ear_l', 'ear_r'))
_log = logging.getLogger(__name__)


# ---------------------------------------------------------------- where

def extents(rgba, place, order, reach, inside):
    """[(under, guide) or None for each number of ``place``]: where piece ``number`` goes on under the pieces in front of
    it, an (h, w) bool; ``guide`` is (colours (h, w, 3), where (h, w) bool) its mirrored twin gives, or None."""
    high, wide = place.shape
    margin = max(2, round(MARGIN*max(high, wide)))
    tags = [str(piece.get('tag') or '') for piece in order]
    owns = [place == number for number in range(len(order))]
    skull = np.zeros((high, wide), bool)
    for own, tag in zip(owns, tags):
        if tag in SKULL:
            skull |= own
    out = []
    for number, (own, tag) in enumerate(zip(owns, tags)):
        if not own.any():
            out.append(None)
            continue
        front = (place > number) & inside
        if not front.any():
            out.append([front, None])
            continue
        round_ = _fitted(own, place < number) if tag in ROUND else None
        if tag in SHAPED:
            shape = _grown(_hull(own) if round_ is None else _hull(own) | round_, margin)
        elif tag in WHOLE:
            shape = _hull(own) | _reached(own, reach) | (False if round_ is None else round_)
        elif tag == 'hair_back' and skull.any():
            rows = np.flatnonzero(skull.any(axis=1))
            level = np.zeros_like(own)
            level[rows[0]:rows[-1]+1] = True
            shape = _hull(skull | (own & level)) | _reached(own, reach)
        else:
            near = _near(own, (3 if tag in TORSO else 2)*reach)
            shape = (_hull(own, each=True) & near) | _reached(own, reach)
        out.append([front & shape, None])
    for one, other in TWINS:
        if one in tags and other in tags:
            _mirrored(rgba, place, owns, out, tags.index(one), tags.index(other), inside)
    return [tuple(item) if item is not None else None for item in out]


def _hull(mask, each=False, least=.1):
    """``mask`` and the convex hull of its parts (``each``: of each part on its own), leaving out crumbs smaller than
    ``least`` of its largest part."""
    import cv2
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if count < 2:
        return mask.copy()
    areas = stats[1:, cv2.CC_STAT_AREA]
    kept = [number for number in range(1, count) if stats[number, cv2.CC_STAT_AREA] >= least*areas.max()]
    out = np.zeros(mask.shape, np.uint8)
    groups = [[number] for number in kept] if each else [kept]
    for group in groups:
        points = []
        for number in group:
            x, y, across, down, _area = stats[number]
            part = (labels[y:y+down, x:x+across] == number).astype(np.uint8)
            outlines, _tree = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            points.extend(outline.reshape(-1, 2)+(x, y) for outline in outlines)
        cv2.fillConvexPoly(out, cv2.convexHull(np.vstack(points).astype(np.int32)), 1)
    return (out > 0) | mask


def _fitted(own, open_):
    """The ellipse through the piece's seen outline (where it meets what is behind it or nothing), when that is its
    shape: it holds what is seen of it and is not much more; else None."""
    import cv2
    rim = own & (cv2.dilate(open_.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    rows, columns = np.nonzero(rim)
    if len(rows) < 12:
        return None
    step = max(1, len(rows)//2000)
    try:
        ellipse = cv2.fitEllipse(np.column_stack((columns[::step], rows[::step])).astype(np.float32))
    except cv2.error:
        return None
    (x, y), (across, down), _angle = ellipse
    area = np.count_nonzero(own)
    if not (np.isfinite([x, y, across, down]).all() and across > 2 and down > 2) or math.pi*across*down/4 > ROUNDER*area:
        return None
    shape = np.zeros(own.shape, np.uint8)
    cv2.ellipse(shape, ellipse, 1, -1)
    shape = shape > 0
    if np.count_nonzero(own & _grown(shape, 2)) < .9*area:
        return None
    return shape


def _grown(mask, by):
    import cv2
    return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*by+1, 2*by+1))) > 0


def _near(mask, reach):
    import cv2
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 3) <= reach


def _reached(own, reach):
    """Where a piece may go on behind what covers it: ``reach`` around it, across gaps three times as wide, and in the
    holes it has. Not farther: where the piece in front ends at the figure's edge, more would stick out behind it."""
    import cv2
    near = _near(own, reach)
    share = min(1., 400/max(own.shape))
    size = max(1, round(own.shape[1]*share)), max(1, round(own.shape[0]*share))
    small = cv2.resize(own.astype(np.uint8)*np.uint8(255), size, interpolation=cv2.INTER_AREA)
    small = (small > 127).astype(np.uint8)
    width = 2*max(1, round(3*reach*share))+1
    pad = width
    small = cv2.copyMakeBorder(small, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (width, width)))
    outlines, _tree = cv2.findContours(small, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(small, outlines, -1, 1, cv2.FILLED)
    small = small[pad:-pad, pad:-pad]
    return near | (cv2.resize(small, own.shape[::-1], interpolation=cv2.INTER_LINEAR) > 0)


def _mirrored(rgba, place, owns, out, one, other, inside):
    """The more hidden of two twins goes on to the other's mirrored outline, with its colours, where that fits: what is
    seen of it lies inside the mirror image and the mirror image does not cover what lies behind it."""
    import cv2
    if out[one] is None or out[other] is None:
        return
    sizes = np.count_nonzero(owns[one]), np.count_nonzero(owns[other])
    if min(sizes) >= .8*max(sizes) or min(sizes) < 16:
        return
    source, target = (one, other) if sizes[0] > sizes[1] else (other, one)
    rows, columns = np.nonzero(owns[source])
    top, left = rows.min(), columns.min()
    template = owns[source][top:rows.max()+1, left:columns.max()+1][:, ::-1]
    colours = rgba[top:rows.max()+1, left:columns.max()+1, :3][:, ::-1]
    down, across = template.shape
    high, wide = place.shape
    seen = owns[target]
    # Not the twin: what is drawn behind it, and where nothing is drawn.
    barred = ((place >= 0) & (place < target)) | (rgba[..., 3] < 8)
    rows, columns = np.nonzero(seen)
    y0, y1 = max(0, rows.min()-down), min(high, rows.max()+1+down)
    x0, x1 = max(0, columns.min()-across), min(wide, columns.max()+1+across)
    score = seen[y0:y1, x0:x1].astype(np.float32)-barred[y0:y1, x0:x1].astype(np.float32)
    if score.shape[0] < down or score.shape[1] < across:
        return
    found = cv2.matchTemplate(score, template.astype(np.float32), cv2.TM_CCORR)
    _low, _best, _at, (dx, dy) = cv2.minMaxLoc(found)
    y, x = y0+dy, x0+dx
    placed = np.zeros((high, wide), bool)
    placed[y:y+down, x:x+across] = template
    if np.count_nonzero(placed & seen) < TWIN*np.count_nonzero(seen) or \
            np.count_nonzero(placed & barred) > .1*np.count_nonzero(placed):
        return
    guide = np.zeros((high, wide, 3), np.uint8)
    guide[y:y+down, x:x+across] = colours
    front = (place > target) & inside
    out[target][0] = out[target][0] | (front & placed)
    out[target][1] = (guide, placed)


# ---------------------------------------------------------------- what

def painter(rgba, jobs, progress, stopped, seams=True):
    """(``paint(index)`` -> the colours of job ``index`` with its hidden part painted, which way that was done: 'opencv'
    for the flat paint alone, else the LaMa model that remade the seams). ``seams`` False: the flat paint only (a second).

    A job is (piece, box, own, under, guide, open_): ``own`` the piece's seen pixels and ``under`` its hidden ones in
    ``box``, ``guide`` the mirrored twin's (colours, where) or None, ``open_`` where in ``box`` neither the piece nor a
    piece in front of it is (its own line is drawn against that)."""
    flats = [None]*len(jobs)

    def flat(index):
        if flats[index] is None:
            piece, box, own, under, guide, open_ = jobs[index]
            flats[index] = flat_paint(rgba[box][..., :3], own, under, str(piece.get('tag') or ''), guide, open_)
        return flats[index]

    seams, model = _by_lama(rgba, jobs, flat, progress, stopped) if seams else (None, None)

    def paint(index):
        import cv2
        out = flat(index)
        if seams is None or seams[index] is None:
            return out
        _piece, _box, own, under, _guide, _open = jobs[index]
        weight = _seam_weight(own, under)[..., None]
        # LaMa's grain only, on the flat colours: its own colours drifted (the sample bunny 1.31 off the artist's
        # against 1.07 flat, 12-13).
        made = seams[index].astype(np.float32)
        grain = made-cv2.GaussianBlur(made, (0, 0), max(1., _seam(own)/2))
        return np.clip(out+grain*weight+.5, 0, 255).astype(np.uint8)
    return paint, model or 'opencv'


def flat_paint(rgb, own, under, tag='', guide=None, open_=None):
    """``rgb`` with ``under`` painted in the piece's own colours (see the module's text)."""
    import cv2
    out = rgb.copy()
    if not under.any() or not own.any():
        return out
    high, wide = own.shape
    firm = _firm(own)
    rows, columns = _nearest_places(firm)
    centres, colours, labels = _palette(rgb, firm)
    counts = np.bincount(labels, minlength=len(centres))
    if tag in ONE_COLOUR:
        fill = np.broadcast_to(colours[int(counts.argmax())], rgb.shape).copy()
    elif tag == 'hair_back':
        big = np.flatnonzero(counts >= .15*counts.sum())
        fill = np.broadcast_to(colours[int(big[np.argmin(centres[big, 0])])], rgb.shape)
    else:
        known = np.full((high, wide), -1, np.int32)
        known[firm] = labels
        nearest = known[rows, columns]
        # The patch of palette around each pixel, not only its nearest pixel: single pixels of the edge would streak.
        share = min(1., 256/max(high, wide))
        size = max(2, round(wide*share)), max(2, round(high*share))
        votes = np.stack([cv2.resize((nearest == number).astype(np.float32), size, interpolation=cv2.INTER_AREA)
                          for number in range(len(centres))], axis=-1)
        blur = max(1., SMOOTH*max(high, wide)*share)
        votes = np.stack([cv2.GaussianBlur(votes[..., n], (0, 0), blur) for n in range(votes.shape[-1])], axis=-1)
        chosen = cv2.resize(votes.argmax(axis=-1).astype(np.uint8), (wide, high), interpolation=cv2.INTER_NEAREST)
        far = cv2.distanceTransform((~own).astype(np.uint8), cv2.DIST_L2, 3)
        chosen = np.where(far <= _seam(own), nearest, chosen)
        fill = _softened(colours[chosen], under, SOFT*max(high, wide))
    if tag not in SHAPED | TORSO and tag != 'hair_back' and (tag not in ONE_COLOUR or tag.startswith('ear')):
        swept, found = _swept(rgb, firm, under)
        if found is not None:
            fill[found] = swept[found]
    out[under] = fill[under]
    if guide is not None:
        colours_, where = guide
        mirrored = under & where
        out[mirrored] = colours_[mirrored]
    # Next to what is seen, the edge's own colours fade into the flat paint.
    edge = cv2.GaussianBlur(rgb[rows, columns].astype(np.float32), (0, 0), max(1., _seam(own)/3))
    weight = np.clip(cv2.distanceTransform((~own).astype(np.uint8), cv2.DIST_L2, 3)/_seam(own), 0, 1)[..., None]
    mixed = np.clip(edge*(1-weight)+out*weight+.5, 0, 255).astype(np.uint8)
    out[under] = mixed[under]
    if tag in SHAPED and open_ is not None:
        _lined(out, rgb, own, under, firm, open_)
    return out


def _softened(fill, under, blur):
    """``fill`` with the edges between its patches blurred inside ``under``: flat paint in patches with sharp corners
    read as cut paper."""
    import cv2
    if blur < 1:
        return fill
    weight = cv2.GaussianBlur(under.astype(np.float32), (0, 0), blur)
    soft = cv2.GaussianBlur(fill.astype(np.float32)*under[..., None], (0, 0), blur)/np.maximum(weight, 1e-3)[..., None]
    out = fill.copy()
    out[under] = np.clip(soft[under]+.5, 0, 255).astype(np.uint8)
    return out


def _swept(rgb, firm, under):
    """(colours, where) a long piece has under what covers it, its seen colours carried on along its length: an ear's
    white rim and pink inside on into its root under the hair, a sleeve's folds, a lock's strands. Painted in its
    commonest colour the sample bunny's ear roots came out all white (12-13). (None, None) for a piece about as wide as
    long. Where no seen pixel lies along its length from a hidden one, ``where`` is False."""
    import cv2
    rows, columns = np.nonzero(firm)
    if len(rows) < 50 or not under.any():
        return None, None
    points = np.column_stack((columns, rows)).astype(np.float64)
    centre = points.mean(axis=0)
    values, vectors = np.linalg.eigh(np.cov((points-centre).T))
    if values[0] <= 0 or math.sqrt(values[1]/values[0]) < LONG:
        return None, None
    along = vectors[:, 1]
    # Turned so that its length runs down the columns of a canvas big enough to hold it whichever way it lies.
    angle = math.degrees(math.atan2(along[1], along[0]))-90
    high, wide = firm.shape
    side = int(math.ceil(math.hypot(high, wide)))+2
    turn = cv2.getRotationMatrix2D((wide/2, high/2), angle, 1.)
    turn[:, 2] += (side/2-wide/2, side/2-high/2)
    back = cv2.invertAffineTransform(turn)
    flat = dict(dsize=(side, side), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    seen = cv2.warpAffine(firm.astype(np.uint8), turn, **flat) > 0
    colours = cv2.warpAffine(np.ascontiguousarray(rgb), turn, dsize=(side, side), flags=cv2.INTER_LINEAR)
    # A few seen pixels deep, not the last one: a single pixel at the edge would streak.
    weight = cv2.blur(seen.astype(np.float32), (1, 5))
    colours = cv2.blur(colours.astype(np.float32)*seen[..., None], (1, 5))/np.maximum(weight, 1e-3)[..., None]
    index = np.arange(side)[:, None]
    above = np.maximum.accumulate(np.where(seen, index, -1), axis=0)
    below = side-1-np.maximum.accumulate(np.where(seen, side-1-index, -1)[::-1], axis=0)[::-1]
    has_above, has_below = above >= 0, below <= side-1
    below = np.where(has_below & ~seen.any(axis=0)[None], side, below)
    has_below &= below < side
    nearer = np.where(has_above & (~has_below | (index-above <= below-index)), above, np.where(has_below, below, -1))
    # Not farther than half its seen length. The sample bunny's ears' short roots came out better than flat (5 against
    # 10 off the artist's colours); its small body, carried on sideways over twice its size, worse (30 against 17):
    # clothes on the trunk are not painted this way.
    length = np.ptp(np.nonzero(seen)[0])+1
    found = (nearer >= 0) & (np.abs(index-nearer) <= CARRY*length)
    column = np.broadcast_to(np.arange(side)[None], (side, side))
    carried = np.zeros((side, side, 3), np.float32)
    carried[found] = colours[nearer[found], column[found]]
    carried = cv2.warpAffine(np.clip(carried+.5, 0, 255).astype(np.uint8), back, dsize=(wide, high), flags=cv2.INTER_LINEAR)
    found = cv2.warpAffine(found.astype(np.uint8), back, dsize=(wide, high), flags=cv2.INTER_NEAREST) > 0
    # Only as far across as the piece is seen: past its sides the column holds nothing of it.
    return carried, found & under


def _seam(own):
    return max(3., SEAM*max(own.shape))


def _seam_weight(own, under):
    """How much of LaMa's paint is taken: all of it in the seam next to what is seen, fading out beyond."""
    import cv2
    far = cv2.distanceTransform((~own).astype(np.uint8), cv2.DIST_L2, 3)
    seam = _seam(own)
    return np.where(under, np.clip(2-far/seam, 0, 1), 0).astype(np.float32)


def _firm(own):
    """The piece without the line round it, where it is wide enough to have more than its line."""
    import cv2
    high, wide = own.shape
    inner = cv2.distanceTransform(np.pad(own.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    for deep in (max(3., .011*max(high, wide)), 2.):
        kept = cv2.morphologyEx((inner > deep).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
        if np.count_nonzero(kept) > .25*np.count_nonzero(own):
            return kept
    return own


def _palette(rgb, firm):
    """(centres in Lab (k, 3), colours in RGB (k, 3) uint8, the label of each pixel of ``firm`` in row order)."""
    import cv2
    lab = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2LAB).astype(np.float32)
    pixels = lab[firm]
    count = min(PALETTE, max(1, len(pixels)//40))
    sample = pixels if len(pixels) <= 20000 else pixels[np.random.default_rng(0).choice(len(pixels), 20000, replace=False)]
    if count == 1 or len(sample) < 2:
        labels = np.zeros(len(pixels), np.int32)
        centres = pixels.mean(axis=0, keepdims=True)
    else:
        criteria = (cv2.TERM_CRITERIA_EPS+cv2.TERM_CRITERIA_MAX_ITER, 20, .5)
        cv2.setRNGSeed(1213)            # the same picture is painted the same every time
        _compact, _labels, centres = cv2.kmeans(sample, count, None, criteria, 2, cv2.KMEANS_PP_CENTERS)
        labels = np.empty(len(pixels), np.int32)
        for start in range(0, len(pixels), 200000):
            chunk = pixels[start:start+200000]
            labels[start:start+len(chunk)] = ((chunk[:, None, :]-centres[None])**2).sum(axis=-1).argmin(axis=1)
    seen = rgb[firm]
    colours = np.array([np.median(seen[labels == number], axis=0) if np.any(labels == number) else
                        cv2.cvtColor(centres[None, None, number].astype(np.uint8), cv2.COLOR_LAB2RGB)[0, 0]
                        for number in range(len(centres))]).astype(np.uint8)
    return centres, colours, labels


def _lined(out, rgb, own, under, firm, open_):
    """Where the piece has a darker line round its seen edge, the same line round the edge of what was painted (for a
    shaped piece that edge is its hull: where it would end)."""
    import cv2
    lab = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2LAB)[..., 0].astype(np.float32)
    depth = cv2.distanceTransform(np.pad(own.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    # The seen edge: where the piece meets what is behind it or nothing, not a piece in front of it.
    rim = own & (cv2.dilate(open_.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (depth <= 2)
    if np.count_nonzero(rim) < 12 or not firm.any():
        return
    inside = float(np.median(lab[firm]))
    band = own & (depth <= max(3., .02*max(own.shape))) & (cv2.dilate(rim.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
    dark = band & (lab < inside-LINE)
    if np.count_nonzero(dark & rim) < .5*np.count_nonzero(rim):
        return
    width = max(1., float(np.percentile(depth[dark], 80)))
    edge = cv2.distanceTransform(np.pad((own | under).astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    drawn = under & (edge <= width)
    out[drawn] = np.median(rgb[dark], axis=0).astype(np.uint8)


def _nearest_places(known):
    import cv2
    _distance, labels = cv2.distanceTransformWithLabels((~known).astype(np.uint8), cv2.DIST_L2, 5,
                                                       labelType=cv2.DIST_LABEL_PIXEL)
    rows, columns = np.nonzero(known)
    places = np.zeros(labels.max()+1, np.int64)
    places[labels[rows, columns]] = np.arange(len(rows))
    found = places[labels]
    return rows[found], columns[found]


# ---------------------------------------------------------------- the seam, by LaMa

def _by_lama(rgba, jobs, flat, progress, stopped):
    """([LaMa's colours job by job, None where nothing is hidden], the model's name); (None, None) when it is not
    installed or fails. LaMa sees the piece with its flat paint and remakes the seam only."""
    import tempfile
    from pathlib import Path
    from PIL import Image
    from ..recognition import lama_inpaint
    wanted = [index for index, job in enumerate(jobs) if np.count_nonzero(job[3]) > 64]
    try:
        model = lama_inpaint.puppet_model()
        if model is None or not wanted:
            return None, None
        with tempfile.TemporaryDirectory(prefix='puppet-fill-') as work:
            work, orders = Path(work), []
            for index in wanted:
                _piece, box, own, under, _guide, _open = jobs[index]
                seam = _seam_weight(own, under) > 0
                Image.fromarray(flat(index)).save(work/f'{index}.png', compress_level=1)
                Image.fromarray(seam.astype(np.uint8)*np.uint8(255)).save(work/f'{index}-hole.png', compress_level=1)
                orders.append((work/f'{index}.png', work/f'{index}-hole.png', work/f'{index}-out.png'))
            done = lama_inpaint.erase_frames(orders, cancel=stopped, model=lama_inpaint.model_path(model),
                                             progress=lambda n, of: progress(.9*n/max(1, of), tr('LaMa 正在接上被挡住的部分')))
            cleaned = [None]*len(jobs)
            for index, path in zip(wanted, done):
                with Image.open(path) as image:
                    cleaned[index] = np.asarray(image.convert('RGB'))
            return cleaned, model
    except lama_inpaint.LamaCancelled as error:
        raise InterruptedError from error
    except Exception as error:          # no LaMa this time: the flat paint stands on its own
        _log.warning('LaMa did not remake the seams of a puppet: %s', error)
        return None, None
