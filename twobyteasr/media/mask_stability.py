"""Protect the last reliable foreground before sending more frames to SAM memory."""
import numpy as np
from PIL import Image

from .mask_alpha_region import AlphaRegion


def region_of(mask):
    if isinstance(mask, AlphaRegion):
        return mask
    box = Image.fromarray(mask).getbbox() or (0, 0, 0, 0)
    x, y, r, b = box
    return AlphaRegion(mask.shape[1::-1], box, mask[y:b, x:r])


def motion(before, after, box):
    """Compare with the last inferred frame, not the last hold (no accumulating drift)."""
    x, y, r, b = box
    if r <= x or b <= y:
        return 1.
    step = max(1, min(r-x, b-y)//64)
    roi = np.s_[max(0,y-4):b+4:step, max(0,x-4):r+4:step]
    delta = np.abs(np.subtract(before[roi], after[roi], dtype=np.int16))
    return np.count_nonzero(delta > 15) / delta.size


def unstable(old, new):
    # Compare only the two occupied tiles. No full-frame mask transfer.
    a, b = old.pixels > 127, new.pixels > 127
    left, right = int(a.sum()), int(b.sum())
    if not left or not .72*left <= right <= 1.35*left:
        return True
    shared = np.count_nonzero(a & (new.at(old.box) > 127))
    return shared < .68*(left + right - shared)


def guarded_batch(engine, images, output_size):
    """Hold quiet prefixes. Reject anomalous low-motion steps and discard their dependent suffix."""
    output = []
    # After a rejected prediction, retry the suffix one frame at a time.
    # This bounds model work to 2*N - 1 frames even for consecutive failures.
    retry = False
    while images:
        seed = engine._stable_seed
        if seed is not None:
            before, mask = seed
            old = region_of(mask)
            # Preserve manual selections on near-identical frames, including disjoint parts.
            while images and motion(before, images[0], old.box) < .002:
                output.append((old, True, 0))
                images = images[1:]
            if not images:
                break
        group = images[:1] if retry else images
        predictions = engine._model_batch(group, output_size=output_size, with_reasons=True)
        for index, (image, result) in enumerate(zip(group, predictions, strict=True)):
            region, present, _ = result
            if not isinstance(region, AlphaRegion):
                engine._stable_seed = None
                output.append(result)
                continue
            if engine._stable_seed is not None:
                before, mask = engine._stable_seed
                old = region_of(mask)
                if (motion(before, image, old.box) < .025 and
                        (not present or unstable(old, region))):
                    # The worker already advanced recurrent state for this batch.
                    # Reset before recomputing the suffix so bad keys cannot leak.
                    engine.seed(before, old.at((0, 0, *old.size)), side=engine._side, light=engine._light)
                    output.append((old, True, 0))
                    retry = True
                    images = images[index+1:]
                    break
            engine._stable_seed = (image, region) if present else None
            output.append(result)
        else:
            images = images[len(group):]
    return output
