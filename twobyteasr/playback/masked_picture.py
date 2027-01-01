"""Composite mask ROIs in source pixels for both monitor and export."""
from dataclasses import replace
from threading import local

import numpy as np
from PIL import Image
from PySide6.QtGui import QImage

from ..timeline.object_masks import ObjectMask, _clean_edge, region_patch, spatial_patch, union_region


_matte = local()


def _scaled(mask, ratio):
    """The mask with its lengths in pixels as they are on a canvas ``ratio`` times the size of the one they were set on."""
    if ratio == 1 or not (mask.feather or mask.expand):
        return mask
    return replace(mask, feather=mask.feather*ratio, expand=round(mask.expand*ratio))


def adjustment_masks(records, ratio=1.):
    # Editing replaces this list. Release the old trajectories and matte
    # together when the clip, its masks or the preview scale changes.
    previous = getattr(_matte, 'parsed', None)
    if previous is None or previous[0] is not records or previous[2] != ratio:
        masks = tuple(_scaled(ObjectMask.from_dict(r), ratio) for r in records if r.get('use') in ('adjust','blur','mosaic'))
        previous = _matte.parsed = records, masks, ratio
        _matte.key = _matte.value = None
    return previous[1]


def _adjustment_union(masks, stamp, size):
    """One cached still and one moving work buffer per rendering thread, never image pixels."""
    if not masks:
        return (0, 0, 0, 0), None, 0
    moments = tuple(mask.moment(stamp) for mask in masks)
    still = all(isinstance(moment, tuple) for moment in moments)
    key = masks, moments, size
    if still and getattr(_matte, 'key', None) == key:
        return _matte.value
    regions = [mask.region_alpha(stamp, size) for mask in masks]
    result = union_region(regions, scratch=None if still else getattr(_matte, 'scratch', None))
    if still:
        _matte.key, _matte.value = key, result
    elif len(regions) > 1 and result[1] is not None:
        _matte.scratch = result[1].base
    return result


def adjustment_result(original, processed, records, stamp, frame_height=None):
    """Clip the processed canvas in adjustment source time. Multiple regions form a union.

    A feather is in pixels of the finished film. The monitor draws smaller: it gives the film's ``frame_height``, and
    the edge is as soft there as in the export, which draws at full size and gives none.
    """
    masks = adjustment_masks(records, original.height()/frame_height if frame_height else 1.)
    if not masks:
        return processed
    active = [mask for mask in masks if mask.active_at(stamp)]
    if not active:
        result = original.convertToFormat(QImage.Format_RGBA8888)
        result.setDevicePixelRatio(1.)
        return result
    size = original.width(), original.height()
    adjustments = tuple(mask for mask in active if mask.use == 'adjust')
    (x, y, r, b), alpha, outside = _adjustment_union(adjustments, stamp, size)
    if processed.size() != original.size():
        processed = processed.scaled(*size)
    original = original.convertToFormat(QImage.Format_RGBA8888)
    processed = processed.convertToFormat(QImage.Format_RGBA8888)

    def picture(im):
        return Image.frombuffer('RGBA', size, im.constBits(), 'raw', 'RGBA', im.bytesPerLine(), 1)

    # Write only to a detached output. Spatial masks always sample the untouched
    # graded picture, even when they overlap one another or an inverted region.
    # convertToFormat already owns a copy when conversion was necessary.
    # bits() detaches a shared source before we write through the array.
    result = processed.copy() if outside else original
    result.setDevicePixelRatio(1.)
    pixels = np.frombuffer(result.bits(), np.uint8).reshape(size[1], -1, 4)[:, :size[0]]
    graded = picture(processed)
    if alpha is not None and alpha.size:
        tile = picture(original).crop((x, y, r, b))
        tile.paste(graded.crop((x, y, r, b)), mask=Image.fromarray(alpha))
        pixels[y:b, x:r] = np.asarray(tile)
    for mask in active:
        if mask.use != 'adjust':
            (x, y, r, b), patch = region_patch(graded, mask, stamp)
            if patch is not None:
                patch_alpha = patch.getchannel('A')
                patch.putalpha(graded.crop((x, y, r, b)).getchannel('A'))
                tile = Image.fromarray(pixels[y:b, x:r])
                tile.paste(patch, mask=patch_alpha)
                pixels[y:b, x:r] = np.asarray(tile)
    return result


def masked_picture(image, masks, stamp, *, owned=False, source_size=None):
    # A selection without a use ('none') leaves the picture as it is.
    active = [mask for mask in masks if mask.use == 'cutout' or mask.use != 'none' and mask.active_at(stamp)]
    if not active:
        return image
    # Detach once: decoder memory and paused source images are shared readers.
    if image.format() == QImage.Format_ARGB32:
        result = image if owned else image.copy()
    else:
        result = image.convertToFormat(QImage.Format_ARGB32)
    pixels = np.frombuffer(result.bits(),np.uint8).reshape(result.height(),result.bytesPerLine()//4,4)[:, :result.width()]
    size = result.width(),result.height()
    if source_size and all(source_size) and tuple(source_size) != size:
        ratio = min(size[0]/source_size[0], size[1]/source_size[1])
        active = [_scaled(m, ratio) for m in active]
    else:
        source_size = size
    for mask in active:
        if mask.use == 'cutout':
            (x,y,r,b),alpha,outside = mask.region_alpha(stamp,size)
            channel = pixels[:,:,3]
            if not outside:
                channel[:y] = channel[b:] = 0
                channel[y:b,:x] = channel[y:b,r:] = 0
            colors = pixels[y:b,x:r,:3]
            cleaned = _clean_edge(colors, alpha)
            if cleaned is not None:
                colors[cleaned[0]] = cleaned[1]
            region = channel[y:b,x:r]
            if region.size and region.min() == 255:
                region[:] = alpha
            else:
                region[:] = (region.astype(np.uint16)*alpha+127)//255
        elif mask.use in ('replace', 'cover', 'grade', 'mosaic', 'blur'):
            (x,y,r,b), alpha, outside = mask.region_alpha(stamp,size)
            if outside:
                full = np.full(size[::-1], outside, np.uint8)
                full[y:b,x:r] = alpha
                x,y,r,b = 0,0,*size
                alpha = full
            if r <= x or b <= y:
                continue
            # PIL blends packed four-channel tiles in C. The view is BGRA
            # throughout; only the three inputs to grayscale need reordering.
            backing = Image.frombuffer('RGBA', size, result.constBits(), 'raw', 'RGBA',
                                       result.bytesPerLine(), 1)
            tile = backing.crop((x,y,r,b))
            if mask.use in ('mosaic', 'blur'):
                # Filter straight color separately. Pillow resamples RGBA in
                # premultiplied space, which changes RGB under varying alpha.
                def crop_color(bounds):
                    return backing.crop(bounds).convert('RGB')
                overlay = spatial_patch(crop_color, size, (x,y,r,b), mask.use, mask.strength, source_size)
                overlay.putalpha(tile.getchannel('A'))
            elif mask.use == 'grade':
                blue, green, red, source_alpha = tile.split()
                gray = Image.merge('RGB', (red,green,blue)).convert('L')
                overlay = Image.merge('RGBA',(gray,gray,gray,source_alpha))
            else:
                rgb = bytes.fromhex(mask.replacement_color[1:]) if mask.use == 'replace' else bytes(3)
                overlay = Image.new('RGBA', tile.size, (*reversed(rgb),255))
                overlay.putalpha(tile.getchannel('A'))
            tile.paste(overlay, mask=Image.fromarray(alpha))
            pixels[y:b,x:r] = np.asarray(tile)
        else:
            bounds,patch = region_patch(pixels[:,:,2::-1],mask,stamp)
            if patch is not None:
                x,y,r,b = bounds
                roi = pixels[y:b,x:r,2::-1]
                base = Image.fromarray(roi)
                base.paste(patch.convert('RGB'),mask=patch.getchannel('A'))
                roi[:] = base
    return result
