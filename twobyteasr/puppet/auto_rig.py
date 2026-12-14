"""Bones, parameters and sway for a character in layers, by rules (no AI, no Qt, no engine).

    layers = tags_of(layers)                    what each layer is, one that holds a left and a right one cut in two
    document = rigged(document, alphas)         a document of such layers, ready to move

What a layer is, its tag (``TAGS``), comes from its name in Chinese, English or Japanese (also the names See-Through
gives), else from the group it is in, else, when the names of a character say nothing at all, from where the layers are
and how large. ``_l`` is the left of the picture, whatever the name says. Wrong guesses cost little: a layer nobody
knows goes with the head or the body it lies on.

``rigged`` puts everything in proportion to the face (its width and height) or the whole figure:

- bones ``root``, ``hip``, ``spine``, ``neck``, ``head``, arms and legs, those that have something to carry. Parts hang
  on one whole; a body, and an arm in one piece, get a mesh that bends between two (``weights.auto_weights``).
- the agreed parameters (the plan's section 五) that have something to move. ``+`` is to the right of the screen for
  ``head_x``, ``eye_x`` and ``body_x``, down for ``head_y`` (a nod) and ``eye_y``, clockwise for ``head_tilt``, up for
  ``brow_y``. Turning the head is 2.5D: what is in front moves farther than what is behind (``DEPTH``), the middle of
  the face farther than its rim.
- blinking: the eye shrinks to a line where its lashes come down. A layer of shut eyes, hidden until now, takes over
  when there is one. The same for ``mouth`` and ``mouth_open``.
- sway chains on hair, long ears, tail and skirt (``SWAY``): the layer is held where it grows, by two fixed pins and the
  chains' roots, and up to three strands swing.

A character with nothing to go by (one layer, names that say nothing) breathes and sways as a whole: every part bends
with the same field, so that they stay together.

What an earlier rig left in the document (bones, parameters, keyforms, expressions, ik) is replaced; pins and chains a
part has already are kept, and it gets no others.
"""
from __future__ import annotations

import copy
import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from ..i18n import tr
from . import document as documents
from .ai_pose import bone_name
from .layers import GROUP, Layer, group_of

PAIRED = ('ear', 'brow', 'eye', 'eyewhite', 'iris', 'lash', 'arm', 'forearm', 'hand', 'leg', 'shin', 'foot')
SINGLE = ('head', 'face', 'hair_front', 'hair_side', 'hair_back', 'nose', 'mouth', 'mouth_open', 'neck', 'body', 'skirt',
          'tail', 'accessory', 'background')
TAGS = SINGLE + tuple(f'{kind}_{side}' for kind in PAIRED for side in 'lr')

# What a name says, the first that fits. Kinds that are no tag: 'hair' (front or back by its place among the layers),
# 'blush' (an accessory of the face), 'eye_shut'.
_NAMES = [(kind, re.compile(pattern)) for kind, pattern in (
    ('background', r'背景|底图|底圖|\bbackgrounds?\b|\bbg\b|\bpaper\b|用紙|纸张|紙張'),
    ('body', r'连衣裙|連衣裙|ワンピース|\bdress\b|领口|領口|袖口|口袋'),
    ('accessory', r'发饰|髮飾|髪飾|发夹|髮夾|发卡|发箍|发带|髮帶|头饰|頭飾|头绳|\bhair ?(pin|clip|band|ornament|accessor|tie|bow|ribbon)'
                  r'|耳环|耳環|耳饰|耳飾|耳坠|耳钉|イヤリング|ピアス|\bear ?(ring|wear|muff|phone|bud)|耳机|耳機|ヘッドホン'
                  r'|\bhead ?(phone|set|wear|band|dress|gear)|眼镜|眼鏡|メガネ|めがね|\bglasses\b|\beye ?(wear|patch|glass)|眼罩|眼帯'
                  r'|\bgoggles?\b|项链|項鏈|ネックレス|\bneck ?(wear|lace|tie)|领带|領帶|ネクタイ|领结|領結|围巾|圍巾|マフラー|\bscar(f|ves)\b'
                  r'|帽|\bhats?\b|\bcap\b|リボン|蝴蝶结|蝴蝶結|丝带|絲帶|缎带|\bribbons?\b|\bbow\b|饰|飾|アクセ|\baccessor|\bcrown\b|王冠|皇冠'
                  r'|(?<![嘴口眼])角$|\bhorns?\b|\bwings?\b|翅膀|\bhalo\b|光环|光環|口罩|面具|マスク|\bmask\b|\bkey ?(ring|chain)\b|钥匙'
                  r'|\bobjects?\b|道具|武器|小物'),
    ('blush', r'腮红|腮紅|脸红|臉紅|红晕|紅暈|頬|ほほ|ほっぺ|チーク|\bblush|\bcheeks?\b'),
    ('brow', r'眉|\b(eye ?)?brows?\b|まゆ|マユ'),
    ('eye_shut', r'闭眼|閉眼|闭目|閉目|閉じ|\beyes? ?(closed?|shut)\b|\b(closed?|shut) ?eyes?\b|\bblink\b'),
    ('lash', r'睫|まつげ|まつ毛|マツゲ|眼线|眼線|アイライン|\blash(es)?\b|\beye ?(lash(es)?|line|liner|lids?)\b|眼皮|眼睑|眼瞼|瞼|まぶた|二重'),
    ('eyewhite', r'眼白|白目|白眼|しろめ|巩膜|\beye ?whites?\b|\bwhites? of\b|\bscleras?\b'),
    ('iris', r'瞳|虹膜|眼珠|眼球|黑眼|黒目|黑目|くろめ|\biris(es)?\b|\birides\b|\bpupils?\b|\beye ?balls?\b'
             r'|(眼|目|\beyes?\b).{0,3}(高光|ハイライト|\bhighlights?\b)'),
    ('mouth_open', r'张嘴|張嘴|张开|開口|开口|口開|口内|嘴里|嘴内|口腔|牙|歯|舌|\b(teeth|tooth|tongue)\b|\bmouth ?(open|inside|inner|in)\b'
                   r'|\b(open|inner) ?mouth\b|開いた口|あ口'),
    ('mouth', r'嘴|口|唇|くち|\bmouth\b|\blips?\b'),
    ('nose', r'鼻|\bnose\b'),
    ('eye', r'眼|目|\beyes?\b'),
    ('hair_front', r'刘海|劉海|浏海|前发|前髪|前髮|呆毛|アホ毛|あほ毛|\bbangs?\b|\bfringe\b|\bahoge\b|\bfront ?hair\b|\bhair ?front\b'),
    ('hair_side', r'侧发|側髮|側髪|鬓|鬢|横髪|橫髮|横发|もみあげ|サイド|双马尾|雙馬尾|ツインテ|\bside ?(hair|locks?|burns?)\b|\bhair ?side\b'
                  r'|\b(twin|pig) ?tails?\b'),
    ('hair_back', r'后发|后髮|後髪|後髮|後ろ髪|马尾|馬尾|ポニーテ|\b(back|rear) ?hair\b|\bhair ?back\b|\bpony ?tail\b'),
    ('hair', r'头发|頭髮|髪|髮|发丝|头毛|^([左右前后顶侧碎长短]|\d| )*发( |\d|[左右])*$|\bhairs?\b'),
    ('forearm', r'前臂|小臂|下臂|前腕|\bfore ?arms?\b|\blower ?arms?\b'),
    ('hand', r'手腕|手掌|手指|手套|手首|\bhand ?wear\b|\bgloves?\b|\bfingers?\b'),
    ('arm', r'手臂|胳膊|上臂|腕|袖|うで|\barms?\b|\bsleeves?\b'),
    ('hand', r'手|\bhands?\b'),
    ('shin', r'小腿|脛|すね|\bshins?\b|\blower ?legs?\b|\bcal(f|ves)\b'),
    ('leg', r'腿|裤|褲|ズボン|パンツ|袜|襪|靴下|\blegs?\b|\bthighs?\b|\bleg ?wear\b|\bpants\b|\btrousers\b|\bshorts\b|\b(stocking|sock)s?\b'),
    ('foot', r'鞋|靴|脚|足|くつ|\bfoot\b|\bfeet\b|\bfoot ?wear\b|\bshoes?\b|\bboots?\b'),
    ('skirt', r'裙|スカート|\bskirts?\b|\bbottom ?wear\b|衣摆|衣擺|下摆|下擺'),
    ('tail', r'尾|しっぽ|シッポ|\btails?\b'),
    ('ear', r'耳|みみ|\bears?\b'),
    ('head', r'^头|^頭|头部|頭部|あたま|\bhead\b'),
    ('face', r'脸|臉|顔|颜|輪郭|轮廓|輪廓|\bface\b|\bfacial\b'),
    ('neck', r'脖|颈|頸|首|くび|\bneck\b'),
    ('body', r'身|躯|軀|胴|体|體|胸|腹|腰|衣|服|外套|トップス|シャツ|からだ|\bbody\b|\btorso\b|\btop ?wear\b|\bshirts?\b|\bcoat\b|\bjacket\b'
             r'|\bcloth(es|ing)?\b|\bchest\b|\bsweater\b|\bhoodie\b|\buniform\b'))]
_FROM_GROUP = ('hair_front', 'hair_side', 'hair_back', 'hair', 'ear', 'brow', 'eye', 'mouth', 'neck', 'body', 'skirt', 'tail',
               'arm', 'forearm', 'hand', 'leg', 'shin', 'foot', 'accessory', 'background')

_ON_HEAD = ('head', 'face', 'hair_front', 'hair_side', 'hair_back', 'hair', 'ear', 'brow', 'eye', 'eye_shut', 'eyewhite', 'iris',
            'lash', 'nose', 'mouth', 'mouth_open', 'blush')
_FEATURES = ('brow', 'eye', 'eye_shut', 'eyewhite', 'iris', 'lash', 'nose', 'mouth', 'mouth_open')
# How far in front of the face's rim (above 0) or behind it: the share of TURN it moves by as the head turns.
DEPTH = {'hair_back': -.7, 'ear': -.35, 'face': 0., 'head': 0., 'hair_side': .35, 'hair_front': .75, 'blush': .6, 'brow': .85,
         'eye': .8, 'eye_shut': .8, 'eyewhite': .8, 'iris': .9, 'lash': .85, 'mouth': .85, 'mouth_open': .85, 'nose': 1.1,
         'accessory': .9}
TURN, NOD = .05, .04                        # of the face's width and height, at the ends of head_x and head_y
# kind: (preset, its numbers laid over the preset's, how far down the layer is held, strands at most, nodes of one at most)
SWAY = {'hair_front': ('breeze', {'wind': {'strength': 2.}}, .42, 3, 4), 'hair_side': ('breeze', {'wind': {'strength': 3.}}, .22, 2, 5),
        'hair_back': ('long_hair', {'wind': {'strength': 1.5, 'frequency': .4, 'gust': .7}}, .45, 3, 4),
        'ear': ('inertia', {'stiffness': 260., 'damping': 14.}, .3, 1, 3),
        'tail': ('breeze', {'wind': {'strength': 5., 'frequency': .5}}, .12, 1, 6),
        'skirt': ('skirt', {'wind': {'strength': 1.5, 'frequency': .4, 'gust': .7}}, .2, 3, 4)}
_GRID = 256                                 # cells along the canvas's longer side where places are compared
_SEEN = 24                                  # alpha from which on a cell counts


def tag_of(name) -> str:
    """What a layer of this name is, without its side (a kind of ``_NAMES``); '' when the name does not say."""
    text = unicodedata.normalize('NFKC', str(name or ''))
    text = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', text)
    text = re.sub(r'(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])|[\s_\-./\\()\[\]{}【】「」:#]+', ' ', text).strip().lower()
    return next((kind for kind, pattern in _NAMES if pattern.search(text)), '')


@dataclass
class _Item:
    """A layer or a part, as the rules look at it."""
    key: object                             # its place in the list, or its part's id
    name: str
    kind: str                               # a kind of ``_NAMES``; '' unknown
    side: str                               # 'l', 'r'; '' both, or a kind without sides
    box: tuple[float, float, float, float]  # what is visible: left, top, right, bottom, canvas pixels
    mask: np.ndarray                        # where it is visible, cells of the canvas
    visible: bool

    @property
    def middle(self):
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2

    @property
    def size(self):
        return self.box[2] - self.box[0], self.box[3] - self.box[1]


def _item(key, name, group, tag, alpha, rect, visible, canvas) -> _Item | None:
    import cv2
    cell = max(canvas) / _GRID
    across, down = max(1, math.ceil(canvas[0] / cell)), max(1, math.ceil(canvas[1] / cell))
    x, y, width, height = rect
    seen = alpha >= _SEEN
    rows, columns = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
    if not len(rows):
        return None
    kx, ky = width / alpha.shape[1], height / alpha.shape[0]
    box = x + columns[0] * kx, y + rows[0] * ky, x + (columns[-1] + 1) * kx, y + (rows[-1] + 1) * ky
    left, top = int(x // cell), int(y // cell)
    wide, high = max(1, math.ceil((x + width) / cell) - left), max(1, math.ceil((y + height) / cell) - top)
    small = cv2.resize(alpha, (wide, high), interpolation=cv2.INTER_AREA) >= _SEEN
    mask = np.zeros((down, across), bool)
    l, t, r, b = max(0, left), max(0, top), min(across, left + wide), min(down, top + high)
    if l < r and t < b:
        mask[t:b, l:r] = small[t - top:b - top, l - left:r - left]
    kind, side = (tag[:-2], tag[-1]) if tag[-2:] in ('_l', '_r') else (tag, '')
    if not kind:
        kind = tag_of(name)
        if not kind:
            kind = next((found for found in map(tag_of, reversed(group.split('/'))) if found in _FROM_GROUP), '')
    return _Item(key, name, kind, side, box, mask, visible)


def _union(items):
    """The box around them all."""
    return (min(item.box[0] for item in items), min(item.box[1] for item in items),
            max(item.box[2] for item in items), max(item.box[3] for item in items))


# ---------------------------------------------------------------- what the layers are

def tags_of(layers) -> list[Layer]:
    """The layers, the bottom one first, each with its tag; one that holds a left and a right one (both eyes, both
    arms) as two. A tag that is there already is kept; '' where nothing says what the layer is."""
    if not layers:
        return []
    canvas = (max(1, max(layer.x + layer.rgba.shape[1] for layer in layers)),
              max(1, max(layer.y + layer.rgba.shape[0] for layer in layers)))

    def looked(layers):
        found = [_item(index, layer.name, layer.group, layer.tag, layer.rgba[..., 3],
                       (layer.x, layer.y, layer.rgba.shape[1], layer.rgba.shape[0]), layer.visible, canvas)
                 for index, layer in enumerate(layers)]
        return [item for item in found if item is not None]
    items = looked(layers)
    _guessed(items, canvas)
    axis, width = _axis(items)
    kinds, out = {item.key: item for item in items}, []
    for index, layer in enumerate(layers):
        item = kinds.get(index)
        halves = None
        if item is not None and item.kind in (*PAIRED, 'hair_side', 'eye_shut') and not item.side:
            halves = _halves(layer, item, axis, width)
        if halves is None:
            out.append(replace(layer))
            continue
        out += halves
    if len(out) != len(layers):
        items = looked(out)
        _guessed(items, canvas)
        axis, width = _axis(items)
    _sided(items, axis, width)
    found = {item.key: _tags(item) for item in items}
    for index, layer in enumerate(out):
        tags = found.get(index) or ()
        layer.tag = tags[0] if tags else ''
    return out


def _tags(item) -> tuple[str, ...]:
    """The document's tags of an item: one, or both sides' for one that holds both."""
    kind = {'blush': 'accessory', 'eye_shut': 'eye', 'hair': 'hair_front'}.get(item.kind, item.kind)
    if kind in PAIRED:
        return tuple(f'{kind}_{side}' for side in item.side or 'lr')
    return (kind,) if kind else ()


def _guessed(items, canvas) -> None:
    """Settle the kinds that take more than a name: a sheet under everything, plain hair, and everything when no name
    says anything."""
    if len(items) > 1 and not items[0].kind and items[0].mask.mean() > .97:
        items[0].kind = 'background'
    if not any(item.kind in (*_ON_HEAD, 'body') for item in items):
        _by_place([item for item in items if item.visible and not item.kind], canvas)
    if not any(item.kind in ('arm', 'forearm') for item in items):
        for item in items:                                      # See-Through's handwear: the whole sleeve
            if item.kind == 'hand' and item.mask.sum() and _long(item.mask):
                item.kind = 'arm'
    faces = [at for at, item in enumerate(items) if item.kind in ('face', 'head')]
    hair = [at for at, item in enumerate(items) if item.kind == 'hair']
    for at in hair:
        behind = at < faces[0] if faces else at != hair[-1]
        items[at].kind = 'hair_back' if behind else 'hair_front'


def _long(mask) -> bool:
    """Whether each piece of it is more than twice as long as it is wide, like an arm and unlike a hand."""
    import cv2
    pieces, _tree = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    sides = [cv2.minAreaRect(piece)[1] for piece in pieces if len(piece) > .3 * max(map(len, pieces))]
    return all(max(side) > 2.2 * min(side) + 2 for side in sides)


def _by_place(items, canvas) -> None:
    """Kinds by place and size alone: a face is what holds a pair of small layers side by side, those are its eyes (and
    brows), one below them its mouth; hair lies over it or sticks out behind, the body is below."""
    if len(items) < 3:
        return
    left, top, right, bottom = _union(items)
    room = (right - left) * (bottom - top)
    small = [item for item in items if item.size[0] * item.size[1] < .03 * room]
    pairs = []
    for at, one in enumerate(small):
        for other in small[at + 1:]:
            (aw, ah), (bw, bh) = one.size, other.size
            apart = abs(one.middle[0] - other.middle[0])
            if (.55 < aw / bw < 1.8 and .5 < ah / bh < 2 and abs(one.middle[1] - other.middle[1]) < .8 * max(ah, bh)
                    and apart > 1.15 * max(aw, bw) and apart < 6 * max(aw, bw)):
                pairs.append((one, other))

    def inside(item, other):
        return other.box[0] <= item.middle[0] <= other.box[2] and other.box[1] <= item.middle[1] <= other.box[3]
    faces = [item for item in items if item not in small and .5 < item.size[0] / max(item.size[1], 1) < 1.8
             and any(inside(a, item) and inside(b, item) for a, b in pairs)]
    if not faces:
        return
    face = min(faces, key=lambda item: item.size[0] * item.size[1])
    face.kind, order = 'face', {id(item): at for at, item in enumerate(items)}
    rows = sorted(((a.middle[1] + b.middle[1]) / 2, at) for at, (a, b) in enumerate(pairs) if inside(a, face) and inside(b, face))
    eyes = pairs[max(rows, key=lambda row: sum(math.prod(item.size) for item in pairs[row[1]]))[1]]
    line = (eyes[0].middle[1] + eyes[1].middle[1]) / 2
    for _y, at in rows:
        for item in pairs[at]:
            if not item.kind:
                near = min(eyes, key=lambda eye: abs(eye.middle[0] - item.middle[0]))
                item.kind = 'brow' if item.box[3] <= near.box[1] + .2 * near.size[1] else 'eye'
    centre = (eyes[0].middle[0] + eyes[1].middle[0]) / 2
    low = sorted((item for item in small if not item.kind and inside(item, face) and item.middle[1] > line
                  and abs(item.middle[0] - centre) < .2 * face.size[0]), key=lambda item: -item.middle[1])
    for item, kind in zip(low, ('mouth', 'nose')):
        item.kind = kind
    for item in items:
        if item.kind or item in small:
            continue
        if item.box[1] > face.middle[1]:
            item.kind = 'body' if item.size[1] > .3 * face.size[1] else 'neck'
        elif item.box[1] < face.middle[1]:
            item.kind = 'hair_front' if order[id(item)] > order[id(face)] else 'hair_back'


def _axis(items) -> tuple[float, float]:
    """(the x that parts left from right, the width of the face or what comes nearest to it)."""
    for kinds in (('face',), ('head',), ('eyewhite', 'iris', 'eye', 'mouth'), ('hair_back', 'hair_front'), ('body',)):
        found = [item for item in items if item.kind in kinds and item.visible] or [item for item in items if item.kind in kinds]
        if found:
            box = _union(found)
            return (box[0] + box[2]) / 2, box[2] - box[0]
    if not items:
        return 0., 1.
    box = _union(items)
    return (box[0] + box[2]) / 2, box[2] - box[0]


def _sided(items, axis, width) -> None:
    """Left or right, by place; '' for what lies across the middle, about as far on one side as on the other."""
    for item in items:
        if item.kind in (*PAIRED, 'eye_shut'):
            both = item.size[0] >= .2 * width and abs(item.middle[0] - axis) < .12 * width
            item.side = '' if both else 'l' if item.middle[0] < axis else 'r'


def _halves(layer, item, axis, width):
    """The layer as its left and its right half, or None when it is not a pair: nothing on one of the sides, or a
    piece of it reaches across."""
    import cv2
    if not (item.box[0] < axis - .1 * width and item.box[2] > axis + .1 * width):
        return None
    alpha = layer.rgba[..., 3]
    share = min(1., 512 / max(alpha.shape))
    small = cv2.resize(alpha, None, fx=share, fy=share, interpolation=cv2.INTER_AREA) if share < 1 else alpha
    count, labels, stats, middles = cv2.connectedComponentsWithStats((small >= _SEEN).astype(np.uint8), connectivity=8)
    middle = (item.middle[0] - layer.x) * small.shape[1] / alpha.shape[1]
    total, sides = stats[1:, cv2.CC_STAT_AREA].sum(), {'l': [], 'r': []}
    for label in range(1, count):
        left, wide, area = stats[label, cv2.CC_STAT_LEFT], stats[label, cv2.CC_STAT_WIDTH], stats[label, cv2.CC_STAT_AREA]
        reach = min(middle - left, left + wide - middle)
        if area > .05 * total and reach > .2 * wide:
            return None
        sides['l' if middles[label][0] < middle else 'r'].append(label)
    if min(sum(stats[label, cv2.CC_STAT_AREA] for label in labels_) for labels_ in sides.values()) < .15 * total:
        return None
    # Each pixel goes with the nearer side's pieces, so that faint edges stay with theirs.
    near = [cv2.distanceTransform((~np.isin(labels, sides[side])).astype(np.uint8), cv2.DIST_L2, 3) for side in 'lr']
    first = cv2.resize((near[0] <= near[1]).astype(np.uint8), alpha.shape[::-1], interpolation=cv2.INTER_NEAREST).astype(bool)
    out = []
    for side, title, kept in (('l', tr('{name}（左）', name=layer.name), first), ('r', tr('{name}（右）', name=layer.name), ~first)):
        rgba = layer.rgba.copy()
        rgba[..., 3][~kept] = 0
        rows, columns = np.flatnonzero(rgba[..., 3].any(axis=1)), np.flatnonzero(rgba[..., 3].any(axis=0))
        cut = rgba[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1].copy()
        tag = f'{item.kind}_{side}' if item.kind in PAIRED else 'hair_side' if item.kind == 'hair_side' else ''
        out.append(replace(layer, name=title, rgba=cut, x=layer.x + int(columns[0]), y=layer.y + int(rows[0]), tag=tag))
    return out


# ---------------------------------------------------------------- the rig

def _parts_for_rig(out, alphas):
    from .ai_pose import hanging_parts
    canvas = out['canvas']['width'], out['canvas']['height']
    items = []
    for part in sorted(out['parts'], key=lambda part: part['order']):
        known = [tag for tag in part['tags'] if tag in TAGS]
        item = _item(part['id'], part['name'], group_of(part), known[0] if known else '', alphas[part['id']], part['rect'],
                     part['visible'], canvas)
        if item is None:
            continue
        if known and tag_of(part['name']) in ('eye_shut', 'blush') and item.kind in ('eye', 'accessory'):
            item.kind = tag_of(part['name'])
        items.append(item)
    if not items:
        return []
    # Use the original unknowns: the pair-of-eyes fallback can mistake a hanging lock for the body.
    unknown = [item for item in items if item.visible and not item.kind]
    _guessed(items, canvas)
    if unknown and len(items) > 1:
        hanging_parts(items, unknown, max(canvas) / _GRID)
    _sided(items, *_axis(items))
    return items


def rigged(document: Mapping, alphas: Mapping[str, np.ndarray]) -> dict:
    """The document with bones, parameters and sway chains for what its parts are (see the module's text).
    ``alphas``: ``layers.alphas``, each part's texture's alpha, (h, w) uint8."""
    out = copy.deepcopy(dict(document))
    for section in ('bones', 'ik', 'parameters', 'keyforms', 'expressions'):
        out.pop(section, None)
    for part in out['parts']:
        part.pop('bone', None)
        part.pop('warp', None)
    out['meshes'] = [{key: value for key, value in mesh.items() if key != 'weights'} for mesh in out['meshes']]
    items = _parts_for_rig(out, alphas)
    if not items:
        return documents.validate(out)
    parts = {part['id']: part for part in out['parts']}
    for item in items:
        part = parts[item.key]
        part['tags'] = [*_tags(item), *(tag for tag in part['tags'] if tag not in TAGS)]
    _Rig(out, items, parts, alphas).build()
    return documents.validate(out)


class _Rig:
    """One rigging; ``document`` is its own and is filled in."""

    def __init__(self, document, items, parts, alphas):
        self.document, self.items, self.parts, self.alphas = document, items, parts, alphas
        self.of = {}
        for item in items:
            self.of.setdefault(item.kind, []).append(item)
        self.bones, self.forms, self.parameters = {}, [], {}
        self.figure = [item for item in items if item.kind != 'background' and item.visible] or items
        self.box = _union(self.figure)

    def some(self, *kinds, visible=True):
        return [item for kind in kinds for item in self.of.get(kind, ()) if item.visible or not visible]

    def build(self):
        head, below = self.some(*_ON_HEAD), self.some('body', 'skirt', 'arm', 'forearm', 'hand', 'leg', 'shin', 'foot')
        if not head and not (below and len(self.figure) > 1):
            self.whole()
        else:
            self.skeleton(head)
            self.hang(head)
            if head:
                self.head(head)
                self.eyes()
                self.mouth()
            self.body()
            for item in self.items:
                if item.visible and item.kind in SWAY:
                    self.sway(item)
        self.document['bones'] = list(self.bones.values())
        self.document['parameters'] = [self.parameters[name] for name in _PARAMETERS if name in self.parameters]
        self.document['keyforms'] = self.forms
        self.document['expressions'] = _expressions(self.parameters)

    # ---- writing

    def bone(self, name, parent, head, tail):
        self.bones[name] = {'id': name, 'name': bone_name(name), 'parent': parent, 'head': [round(float(v), 2) for v in head],
                            'tail': [round(float(v), 2) for v in tail], 'tags': [name]}

    def form(self, parameter, target, stops, *, default=None, auto=None):
        """What a parameter does to ``target``: {value: what is not as at rest}."""
        if parameter not in self.parameters:
            title, group, low, high, normal = _PARAMETERS[parameter]
            self.parameters[parameter] = {'id': parameter, 'name': tr(title), 'min': low, 'max': high,
                                          'default': normal if default is None else default, 'group': tr(group), 'auto': auto}
        at = []
        for value, fields in sorted(stops.items()):
            fields = {key: [round(float(v), 2) for v in field] if key == 'warp' else round(float(field), 4)
                      for key, field in fields.items()}
            at.append({'value': value, **fields})
        self.forms.append({'param': parameter, 'target': target, 'at': at})

    def along(self, bone, dx, dy):
        """A shift on the canvas as the ``x`` and ``y`` of a bone: along its parent's own axes."""
        parent = self.bones.get(self.bones[bone]['parent'])
        if parent is None:
            return {'x': dx, 'y': dy}
        (ax, ay), (bx, by) = parent['head'], parent['tail']
        length = math.hypot(bx - ax, by - ay)
        ux, uy = ((bx - ax) / length, (by - ay) / length) if length else (1., 0.)
        return {'x': dx * ux + dy * uy, 'y': -dx * uy + dy * ux}

    def warp(self, item, field) -> list[float]:
        """The part's bending grid for a field (x, y) -> (dx, dy) of the canvas."""
        part = self.parts[item.key]
        x, y, width, height = part['rect']
        columns, rows = documents.warp_grid(part)
        return [value for row in range(rows + 1) for column in range(columns + 1)
                for value in field(x + width * column / columns, y + height * row / rows)]

    # ---- a character with nothing to go by

    def whole(self):
        left, top, right, bottom = self.box
        middle, height, width = (left + right) / 2, bottom - top, right - left
        self.bone('root', None, (middle, bottom), (middle, bottom - .12 * height))
        self.bone('spine', 'root', (middle, bottom - .12 * height), (middle, top + .1 * height))
        for part in self.document['parts']:
            part['bone'] = 'root'
        for item in self.figure:
            self.form('breath', f'part:{item.key}', {0: {}, 1: {'warp': self.warp(item, lambda x, y: (
                .006 * (x - middle) * _bump((bottom - y) / height, .62), -.012 * height * _ease((bottom - y) / height)))}},
                auto=_auto('breath'))

            def lean(way):
                return self.warp(item, lambda x, y: (way * .02 * min(height, 2 * width) * max(0., (bottom - y) / height) ** 2, 0.))
            self.form('body_x', f'part:{item.key}', {-1: {'warp': lean(-1)}, 0: {}, 1: {'warp': lean(1)}},
                      auto=_auto('sway', amount=.6))

    # ---- bones

    def skeleton(self, head):
        left, top, right, bottom = self.box
        faces, body = self.some('face') or self.some('head'), self.some('body')
        middle = (left + right) / 2
        self.face = None
        if head:
            if faces:
                x0, y0, x1, y1 = _union(faces)
            else:
                features = self.some(*_FEATURES)
                x0, y0, x1, y1 = _union(features or head)
                if features:                                    # a face is about twice what is on it
                    wide, high = x1 - x0, y1 - y0
                    x0, x1, y0, y1 = x0 - .35 * wide, x1 + .35 * wide, y0 - .5 * high, y1 + .3 * high
            self.face = x0, y0, x1, y1
            middle = (x0 + x1) / 2
            crown = min(item.box[1] for item in head if item.kind != 'ear')
            chin = middle, y1 - .12 * (y1 - y0)
        trunk = _union(body) if body else None
        if trunk is None and not head:
            trunk = self.box
        if trunk is not None:
            # The trunk of a figure drawn in one piece ends where its legs begin.
            legs = self.some('leg', 'skirt')
            high = trunk[3] - trunk[1]
            low = min(min(item.box[1] for item in legs) + .12 * high, trunk[3]) if legs else (
                trunk[1] + .5 * high if high > 1.7 * (trunk[2] - trunk[0]) else trunk[3] - .1 * high)
            low = max(low, trunk[1] + .3 * high)
            centre = (trunk[0] + trunk[2]) / 2
            collar = trunk[1] + .08 * high
            self.bone('root', None, (centre, bottom), (centre, max(low, bottom - .1 * (bottom - top))))
            self.bone('hip', 'root', (centre, low), (centre, low - .25 * (low - collar)))
            self.bone('spine', 'hip', (centre, low - .25 * (low - collar)), (centre, collar))
            if head:
                base = self.some('neck')
                base = (base[0].middle[0], max(min(base[0].box[3], collar + .05 * high), chin[1] + 2)) if base else (
                    (centre + middle) / 2, max(collar, chin[1] + 2))
                self.bone('neck', 'spine', base, chin)
                self.bone('head', 'neck', chin, (middle, crown))
        else:
            self.bone('root', None, (middle, bottom), (middle, bottom - .05 * (bottom - top)))
            self.bone('head', 'root', chin, (middle, crown))
        if 'spine' in self.bones:
            for side in 'lr':
                self.limb(side, 'spine', 'arm', 'forearm', 'hand')
                self.limb(side, 'hip', 'leg', 'shin', 'foot')

    def limb(self, side, parent, *joints):
        """The bones of an arm or a leg, from the joint at the body to the far end. One layer for all of it gets two."""
        own = [[item for item in self.some(kind) if item.side == side] for kind in joints]
        if not any(own):
            return
        mask = np.logical_or.reduce([item.mask for items in own for item in items])
        cell = max(self.document['canvas'].values()) / _GRID
        base = np.array(self.bones[parent]['tail' if parent == 'spine' else 'head'])
        line = _centreline(mask, base / cell)
        line = [((x + .5) * cell, (y + .5) * cell) for x, y in line]

        def at(share):
            return line[min(len(line) - 1, round(share * (len(line) - 1)))]

        def nearest(items, spot):
            box = _union(items)
            return min(max(spot[0], box[0]), box[2]), min(max(spot[1], box[1]), box[3])
        start, end = at(0), at(1)
        upper, lower, last = own
        if upper and not lower:                                 # the far half of one piece bends at the middle
            points = [start, at(.5), end]
        elif upper:
            points = [start, nearest(lower, start), end]
        else:
            points = [start, end]
        names = [kind for kind, items in zip(joints, own) if items]
        if upper and not lower:
            names.insert(1, joints[1])
        if last and (upper or lower):
            wrist = nearest(last, points[-2])
            points = [*points[:-1], wrist, end]
            if len(points) > len(names) + 1:
                points = points[:len(names)] + [end]
        above = parent
        for name, head, tail in zip(names, points, points[1:]):
            if math.dist(head, tail) < 1:
                tail = head[0], head[1] + 1
            self.bone(f'{name}_{side}', above, head, tail)
            above = f'{name}_{side}'

    def hang(self, head):
        """Every part on its bone, or on two with a mesh that bends between them."""
        trunk = 'spine' if 'spine' in self.bones else 'root'
        hip = 'hip' if 'hip' in self.bones else 'root'
        around = None
        if head:
            x0, y0, x1, y1 = _union([item for item in head if item.kind != 'ear'])
            around = x0 - .1 * (x1 - x0), y0 - .3 * (y1 - y0), x1 + .1 * (x1 - x0), self.face[3]
        for item in self.items:
            kind, part = item.kind, self.parts[item.key]
            if kind in _ON_HEAD:
                bone = 'head'
            elif kind == 'neck':
                bone = 'neck' if 'neck' in self.bones else 'head' if 'head' in self.bones else trunk
            elif kind in ('skirt', 'tail'):
                bone = hip
            elif f'{kind}_{item.side}' in self.bones:
                bone = f'{kind}_{item.side}'
            elif kind in ('leg', 'shin', 'foot'):
                bone = hip
            elif kind == 'background':
                continue
            elif kind not in ('body', 'arm', 'forearm', 'hand') and around is not None and (
                    around[0] <= item.middle[0] <= around[2] and around[1] <= item.middle[1] <= around[3]):
                bone, item.kind = 'head', item.kind or 'accessory'
            else:
                bone = trunk
            part['bone'] = bone
            pair = {'body': (hip, trunk), 'arm': (f'arm_{item.side}', f'forearm_{item.side}'),
                    'leg': (f'leg_{item.side}', f'shin_{item.side}')}.get(kind)
            lower = {'arm': 'forearm', 'leg': 'shin'}.get(kind)
            if pair and all(name in self.bones for name in pair) and not any(
                    other.side == item.side for other in self.of.get(lower, ())) and item.visible:
                self.bend(part, pair)

    def bend(self, part, bones):
        """A mesh of the part that bends between these bones; the part stays on one when there can be none."""
        from . import weights
        if any(mesh['part'] == part['id'] for mesh in self.document['meshes']):
            return
        trial = dict(self.document, bones=list(self.bones.values()))
        trial = weights.auto_weights(trial, part['id'], list(bones), self.alphas[part['id']])
        self.document['meshes'] = trial['meshes']

    # ---- the head

    def head(self, head):
        x0, y0, x1, y1 = self.face
        width, height, middle, level = x1 - x0, y1 - y0, (x0 + x1) / 2, (y0 + y1) / 2
        on_head = [item for item in self.items if self.parts[item.key].get('bone') == 'head']
        across, down = TURN * width, NOD * height
        self.form('head_x', 'bone:head', {-1: self.along('head', -.35 * across, 0), 0: {}, 1: self.along('head', .35 * across, 0)})
        self.form('head_y', 'bone:head', {-1: self.along('head', 0, -.35 * down), 0: {}, 1: self.along('head', 0, .5 * down)})
        self.form('head_tilt', 'bone:head', {-1: {'rotation': -10}, 0: {}, 1: {'rotation': 10}})
        if 'neck' in self.bones:
            self.form('head_tilt', 'bone:neck', {-1: {'rotation': -3}, 0: {}, 1: {'rotation': 3}})
        for item in on_head:
            part = f'part:{item.key}'
            if item.kind in ('face', 'head'):
                # The middle of the face comes forward, its rim stays: what is painted on it moves with the features.
                by = .75 if item.kind == 'face' else 1.1

                def bulge(dx, dy):
                    left, top, right, bottom = item.box
                    return self.warp(item, lambda x, y: tuple(by * shift * _bump((x - left) / (right - left), .5)
                                                              * _bump((y - top) / (bottom - top), .55) for shift in (dx, dy)))
                self.form('head_x', part, {-1: {'warp': bulge(-across, 0)}, 0: {}, 1: {'warp': bulge(across, 0)}})
                self.form('head_y', part, {-1: {'warp': bulge(0, -down)}, 0: {}, 1: {'warp': bulge(0, down)}})
                continue
            depth = self.depth(item)
            far = {}                                            # the eye on the side the face turns to is seen narrower
            if item.kind in ('eye', 'eyewhite', 'iris', 'lash', 'brow') and item.side:
                away = -1 if item.side == 'l' else 1
                far = {away: {'scale_x': .9}, -away: {'scale_x': 1.02}}
            self.form('head_x', part, {-1: {'x': -depth * across, **far.get(-1, {})}, 0: {}, 1: {'x': depth * across, **far.get(1, {})}})
            self.form('head_y', part, {-1: {'y': -depth * down}, 0: {}, 1: {'y': depth * down}})
            if item.kind == 'brow':
                self.form('brow_y', part, {-1: {'y': .03 * height}, 0: {}, 1: {'y': -.045 * height}})
        if 'spine' not in self.bones:                           # only a head: it breathes by rising a little
            self.form('breath', 'bone:head', {0: {}, 1: self.along('head', 0, -.012 * (self.box[3] - self.box[1]))}, auto=_auto('breath'))

    def depth(self, item):
        """What lies on something (an ornament, a highlight, a layer nobody knows) goes as far as that does."""
        if item.kind != 'accessory':
            return DEPTH[item.kind]
        for other in reversed(self.items[:self.items.index(item)]):
            if other.kind in ('eye', 'eyewhite', 'iris', 'lash') and (other.mask & item.mask).any():
                return DEPTH['accessory']                       # glasses
            if other.visible and other.kind in DEPTH and other.kind != 'accessory' and (
                    (other.mask & item.mask).sum() > .5 * item.mask.sum()):
                return DEPTH[other.kind] + (.6 if other.kind in ('face', 'head') else .05)
        return DEPTH['ear']                                     # beside or behind the head

    def eyes(self):
        shut = self.some('eye_shut', visible=False)
        for side in ('l', 'r', ''):
            own = [item for item in self.some('eye', 'eyewhite', 'iris', 'lash') if item.side == side]
            if not own:
                continue
            ball = [item for item in own if item.kind in ('eyewhite', 'iris')] or [item for item in own if item.kind == 'eye']
            x0, y0, x1, y1 = _union(ball or own)
            height, line = y1 - y0, y0 + .66 * (y1 - y0)        # where the lids meet
            closed = [item for item in shut if item.side in (side, '') or not side]
            auto = _auto('blink')
            for item in own:
                name, part = f'part:{item.key}', self.parts[item.key]
                part['origin'] = [round((x0 + x1) / 2, 2), round(line, 2)]
                if closed:
                    self.form('eye_open', name, {0: {'scale_y': .3, 'opacity': 0}, .3: {'scale_y': .45, 'opacity': 1}, 1: {}}, auto=auto)
                elif item.kind == 'lash' and ball:
                    # The lashes keep their thickness and come down to the line, flatter as the arch is gone.
                    part['origin'] = [round((x0 + x1) / 2, 2), round(item.middle[1], 2)]
                    self.form('eye_open', name, {0: {'y': .85 * max(0., line - item.middle[1]), 'scale_y': .62}, 1: {}}, auto=auto)
                elif any(other.kind == 'lash' for other in own):
                    self.form('eye_open', name, {0: {'scale_y': .04, 'opacity': 0}, .12: {'scale_y': .12, 'opacity': 1}, 1: {}}, auto=auto)
                else:
                    self.form('eye_open', name, {0: {'scale_y': .08}, 1: {}}, auto=auto)
                if item.kind == 'iris':
                    self.form('eye_x', name, {-1: {'x': -.1 * (x1 - x0)}, 0: {}, 1: {'x': .1 * (x1 - x0)}})
                    self.form('eye_y', name, {-1: {'y': -.09 * height}, 0: {}, 1: {'y': .09 * height}})
        if self.some('eye', 'eyewhite', 'iris', 'lash'):
            for item in shut:
                self.parts[item.key]['visible'] = True
                self.form('eye_open', f'part:{item.key}', {0: {}, .3: {'opacity': 0}, 1: {'opacity': 0}}, auto=_auto('blink'))

    def mouth(self):
        shut, opened = self.some('mouth'), self.some('mouth_open', visible=False)
        width = self.face[2] - self.face[0]
        for item in (*shut, *opened):
            self.parts[item.key]['origin'] = [round(item.middle[0], 2), round(item.box[1] + .3 * item.size[1], 2)]
            self.form('mouth_form', f'part:{item.key}', {-1: {'scale_x': .74, 'scale_y': 1.08}, 0: {}, 1: {'scale_x': 1.18, 'scale_y': .94}})
        if shut and opened:
            for item in shut:
                self.form('mouth_open', f'part:{item.key}', {0: {}, .18: {}, .3: {'opacity': 0}, 1: {'opacity': 0}})
            for item in opened:
                self.parts[item.key]['visible'] = True
                self.form('mouth_open', f'part:{item.key}', {
                    0: {'scale_y': .25, 'opacity': 0}, .12: {'scale_y': .3, 'opacity': 0}, .24: {'scale_y': .4}, 1: {}})
            return
        for item in shut or opened:
            wide, high = item.size
            if high > .42 * wide and high > .07 * width:        # drawn open: that is how it is at rest, and closing presses it flat
                self.form('mouth_open', f'part:{item.key}', {0: {'scale_y': .16}, 1: {}}, default=1)
            else:                                               # a line: it can only grow a little before it looks wrong
                tall = min(3.2, max(1.5, .09 * width / max(high, 1)))
                self.form('mouth_open', f'part:{item.key}', {0: {}, 1: {'scale_y': tall, 'scale_x': .88}})

    # ---- the body

    def body(self):
        if 'spine' not in self.bones:
            return
        head, tail = self.bones['spine']['head'], self.bones['spine']['tail']
        length = math.dist(head, tail)
        self.form('breath', 'bone:spine', {0: {}, 1: self.along('spine', 0, -.022 * length)}, auto=_auto('breath'))
        self.form('body_x', 'bone:spine', {-1: {'rotation': -4}, 0: {}, 1: {'rotation': 4}})
        if 'neck' in self.bones:
            self.form('body_x', 'bone:neck', {-1: {'rotation': 1.5}, 0: {}, 1: {'rotation': -1.5}})
        for side, way in (('l', 1), ('r', -1)):
            if f'arm_{side}' in self.bones:
                self.form('breath', f'bone:arm_{side}', {0: {}, 1: {'rotation': way * .8}}, auto=_auto('breath'))
                self.form('body_x', f'bone:arm_{side}', {-1: {'rotation': 2}, 0: {}, 1: {'rotation': -2}})

    # ---- what sways

    def sway(self, item):
        """A mesh, two fixed pins where the layer grows and up to three chains along its strands."""
        from . import rig
        preset, numbers, held, strands, nodes = SWAY[item.kind]
        part, document = self.parts[item.key], self.document
        previous = next((mesh for mesh in document['meshes'] if mesh['part'] == part['id']), None)
        if previous and (previous.get('weights') or any(pin['mesh'] == previous['id'] for pin in document['pins'])
                         or any(shape['mesh'] == previous['id'] for shape in document.get('shapes', ()))):
            return
        if item.kind == 'ear' and item.size[1] < .45 * (self.face[3] - self.face[1]):
            return                                              # a person's ear
        alpha = self.alphas[part['id']]
        simplify = round(max(1., max(alpha.shape) / 2048), 2)
        try:
            threshold = rig._threshold(alpha, simplify)
        except rig.RigError:
            return                                              # too ragged for a mesh: it only goes with its bone
        spacing = max(4., math.sqrt(2 * np.count_nonzero(alpha >= max(threshold, _SEEN)) / (math.sqrt(3) * 320)))
        x, y, width, height = part['rect']
        kx, ky = width / alpha.shape[1], height / alpha.shape[0]
        root = None
        if item.kind == 'ear':
            root = (self.face[0] + self.face[2]) / 2, self.face[3]
        elif item.kind == 'tail':
            base = self.bones.get('hip') or self.bones.get('root')
            root = base['head'] if base else None
        if root is not None:
            root = (root[0] - x) / kx, (root[1] - y) / ky
        fixed, lines = _strands(alpha, max(threshold, _SEEN), held, strands, nodes, root, 1.6 * spacing)
        if not lines:
            return
        if previous:
            mesh = previous['id']
        else:
            mesh = next(name for name in (f'm{n}' for n in range(len(document['meshes']) + 1))
                        if all(name != known['id'] for known in document['meshes']))
            document['meshes'].append({'id': mesh, 'part': part['id'], 'vertices': [], 'uvs': [], 'triangles': [], 'generator': {
                'kind': 'alpha_contour', 'threshold': threshold, 'spacing': round(spacing, 2), 'simplify': simplify}})
        numbered = [rig._number(known['id']) for section in ('pins', 'chains') for known in document[section]]
        number = max((value for value in numbered if value is not None), default=-1) + 1

        def spot(at):
            return [round(x + at[0] * kx, 3), round(y + at[1] * ky, 3)]
        for line in lines:
            nodes = [f'c{number}_{k}' for k in range(len(line))]
            document['pins'] += [{'id': node, 'mesh': mesh, 'position': spot(at), 'kind': 'position'} for node, at in zip(nodes, line)]
            document['chains'].append({'id': f'c{number}', 'name': item.name, 'kind': 'pins', 'nodes': nodes, 'preset': preset,
                                       'params': copy.deepcopy(numbers), 'seed': number})
            number += 1
        for at in fixed:
            document['pins'].append({'id': f'q{number}', 'mesh': mesh, 'position': spot(at), 'kind': 'fixed', 'name': item.name})
            number += 1


# id: (name, group, least, most, at rest)
_PARAMETERS = {
    'head_x': ('转头', '头', -1, 1, 0), 'head_y': ('点头', '头', -1, 1, 0), 'head_tilt': ('歪头', '头', -1, 1, 0),
    'eye_open': ('睁眼', '眼睛', 0, 1, 1), 'eye_x': ('眼珠左右', '眼睛', -1, 1, 0), 'eye_y': ('眼珠上下', '眼睛', -1, 1, 0),
    'brow_y': ('眉毛', '眼睛', -1, 1, 0), 'mouth_open': ('张嘴', '嘴', 0, 1, 0), 'mouth_form': ('嘴形', '嘴', -1, 1, 0),
    'body_x': ('身体左右', '身体', -1, 1, 0), 'breath': ('呼吸', '身体', 0, 1, 0)}
_EXPRESSIONS = (
    ('happy', '开心', {'eye_open': .55, 'brow_y': .4, 'mouth_form': .8, 'mouth_open': .5}),
    ('surprised', '惊讶', {'eye_open': 1, 'brow_y': 1, 'mouth_form': -1, 'mouth_open': .8}),
    ('sad', '难过', {'eye_open': .7, 'eye_y': .6, 'brow_y': -.7, 'head_y': .5, 'mouth_open': 0}),
    ('sleepy', '犯困', {'eye_open': .25, 'brow_y': -.3, 'head_tilt': .4, 'head_y': .4}))


def _expressions(parameters) -> list[dict]:
    """The ready-made faces, with what this character can do of them; none for one without a face."""
    if not {'eye_open', 'mouth_open', 'brow_y'} & parameters.keys():
        return []
    return [{'id': name, 'name': tr(title), 'params': {key: value for key, value in values.items() if key in parameters}}
            for name, title, values in _EXPRESSIONS]


def _auto(kind, amount=1.) -> dict:
    return {'kind': kind, 'period_s': {'breath': 3.8, 'blink': 4., 'sway': 7.}[kind], 'amount': amount, 'seed': 1}


def _ease(share) -> float:
    """0 below 0, 1 above 1, smooth between."""
    share = min(1., max(0., share))
    return share * share * (3 - 2 * share)


def _bump(share, top) -> float:
    """1 at ``top``, 0 at 0 and 1 and outside, smooth."""
    if not 0 < share < 1:
        return 0.
    return _ease(share / top if share < top else (1 - share) / (1 - top))


# ---------------------------------------------------------------- lines along a shape

def _distances(mask, seeds) -> np.ndarray:
    """How many steps within the mask each cell is from the seeds, -1 where none leads. Sideways and up and down, and
    every other step across corners too: nearly round.

    Cell by cell in Python on purpose: growing a mask takes an array call per ring, each of which lets go of the
    interpreter and has to wait for it again while the window is busy."""
    height, width = mask.shape
    high, wide = height + 2, width + 2                          # a border nothing leads over
    out = np.full((high, wide), -2, np.int32)
    out[1:-1, 1:-1] = np.where(mask, np.where(seeds, 0, -1), -2)
    cells = out.ravel().tolist()
    sides, corners = (-wide, -1, 1, wide), (-wide - 1, -wide + 1, wide - 1, wide + 1)
    new, waiting, steps = [cell for cell, found in enumerate(cells) if found == 0], [], 0
    while new or waiting:
        steps += 1
        ways = [(new, sides)] if steps % 2 else [(new, sides + corners), (waiting, corners)]
        waiting, new = new if steps % 2 else [], []             # their corners are due in the next step
        for found, around in ways:
            for cell in found:
                for step in around:
                    if cells[cell + step] == -1:
                        cells[cell + step] = steps
                        new.append(cell + step)
    out = np.array(cells, np.int32).reshape(high, wide)[1:-1, 1:-1]
    return np.where(out < 0, -1, out)


def _traced(distances, tip) -> list[tuple[int, int]]:
    """The way from a cell (x, y) back to the seeds, the seeds' end first."""
    x, y = tip
    out = [(x, y)]
    while distances[y, x] > 0:
        y0, x0 = max(0, y - 1), max(0, x - 1)
        around = distances[y0:y + 2, x0:x + 2]
        around = np.where(around < 0, 1 << 30, around)
        row, column = np.unravel_index(int(np.argmin(around)), around.shape)
        if around[row, column] >= distances[y, x]:
            break
        x, y = x0 + int(column), y0 + int(row)
        out.append((x, y))
    return out[::-1]


def _centred(distances, path, radius) -> list[tuple[float, float]]:
    """The path moved to the middle of the shape: each point to the mean of the cells as far along around it."""
    out = []
    for x, y in path:
        x0, y0 = max(0, x - radius), max(0, y - radius)
        around = distances[y0:y + radius + 1, x0:x + radius + 1]
        rows, columns = np.nonzero(abs(around - distances[y, x]) <= 1)
        out.append((x0 + float(columns.mean()), y0 + float(rows.mean())))
    return out


def _centreline(mask, start) -> list[tuple[float, float]]:
    """The line through the middle of a limb, cells (x, y), from the joint at its end near ``start`` to the far end."""
    import cv2
    rows, columns = np.nonzero(mask)
    if not len(rows):
        return [tuple(start), tuple(start)]

    def far(x, y):
        seeds = np.zeros_like(mask)
        seeds[y, x] = True
        distances = _distances(mask, seeds)
        row, column = np.unravel_index(int(np.argmax(distances)), distances.shape)
        return distances, (int(column), int(row))
    near = int(np.argmin(np.hypot(columns - start[0], rows - start[1])))
    _all, one = far(int(columns[near]), int(rows[near]))
    _all, other = far(*one)
    begin = min(one, other, key=lambda end: math.dist(end, start))
    distances, tip = far(*begin)
    path = _traced(distances, tip)
    if len(path) < 4:
        return [path[0], path[-1]]
    line = _centred(distances, path, max(2, len(path) // 5))
    half = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3).max()       # of the limb's width: the joint's place
    return line[min(round(half), len(line) // 6):]


def _strands(alpha, threshold, held, many, most, root, apart):
    """(two places to hold the layer at, up to ``many`` lines of 3 to ``most`` nodes from there to the tips), in pixels of
    ``alpha``. ``held``: the share of the layer that is held, from the top, or from what is nearest to ``root``.
    ``apart``: the least distance between any two of them. No lines when the layer is too small or too short."""
    import cv2
    share = min(1., 160 / max(alpha.shape))
    small = cv2.resize(alpha, None, fx=share, fy=share, interpolation=cv2.INTER_AREA) if share < 1 else alpha
    mask = small >= max(threshold, 96)
    count, labels, stats, _middles = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if count < 2:
        return [], []
    mask = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))        # the largest piece; loose ones go along
    kx, ky = alpha.shape[1] / small.shape[1], alpha.shape[0] / small.shape[0]
    rows, columns = np.nonzero(mask)
    if root is None:
        along = rows.astype(float)
    else:
        along = np.hypot(columns - root[0] / kx, rows - root[1] / ky)
    low, high = along.min(), along.max()
    if (high - low) * min(kx, ky) < 3 * apart:
        return [], []
    seeds = np.zeros_like(mask)
    kept = along <= low + held * (high - low)
    seeds[rows[kept], columns[kept]] = True
    distances = _distances(mask, seeds)
    longest, width = int(distances.max()), int(np.ptp(columns)) + 1
    lines, free = [], distances.copy()
    while len(lines) < many:
        tip = np.unravel_index(int(np.argmax(free)), free.shape)
        length = int(free[tip])
        if length < max(.5 * longest, 2 * apart / min(kx, ky)):
            break
        path = _traced(distances, (int(tip[1]), int(tip[0])))
        nodes = min(most, max(3, 1 + round(length * min(kx, ky) / (3 * apart))))
        line = [path[round(k * (len(path) - 1) / (nodes - 1))] for k in range(nodes)]
        line = _centred(distances, line, max(2, round(.3 * length)))
        line = [_nearest(alpha, threshold, (x + .5) * kx, (y + .5) * ky) for x, y in line]
        if _clear(line, [at for other in lines for at in other], apart):
            lines.append(line)
        around = max(.22 * width, 1.2 * apart / kx)             # the next one hangs beside it
        free[:, max(0, int(tip[1] - around)):int(tip[1] + around) + 1] = -1
    if not lines:
        return [], []
    used = [at for line in lines for at in line]
    inner = cv2.erode(seeds.astype(np.uint8), np.ones((3, 3), np.uint8), borderValue=0).astype(bool)
    rows, columns = np.nonzero(inner if inner.any() else seeds)
    spread = np.stack([columns, rows], 1).astype(float)
    middle = spread.mean(axis=0)
    _values, axes = np.linalg.eigh(np.cov((spread - middle).T) + np.eye(2) * 1e-6)
    place = (spread - middle) @ axes[:, 1]
    fixed = []
    for end in (.1, .9):
        near = spread[abs(place - np.quantile(place, end)) <= 1.5]
        at = _nearest(alpha, threshold, (near[:, 0].mean() + .5) * kx, (near[:, 1].mean() + .5) * ky)
        if _clear([at], used + fixed, apart):
            fixed.append(at)
    return fixed, lines


def _clear(spots, others, apart) -> bool:
    return all(math.dist(a, b) >= apart for k, a in enumerate(spots) for b in (*spots[:k], *others))


def _nearest(alpha, threshold, x, y) -> tuple[float, float]:
    """The place itself when the layer is visible there and around it, else the nearest pixel where it is."""
    from cv2 import erode
    for reach in (8, 32, 128, max(alpha.shape)):
        left, top = max(0, int(x) - reach), max(0, int(y) - reach)
        window = (alpha[top:int(y) + reach + 1, left:int(x) + reach + 1] >= threshold).astype(np.uint8)
        if not window.size:
            continue
        inner = erode(window, np.ones((3, 3), np.uint8), borderValue=0)
        rows, columns = np.nonzero(inner if inner.any() else window)
        if len(rows):
            away = np.hypot(columns + left + .5 - x, rows + top + .5 - y)
            best = int(np.argmin(away))
            return (float(x), float(y)) if away[best] < .75 else (float(columns[best] + left + .5), float(rows[best] + top + .5))
    return float(x), float(y)


def with_sway(document, alphas):
    """Add sway on eligible textures without rebuilding any existing bones, meshes or animation."""
    out = dict(document, meshes=list(document['meshes']), pins=list(document['pins']), chains=list(document['chains']))
    items = _parts_for_rig(out, alphas)
    if not items:
        return document
    solver = _Rig(out, items, {part['id']: part for part in out['parts']}, alphas)
    solver.bones = {bone['id']: bone for bone in out.get('bones', ())}
    faces = solver.some('face', 'head')
    if faces:
        solver.face = _union(faces)
    else:
        x, y, right, bottom = solver.box
        solver.face = x, y, right, y + .35 * (bottom - y)
    for item in items:
        if item.visible and item.kind in SWAY:
            solver.sway(item)
    return documents.validate(out)
