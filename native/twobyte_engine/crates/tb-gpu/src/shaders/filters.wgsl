@group(0) @binding(0) var picture: texture_2d<f32>;
@group(0) @binding(1) var linear_sampler: sampler;
@group(1) @binding(0) var<uniform> p: Params;

@vertex
fn fullscreen(@builtin(vertex_index) index: u32) -> @builtin(position) vec4<f32> {
    let corner = vec2<f32>(f32((index << 1u) & 2u), f32(index & 2u));
    return vec4<f32>(corner * 2.0 - 1.0, 0.0, 1.0);
}

fn sample_at(xy: vec2<f32>) -> vec4<f32> {
    let h = vec3<f32>(xy, 1.0);
    let uv = vec2<f32>(dot(p.u.xyz, h), dot(p.v.xyz, h));
    if any(uv < vec2<f32>(0.0)) || any(uv >= vec2<f32>(1.0)) {
        return vec4<f32>(0.0);
    }
    return textureSampleLevel(picture, linear_sampler, uv, 0.0);
}

@fragment
fn filter_picture(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    let taps = u32(p.blur.w);
    if taps != 0u {
        var sum = vec4<f32>(0.0);
        let centre = vec2<f32>(p.u.w, p.v.w);
        for (var tap = 0u; tap < taps; tap++) {
            let phase = f32(tap) / f32(taps - 1u);
            let xy = centre + (pos.xy - centre) / (1.0 + p.blur.z * phase);
            sum += sample_at(xy + (phase - 0.5) * p.blur.xy);
        }
        return sum / f32(taps);
    }
    let src = textureLoad(picture, vec2<i32>(pos.xy), 0);
    let alpha = src.a * crop_alpha(pos.xy, vec2<f32>(textureDimensions(picture)));
    var rgb = src.rgb / max(src.a, 1e-6);
    if p.colour.w > 0.0 {
        rgb = grade(rgb);
    }
    return vec4<f32>(rgb * alpha, alpha);
}
