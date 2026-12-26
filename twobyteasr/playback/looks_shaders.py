"""HLSL for ``looks_engine``'s tools and the passes one picture needs; runs in ``effect_gpu``'s process.

Every program repeats the arithmetic of ``looks_engine._Picture`` on floats. Pictures, tables and noise are
read texel by texel with the interpolation written out, so the result does not depend on how a graphics
card filters (``tests/test_looks_gpu.py`` compares each tool and each built-in look).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from . import looks_engine as looks
from .effect_shaders import HEAD, RAW_TAIL, Plan

_HELP = '''
#define SMOOTH(v) smoothstep(0.,1.,(v))
static const float3 LUMA=float3(.2126,.7152,.0722);
float grey(float3 c){return dot(c,LUMA);}
float4 load(Texture2D t,int2 p){return t.Load(int3(clamp(p,(int2)0,dims(t)-1),0));}
float4 blend4(Texture2D t,float2 q){int2 i=(int2)floor(q);float2 f=q-(float2)i;
  return lerp(lerp(load(t,i),load(t,i+int2(1,0)),f.x),lerp(load(t,i+int2(0,1)),load(t,i+int2(1,1)),f.x),f.y);}
float4 grow(Texture2D t){return blend4(t,((float2)P+.5)*(float2)dims(t)/size-.5);}      // a reduced copy at this pixel
float2 place(){return ((float2)P+.5-size*.5)/size.y;}                                   // from the middle, in heights
float3 around(float4 s,float3 own){return s.a>1e-3?s.rgb/s.a:own;}
float3 light(Texture2D t,int2 p){return t.Load(int3(p,0)).rgb;}
float3 lattice(float2 q,int2 corner,float exact,float colour){
  int2 i=(int2)floor(q);float2 f=exact>0.?(float2)0.:q-(float2)i;float4 s[4];
  for(int k=0;k<4;k++){int2 c=corner+i+int2(k&1,k>>1);s[k]=(floor(aux.Load(int3(c&511,0))*255.+.5)-128.)/32.;}
  float4 n=lerp(lerp(s[0],s[1],f.x),lerp(s[2],s[3],f.x),f.y);return lerp(n.rrr,n.gba,colour);}
'''

BODIES = {
    # ---- helpers
    'premultiply': 'float4 c=raw(src,P);return float4(c.rgb*c.a,c.a);',
    'square': 'float4 c=raw(src,P);float3 v=max(c.rgb,0.);return float4(v*v*c.a,c.a);',
    'grey': 'float4 c=raw(src,P);return float4(grey(saturate(c.rgb)).xxx*c.a,c.a);',
    'mask': 'return raw(src,P).rrrr;',
    # the mean of the source pixels under each target pixel; those at the sides count by their share
    'shrink': '''float2 low=(float2)P*float2(u[0],u[1]),high=low+float2(u[0],u[1]);int2 a=(int2)floor(low+1e-4),b=(int2)ceil(high-1e-4);
      float4 s=(float4)0.;float w=0.;
      for(int j=a.y;j<b.y;j++)for(int i=a.x;i<b.x;i++){
        float2 c=min(high,float2(i,j)+1.)-max(low,float2(i,j));float g=c.x*c.y;w+=g;s+=g*load(src,int2(i,j));}
      return s/w;''',
    'gauss': '''int2 d=int2((int)u[0],(int)u[1]);int n=(int)u[3];float4 s=(float4)0.;float w=0.;
      for(int i=-n;i<=n;i++){float g=exp(-.5*float(i*i)/(u[2]*u[2]));w+=g;s+=g*load(src,P+d*i);}return s/w;''',
    'table': '''float4 c=raw(src,P);int side=dims(aux).y;float3 q=saturate(c.rgb)*float(side-1);float plane=min(floor(q.b),float(side-2));
      float2 at0=float2(q.r+plane*float(side),q.g);int2 i=int2((int)floor(at0.x),(int)floor(at0.y));float2 f=at0-(float2)i;int2 next=int2(side,0);
      float3 a=lerp(lerp(load(aux,i),load(aux,i+int2(1,0)),f.x),lerp(load(aux,i+int2(0,1)),load(aux,i+int2(1,1)),f.x),f.y).rgb;i+=next;
      float3 b=lerp(lerp(load(aux,i),load(aux,i+int2(1,0)),f.x),lerp(load(aux,i+int2(0,1)),load(aux,i+int2(1,1)),f.x),f.y).rgb;
      return float4(lerp(a,b,q.b-plane),c.a);''',
    # u[0..2] gain, u[3] contrast, u[4] saturation, u[5] strength; aux: where
    'adjust': '''float4 c=raw(src,P);float3 o=c.rgb*float3(u[0],u[1],u[2]);o=(o-.5)*u[3]+.5;float g=grey(o);o=g+(o-g)*u[4];
      return float4(c.rgb+u[5]*grow(aux).r*(max(o,0.)-c.rgb),c.a);''',
    # ---- Subject
    'skin': '''float4 c=raw(src,P);float g=grey(c.rgb),cb=(c.b-g)/1.8556,cr=(c.r-g)/1.5748;
      float along=cr*.839-cb*.545,across=cb*.839+cr*.545;
      float m=u[3]*SMOOTH((along-.012)/.05)*SMOOTH(2.-abs(across)/max(along*.42,1e-4));
      float3 d=c.rgb-around(grow(aux),c.rgb);float soft=clamp(1.25-abs(grey(d))/.06,0.,1.);
      float s=-u[1]*.8*m*across,b=s*.839*1.8556,r=s*.545*1.5748;
      float3 o=c.rgb-u[0]*m*soft*d+float3(r,-(r*LUMA.r+b*LUMA.b)/LUMA.g,b);return float4(o*(1.+.25*u[2]*m),c.a);''',
    # ---- Matte: each of these writes where the tool works
    'share_object': 'float m=grow(src).r;return (u[0]>0.?1.-m:m).xxxx;',
    'share_radial': '''float2 p=(place()-float2(u[0]*size.x/size.y,u[1]))/float2(u[2]*u[3],u[2]);
      float m=1.-SMOOTH((length(p)-(1.-u[4]))/u[5]);return (u[6]>0.?1.-m:m).xxxx;''',
    'share_gradient': 'float2 p=place();return SMOOTH((p.x*u[0]-p.y*u[1]-u[2])/u[3]+.5).xxxx;',
    'share_qualifier': '''float3 c=saturate(raw(src,P).rgb);float g=grey(c),m=SMOOTH((g-u[2])/u[4]+1.)*SMOOTH((u[3]-g)/u[4]+1.);
      if(u[1]<180.){float top=max(c.r,max(c.g,c.b)),d=top-min(c.r,min(c.g,c.b)),e=max(d,1e-7);
        float h=60.*(top==c.r?(c.g-c.b)/e:top==c.g?2.+(c.b-c.r)/e:4.+(c.r-c.g)/e);
        float away=abs(pmod(h-u[0]+900.,360.)-180.);m*=SMOOTH((u[1]-away)/(u[4]*90.)+1.)*SMOOTH(d/max(top,1e-7)/.15);}
      return m.xxxx;''',
    'turn': '''float4 c=raw(src,P);float3 o=float3(dot(c.rgb,float3(u[0],u[1],u[2])),dot(c.rgb,float3(u[3],u[4],u[5])),dot(c.rgb,float3(u[6],u[7],u[8])));
      return float4(lerp(c.rgb,o,u[9]*grow(aux).r),c.a);''',
    # ---- Lens
    'aberration': '''float4 c=raw(src,P);float2 m=(size-1.)*.5,d=(float2)P-m;
      return float4(blend4(src,m+d*(1.-u[0])).r,c.g,blend4(src,m+d*(1.+u[0])).b,c.a);''',
    'diffusion': '''float4 c=raw(src,P);float3 s=max(c.rgb,0.);s*=s;float3 n=around(grow(aux),s);
      float m=u[0]*(1.-u[1]*(1.-SMOOTH(grey(sqrt(max(n,0.)))/.4)));return float4(sqrt(max(s+m*(n-s),0.)),c.a);''',
    'lights': '''float4 c=raw(src,P);float m=SMOOTH((grey(min(c.rgb,1.))-u[0]*.92)/.16)*c.a;float3 s=min(c.rgb,1.5);s*=s;
      return float4((u[1]>0.?grey(s).xxx:s)*m,1.);''',
    # u[0], u[1] the two blurs' shares, u[2..4] colour, u[5]: leave the light itself white
    'glow': '''float4 c=raw(src,P);float3 g=u[0]*grow(aux).rgb+u[1]*grow(aux2).rgb,v=max(c.rgb,0.);
      if(u[5]>0.)g*=1.-SMOOTH((grey(saturate(c.rgb))-.55)/.45);return float4(sqrt(v*v+g*float3(u[2],u[3],u[4])),c.a);''',
    'vignette': '''float4 c=raw(src,P);float2 p=pow(abs(place())/float2(u[0],u[1]),u[2])*.5;
      float m=u[3]*SMOOTH((pow(p.x+p.y,1./u[2])-u[4])/u[5]);return float4(c.rgb-m*(u[3]>=0.?c.rgb:max(1.-c.rgb,0.)),c.a);''',
    # ---- Post
    'clarity': '''float4 c=raw(src,P);float g=grey(saturate(c.rgb)),d=g-around(grow(aux),g.xxx).r;
      return float4(c.rgb+u[0]*d/(1.+3.*abs(d))*g*(1.-g),c.a);''',
    'leak': '''float4 c=raw(src,P);float2 p=place(),a=p-float2(u[0],u[1]),b=p-float2(u[3],u[4]);
      float3 l=exp(-2.2*u[2]*dot(a,a))*float3(u[6],u[7],u[8])+exp(-2.2*u[5]*dot(b,b))*float3(u[9],u[10],u[11]);
      return float4(c.rgb+u[12]*min(l,1.)*max(1.-c.rgb,0.),c.a);''',
    'fade': 'float4 c=raw(src,P);float3 b=float3(u[0],u[1],u[2]);return float4(lerp(c.rgb,b+saturate(c.rgb)*(u[3]-b),u[4]),c.a);',
    # u[0] pixels per grain, u[1..4] corners in the tile, u[5], u[6] layers, u[7..9] tones, u[10] colour, u[11]: one texel per pixel
    'grain': '''float4 c=raw(src,P);float2 q=(float2)P+.5;
      float3 n=u[5]*lattice(u[11]>0.?(float2)P:q/u[0],int2((int)u[1],(int)u[2]),u[11],u[10]);
      if(u[6]>0.)n+=u[6]*lattice(q/(u[0]*u[12]),int2((int)u[3],(int)u[4]),0.,u[10]);
      float g=grey(saturate(c.rgb)),d=1.-g;return float4(c.rgb+(u[7]*d*d+2.*u[8]*g*d+u[9]*g*g)*n,c.a);''',
    'finish': '''float4 c=raw(base,P);float m=u[0];if(u[1]>0.)m*=grow(aux).r;return float4(lerp(c.rgb,saturate(raw(src,P).rgb),m),c.a);''',
}


def fragment(program):
    # HEAD does not compile without CLEAR. False: a look leaves the transparency as it is, also where colour moves.
    return '#define CLEAR false\n'+HEAD+_HELP+'float4 body(){'+BODIES[program.removeprefix('look:')]+'}'+RAW_TAIL


@lru_cache(maxsize=32)
def _atlas(key):
    import json
    atlas = looks.atlas_of(looks.baked(json.loads(key)))
    return np.dstack([atlas, np.ones(atlas.shape[:2], 'f4')])


class _Chain:
    """The same methods as ``looks_engine._Picture``, writing passes instead of pixels."""

    def __init__(self, size, local_ms, masks, source_ms):
        self.width, self.height = size
        self.plan = Plan(tuple(size))
        self.ms, self.masks, self.source_ms, self.limit = local_ms, masks, source_ms, None

    def run(self, program, *numbers, **inputs):
        return self.plan.run('look:'+program, *numbers, real=True, **inputs)

    def step(self, program, *numbers, **inputs):
        self.plan.current = self.run(program, *numbers, **inputs)

    def blur(self, src, sx, sy=None):
        sx, sy = (max(.01, s*self.height) for s in (sx, sx if sy is None else sy))
        (w, fx), (h, fy) = looks.reduction(self.width, sx), looks.reduction(self.height, sy)
        if (w, h) != (self.width, self.height):
            src = self.run('shrink', fx, fy, src=src, size=(w, h))
        for way, sigma in (((1, 0), sx/fx), ((0, 1), sy/fy)):
            src = self.run('gauss', *way, sigma, max(1, math.ceil(3*sigma)), src=src, size=(w, h))
        return src

    def adjust(self, v, share, strength, extra=1.):
        self.step('adjust', *(looks.colour_gain(v)*extra), 2**(1.5*v['contrast']), 1+v['saturation'], strength, aux=share)

    def table(self, steps):
        import json
        looks.baked(steps)          # says so when a .cube file is not the one that was chosen
        self.step('table', aux=self.plan.table(_atlas(json.dumps(steps, sort_keys=True))))

    def skin(self, v, strength):
        self.step('skin', v['smooth'], v['even'], v['glow'], strength, aux=self.blur(self.run('premultiply'), .0065))

    def object(self, v, strength):
        share = looks.object_share(self.masks, v, self.source_ms, (self.width, self.height))
        share = np.zeros((1, 1), np.uint8) if share is None else share
        src = self.run('mask', src=self.plan.table(share), size=share.shape[::-1])
        if v['feather'] and share.size > 1:
            src = self.blur(src, v['feather']*looks.OBJECT_FEATHER)
        share = self.run('share_object', v['side'] == 'background', src=src)
        if v['whole']:
            self.limit = share
        if looks.changes_colour(v):
            self.adjust(v, share, strength)

    def radial(self, v, strength):
        self.adjust(v, self.run('share_radial', v['x']-.5, v['y']-.5, v['radius'], v['stretch'], v['feather'], max(v['feather'], .004),
                                v['invert']), strength)

    def gradient(self, v, strength):
        angle = math.radians(v['angle'])
        share = self.run('share_gradient', math.sin(angle), math.cos(angle), v['offset']*.5, max(v['softness'], .004))
        self.adjust(v, share, strength, looks.tint_gain(v['hue'], v['color']))

    def qualifier(self, v, strength):
        share = self.run('share_qualifier', v['hue'], v['hue_width'], v['low'], v['high'], v['softness'])
        if v['hue_shift']:
            self.step('turn', *looks.hue_matrix(v['hue_shift']).ravel(), strength, aux=share)
        if looks.changes_colour(v):
            self.adjust(v, share, strength)

    def aberration(self, v, strength):
        self.step('aberration', looks.ABERRATION*v['amount']*strength)

    def diffusion(self, v, strength):
        self.step('diffusion', .55*v['amount']*strength, v['blacks'], aux=self.blur(self.run('square'), .006+.05*v['radius']))

    def _glow(self, first, second, shares, colour, white=False):
        self.step('glow', *shares, *colour, white, aux=first, aux2=second)

    def bloom(self, v, strength):
        lights, reach = self.run('lights', v['threshold']), .006+.05*v['radius']
        self._glow(self.blur(lights, reach), self.blur(lights, reach*3.5), (.6, .4), looks.bloom_colour(v)*1.5*v['amount']*strength)

    def anamorphic(self, v, strength):
        lights, reach = self.run('lights', v['threshold'], 1), .04+.36*v['length']
        self._glow(self.blur(lights, reach, .0022), self.blur(lights, reach*.3, .0014), (.5, .5), looks.streak_colour(v)*5*v['amount']*strength)

    def vignette(self, v, strength):
        # the strength belongs to the amount: its sign says which way the corners go
        self.step('vignette', *looks.vignette_shape(v, self.width/self.height), v['amount']*strength, v['midpoint'], .06+.94*v['feather'])

    def halation(self, v, strength):
        lights, reach = self.run('lights', v['threshold'], 1), .003+.028*v['radius']
        self._glow(self.blur(lights, reach), self.blur(lights, reach*3), (.65, .35), looks.hue_rgb(v['hue'], .96)*1.6*v['amount']*strength, True)

    def clarity(self, v, strength):
        self.step('clarity', 5.6*v['amount']*strength, aux=self.blur(self.run('grey'), .004+.045*v['radius']))

    def leak(self, v, strength):
        first, second = looks.leak_numbers(v, self.width/self.height, self.ms)
        self.step('leak', *first, *second, *looks.hue_rgb(v['hue'], .82), *(.8*looks.hue_rgb(v['hue']+22, .62)), v['amount']*strength)

    def fade(self, v, strength):
        black, white = looks.fade_ends(v)
        self.step('fade', *black, white, strength)

    def grain(self, v, strength):
        pixels, corners, layers, amplitude = looks.grain_numbers(v, strength, self.height, self.ms)
        self.step('grain', pixels, *corners, *layers, *(amplitude*v[tone] for tone in ('shadows', 'midtones', 'highlights')), v['color'],
                  pixels == 1, looks.COARSE, aux=self.plan.table(looks.noise_tile()))


def look_plan(size, spec, work, local_ms, masks, source_ms):
    chain = _Chain(size, local_ms, masks, source_ms)
    for name, *rest in looks.chain(work):
        getattr(chain, name)(*rest)
    plan = chain.plan
    plan.current = plan.run('look:finish', spec['strength'], chain.limit is not None, aux=chain.limit, base='in')
    return plan


def draw(session, frame, spec, work, local_ms, masks, source_ms):
    """``frame`` with the look, or None when the GPU cannot."""
    height, width, channels = frame.shape
    pixels = np.empty((height,width,4),dtype=np.uint8)
    pixels[...,:3] = frame[...,2::-1]
    pixels[...,3] = frame[...,3] if channels==4 else 255
    answer = session.render(pixels, (width, height), look_plan((width, height), spec, work, local_ms, masks, source_ms))
    if answer is None:
        return None
    out = np.frombuffer(answer[0], np.uint8).reshape(height, width, 4)
    result = np.empty_like(frame)
    result[...,:3] = out[...,2::-1]
    if channels==4:
        result[...,3] = out[...,3]
    return result
