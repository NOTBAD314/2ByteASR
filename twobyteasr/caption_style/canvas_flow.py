"""Opt-in Studio layout. Source PTS are local to each clip, never carried across cuts."""
from __future__ import annotations

from dataclasses import asdict
from PySide6.QtCore import QRectF

from .portrait_layout import View, Region, fit, _camera
from ..timeline.object_masks import ObjectMask, _shape_bounds
from ..timeline.video_keyframes import MOTION, sampled_transform

KEY = 'portrait_canvas'
INSET = (.05, .08)


def safe_area(width, height):
    x, y = width*INSET[0], height*INSET[1]
    return QRectF(x, y, width-2*x, height-2*y)


def _source(project, clip):
    asset = next(a for a in project.media_pool if a.asset_id == clip.asset_id)
    meta = asset.video_metadata or {}
    w, h = int(meta.get('width') or 0), int(meta.get('height') or 0)
    if int(meta.get('rotation') or 0) % 180:
        w, h = h, w
    if min(w, h) <= 0:
        raise ValueError('请先读取素材尺寸')
    return QRectF(0, 0, w, h)


def _masks(clip):
    return [ObjectMask.from_dict(r) for r in clip.effects.get('object_masks', ())]


def _box(key, frame):
    a,b,c,d = _shape_bounds(key.shape)
    box = QRectF(a*frame.width(), b*frame.height(), (c-a)*frame.width(), (d-b)*frame.height())
    return frame.intersected(box)


def _keys(mask, start, end):
    from bisect import bisect_left, bisect_right
    start, end = max(start, mask.start_ms), min(end, mask.end_ms)
    if end <= start:
        return ()
    keys = mask.keys
    left = max(0, bisect_right(keys, start, key=lambda k:k.ms)-1)
    right = bisect_left(keys, end-1, key=lambda k:k.ms)+1
    return keys[left:right]


def _track_view(frame, canvas, clip, ms):
    tr = sampled_transform(asdict(clip.transform), clip.effects, ms)
    target = fit(frame, canvas)
    target.setWidth(target.width()*tr['scale_x'])
    target.setHeight(target.height()*tr['scale_y'])
    target.moveCenter(canvas.center())
    target.translate((tr['position_x']-.5)*canvas.width(), (tr['position_y']-.5)*canvas.height())
    return View(frame, target)


def protected_boxes(project, start, end, width, height):
    """Conservative swept bounds, including both keys bracketing each visible interval."""
    canvas = QRectF(0, 0, width, height)
    for track in project.video_tracks:
        if not track.enabled:
            continue
        for clip in track.clips:
            lo, hi = max(start, clip.timeline_in_ms), min(end, clip.timeline_out_ms)
            if not clip.enabled or hi <= lo or not clip.effects.get('object_masks'):
                continue
            frame = _source(project, clip)
            a = clip.source_in_ms + (lo-clip.timeline_in_ms)*clip.playback_rate
            b = clip.source_in_ms + (hi-clip.timeline_in_ms)*clip.playback_rate
            if clip.effects.get('dual_view'):
                # Keep both pictures clear even when the subject changes at a cut.
                yield QRectF(0,0,width,height*.36)
                yield QRectF(0,height*.64,width,height*.36)
                continue
            for mask in _masks(clip):
                keys = _keys(mask,a,b)
                if not keys:
                    continue
                box = QRectF()
                for key in keys:
                    box = box.united(_box(key, frame))
                # Generated pan curves are linear and zoom is constant per shot.
                times = {a,b,*(t for t,*_ in clip.effects.get(MOTION,{}).get('position_x',()) if a<t<b)}
                mapped = QRectF()
                for ms in times:
                    mapped = mapped.united(_track_view(frame,canvas,clip,ms).map(box))
                if mapped.intersects(canvas):
                    yield mapped.intersected(canvas)


def compose(project, mode, *, host=None):
    """Generate standard Studio transforms only on unowned, flat shots."""
    from ..projects.studio_project import VideoTransform
    tracks = sorted((t for t in project.video_tracks if t.enabled and t.clips),key=lambda t:t.z_index)
    canvas = QRectF(0,0,project.media.width,project.media.height)
    if mode == 'split' and len(tracks) != 2:
        raise ValueError('上下分区需要两条可见视频轨，上层为主播')
    if mode == 'dual':
        from .dual_view import validate
        validate(host)
        if len(tracks)!=1 or len({c.asset_id for c in tracks[0].clips if c.enabled})!=1:
            raise ValueError('请选择同一来源的单条视频轨')
    old = project.studio_state.get(KEY, {}).get('generated', {})
    generated = {}
    for track in tracks:
        for clip in track.clips:
            if not clip.enabled:
                continue
            previous = old.get(track.id,{}).get(clip.id)
            if previous:
                if track.locked:
                    raise ValueError(f'{track.name} 已锁定，不能更改画面')
                if previous != [asdict(clip.transform),clip.effects.get(MOTION)]:
                    raise ValueError('构图后已手动编辑画面，请先保留或撤销该编辑')
                clip.transform = VideoTransform()
                clip.effects.pop(MOTION,None)
            if previous and clip.effects.get('dual_view'):
                key=clip.effects.pop('dual_view')['mask']
                # Switching to subject follow hands the confirmed selection and its
                # manual corrections to the camera. Only the split view is released.
                if mode != 'follow':
                    remaining=[r for r in clip.effects.get('object_masks',[]) if r['id']!=key]
                    if remaining:
                        clip.effects['object_masks']=remaining
                    else:
                        clip.effects.pop('object_masks',None)
            masks = _masks(clip)
            if not masks and mode not in ('split','dual'):
                continue
            if (clip.transform != VideoTransform() or clip.effects.get(MOTION)
                    or any(clip.effects.get(k) for k in ('layer3d','crop','camera3d'))):
                raise ValueError(f'{clip.id} 已有自定义画面变换，请先单独处理')
            frame = _source(project, clip)
            base = fit(frame,canvas)
            if mode == 'dual':
                from .dual_view import bind
                bind(clip,host,(project.media.width,project.media.height))
                clip.transform=VideoTransform(fit_mode='stretch')
            elif mode == 'split':
                top = track is tracks[0]
                area = QRectF(0,0 if top else canvas.height()*.6,canvas.width(),canvas.height()*(.6 if top else .4))
                scale = fit(frame,area).width()/base.width()
                clip.transform = VideoTransform(position_y=.30 if top else .80, scale_x=scale,scale_y=scale)
            elif mode == 'follow':
                # Follow the marked subject. Hold zoom throughout a shot. Keep both
                # endpoint envelopes in frame, even during a non-linear mask tween.
                samples = sorted({clip.source_in_ms, clip.source_out_ms-1,
                                  *(k.ms for m in masks for k in m.keys
                                    if clip.source_in_ms <= k.ms < clip.source_out_ms)})
                groups = []
                for i,ms in enumerate(samples):
                    start = samples[max(0,i-1)]
                    end = samples[min(len(samples)-1,i+1)]+1
                    boxes = [_box(k,frame) for m in masks for k in _keys(m,start,end)]
                    groups.append([Region('face',r) for r in boxes if r.isValid()])
                if not all(groups):
                    continue
                crops = [_camera(frame,canvas,rows,None,[]).source for rows in groups]
                span = max(r.width() for r in crops)
                # A widened crop would let native contain geometry draw beyond
                # the desired frame. Preserve the full original in this case.
                if span >= frame.width() or span > frame.height()*canvas.width()/canvas.height()+.01:
                    continue
                scale = canvas.width()/base.width()*frame.width()/span
                if scale > 20:
                    continue
                curve = []
                last = None
                for ms,rows in zip(samples,groups):
                    last = _camera(frame,canvas,rows,last,[]).source
                    curve.append([ms,.5+(frame.center().x()-last.center().x())/span,'linear'])
                if any(abs(p[1]-.5)>4.5 for p in curve):
                    continue
                clip.transform = VideoTransform(scale_x=scale,scale_y=scale)
                clip.effects[MOTION] = {'position_x':curve}
            else:
                continue
            if track.locked:
                raise ValueError(f'{track.name} 已锁定，不能更改画面')
            from copy import deepcopy
            generated.setdefault(track.id,{})[clip.id] = [asdict(clip.transform),deepcopy(clip.effects.get(MOTION))]
    return generated
