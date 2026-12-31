"""Measure six-second transparent caption samples in a shared frame of reference.

The two-zone masks assume the atelier's typography guides. A mixed-in title
outside those guides needs separate glyph evidence. Pixel measurements do not
establish the meaning of a drawing or the quality of its art direction.
"""
from __future__ import annotations

from io import BytesIO
import math
from statistics import median

from PIL import Image


def _load(data):
    import numpy as np
    with Image.open(BytesIO(data)) as im:
        if (im.format != 'PNG' or 'A' not in im.getbands() or min(im.size)<80
                or im.width*im.height > 16_777_216):
            raise ValueError('invalid transparent sample')
        size = im.size
        # The same angular scale and neighbourhood test for all input sizes.
        im = im.convert('RGBA')
        if im.width > 1280 or im.height > 720:
            # Match the reference sampler before quantizing thin rotating
            # lines. A direct 3:1 reduction and a 1.5:1 then 2:1 reduction
            # can move the registration box by a pixel and inflate motion.
            im = im.resize((1280,720),Image.Resampling.BOX)
        im = im.resize((640,360),Image.Resampling.BOX)
        return size,np.asarray(im)


def _areas(image,layout):
    import numpy as np
    if layout=='bridge':
        # The 390u gap shares its vertical band with the two words.
        structure = image[140:317,256:384]
        lettering = np.concatenate((image[238:291,:256],image[238:291,384:]),axis=1)
        anchor = image[222:303,280:360]
    else:
        # Keep the main lettering and any translation below the measuring box.
        end = 236 if layout=='halo' else 237
        structure = image[42:end,64:576]
        lettering = image[242:289]
        anchor = image[end-68:end,279:361]
    return structure,lettering,anchor


def _ink(alpha,threshold=176):
    """Exclude low-opacity glows and isolated bright specks without tracing paths."""
    import numpy as np
    hit = alpha >= threshold
    h,w = hit.shape
    padded = np.pad(hit.astype('uint8'),1)
    count = sum(padded[y:y+h,x:x+w] for y in range(3) for x in range(3))
    return hit & (count>=4)


def _contrast(letters):
    import numpy as np
    pixels = letters[_ink(letters[:,:,3])]
    if not len(pixels):
        return 0.,0.
    values = pixels.astype('float32')/255
    scores=[]
    for ground in (.08,.92):
        rgb = values[:,:3]*values[:,3:]+ground*(1-values[:,3:])
        lum = np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4) @ np.array([.2126,.7152,.0722],'float32')
        base = ((ground+.055)/1.055)**2.4
        contrast = (np.maximum(lum,base)+.05)/(np.minimum(lum,base)+.05)
        scores.append(float((contrast>=3).mean()))
    return scores


def _shape(frame):
    """Normalize translation, global zoom and opacity before comparing local detail."""
    import numpy as np
    alpha = frame[:,:,3]
    peak = float(alpha.max())
    if peak < 44:
        return None
    mask = _ink(alpha,max(40,peak*.67))
    if int(mask.sum())<24:
        return None
    # Ignore the most distant 1% of ink so flying dots cannot resize the motif.
    ys,xs = np.nonzero(mask)
    def extent(v):
        a,b=np.quantile(v,(.01,.99))
        return slice(int(a),int(b)+1)
    y,x=extent(ys),extent(xs)
    roi=frame[y,x].copy()
    roi[:,:,3]=np.where(mask[y,x],alpha[y,x].astype('float32')*(255./peak),0).clip(0,255)
    scaled=Image.fromarray(roi).resize((112,96),Image.Resampling.BILINEAR)
    data=np.asarray(scaled).astype('float32')
    data[:,:,:3]*=data[:,:,3:]/255
    return data


def _delta(a,b):
    import numpy as np
    if a is None or b is None:
        return 0.
    mask=(a[:,:,3]>80)|(b[:,:,3]>80)
    change=np.abs(a-b).max(axis=2)
    # Only substantial transitions over occupied regions count. A single
    # spark, channel noise or tiny antialiasing variations add no credit.
    moving=mask & (change>42)
    if moving.sum()<14:
        return 0.
    return round(float(np.minimum(change[moving]/160,1.).sum()/max(1,mask.sum())),5)


def _baseline_area(value):
    if isinstance(value,dict):
        value=value.get('metrics',value)
        if not isinstance(value,dict) or value.get('layout','bridge')!='bridge':
            return None
        value=value.get('structure_area')
    return float(value) if type(value) in (float,int) and math.isfinite(value) and value>0 else None


def measure(frames,layout,*,baseline=None):
    """Return normalized frame-area fractions and diagnostic scores, never artistic approval.

    Supply a bridge reference (result, metrics or normalized area) only when
    comparing a mechanical centrepiece. Its ratio never affects the score.
    A score of zero on invalid
    input is an absence of evidence, not an automatic redesign request.
    """
    errors,warnings,metrics=[],[],dict(layout=layout)
    result=dict(metrics=metrics,errors=errors,warnings=warnings,motion_score=0)
    if layout not in ('bridge','crown','halo'):
        errors.append('未知构图，无法分开测量主体和文字。')
        return result
    samples={}
    size=None
    try:
        for timestamp,png in frames:
            stamp=float(timestamp)
            if not math.isfinite(stamp) or not 0<=stamp<=6 or stamp in samples:
                raise ValueError('sample time')
            dimensions,frame=_load(png)
            if size and dimensions!=size:
                raise ValueError('mixed sizes')
            size=dimensions
            samples[stamp]=frame
    except (TypeError,ValueError,OSError,SyntaxError,Image.DecompressionBombError):
        errors.append('透明帧缺失、损坏或时间与尺寸不一致。')
        return result
    times=sorted(samples)
    hold = [t for t in times if 1.7<=t<=4.9]
    if (len(hold)<3 or not times or times[0]>.001 or times[-1]<5.95
            or sum(0<t<1.7 for t in times)<2 or sum(4.9<t<5.95 for t in times)<2):
        errors.append('缺少入场、阅读、退场或清场帧，无法完成复核。')
        return result
    metrics.update(viewport=list(size),seconds=times,analysis_size=[640,360],
                   first_alpha=int(samples[times[0]][:,:,3].max()),
                   last_alpha=int(samples[times[-1]][:,:,3].max()))
    if max(metrics['first_alpha'],metrics['last_alpha'])>0:
        errors.append('首帧或末帧仍有残留像素。')
    body,anchor,text,contrast,poses=[],[],[],[],[]
    for t in times:
        rig,title,center=_areas(samples[t],layout)
        poses.append(_shape(rig))
        if t in hold:
            body.append(int(_ink(rig[:,:,3]).sum()))
            anchor.append(float(_ink(center[:,:,3]).mean()))
            text.append(int(_ink(title[:,:,3]).sum()))
            contrast.append(_contrast(title))
    area=median(body)/(640*360)
    ratio=_baseline_area(baseline) if layout=='bridge' else None
    metrics.update(structure_area=round(area,8),structure_pixels_1080=round(median(body)*9),
                   structure_samples=body,anchor_density=round(median(anchor),5),
                   title_area=round(median(text)/(640*360),8),
                   structure_to_title=round(median(body)/max(1,median(text)),4),
                   contrast={k:round(median(x[i] for x in contrast),4) for i,k in enumerate(('dark','light'))})
    if baseline is not None and layout=='bridge':
        if ratio is None:
            warnings.append('机械构图基准缺少有效主体面积。')
        else:
            metrics['baseline_ratio']=round(area/ratio,5)
    if max(body)<24:
        warnings.append('字的上方没有看到清楚的图形，图形可能很淡或在字后面。')
    elif min(body)<.35*median(body):
        warnings.append('阅读段有主体显著缩小或消失的采样点。')
    if median(text)<24:
        warnings.append('标题区域有效笔画过少，请检查字图关系。')
    elif min(metrics['contrast'].values())<.10:
        warnings.append('文字在亮底或暗底上的有效对比偏弱。')
    changes=[_delta(a,b) for a,b in zip(poses,poses[1:])]
    entry=changes[:times.index(hold[0])]
    sustain=changes[times.index(hold[0]):times.index(hold[-1])]
    exit_changes=changes[times.index(hold[-1]):]
    def ends(values):
        return round(sum(sorted(values,reverse=True)[:2])/2,5)
    attack,local,release=ends(entry),round(median(sustain),5),ends(exit_changes)
    metrics.update(entry=attack,hold_local=local,exit=release,changes=changes)
    score=round(25*min(1.,attack/.32)+50*min(1.,local/.26)+25*min(1.,release/.32))
    if max(changes)<.008:
        warnings.append('主体仅有整体移动、淡变或噪点，未检测到局部动作。')
        score=min(score,49)
    if local<.035:
        warnings.append('停留期未检出持续的局部动作。')
        score=min(score,54)
    if min(attack,release)<.045:
        warnings.append('入场或退场缺少可区分的结构变化。')
        score=min(score,65)
    if errors:
        score=min(score,49)
    result['motion_score']=score
    return result
