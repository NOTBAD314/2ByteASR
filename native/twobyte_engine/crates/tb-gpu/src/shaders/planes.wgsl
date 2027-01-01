// NV12 array views cover exactly one DXVA slice. All coordinates use the
// visible rectangle, never the extra rows added by the decoder allocator.
struct PlaneParams {
    size: vec2<f32>,
    coded: vec2<f32>,
    coeff: vec4<f32>,
    chroma: vec4<f32>,
}
@group(0) @binding(0) var video_y: texture_2d_array<f32>;
@group(0) @binding(1) var video_uv: texture_2d_array<f32>;
@group(0) @binding(3) var<uniform> c: PlaneParams;
@group(0) @binding(4) var<uniform> p: Params;

fn chroma_pixel(at: vec2<i32>) -> vec2<f32> {
    let pos = min(at, vec2<i32>(c.size * 0.5) - 1);
    return round(textureLoad(video_uv, pos, 0, 0).rg * 255.0);
}

// Avoid per-adapter sampler quantisation at half chroma positions.
fn chroma(xy: vec2<f32>) -> vec2<f32> {
    let lo = vec2<i32>(floor(xy));
    let f = fract(xy);
    let a = mix(chroma_pixel(lo), chroma_pixel(lo + vec2<i32>(1,0)), f.x);
    let b = mix(chroma_pixel(lo + vec2<i32>(0,1)), chroma_pixel(lo + 1), f.x);
    return (mix(a,b,f.y) - 128.0) / c.chroma.z;
}

// Keep source precision through contrast. Exposure operates on the same
// eight-bit input codes as the original W8 renderer, so a large gain cannot
// amplify a sub-code RGB difference into a visible tone shift. Fractional
// scale/rotation interpolates four *premultiplied, graded* samples.
fn pixel(xy: vec2<f32>) -> vec4<f32> {
    let at = clamp(xy, vec2<f32>(0.0), c.size - 1.0);
    let y = (round(textureLoad(video_y, vec2<i32>(at), 0, 0).r * 255.0) - c.coeff.z) / c.coeff.w;
    let uv_pos = clamp((at - c.chroma.xy) * 0.5, vec2<f32>(0.0), c.size * 0.5 - 1.0);
    let uv = chroma(uv_pos);
    let r = y + 2.0 * (1.0 - c.coeff.x) * uv.y;
    let b = y + 2.0 * (1.0 - c.coeff.y) * uv.x;
    let g = (y - c.coeff.x*r - c.coeff.y*b) / (1.0 - c.coeff.x - c.coeff.y);
    var rgb = saturate(vec3<f32>(r,g,b));
    if p.colour.w > 0.0 {
        if any(p.gain_contrast.rgb != vec3<f32>(1.0)) {
            rgb = round(rgb * 255.0) / 255.0;
        }
        rgb = grade(rgb);
    }
    let alpha = crop_alpha(at + 0.5, c.size);
    return vec4<f32>(round(rgb * alpha * 255.0) / 255.0, alpha);
}

fn resample(uv: vec2<f32>) -> vec4<f32> {
    let xy = uv * c.size - 0.5;
    let nearest = round(xy);
    if all(abs(xy-nearest) < vec2<f32>(0.0005)) { return pixel(nearest); }
    let lo = floor(xy);
    let f = xy - lo;
    let a = mix(pixel(lo), pixel(lo + vec2<f32>(1.0, 0.0)), f.x);
    let b = mix(pixel(lo + vec2<f32>(0.0, 1.0)), pixel(lo + 1.0), f.x);
    return mix(a, b, f.y);
}
