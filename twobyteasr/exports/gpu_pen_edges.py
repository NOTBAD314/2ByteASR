"""Tessellate corresponding cubic contours once per pair of authored keys."""
import math
import numpy as np

from .native_frame_windows import NativeRouteUnavailable


class PenEdges:
    band = 16

    def __init__(self, size):
        self.size = np.array(size)
        self.edges, self.bins, self.refs = [], [], []
        self.cache = {}

    @staticmethod
    def split(curve):
        a,b,c,d = curve
        ab,bc,cd = (a+b)/2,(b+c)/2,(c+d)/2
        left,right = (ab+bc)/2,(bc+cd)/2
        mid=(left+right)/2
        return (a,ab,left,mid),(mid,right,cd,d)

    def pair(self, first, last):
        key=first,last
        if key in self.cache:
            return self.cache[key]
        buckets=[[] for _ in range(math.ceil(self.size[1]/self.band))]
        vertices=[np.asarray(shape.coords).reshape(-1,3,2)*self.size for shape in key]
        for i in range(len(vertices[0])):
            curves=[(v[i,0],v[i,2],v[(i+1)%len(v),1],v[(i+1)%len(v),0]) for v in vertices]
            todo=[(*curves,0)]
            while todo:
                a,b,depth=todo.pop()
                # Deviation from a linearly parameterised chord bounds the error
                # for both keys, and therefore for every interpolant between them.
                error=max(np.max(np.abs(q[1]-(2*q[0]+q[3])/3)) for q in (a,b))
                error=max(error,*(np.max(np.abs(q[2]-(q[0]+2*q[3])/3)) for q in (a,b)))
                if error>.2 and depth<10:
                    al,ar=self.split(a)
                    bl,br=self.split(b)
                    todo.extend(((ar,br,depth+1),(al,bl,depth+1)))
                    continue
                edge=len(self.edges)//2
                if edge>=131072:
                    raise NativeRouteUnavailable('pen tessellation exceeds the window budget')
                self.edges.extend(([*a[0],*a[3]],[*b[0],*b[3]]))
                ys=[q[j][1] for q in (a,b) for j in (0,3)]
                lo=max(0,math.floor((min(ys)-1)/self.band))
                hi=min(len(buckets)-1,math.floor((max(ys)+1)/self.band))
                for bucket in buckets[lo:hi+1]:
                    bucket.append(edge)
        base=len(self.bins)
        for bucket in buckets:
            if len(bucket)>512 or len(self.refs)+len(bucket)>2**21:
                raise NativeRouteUnavailable('pen scanline complexity exceeds the GPU budget')
            self.bins.append((len(self.refs),len(bucket),0,0))
            self.refs.extend(bucket)
        self.cache[key]=base
        return base

    def resources(self, i):
        refs=np.pad(np.asarray(self.refs,np.float32),(0,(-len(self.refs))%4)).reshape(-1,4)
        return [(f'Seg{i}',self.edges),(f'Bin{i}',self.bins),(f'Ref{i}',refs if len(refs) else [[0]*4])]

    def glsl(self, i):
        return f'''float pen{i}(vec2 p,float phase,int base){{
            vec4 bin=readBin{i}(base+int(p.y)/{self.band});
            ivec3 hits[3]=ivec3[](ivec3(0),ivec3(0),ivec3(0));
            for(int j=0;j<int(bin.y);j++){{
                int ref=int(bin.x)+j;
                int e=int(readRef{i}(ref/4)[ref%4])*2;
                vec4 seg=mix(readSeg{i}(e),readSeg{i}(e+1),phase);
                for(int y=0;y<3;y++){{
                    float sy=p.y+float(y-1)/3.0;
                    if((seg.y>sy)==(seg.w>sy))continue;
                    float x=seg.x+(sy-seg.y)*(seg.z-seg.x)/(seg.w-seg.y);
                    hits[y]+=ivec3(lessThan(p.x+vec3(-1.0/3.0,0,1.0/3.0),vec3(x)));
                }}
            }}
            ivec3 total=(hits[0]&1)+(hits[1]&1)+(hits[2]&1);
            return float(total.x+total.y+total.z)/9.0;
        }}'''
