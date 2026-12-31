"""One decoded image, two fitted views. Normalized input edges, output pixel edges."""
from bisect import bisect_right
from math import isfinite
from PySide6.QtCore import QRectF
from .portrait_layout import fit, View
from ..timeline.object_masks import ObjectMask, Shape, _shape_bounds, eased


def validate(rect):
    if not rect or len(rect)!=4 or not all(isfinite(n) and 0<=n<=1 for n in rect):
        raise ValueError('请在画面内框选主播小窗')
    x,y,r,b=rect
    if r-x<.025 or b-y<.025 or (r-x)*(b-y)>.65:
        raise ValueError('请只框选主播小窗，避免过小或覆盖整个画面')
    return list(rect)


def bind(clip, rect, canvas):
    rect=validate(rect)
    mask=ObjectMask.new(clip.source_in_ms, Shape.box('rect',rect),clip.source_out_ms)
    clip.effects.setdefault('object_masks',[]).append(mask.to_dict())
    clip.effects['dual_view']=dict(mask=mask.id, size=list(canvas), version=1)


def _absent(key):
    # smart_object_mask.absent_shape writes this sentinel while the subject is hidden.
    return key.shape.kind == 'bitmap' and key.shape.crop == (0, 0, 0, 0)


def region(effects, ms):
    key=effects['dual_view']['mask']
    record=next((r for r in effects.get('object_masks',()) if r['id']==key),None)
    if not record:
        raise ValueError('主播蒙版已删除，请重新框选')
    keys=ObjectMask.from_dict(record).keys
    if not keys:
        raise ValueError('主播蒙版没有可用关键帧')
    index=bisect_right(keys,ms,key=lambda k:k.ms)
    left=keys[max(0,index-1)]
    if _absent(left):
        # Hold the camera, not the alpha mask. Only a leading gap can use a future key.
        anchor = next((keys[i] for i in range(index-2, -1, -1) if not _absent(keys[i])), None)
        if anchor is None:
            anchor = next((k for k in keys if not _absent(k)), None)
        if anchor is None:
            raise ValueError('没有可用的主播位置，请重新框选')
        return validate(_shape_bounds(anchor.shape))
    a=_shape_bounds(left.shape)
    if not 0<index<len(keys) or _absent(keys[index]):
        return validate(a)
    right=keys[index]
    t=max(0,min(1,eased((ms-left.ms)/(right.ms-left.ms),left.ease)))
    return validate([x+(y-x)*t for x,y in zip(a,_shape_bounds(right.shape))])


def game_target(frame, size):
    """The complete source rectangle used for painting and source-space editing."""
    w, h = size
    return fit(frame, QRectF(0, 0, w, .36*h))


def parameters(effects, source_size, ms):
    spec=effects['dual_view']
    w,h=spec['size']
    sw,sh=source_size
    x,y,r,b=region(effects,ms)
    frame=QRectF(0,0,sw,sh)
    crop=QRectF(x*sw,y*sh,(r-x)*sw,(b-y)*sh)
    top=game_target(frame, spec['size'])
    bottom=fit(crop,QRectF(0,.64*h,w,.36*h))
    return dict(version=1,size=[w,h],mask=spec['mask'],source_ms=ms,
                views=[dict(role=role,source=s.getRect(),target=d.getRect())
                       for role,s,d in [('game',frame,top),('host',crop,bottom)]])


def render(image,layer,source_ms=None):
    from PySide6.QtGui import QImage,QPainter
    from PySide6.QtCore import Qt
    ms=source_ms if source_ms is not None else layer.get('source_ms',layer.get('source_in_ms',0))
    spec=parameters(layer['effects'],(image.width(),image.height()),ms)
    out=QImage(*spec['size'],QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.black)
    painter=QPainter(out)
    try:
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        for view in spec['views']:
            painter.drawImage(QRectF(*view['target']),image,QRectF(*view['source']))
    finally:
        painter.end()
    return out


def motion_region(images):
    """Optional local motion proposal. Reject global transitions and low confidence."""
    import numpy as np
    from scipy import ndimage
    planes=[np.asarray(a,dtype=np.int16) for a in images]
    changes=[]
    middle = len(planes)//2
    # Only use motion from the shot containing the displayed frame.
    for step, stop in ((-1, 0), (1, len(planes)-1)):
        for i in range(middle, stop, step):
            moving = np.max(np.abs(planes[i]-planes[i+step]), axis=2) > 26
            fraction = moving.mean()
            if fraction >= .35:
                break
            if fraction > .001:
                changes.append(moving)
    if not changes:
        return None
    active=np.sum(changes,axis=0)>=max(1,len(changes)//2)
    labels,_=ndimage.label(ndimage.maximum_filter(active,size=9))
    h,w=active.shape
    # Dilation joins a moving subject's parts. It must not enlarge its bounds past the inset.
    counts = np.bincount(labels[active])
    windows = set()
    for i, (ys, xs) in enumerate(ndimage.find_objects(np.where(active, labels, 0)), 1):
        if counts[i] <= .001*w*h:
            continue
        window = _inset(planes[middle], xs, ys)
        if window:
            windows.add(window)
            if len(windows) > 1:
                return None  # Motion alone cannot choose between two hosts.
    return next(iter(windows), None)


def _inset(pixels, xs, ys):
    import numpy as np
    h, w = pixels.shape[:2]
    right = xs.start + xs.stop > w
    bottom = ys.start + ys.stop > h
    u = w-xs.start if right else xs.stop
    v = h-ys.start if bottom else ys.stop
    if u >= int(.48*w) or v >= int(.54*h):
        return None
    # A moving mouth or hand is often much smaller than the inset. Look for
    # two long, perpendicular picture edges between it and the game.
    if right:
        pixels=pixels[:,::-1]
    if bottom:
        pixels=pixels[::-1]
    pixels=pixels[:int(.54*h),:int(.48*w)]
    vertical=np.max(np.abs(np.diff(pixels,axis=1)),axis=2)>45
    horizontal=np.max(np.abs(np.diff(pixels,axis=0)),axis=2)>45
    best=None
    for i in range(max(u,round(.08*w)),int(.48*w)):
        if vertical[:max(v,8),i-1].mean()<.6:
            continue
        for j in range(max(v,round(.08*h)),int(.54*h)):
            score=min(vertical[:j,i-1].mean(),horizontal[j-1,:i].mean())
            if score>.72 and (best is None or score>best[0]):
                best=(score,i,j)
    if best:
        _,i,j=best
        dx,dy=(i-1)/w,(j-1)/h
        return (1-dx if right else 0.,1-dy if bottom else 0.,
                1. if right else dx,1. if bottom else dy)
    # A bare moving patch may be a HUD, subtitle, or just a moving mouth.
    return None
