"""Compact source-space mask parameters sampled on the exact video clock."""
from bisect import bisect_left
from dataclasses import replace
import math

import numpy as np

from ..timeline.object_masks import _alpha_crop, eased


def gpu_style(mask):
    kinds = {key.shape.kind for key in mask.keys}
    # Static bitmaps and pens keep the reference styled ROI as one texture.
    return bool((mask.expand or mask.feather or mask.edge) and
                (kinds <= {'rect','ellipse'} or len(mask.keys)>1))


def sample_mask(mask, stamps, size, atlas, cancelled, pens=None, cross_boxes=None):
    style = gpu_style(mask)
    raw = replace(mask,expand=0,feather=0,edge=0,invert=False) if style else mask
    rows, morph = [], []
    cache, bitmaps, silhouettes = {}, {}, {}
    def bitmap(shape):
        if shape not in bitmaps:
            pixels = np.asarray(_alpha_crop(shape))
            x,y = atlas.put(pixels)
            bitmaps[shape] = (x,y,pixels.shape[1],pixels.shape[0])
        return bitmaps[shape]

    def silhouette(shape):
        if shape not in silhouettes:
            from ..timeline.object_masks import _static_region
            bounds,alpha,_=_static_region(shape,tuple(size),0,0,False)
            location=atlas.put(alpha) if alpha.size else (0,0)
            silhouettes[shape]=(bounds,(*location,alpha.shape[1],alpha.shape[0]))
        return silhouettes[shape]

    zeros=(0,0,0,0)
    for ms in stamps:
        if cancelled and cancelled():
            raise InterruptedError('已取消蒙版准备')
        pair=(zeros,zeros)
        boxes=(zeros,zeros)
        if not raw.active_at(ms):
            rows.extend(pair)
            morph.extend(pair)
            if cross_boxes is not None: cross_boxes.extend(boxes)
            continue
        i=bisect_left(raw.keys,ms,key=lambda key:key.ms)
        right=raw.keys[min(i,len(raw.keys)-1)]
        left=raw.keys[max(0,i-1)]
        fixed=left.shape == right.shape or right.ms == ms
        u=1. if fixed else float(eased(float((ms-left.ms)/(right.ms-left.ms)),left.ease))
        if right.shape.kind in ('rect','ellipse') and left.shape.kind==right.shape.kind:
            coords=np.asarray(left.shape.coords)*(1-u)+np.asarray(right.shape.coords)*u
            rows.extend([coords*np.asarray(size*2),(1 if right.shape.kind=='rect' else 2,int(raw.invert),0,0)])
        elif (pens is not None and len(raw.keys)>1 and left.shape.kind==right.shape.kind=='pen'
              and len(left.shape.coords)==len(right.shape.coords)):
            base=pens.pair(left.shape,right.shape)
            # Control hull conservatively contains the entire interpolated spline.
            coords=(np.asarray(left.shape.coords)*(1-u)+np.asarray(right.shape.coords)*u).reshape(-1,2)*size
            bounds=(*np.floor(coords.min(axis=0)-1),*np.ceil(coords.max(axis=0)+1))
            rows.extend((bounds,(5,int(raw.invert),u,base)))
        elif (len(raw.keys)>1 and left.shape.kind == right.shape.kind == 'bitmap'
              and left.shape.data and right.shape.data):
            a=np.asarray(left.shape.crop)/(left.shape.size*2)
            b=np.asarray(right.shape.crop)/(right.shape.size*2)
            box=np.rint((a*(1-u)+b*u)*np.asarray(size*2))
            rows.extend((box,(4,int(raw.invert),u,0)))
            pair=bitmap(left.shape),bitmap(right.shape)
        elif cross_boxes is not None and not fixed:
            # Unlike shape kinds, and pens with a different knot count,
            # crossfade in source coordinates in ObjectMask.interpolate.
            box_a,tile_a=silhouette(left.shape)
            box_b,tile_b=silhouette(right.shape)
            boxes=box_a,box_b
            pair=tile_a,tile_b
            rows.extend(((0,0,*size),(6,int(raw.invert),u,0)))
        else:
            identity=right.shape if fixed else ms
            if identity not in cache:
                (x,y,r,b),alpha,outside=raw.region_alpha(ms,size)
                ax,ay=atlas.put(alpha) if alpha.size else (0,0)
                cache[identity]=((x,y,r,b),(3,outside/255,ax,ay))
            rows.extend(cache[identity])
        morph.extend(pair)
        if cross_boxes is not None: cross_boxes.extend(boxes)
    return rows, morph if bitmaps or silhouettes else None


def blur_weights(radius):
    """Discrete kernel of Pillow's three extended box passes."""
    variance=min(64.,radius)**2/3
    inner=math.floor((math.sqrt(12*variance+1)-1)/2)
    fraction=(2*inner+1)*(inner*(inner+1)-3*variance)/(6*(variance-(inner+1)**2))
    taps=np.array([fraction,*([1.]*(2*inner+1)),fraction],dtype=float)
    taps/=taps.sum()
    return np.convolve(np.convolve(taps,taps),taps)
