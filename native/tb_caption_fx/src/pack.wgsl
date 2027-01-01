// Convert once, after source-over in RGBA16F. Transparent texels are
// canonical black, with no colour matte under anti-aliased edges.
@group(0) @binding(0) var src: texture_2d<f32>;
@group(0) @binding(1) var<storage,read_write> packed: array<u32>;
@group(0) @binding(2) var<uniform> region: vec4u;

fn straight(p:vec2u) -> vec4f {
    let c=textureLoad(src,p,0);
    if c.a < 0.5/255.0 { return vec4f(0.0); }
    return vec4f(clamp(c.rgb/c.a,vec3f(0.0),vec3f(1.0)),min(c.a,1.0));
}

@compute @workgroup_size(16,8)
fn rgba(@builtin(global_invocation_id) gid:vec3u) {
    if any(gid.xy>=region.zw) {return;}
    packed[gid.y*region.z+gid.x]=pack4x8unorm(straight(region.xy+gid.xy));
}

fn luma(c:vec3f) -> f32 { return dot(c,vec3f(0.2126,0.7152,0.0722)); }
fn chroma(p:vec4f) -> vec2f {
    // Box-filter in premultiplied space, normalizing by the sum of alphas.
    let rgb=p.rgb/max(0.00001,p.a);
    let y=luma(rgb);
    return vec2f(128.0/255.0)+(rgb.br-vec2f(y))*vec2f(0.5/0.9278,0.5/0.7874)*(224.0/255.0);
}

@compute @workgroup_size(8,8)
fn nv12a(@builtin(global_invocation_id) gid:vec3u) {
    let pos=gid.xy*vec2u(4u,2u);
    if any(pos>=region.zw) {return;}
    let pitch=(region.z+3u)/4u;
    let n=pitch*region.w;
    var pairs=array<vec4f,2>(vec4f(0.0),vec4f(0.0));
    for (var dy=0u;dy<2u;dy++){
        var y=vec4f(16.0/255.0);
        var a=vec4f(0.0);
        for (var i=0u;i<4u;i++){
            if pos.x+i<region.z {
                let at=pos+vec2u(i,dy);
                let c=straight(at);
                y[i]+=luma(c.rgb)*(219.0/255.0);
                a[i]=c.a;
                pairs[i/2u]+=vec4f(c.rgb*c.a,c.a);
            }
        }
        let j=(pos.y+dy)*pitch+gid.x;
        packed[j]=pack4x8unorm(y);
        packed[n+n/2u+j]=pack4x8unorm(a);
    }
    packed[n+gid.y*pitch+gid.x]=pack4x8unorm(vec4f(chroma(pairs[0]),chroma(pairs[1])));
}
