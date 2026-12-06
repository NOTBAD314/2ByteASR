"""Seekable straight-alpha pixel kernels. Qt and FFmpeg use the same RGBA arithmetic."""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .video_effects_catalog import CATALOG, sample_parameters


def _bytes(array):
    return np.clip(array, 0, 255).astype(np.uint8)


def _rgb(array):
    return Image.fromarray(_bytes(array))


@lru_cache(maxsize=32)
def _axes(size):
    width, height = size
    return np.linspace(0, 1, width, dtype=np.float32)[None, :], np.linspace(0, 1, height, dtype=np.float32)[:, None]


def _sample(array, xpos, ypos, wrap=False):
    height, width = array.shape[:2]
    cols = np.rint(xpos * (width - 1)).astype(np.int32)
    rows = np.rint(ypos * (height - 1)).astype(np.int32)
    if wrap:
        return array[rows % height, cols % width]
    return array[rows.clip(0, height - 1), cols.clip(0, width - 1)]


def _affine(image, scale=1., rotation=0., shift=(0., 0.), aspect=1., fill=None):
    width, height = image.size
    cosine, sine = math.cos(rotation), math.sin(rotation)
    center_x, center_y = width * (.5 + shift[0]), height * (.5 + shift[1])
    first, second = cosine / (scale * aspect), sine / (scale * aspect)
    third, fourth = -sine / scale, cosine / scale
    return image.transform(image.size, Image.Transform.AFFINE, (first, second, width / 2 - first * center_x - second * center_y,
                           third, fourth, height / 2 - third * center_x - fourth * center_y), Image.Resampling.BILINEAR, fillcolor=fill)


@lru_cache(maxsize=1)
def _dct_basis():
    positions = np.arange(8, dtype=np.float32)
    basis = np.cos((positions[None, :] + .5) * positions[:, None] * (np.pi / 8)) * .5
    basis[0] /= math.sqrt(2)
    return basis


_LUMA_QUANT = np.array([[16,11,10,16,24,40,51,61],[12,12,14,19,26,58,60,55],
    [14,13,16,24,40,57,69,56],[14,17,22,29,51,87,80,62],[18,22,37,56,68,109,103,77],
    [24,35,55,64,81,104,113,92],[49,64,78,87,103,121,120,101],[72,92,95,98,112,100,103,99]], dtype=np.float32)


def jpeg_damage(image, amount, quality, rng):
    """Quantize orthonormal 8×8 DCTs, then corrupt DC and low AC indices before IDCT."""
    planes = np.asarray(image.convert('YCbCr'), dtype=np.float32) - 128
    height, width = planes.shape[:2]
    padded = np.pad(planes, ((0, -height % 8), (0, -width % 8), (0, 0)), mode='edge')
    rows, cols = padded.shape[0] // 8, padded.shape[1] // 8
    blocks = padded.reshape(rows, 8, cols, 8, 3).transpose(0, 2, 4, 1, 3)
    basis = _dct_basis()
    scale = 50 / quality if quality < 50 else 2 - quality / 50
    steps = np.maximum(1., _LUMA_QUANT * scale * np.array([1., 1.3, 1.3], np.float32)[:, None, None])
    quantized = np.rint((basis @ blocks @ basis.T) / steps)
    mask = rng.random((rows, cols, 1)) < .05 + .48 * amount
    offsets = rng.integers(-7, 8, (rows, cols, 3))
    quantized[..., 0, 0] += mask * offsets
    quantized[..., 0, 1] += mask * np.sign(offsets) * round(3 * amount)
    rebuilt = (basis.T @ (quantized * steps) @ basis).transpose(0, 3, 1, 4, 2).reshape(padded.shape)
    return Image.frombytes('YCbCr', image.size, _bytes(rebuilt[:height, :width] + 128).tobytes()).convert('RGB')


def _signal(key, image, params, phase, previous):
    array = np.array(image)
    height, width = array.shape[:2]
    amount = params['amount']
    rng = np.random.default_rng(params['seed'] + int(phase * 36))
    xpos, ypos = _axes(image.size)
    if key == 'jpeg_glitch':
        return jpeg_damage(image, amount, params['quality'], rng)
    if key == 'pixel_sort':
        light = np.asarray(image.convert('L'))
        for row, values in enumerate(light):
            mask = (values > 12 + 50 * (1 - amount)) & (values < 250)
            bounds = np.flatnonzero(np.diff(np.r_[False, mask, False]))
            for start, end in bounds.reshape(-1, 2):
                if end - start > 2:
                    array[row, start:end] = array[row, start:end][np.argsort(values[start:end], kind='stable')]
    elif key == 'datamosh':
        history = np.asarray(previous.convert('RGB').resize(image.size)) if previous is not None else array
        side = max(4, int(width / 18))
        blocks = (math.ceil(height / side), math.ceil(width / side))
        move_x, move_y, keep = (rng.random(blocks).repeat(side, 0).repeat(side, 1)[:height, :width] for _ in range(3))
        dragged = _sample(history, xpos + (move_x - .45) * .28 * amount, ypos + (move_y - .5) * .14 * amount)
        array = np.where((keep < .2 + .65 * amount)[..., None], dragged, array)
    elif key == 'crt':
        offset_x, offset_y = xpos - .5, ypos - .5
        curvature = 1 + (offset_x ** 2 + offset_y ** 2) * .6 * amount
        sample_x, sample_y = offset_x * curvature + .5, offset_y * curvature + .5
        scan = np.where(np.arange(height)[:, None] % 3 == 1, 1 - .32 * amount, 1.)
        mask = (sample_x >= 0) & (sample_x <= 1) & (sample_y >= 0) & (sample_y <= 1)
        array = _bytes(_sample(array, sample_x, sample_y) * (mask * scan)[..., None])
    elif key == 'rgb_split':
        delta = max(1, round(width * .028 * amount))
        array[..., 0] = np.roll(array[..., 0], delta, axis=1)
        array[..., 2] = np.roll(array[..., 2], -delta, axis=1)
    elif key == 'interlace':
        array[1::2] = np.roll(array[1::2], max(1, round(width * .03 * amount)), axis=1)
    elif key == 'tracking':
        band = np.exp(-((ypos - (phase % 1)) / .075) ** 2)
        array = _sample(array, xpos + band * amount * .27, ypos, True)
    elif key == 'vhs':
        shifted = _sample(array, xpos + .015 * amount * np.sin(ypos * 31 + phase * 8), ypos, True)
        shifted[..., 0] = np.roll(shifted[..., 0], max(1, round(width * .012)), axis=1)
        scan = 1 - amount * .19 * (np.arange(height) % 2)[:, None]
        array = _bytes(shifted * scan[..., None] + rng.normal(0, 10 * amount, (height, width, 1)))
    elif key in ('jlitch', 'digital_glitch'):
        band = max(2, height // (23 if key == 'jlitch' else 9))
        rows = math.ceil(height / band)
        shifts = ((rng.random(rows) - .5) * (rng.random(rows) > .38)).repeat(band)[:height, None] * amount
        shifted = _sample(array, xpos + shifts * .4, ypos, True)
        if key == 'jlitch':
            shifted[..., 0] = _sample(array[..., 0], xpos + shifts * .55 + .012 * amount, ypos, True)
            shifted[..., 2] = _sample(array[..., 2], xpos - shifts * .16, ypos, True)
        else:
            shifted ^= ((abs(shifts) > .17) * 96).astype(np.uint8)[:, :, None]
        array = shifted
    else:
        raise KeyError(key)
    return _rgb(array)


def _color(key, image, amount):
    if key in ('exposure', 'contrast', 'saturation'):
        method = {'exposure': ImageEnhance.Brightness, 'contrast': ImageEnhance.Contrast, 'saturation': ImageEnhance.Color}[key]
        return method(image).enhance(1 + amount * (1.7 if key == 'saturation' else .95))
    gray = image.convert('L')
    if key == 'mono': result = gray.convert('RGB')
    elif key == 'invert': result = ImageOps.invert(image)
    elif key == 'sepia': result = ImageOps.colorize(gray, '#241205', '#ffe6bd')
    elif key == 'duotone': result = ImageOps.colorize(gray, '#211948', '#ff966e')
    elif key == 'posterize': result = ImageOps.posterize(image, max(2, 7 - int(4 * amount)))
    elif key == 'solarize': result = ImageOps.solarize(image, int(185 - 85 * amount))
    elif key == 'hue_rotate':
        hue, sat, value = image.convert('HSV').split()
        result = Image.merge('HSV', (hue.point(lambda index: (index + int(128 * amount)) % 256), sat, value)).convert('RGB')
    else:
        array = np.asarray(image, dtype=np.float32) / 255
        luma = np.asarray(gray, dtype=np.float32)[..., None] / 255
        if key == 'warm': array = array * [1.12, 1.01, .83] + [.04, .008, 0]
        elif key == 'cool': array = array * [.84, 1.01, 1.14] + [0, .012, .04]
        elif key == 'bleach': array = np.where(luma < .5, 2 * array * luma, 1 - 2 * (1 - array) * (1 - luma)) * .65 + .35 * luma
        elif key == 'teal_orange': array += (1 - luma) * [-.06, .07, .11] + luma * [.13, .02, -.09]
        elif key == 'shadows': array += .23 * (1 - array) ** 3
        elif key == 'highlights': array -= .32 * array ** 2
        elif key == 'fade_film': array = .74 * array + [.13, .11, .15]
        elif key == 'cross_process': array = np.power(array, [.72, 1.17, .88]) * [1.05, 1.04, .89]
        else: raise KeyError(key)
        result = _rgb(array * 255)
    return Image.blend(image, result, amount)


def _lens(key, image, amount):
    width, height = image.size
    radius = max(.65, min(width, height) * .045 * amount)
    if key == 'gaussian_blur': return image.filter(ImageFilter.GaussianBlur(radius))
    if key == 'box_blur': return image.filter(ImageFilter.BoxBlur(radius * 1.5))
    if key == 'sharpen': return image.filter(ImageFilter.UnsharpMask(radius=radius / 2, percent=round(250 * amount), threshold=1))
    if key == 'bloom': return Image.blend(image, ImageChops.screen(image, image.filter(ImageFilter.GaussianBlur(radius * 2))), amount)
    if key == 'edge_ink': return Image.blend(image, ImageOps.invert(image.filter(ImageFilter.FIND_EDGES).convert('L')).convert('RGB'), amount)
    if key == 'emboss': return Image.blend(image, image.filter(ImageFilter.EMBOSS), amount)
    if key == 'mosaic':
        side = max(2, int(radius * 2.5))
        return image.resize((max(1, width // side), max(1, height // side)), Image.Resampling.BOX).resize(image.size, Image.Resampling.NEAREST)
    xpos, ypos = _axes(image.size)
    dx, dy = xpos - .5, ypos - .5
    dist = dx * dx + dy * dy
    array = np.asarray(image)
    if key == 'vignette': return _rgb(array * (1 - np.clip(dist * 2.1 * amount, 0, .94))[..., None])
    if key == 'tilt_shift':
        mask = np.broadcast_to(np.minimum(1., abs(dy) * 4) ** 2, (height, width))
        return Image.composite(image.filter(ImageFilter.GaussianBlur(radius * 2)), image, _rgb(mask * 255))
    if key == 'halftone':
        period = max(3., min(width, height) * .045)
        dots = (np.cos(xpos * width / period * math.tau) + np.sin(ypos * height / period * math.tau) + 2) / 4
        ink = np.where(dots > np.asarray(image.convert('L')) / 255., 23, 245)
        return Image.blend(image, _rgb(ink).convert('RGB'), amount)
    if key == 'pencil':
        light = image.convert('L'); paper = np.asarray(light.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float32)
        return Image.blend(image, _rgb(np.asarray(light) * 250. / np.maximum(1., paper)).convert('RGB'), amount)
    if key == 'chromatic_lens':
        result = array.copy()
        for channel, sign in ((0, 1), (2, -1)):
            scale = 1 + sign * dist * .25 * amount
            result[..., channel] = _sample(array[..., channel], .5 + dx * scale, .5 + dy * scale)
        return _rgb(result)
    if key == 'mirror_tiles':
        angle = np.abs((np.arctan2(dy, dx) + np.pi / 6) % (np.pi / 3) - np.pi / 6)
        radius_grid = np.sqrt(dist)
        return Image.blend(image, _rgb(_sample(array, .5 + radius_grid * np.cos(angle), .5 + radius_grid * np.sin(angle))), amount)
    if key == 'fish_eye': scale = .64 + dist * 1.6 * amount
    elif key == 'bulge': scale = 1 - .85 * amount * np.exp(-dist * 11)
    elif key == 'pinch': scale = 1 + 1.4 * amount * np.exp(-dist * 15)
    else: raise KeyError(key)
    return _rgb(_sample(array, .5 + dx * scale, .5 + dy * scale))


def _motion(key, image, amount, phase):
    cycle = phase * math.tau
    sine, cosine = math.sin(cycle), math.cos(cycle)
    if key == 'elastic_bounce': return _affine(image, 1.08, shift=(0, -.18 * amount * abs(math.sin(cycle * 1.5))))
    if key == 'impact_pop': return _affine(image, 1 + amount * .42 * math.exp(-phase * 2) * math.sin(phase * 14 + .8))
    if key == 'impact_shake': return _affine(image, 1 + .12 * amount, shift=(.055 * amount * math.sin(cycle * 7), .045 * amount * math.cos(cycle * 9)))
    if key == 'motion_tween': return _affine(image, .88 + .27 * phase, (phase - .5) * .35 * amount, ((phase - .5) * .24, 0))
    if key == 'slow_zoom': return _affine(image, 1 + (.05 + .32 * phase) * amount)
    if key == 'pendulum': return _affine(image, 1.08, .26 * amount * sine)
    if key == 'film_jitter': return _affine(image, 1.025, .014 * sine, (.018 * cosine, .035 * math.sin(cycle * 2.3) * amount))
    array = np.asarray(image)
    xpos, ypos = _axes(image.size)
    if key == 'wave_warp': return _rgb(_sample(array, xpos + .04 * amount * np.sin(ypos * 18 + cycle), ypos + .02 * np.cos(xpos * 14 + cycle)))
    if key == 'heat_haze': return _rgb(_sample(array, xpos + .026 * amount * (1 - ypos) * np.sin(33 * ypos + 6 * np.sin(xpos * 9 + cycle)), ypos))
    if key == 'rolling_shutter': return _rgb(_sample(array, xpos + (ypos - .5) * .14 * amount * (sine + .4), ypos))
    if key == 'ripple':
        dx, dy = xpos - .5, ypos - .5
        wave = 1 + .12 * amount * np.sin(np.sqrt(dx * dx + dy * dy) * 48 - cycle)
        return _rgb(_sample(array, .5 + dx * wave, .5 + dy * wave))
    if key == 'light_leak_fx': light = np.exp(-((xpos - .26 - .2 * sine + .16 * ypos) / .28) ** 2) * np.array([105, 44, 12])[:, None, None]
    elif key == 'rays_fx':
        rays = np.maximum(0, np.cos(np.arctan2(ypos + .06, xpos - .22) * 26 + cycle)) ** 6
        light = rays * (1 - .6 * ypos) * np.array([100, 85, 49])[:, None, None]
    elif key == 'film_grain':
        rng = np.random.default_rng(int(phase * 48))
        return _rgb(array + rng.normal(0, 32 * amount, (*array.shape[:2], 1)))
    else: raise KeyError(key)
    return _rgb(array + light.transpose(1, 2, 0) * amount)


@lru_cache(maxsize=32)
def _font(size):
    for name in ('msyhbd.ttc', 'NotoSansCJK-Bold.ttc', 'DejaVuSans-Bold.ttf'):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


@lru_cache(maxsize=64)
def _glyph(text, size):
    font = _font(size)
    left, top, right, bottom = font.getbbox(text or ' ')
    mask = Image.new('L', (max(1, right-left+4), max(1, bottom-top+4)))
    ImageDraw.Draw(mask).text((2-left, 2-top), text, font=font, fill=255)
    return mask


def _distance(mask):
    distances = np.where(mask, 0., 10000.).astype(np.float32)
    for axis in (0, 1):
        values = distances.swapaxes(0, axis)
        offsets = np.arange(len(values), dtype=np.float32)[:, None]
        values[:] = np.minimum.accumulate(values-offsets, axis=0)+offsets
        values[:] = np.minimum.accumulate((values+offsets)[::-1], axis=0)[::-1]-offsets
    return distances


@lru_cache(maxsize=16)
def _glyph_field(text, width, height):
    mask = Image.new('L', (width, height))
    glyph = ImageOps.contain(_glyph(text, 66), (width-4, height-4))
    mask.paste(glyph, ((width-glyph.width)//2, (height-glyph.height)//2))
    inside = np.asarray(mask) > 100
    return _distance(~inside) - _distance(inside)


def _text(key, image, values, phase):
    width, height = image.size
    phase = min(1., phase)
    text = values['text']
    box = (max(1, round(width*.82)), max(1, round(height*.42)))
    mask = Image.new('L', image.size)
    if key == 'text_morph':
        shape = (max(8, min(480, box[0])), max(8, min(120, box[1])))
        first = _glyph_field(text, *shape)
        second = _glyph_field(values['to_text'], *shape)
        field = first*(1-phase) + second*phase + math.sin(math.pi*phase)*values['amount']*2
        glyph = _rgb((field+.5)*255).resize(box, Image.Resampling.BILINEAR)
        mask.paste(glyph, ((width-glyph.width)//2, (height-glyph.height)//2))
    elif key == 'kinetic_growth':
        letters = [_glyph(char, 64) for char in text]
        scale = min(box[0]/max(1, sum(letter.width for letter in letters)), box[1]/64)
        left = (width - sum(letter.width * scale for letter in letters))/2
        for index, letter in enumerate(letters):
            step = np.clip(phase*1.8 - index/max(1,len(letters))*.8, .035, 1.)
            size = (max(1, int(letter.width*scale)), max(1, int(letter.height*scale*step)))
            glyph = letter.resize(size, Image.Resampling.LANCZOS)
            mask.paste(glyph, (int(left), int(height*.63-glyph.height - values['amount']*height*.08*math.sin(step*math.pi))))
            left += letter.width * scale
    else:
        glyph = ImageOps.contain(_glyph(text, 90), box)
        if key == 'text_grow':
            scale = .12 + .88*phase**(.45+values['amount'])
        else:
            scale = max(.06, 1 - math.exp(-phase*5)*math.cos(phase*(10+values['amount']*8)))
        glyph = glyph.resize((max(1, round(glyph.width*scale)), max(1, round(glyph.height*scale))), Image.Resampling.LANCZOS)
        mask.paste(glyph, ((width-glyph.width)//2, (height-glyph.height)//2))
    ink = Image.new('RGBA', image.size, values['color']); ink.putalpha(mask)
    return Image.alpha_composite(image, ink)


def bounce_height(elapsed, height, velocity, gravity, bounce):
    """Height above the floor for a ballistic trajectory with inelastic impacts."""
    impact = math.sqrt(velocity*velocity + 2*gravity*height)
    first = (velocity + impact)/gravity
    if elapsed <= first:
        return max(0., height + velocity*elapsed - .5*gravity*elapsed**2)
    elapsed -= first
    speed = impact*bounce
    while speed > .002 and elapsed > 2*speed/gravity:
        elapsed -= 2*speed/gravity
        speed *= bounce
    return max(0., elapsed*(speed-.5*gravity*elapsed))


@lru_cache(maxsize=64)
def _emitter(seed, count):
    return np.random.default_rng(seed).uniform(size=(count, 9)).tolist()


def _particles(key, image, values, phase):
    width, height = image.size
    strength, depth = values['amount'], values['depth']
    planes = [Image.new('RGBA', image.size) for index in range(2)]
    brushes = [ImageDraw.Draw(plane) for plane in planes]
    palette = ('#ffe579', '#ff718e', '#6ee7f0', '#bc9cff', '#faffdf')
    for index, particle in enumerate(sorted(_emitter(values['seed'], values['count']), key=lambda row: row[2], reverse=True)):
        origin, direction, distance, launch, delay, choice, spin, tint, spread = particle
        elapsed = (phase*2.5 + (1-delay)*.55) % 3.1
        scale = 1/(.85 + depth*(distance + elapsed*(spread-.4)*.35))
        if key == 'physics_3d':
            altitude = bounce_height(elapsed, .32+.46*launch, .34*delay, values['gravity'], values['bounce'])
            horizontal = (origin-.5)*.95 + (direction-.5)*elapsed*.27*strength
        else:
            altitude = bounce_height(elapsed, .08+.12*delay, .9+launch*(.5+strength*.4), values['gravity']*1.75, values['bounce'])
            horizontal = (origin-.5)*.12 + (direction-.5)*elapsed*(.6+strength)
        center_x = width*(.5 + horizontal*scale)
        center_y = height*(.9 - altitude*scale - .11*depth*distance)
        radius = max(1.2, min(width,height)*(.012+.027*choice)*scale*(1 if key != 'particular' else .65))
        pen = brushes[0 if distance*depth>.36 else 1]
        color = palette[min(4, int(tint*5))]
        if key == 'furikake':
            if index % 3 == 0:
                rotation = elapsed*(spin-.5)*6
                points = [(center_x+math.cos(step*math.pi/5+rotation)*radius*(1.65 if step%2==0 else .68),
                           center_y+math.sin(step*math.pi/5+rotation)*radius*(1.65 if step%2==0 else .68)) for step in range(10)]
                pen.polygon(points, fill=color, outline='white')
            elif index % 3 == 1:
                pen.ellipse((center_x-radius,center_y-radius,center_x+radius,center_y+radius), fill=color, outline='white')
                for side in (-1, 1):
                    pen.point((int(center_x+side*radius*.4),int(center_y-radius*.17)),fill='#482054')
                pen.arc((center_x-radius*.5,center_y-radius*.25,center_x+radius*.5,center_y+radius*.45), 10, 170, fill='#482054')
            else:
                pen.polygon([(center_x-radius,center_y), (center_x,center_y-radius*1.6), (center_x+radius,center_y), (center_x,center_y+radius*1.6)],fill=color)
        else:
            pen.ellipse((center_x-radius,center_y-radius,center_x+radius,center_y+radius), fill=color)
            if key == 'particular':
                pen.line((center_x,center_y,center_x-(direction-.5)*radius*3,center_y+radius*2),fill=color)
            else:
                pen.ellipse((center_x-radius*.6,center_y-radius*.65,center_x,center_y),fill='white')
    result = Image.alpha_composite(image, planes[0].filter(ImageFilter.GaussianBlur(max(.25,min(width,height)*depth*.003))))
    return Image.alpha_composite(result, planes[1])


def _wide_canvas(long_edge):
    width = max(2, (int(long_edge) + 1) // 2 * 2)
    return width, max(2, round(width * 9 / 32) * 2)


def _portrait_stack(stack):
    return any(isinstance(entry, dict) and entry.get('id') == 'portrait_blur' and entry.get('enabled', True)
               for entry in stack)


def portrait_output_settings(settings, ranged):
    """Only auto-size an enabled portrait conversion inside a follow-source delivery range."""
    from dataclasses import replace
    width, height = ranged.get('width') or 0, ranged.get('height') or 0
    if settings.width or settings.height or not 0 < width < height:
        return settings
    if any(_portrait_stack((clip.get('effects') or {}).get('fxStack', ()))
           for track in ranged.get('video_tracks', ()) if track.get('enabled', True)
           for clip in track.get('clips', ()) if clip.get('enabled', True)):
        width, height = _wide_canvas(height)
        return replace(settings, width=width, height=height)
    return settings


def render_effect(name, frame, progress=.5, params=None, *, keyframes=None, previous=None, size=None):
    preset = CATALOG[name]
    if preset.kind != 'effect': raise ValueError(name)
    image = frame.convert('RGBA'); rgb = image.convert('RGB')
    progress = min(1., max(0., float(progress)))
    values = sample_parameters(preset, params, keyframes, progress)
    phase = progress*values.get('speed', 1.)
    if preset.family == 'canvas':
        canvas = size or (_wide_canvas(image.height) if image.width < image.height else image.size)
        foreground = ImageOps.contain(image, canvas, Image.Resampling.LANCZOS)
        backdrop = ImageOps.fit(image, canvas).filter(ImageFilter.GaussianBlur(max(1., min(canvas)*(.025+.11*values['amount']))))
        backing = Image.new('RGBA', canvas, 'black'); backdrop = Image.blend(backing, backdrop, values['mix'])
        backdrop.alpha_composite(foreground, ((canvas[0]-foreground.width)//2,(canvas[1]-foreground.height)//2))
        return backdrop
    if not values['mix']: return image
    if preset.family in ('signal','jpeg'): result = _signal(name, rgb, values, phase, previous)
    elif preset.family == 'color': result = _color(name, rgb, values['amount'])
    elif preset.family == 'lens': result = _lens(name, rgb, values['amount'])
    elif preset.family == 'motion': result = _motion(name, rgb, values['amount'], phase)
    elif preset.family == 'particles': result = _particles(name, image, values, phase)
    elif preset.family == 'text': result = _text(name, image, values, phase)
    elif name == 'solid_color': result = Image.new('RGBA', image.size, values['color'])
    elif name == 'gradient_color':
        xpos, ypos = _axes(image.size); angle = math.radians(values['angle'])
        fraction = np.clip(.5 + (xpos-.5)*math.cos(angle)+(ypos-.5)*math.sin(angle), 0, 1)[...,None]
        first = np.array(ImageColor.getrgb(values['color'])); last = np.array(ImageColor.getrgb(values['end_color']))
        result = _rgb(first + fraction*(last-first)).convert('RGBA')
    else: raise KeyError(name)
    if result.mode != 'RGBA':
        alpha = image.getchannel('A')
        if alpha.getextrema()[0] != 255:
            if preset.family == 'motion' and name not in ('light_leak_fx','rays_fx','film_grain'):
                alpha = _motion(name, alpha.convert('RGB'), values['amount'], phase).getchannel('R')
            elif name in ('fish_eye','mirror_tiles','bulge','pinch'):
                alpha = _lens(name, alpha.convert('RGB'), values['amount']).getchannel('R')
        result.putalpha(alpha)
    return Image.blend(image, result, values['mix']) if values['mix'] < 1 else result


def render_stack(frame, entries, progress, *, previous=None, size=None):
    result = frame
    for entry in entries:
        preset = CATALOG.get(entry.get('id'))
        if preset and preset.kind == 'effect' and entry.get('enabled', True):
            result = render_effect(preset.id, result, progress, entry.get('params'), keyframes=entry.get('keyframes'), previous=previous, size=size)
    return result


def _wipe_field(name, xpos, ypos, amount):
    dx, dy = xpos-.5, ypos-.5
    angle = np.arctan2(dy, dx); radius = np.hypot(dx, dy)
    if name == 'linear_wipe': return xpos*.88+ypos*.12
    if name == 'clock_wipe': return ((angle/math.tau)+.25)%1
    if name == 'radial_wipe': return radius*math.sqrt(2)
    if name == 'star_wipe': return radius*(1+.45*np.sin(5*angle))
    if name == 'neon_wipe': return xpos*.76+ypos*.24
    if name == 'soft_wipe': return xpos + np.sin(ypos*5)*.11*amount
    if name == 'panel_wipe': return (np.floor(xpos*5)+(ypos if amount>.5 else 1-ypos))/5
    if name == 'plateau_wipe': return (xpos+.38*np.abs(dy))*.85
    if name == 'stretch_wipe': return np.sqrt(xpos)*(.88+.12*ypos)
    if name == 'louver': return (ypos*7)%1*.78+xpos*.22
    if name == 'slice_wipe': return np.where((ypos*8).astype(int)%2==0,xpos,1-xpos)
    if name == 'wave_wipe': return xpos+.12*np.sin(ypos*15+xpos*3)*amount
    if name == 'page_peel': return (xpos+ypos*.67 + np.sin(xpos*math.pi)*.07)/1.67
    if name == 'frame_wipe': return np.maximum(abs(dx)*2,abs(dy)*2)
    if name == 'mirror_wipe': return abs(dx)*2
    if name == 'shape_dissolve': return np.hypot((xpos*11)%1-.5,(ypos*7)%1-.5)*1.415
    if name == 'shape_flow': return .64*xpos+.36*((np.sin(14*ypos+9*xpos)+1)/2)
    if name == 'stripe': return .6*xpos+.4*((xpos*5+ypos*2)%1)
    raise KeyError(name)


def _move_layer(name, image, incoming, progress, values):
    xpos, ypos = _axes(image.size); array = np.asarray(image)
    extent = progress if not incoming else progress-1
    pulse = math.sin(math.pi*progress); power = values['amount']; angle = math.radians(values['angle'])
    shift = extent*(.55+.45*power); horizontal, vertical = math.cos(angle), math.sin(angle)
    scale, rotation, aspect, offset = 1., 0., 1., (0.,0.)
    if name in ('impact_push','impact_whip','travel_motion','stretch_slide'):
        offset = (extent*horizontal,extent*vertical)
        if name == 'impact_whip':
            offset = (math.copysign(abs(extent)**.7,extent)*horizontal,extent*.22*vertical)
            image = Image.blend(image, ImageChops.offset(image, round(image.width*.08*pulse*power), 0), .48)
        if name == 'travel_motion': offset = (shift*.75*horizontal,shift*(.6+vertical*.4)); scale += .24*pulse
        if name == 'stretch_slide': aspect += .8*pulse*power
    elif name == 'impact_spin': rotation=extent*(1.6+power*2); scale+=pulse*.45
    elif name == 'impact_zoom': scale=math.exp(extent*(.65+power))
    elif name == 'spring_motion': offset=(shift*.25, extent*(.46+power*.2)+pulse*math.sin(progress*13)*.23)
    elif name == 'pop_motion': scale=max(.08,1+extent*(.82+power*.1)+math.sin(progress*11)*pulse*.2)
    elif name == 'shake_transition': offset=(math.sin(progress*51)*pulse*power*.16,math.cos(progress*73)*pulse*power*.085); scale+=.24*pulse
    elif name == 'tween_transition': offset=(shift*.36*horizontal,shift*.25*vertical); rotation=extent*.27; scale+=extent*.34
    elif name == 'pull_motion': scale=math.exp(-abs(extent)*(.85+power*.5))
    elif name == 'film_roll': return _rgb(_sample(array,xpos+.014*np.sin(40*ypos)*pulse,ypos-extent*(1+power*.15),True))
    elif name == 'roll_slide': rotation=extent*(.85+power); offset=(shift*.68,0)
    elif name == 'motion_camera': rotation=extent*.38; scale=math.exp(abs(extent)*(.62+power)); offset=(shift*.42,shift*-.16)
    elif name == 'flip_motion': aspect=max(.045,abs(math.cos(extent*math.pi/2))); offset=(shift*.31,0)
    elif name in ('fold_motion','block_motion','split_slide','spin_3d','spinback_3d','roll_3d'):
        if name == 'fold_motion':
            side = np.where(xpos>.5,1.,-1.); coord = .5+(xpos-.5)/(1-.55*pulse); row=.5+(ypos-.5)*(1+.6*pulse*side*(xpos-.5)*2)
        elif name == 'block_motion':
            side=np.floor(xpos*6); coord=xpos; row=ypos+extent*np.sin(side*2.4+.7)*(.6+.3*power)
        elif name == 'split_slide': coord=xpos + np.where(ypos>.5,1.,-1.)*shift*.75; row=ypos
        elif name == 'spin_3d': coord=.5+(xpos-.5)/(1-.65*pulse); row=.5+(ypos-.5)*(1+(xpos-.5)*extent*1.4)
        elif name == 'spinback_3d': coord=.5-(.5-xpos)*np.cos(extent*2.7)+extent*.35; row=.5+(ypos-.5)*(1+(xpos-.5)*extent*1.9)
        else: coord=xpos+(ypos-.5)*extent*.26; row=ypos+np.sin(ypos*math.pi)*extent*(.2+.5*power)
        pixels=_sample(array,coord,row,True).copy()
        if name in ('fold_motion','spin_3d','roll_3d'):
            shade=np.clip(1-.32*pulse*(xpos if name!='roll_3d' else 1-ypos),0,1)
            pixels[...,:3]=_bytes(pixels[...,:3]*shade[...,None])
        return _rgb(pixels)
    else: raise KeyError(name)
    if name not in ('impact_push','travel_motion','impact_whip','stretch_slide','tween_transition'):
        offset = (offset[0]+.09*extent*math.sin(angle),offset[1]+.05*extent*math.sin(angle))
    transformed = _affine(image,scale,rotation,offset,aspect)
    if not incoming:
        return Image.alpha_composite(image, transformed)
    return transformed


def _optical_layer(name, image, incoming, progress, values):
    width,height=image.size; xpos,ypos=_axes(image.size)
    power, soft=values['amount'],values['softness']; pulse=math.sin(math.pi*progress)*power
    rgb=image.convert('RGB'); array=np.asarray(rgb, np.float32); light=np.asarray(rgb.convert('L'),np.float32)/255
    mask = progress; result = None
    if name == 'impact_dissolve': mask=progress**(1.35-power*.5+soft*.3)
    elif name == 'film_dissolve': mask=math.sin(progress*math.pi/2)**(1.3-soft*.3); result=_rgb(array*(1+pulse*.10))
    elif name == 'blur_dissolve': result=rgb.filter(ImageFilter.GaussianBlur(min(width,height)*pulse*(.04+.06*soft)))
    elif name in ('impact_flash','dip_black','dip_color'):
        color = {'impact_flash':'white','dip_black':'black','dip_color':'#4e275e'}[name]
        result=Image.blend(rgb,Image.new('RGB',image.size,color),min(1.,pulse**(2+soft)*1.6)); mask=progress**1.4
    elif name in ('burn_alpha','burn_white','burn_chroma','luma_fade'):
        field=light if name=='luma_fade' else .50*xpos+.28*ypos+.22*light
        edge=(progress-field)/(.03+soft*.8); mask=np.clip(.5+edge,0,1)
        if name=='burn_alpha':
            alpha=_rgb(np.asarray(image.getchannel('A'))*(1-np.exp(-edge*edge*5)*power))
            image=image.copy(); image.putalpha(alpha)
        elif name!='luma_fade':
            rim=np.exp(-edge*edge*2)[...,None]*power
            result=_rgb(array+rim*(np.array([250,238,203]) if name=='burn_white' else np.array([255,60,-108])))
    elif name in ('light_leaks','rays','light_sweep','chroma_leaks','flare'):
        if name=='rays': field=np.maximum(0,np.cos(np.arctan2(ypos+.12,xpos-.3)*23+progress*6))**4*(1-ypos*.7)
        elif name=='flare': field=np.exp(-((xpos-progress)**2+(ypos-.43)**2)*22)+.25*np.exp(-abs(ypos-.43)*70)
        elif name=='light_sweep': field=np.exp(-((xpos-progress*1.5+.24*ypos)/(.08+soft*.15))**2)
        elif name=='chroma_leaks': field=(1+np.cos((xpos+ypos*.32-progress)*12))*.5
        else: field=np.exp(-((xpos-progress+.19*ypos)/.25)**2)
        tint=(np.stack(np.broadcast_arrays(xpos*170+60,ypos*110+30,200-xpos*160),axis=-1) if name=='chroma_leaks'
              else np.array([255,203,99] if name in ('rays','flare') else [255,101,59]))
        result=_rgb(array + field[...,None]*tint*pulse)
    elif name=='add_dissolve': result=_rgb(array + pulse*(70+50*light[...,None])); mask=progress**.82
    elif name=='glow_transition': result=Image.blend(rgb,ImageChops.screen(rgb,rgb.filter(ImageFilter.GaussianBlur(2+pulse*6))),pulse)
    elif name=='phosphor': result=_rgb(array+light[...,None]*pulse*np.array([20,99,42])*(.65+.35*np.cos(ypos*height*math.pi))[...,None])
    elif name in ('directional_blur','radial_blur','zoom_smear','lens_blur'):
        if name=='lens_blur': result=rgb.filter(ImageFilter.BoxBlur(1+pulse*min(width,height)*.12))
        else:
            pieces=[]
            for step in (-1,-.5,0,.5,1):
                if name=='directional_blur': piece=ImageChops.offset(rgb,round(step*pulse*width*.13),round(step*pulse*height*.027))
                elif name=='radial_blur': piece=_affine(rgb,1+.09*pulse,step*pulse*.19)
                else: piece=_affine(rgb,1+abs(step)*pulse*.48)
                pieces.append(np.asarray(piece,np.float32))
            result=_rgb(sum(pieces)/len(pieces))
    elif name=='solar_transition': result=Image.blend(rgb,ImageOps.solarize(rgb,round(225-pulse*150)),pulse)
    else: raise KeyError(name)
    if result is not None: result.putalpha(image.getchannel('A')); image=result
    return image,mask


def transition_layer(name, frame, incoming, progress, params=None, keyframes=None):
    preset=CATALOG[name]
    if preset.kind!='transition': raise ValueError(name)
    image=frame.convert('RGBA'); width,height=image.size
    progress=min(1.,max(0.,progress))
    if progress in (0.,1.):
        return image if incoming == bool(progress) else Image.new('RGBA',image.size)
    values=sample_parameters(preset,params,keyframes,progress); amount=values['amount']
    xpos,ypos=_axes(image.size); pulse=math.sin(progress*math.pi)*amount
    mask=progress
    if preset.family=='move':
        image=_move_layer(name,image,incoming,progress,values)
        if name in ('impact_push','travel_motion','stretch_slide','impact_whip'): mask=min(1.,progress*7)
    elif preset.family=='optical':
        image,mask=_optical_layer(name,image,incoming,progress,values)
    elif preset.family=='wipe':
        field=_wipe_field(name,xpos,ypos,amount)
        edge=(progress-field)/(.004+values['softness']*(.4+.6*amount)); mask=np.clip(.5+edge,0,1)
        if name in ('page_peel','neon_wipe','stripe'):
            rim=np.exp(-edge**2*3)*pulse
            pixels=np.array(image); pixels[...,:3]=_bytes(pixels[...,:3]+rim[...,None]*np.array([200,135,245])); image=_rgb(pixels)
    elif preset.family=='break':
        seed=values['seed']; source=image.convert('RGB'); noise=np.random.default_rng(seed+int(progress*27))
        if name in ('impact_glitch','vhs_damage','impact_chaos'):
            selected={'impact_glitch':'jlitch','vhs_damage':'vhs','impact_chaos':'datamosh'}[name]
            result=_signal(selected,source,dict(amount=pulse,seed=seed),progress,None)
            if name=='impact_chaos': result=_affine(result,1+pulse*.24,math.sin(progress*39)*pulse*.18)
        elif name=='pixel_transition':
            side=max(2,round(pulse*min(width,height)*.12)); result=source.resize((max(1,width//side),max(1,height//side)),Image.Resampling.BOX).resize(image.size,Image.Resampling.NEAREST)
        elif name=='tv_power':
            result=_affine(source,max(.032,1-pulse**2),aspect=1/max(.032,1-pulse**2)); mask=progress**2
        elif name=='liquid': result=_rgb(_sample(np.asarray(source),xpos+pulse*.14*np.sin(ypos*14+progress*18),ypos+pulse*.08*np.sin(xpos*17+seed)))
        elif name=='glass':
            cx=np.floor(xpos*13); cy=np.floor(ypos*9); result=_rgb(_sample(np.asarray(source),xpos+pulse*.065*np.sin(cx*5+cy+seed),ypos+pulse*.07*np.cos(cy*6+cx)))
        elif name=='grunge': result=_rgb(np.asarray(source)+pulse*(noise.normal(0,20,(height,width,1))+(noise.random((1,width,1))>.95)*120))
        elif name=='flicker': result=ImageEnhance.Brightness(source).enhance(1+pulse*(.45+math.cos(progress*49+seed)*.8))
        elif name=='kaleido_transition': result=_lens('mirror_tiles',source,pulse)
        else: raise KeyError(name)
        result.putalpha(image.getchannel('A')); image=result
    else: raise KeyError(name)
    if incoming:
        alpha=np.asarray(image.getchannel('A'),np.float32)*mask
        image=image.copy(); image.putalpha(_rgb(alpha))
    return image


def render_transition(name, outgoing, incoming, progress, params=None, *, keyframes=None):
    if incoming.size!=outgoing.size: incoming=ImageOps.fit(incoming,outgoing.size)
    base=transition_layer(name,outgoing,False,progress,params,keyframes)
    return Image.alpha_composite(base, transition_layer(name,incoming,True,progress,params,keyframes))


def from_qimage(frame):
    from PySide6.QtGui import QImage
    rgba=frame.convertToFormat(QImage.Format.Format_RGBA8888)
    image = Image.frombuffer('RGBA', (rgba.width(), rgba.height()), rgba.constBits(),
                             'raw', 'RGBA', rgba.bytesPerLine(), 1)
    image._qt_owner = rgba
    return image


def to_qimage(image):
    from PySide6.QtGui import QImage
    rgba=image.convert('RGBA')
    return QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width*4, QImage.Format.Format_RGBA8888).copy()


def known_seams(records):
    return {row['id']: row['look'] for row in records if row.get('media') == 'video'
            and row.get('edge') == 'seam' and isinstance(row.get('look'), dict)
            and (preset := CATALOG.get(row['look'].get('id'))) and preset.kind == 'transition'}


def stage_effects(effects, bounds, envelopes, seams, milliseconds, *, source='', source_ms=0, fps=0, transform=None):
    """One immutable sample shared by the playback worker and the export clock."""
    from ..timeline.studio_transitions import transition_effect
    stack = [entry for entry in effects.get('fxStack', ()) if isinstance(entry, dict)
             and entry.get('enabled', True) and entry.get('id') in CATALOG]
    adjustment = effects.get('fxLayer') == 'adjustment'
    active = next((env for env in envelopes if env.get('transition_id') in seams
                   and env['start_ms'] <= milliseconds < env['end_ms']), None)
    if not (stack or active or adjustment):
        return None
    fx = transition_effect([env for env in envelopes if env is not active], milliseconds)
    start, end = bounds
    stage = dict(stack=stack, adjustment=adjustment, transform=transform or {},
                 phase=float(np.clip((milliseconds-start)/max(1,end-start),0,1)))
    if adjustment and any(effects.get(k) for k in ('colorGradeV1','colorShadersV1','colorOfxFiltersV1')):
        stage.update(color_effects=effects, color_local_ms=max(0,milliseconds-start))
    if adjustment and effects.get('object_masks'):
        stage.update(mask_records=effects['object_masks'], mask_source_ms=source_ms)
    if active:
        stage.update(look=seams[active['transition_id']], incoming=active['role']=='in',
                     progress=float((milliseconds-active['start_ms'])/(active['end_ms']-active['start_ms'])))
    if not adjustment and source and not effects.get('redactions') and not (effects.get('chromaKey') or {}).get('enabled'):
        locator = (str(source), int(source_ms), float(fps or 0))
        if any(entry['id']=='datamosh' for entry in stack):
            stage['history'] = locator
        if _portrait_stack(stack):
            stage['portrait_source'] = locator
    fx['catalog'] = stage
    return fx


def _edge_hole(alpha):
    return any(edge.min() < 255 for edge in (alpha[:, -1], alpha[:, 0], alpha[-1], alpha[0]))


def _rgb_display(frame, stream, size):
    from .video_decode_worker import display_bgra
    rgb = frame.reformat(format='rgb24', threads=1)
    return display_bgra(rgb, float(stream.sample_aspect_ratio or 1), size, copy=False)


def _recover_opaque_edge(result, decoder):
    (width, height, pixels), receipt = result
    if receipt.get('source_opaque') and _edge_hole(np.frombuffer(pixels, np.uint8).reshape(height,width,4)[:,:,3]):
        corrected = _rgb_display(decoder.current, decoder.stream, (width, height))
        if corrected[:2] == (width, height):
            return corrected, receipt
    return result


@lru_cache(maxsize=2)
def _source_picture(path, milliseconds, fps, size, preceding):
    import av
    from fractions import Fraction
    if not path or (preceding and milliseconds <= 0):
        return None
    try:
        with av.open(path) as container:
            stream = container.streams.video[0]
            origin = int(stream.start_time or 0)
            target = Fraction(milliseconds, 1000)
            if preceding:
                target -= 1 / Fraction(str(fps or stream.average_rate or 30))
            wanted = origin + max(0, int(target / stream.time_base))
            container.seek(wanted, stream=stream)
            previous = None
            for frame in container.decode(stream):
                if frame.pts is None:
                    continue
                if frame.pts > wanted and previous is not None:
                    break
                previous = frame
                if frame.pts >= wanted:
                    break
            if previous is None:
                return None
            if preceding:
                return previous.to_image().resize(size)
            if previous.format.has_palette or any(part.is_alpha for part in previous.format.components):
                return None
            width, height, bgra = _rgb_display(previous, stream, size)
            return Image.frombytes('RGBA', size, bytes(bgra), 'raw', 'BGRA') if (width, height) == size else None
    except (OSError, ValueError, IndexError, ZeroDivisionError):
        return None


def paint_source(painter, size, image, local, matrix, stage):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform
    from .video_compositor import layer_geometry
    if stage['adjustment']:
        image = painter.device().copy()
        local, matrix = QRectF(0, 0, *size), QTransform()
    frame = from_qimage(image)
    if 'portrait_source' in stage:
        alpha = np.asarray(frame.getchannel('A'))
        if _edge_hole(alpha):
            recovered = _source_picture(*stage['portrait_source'], frame.size, False)
            if recovered is not None:
                mask = Image.new('L', frame.size)
                border = min(16, frame.width, frame.height)
                for edge, box in ((alpha[:,0], (0,0,border,frame.height)),
                                  (alpha[:,-1], (frame.width-border,0,frame.width,frame.height)),
                                  (alpha[0], (0,0,frame.width,border)),
                                  (alpha[-1], (0,frame.height-border,frame.width,frame.height))):
                    if edge.min() < 255:
                        mask.paste(255, box)
                frame = Image.composite(recovered, frame, mask)
    canvas = size
    if aspect := stage.get('portrait_aspect'):
        if stage['adjustment'] and frame.width > frame.height * aspect:
            crop_width = max(1, round(frame.height * aspect))
            left = (frame.width - crop_width) // 2
            frame = frame.crop((left, 0, left + crop_width, frame.height))
        if stage.get('preview_wide'):
            width = min(size[0], max(1, round(size[1] * 16 / 9)))
            canvas = width, max(1, round(width * 9 / 16))
    history = _source_picture(*stage['history'], frame.size, True) if 'history' in stage else None
    result = render_stack(frame, stage['stack'], stage['phase'], previous=history, size=canvas)
    if result.size != frame.size:
        local, matrix = layer_geometry(*size, {'transform':stage['transform']}, *result.size)
    look = stage.get('look')
    if look:
        result = transition_layer(look['id'], result, stage['incoming'], stage['progress'],
                                  look.get('params'), look.get('keyframes'))
    processed = to_qimage(result)
    if stage.get('color_effects'):
        from .color_grading_engine import color_image
        processed = color_image(processed, stage['color_effects'], stage['color_local_ms'])
    if stage.get('mask_records'):
        from .masked_picture import adjustment_result
        processed = adjustment_result(image, processed, stage['mask_records'], stage['mask_source_ms'])
        local, matrix = QRectF(0, 0, *size), QTransform()
    return processed, local, matrix


def decorate_preview(page, layers, milliseconds):
    if not layers:
        return layers
    from .playback_plan import playback_plan
    plan = playback_plan(page.project)
    if not hasattr(plan, '_catalog_index'):
        plan._catalog_index = (known_seams(page.project.studio_state.get('clip_transitions', ())),
            {(track.id, clip.id): clip for track in page.project.video_tracks for clip in track.clips})
    seams, clips = plan._catalog_index
    for layer in layers:
        # The primary salvage layer of an old project without a media graph carries no effects
        # (2026-12-03: such projects failed to open at 建立时间轴 with KeyError 'effects').
        effects = layer.get('effects') or {}
        if not seams and not effects.get('fxStack') and effects.get('fxLayer') != 'adjustment':
            continue
        if (layer.get('track_id'), layer.get('clip_id')) not in clips:
            continue
        key = layer['track_id'], layer['clip_id']
        clip = clips[key]
        transform = dict(vars(clip.transform))
        transform.update(page._video_transform_preview_overrides.get(clip.id, {}))
        fx = stage_effects(effects, (clip.timeline_in_ms,clip.timeline_out_ms),
            plan.windows.get(key, {}).get('envelopes', ()), seams, milliseconds, source=layer['source_path'],
            source_ms=layer['source_ms'], fps=layer['fps'], transform=transform)
        if fx:
            media = page.project.media
            if 0 < media.width < media.height and _portrait_stack(fx['catalog']['stack']):
                fx['catalog'].update(portrait_aspect=media.width/media.height, preview_wide=True)
            layer.update(transition_active=True, transition_fx=fx)
            layer['transform']['opacity'] = transform.get('opacity',1.) * fx['opacity']
    return layers


def needs_fx_graph(graph):
    return bool(graph and (known_seams(graph.get('clip_transitions', ())) or any(
        (effects := clip.get('effects') or {}).get('fxLayer') == 'adjustment' or effects.get('fxStack')
        for track in graph.get('video_tracks', ()) if track.get('enabled', True)
        for clip in track.get('clips', ()) if clip.get('enabled', True))))
