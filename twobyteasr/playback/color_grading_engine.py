"""Display-referred RGB grading. Frames are RGB(A) uint8; alpha is never graded."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import math

import numpy as np

BASIC = dict(temperature=(-1, 1), tint=(-1, 1), exposure=(-6, 6), contrast=(-1, 1),
             highlights=(-1, 1), shadows=(-1, 1), whites=(-1, 1), blacks=(-1, 1),
             vibrance=(-1, 1), saturation=(-1, 1))
WHEELS = dict(lift=(0., -1., 1.), gamma=(1., .1, 4.), gain=(1., 0., 4.), offset=(0., -1., 1.))
HUES = ('red', 'yellow', 'green', 'cyan', 'blue', 'magenta')
CHANNELS = ('red', 'green', 'blue')
LUMA = np.array([.2126, .7152, .0722], dtype='f4')
GRADE = 'colorGradeV1'
ADJUSTMENT = 'colorAdjustmentV1'
SHADER = 'colorShadersV1'
NATIVE = 'colorOfxFiltersV1'
LOOKS = 'looksV1'             # drawn by looks_engine, after the grade


def number(value, low, high):
    result = float(value)
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError(f'参数必须在 {low:g} 至 {high:g} 之间')
    return result


def triple(values, bounds):
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError('需要三个通道值')
    return [number(value, *limit) for value, limit in zip(values, bounds)]


def grade_spec(raw=None):
    """Return a sparse JSON-safe contract; reject unknown versions rather than misrender."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict) or raw.get('version', 1) != 1:
        raise ValueError('不支持此调色版本')
    allowed = {*BASIC, *WHEELS, 'version', 'hsl', 'curves', 'lut', 'keyframes'}
    if set(raw) - allowed:
        raise ValueError(f'未知调色参数：{set(raw) - allowed}')
    result = {'version': 1}
    for name, bounds in BASIC.items():
        if name in raw and (value := number(raw[name], *bounds)) != 0:
            result[name] = value
    for name, (neutral, low, high) in WHEELS.items():
        if name in raw and (wheel := triple(raw[name], [(low, high)] * 3)) != [neutral] * 3:
            result[name] = wheel
    for hue, values in raw.get('hsl', {}).items():
        if hue not in HUES:
            raise ValueError('未知色相')
        adjusted = triple(values, [(-180, 180), (-1, 1), (-1, 1)])
        if any(adjusted):
            result.setdefault('hsl', {})[hue] = adjusted
    for channel, points in raw.get('curves', {}).items():
        if channel not in CHANNELS or not 2 <= len(points) <= 256:
            raise ValueError('曲线通道或控制点数量无效')
        points = [[number(xx, 0, 1), number(yy, 0, 1)] for xx, yy in points]
        if points[0][0] != 0 or points[-1][0] != 1 or any(right[0] <= left[0] for left, right in zip(points, points[1:])):
            raise ValueError('曲线必须从 0 到 1 严格递增')
        if any(xx != yy for xx, yy in points):
            result.setdefault('curves', {})[channel] = points
    if raw.get('lut'):
        lut = raw['lut']
        strength = number(lut.get('strength', 1), 0, 1)
        path = Path(lut['path'])
        digest = str(lut['sha256']).lower()
        if path.suffix.lower() != '.cube' or not path.is_absolute() or len(digest) != 64 or any(char not in '0123456789abcdef' for char in digest):
            raise ValueError('LUT 路径或指纹无效')
        result['lut'] = dict(path=str(path), sha256=digest, strength=strength)
    for name, keys in raw.get('keyframes', {}).items():
        if name not in BASIC or not 1 <= len(keys) <= 8192:
            raise ValueError('不支持此关键帧参数或数量')
        values = [[number(stamp, 0, 1e10), number(value, *BASIC[name])] for stamp, value in keys]
        if any(right[0] <= left[0] for left, right in zip(values, values[1:])):
            raise ValueError('关键帧时间必须递增（片段内毫秒）')
        result.setdefault('keyframes', {})[name] = values
    return result


@dataclass(frozen=True)
class Cube:
    table: np.ndarray
    lower: np.ndarray
    upper: np.ndarray

    def sample(self, rgb):
        size = len(self.table)
        coords = np.clip((rgb - self.lower) / (self.upper - self.lower), 0, 1) * (size - 1)
        floor = np.minimum(coords.astype(np.int32), size - 2)
        frac = coords - floor.astype('f4')
        red, green, blue = np.moveaxis(floor, -1, 0)
        delta_r, delta_g, delta_b = np.split(frac, 3, axis=-1)
        def plane(blue_index):
            left = self.table[blue_index, green, red]
            right = self.table[blue_index, green + 1, red]
            left += delta_r * (self.table[blue_index, green, red+1] - left)
            right += delta_r * (self.table[blue_index, green+1, red+1] - right)
            return left + delta_g * (right - left)
        base = plane(blue)
        return base + delta_b * (plane(blue + 1) - base)


def parse_cube(data):
    if len(data) > 32 * 1024 * 1024:
        raise ValueError('LUT 超过 32 MiB')
    lines = data.decode('utf-8-sig').splitlines() if isinstance(data, bytes) else data.splitlines()
    size = None
    rows, headers = [], {}
    for line in lines:
        parts = line.partition('#')[0].split()
        if not parts:
            continue
        tag = parts[0].upper()
        if tag in ('TITLE', 'LUT_3D_SIZE', 'DOMAIN_MIN', 'DOMAIN_MAX'):
            if rows or tag in headers:
                raise ValueError('LUT 表头顺序或重复项无效')
            headers[tag] = parts[1:]
            if tag == 'LUT_3D_SIZE':
                if len(parts) != 2 or not 2 <= (size := int(parts[1])) <= 128:
                    raise ValueError('仅支持 2–128 阶 3D LUT')
            continue
        if size is None or len(parts) != 3 or len(rows) >= size**3:
            raise ValueError('LUT 表格大小／格式无效，仅支持 3D LUT')
        rows.append(' '.join(parts))
    if not size or len(rows) != size**3:
        raise ValueError('LUT 数据数量不符')
    with np.errstate(over='ignore'):
        table = np.loadtxt(rows, dtype='f4').reshape(size, size, size, 3)
    lower = np.array(headers.get('DOMAIN_MIN', [0]*3), dtype='f4')
    upper = np.array(headers.get('DOMAIN_MAX', [1]*3), dtype='f4')
    if any(arr.shape != (3,) for arr in (lower, upper)) or not all(np.isfinite(arr).all() for arr in (table, lower, upper)) or np.any(upper <= lower):
        raise ValueError('LUT 含无效数字或定义域')
    return Cube(table, lower, upper)


@lru_cache(maxsize=4)
def _read_cube(path, revision, size):
    if size > 32 * 1024 * 1024:
        raise ValueError('LUT 超过 32 MiB')
    data = Path(path).read_bytes()
    return sha256(data).hexdigest(), parse_cube(data)


def load_cube(path, digest=None):
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    from ..system.cache_identity import file_revision
    try:
        revision = file_revision(path, allow_scan=False)
    except OSError:
        revision = object()  # unique key: validate the bytes on every call
    actual, cube = _read_cube(str(path), revision, stat.st_size)
    if digest is not None and actual != digest:
        raise ValueError(f'LUT 已改变，请重新导入：{path.name}')
    return dict(path=str(path), sha256=actual, strength=1.), cube


def _primaries(rgb, spec):
    result = rgb * np.exp2(np.float32(spec.get('exposure', 0)))
    temperature, tint = spec.get('temperature', 0), spec.get('tint', 0)
    result *= np.exp2(np.array([temperature*.5+tint*.2, -tint*.4, -temperature*.5+tint*.2], 'f4'))
    lift = np.asarray(spec.get('lift', (0, 0, 0)), 'f4')
    result = np.maximum(0, result*(1-lift)+lift) ** (1/np.asarray(spec.get('gamma', (1,1,1)), 'f4'))
    result *= np.asarray(spec.get('gain', (1, 1, 1)), 'f4')
    result += np.asarray(spec.get('offset', (0, 0, 0)), 'f4')
    result = (result - .5) * (2 ** (2 * spec.get('contrast', 0))) + .5
    tone = np.clip(result, 0, 1)
    for key, mask in (('shadows', lambda: (1-tone)**2), ('highlights', lambda: tone**2),
                      ('blacks', lambda: (1-tone)**6), ('whites', lambda: tone**6)):
        if spec.get(key):
            result += spec[key]*.35*mask()
    return result.clip(0, 1)


def _hsl(rgb, changes):
    maximum, minimum = rgb.max(axis=-1), rgb.min(axis=-1)
    chroma = maximum-minimum
    light = (maximum+minimum)*.5
    saturation = chroma / np.maximum(1-np.abs(2*light-1), 1e-7)
    red, green, blue = np.moveaxis(rgb, -1, 0)
    safe = np.maximum(chroma, 1e-7)
    hue = np.where(red == maximum, (green-blue)/safe,
                   np.where(green == maximum, 2+(blue-red)/safe, 4+(red-green)/safe)) % 6
    base = hue.astype('i4')
    sector = base % 6
    weights = np.array([changes.get(name, (0,0,0)) for name in HUES], 'f4')
    offset = weights[sector] + (hue-base.astype('f4'))[..., None]*(weights[(sector+1)%6]-weights[sector])
    hh, ss, ll = np.moveaxis(offset, -1, 0)
    hue = (hue + hh/60) % 6
    saturation = np.clip(saturation*(1+ss), 0, 1)
    light = np.clip(light + np.where(ll < 0, light, 1-light)*ll*(chroma > 1e-7), 0, 1)
    amplitude = saturation*np.minimum(light, 1-light)
    sector = (hue[...,None]*2 + np.array([0,8,4], 'f4')) % 12
    return light[...,None]-amplitude[...,None]*np.clip(np.minimum(sector-3, 9-sector), -1, 1)


def _curves(rgb, spec):
    for channel, points in spec.get('curves', {}).items():
        index = CHANNELS.index(channel)
        xx, yy = zip(*points)
        rgb[...,index] = np.interp(rgb[...,index], xx, yy)
    return rgb


def evaluate(rgb, spec, cube=None):
    result = _primaries(rgb, spec)
    if spec.get('saturation') or spec.get('vibrance'):
        luma = (result @ LUMA)[...,None]
        scale = (1+spec.get('saturation', 0))*(1+spec.get('vibrance', 0)*(1-np.ptp(result, axis=-1, keepdims=True)))
        result = (luma + (result-luma)*scale).clip(0, 1)
    if spec.get('hsl'):
        result = _hsl(result, spec['hsl'])
    result = _curves(result, spec)
    if cube is not None:
        result += spec['lut']['strength']*(cube.sample(result)-result)
    return result.clip(0, 1)


def at_time(spec, local_ms):
    values = dict(spec)
    for name, keys in values.pop('keyframes', {}).items():
        stamps, levels = zip(*keys)
        values[name] = float(np.interp(local_ms, stamps, levels))
    return values


@lru_cache(maxsize=64)
def _separable_table(serialized):
    spec = json.loads(serialized)
    ramp = np.tile((np.arange(256, dtype='f4')/255)[:,None], (1,3))
    return np.rint(evaluate(ramp, spec)*255).astype('u1')


@lru_cache(maxsize=4)
def grade_controls(serialized):
    """Float texels: exact primary values for each 8-bit input, curve knots, then hue offsets."""
    spec = json.loads(serialized)
    ramp = np.tile((np.arange(256, dtype='f4')/255)[:, None], (1, 3))
    data = np.zeros((5, 256, 3), dtype='f4')
    data[0] = _primaries(ramp, spec)
    for index, channel in enumerate(CHANNELS, 1):
        knots = spec.get('curves', {}).get(channel, [(0, 0), (1, 1)])
        data[index, :, :2] = knots[-1]
        data[index, :len(knots), :2] = knots
    data[4, :6] = [spec.get('hsl', {}).get(name, (0, 0, 0)) for name in HUES]
    data.flags.writeable = False
    return data


_gpu_retry_after = 0.
from threading import local
_paint_quality = local()


def paint_failures():
    return getattr(_paint_quality,'errors',0)


def grade_frame(frame, settings=None, local_ms=0, *, backend='auto'):
    if frame.ndim != 3 or frame.shape[-1] not in (3,4) or frame.dtype != np.uint8:
        raise ValueError('需要 RGB24 或 RGBA32 uint8 帧')
    spec = at_time(grade_spec(settings), local_ms)
    if len(spec) == 1:
        return frame.copy()
    cube = None
    if 'lut' in spec and spec['lut']['strength']:
        cube = load_cube(spec['lut']['path'], spec['lut']['sha256'])[1]
    if backend not in ('auto', 'numpy', 'opengl'):
        raise ValueError('未知调色后端')
    separable = not cube and not any(spec.get(key) for key in ('saturation','vibrance','hsl'))
    if backend == 'opengl' or (backend == 'auto' and not separable and 65536 <= frame.shape[0]*frame.shape[1] <= 4096**2):
        import time
        global _gpu_retry_after
        with _shader_lock:
            if backend == 'opengl' or time.monotonic() >= _gpu_retry_after:
                try:
                    return _shader_service().grade(frame, spec)
                except (OSError, ValueError, RuntimeError, EOFError):
                    if backend == 'opengl':
                        raise
                    _gpu_retry_after = time.monotonic()+30
    result = frame.copy()
    if separable:
        table = _separable_table(json.dumps(spec, sort_keys=True))
        for channel in range(3):
            result[...,channel] = table[:,channel][frame[...,channel]]
    else:
        for begin in range(0, len(frame), 32):
            rgb = frame[begin:begin+32,...,:3].astype('f4')/255
            result[begin:begin+32,...,:3] = np.rint(evaluate(rgb, spec, cube)*255).astype('u1')
    return result


def write_ffmpeg_cube(path, settings, size=65, local_ms=0):
    """Bake a display RGB snapshot for FFmpeg lut3d with interp=trilinear (sampled approximation)."""
    if not 2 <= size <= 128:
        raise ValueError('无效 LUT 大小')
    spec = at_time(grade_spec(settings), local_ms)
    cube = load_cube(spec['lut']['path'], spec['lut']['sha256'])[1] if spec.get('lut', {}).get('strength') else None
    axis = np.linspace(0, 1, size, dtype='f4')
    green, red = np.meshgrid(axis, axis, indexing='ij')
    with Path(path).open('w', encoding='ascii') as output:
        output.write(f'LUT_3D_SIZE {size}\n')
        for blue in axis:
            plane = np.stack([red, green, np.full_like(red, blue)], -1)
            np.savetxt(output, evaluate(plane, spec, cube).reshape(-1,3), fmt='%.7f')


def waveform(frame, width=256, bins=256):
    """BT.709 luma counts by horizontal location (``bins`` rows by ``width`` columns). Row zero is top."""
    if frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[-1] not in (3,4) or not (2 <= bins <= 1024 and 2 <= width <= 2048):
        raise ValueError('无效示波器尺寸或帧')
    luma = frame[..., :3].astype('f4')/255 @ LUMA
    rows = bins-1-np.rint(np.clip(luma, 0, 1)*(bins-1)).astype(np.int32)
    columns = np.arange(frame.shape[1])*width // frame.shape[1]
    return np.bincount((rows*width+columns).ravel(), minlength=bins*width).reshape(bins,width)


def has_look(effects):
    """True when the layer's look changes the picture."""
    raw = (effects or {}).get(LOOKS)
    if not raw:
        return False
    from .looks_engine import active
    return active(raw)


def changes_color(effects):
    return bool(effects and any(effects.get(key) for key in (GRADE, SHADER, NATIVE))) or has_look(effects)


def has_color(effects):
    return bool(effects and effects.get(ADJUSTMENT)) or changes_color(effects)


def rgba_array(image):
    from PySide6.QtGui import QImage
    image = image.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()*4].reshape(image.height(), image.width(), 4).copy()


def rgba_image(pixels):
    from PySide6.QtGui import QImage
    data = np.ascontiguousarray(pixels)
    return QImage(data.data, data.shape[1], data.shape[0], data.strides[0], QImage.Format_RGBA8888).copy()


@lru_cache(maxsize=32)
def _gpu_grade_table(serialized):
    return np.ascontiguousarray(_separable_table(serialized).T,dtype=np.float32)


def _grade_plan(size,opaque,serialized):
    from .effect_shaders import Plan
    plan = Plan(size,opaque=opaque)
    plan.current = plan.run('channel_grade',aux=plan.table(_gpu_grade_table(serialized)))
    return plan


def _simple_gpu_grade(image, settings, local_ms):
    if not settings or image.width()*image.height()<65536:
        return None
    spec = at_time(grade_spec(settings),local_ms)
    if len(spec)==1 or any(spec.get(k) for k in ('lut','saturation','vibrance','hsl')):
        return None
    from .effect_gpu import shared
    session = shared()
    if not session.ready():
        return None
    from .live_effects import _owned, _packed
    from PySide6.QtGui import QImage
    packed = _packed(image)
    size = packed.width(),packed.height()
    opaque = packed.format()==QImage.Format_RGB32
    plan = _grade_plan(size,opaque,json.dumps(spec,sort_keys=True))
    output = session.render(packed.constBits(),size,plan)
    return _owned(*output,opaque) if output is not None else None


def color_image(image, effects, local_ms, source_ms=None):
    """``image`` with the layer's grade, look, shaders and native filters, in this order.

    ``source_ms`` is the time of the picture in its source: the look reads the layer's object masks there.
    """
    if not changes_color(effects):
        return image
    if not (has_look(effects) or effects.get(SHADER) or effects.get(NATIVE)):
        gpu = _simple_gpu_grade(image,effects.get(GRADE),local_ms)
        if gpu is not None:
            return gpu
    pixels = rgba_array(image)
    look = effects[LOOKS] if has_look(effects) else None
    if look:
        from .looks_engine import render
        pixels = render(grade_frame(pixels, effects.get(GRADE), local_ms), look, local_ms, masks=effects.get('object_masks'),
                        source_ms=local_ms if source_ms is None else source_ms)
    records = effects.get(SHADER) or []
    if len(records) > 16:
        raise ValueError('每个片段最多可挂载 16 个着色器')
    if records:
        from ..plugins.shader_plugins import resolve_record
        with _shader_lock:
            session = _shader_service()
            filters = [(resolve_record(record), record.get('params'), float(local_ms)/1000) for record in records]
            grade = {} if look else at_time(grade_spec(effects.get(GRADE)), local_ms)
            pixels = session.chain(pixels, grade if len(grade) > 1 else None, filters)
    elif not look:
        pixels = grade_frame(pixels, effects.get(GRADE), local_ms)
    native = effects.get(NATIVE) or []
    if not isinstance(native,list) or len(native)>8: raise ValueError('一个片段最多挂载 8 个原生滤镜')
    if native:
        from ..plugins.openfx_host import render_approved
        for record in native: pixels = render_approved(pixels,record,local_ms)
    return rgba_image(pixels)


from threading import RLock
_shader_lock = RLock()


@lru_cache(maxsize=1)
def _shader_service():
    import atexit
    from ..plugins.shader_plugins import ShaderSession
    session = ShaderSession()
    atexit.register(session.close)
    return session


def adjustment(painter, effects, local_ms, opacity=1., *, source_ms=None, geometry=None, motion=None, frame_height=None):
    """Grade the canvas painted so far, then place it by the layer's own transform.

    ``geometry`` is the layer's (local, matrix) from ``layer_geometry`` in device pixels,
    ``motion`` its samples along the shutter (``adjustment_transform``).
    """
    from PySide6.QtGui import QPainter
    from . import adjustment_transform
    from .masked_picture import adjustment_masks, adjustment_result
    if adjustment_transform.is_control(effects):
        return
    stamp = local_ms if source_ms is None else source_ms
    records = effects.get('object_masks') or ()
    masks = adjustment_masks(records, painter.device().height()/frame_height if frame_height else 1.) if records else ()
    active = [mask for mask in masks if mask.active_at(stamp)]
    if masks and not active:
        return
    x = y = 0
    device = painter.device()
    placed = adjustment_transform.placements(geometry, motion, device.width(), device.height())
    if (placed is None and len(active) == 1 and active[0].use == 'adjust' and not active[0].invert
            and not effects.get(SHADER) and not effects.get(NATIVE) and not has_look(effects)):
        (x,y,r,b), alpha, _ = active[0].region_alpha(stamp,(device.width(),device.height()))
        if r <= x or b <= y:
            return
        from PIL import Image
        original = device.copy(x,y,r-x,b-y)
        # Grade only covered source pixels. Compute the straight colour before applying
        # layer opacity, leaving the canvas alpha untouched.
        pixels = rgba_array(original)
        graded = grade_frame(pixels,effects.get(GRADE),local_ms)
        base = Image.fromarray(pixels)
        base.paste(Image.fromarray(graded), mask=Image.fromarray(alpha))
        result = rgba_image(np.asarray(base))
    else:
        original = device.copy()
        result = color_image(original, effects, local_ms, stamp)
        if placed is not None:
            result = adjustment_transform.warp(result, placed, adjustment_transform.settings(effects)['edge_mode'])
        if masks:
            result = adjustment_result(original, result, records, stamp, frame_height)
    painter.save()
    try:
        painter.resetTransform()
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setOpacity(max(0., min(1., opacity)))
        painter.drawImage(x, y, result)
    finally:
        painter.restore()


def decorate_layers(layers, milliseconds, frame_height=None):
    result = []
    for layer in layers:
        effects = layer.get('effects') or {}
        if has_color(effects):
            from .looks_engine import dynamic
            moving = bool(effects.get(SHADER) or effects.get(NATIVE) or (effects.get(GRADE) or {}).get('keyframes')
                          or dynamic(effects.get(LOOKS)))
            stamp = max(0, milliseconds-layer['timeline_in_ms']) if moving else 0
            fx = dict(color_pass=True, effects=effects, local_ms=stamp, moving=moving,
                      mask_source_ms=layer.get('source_ms', stamp) if effects.get('object_masks') else 0, prior=layer.get('transition_fx'),
                      frame_height=frame_height)
            layer = dict(layer, transition_active=True, transition_fx=fx)
        result.append(layer)
    return result


def later(fx, ahead_ms, source_ms):
    """The colour pass of a picture drawn ``ahead_ms`` after the last visit of the GUI thread, taken at ``source_ms``."""
    moved = dict(fx)
    if fx.get('moving'):
        moved['local_ms'] = max(0, fx['local_ms']+ahead_ms)
    if fx['effects'].get('object_masks'):
        moved['mask_source_ms'] = source_ms
    return moved


def install_preview_painter():
    from functools import wraps
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter
    from . import transition_looks
    previous = transition_looks.paint_with_effects
    if getattr(previous, '_color_pass', False):
        return
    @wraps(previous)
    def paint(painter, size, image, local, matrix, fx, *, opacity, mode=QPainter.CompositionMode_SourceOver):
        if not fx.get('color_pass'):
            return previous(painter, size, image, local, matrix, fx, opacity=opacity, mode=mode)
        effects, stamp = fx['effects'], fx['local_ms']
        try:
            if effects.get('fxLayer') == 'adjustment' and (fx.get('prior') or {}).get('catalog'):
                prior = dict(fx['prior'], motion=fx['motion']) if fx.get('motion') else fx['prior']
                return previous(painter, size, image, local, matrix, prior, opacity=opacity, mode=mode)
            if effects.get(ADJUSTMENT):
                return adjustment(painter, effects, stamp, opacity, source_ms=fx.get('mask_source_ms', stamp),
                                  geometry=(local, matrix), motion=fx.get('motion'), frame_height=fx.get('frame_height'))
            image = color_image(image, effects, stamp, fx.get('mask_source_ms'))
            prior = fx['prior']
            if fx.get('motion'):        # a shape or text layer with an open shutter
                from .layer_shutter import with_motion
                prior = with_motion(prior, fx['motion'], effects)
            if prior:
                return previous(painter, size, image, local, matrix, prior, opacity=opacity, mode=mode)
            painter.save()
            try:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.setOpacity(opacity); painter.setTransform(matrix)
                from .blend_modes import draw
                draw(painter, local, image, mode)
            finally:
                painter.restore()
        except (ValueError, OSError, KeyError, RuntimeError, TypeError) as exc:
            _paint_quality.errors = paint_failures()+1
            painter.save()
            try:
                painter.resetTransform(); painter.fillRect(0, 0, *size, QColor('#38121a'))
                painter.setPen(Qt.white); painter.drawText(8, 24, '调色资源不可用：' + str(exc)[:90])
            finally:
                painter.restore()
    paint._color_pass = True
    transition_looks.paint_with_effects = paint


def graph_has_color(graph):
    return any(has_color(clip.get('effects')) for track in (graph or {}).get('video_tracks',[]) if track.get('enabled',True)
               for clip in track.get('clips',[]) if clip.get('enabled',True))
