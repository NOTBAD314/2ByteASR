"""HLSL versions of the catalogue's effects and transitions, and the passes one picture needs (2026-12-09).

``video_effects_engine`` (PIL / NumPy) stays the reference: export and old projects use it, and it is
the fallback without Direct3D 11 (Mac). The shaders here repeat the same arithmetic on 0..255 values and the
same nearest / bilinear sampling, so a playing picture looks like the paused and the exported one
(``tests/test_effect_gpu.py`` compares every entry). Random tables come from the same NumPy generator
and travel as small textures; only per-pixel noise is drawn by the GPU (same spread, other grains).

A picture with transparency (a shape, a title, a sticker) runs the ``clear:`` version of the programs that
move or average pixels, compiled with ``CLEAR``: averages read a premultiplied copy, and what moves takes its
edge along. An opaque picture runs exactly the programs it always did.

Nothing in this module touches Direct3D: ``stack_plan`` / ``transition_plan`` return a ``Plan`` (a list
of passes with their numbers) which ``effect_gpu`` executes in its own process.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .video_effects_catalog import CATALOG, sample_parameters

UNIFORMS = 24

VERTEX = '''float4 main(uint i:SV_VertexID):SV_Position{float2 v=float2((i<<1)&2,i&2);return float4(v.x*2.-1.,1.-v.y*2.,0.,1.);}
'''

HEAD = '''
#define mix lerp
#define fract frac
Texture2D src:register(t0);   // this pass's picture
Texture2D aux:register(t1);   // a blurred copy, a table, the other picture
Texture2D aux2:register(t2);
Texture2D base:register(t3);  // the effect's untouched input
SamplerState linear_clamp:register(s0);
cbuffer Numbers:register(b0){float4 packed[6];float2 size;float blend;float spare;};   // size: of the target
static const float PI=3.14159265358979;
static const float TAU=6.28318530717959;
static float u[24]; static int2 P; static int2 S; static float x; static float y;
int imod(int a,int n){return a-n*(int)floor((float)a/(float)n);}
float sq(float v){return v*v;}
float pmod(float a,float b){return a-b*floor(a/b);}
int2 dims(Texture2D t){uint w,h;t.GetDimensions(w,h);return int2(w,h);}
float4 raw(Texture2D t,int2 p){return t.Load(int3(p,0));}
float4 at(Texture2D t,int2 p){return floor(raw(t,p)*255.+.5);}
float4 here(){return at(src,P);}
int2 cell(float2 q){return (int2)floor(q*(float2)(S-1)+.5);}
float4 hit(float2 q){return at(src,clamp(cell(q),(int2)0,S-1));}
float4 turn(int2 p){return at(src,int2(imod(p.x,S.x),imod(p.y,S.y)));}
float4 wrap(float2 q){return turn(cell(q));}
float4 tap(Texture2D t,float2 q){return t.SampleLevel(linear_clamp,q,0)*255.;}
float4 soft(Texture2D t){return tap(t,((float2)P+.5)/size);}
float4 soft(Texture2D t,float2 pixel){return tap(t,pixel/size);}
float3 cut(float3 v){return floor(clamp(v,0.,255.)+.004);}
float cut(float v){return floor(clamp(v,0.,255.)+.004);}
float lum(float3 c){return floor((19595.*c.r+38470.*c.g+7471.*c.b+32768.)/65536.);}
float3 screen(float3 a,float3 b){return 255.-(255.-a)*(255.-b)/255.;}
float4 over(float4 d,float4 s){float a=s.a/255.,b=d.a/255.*(1.-a),t=a+b;
  if(t<=0.)return (float4)0.;return float4((s.rgb*a+d.rgb*b)/t,t*255.);}
// PIL's AFFINE with bilinear sampling: numbers from u[i..i+5]; u[i+6]: alpha outside the picture.
float4 affine(Texture2D t,int i){
  float2 p=(float2)P+.5,q=float2(u[i]*p.x+u[i+1]*p.y+u[i+2],u[i+3]*p.x+u[i+4]*p.y+u[i+5]);
  if(q.x<0.||q.y<0.||q.x>=size.x||q.y>=size.y)return float4(0.,0.,0.,u[i+6]);
  return soft(t,q);}
uint pcg(uint v){uint s=v*747796405u+2891336453u;uint w=((s>>((s>>28u)+4u))^s)*277803737u;return (w>>22u)^w;}
float rnd(int2 p,uint k){return (float)pcg((uint)p.x+pcg((uint)p.y+pcg(k)))/4294967296.;}
float normal(int2 p,uint k){return sqrt(-2.*log(max(1e-7,rnd(p,k))))*cos(TAU*rnd(p,k+7919u));}
float4 show(float4 c,float m){if(u[23]>0.)c.a=cut(c.a*m);return c;}
// video_effects_engine.turbulence: three octaves of slanted sines
float turb0(float2 p,float f,float t){return sin(f*(1.7*p.x+1.1*p.y)+t)+.5*sin(f*(-5.51*p.x+6.27*p.y)+1.3+1.7*t)
  +.25*sin(f*(14.57*p.x+12.71*p.y)+2.1-2.3*t);}
float turb1(float2 p,float f,float t){return sin(f*(-1.3*p.x+1.9*p.y)+.7+1.2*t)+.5*sin(f*(6.1*p.x+4.3*p.y)+2.6-1.5*t)
  +.25*sin(f*(-11.9*p.x+15.3*p.y)+.4+2.1*t);}
int2 inpic(int2 p){return clamp(p,(int2)0,S-1);}
// straight colour from a premultiplied one, and the other way
float4 plain(float4 p){return p.a<=0.?(float4)0.:float4(min(p.rgb*255./p.a,255.),p.a);}
float4 part(float4 c){return float4(c.rgb*c.a/255.,c.a);}
float4 between(float4 a,float4 b,float t){if(a.a==b.a)return mix(a,b,t);return plain(mix(part(a),part(b),t));}
// video_effects_engine._joined: red, green and blue read at different places
float4 joined(float4 r,float4 g,float4 b){if(!CLEAR)return float4(r.r,g.g,b.b,here().a);
  float3 p=float3(r.r*r.a,g.g*g.a,b.b*b.a)/255.;float a=ceil(max((r.a+g.a+b.a)/3.,max(p.r,max(p.g,p.b)))-.01);
  return a<=0.?(float4)0.:float4(min(255.,floor(p*255./a+.5)),a);}
// video_effects_engine._lit: light that shines past the edge, as by screen or by adding
float4 lit(float4 c,float3 l,bool adding){float4 p=part(c);float k=max(l.r,max(l.g,l.b));
  if(adding){float a=min(255.,p.a+k);return plain(float4(min(p.rgb+l,(float3)a),a));}
  return plain(float4(p.rgb+l-p.rgb*l/255.,p.a+k-p.a*k/255.));}
'''
_START = '''
float4 main(float4 place:SV_Position):SV_Target{[unroll]for(int i=0;i<24;i++)u[i]=packed[i/4][i%4];
  P=(int2)place.xy;S=(int2)size;x=(float)P.x/max(1.,size.x-1.);y=(float)P.y/max(1.,size.y-1.);float4 r=body();'''
TAIL = _START + '''
  if(blend<1.){float4 b=at(base,P);r=CLEAR?between(b,r,blend):mix(b,r,blend);}return floor(clamp(r,0.,255.)+.004)/255.;}
'''
# Passes whose result is numbers (DCT, means), not a picture.
RAW_TAIL = _START + 'return r;}\n'

_LAY = 'float4 c=here();float3 r=%s;return float4(cut(mix(c.rgb,r,u[0])),c.a);'
_GRAY = 'float4 c=here();float l=lum(c.rgb);float3 r=%s;return float4(cut(mix(c.rgb,cut(r),u[0])),c.a);'
# c, l in 0..1 and the result back in 0..255, as the CPU's float colour branch
_UNIT = ('float4 c=here();float l=lum(c.rgb)/255.;float3 a=c.rgb/255.,r;%s'
         'return float4(cut(mix(c.rgb,cut(r*255.),u[0])),c.a);')
_WARP = 'return hit(float2(%s));'
_LIGHT = 'float4 c=here();float3 r;%s return float4(cut(c.rgb+r),c.a);'

BODIES = {
    # ---- helpers
    'copy': 'return here();',
    'channel_grade': ('float4 c=here();return float4(raw(aux,int2((int)c.r,0)).r,'
                      'raw(aux,int2((int)c.g,1)).r,raw(aux,int2((int)c.b,2)).r,c.a);'),
    'premultiply': 'float4 c=here();return float4(floor(c.rgb*c.a/255.+.5),c.a);',
    # reduced copy: u[0], u[1] source pixels per target pixel, u[2], u[3] the crop's corner, u[4] taps per side
    'shrink': '''float2 t=(float2)dims(src);int n=int(u[4]);float4 s=(float4)0.;
      for(int j=0;j<n;j++)for(int i=0;i<n;i++){
        float2 q=float2(u[2],u[3])+(float2(P)+(float2(i,j)+.5)/float(n))*float2(u[0],u[1]);s+=tap(src,q/t);}
      return s/float(n*n);''',
    # u[0], u[1] direction, u[2] sigma, u[3] reach
    'gauss': '''float2 t=(float2)dims(src),d=float2(u[0],u[1]);float4 s=(float4)0.;float w=0.;int n=int(u[3]);
      for(int i=-n;i<=n;i++){float g=exp(-.5*float(i*i)/(u[2]*u[2]));w+=g;s+=g*tap(src,(float2(P)+.5+d*float(i))/t);}
      return s/w;''',
    # a box of 2 u[2] + 1 pixels, its two ends counted by their fraction
    'box': '''float2 t=(float2)dims(src),d=float2(u[0],u[1]);float4 s=(float4)0.;float w=0.;int n=int(ceil(u[2]));
      for(int i=-n;i<=n;i++){float g=clamp(u[2]+1.-abs(float(i)),0.,1.);w+=g;s+=g*tap(src,(float2(P)+.5+d*float(i))/t);}
      return s/w;''',
    'blurred': 'if(CLEAR)return plain(soft(aux));return float4(soft(aux).rgb,here().a);',
    # ---- signal
    'rgb_split': 'int d=int(u[0]);return joined(turn(P-int2(d,0)),here(),turn(P+int2(d,0)));',
    'interlace': '''float4 c=here();if(P.y%2!=1)return c;
      float4 o=turn(P-int2(int(u[0]),0));return CLEAR?o:float4(o.rgb,c.a);''',
    'tracking': '''float b=exp(-sq((y-u[1])/.075));float4 c=wrap(float2(x+b*u[0]*.27,y));
      return CLEAR?c:float4(c.rgb,here().a);''',
    'vhs': '''float s=.015*u[0]*sin(y*31.+u[1]*8.);int d=int(u[2]);
      float back=float(imod(P.x-d,S.x))/max(1.,size.x-1.);float4 g=wrap(float2(x+s,y)),c=joined(wrap(float2(back+s,y)),g,g);
      float scan=1.-u[0]*.19*float(P.y%2);
      return float4(cut(c.rgb*scan+10.*u[0]*normal(P,(uint)u[3])),c.a);''',
    'jlitch': '''float s=raw(aux,int2(0,P.y/int(u[1]))).r*u[0];
      return joined(wrap(float2(x+s*.55+.012*u[0],y)),wrap(float2(x+s*.4,y)),wrap(float2(x-s*.16,y)));''',
    'digital_glitch': '''float s=raw(aux,int2(0,P.y/int(u[1]))).r*u[0];float4 o=wrap(float2(x+s*.4,y));int3 c=int3(o.rgb);
      if(abs(s)>.17)c=c^96;return float4((float3)c,CLEAR?o.a:here().a);''',
    'crt': '''float2 o=float2(x,y)-.5;float2 q=o*(1.+dot(o,o)*.6*u[0])+.5;float scan=P.y%3==1?1.-.32*u[0]:1.;
      bool on=q.x>=0.&&q.x<=1.&&q.y>=0.&&q.y<=1.;float4 c=hit(q);
      return float4(on?cut(c.rgb*scan):(float3)0.,CLEAR?(on?c.a:0.):here().a);''',
    'datamosh': '''float4 c=here();float3 m=raw(aux2,P/int(u[1])).rgb;
      int2 q=clamp(cell(float2(x+(m.x-.45)*.28*u[0],y+(m.y-.5)*.14*u[0])),(int2)0,S-1);
      float4 o=at(aux,q);return m.z<.2+.65*u[0]?float4(o.rgb,CLEAR?o.a:c.a):c;''',
    'raw:dct_rows': '''int2 t=dims(src);int v=P.x%8,b=P.x-v;float3 s=(float3)0.;
      for(int i=0;i<8;i++){float3 c=floor(raw(src,min(int2(b+i,P.y),t-1)).rgb*255.+.5);
        float3 k=floor(float3(.299*c.r+.587*c.g+.114*c.b,-.168736*c.r-.331264*c.g+.5*c.b,.5*c.r-.418688*c.g-.081312*c.b)+.01)-float3(128.,0.,0.);
        s+=k*cos((float(i)+.5)*float(v)*PI/8.)*(v==0?.353553391:.5);}
      return float4(s,1.);''',
    'raw:dct_columns': '''static const float Q[64]={16.,11.,10.,16.,24.,40.,51.,61.,12.,12.,14.,19.,26.,58.,60.,55.,14.,13.,16.,24.,40.,57.,69.,56.,
        14.,17.,22.,29.,51.,87.,80.,62.,18.,22.,37.,56.,68.,109.,103.,77.,24.,35.,55.,64.,81.,104.,113.,92.,
        49.,64.,78.,87.,103.,121.,120.,101.,72.,92.,95.,98.,112.,100.,103.,99.};
      int k=P.y%8,b=P.y-k,v=P.x%8;float3 s=(float3)0.;
      for(int i=0;i<8;i++)s+=raw(src,int2(P.x,b+i)).rgb*cos((float(i)+.5)*float(k)*PI/8.)*(k==0?.353553391:.5);
      float3 q=max(1.,Q[k*8+v]*u[0]*float3(1.,1.3,1.3)),n=round(s/q);float4 d=raw(aux,P/8);
      if(k==0&&v==0)n+=d.a*d.rgb;if(k==0&&v==1)n+=d.a*sign(d.rgb)*u[1];return float4(n*q,1.);''',
    'raw:idct_columns': '''int k=P.y%8,b=P.y-k;float3 s=(float3)0.;
      for(int i=0;i<8;i++)s+=raw(src,int2(P.x,b+i)).rgb*cos((float(k)+.5)*float(i)*PI/8.)*(i==0?.353553391:.5);
      return float4(s,1.);''',
    'idct_rows': '''int k=P.x%8,b=P.x-k;float3 s=(float3)0.;
      for(int i=0;i<8;i++)s+=raw(src,int2(b+i,P.y)).rgb*cos((float(k)+.5)*float(i)*PI/8.)*(i==0?.353553391:.5);
      s=cut(s+128.);s.yz-=128.;
      return float4(clamp(s.x+floor(float3(1.402*s.z,-.344136*s.y-.714136*s.z,1.772*s.y)),0.,255.),at(base,P).a);''',
    # ---- colour
    'exposure': 'float4 c=here();return float4(cut(c.rgb*u[1]),c.a);',
    'raw:mean_light': '''float s=0.;for(int j=0;j<48;j++)for(int i=0;i<48;i++)
        s+=lum(floor(tap(src,(float2(i,j)+.5)/48.).rgb+.5));return (float4)floor(s/2304.+.5);''',
    'contrast': 'float4 c=here();float m=raw(aux,int2(0,0)).r;return float4(cut(m+(c.rgb-m)*u[1]),c.a);',
    'saturation': 'float4 c=here();float l=lum(c.rgb);return float4(cut(l+(c.rgb-l)*u[1]),c.a);',
    'mono': _GRAY % '(float3)l',
    'invert': _LAY % '255.-c.rgb',
    'sepia': _GRAY % 'float3(36.,18.,5.)+floor(l*float3(219.,212.,184.)/255.)',
    'duotone': _GRAY % 'float3(33.,25.,72.)+floor(l*float3(222.,125.,38.)/255.)',
    'posterize': _LAY % 'floor(c.rgb/u[1])*u[1]',
    'solarize': _LAY % 'mix(c.rgb,255.-c.rgb,step(u[1],c.rgb))',
    'hue_rotate': '''float4 c=here();float hi=max(c.r,max(c.g,c.b)),lo=min(c.r,min(c.g,c.b)),d=hi-lo,h=0.;float3 r=c.rgb;
      if(d>0.){float3 k=(hi-c.rgb)/d;h=c.r==hi?k.b-k.g:c.g==hi?2.+k.r-k.b:4.+k.g-k.r;h=floor(fract(h/6.+1.)*255.);
        h=pmod(h+u[1],256.)*6./255.;float s=floor(d/hi*255.)/255.,f=fract(h),p=hi*(1.-s),q=hi*(1.-s*f),t=hi*(1.-s*(1.-f));
        int i=int(h)%6;r=floor((i==0?float3(hi,t,p):i==1?float3(q,hi,p):i==2?float3(p,hi,t):i==3?float3(p,q,hi):i==4?float3(t,p,hi):float3(hi,p,q))+.5);}
      return float4(cut(mix(c.rgb,r,u[0])),c.a);''',
    'warm': _UNIT % 'r=a*float3(1.12,1.01,.83)+float3(.04,.008,0.);',
    'cool': _UNIT % 'r=a*float3(.84,1.01,1.14)+float3(0.,.012,.04);',
    'bleach': _UNIT % 'r=(l<.5?2.*a*l:1.-2.*(1.-a)*(1.-l))*.65+.35*l;',
    'teal_orange': _UNIT % 'r=a+(1.-l)*float3(-.06,.07,.11)+l*float3(.13,.02,-.09);',
    'shadows': _UNIT % 'r=a+.23*(1.-a)*(1.-a)*(1.-a);',
    'highlights': _UNIT % 'r=a-.32*a*a;',
    'fade_film': _UNIT % 'r=.74*a+float3(.13,.11,.15);',
    'cross_process': _UNIT % 'r=pow(a,float3(.72,1.17,.88))*float3(1.05,1.04,.89);',
    # ---- lens
    'sharpen': '''float4 c=here(),o=soft(aux);
      if(CLEAR){float k=max(o.a,1.);float3 e=c.rgb-o.rgb*255./k;
        return float4(cut(c.rgb+e*u[1]*step(1.+255./k,abs(e))),c.a);}
      float3 d=c.rgb-floor(o.rgb+.5);
      return float4(clamp(c.rgb+d*u[1]*step(1.5,abs(d)),0.,255.),c.a);''',
    'bloom': 'float4 c=here();float3 b=soft(aux).rgb;if(CLEAR)return lit(c,b*u[0],false);return float4(cut(mix(c.rgb,screen(c.rgb,b),u[0])),c.a);',
    'edge_ink': '''float4 c=here();float3 e=c.rgb;
      if(P.x>0&&P.y>0&&P.x<S.x-1&&P.y<S.y-1){e=9.*c.rgb;for(int j=-1;j<2;j++)for(int i=-1;i<2;i++)e-=at(src,P+int2(i,j)).rgb;}
      return float4(cut(mix(c.rgb,(float3)(255.-lum(clamp(e,0.,255.))),u[0])),c.a);''',
    'emboss': '''float4 c=here();float3 e=c.rgb;
      if(P.x>0&&P.y>0&&P.x<S.x-1&&P.y<S.y-1)e=clamp(c.rgb-at(src,P+int2(-1,1)).rgb+128.,0.,255.);
      return float4(cut(mix(c.rgb,e,u[0])),c.a);''',
    'cells': '''int2 n=dims(aux);float4 c=at(aux,min(int2((float2(P)+.5)*float2(n)/size),n-1));
      return CLEAR?plain(c):float4(c.rgb,here().a);''',
    'vignette': 'float4 c=here();float2 d=float2(x,y)-.5;return float4(cut(c.rgb*(1.-clamp(dot(d,d)*2.1*u[0],0.,.94))),c.a);',
    'tilt_shift': '''float4 c=here();float m=min(1.,abs(y-.5)*4.);
      if(CLEAR)return plain(mix(part(c),soft(aux),cut(m*m*255.)/255.));return float4(mix(c.rgb,soft(aux).rgb,cut(m*m*255.)/255.),c.a);''',
    'halftone': '''float4 c=here();float d=(cos(x*size.x/u[1]*TAU)+sin(y*size.y/u[1]*TAU)+2.)/4.;
      return float4(cut(mix(c.rgb,(float3)(d>lum(c.rgb)/255.?23.:245.),u[0])),c.a);''',
    'gray': 'float4 c=here();return float4((float3)lum(c.rgb),c.a);',
    'pencil': '''float4 c=here();float p=floor(soft(aux).r+.5);
      return float4(cut(mix(c.rgb,(float3)cut(lum(c.rgb)*250./max(1.,p)),u[0])),c.a);''',
    'chromatic_lens': '''float4 c=here();float2 d=float2(x,y)-.5;float k=dot(d,d)*.25*u[0];
      return joined(hit(.5+d*(1.+k)),c,hit(.5+d*(1.-k)));''',
    'mirror_tiles': '''float4 c=here();float2 d=float2(x,y)-.5;float a=abs(pmod(atan2(d.y,d.x)+PI/6.,PI/3.)-PI/6.),r=length(d);
      float4 m=hit(.5+r*float2(cos(a),sin(a)));if(CLEAR)return between(c,m,u[0]);return float4(cut(mix(c.rgb,m.rgb,u[0])),m.a);''',
    'fish_eye': 'float2 d=float2(x,y)-.5;' + _WARP % '.5+d*(.64+dot(d,d)*1.6*u[0])',
    'bulge': 'float2 d=float2(x,y)-.5;' + _WARP % '.5+d*(1.-.85*u[0]*exp(-dot(d,d)*11.))',
    'pinch': 'float2 d=float2(x,y)-.5;' + _WARP % '.5+d*(1.+1.4*u[0]*exp(-dot(d,d)*15.))',
    # ---- motion
    'affine': 'float4 c=affine(src,0);return CLEAR?plain(c):c;',
    'wave_warp': _WARP % 'x+.04*u[0]*sin(y*18.+u[1]),y+.02*cos(x*14.+u[1])',
    'heat_haze': _WARP % 'x+.026*u[0]*(1.-y)*sin(33.*y+6.*sin(x*9.+u[1])),y',
    'rolling_shutter': _WARP % 'x+(y-.5)*.14*u[0]*(u[2]+.4),y',
    'ripple': 'float2 d=float2(x,y)-.5;' + _WARP % '.5+d*(1.+.12*u[0]*sin(length(d)*48.-u[1]))',
    'light_leak_fx': _LIGHT % 'r=exp(-sq((x-.26-.2*u[2]+.16*y)/.28))*float3(105.,44.,12.)*u[0];',
    'rays_fx': _LIGHT % 'r=pow(max(0.,cos(atan2(y+.06,x-.22)*26.+u[1])),6.)*(1.-.6*y)*float3(100.,85.,49.)*u[0];',
    'film_grain': _LIGHT % 'r=(float3)(32.*u[0]*normal(P,(uint)u[3]));',
    # ---- 2026-12-09 effects (video_effects_engine._pro)
    'turbulent_displace': 'float2 p=float2(x,y);' + _WARP % 'x+.02*u[0]*turb0(p,u[2],u[1]),y+.02*u[0]*turb1(p,u[2],u[1])',
    'wave_warp_pro': 'float o=.04*u[0]*sin(TAU*u[2]*((x-.5)*u[3]+(y-.5)*u[4])-u[1]);' + _WARP % 'x-o*u[4],y+o*u[3]',
    'lens_distortion': 'float2 d=float2(x,y)-.5;' + _WARP % '.5+d*((1.+1.4*u[0]*dot(d,d))/u[1])',
    # u[0] copies, u[1] decay, u[2..] each copy's offset
    'echo_trail': '''float4 c=here(),s=c;float w=1.,k=1.;
      for(int i=0;i<int(u[0]);i++){k*=u[1];s+=k*at(src,inpic(P-int2(int(u[2+2*i]),int(u[3+2*i]))));w+=k;}
      return CLEAR?plain(s/w):float4(cut(s.rgb/w),c.a);''',
    # seven copies about the centre: scale u[i], turn u[7+i]
    'smear_fx': '''float4 s=(float4)0.;float2 m=size/2.,p=float2(P)+.5-m;
      for(int i=0;i<7;i++){float a=cos(u[7+i]),b=sin(u[7+i]);s+=soft(src,float2(a*p.x+b*p.y,-b*p.x+a*p.y)/u[i]+m);}
      return CLEAR?plain(s/7.):float4(cut(s.rgb/7.),here().a);''',
    'line_blur': '''float4 s=(float4)0.;float2 p=float2(P)+.5;
      for(int i=-4;i<=4;i++)s+=soft(src,p+float2(u[0],u[1])*(float(i)/4.));return CLEAR?plain(s/9.):float4(cut(s.rgb/9.),here().a);''',
    'glow_source': '''float4 c=here();float m=clamp((lum(c.rgb)/255.-u[0])/max(.02,1.-u[0]),0.,1.);if(CLEAR)m*=c.a/255.;
      return float4(cut((c.rgb*.5+float3(u[1],u[2],u[3])*.5)*m),255.);''',
    'glow_pro': 'float4 c=here();float3 g=min(255.,soft(aux).rgb*u[0]);if(CLEAR)return lit(c,g,false);return float4(cut(screen(c.rgb,g)),c.a);',
    'edge_mask': '''float4 c=here(),e=c;
      if(P.x>0&&P.y>0&&P.x<S.x-1&&P.y<S.y-1){e=9.*c;for(int j=-1;j<2;j++)for(int i=-1;i<2;i++)e-=at(src,P+int2(i,j));}
      e=clamp(e,0.,255.);return float4((float3)(CLEAR?max(lum(e.rgb),e.a):lum(e.rgb)),255.);''',
    'edge_glow': '''float4 c=here();float g=clamp((at(aux2,P).r+soft(aux).r*3.)/255.*u[0],0.,1.5);
      if(CLEAR)return lit(c,min(255.,float3(u[1],u[2],u[3])*g),true);
      return float4(cut(c.rgb+float3(u[1],u[2],u[3])*g),c.a);''',
    'rgb_jitter': '''return joined(at(src,inpic(P-int2(int(u[0]),int(u[1])))),here(),
      at(src,inpic(P-int2(int(u[2]),int(u[3])))));''',
    # u[0] amount, u[1] gain; aux: six scratches (column, shown, sign); aux2: ten specks (x, y, radius, light)
    'old_film': '''float4 c=here();float3 r=mix(c.rgb,lum(c.rgb)*float3(1.,.92,.78),.6*u[0]);float2 d=float2(x,y)-.5;
      r*=u[1]*(1.-clamp(dot(d,d)*1.6*u[0],0.,.7));
      for(int i=0;i<6;i++){float4 k=raw(aux,int2(i,0));if(k.y>.5&&abs(float(P.x)-k.x)<.5)r+=k.z*70.*u[0];}
      float2 p=float2(P)+.5;
      for(int j=0;j<10;j++){float4 k=raw(aux2,int2(j,0));if(k.z>0.&&dot(p-k.xy,p-k.xy)<k.z*k.z)r=mix(r,(float3)(k.w>.5?235.:25.),.85);}
      return float4(cut(r),c.a);''',
    # ---- drawn pictures laid over, fills, canvas
    'ink': 'return over(here(),float4(u[0],u[1],u[2],at(aux,P).r));',
    'planes': 'return over(over(here(),soft(aux)),at(aux2,P));',
    'solid_color': 'return float4(u[0],u[1],u[2],255.);',
    'gradient_color': '''float f=clamp(.5+(x-.5)*u[6]+(y-.5)*u[7],0.,1.);
      return float4(cut(mix(float3(u[0],u[1],u[2]),float3(u[3],u[4],u[5]),f)),255.);''',
    # u[0..3] the foreground's box, u[4] mix, u[5] taps per side
    'portrait': '''float4 b=soft(aux),k=float4(0.,0.,0.,255.);b=CLEAR?between(k,plain(b),u[4]):mix(k,b,u[4]);float2 q=float2(P)-float2(u[0],u[1]),w=float2(u[2],u[3]);
      if(q.x<0.||q.y<0.||q.x>=w.x||q.y>=w.y)return b;int n=int(u[5]);float4 s=(float4)0.;
      for(int j=0;j<n;j++)for(int i=0;i<n;i++)s+=tap(src,(q+(float2(i,j)+.5)/float(n))/w);
      s/=float(n*n);return over(b,CLEAR?plain(s):s);''',
    # ---- transitions: every body ends in the incoming side's own transparency (u[23] = 1) through show()
    't:plain': 'return show(here(),u[0]);',
    't:offset_blend': '''float4 c=here(),o=turn(P-int2(int(u[0]),0));
      return CLEAR?between(c,o,.48):floor(mix(c,o,.48)+.004);''',
    't:move': '''float4 m=affine(src,0),c=here();if(CLEAR){m=plain(m);c=plain(c);}
      return u[23]>0.?show(m,u[7]):over(c,m);''',
    't:film_roll': 'return show(wrap(float2(x+.014*sin(40.*y)*u[1],y-u[0]*(1.+u[2]*.15))),u[7]);',
    't:fold_motion': '''float s=x>.5?1.:-1.;float4 c=wrap(float2(.5+(x-.5)/(1.-.55*u[1]),.5+(y-.5)*(1.+.6*u[1]*s*(x-.5)*2.)));
      c.rgb=cut(c.rgb*clamp(1.-.32*u[1]*x,0.,1.));return show(c,u[7]);''',
    't:block_motion': 'return show(wrap(float2(x,y+u[0]*sin(floor(x*6.)*2.4+.7)*(.6+.3*u[2]))),u[7]);',
    't:split_slide': 'return show(wrap(float2(x+(y>.5?1.:-1.)*u[3]*.75,y)),u[7]);',
    't:spin_3d': '''float4 c=wrap(float2(.5+(x-.5)/(1.-.65*u[1]),.5+(y-.5)*(1.+(x-.5)*u[0]*1.4)));
      c.rgb=cut(c.rgb*clamp(1.-.32*u[1]*x,0.,1.));return show(c,u[7]);''',
    't:spinback_3d': 'return show(wrap(float2(.5-(.5-x)*cos(u[0]*2.7)+u[0]*.35,.5+(y-.5)*(1.+(x-.5)*u[0]*1.9))),u[7]);',
    't:roll_3d': '''float4 c=wrap(float2(x+(y-.5)*u[0]*.26,y+sin(y*PI)*u[0]*(.2+.5*u[2])));
      c.rgb=cut(c.rgb*clamp(1.-.32*u[1]*(1.-y),0.,1.));return show(c,u[7]);''',
    't:gain': 'float4 c=here();return show(float4(cut(c.rgb*u[1]),c.a),u[0]);',
    't:blurred': 'return show(CLEAR?plain(soft(aux)):float4(soft(aux).rgb,here().a),u[0]);',
    't:tint': 'float4 c=here();return show(float4(cut(mix(c.rgb,float3(u[1],u[2],u[3]),u[4])),c.a),u[0]);',
    # u[0] progress, u[1] power, u[2] edge width, u[3] which
    't:burn': '''float4 c=here();float l=lum(c.rgb)/255.,f=u[3]>2.5?l:.50*x+.28*y+.22*l,e=(u[0]-f)/u[2];
      if(u[3]<.5)c.a=cut(c.a*(1.-exp(-e*e*5.)*u[1]));
      else if(u[3]<2.5)c.rgb=cut(c.rgb+exp(-e*e*2.)*u[1]*(u[3]<1.5?float3(250.,238.,203.):float3(255.,60.,-108.)));
      return show(c,clamp(.5+e,0.,1.));''',
    't:light': '''float4 c=here();float p=u[0],f;float3 t=float3(255.,101.,59.);int k=int(u[3]);
      if(k==0){f=pow(max(0.,cos(atan2(y+.12,x-.3)*23.+p*6.)),4.)*(1.-y*.7);t=float3(255.,203.,99.);}
      else if(k==1){f=exp(-((x-p)*(x-p)+(y-.43)*(y-.43))*22.)+.25*exp(-abs(y-.43)*70.);t=float3(255.,203.,99.);}
      else if(k==2)f=exp(-sq((x-p*1.5+.24*y)/(.08+u[2]*.15)));
      else if(k==3){f=(1.+cos((x+y*.32-p)*12.))*.5;t=float3(x*170.+60.,y*110.+30.,200.-x*160.);}
      else f=exp(-sq((x-p+.19*y)/.25));
      return show(float4(cut(c.rgb+f*t*u[1]),c.a),p);''',
    't:add_dissolve': 'float4 c=here();return show(float4(cut(c.rgb+u[1]*(70.+50.*lum(c.rgb)/255.)),c.a),u[0]);',
    't:glow_transition': '''float4 c=here();float3 b=soft(aux).rgb;if(CLEAR)return show(lit(c,b*u[1],false),u[0]);
      return show(float4(cut(mix(c.rgb,screen(c.rgb,b),u[1])),c.a),u[0]);''',
    't:phosphor': '''float4 c=here();
      return show(float4(cut(c.rgb+lum(c.rgb)/255.*u[1]*float3(20.,99.,42.)*(.65+.35*cos(y*size.y*PI))),c.a),u[0]);''',
    't:directional_blur': '''float4 s=(float4)0.;for(int i=0;i<5;i++)s+=turn(P-int2(int(u[2+i]),int(u[7+i])));
      return show(CLEAR?plain(s/5.):float4(cut(s.rgb/5.),here().a),u[0]);''',
    # five affine copies about the centre: scale u[2+i], turn u[7+i]
    't:smear': '''float4 s=(float4)0.;float2 m=size/2.,p=float2(P)+.5-m;
      for(int i=0;i<5;i++){float a=cos(u[7+i]),b=sin(u[7+i]);float2 q=float2(a*p.x+b*p.y,-b*p.x+a*p.y)/u[2+i]+m;
        if(q.x>=0.&&q.y>=0.&&q.x<size.x&&q.y<size.y)s+=floor(soft(src,q)+.5);}
      return show(CLEAR?plain(s/5.):float4(cut(s.rgb/5.),here().a),u[0]);''',
    't:solar_transition': '''float4 c=here();
      return show(float4(cut(mix(c.rgb,mix(c.rgb,255.-c.rgb,step(u[2],c.rgb)),u[1])),c.a),u[0]);''',
    't:tv_power': 'float4 c=affine(src,0);return show(CLEAR?plain(c):float4(c.rgb,here().a),u[7]);',
    't:liquid': '''float4 c=hit(float2(x+u[1]*.14*sin(y*14.+u[0]*18.),y+u[1]*.08*sin(x*17.+u[2])));
      return show(CLEAR?c:float4(c.rgb,here().a),u[0]);''',
    't:glass': '''float2 k=floor(float2(x*13.,y*9.));
      float4 c=hit(float2(x+u[1]*.065*sin(k.x*5.+k.y+u[2]),y+u[1]*.07*cos(k.y*6.+k.x)));
      return show(CLEAR?c:float4(c.rgb,here().a),u[0]);''',
    't:film_burn': '''float f=.55*x+.45*clamp(.5+turb1(float2(x,y),3.,0.)/2.2,0.,1.),e=(u[0]*1.25-.1-f)/u[2];float4 c=here();
      float h=exp(-e*e*1.5)*u[1],k=exp(-e*e*6.)*u[1];
      c.rgb=cut(c.rgb*(1.-.55*h)+h*float3(255.,120.,20.)+k*float3(255.,235.,190.));return show(c,clamp(.5+e,0.,1.));''',
    't:iris': '''float e=(u[0]*1.15-.05-length(float2(x,y)-.5)*sqrt(2.))/u[2];float4 c=here();
      c.rgb=cut(c.rgb+exp(-e*e*2.5)*u[1]*float3(255.,236.,200.));return show(c,clamp(.5+e,0.,1.));''',
    't:rgb_whip': '''float2 d=float2(u[3],u[4]),o=float2(x,y)-u[0]*d;float3 s=(float3)0.;
      if(CLEAR){float4 r=(float4)0.,g=r,b=r;
        for(int i=0;i<5;i++){float j=(float(i)-2.)*.5*u[1];r+=part(wrap(o+(j+u[2])*d));g+=part(wrap(o+j*d));b+=part(wrap(o+(j-u[2])*d));}
        return show(joined(plain(r/5.),plain(g/5.),plain(b/5.)),u[7]);}
      for(int i=0;i<5;i++){float j=(float(i)-2.)*.5*u[1];s.r+=wrap(o+(j+u[2])*d).r;s.g+=wrap(o+j*d).g;s.b+=wrap(o+(j-u[2])*d).b;}
      return show(float4(cut(s/5.),here().a),u[7]);''',
    't:blinds_switch': '''float n=8.,i=min(n-1.,floor(y*n)),p=clamp((u[0]-.45*i/(n-1.))/.55,0.,1.),m=(i+.5)/n,dy=y-m,f=cos(p*PI);
      if(u[23]>0.)f=-f;bool on=f>0.&&abs(dy)<=f*(.5/n);
      float4 c=hit(float2(x,m+dy/max(f,.02)));c.rgb=cut(c.rgb*(1.-.45*u[1]*(1.-max(f,0.))));
      if(u[23]>0.)return show(c,on?1.:0.);
      return on?c:float4(0.,0.,0.,here().a);''',
    't:grunge': '''float4 c=here();float n=20.*normal(P,(uint)u[2])+(raw(aux,int2(P.x,0)).r>.95?120.:0.);
      return show(float4(cut(c.rgb+u[1]*n),c.a),u[0]);''',
}

WIPES = {
    'linear_wipe': 'x*.88+y*.12',
    'clock_wipe': 'fract(atan2(y-.5,x-.5)/TAU+.25+1.)',
    'radial_wipe': 'length(float2(x,y)-.5)*sqrt(2.)',
    'star_wipe': 'length(float2(x,y)-.5)*(1.+.45*sin(5.*atan2(y-.5,x-.5)))',
    'neon_wipe': 'x*.76+y*.24',
    'soft_wipe': 'x+sin(y*5.)*.11*u[1]',
    'panel_wipe': '(floor(x*5.)+(u[1]>.5?y:1.-y))/5.',
    'plateau_wipe': '(x+.38*abs(y-.5))*.85',
    'stretch_wipe': 'sqrt(x)*(.88+.12*y)',
    'louver': 'fract(y*7.)*.78+x*.22',
    'slice_wipe': 'int(y*8.)%2==0?x:1.-x',
    'wave_wipe': 'x+.12*sin(y*15.+x*3.)*u[1]',
    'page_peel': '(x+y*.67+sin(x*PI)*.07)/1.67',
    'frame_wipe': 'max(abs(x-.5)*2.,abs(y-.5)*2.)',
    'mirror_wipe': 'abs(x-.5)*2.',
    'shape_dissolve': 'length(float2(fract(x*11.)-.5,fract(y*7.)-.5))*1.415',
    'shape_flow': '.64*x+.36*((sin(14.*y+9.*x)+1.)/2.)',
    'stripe': '.6*x+.4*fract(x*5.+y*2.)',
    'turbulent_dissolve': 'clamp(.5+turb0(float2(x,y),3.,0.)/2.2,0.,1.)',
}
for _name, _field in WIPES.items():
    _rim = ('c.rgb=cut(c.rgb+exp(-e*e*3.)*u[3]*float3(200.,135.,245.));' if _name in ('page_peel', 'neon_wipe', 'stripe') else '')
    BODIES['t:' + _name] = f'float f={_field},e=(u[0]-f)/u[2];float4 c=here();{_rim}return show(c,clamp(.5+e,0.,1.));'

# The same arithmetic on every pixel: nothing but u[0] = 强度 and the phase numbers.
_LENS_PLAIN = {'vignette', 'chromatic_lens', 'mirror_tiles', 'fish_eye', 'bulge', 'pinch', 'edge_ink', 'emboss'}
_PHASED = {'wave_warp', 'heat_haze', 'rolling_shutter', 'ripple', 'light_leak_fx', 'rays_fx', 'film_grain'}


def fragment(program):
    """The complete fragment shader of one pass."""
    clear, program = program.startswith('clear:'), program.removeprefix('clear:')
    if program.startswith('look:'):
        from .looks_shaders import fragment as look
        return look(program)
    raw = program.startswith('raw:')
    return f'#define CLEAR {"true" if clear else "false"}\n' + HEAD + 'float4 body(){' + BODIES[program] + '}' + (RAW_TAIL if raw else TAIL)


@dataclass
class Plan:
    """What the GPU does with one picture: ``passes`` in order, ``tables`` they read, the size that comes out."""
    size: tuple
    opaque: bool = True
    passes: list = field(default_factory=list)
    tables: dict = field(default_factory=dict)
    current: str = 'in'

    def run(self, program, *numbers, src=None, aux=None, aux2=None, base=None, size=None, real=False, blend=1.):
        if len(numbers) > UNIFORMS:
            raise ValueError(program)
        name = f'p{len(self.passes)}'
        if not self.opaque and (blend < 1 or 'CLEAR' in BODIES.get(program, '') or 'joined' in BODIES.get(program, '')):
            program = 'clear:' + program
        self.passes.append((program, tuple(float(n) for n in numbers), src or self.current, aux, aux2,
                            base or self.current, tuple(size or self.size), bool(real), float(blend), name))
        return name

    def source(self, src=None):
        """What an averaging pass reads: the picture itself, or with transparency its premultiplied copy."""
        return (src or self.current) if self.opaque else self.run('premultiply', src=src)

    def table(self, array):
        name = f't{len(self.tables)}'
        self.tables[name] = np.ascontiguousarray(array)
        return name

    # ---- blurs on a reduced copy: the same spread at a few taps
    def _reduced(self, src, factor, size):
        width, height = size
        low = max(1, math.ceil(width / factor)), max(1, math.ceil(height / factor))
        if factor == 1:
            return src, low
        return self.run('shrink', width / low[0], height / low[1], 0, 0, max(1, min(8, factor // 2)), src=src, size=low), low

    def gauss(self, sigma, src=None, size=None):
        src, factor = src or self.current, 1
        while sigma / factor > 4.5 and factor < 32:
            factor *= 2
        src, low = self._reduced(src, factor, size or self.size)
        sigma = max(.05, sigma / factor)
        reach = max(1, math.ceil(sigma * 3))
        return self.run('gauss', 0, 1, sigma, reach, size=low,
                        src=self.run('gauss', 1, 0, sigma, reach, src=src, size=low))

    def box(self, radius, src=None):
        src, factor = src or self.current, 1
        while radius / factor > 10 and factor < 16:
            factor *= 2
        src, low = self._reduced(src, factor, self.size)
        radius = max(0., ((2 * radius + 1) / factor - 1) / 2)
        return self.run('box', 0, 1, radius, size=low, src=self.run('box', 1, 0, radius, src=src, size=low))


def affine_numbers(size, scale=1., rotation=0., shift=(0., 0.), aspect=1.):
    """``video_effects_engine._affine``'s six PIL coefficients."""
    width, height = size
    cosine, sine = math.cos(rotation), math.sin(rotation)
    center_x, center_y = width * (.5 + shift[0]), height * (.5 + shift[1])
    first, second = cosine / (scale * aspect), sine / (scale * aspect)
    third, fourth = -sine / scale, cosine / scale
    return (first, second, width / 2 - first * center_x - second * center_y,
            third, fourth, height / 2 - third * center_x - fourth * center_y)


def _signal(plan, key, params, phase, mix=1., history=None):
    """The last pass of one signal effect (``video_effects_engine._signal``)."""
    width, height = plan.size
    amount = params['amount']
    seed = params['seed'] + int(phase * 36)
    rng = np.random.default_rng(seed)
    if key == 'jpeg_glitch':
        quality = params['quality']
        scale = 50 / quality if quality < 50 else 2 - quality / 50
        rows, cols = -(-height // 8), -(-width // 8)
        mask = rng.random((rows, cols, 1)) < .05 + .48 * amount
        offsets = rng.integers(-7, 8, (rows, cols, 3))
        table = plan.table(np.concatenate([offsets, mask], axis=2).astype(np.float32))
        whole = (cols * 8, rows * 8)
        rows_done = plan.run('raw:dct_rows', size=whole, real=True)
        coded = plan.run('raw:dct_columns', scale, round(3 * amount), src=rows_done, aux=table, size=whole, real=True)
        return plan.run('idct_rows', src=plan.run('raw:idct_columns', src=coded, size=whole, real=True), blend=mix)
    if key == 'datamosh':
        side = max(4, int(width / 18))
        blocks = (math.ceil(height / side), math.ceil(width / side))
        moves = np.stack([rng.random(blocks) for _ in range(3)] + [np.ones(blocks)], axis=-1).astype(np.float32)
        return plan.run('datamosh', amount, side, aux=history or plan.current, aux2=plan.table(moves), blend=mix)
    if key in ('jlitch', 'digital_glitch'):
        band = max(2, height // (23 if key == 'jlitch' else 9))
        rows = math.ceil(height / band)
        shifts = (rng.random(rows) - .5) * (rng.random(rows) > .38)
        return plan.run(key, amount, band, aux=plan.table(shifts.astype(np.float32)[:, None]), blend=mix)
    numbers = {'crt': (amount,), 'rgb_split': (max(1, round(width * .028 * amount)),),
               'interlace': (max(1, round(width * .03 * amount)),), 'tracking': (amount, phase % 1),
               'vhs': (amount, phase, max(1, round(width * .012)), seed % 65521)}.get(key)
    return None if numbers is None else plan.run(key, *numbers, blend=mix)


def _rgb(text):
    return tuple(int(text[index:index + 2], 16) for index in (1, 3, 5))


def _effect(plan, name, values, phase, seconds, history, canvas):
    """Append one effect; False when only the CPU can draw it."""
    preset = CATALOG[name]
    width, height = plan.size
    amount, mix = values.get('amount', 0.), values['mix']
    least = min(width, height)
    if preset.family == 'canvas':
        return _portrait(plan, amount, mix, canvas)
    if not mix:
        return True
    run = plan.run
    out = None
    if preset.family in ('signal', 'jpeg'):
        out = _signal(plan, name, values, phase, mix, history)
    elif preset.family == 'color':
        if name == 'contrast':
            out = run(name, amount, 1 + amount * .95, aux=run('raw:mean_light', size=(1, 1), real=True), blend=mix)
        else:
            extra = {'exposure': 1 + amount * .95, 'saturation': 1 + amount * 1.7,
                     'posterize': 2 ** (8 - max(2, 7 - int(4 * amount))), 'solarize': int(185 - 85 * amount),
                     'hue_rotate': int(128 * amount)}.get(name, 0)
            out = run(name, amount, extra, blend=mix)
    elif preset.family == 'lens':
        radius = max(.65, least * .045 * amount)
        if name in _LENS_PLAIN:
            out = run(name, amount, blend=mix)
        elif name == 'gaussian_blur':
            out = run('blurred', aux=plan.gauss(radius, src=plan.source()), blend=mix)
        elif name == 'box_blur':
            out = run('blurred', aux=plan.box(radius * 1.5, src=plan.source()), blend=mix)
        elif name == 'sharpen':
            out = run(name, amount, round(250 * amount) / 100, aux=plan.gauss(radius / 2, src=plan.source()), blend=mix)
        elif name in ('bloom', 'tilt_shift'):
            out = run(name, amount, aux=plan.gauss(radius * 2, src=plan.source()), blend=mix)
        elif name == 'pencil':
            out = run(name, amount, aux=plan.gauss(radius, src=run('gray')), blend=mix)
        elif name == 'halftone':
            out = run(name, amount, max(3., least * .045), blend=mix)
        elif name == 'mosaic':
            out = _mosaic(plan, max(2, int(radius * 2.5)), 'cells', blend=mix)
    elif preset.family == 'motion':
        cycle = phase * math.tau
        sine, cosine = math.sin(cycle), math.cos(cycle)
        if name in _PHASED:
            out = run(name, amount, cycle, sine, int(phase * 48), blend=mix)
        else:
            pose = {
                'elastic_bounce': lambda: dict(scale=1.08, shift=(0, -.18 * amount * abs(math.sin(cycle * 1.5)))),
                'impact_pop': lambda: dict(scale=1 + amount * .42 * math.exp(-phase * 2) * math.sin(phase * 14 + .8)),
                'impact_shake': lambda: dict(scale=1 + .12 * amount, shift=(.055 * amount * math.sin(cycle * 7),
                                                                            .045 * amount * math.cos(cycle * 9))),
                'motion_tween': lambda: dict(scale=.88 + .27 * phase, rotation=(phase - .5) * .35 * amount,
                                             shift=((phase - .5) * .24, 0)),
                'slow_zoom': lambda: dict(scale=1 + (.05 + .32 * phase) * amount),
                'pendulum': lambda: dict(scale=1.08, rotation=.26 * amount * sine),
                'film_jitter': lambda: dict(scale=1.025, rotation=.014 * sine,
                                            shift=(.018 * cosine, .035 * math.sin(cycle * 2.3) * amount)),
            }.get(name)
            if pose is not None:
                out = run('affine', *affine_numbers(plan.size, **pose()), 255 if plan.opaque else 0, src=plan.source(), blend=mix)
    elif preset.family == 'pro':
        out = _pro(plan, name, values, phase, mix)
    elif preset.family == 'text':
        from .video_effects_engine import text_mask
        mask = np.asarray(text_mask(name, plan.size, values, phase))
        out = run('ink', *_rgb(values['color']), aux=plan.table(mask), blend=mix)
    elif preset.family == 'particles':
        from .video_effects_engine import particle_planes
        far, near, blur = particle_planes(name, plan.size, values, phase)
        out = run('planes', aux=plan.gauss(blur, src=plan.table(np.asarray(far))), aux2=plan.table(np.asarray(near)), blend=mix)
    elif name == 'solid_color':
        out = run(name, *_rgb(values['color']), blend=mix)
        plan.opaque = plan.opaque or mix >= 1
    elif name == 'gradient_color':
        angle = math.radians(values['angle'])
        out = run(name, *_rgb(values['color']), *_rgb(values['end_color']), math.cos(angle), math.sin(angle), blend=mix)
        plan.opaque = plan.opaque or mix >= 1
    if out is None:
        return False
    plan.current = out
    return True


def _pro(plan, key, values, phase, mix):
    """The 2026-12-09 effects (``video_effects_engine._pro``)."""
    from . import video_effects_engine as engine
    run = plan.run
    amount, cycle = values.get('amount', 0.), phase * math.tau
    if key == 'turbulent_displace':
        return run(key, amount, cycle, 2.5 / values['size'], blend=mix)
    if key == 'wave_warp_pro':
        angle = math.radians(values['angle'])
        return run(key, amount, cycle, values['waves'], math.cos(angle), math.sin(angle), blend=mix)
    if key == 'lens_distortion':
        k = values['distortion']
        return run(key, k, 1 + .7 * max(0., k), blend=mix)
    if key == 'echo_trail':
        steps = engine.echo_steps(plan.size, values, phase)
        return run(key, len(steps), values['decay'], *(value for step in steps for value in step), src=plan.source(), blend=mix)
    if key in ('radial_blur_fx', 'zoom_blur_fx'):
        scales, turns = engine.smear_taps(key, amount)
        return run('smear_fx', *scales, *turns, src=plan.source(), blend=mix)
    if key == 'directional_blur_fx':
        angle, reach = math.radians(values['angle']), amount * min(plan.size) * .06
        return run('line_blur', reach * math.cos(angle), reach * math.sin(angle), src=plan.source(), blend=mix)
    if key == 'glow_pro':
        source = run('glow_source', values['threshold'], *_rgb(values['color']))
        blurred = plan.gauss(engine.glow_sigma(plan.size, values['radius']), src=source)
        return run(key, 2 * amount, aux=blurred, blend=mix)
    if key == 'edge_glow':
        edges = run('edge_mask', src=plan.source())
        blurred = plan.gauss(engine.edge_sigma(plan.size, values['radius']), src=edges)
        return run(key, amount, *_rgb(values['color']), aux=blurred, aux2=edges, blend=mix)
    if key == 'zoom_mosaic':
        return _mosaic(plan, engine.zoom_mosaic_side(plan.size, amount, phase), 'cells', blend=mix)
    if key == 'rgb_jitter':
        return run(key, *engine.jitter_offsets(plan.size, values, phase), blend=mix)
    if key == 'old_film':
        gain, scratches, specks = engine.old_film_tables(plan.size, values, phase)
        return run(key, amount, gain, aux=plan.table(scratches), aux2=plan.table(specks), blend=mix)
    return None


def _mosaic(plan, side, program, *numbers, blend=1.):
    width, height = plan.size
    grid = max(1, width // side), max(1, height // side)
    small = plan.run('shrink', width / grid[0], height / grid[1], 0, 0, max(2, min(12, side // 2)), src=plan.source(), size=grid)
    return plan.run(program, *numbers, aux=small, blend=blend)


def _portrait(plan, amount, mix, canvas):
    """竖屏虚化转横屏: the picture inside a blurred copy of itself, on a canvas of another shape."""
    from .video_effects_engine import _wide_canvas
    width, height = plan.size
    canvas = tuple(canvas or (_wide_canvas(height) if width < height else plan.size))
    ratio, wanted = width / height, canvas[0] / canvas[1]
    if ratio > wanted:
        fit = canvas[0], max(1, round(height / width * canvas[0]))
        crop_w, crop_h = height * wanted, height
    else:
        fit = (max(1, round(width / height * canvas[1])), canvas[1]) if ratio != wanted else canvas
        crop_w, crop_h = width, width / wanted
    sigma = max(1., min(canvas) * (.025 + .11 * amount))
    factor = 1
    while sigma / factor > 4.5 and factor < 32:
        factor *= 2
    low = max(1, math.ceil(canvas[0] / factor)), max(1, math.ceil(canvas[1] / factor))
    step = crop_w / low[0], crop_h / low[1]
    source = plan.source()
    small = plan.run('shrink', *step, (width - crop_w) / 2, (height - crop_h) / 2,
                     max(1, min(10, math.ceil(max(step) / 2))), src=source, size=low)
    sigma, reach = sigma / factor, math.ceil(sigma / factor * 3)
    blurred = plan.run('gauss', 0, 1, sigma, reach, size=low, src=plan.run('gauss', 1, 0, sigma, reach, src=small, size=low))
    plan.current = plan.run('portrait', (canvas[0] - fit[0]) // 2, (canvas[1] - fit[1]) // 2, *fit, mix,
                            max(1, min(6, math.ceil(max(width / fit[0], height / fit[1])))), src=source, aux=blurred, size=canvas)
    plan.size = canvas
    return True


def stack_plan(plan, entries, progress, *, seconds=0., history=None, canvas=None):
    """Append ``entries`` (an fxStack); returns how many were taken (the CPU has to draw the next one)."""
    progress = min(1., max(0., float(progress)))
    for index, entry in enumerate(entries):
        preset = CATALOG.get(entry.get('id'))
        if not preset or preset.kind != 'effect' or not entry.get('enabled', True):
            continue
        values = sample_parameters(preset, entry.get('params'), entry.get('keyframes'), progress)
        if not _effect(plan, preset.id, values, progress * values.get('speed', 1.), seconds, history, canvas):
            return index
    return len(entries)


# ---------------------------------------------------------------- transitions
def _move(plan, name, incoming, progress, values, mask, last):
    """``video_effects_engine._move_layer``."""
    extent = progress if not incoming else progress - 1
    pulse, power, angle = math.sin(math.pi * progress), values['amount'], math.radians(values['angle'])
    shift = extent * (.55 + .45 * power)
    horizontal, vertical = math.cos(angle), math.sin(angle)
    scale, rotation, aspect, offset = 1., 0., 1., (0., 0.)
    source = plan.current
    if name in ('film_roll', 'fold_motion', 'block_motion', 'split_slide', 'spin_3d', 'spinback_3d', 'roll_3d'):
        return last('t:' + name, extent, pulse, power, shift, 0, 0, 0, mask)
    if name == 'rgb_whip':
        return last('t:rgb_whip', extent, .12 * pulse * power, .025 * pulse * power, horizontal, vertical * .22, 0, 0, mask)
    if name == 'blinds_switch':
        return last('t:blinds_switch', progress, power, 0, 0, 0, 0, 0, mask)
    if name in ('impact_push', 'impact_whip', 'travel_motion', 'stretch_slide'):
        offset = (extent * horizontal, extent * vertical)
        if name == 'impact_whip':
            offset = (math.copysign(abs(extent) ** .7, extent) * horizontal, extent * .22 * vertical)
            source = plan.run('t:offset_blend', round(plan.size[0] * .08 * pulse * power))
        if name == 'travel_motion':
            offset = (shift * .75 * horizontal, shift * (.6 + vertical * .4))
            scale += .24 * pulse
        if name == 'stretch_slide':
            aspect += .8 * pulse * power
    elif name == 'impact_spin':
        rotation, scale = extent * (1.6 + power * 2), scale + pulse * .45
    elif name == 'impact_zoom':
        scale = math.exp(extent * (.65 + power))
    elif name == 'spring_motion':
        offset = (shift * .25, extent * (.46 + power * .2) + pulse * math.sin(progress * 13) * .23)
    elif name == 'pop_motion':
        scale = max(.08, 1 + extent * (.82 + power * .1) + math.sin(progress * 11) * pulse * .2)
    elif name == 'shake_transition':
        offset = (math.sin(progress * 51) * pulse * power * .16, math.cos(progress * 73) * pulse * power * .085)
        scale += .24 * pulse
    elif name == 'tween_transition':
        offset, rotation, scale = (shift * .36 * horizontal, shift * .25 * vertical), extent * .27, scale + extent * .34
    elif name == 'pull_motion':
        scale = math.exp(-abs(extent) * (.85 + power * .5))
    elif name == 'roll_slide':
        rotation, offset = extent * (.85 + power), (shift * .68, 0)
    elif name == 'motion_camera':
        rotation, scale = extent * .38, math.exp(abs(extent) * (.62 + power))
        offset = (shift * .42, shift * -.16)
    elif name == 'flip_motion':
        aspect, offset = max(.045, abs(math.cos(extent * math.pi / 2))), (shift * .31, 0)
    elif name == 'elastic_zoom_cut':
        if incoming:
            settle = min(1., max(0., (progress - .45) / .55))
            scale = 1 + (.45 + .3 * power) * math.exp(-4.5 * settle) * abs(math.cos(10 * settle))
        else:
            scale = 1 + (.9 + .6 * power) * progress * progress
    else:
        return None
    if name not in ('impact_push', 'travel_motion', 'impact_whip', 'stretch_slide', 'tween_transition', 'elastic_zoom_cut'):
        offset = (offset[0] + .09 * extent * math.sin(angle), offset[1] + .05 * extent * math.sin(angle))
    return last('t:move', *affine_numbers(plan.size, scale, rotation, offset, aspect), 0, mask, src=plan.source(source))


def _optical(plan, name, progress, values, last, incoming=False):
    """``video_effects_engine._optical_layer``."""
    width, height = plan.size
    least, power, soft = min(width, height), values['amount'], values['softness']
    pulse = math.sin(math.pi * progress) * power
    if name == 'film_burn':
        return last('t:film_burn', progress, power, .02 + soft * .3)
    if name == 'iris_punch':
        scale = 1 + .4 * power * (1 - progress) ** 2 if incoming else 1 + .5 * power * progress ** 2
        zoomed = plan.run('affine', *affine_numbers(plan.size, scale), 0, src=plan.source())
        return last('t:iris', progress, pulse, .02 + soft * .35, src=zoomed)
    if name == 'impact_dissolve':
        return last('t:plain', progress ** (1.35 - power * .5 + soft * .3))
    if name == 'film_dissolve':
        return last('t:gain', math.sin(progress * math.pi / 2) ** (1.3 - soft * .3), 1 + pulse * .10)
    if name == 'blur_dissolve':
        return last('t:blurred', progress, aux=plan.gauss(max(.05, least * pulse * (.04 + .06 * soft)), src=plan.source()))
    if name in ('impact_flash', 'dip_black', 'dip_color'):
        tint = {'impact_flash': (255, 255, 255), 'dip_black': (0, 0, 0), 'dip_color': (78, 39, 94)}[name]
        return last('t:tint', progress ** 1.4, *tint, min(1., pulse ** (2 + soft) * 1.6))
    if name in ('burn_alpha', 'burn_white', 'burn_chroma', 'luma_fade'):
        return last('t:burn', progress, power, .03 + soft * .8,
                    ('burn_alpha', 'burn_white', 'burn_chroma', 'luma_fade').index(name))
    if name in ('rays', 'flare', 'light_sweep', 'chroma_leaks', 'light_leaks'):
        return last('t:light', progress, pulse, soft, ('rays', 'flare', 'light_sweep', 'chroma_leaks', 'light_leaks').index(name))
    if name == 'add_dissolve':
        return last('t:add_dissolve', progress ** .82, pulse)
    if name == 'glow_transition':
        return last('t:glow_transition', progress, pulse, aux=plan.gauss(2 + pulse * 6, src=plan.source()))
    if name == 'phosphor':
        return last('t:phosphor', progress, pulse)
    if name == 'lens_blur':
        return last('t:blurred', progress, aux=plan.box(1 + pulse * least * .12, src=plan.source()))
    steps = (-1, -.5, 0, .5, 1)
    if name == 'directional_blur':
        return last('t:directional_blur', progress, 0, *(round(s * pulse * width * .13) for s in steps),
                    *(round(s * pulse * height * .027) for s in steps), src=plan.source())
    if name == 'radial_blur':
        return last('t:smear', progress, 0, *([1 + .09 * pulse] * 5), *(s * pulse * .19 for s in steps), src=plan.source())
    if name == 'zoom_smear':
        return last('t:smear', progress, 0, *(1 + abs(s) * pulse * .48 for s in steps), *([0] * 5), src=plan.source())
    if name == 'solar_transition':
        return last('t:solar_transition', progress, pulse, round(225 - pulse * 150))
    return None


def _break(plan, name, progress, values, pulse, last):
    seed = values['seed']
    width, height = plan.size
    if name in ('impact_glitch', 'vhs_damage', 'impact_chaos'):
        key = {'impact_glitch': 'jlitch', 'vhs_damage': 'vhs', 'impact_chaos': 'datamosh'}[name]
        torn = _signal(plan, key, dict(amount=pulse, seed=seed), progress)
        if name == 'impact_chaos':
            torn = plan.run('t:tv_power', *affine_numbers(plan.size, 1 + pulse * .24, math.sin(progress * 39) * pulse * .18),
                            0, 1., src=plan.source(torn))
        return last('t:plain', progress, src=torn)
    if name == 'pixel_transition':
        side = max(2, round(pulse * min(width, height) * .12))
        return last('t:plain', progress, src=_mosaic(plan, side, 'cells'))
    if name == 'tv_power':
        size = max(.032, 1 - pulse ** 2)
        return last('t:tv_power', *affine_numbers(plan.size, size, aspect=1 / size), 0, progress ** 2, src=plan.source())
    if name in ('liquid', 'glass'):
        return last('t:' + name, progress, pulse, seed)
    if name == 'grunge':
        columns = np.random.default_rng(seed + int(progress * 27)).random((1, width)).astype(np.float32)
        return last('t:grunge', progress, pulse, (seed + int(progress * 27)) % 65521, aux=plan.table(columns))
    if name == 'flicker':
        return last('t:gain', progress, max(0., 1 + pulse * (.45 + math.cos(progress * 49 + seed) * .8)))
    if name == 'kaleido_transition':
        return last('t:plain', progress, src=plan.run('mirror_tiles', pulse))
    return None


def transition_plan(plan, name, incoming, progress, params=None, keyframes=None):
    """Append one side of a transition; False when only the CPU can draw it."""
    preset = CATALOG[name]
    progress = min(1., max(0., float(progress)))
    if progress in (0., 1.):
        if incoming == bool(progress):
            return True
        plan.current = plan.run('solid_color', 0, 0, 0, blend=1.)
        plan.current = plan.run('t:plain', *([0.] * 23), 1.)
        plan.opaque = False
        return True
    values = sample_parameters(preset, params, keyframes, progress)
    pulse = math.sin(progress * math.pi) * values['amount']

    def last(program, *numbers, **inputs):
        numbers = (*numbers, *([0.] * (UNIFORMS - 1 - len(numbers))), float(incoming))
        return plan.run(program, *numbers, **inputs)
    if preset.family == 'move':
        from .video_effects_engine import move_mask
        out = _move(plan, name, incoming, progress, values, move_mask(name, progress), last)
    elif preset.family == 'optical':
        out = _optical(plan, name, progress, values, last, incoming)
    elif preset.family == 'wipe':
        amount = values['amount']
        out = last('t:' + name, progress, amount, .004 + values['softness'] * (.4 + .6 * amount), pulse) if name in WIPES else None
    elif preset.family == 'break':
        out = _break(plan, name, progress, values, pulse, last)
    else:
        out = None
    if out is None:
        return False
    plan.current = out
    plan.opaque = plan.opaque and not incoming and name != 'burn_alpha'
    return True
