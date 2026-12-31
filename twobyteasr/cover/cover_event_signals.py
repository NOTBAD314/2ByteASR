"""Small, local measurements on decoded thumbnails, without expression or speaker inference."""
from __future__ import annotations

import numpy as np
from PIL import Image


def _luma(image):
    small = image.convert("L").resize((96, 54), Image.Resampling.BILINEAR)
    return np.asarray(small, dtype=np.float32)


def _delta(a, b):
    return float(np.mean(np.abs(a-b)))


def _unstable(previous, current, following):
    """Discard a held image, a cut, a flash or a strong linear fade through this sample."""
    neighbors = [n for n in (previous, following) if n is not None]
    if not neighbors:
        return True
    changes = [_delta(n, current) for n in neighbors]
    if min(changes) < .55 or max(changes) > 43:
        return True
    if len(neighbors)==2:
        outer = _delta(previous, following)
        blend = _delta(current, (previous+following)*.5)
        if outer > 9 and blend < outer*.18:
            return True
        # Abrupt change on just one side of the frame.
        if max(changes)>19 and max(changes)>min(changes)*4.5:
            return True
    return False


def measure(previous, image, following, sharpness):
    gray = _luma(image)
    mean = float(gray.mean())
    clipped = float(((gray<12) | (gray>244)).mean())
    if not 24<mean<233 or gray.std()<10 or clipped>.72 or sharpness<10:
        return None
    if _unstable(_luma(previous) if previous is not None else None, gray,
                 _luma(following) if following is not None else None):
        return None
    hist = np.histogram(gray, bins=32, range=(0,256))[0]
    freq = hist[hist>0]/gray.size
    detail = float(-(freq*np.log2(freq)).sum()/5)
    exposure = max(0., 1.-abs(mean-130)/130)*(1.-clipped)
    # Prefer a low-detail rectangle large enough for a two-line title, away from the border.
    areas = {"左上":gray[4:23,5:45], "右上":gray[4:23,51:91],
             "左下":gray[29:48,5:45], "右下":gray[29:48,51:91]}
    space = {label:float(1/(1+area.std()/28+np.mean(np.abs(np.diff(area,axis=1)))/14))
             for label,area in areas.items()}
    side = max(space,key=space.get)
    descriptor = np.asarray(image.convert("RGB").resize((24,14),Image.Resampling.BILINEAR), dtype=np.float32)
    signals = dict(sharpness=float(sharpness), exposure=exposure, detail=detail, space=space[side])
    return signals, side, descriptor


def diverse(options, count):
    """Prefer new events and visually different frames. Do not pad a sparse set."""
    selected = []
    seen = set()
    while len(selected)<count:
        best = None
        for candidate, descriptor in options:
            if candidate.pts in seen:
                continue
            distance = min((_delta(descriptor,d) for _,d in selected),default=255.)
            if distance<9 or any(abs(c.seconds-candidate.seconds)<.45 for c,_ in selected):
                continue
            s = candidate.signals
            priority = (candidate.event not in {c.event for c,_ in selected},
                        candidate.index not in {c.index for c,_ in selected},
                        min(1.,s["sharpness"]/1100)*.24+s["exposure"]*.18+
                        s["detail"]*.18+s["space"]*.2+min(1.,distance/65)*.2)
            if best is None or priority>best[0]:
                best = priority,candidate,descriptor,distance
        if best is None:
            break
        _, candidate, descriptor, distance = best
        candidate.signals["distance"] = distance if selected else None
        selected.append((candidate,descriptor))
        seen.add(candidate.pts)
    return [c for c,_ in selected]
