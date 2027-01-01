// All glyphs, vector panels, marks and particles share one instanced pass.
// Linear filtering is applied to coverage, never to straight-alpha RGB.
struct Quad {
    origin: vec4f,
    basis: vec4f,
    atlas: vec4f,
    params: vec4f,
    unit: vec4f,
    ink: vec4f,
    effect: vec4f,
    light: vec4f,
    aux: vec4f,
    extra: vec4f,
    ids: vec4u,
}
struct Brush {
    colors: array<vec4f,8>,
    stops: array<vec4f,2>,
    data: vec4f,
}
struct Vertex {
    @builtin(position) position: vec4f,
    @location(0) local: vec2f,
    @location(1) @interpolate(flat) index: u32,
    @location(2) @interpolate(flat) fade: f32,
}

@group(0) @binding(0) var<storage, read> quads: array<Quad>;
@group(0) @binding(1) var<storage, read> brushes: array<Brush>;
@group(0) @binding(2) var glyphs: texture_2d<f32>;
@group(0) @binding(3) var soft: texture_2d<f32>;
@group(0) @binding(4) var bilinear: sampler;
@group(0) @binding(5) var<uniform> viewport: vec4f;

@group(0) @binding(6) var stroke_distance: texture_2d<f32>;
@group(0) @binding(7) var glyph_colors: texture_2d<f32>;

fn noise(seed: u32) -> f32 {
    var h = (seed ^ (seed >> 16u)) * 0x7feb352du;
    h = (h ^ (h >> 15u)) * 0x846ca68bu;
    return f32((h ^ (h >> 16u)) & 0x00ffffffu) / 16777216.0;
}

fn particle(q: Quad) -> vec4f {
    let seed = q.ids.w;
    let mode = q.ids.z;
    let t = q.extra.x;
    let a = noise(seed);
    let b = noise(seed+1u);
    let phase = 6.2831853 * noise(seed+2u);
    let speed = 0.15 + 0.27 * noise(seed+3u);
    let u = t * speed;
    var y = fract(b + u);
    var x = fract(a + q.extra.y*u*0.62 + 0.046*sin(phase+t));
    var opacity = sin(3.14159265*y) * (0.75+0.25*cos(phase+t*3.4));
    if mode == 5u {
        let d = y*0.47;
        x = 0.5 + d*cos(phase);
        y = 0.5 + d*sin(phase);
    } else if mode == 3u {
        x = fract(a + u*1.2);
        y = b;
        opacity = 0.45+0.35*cos(phase+t*5.0);
    } else if mode == 8u {
        y = 0.7 + sin(6.283*x+t*1.7)*0.12 + 0.1*b;
    } else if mode != 1u && mode != 7u {
        y = 1.0-y;
    }
    let radius = max(1.5,q.extra.z*(0.017 + 0.037*noise(seed+8u)));
    return vec4f(vec2f(x,y)*(q.basis.zw-vec2f(radius)),radius,opacity);
}

@vertex
fn vertex(@builtin(vertex_index) v: u32, @builtin(instance_index) i: u32) -> Vertex {
    let uv = array<vec2f,6>(vec2f(0,0),vec2f(1,0),vec2f(0,1),
                            vec2f(0,1),vec2f(1,0),vec2f(1,1))[v];
    let q = quads[i];
    var o: Vertex;
    o.index = i;
    o.local = uv*q.basis.zw;
    o.fade = 1.0;
    var point = o.local;
    var offset = vec2f(0.0);
    if q.ids.y == 8u {
        let p = particle(q);
        point = p.xy + p.z*uv;
        o.local = uv;
        o.fade = p.w;
    } else if q.ids.y == 0u && q.ids.z > 0u {
        let cell = vec2i(floor((q.ink.xy+q.basis.zw*0.5)/q.extra.y));
        let seed = q.ids.w ^ (u32(cell.x)*33703u + u32(cell.y)*76753u);
        let k = clamp((1.0-q.extra.x)*1.42-noise(seed)*0.42,0.0,1.0);
        let side = select(-1.0,1.0,q.ink.x>q.ink.z*0.5);
        let drift = vec2f(noise(seed+1u)-0.5,noise(seed+2u));
        var delta = vec2f(3.0*drift.x,-1.7-6.0*drift.y);
        if q.ids.z == 2u { delta = vec2f(drift.x, 1.5+3.7*drift.y); }
        if q.ids.z == 3u { delta = vec2f(side*(3.0+4.0*drift.y),drift.x*1.5); }
        offset = q.extra.y*q.extra.z*q.extra.w*k*k*delta;
        o.fade = 1.0-smoothstep(0.35,1.0,k);
    }
    let px = q.origin.xy + q.origin.zw*point.x + q.basis.xy*point.y + offset;
    o.position = vec4f(px*viewport.xy + vec2f(-1.0,1.0),0.0,1.0);
    return o;
}

fn paint(index:u32, pt:vec2f, size:vec2f) -> vec4f {
    let data = brushes[index].data;
    if data.x <= 1.0 { return brushes[index].colors[0]; }
    let centered = pt-size*0.5;
    var v = 0.5 + dot(centered,data.zw)/max(0.001,dot(abs(data.zw),size));
    if data.y>0.0 { v = length(centered)/max(0.001,max(size.x,size.y)*0.5*data.y); }
    var prior = brushes[index].colors[0];
    var prev = brushes[index].stops[0].x;
    for (var j=1u; j<u32(data.x); j++) {
        let next = brushes[index].colors[j];
        let stop = brushes[index].stops[j/4u][j%4u];
        if v <= stop {
            return mix(prior,next,clamp((v-prev)/max(0.000001,stop-prev),0.0,1.0));
        }
        prev=stop;
        prior=next;
    }
    return prior;
}

fn glyph_uv(q:Quad, p:vec2f) -> vec2f {
    // Quantize *local* coordinates first so atlas relocation cannot change
    // bilinear weights when a random-access frame is rendered from a cold cache.
    let texel=q.atlas.xy+round(p*256.0)/256.0;
    return clamp(texel,q.params.yz+vec2f(0.5),vec2f(q.params.w,q.light.w)-vec2f(0.5))*viewport.z;
}

fn glyph_alpha(q:Quad, uv:vec2f) -> f32 {
    let mask=textureSampleLevel(glyphs,bilinear,uv,0.0);
    var alpha=mask.r;
    if q.atlas.z>=0.0 {
        alpha=textureSampleLevel(soft,bilinear,uv,0.0)[u32(q.atlas.z)];
    } else if q.atlas.w!=0.0 {
        let d=textureSampleLevel(stroke_distance,bilinear,uv,0.0).rg;
        alpha=clamp(1.0+abs(q.atlas.w)-(d.r*255.0+d.g),0.0,1.0);
        if q.atlas.w<0.0 { alpha=max(0.0,alpha-mask.r); }
    }
    if q.light.y>0.0 && q.atlas.z<0.0 {
        alpha=mix(alpha,textureSampleLevel(soft,bilinear,uv,0.0)[u32(q.light.z)],q.light.y);
    }
    return alpha;
}

fn edge_distance(centered:vec2f, size:vec2f, radius:f32, cut:bool) -> f32 {
    let r=min(min(size.x,size.y)*0.5,radius);
    let a=centered-0.5*size;
    if cut { return max(max(a.x,a.y),(a.x+a.y+r)*0.70710678); }
    let d=a+vec2f(r);
    return min(max(d.x,d.y),0.0)+length(max(d,vec2f(0.0)))-r;
}

@fragment
fn fragment(v:Vertex) -> @location(0) vec4f {
    let q=quads[v.index];
    let kind=q.ids.y;
    let size=q.basis.zw;
    let pt=v.local;
    let centered=abs(pt-size*0.5);
    var alpha=q.params.x*v.fade;
    var color=paint(q.ids.x,q.ink.xy+pt,q.ink.zw);
    if kind==0u {
        let uv=glyph_uv(q,pt);
        alpha*=glyph_alpha(q,uv);
        if q.atlas.z <= -2.0 {
            // The mask already supplies coverage, including animation blur.
            // Sample in premultiplied space before applying text effects.
            let rgba=textureSampleLevel(glyph_colors,bilinear,uv,0.0);
            var base=rgba.rgb;
            var coverage=rgba.a;
            if q.atlas.z == -3.0 {
                coverage=textureSampleLevel(glyphs,bilinear,uv,0.0).r;
                base=min(base+rgba.a*color.rgb,vec3f(coverage));
            }
            let face=select(color.rgb,base/max(coverage,0.000001),coverage>0.0);
            color=vec4f(face,color.a);
        }
        let local=q.unit.xy+pt;
        let frac=local/max(q.unit.zw,vec2f(0.01));
        if q.effect.x<1.0 { alpha*=clamp((q.effect.x-frac.x)*q.unit.z+0.5,0.0,1.0); }
        if q.effect.y>0.0 { alpha*=clamp((frac.x-q.effect.y)*q.unit.z+0.5,0.0,1.0); }
        if q.effect.z>0.0 {
            let wipe=select(clamp(q.effect.z*q.unit.z-local.x+0.5,0.0,1.0),1.0,q.effect.z>=1.0);
            color=mix(color,q.aux,wipe);
        }
        let shine=1.0-smoothstep(0.0,0.115,abs(frac.x+0.22*(frac.y-0.5)-q.effect.w));
        color=vec4f(mix(color.rgb,vec3f(1.0),max(q.light.x,shine*0.92)),color.a);
    } else if kind==2u || kind==3u || kind==9u {
        let r=min(min(size.x,size.y)*0.5,q.params.y);
        let sd=edge_distance(centered,size,r,kind==3u);
        let aa=max(fwidth(sd),0.01);
        alpha*=clamp(0.5-sd/aa,0.0,1.0);
        if kind==9u {
            let rule=step(fract((pt.y+r)/(r*4.6+0.1)),0.042);
            color=vec4f(color.rgb*(1.0-rule*0.075),color.a);
        }
        if q.params.z>0.0 {
            color=mix(color,q.aux,clamp((sd+q.params.z)/aa+0.5,0.0,1.0));
        }
        alpha*=clamp(0.5*size.y*q.params.w-centered.y+0.5,0.0,1.0);
    } else if kind==4u {
        alpha*=1.0-smoothstep(0.38,1.05,length(centered/(size*0.5)));
    } else if kind==5u {
        let sweep=fract(q.light.w*0.55)*1.4-0.2;
        let distance=pt.x/size.x+pt.y*0.15/size.y-sweep;
        alpha*=0.23*step(fract(pt.y/max(2.,q.params.y*0.065)),0.32)+exp(-110.0*distance*distance);
    } else if kind==6u {
        let p=floor(pt/max(1.0,q.params.y*0.055));
        alpha*=select(0.,1.,(u32(p.x+p.y)&1u)==0u);
    } else if kind==7u {
        alpha*=select(0.65,1.,fract(pt.x/(q.params.y*0.22))>0.5);
    } else if kind==8u {
        if q.ids.z!=4u && q.ids.z!=7u {
            alpha*=1.0-smoothstep(0.22,0.5,length(pt-vec2f(0.5)));
        }
    }
    if (kind==5u || kind==6u) && q.ids.z!=0u {
        let sd=edge_distance(centered,size,q.params.z,q.ids.z==3u);
        alpha*=clamp(0.5-sd/max(fwidth(sd),0.01),0.0,1.0);
        alpha*=clamp(0.5*size.y*q.params.w-centered.y+0.5,0.0,1.0);
    }
    let a=clamp(alpha*color.a,0.0,1.0);
    return vec4f(color.rgb*a,a);
}
