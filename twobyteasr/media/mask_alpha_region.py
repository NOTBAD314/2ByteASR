"""Soft alpha in source coordinates. Workers and encoders touch only its occupied rectangle."""
from dataclasses import dataclass, replace
import numpy as np
from ..timeline.object_masks import Shape


@dataclass(frozen=True)
class AlphaRegion:
    size: tuple
    box: tuple
    pixels: np.ndarray

    def at(self, box):
        l,t,r,b = box
        x,y,u,v = self.box
        ll,tt,rr,bb = max(x,l),max(y,t),min(u,r),min(v,b)
        output = np.zeros((b-t,r-l), np.uint8)
        if ll<rr and tt<bb:
            output[tt-t:bb-t,ll-l:rr-l] = self.pixels[tt-y:bb-y,ll-x:rr-x]
        return output

    def bitmap(self):
        tile = Shape.bitmap(self.pixels)
        if tile.data:
            x,y = self.box[:2]
            return replace(tile, size=self.size, crop=tuple(a+b for a,b in zip(tile.crop,(x,y,x,y))))
        return replace(tile,size=self.size)


def unpack_regions(size, boxes, body):
    w,h = size
    regions, offset = [], 0
    for l,t,r,b in boxes:
        if not (0 <= l <= r <= w and 0 <= t <= b <= h):
            raise ValueError('invalid tracking mask bounds')
        n = (r-l)*(b-t)
        pixels = np.frombuffer(body,np.uint8,count=n,offset=offset).reshape(b-t,r-l)
        regions.append(AlphaRegion((w,h),(l,t,r,b),pixels))
        offset += n
    if offset != len(body):
        raise ValueError('tracking mask payload length differs')
    return regions

