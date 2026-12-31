"""Offline review of the six-second v3 proof. Never infer semantic approval from pixels.

All frames share the same camera. A uniform fade or a moving speck must not
qualify as choreographed motion. The typography and ornament probes are tied
to precision_paint.stage's 74% baseline, not to legacy caption placement.
"""
from __future__ import annotations

import io
import math
from statistics import median


def _raster(png):
    import numpy as np
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        if image.format != 'PNG' or 'A' not in image.getbands() or image.width*image.height > 16_777_216:
            raise ValueError('invalid proof')
        size = image.size
        if min(size) < 64:
            raise ValueError('proof too small')
        image.thumbnail((960,540),Image.Resampling.BOX)
        return size, np.asarray(image.convert('RGBA'))


def _contrast(band):
    """Share of firm ink separated from each test ground by at least 3:1.

    A rim and a face may contribute on different grounds. This measures the
    whole title band, so it is a warning, not a per-character legibility test.
    """
    import numpy as np

    def linear(value):
        return np.where(value <= .04045, value/12.92, ((value+.055)/1.055)**2.4)

    ink = band[band[:,:,3] >= 196].astype(np.float32)/255.
    if not len(ink):
        return {'dark':0.,'light':0.}
    result = {}
    for name, value in (('dark',.08),('light',.92)):
        opacity = ink[:,3:]
        lum = linear(ink[:,:3]*opacity + (1-opacity)*value) @ np.array([.2126,.7152,.0722],np.float32)
        ground = linear(value)
        ratio = (np.maximum(lum,ground)+.05)/(np.minimum(lum,ground)+.05)
        result[name] = round(float((ratio >= 3).mean()),5)
    return result


def _changes(left, right, support):
    """Area of visible change, before and after removing a uniform opacity scale."""
    import numpy as np
    a, b = left[:,:,3], right[:,:,3]
    visible = (a > 8) | (b > 8)
    if not visible.any():
        return 0.,0.

    def premul(image):
        values = image[visible].astype(np.float32)
        values[:,:3] *= values[:,3:]/255.
        return values

    x, y = premul(left), premul(right)
    changed = np.max(np.abs(x-y),axis=1) > 16
    # Compare in the dimmer frame's range. At near-zero opacity there is
    # no evidence about shape. Never amplify antialiasing noise to motion.
    if x[:,3].max() < y[:,3].max():
        x,y = y,x
    strength = float(x[:,3] @ y[:,3])/max(1.,float(x[:,3] @ x[:,3]))
    spatial = np.max(np.abs(x*strength-y),axis=1) > 16
    return tuple(round(float(mask.sum())/support,6) for mask in (changed,spatial))


def review_moments(theme, moments):
    """``moments`` of the six-second proof, in seconds, moved into this design's own entrance and exit.

    They were chosen for an entrance of .64 s and an exit of .42 s. A quicker one is over before the first of them and
    has not begun at the last: a crisp .24 s entrance was refused as having no movement at all."""
    from .motion_ownership import phase_windows
    spec = theme.get('motionSpec') or {}
    if spec.get('version') not in (3,4):
        return tuple(moments)
    windows = phase_windows(spec,6000)[2]
    enter = min(.64,windows['build'][1]/1e6)
    leave = min(.42,6-windows['resolve'][0]/1e6)

    def moved(t):
        if t < .64:
            return round(t*enter/.64,3)
        # Before 5.94, each at a time of its own: the last frame of a 24 fps proof has to be the empty one.
        return round(max(t,min(5.9+(t-5.58)*.1,6-(6-t)*leave/.42)),3) if 5.58 < t < 5.92 else t
    return tuple(sorted(moved(t) for t in moments))


def review_precision(theme, frames):
    """Return JSON-safe errors, warnings and measured observations for a v3 proof."""
    report = dict(errors=[],warnings=[],metrics={})
    if (theme.get('motionSpec') or {}).get('version') not in (3,4):
        return report
    import numpy as np
    errors, warnings, metrics = report['errors'], report['warnings'], report['metrics']
    images = {}
    size = None
    try:
        for seconds, png in frames:
            t = float(seconds)
            if not math.isfinite(t) or not 0 <= t <= 6 or t in images:
                raise ValueError('invalid time')
            dimensions, image = _raster(png)
            if size is not None and size != dimensions:
                raise ValueError('inconsistent frame sizes')
            size = dimensions
            images[t] = image
    except (ValueError, TypeError, OSError, SyntaxError):
        errors.append('精绘关键帧缺失、损坏或尺寸与时点不一致，请重新生成预览。')
        return report
    times = sorted(images)
    metrics['samples'] = len(times)
    hold = [t for t in times if 1.7 <= t <= 4.9]
    if len(hold) < 2 or len([t for t in times if t < 1.7]) < 2 or len([t for t in times if t > 4.9]) < 2:
        errors.append('缺少入场、阅读或退场的对照帧，无法检查精绘动作。')
        return report
    metrics['viewport'] = list(size)
    h,w = images[hold[0]].shape[:2]
    area = w*h
    supports = [int((images[t][:,:,3] >= 48).sum()) for t in hold]
    metrics['hold_pixels'] = supports
    if min(supports) < area*.00012:
        errors.append('阅读段主体缺失或闪灭，请检查图层的显示时段。')
    # A soft aura is not a figure. Require visible structure above the
    # title, with room for a low halo or two lines of lettering.
    motifs, letters, contrasts = [], [], []
    bridge = 'mg-bridge' in theme.get('cueHtml','')
    bridge_frames = 0
    for t in hold:
        image = images[t]
        upper = image[round(.18*h):round(.65*h),:,3]
        title = image[round(.685*h):round(.795*h)]
        figure = int((upper >= 160).sum())
        if bridge and figure < area*.00045:
            # webThemeClock joins two words with a 390u gap. It may
            # instead stack a long line, so the layout name alone is not
            # sufficient. Look for both flanks and a tall central mark.
            left, right = round(.39*w), round(.61*w)
            middle = image[round(.61*h):round(.865*h),left:right,3] >= 160
            center_rows = int(middle.any(axis=1).sum())
            flanks = np.concatenate((title[:,:left], title[:,right:]),axis=1)
            if center_rows >= .10*h and (flanks[:,:,3] >= 140).sum() > area*.0002:
                title = flanks
                figure = int(middle.sum())
                bridge_frames += 1
        motifs.append(figure)
        letters.append(int((title[:,:,3] >= 140).sum()))
        contrasts.append(_contrast(title))
    metrics.update(bridge_frames=bridge_frames,motif_pixels=motifs,title_pixels=letters,
                   contrast={k:median(row[k] for row in contrasts) for k in ('light','dark')})
    if max(motifs) < area*.00005:
        warnings.append('字的上方没有看到图形，图形可能在字后面或很淡。')
    elif median(motifs) < area*.00045:
        warnings.append('主体图形的实色部分很少，缩小后请确认轮廓仍能辨认。')
    if min(letters) < area*.00012:
        errors.append('阅读段标题所在区域缺少有效笔画，请检查正文位置与透明度。')
    for key, label in (('dark','暗底'),('light','亮底')):
        if metrics['contrast'][key] < .14:
            warnings.append(label+'上标题区域的对比偏弱，请检查字面和轮廓能否分开。')
    if any(np.any(images[t][[0,-1],:,3]>175) or np.any(images[t][:,[0,-1],3]>175) for t in hold):
        warnings.append('阅读段有图形碰到画布边缘，请检查是否被裁断。')
    changes = [_changes(images[a],images[b],max(1,median(supports))) for a,b in zip(times,times[1:])]
    metrics.update(seconds=times,change=[c[0] for c in changes],spatial=[c[1] for c in changes])
    hold_activity=max(c[1] for c in changes[times.index(hold[0]):times.index(hold[-1])])
    metrics['hold_activity']=hold_activity
    if hold_activity<.004:
        warnings.append('停留段未见持续的局部运动，请检查笔锋、轮廓或小范围明暗变化。')
    if max(metrics['change']) < .008:
        errors.append('整组关键帧几乎没有画面变化，无法确认入场和退场动作。')
    elif max(metrics['spatial']) < .004:
        warnings.append('仅检测到整体透明度变化，未见图形或字形的独立动作。')
    else:
        for name, group in (('入场', changes[:times.index(hold[0])]),('退场',changes[times.index(hold[-1]):])):
            if max(c[1] for c in group) < .008:
                warnings.append(name+'的可见变化较少，请在正常速度下检查是否突然出现或消失。')
    return report
