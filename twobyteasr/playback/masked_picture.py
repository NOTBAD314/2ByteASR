"""Composite mask ROIs in source pixels for both monitor and export."""
from dataclasses import replace

import numpy as np
from PIL import Image
from PySide6.QtGui import QImage

from ..timeline.object_masks import ObjectMask, _clean_edge, region_patch, spatial_patch


def _scaled(mask, ratio):
    """The mask with its lengths in pixels as they are on a canvas ``ratio`` times the size of the one they were set on."""
    if ratio == 1 or not (mask.feather or mask.expand):
        return mask
    return replace(mask, feather=mask.feather*ratio, expand=round(mask.expand*ratio))


def adjustment_masks(records, ratio=1.):
    from threading import current_thread
    # Editing replaces this list. Keep parsed trajectories per render thread.
    thread = current_thread()
    previous = getattr(thread, '_adjustment_mask_records', None)
    if previous is None or previous[0] is not records or previous[2] != ratio:
        masks = tuple(_scaled(ObjectMask.from_dict(r), ratio) for r in records if r.get('use') in ('adjust','blur','mosaic'))
        previous = thread._adjustment_mask_records = records, masks, ratio
    return previous[1]


def adjustment_result(original, processed, records, stamp, frame_height=None):
    """Clip the processed canvas in adjustment source time. Multiple regions form a union.

    A feather is in pixels of the finished film. The monitor draws smaller: it gives the film's ``frame_height``, and
    the edge is as soft there as in the export, which draws at full size and gives none.
    """
    masks = adjustment_masks(records, original.height()/frame_height if frame_height else 1.)
    if not masks:
        return processed
    size = (original.width(), original.height())
    original = original.convertToFormat(QImage.Format_RGBA8888)
    processed = processed.scaled(*size).convertToFormat(QImage.Format_RGBA8888)
    def picture(im):
        return Image.frombuffer('RGBA', size, im.constBits(), 'raw', 'RGBA', im.bytesPerLine(), 1)
    base, graded = picture(original).copy(), picture(processed)
    coverage = np.zeros(size[::-1], np.uint8)
    for mask in masks:
        if mask.use == 'adjust' and mask.active_at(stamp):
            np.maximum(coverage, mask.alpha(stamp, size), out=coverage)
    base.paste(graded, mask=Image.fromarray(coverage))
    # Spatial masks read the graded canvas and keep their own feather/strength.
    for mask in masks:
        if mask.use != 'adjust' and mask.active_at(stamp):
            (x,y,r,b), patch = region_patch(graded, mask, stamp)
            if patch is not None:
                patch_alpha = patch.getchannel('A')
                patch.putalpha(graded.crop((x,y,r,b)).getchannel('A'))
                base.paste(patch, (x,y), patch_alpha)
    return QImage(base.tobytes(), *size, size[0]*4, QImage.Format_RGBA8888).copy()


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
