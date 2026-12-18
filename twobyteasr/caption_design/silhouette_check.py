"""Local, colour-independent inspection of a held atelier still.

Fingerprints are low-resolution coverage, not source artwork or semantic
embeddings. Only compare independently proposed directions for one subject.
"""
from __future__ import annotations

import math
from collections import Counter
from PIL import Image

from .atelier_metrics import _areas, _ink, _load

_DIGITAL_CONFLICT = {'scroll','filigree','crystal','branch','vault'}
_ORNAMENT_CONFLICT = {'chronograph','visor','ticks','compound'}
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


def _overlap(rows):
    """Count co-located outlines, ignoring all paint properties."""
    groups=Counter()
    for row in rows:
        if not isinstance(row,dict):
            continue
        keys=('kind','x','y','width','r','angle','sweep','d','inner','mirror')
        groups[tuple(str(row.get(k,0)) for k in keys)]+=1
    return max(groups.values(),default=0)


def inspect_frame(png, layers, layout, mode, *, peers=()):
    flags,issues,metrics=[],[],{}
    out=dict(flags=flags,issues=issues,metrics=metrics,fingerprint={})

    def reject(flag,issue):
        if flag not in flags:
            flags.append(flag)
        if issue not in issues:
            issues.append(issue)

    rows=[r for r in (layers or ()) if isinstance(r,dict)]
    kinds=[str(r.get('kind','')) for r in rows]
    digital=mode=='digital'
    ornamental=mode=='ornamental'
    if digital and _DIGITAL_CONFLICT.intersection(kinds):
        reject('clashing','机械主体混入卷草、冰晶、枝杈或拱窗，请让轮廓回到仪器本身。')
    if ornamental:
        if _ORNAMENT_CONFLICT.intersection(kinds):
            reject('clashing','宫廷装饰中出现仪表、机械刻度或复眼，破坏造型语义。')
        vaults=[r for r in rows if r.get('kind')=='vault']
        if len(vaults)>1 or any(isinstance(r.get('n',7),(int,float)) and r.get('n',7)>=5 for r in vaults):
            reject('tangle','重复的拱窗横排抢走主形，应改成单一有主次的视觉焦点。')
        if kinds.count('crystal')>1 or ('crystal' in kinds and vaults and {'lattice','scroll'}.intersection(kinds)):
            reject('tangle','雪晶与多重装饰占据同一构图，减少重复枝杈和内构。')
    metrics['stack_depth']=_overlap(rows)
    if metrics['stack_depth']>=3:
        reject('tangle','同位置重复叠放相同结构，建议去掉重合线条。')
    try:
        size,image=_load(png)
    except (TypeError,OSError,ValueError,SyntaxError,Image.DecompressionBombError):
        reject('illegible','没有有效的透明画面，无法核实主体。')
        return out
    import numpy as np
    shape,title,_=_areas(image,layout)
    mask=_ink(shape[:,:,3],160)
    letters=_ink(title[:,:,3],160)
    fingerprint,stats=_shape(mask)
    out['fingerprint']=fingerprint
    metrics.update(stats,viewport=list(size),structure_pixels=int(mask.sum()),title_pixels=int(letters.sum()))
    if not fingerprint:
        reject('illegible','去掉低透明光晕后未见可辨的主体结构。')
    if metrics['title_pixels']<22:
        reject('illegible','在标题位置未找到清晰的文字笔画。')
    if not fingerprint:
        return out
    # A broad, closed polygon can score well on area and still be an
    # empty backdrop. Inspect *interior* contrast, ignoring its outer stroke.
    hero=next((r for r in rows if r.get('role')=='focus'),rows[0] if rows else {})
    if ((hero.get('kind')=='path' or hero.get('medium')) and stats['solid']>.54 and stats['core']>.6
            and metrics['structure_pixels']>2000):
        import re
        outline=str(hero.get('d','')).strip()
        flat=bool(re.fullmatch(r'M[-0-9. ,LlHhVv]+[zZ]',outline))
        points=[float(n) for n in re.findall(r'-?\d+(?:\.\d+)?',outline)]
        changes=0
        if flat and 'L' in outline and len(points)%2==0:
            ys=points[1::2]
            changes=sum((y-x)*(z-y)<0 for x,y,z in zip(ys,ys[1:],ys[2:]))
        inner=mask.copy()
        for axis in (0,1):
            for shift in (-3,-2,-1,1,2,3):
                inner &= np.roll(mask,shift,axis=axis)
        rgb=shape[:,:,:3].astype('int16')
        edges=np.maximum(*(np.abs(rgb-np.roll(rgb,1,axis=j)).max(axis=2) for j in (0,1)))
        texture=float(((edges>21)&inner).sum())/max(1,int(inner.sum()))
        metrics.update(interior_edges=round(texture,5),peak_turns=changes)
        if ((flat and texture<.052 and (changes>=4 or stats['solid']>.82)) or
                (not flat and texture<.025 and stats['solid']>.78 and stats['core']>.85)):
            reject('flat_panel','大块封闭面缺乏内部结构。拆除实心底板，以可辨物件、开口笔触或有内构的轮廓重新构图。')
    if digital:
        if .8<=stats['aspect']<=1.2 and stats['radius_variation']<.10 and stats['projection']<1.19:
            reject('blunt','去色后外沿近似完整圆盘，没有清楚的机械切角或方向轴。')
        if stats['symmetry']>.68 and stats['flank']>.27 and stats['core']<.36*stats['flank']:
            reject('blunt','两侧圆翼显著，中央结构断开，缩小后更像蝴蝶。')
    if stats['core']<.04 and stats['flank']>.35:
        reject('illegible','两侧占据主体而中心没有可读支撑，请检查主轴是否丢失。')
    # Similarity is meaningful only on a substantial mask. Never match two
    # missing figures, and never compare text, filenames or colour values.
    similarity=max((_similarity(fingerprint,p) for p in peers),default=0.)
    metrics['nearest']=round(similarity,5)
    if similarity>=.88:
        reject('duplicate','去色、对齐后与同主题已有稿的轮廓和内部留白高度相同。')
    return out
