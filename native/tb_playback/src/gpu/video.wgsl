// R8 (Y) and RG8 (Cb,Cr) views can be either planes of a single shared
// resource or two software-upload textures. All outputs are display-referred.
struct Varying {
    @builtin(position) position: vec4f,
    @location(0) uv: vec2f,
}
@vertex fn vs(@builtin(vertex_index) idx: u32) -> Varying {
    let uv = vec2f(f32((idx << 1u) & 2u), f32(idx & 2u));
    return Varying(vec4f(uv * vec2f(2.,-2.) + vec2f(-1.,1.),0.,1.), uv);
}

@group(0) @binding(0) var luma: texture_2d_array<f32>;
@group(0) @binding(1) var chroma: texture_2d_array<f32>;
@group(0) @binding(2) var bilinear: sampler;
struct Matrix {
    y: vec4f, // luma offset and scale, chroma offset and scale
    uv: vec4f, // R<-Cr, G<-Cb, G<-Cr, B<-Cb
    crop: vec4f, // visible/coded and half a luma texel
}
@group(0) @binding(3) var<uniform> m: Matrix;

struct Cover { bounds:vec4f, color:vec4f }
struct Placement {
    horizontal:vec4f, vertical:vec4f, crop:vec4f,
    covers:array<Cover,16>
}
@group(0) @binding(5) var<uniform> placement:Placement;

@fragment fn video(in: Varying) -> @location(0) vec4f {
    let point = vec3f(in.uv,1.);
    let src = vec2f(dot(placement.horizontal.xyz,point),dot(placement.vertical.xyz,point));
    let coords = src * m.crop.xy;
    let y = (textureSample(luma, bilinear, min(coords,m.crop.xy-m.crop.zw), 0).r - m.y.x) * m.y.y;
    let c = (textureSample(chroma, bilinear, min(coords,m.crop.xy-2.*m.crop.zw), 0).rg - m.y.zz) * m.y.w;
    let rgb = y + vec3f(m.uv.x * c.y, dot(m.uv.yz, c), m.uv.w * c.x);
    if (placement.vertical.w < 0.) { return vec4f(0.,0.,0.,1.); }
    if (any(src < placement.crop.xy) || any(src >= placement.crop.zw)) { discard; }
    for(var i=0u; i<u32(placement.vertical.w); i++) {
        let mask=placement.covers[i];
        if (all(src>=mask.bounds.xy) && all(src<mask.bounds.zw)) {
            return vec4f(mask.color.rgb,1.);
        }
    }
    let a=placement.horizontal.w;
    return vec4f(rgb*a,a);
}

@group(0) @binding(4) var layer: texture_2d<f32>;
// Overlay data is already premultiplied BGRA, mapped to RGBA by its view.
@fragment fn overlay(in: Varying) -> @location(0) vec4f {
    return textureSample(layer, bilinear, in.uv);
}
