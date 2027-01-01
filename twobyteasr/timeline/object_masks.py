"""Clip-local masks. Coordinates are normalized pixel edges; keys are source PTS in ms.

Bitmaps store a lossless cropped alpha plane, not an image of the source. Like pen
handles, the crop travels with the object when interpolating between two keys.
"""

from __future__ import annotations

import base64
import math
import uuid
import zlib
from bisect import bisect_left
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .easing import progress as _progress

EFFECT_KEY = 'object_masks'
# 'none' (2026-12-04): a selection that has not been given a use yet. It changes no pixel in the
# preview or the export; the user picks a use after checking the selection and its tracking.
USES = ('none', 'mosaic', 'blur', 'adjust', 'grade', 'cover', 'replace', 'foreground', 'cutout')
EASINGS = ('linear', 'ease-in', 'ease-out', 'ease-in-out')
LEGACY_END = 2**31-1
MAX_PIXELS = 36_000_000


def eased(fraction, curve):
    """Segment progress; the legacy four keep their maths, plus ``hold`` and ``bezier:`` (see easing)."""
    return _progress(fraction, curve)


def _size(size):
    width, height = map(int, size)
    if min(width, height) < 1 or width * height > MAX_PIXELS:
        raise ValueError('invalid mask dimensions')
    return width, height


def _points(values, count):
    values = tuple(map(float, values))
    if len(values) != count or any(not math.isfinite(value) or abs(value) > 8 for value in values):
        raise ValueError('invalid mask coordinates')
    return values


@dataclass(frozen=True)
class Shape:
    kind: str
    coords: tuple = ()
    size: tuple = ()
    crop: tuple = ()
    data: str = ''

    @classmethod
    def box(cls, kind, xyxy):
        if kind not in ('rect', 'ellipse'):
            raise ValueError('expected rectangle or ellipse')
        left, top, right, bottom = _points(xyxy, 4)
        return cls(kind, (min(left, right), min(top, bottom), max(left, right), max(top, bottom)))

    @classmethod
    def pen(cls, knots):
        """Closed cubic contour. Each knot is (x,y, incoming x,y, outgoing x,y)."""
        knots = tuple(_points(knot, 6) for knot in knots)
        if not 3 <= len(knots) <= 4096:
            raise ValueError('a closed pen contour needs 3..4096 knots')
        return cls('pen', knots)

    @classmethod
    def bitmap(cls, alpha):
        plane = Image.fromarray(np.asarray(alpha, dtype=np.uint8))
        if plane.mode != 'L':
            raise ValueError('expected one alpha channel')
        size = _size(plane.size)
        crop = plane.getbbox()
        if not crop:
            return cls('bitmap', size=size, crop=(0, 0, 0, 0))
        packed = zlib.compress(plane.crop(crop).tobytes(), 3)
        return cls('bitmap', size=size, crop=crop, data=base64.b64encode(packed).decode('ascii'))

    def to_dict(self):
        if self.kind == 'bitmap':
            return dict(kind=self.kind, size=list(self.size), crop=list(self.crop), alpha=self.data)
        return dict(kind=self.kind, coords=list(self.coords))

    @classmethod
    def from_dict(cls, record):
        kind = record['kind']
        if kind == 'pen':
            return cls.pen(record['coords'])
        if kind != 'bitmap':
            return cls.box(kind, record['coords'])
        width, height = _size(record['size'])
        left, top, right, bottom = map(int, record['crop'])
        if not (0 <= left <= right <= width and 0 <= top <= bottom <= height):
            raise ValueError('invalid alpha crop')
        data = record['alpha']
        if not isinstance(data, str) or len(data) > 2 * (right-left) * (bottom-top) + 128:
            raise ValueError('invalid packed alpha')
        return cls(kind, size=(width, height), crop=(left, top, right, bottom), data=data)


@lru_cache(maxsize=48)
def _alpha_crop(shape):
    left, top, right, bottom = shape.crop
    expected = (right-left) * (bottom-top)
    if not expected and not shape.data:
        return None
    reader = zlib.decompressobj()
    raw = reader.decompress(base64.b64decode(shape.data, validate=True), expected+1)
    if len(raw) != expected or not reader.eof or reader.unused_data:
        raise ValueError('invalid alpha payload')
    return Image.frombytes('L', (right-left, bottom-top), raw)


def _paste_crop(plane, crop, bounds):
    left, top, right, bottom = bounds
    if crop is not None and right > left and bottom > top:
        plane.paste(crop.resize((right-left, bottom-top), Image.Resampling.BILINEAR), (left, top))


def _flatten(knots, size):
    points = []
    scale = np.asarray(size)
    for start, end in zip(knots, (*knots[1:], knots[0])):
        controls = np.asarray((start[:2], start[4:], end[2:4], end[:2])) * scale
        segments = min(512, max(2, math.ceil(np.linalg.norm(np.diff(controls, axis=0), axis=1).sum()/3)))
        times = np.arange(segments)[:, None] / segments
        curve = ((1-times)**3 * controls[0] + 3*(1-times)**2*times * controls[1]
                 + 3*(1-times)*times**2 * controls[2] + times**3 * controls[3])
        points.extend(map(tuple, curve))
    return points


def raster(shape, size, *, region=None):
    """Rasterize without styling. Rectangles use half-open edges; ellipses use pixel centres."""
    width, height = _size(size)
    x, y, right, bottom = region or (0, 0, width, height)
    extent = right-x, bottom-y
    plane = Image.new('L', extent)
    if shape.kind == 'bitmap':
        bounds = tuple(round(value * target/original) for value, target, original in
                       zip(shape.crop, (width, height)*2, shape.size*2))
        _paste_crop(plane, _alpha_crop(shape), tuple(v-offset for v,offset in zip(bounds,(x,y,x,y))))
    elif shape.kind == 'pen':
        density = 3 if width*height <= 4_000_000 else 1
        working = Image.new('L', (extent[0]*density, extent[1]*density))
        points = _flatten(shape.coords,(width*density,height*density))
        ImageDraw.Draw(working).polygon([(px-x*density,py-y*density) for px,py in points], fill=255)
        plane = working.resize(plane.size, Image.Resampling.BOX)
    else:
        left, top, right, bottom = np.asarray(shape.coords) * (width, height, width, height) - (x,y,x,y)
        if right > left and bottom > top:
            if shape.kind == 'rect':
                bounds = tuple(math.ceil(value-.5) for value in (left, top, right, bottom))
                plane.paste(255, bounds)
            else:
                rows, cols = np.ogrid[:extent[1], :extent[0]]
                radius = ((2*cols+1-left-right)/(right-left))**2 + ((2*rows+1-top-bottom)/(bottom-top))**2
                return (radius <= 1).astype(np.uint8)*255
    return np.asarray(plane)


def load_tools():
    """OpenCV's first import, on a thread that nobody watches. The edge of every cut-out needs it, and the
    window's thread would otherwise pay for it while the cut-out is laid down (2026-12-23)."""
    try:
        import cv2  # noqa: F401
    except ImportError:
        pass


def _edge_distance(solid):
    """How far each set pixel is from the nearest clear one: the numbers of scipy's exact transform.

    scipy took 60 ms for the two of one 1080p key and more than half a second to be loaded the first time,
    on the thread that asked (applying a tracked mask stopped the window for 0.8 s, 2026-12-23).
    """
    if not solid.all():
        try:
            import cv2
        except ImportError:
            pass
        else:
            found = cv2.distanceTransform(solid.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE).astype(np.float64)
            # OpenCV answers in single precision; the squared distance between two pixels is a whole number.
            return np.sqrt(np.rint(found*found))
    from scipy.ndimage import distance_transform_edt
    return distance_transform_edt(solid)


@lru_cache(maxsize=12)
def _distance_crop(shape):
    """Signed contour distances in native crop pixels, including subpixel coverage."""
    image = _alpha_crop(shape)
    if max(image.size)>1536:
        image = image.copy()            # the cached crop is everybody's: it became small for good
        image.thumbnail((1536,1536),Image.Resampling.BOX)
    alpha = np.asarray(image, dtype=np.float32)/255
    solid = np.pad(alpha >= .5, 1)
    inner = _edge_distance(solid)[1:-1,1:-1]
    outer = _edge_distance(~solid)[1:-1,1:-1]
    d = np.where(solid[1:-1,1:-1], inner-1+alpha-.5, 1-outer+alpha-.5)
    return Image.fromarray(d.astype(np.float32))


def interpolate(first, second, fraction, size, *, region=None):
    if first.kind == second.kind and first.kind in ('rect', 'ellipse', 'pen') and len(first.coords) == len(second.coords):
        coords = np.asarray(first.coords)*(1-fraction) + np.asarray(second.coords)*fraction
        return raster(Shape.pen(coords) if first.kind == 'pen' else Shape.box(first.kind, coords), size, region=region)
    if first.kind == second.kind == 'bitmap' and first.data and second.data:
        target = np.asarray(tuple(size)*2)
        start = np.asarray(first.crop) / (first.size*2)
        end = np.asarray(second.crop) / (second.size*2)
        bounds = np.rint((start*(1-fraction) + end*fraction)*target).astype(int)
        extent = (max(1, bounds[2]-bounds[0]), max(1, bounds[3]-bounds[1]))
        if first.data == second.data and _alpha_crop(first).size == _alpha_crop(second).size:
            x,y,r,b = region or (0,0,*size)
            plane = Image.new('L',(r-x,b-y))
            plane.paste(_alpha_crop(first).resize(extent,Image.Resampling.BILINEAR),(bounds[0]-x,bounds[1]-y))
            return np.asarray(plane)
        try:
            fields = []
            for shape in (first, second):
                field = _distance_crop(shape)
                scale = math.sqrt(extent[0]*extent[1]/(field.width*field.height))
                fields.append(np.asarray(field.resize(extent, Image.Resampling.BILINEAR))*scale)
            distance = fields[0]*(1-fraction) + fields[1]*fraction
            crop = Image.fromarray(np.rint(255*np.clip(distance+.5, 0, 1)).astype(np.uint8))
        except ImportError:
            # Minimal runtimes can still move the nearest silhouette as one object.
            crop = _alpha_crop(first if fraction < .5 else second).resize(extent, Image.Resampling.BILINEAR)
        x,y,r,b = region or (0,0,*size)
        plane = Image.new('L', (r-x,b-y))
        plane.paste(crop, (bounds[0]-x,bounds[1]-y))
        return np.asarray(plane)
    if 'bitmap' in (first.kind, second.kind):
        return raster(first if fraction < .5 else second, size, region=region)
    return np.rint(raster(first, size, region=region)*(1-fraction) + raster(second, size, region=region)*fraction).astype(np.uint8)


def style_alpha(alpha, feather=0., expand=0, invert=False, edge=0):
    plane = Image.fromarray(alpha)
    radius = min(64, abs(round(expand)))
    kernel = ImageFilter.MaxFilter if expand > 0 else ImageFilter.MinFilter
    if radius:
        try:
            import cv2
        except ImportError:
            pass
        else:
            operation = cv2.dilate if expand > 0 else cv2.erode
            kernel_size = 2*radius+1
            pixels = operation(alpha,np.ones((kernel_size,kernel_size),np.uint8),
                               borderType=cv2.BORDER_REPLICATE)
            plane = Image.fromarray(pixels)
            radius = 0
    while radius:
        step = min(2, radius)
        plane = plane.filter(kernel(2*step+1))
        radius -= step
    if edge < 0:
        plane = plane.filter(ImageFilter.GaussianBlur(-edge / 32))
    elif edge > 0:
        plane = plane.point(lambda x: round((x - 127.5) * (1 + edge / 32) + 127.5))
    if feather > 0:
        plane = plane.filter(ImageFilter.GaussianBlur(min(64., feather)))
    return np.asarray(ImageOps.invert(plane) if invert else plane)


def _shape_bounds(shape):
    if shape.kind == 'bitmap':
        return tuple(v/s for v,s in zip(shape.crop,shape.size*2))
    if shape.kind == 'pen':
        points = np.asarray(shape.coords).reshape(-1,2)
        return (*points.min(axis=0),*points.max(axis=0))
    return shape.coords


def _region(first, second, fraction, size, feather, expand, invert, edge=0):
    width,height = _size(size)
    a,b = _shape_bounds(first),_shape_bounds(second)
    margin = 2 + min(64,abs(round(expand))) + math.ceil(3*(min(64,max(0,feather)) + max(0,-edge/32)))
    x = min(width,max(0,math.floor(min(a[0],b[0])*width)-margin))
    y = min(height,max(0,math.floor(min(a[1],b[1])*height)-margin))
    right = min(width,max(x,math.ceil(max(a[2],b[2])*width)+margin))
    bottom = min(height,max(y,math.ceil(max(a[3],b[3])*height)+margin))
    bounds = x,y,right,bottom
    if right==x or bottom==y:
        return bounds,np.empty((bottom-y,right-x),np.uint8),255 if invert else 0
    alpha = (raster(first,size,region=bounds) if first==second
             else interpolate(first,second,fraction,size,region=bounds))
    return bounds,style_alpha(alpha,feather,expand,invert,edge),255 if invert else 0


@lru_cache(maxsize=24)
def _static_region(shape,size,feather,expand,invert,edge=0):
    return _region(shape,shape,0,size,feather,expand,invert,edge)


@dataclass(frozen=True)
class Key:
    ms: int
    shape: Shape
    manual: bool = True
    ease: str = 'linear'
    prompts: tuple | None = None  # normalized box (or None), ordered signed clicks

    def record(self):
        item = dict(ms=self.ms, manual=self.manual, ease=self.ease, shape=self.shape.to_dict())
        if self.prompts is not None:
            box, points = self.prompts
            item['prompts'] = dict(box=box, points=points)
        return item

    @classmethod
    def from_record(cls, item):
        prompts = None
        if (raw := item.get('prompts')) is not None:
            box = raw.get('box')
            points = tuple((*_points((x, y), 2), int(bool(sign))) for x, y, sign in raw['points'])
            prompts = (_points(box, 4) if box is not None else None, points)
        return cls(int(item['ms']), Shape.from_dict(item['shape']), bool(item['manual']),
                   item.get('ease', 'linear'), prompts)


@dataclass(frozen=True)
class ObjectMask:
    id: str
    keys: tuple[Key, ...]
    use: str = 'none'
    feather: float = 0.
    expand: int = 0
    invert: bool = False
    start_ms: int = 0
    end_ms: int = LEGACY_END
    range_locked: bool = False
    replacement_color: str = '#f06597'
    above_text: bool = False
    strength: int = 32
    edge: int = 0

    @property
    def shields_text(self):
        return self.use == 'foreground' or self.use == 'cutout' and self.above_text

    @property
    def edits_picture(self):
        """The clip's own pixels change (a 'none' selection and a text shield leave them alone)."""
        return self.use not in ('none', 'foreground', 'adjust')

    @classmethod
    def new(cls, ms, shape, end_ms=None):
        stamp = max(0, int(ms))
        return cls(uuid.uuid4().hex, (Key(stamp, shape),), start_ms=stamp,
                   end_ms=max(stamp+1, int(end_ms) if end_ms is not None else stamp+1))

    def active_at(self, ms):
        return self.start_ms <= ms < self.end_ms

    def with_keys(self, additions, *, frame_duration=1):
        by_stamp = {key.ms: key for key in self.keys}
        start, end = self.start_ms, self.end_ms
        for key in additions:
            existing = by_stamp.get(key.ms)
            if key.manual or not existing or not existing.manual:
                by_stamp[key.ms] = key
                if not self.range_locked:
                    start, end = min(start, key.ms), max(end, key.ms+max(1, frame_duration))
        return replace(self, keys=tuple(by_stamp[stamp] for stamp in sorted(by_stamp)), start_ms=start, end_ms=end)

    def with_tracked(self, additions, anchor_ms, *, frame_duration=1):
        """Take one tracking run's keys. Older automatic keys inside the stretch it covered go:
        a run that samples every few frames must not leave the previous run's frames in between."""
        stamps = {key.ms for key in additions}
        if not stamps:
            return self
        low, high = min(anchor_ms, *stamps), max(anchor_ms, *stamps)
        kept = tuple(key for key in self.keys if key.manual or key.ms in stamps or key.ms == anchor_ms
                     or not low <= key.ms <= high)
        return replace(self, keys=kept).with_keys(additions, frame_duration=frame_duration)

    def region_alpha(self, ms, size, *, styled=True, ignore_range=False):
        """Return (xyxy, alpha, outside value); only the affected pixels are filtered."""
        if not ignore_range and not self.active_at(ms):
            return (0,0,0,0), np.empty((0,0),np.uint8), 0
        index = bisect_left(self.keys, ms, key=lambda key: key.ms)
        right = self.keys[min(index,len(self.keys)-1)]
        feather, expand, invert = (self.feather,self.expand,self.invert) if styled else (0,0,False)
        if not 0 < index < len(self.keys) or right.ms == ms or self.keys[index-1].shape == right.shape:
            return _static_region(right.shape, tuple(size), feather, expand, invert, self.edge if styled else 0)
        left = self.keys[index-1]
        fraction = eased((ms-left.ms)/(right.ms-left.ms),left.ease)
        return _region(left.shape,right.shape,fraction,tuple(size),feather,expand,invert,self.edge if styled else 0)

    def moment(self, ms):
        """What of ``ms`` the mask's area depends on: None out of its range, the number of a key while it rests
        there, ``ms`` itself on the way between two."""
        if not self.active_at(ms):
            return None
        index = bisect_left(self.keys, ms, key=lambda key: key.ms)
        if not 0 < index < len(self.keys) or self.keys[index].ms == ms or self.keys[index-1].shape == self.keys[index].shape:
            return 'key', min(index, len(self.keys)-1)
        return ms

    def alpha(self, ms, size, *, styled=True, ignore_range=False):
        bounds, alpha, outside = self.region_alpha(ms,size,styled=styled,ignore_range=ignore_range)
        x,y,r,b = bounds
        full = np.full(_size(size)[::-1],outside,np.uint8)
        full[y:b,x:r] = alpha
        return full

    def to_dict(self):
        return dict(id=self.id, use=self.use, feather=self.feather, expand=self.expand, invert=self.invert,
                    start_ms=self.start_ms, end_ms=self.end_ms, range_locked=self.range_locked,
                    replacement_color=self.replacement_color, above_text=self.above_text,
                    **({'edge': self.edge} if self.edge else {}),
                    **({'strength': self.strength} if self.strength != 32 else {}),
                    keys=[key.record() for key in self.keys])

    @classmethod
    def from_dict(cls, record):
        keys = tuple(Key.from_record(key) for key in record['keys'])
        if not keys or keys[0].ms < 0 or any(prev.ms >= curr.ms for prev, curr in zip(keys, keys[1:])):
            raise ValueError('expected ordered source times')
        if not record['id'] or record['use'] not in USES:
            raise ValueError('unknown mask or use')
        start, end = int(record.get('start_ms', 0)), int(record.get('end_ms', LEGACY_END))
        if not 0 <= start < end or any(key.ease not in EASINGS for key in keys):
            raise ValueError('invalid mask range or easing')
        color = str(record.get('replacement_color', '#20242a'))
        if len(color) != 7 or color[0] != '#' or any(char not in '0123456789abcdefABCDEF' for char in color[1:]):
            raise ValueError('invalid replacement color')
        strength = int(record.get('strength', 32))
        if not 1 <= strength <= 64:
            raise ValueError('invalid mask strength')
        return cls(record['id'], keys, record['use'], float(record['feather']), int(record['expand']),
                   bool(record['invert']), start, end, bool(record.get('range_locked', False)),
                   color, bool(record.get('above_text', False)), strength, max(-64, min(64, int(record.get('edge', 0)))))


def union_region(regions, *, scratch=None):
    """Combine region_alpha results using the same pixelwise maximum as full-size mattes.

    Any inverted mask covers everything outside its box. Only the intersection of
    those boxes can still contain partially or completely uncovered pixels.
    """
    if len(regions) == 1:
        return regions[0]
    inverted = [box for box, _, outside in regions if outside]
    if inverted:
        left, top, right, bottom = zip(*inverted)
        x, y, r, b = max(left), max(top), min(right), min(bottom)
    else:
        boxes = [box for box, alpha, _ in regions if alpha.size]
        if not boxes:
            return (0, 0, 0, 0), None, 0
        left, top, right, bottom = zip(*boxes)
        x, y, r, b = min(left), min(top), max(right), max(bottom)
    if r <= x or b <= y:
        return (0, 0, 0, 0), None, 255
    count = (b-y)*(r-x)
    if scratch is None or scratch.size < count:
        scratch = np.empty(count, np.uint8)
    union = scratch[:count].reshape(b-y, r-x)
    union.fill(0)
    for (mx, my, mr, mb), alpha, _ in regions:
        x0, y0, x1, y1 = max(x, mx), max(y, my), min(r, mr), min(b, mb)
        if x1 <= x0 or y1 <= y0:
            continue
        patch = union[y0-y:y1-y, x0-x:x1-x]
        np.maximum(patch, alpha[y0-my:y1-my, x0-mx:x1-mx], out=patch)
    return (x, y, r, b), union, 255 if inverted else 0


def effect_size(size, strength, use):
    """Scale radius and block size with the picture. Strength 32 is the original mosaic."""
    shortest = min(size)
    if use == 'blur':
        return max(1, min(128, shortest // 2, round(shortest * strength / 2160)))
    return max(2, round(max(8, round(shortest / 35)) * strength / 32))


def box_blur(pixels, radius):
    """Pillow's ``BoxBlur`` with a whole radius, to the bit, several times faster where OpenCV is there.

    Both take the mean of a row, round, then the mean of a column. An odd number of values never has a mean
    of exactly one half, so the two round alike; Pillow's 24-bit weights leave that rule for very wide boxes.
    """
    if 1 <= radius <= 80:
        try:
            import cv2
        except ImportError:
            pass
        else:
            pixels, width = np.ascontiguousarray(pixels), 2*radius+1
            along = cv2.blur(pixels, (width, 1), borderType=cv2.BORDER_REPLICATE)
            return cv2.blur(along, (1, width), borderType=cv2.BORDER_REPLICATE)
    return np.asarray(Image.fromarray(pixels).filter(ImageFilter.BoxBlur(radius)))


def spatial_patch(crop, size, bounds, use, strength, source_size=None):
    x, y, r, b = bounds
    w, h = size
    source_w, source_h = source_size or size
    amount = effect_size((source_w,source_h), strength, use)
    if use == 'blur':
        amount = max(1, round(amount*min(w/source_w,h/source_h)))
        left, top = max(0, x-amount), max(0, y-amount)
        padded = crop((left, top, min(w, r+amount), min(h, b+amount)))
        return Image.fromarray(box_blur(np.asarray(padded), amount)[y-top:b-top, x-left:r-left])

    sw, sh = min(w,math.ceil(source_w/amount)), min(h,math.ceil(source_h/amount))
    col, row = int((x+.5)*sw/w), int((y+.5)*sh/h)
    end_col, end_row = int((r-.5)*sw/w)+1, int((b-.5)*sh/h)+1
    left, top = col*w/sw, row*h/sh
    right, bottom = end_col*w/sw, end_row*h/sh
    x0, y0 = math.floor(left), math.floor(top)
    tile = crop((x0, y0, math.ceil(right), math.ceil(bottom)))
    small = tile.resize((end_col-col, end_row-row), Image.Resampling.BOX,
                        (left-x0, top-y0, right-x0, bottom-y0))
    return small.transform((r-x, b-y), Image.Transform.AFFINE,
                           (sw/w, 0, x*sw/w-col, 0, sh/h, y*sh/h-row), Image.Resampling.NEAREST)


def decontaminate_edge(rgb, alpha):
    """Borrow colour from nearby opaque pixels, only on a translucent boundary."""
    found = _clean_edge(rgb, alpha)
    if found is None:
        return rgb
    output = rgb.copy()
    output[found[0]] = found[1]
    return output


def _clean_edge(rgb, alpha):
    """((rows, columns) of the translucent pixels, their three colours without the background), or None."""
    soft = np.nonzero((alpha > 0) & (alpha < 255))
    if not len(soft[0]):
        return None
    core = (alpha >= 240).astype(np.uint8) * 255
    weight = box_blur(core, 2)[soft].astype(np.float32)
    mix = (1 - alpha[soft].astype(np.float32)/255) * np.minimum(1, weight/48)
    near = box_blur(np.where(core[:, :, None], rgb, 0).astype(np.uint8), 2)[soft] * (255 / np.maximum(1, weight))[:, None]
    own = rgb[soft]*(1-mix)[:, None]
    return soft, np.clip(np.rint(own + near*mix[:, None]), 0, 255)


def region_patch(image, mask, ms):
    """Build the coloured patch on its ROI, preserving the full-image mosaic grid."""
    size = image.size if isinstance(image,Image.Image) else image.shape[1::-1]
    def crop(box):
        if isinstance(image,Image.Image):
            return image.crop(box)
        x,y,r,b = box
        return Image.fromarray(image[y:b,x:r])

    bounds,alpha,outside = mask.region_alpha(ms,size)
    if outside:
        x, y, r, b = bounds
        full = np.full(size[::-1], outside, np.uint8)
        full[y:b, x:r] = alpha
        bounds, alpha = (0, 0, *size), full
    x,y,r,b = bounds
    extent = r-x,b-y
    if not all(extent):
        return bounds,None
    if mask.use in ('blur', 'mosaic'):
        patch = spatial_patch(crop, size, bounds, mask.use, mask.strength)
    elif mask.use in ('cover','replace'):
        patch = Image.new('RGB',extent,mask.replacement_color if mask.use=='replace' else 'black')
    else:
        patch = crop(bounds)
        if mask.use == 'cutout':
            patch = Image.fromarray(decontaminate_edge(np.asarray(patch.convert('RGB')), alpha))
        if mask.use == 'grade':
            patch = ImageOps.grayscale(patch).convert('RGB')
    patch.putalpha(Image.fromarray(alpha))
    return bounds,patch


def effect_patch(rgb, mask, ms):
    image = Image.fromarray(rgb)
    bounds,patch = region_patch(image,mask,ms)
    result = image.convert('RGBA')
    result.putalpha(0)
    if patch is not None:
        result.paste(patch,bounds[:2])
    return np.asarray(result)


def is_adjustment(clip, asset):
    effects = clip.effects or {}
    generator = ((asset.video_metadata or {}).get('generator') or {}) if asset else {}
    return bool(effects.get('colorAdjustmentV1') or effects.get('fxLayer') == 'adjustment'
                or generator.get('kind') == 'adjustment')


def mask_command(project, track_id, clip_id, mask_id, after, label):
    """One history entry for an add, edit, delete or an entire propagation job."""
    from PySide6.QtGui import QUndoCommand
    from ..projects.studio_runtime_state import DirtyDomain

    def resolve():
        return next((clip for track in project.video_tracks if track.id == track_id
                     for clip in track.clips if clip.id == clip_id), None)

    clip = resolve()
    if clip is None or (after is not None and after.id != mask_id):
        raise ValueError('invalid mask target')
    asset = next((a for a in project.media_pool if a.asset_id == clip.asset_id), None)
    mark_generator = (after is not None and after.use in ('adjust', 'blur', 'mosaic') and
                      is_adjustment(clip,asset) and not clip.effects.get('colorAdjustmentV1') and 'fxLayer' not in clip.effects)
    records = clip.effects.get(EFFECT_KEY, ())
    index = next((pos for pos, item in enumerate(records) if item['id'] == mask_id), len(records))
    before = records[index] if index < len(records) else None
    following = after.to_dict() if after is not None else None

    class ChangeMask(QUndoCommand):
        def studio_proposal(self, owner):
            from ..projects.edit_journal import changes
            if owner is not project:
                raise ValueError('工程已切换')
            (ti,ci,target),=((ti,ci,c) for ti,t in enumerate(project.video_tracks) if t.id==track_id
                             for ci,c in enumerate(t.clips) if c.id==clip_id)
            if (project.video_tracks[ti].locked or target.effects.get(EFFECT_KEY,())!=records or
                    (mark_generator and ('fxLayer' in target.effects or target.effects.get('colorAdjustmentV1')))):
                raise ValueError('轨道已锁定或蒙版内容已改变')
            keys=(EFFECT_KEY,'fxLayer') if mark_generator else (EFFECT_KEY,)
            self.before={k:target.effects[k] for k in keys if k in target.effects}
            self.after=self.updated(self.before,following,True)
            self.path=['video_tracks',ti,'clips',ci,'effects']
            dirty=DirtyDomain.VIDEO_COMPOSITION|DirtyDomain.TIMELINE_PIXELS|DirtyDomain.AUTOSAVE
            return self.journal_delta(owner,changes),dirty

        @staticmethod
        def updated(original,value,applying):
            effects=dict(original)
            if mark_generator:
                if applying:
                    effects['fxLayer']='adjustment'
                else:
                    effects.pop('fxLayer',None)
            items=[item for item in effects.get(EFFECT_KEY,()) if item['id']!=mask_id]
            if value is not None:
                items.insert(index,value)
            if items:
                effects[EFFECT_KEY]=items
            else:
                effects.pop(EFFECT_KEY,None)
            return effects

        def journal_delta(self, project, changes):
            # Only the target clip's mask records (and possibly its generator flag)
            # changed. Don't capture the transcript and every media track twice.
            result = []
            changes(self.before, self.after, self.path, result)
            return result

        def write(self, value, applying):
            target = resolve()
            if target is None:
                return
            dirty = DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.AUTOSAVE
            from ..projects.studio_runtime_state import media_state_for
            transaction = media_state_for(project).transaction(project, action_id='object_mask', dirty=dirty,
                snapshot_cues=False, affected_sequence_ids=(clip_id,))
            transaction.clip_composition_before = [(target, target.effects, target.transform)]
            with transaction:
                effects = self.updated(target.effects,value,applying)
                if applying:
                    ti = next(i for i,t in enumerate(project.video_tracks) if t.id == track_id)
                    ci = next(i for i,c in enumerate(project.video_tracks[ti].clips) if c.id == clip_id)
                    self.path = ['video_tracks', ti, 'clips', ci, 'effects']
                    keys = (EFFECT_KEY, 'fxLayer') if mark_generator else (EFFECT_KEY,)
                    self.before = {k:target.effects[k] for k in keys if k in target.effects}
                    self.after = {k:effects[k] for k in keys if k in effects}
                target.effects = effects

        def video_tracks_after(self):
            if following is not None:
                return project.video_tracks
            kept = [item for item in resolve().effects.get(EFFECT_KEY, ()) if item['id'] != mask_id]
            return [replace(track, clips=[replace(item, effects={**item.effects, EFFECT_KEY: kept}) if item.id == clip_id else item
                                          for item in track.clips]) for track in project.video_tracks]

        def redo(self):
            self.write(following, True)

        def undo(self):
            self.write(before, False)

    command=ChangeMask(label)
    command.project=project
    return command


def extract_command(project, track_id, clip_id, mask_id, *, frame_range=None, still=None, position_ms=None):
    """Move one matte to a silent, independent clip above its source in one history step."""
    from copy import deepcopy
    from PySide6.QtGui import QUndoCommand
    from ..projects.studio_project import VideoTrack
    from ..projects.studio_runtime_state import DirtyDomain, state_for
    from .studio_clip_edit import video_track_locked

    source_track = next(track for track in project.video_tracks if track.id == track_id)
    if video_track_locked(project, source_track):
        raise ValueError('视频轨已锁定')
    source = next(clip for clip in source_track.clips if clip.id == clip_id)
    record = next(item for item in source.effects[EFFECT_KEY] if item['id'] == mask_id)
    matte = ObjectMask.from_dict(record)
    if matte.use == 'cutout' and still is None:
        raise ValueError('此片段已经是透明前景')
    if frame_range is not None:
        matte = replace(matte, start_ms=frame_range[0], end_ms=frame_range[1])
    picture = None
    if still is not None:
        from .clip_time_mapper import project_to_source
        from .still_length import default_still_ms
        from .video_keyframes import sampled_transform
        from ..projects.studio_project import VideoClip
        source_ms = project_to_source(source, position_ms)
        if source_ms is None:
            raise ValueError('播放头已移出片段。')
        picture, matte = still
        duration = default_still_ms()            # one picture, held: not the one frame it was taken from (2026-12-23)
        base = vars(source.transform)
        sampled = sampled_transform(base, source.effects, source_ms)
        transform = replace(source.transform, **{key: sampled[key] for key in base})
        effects = {key: deepcopy(source.effects[key]) for key in ('crop', 'blendMode') if key in source.effects}
        clone = VideoClip(uuid.uuid4().hex, picture.asset_id, 0, duration, position_ms, position_ms+duration,
                          audio_enabled=False, transform=transform, effects=effects)
    else:
        from .clip_time_mapper import source_to_project
        low, high = max(source.source_in_ms, matte.start_ms), min(source.source_out_ms, matte.end_ms)
        # A user-locked search range can be much longer than a stopped run.
        # Empty automatic keys mark absences, not additional visible footage.
        if len(matte.keys) > 1 and any(not key.manual for key in matte.keys):
            visible = [k for k in matte.keys if k.shape.kind != 'bitmap' or k.shape.data or matte.invert]
            if not visible:
                raise ValueError('追踪范围内没有可见对象。')
            low = max(low, visible[0].ms)
            if matte.range_locked or visible[-1] != matte.keys[-1]:
                from .media_edit_time import asset_frame_rate
                asset = next((a for a in project.media_pool if a.asset_id == source.asset_id), None)
                step = max(1, round(1000 / (asset_frame_rate(asset) or 30)))
                high = min(high, visible[-1].ms + step)
        start, end = source_to_project(source, low), source_to_project(source, high)
        if low >= high or start is None or end is None or end <= start:
            raise ValueError('蒙版没有落在片段内的有效范围。')
        clone = replace(source, id=uuid.uuid4().hex, audio_enabled=False, source_in_ms=low, source_out_ms=high,
                        timeline_in_ms=start, timeline_out_ms=end, transform=deepcopy(source.transform),
                        effects=deepcopy({k:v for k,v in source.effects.items() if k != EFFECT_KEY}))
    # 2026-12-04: the layer starts under the captions; 「文字在前景后」 is the user's to turn on.
    if picture is not None and record.get('use') == 'cutout':
        matte = replace(matte, id=uuid.uuid4().hex)
    clone.effects[EFFECT_KEY] = [replace(matte, use='cutout', above_text=False).to_dict()]
    from .studio_media_pool import next_video_track_id, primary_video_track_id
    new_track = VideoTrack(next_video_track_id(project), source_track.name+' · 透明前景', [clone], soloed=source_track.soloed)
    transfer = mask_command(project, track_id, clip_id, mask_id, None, '转移蒙版')
    # A snapshot of an already-applied mask must leave the original's appearance intact.
    preserve_source = picture is not None and record.get('use') == 'cutout'
    order = sorted(project.video_tracks, key=lambda track: track.z_index)
    original = {track.id:track.z_index for track in order}
    # A still goes on the lane right above when there is room there; only else does it get a lane of its own.
    # Never on the main track (it can stand above): its clips are rebuilt from the edit sequence, which does not know the still.
    from .source_selection import _lane_free
    above = next(iter(order[order.index(source_track)+1:]), None) if picture is not None else None
    shared = above.id if (above is not None and above.id != primary_video_track_id(project) and above.enabled
                          and above.soloed == source_track.soloed
                          and not video_track_locked(project, above)
                          and _lane_free(above, clone.timeline_in_ms, clone.timeline_out_ms)) else ''
    if not shared:
        order.insert(order.index(source_track)+1, new_track)
    dirty = (DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.VIDEO_TRACKS | DirtyDomain.TIMELINE_INDEX |
             DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.AUTOSAVE)

    if picture is not None:
        dirty |= DirtyDomain.ASSET_CATALOG | DirtyDomain.MEDIA_TIMING

    class Extract(QUndoCommand):
        def redo(self):
            with state_for(project).transaction(project, action_id='extract_mask', dirty=dirty, snapshot_cues=False):
                if picture is not None:
                    project.media_pool = [*project.media_pool, picture]
                if not preserve_source:
                    transfer.redo()
                if shared:
                    lane = next(track for track in project.video_tracks if track.id == shared)
                    lane.clips.append(clone)
                    lane.clips.sort(key=lambda clip: (clip.timeline_in_ms, clip.id))
                    return
                project.video_tracks.insert(next(i for i,t in enumerate(project.video_tracks) if t.id == track_id)+1, new_track)
                ranks = {track.id:rank for rank,track in enumerate(order)}
                for track in project.video_tracks:
                    track.z_index = ranks.get(track.id, track.z_index)

        def undo(self):
            with state_for(project).transaction(project, action_id='extract_mask', dirty=dirty, snapshot_cues=False):
                if shared:
                    lane = next(track for track in project.video_tracks if track.id == shared)
                    lane.clips[:] = [clip for clip in lane.clips if clip.id != clone.id]
                else:
                    project.video_tracks[:] = [track for track in project.video_tracks if track.id != new_track.id]
                for track in project.video_tracks:
                    track.z_index = original.get(track.id, track.z_index)
                if picture is not None:
                    project.media_pool = [item for item in project.media_pool if item.asset_id != picture.asset_id]
                if not preserve_source:
                    transfer.undo()

    return Extract('抠为静态图片' if picture is not None else '抠出到新视频轨道'), shared or new_track.id, clone.id
