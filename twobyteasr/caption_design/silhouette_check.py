"""Local, colour-independent inspection of a held atelier still.

Fingerprints are low-resolution coverage, not source artwork or semantic
embeddings. Only compare independently proposed directions for one subject.
"""
from __future__ import annotations

import math
from PIL import Image

from .atelier_metrics import _areas, _ink, _load

_GRID = (32,24)


def _shape(mask):
    """Trim isolated lights, retain proportions and encode coarse ink occupancy."""
    import numpy as np
    y,x=np.nonzero(mask)
    if len(x)<24:
        return {},{}
    x0,x1=np.quantile(x,[.005,.995]).astype(int)
    y0,y1=np.quantile(y,[.005,.995]).astype(int)
    # Compare optical mass to the actual title axis, not the trimmed box centre.
    imbalance = abs(float(x.mean())-(mask.shape[1]-1)*.5) / max(1., (x1-x0+1)*.5)
    tile=mask[y0:y1+1,x0:x1+1]
    h,w=tile.shape
    if min(w,h)<4:
        return {},{}
    grid=Image.fromarray(tile.astype('uint8')*255).resize(_GRID,Image.Resampling.BOX)
    levels=np.rint(np.asarray(grid)/17).astype('uint8')
    # Retain aspect separately; palette and stroke colours never enter this signature.
    fingerprint=dict(version=1,aspect=round(w/h,3),cells=''.join(format(v,'x') for v in levels.flat))
    y,x=np.nonzero(tile)
    u,v=x-(w-1)*.5,y-(h-1)*.5
    angle=((np.arctan2(v,u)+math.pi)*(32/math.pi)).astype(int)%64
    radii=np.zeros(64)
    np.maximum.at(radii,angle,np.hypot(u,v))
    # A round, closed dial shows almost identical radii in every direction.
    radial_cv=float(radii.std()/max(1.,radii.mean()))
    # Pointed fins can interrupt a nearly circular instrument for only a
    # few degrees. A low global deviation alone would reject that case.
    projection=float(radii.max()/max(1.,np.median(radii)))
    center=tile[:,round(.38*w):round(.62*w)]
    middle=tile[round(.27*h):round(.73*h)]
    middle_ink=middle[:,round(.33*w):round(.67*w)]
    left=tile[:,:round(w*.36)]
    right=tile[:,round(w*.64):]
    symmetry=(np.count_nonzero(tile & tile[:,::-1])/len(x))
    return fingerprint,dict(aspect=round(w/h,3),solid=round(float(tile.mean()),4),
        radius_variation=round(radial_cv,4),projection=round(projection,4),center=round(float(center.mean()),4),
        core=round(float(middle_ink.mean()),4),flank=round(float(min(left.mean(),right.mean())),4),
        symmetry=round(symmetry,4),imbalance=round(imbalance,4),width=w,height=h)


def _similarity(a,b):
    import numpy as np
    if not a or not isinstance(b,dict) or b.get('version')!=1:
        return 0.
    cells=b.get('cells')
    if not isinstance(cells,str) or len(cells)!=math.prod(_GRID):
        return 0.
    try:
        aspect=float(b['aspect'])
        if not math.isfinite(aspect) or aspect<=0:
            return 0.
        ratio=min(a['aspect'],aspect)/max(a['aspect'],aspect)
        x=np.fromiter((int(v,16) for v in a['cells']),float)
        y=np.fromiter((int(v,16) for v in cells),float)
    except (TypeError,KeyError,ValueError,OverflowError):
        return 0.
    def cosine(first,second):
        return float(first@second)/max(1.,float(np.linalg.norm(first)*np.linalg.norm(second)))
    def coarse(vector):
        return vector.reshape(6,4,8,4).mean(axis=(1,3)).ravel()
    # Compare both the outer masses and fine voids. Minor ornament swaps
    # must not disguise the same large-scale structure.
    return (.65*cosine(coarse(x),coarse(y))+.35*cosine(x,y))*math.sqrt(ratio)


def inspect_frame(png, layers, layout, *, peers=()):
    """``flags`` stop a design: the picture is empty, or the words are not there. ``notes`` are only said.

    Genre, amount of ink, a round outline, a large plain surface and likeness to an earlier draft are the author's
    business; they are measured for the reader and never send a paid drawing back."""
    flags,issues,notes,metrics=[],[],[],{}
    out=dict(flags=flags,issues=issues,notes=notes,metrics=metrics,fingerprint={})

    def reject(flag,issue):
        if flag not in flags:
            flags.append(flag)
        issues.append(issue)

    try:
        size,image=_load(png)
    except (TypeError,OSError,ValueError,SyntaxError,Image.DecompressionBombError):
        reject('blank','没有画出有效的透明画面。')
        return out
    shape,title,_=_areas(image,layout)
    mask=_ink(shape[:,:,3],96)
    letters=_ink(title[:,:,3],160)
    fingerprint,stats=_shape(mask)
    out['fingerprint']=fingerprint
    metrics.update(stats,viewport=list(size),structure_pixels=int(mask.sum()),title_pixels=int(letters.sum()))
    if int(_ink(image[:,:,3],96).sum())<24:
        reject('blank','停留时画面是空的。')
        return out
    if metrics['title_pixels']<22:
        reject('unreadable','字该在的位置没有看到清楚的笔画。')
    if not fingerprint:
        notes.append('字的上方没有看到清楚的图形，图形可能很淡或在字后面。')
    if fingerprint:
        similarity=max((_similarity(fingerprint,p) for p in peers),default=0.)
        metrics['nearest']=round(similarity,5)
        if similarity>=.94:
            notes.append('和这个题目之前的一稿轮廓很接近。')
        if stats['solid']>.82 and stats['core']>.85 and int(mask.sum())>2000:
            notes.append('图形是一整块实心的面，缩小后可能只看到色块。')
    return out
