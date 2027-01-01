// Each pass reads a premultiplied picture. Crop in the source grid before
// resampling. Blur in canvas coordinates so rotation cannot turn a push.
struct Params {
    bounds: vec4<f32>,
    gain_contrast: vec4<f32>,
    tones: vec4<f32>,
    colour: vec4<f32>,
    blur: vec4<f32>,
    u: vec4<f32>,
    v: vec4<f32>,
}

// Match layer_crop.ramps including coverage of a fractional cut and the
// independently quantised column and row ramps at a feathered corner.
fn crop_alpha(xy: vec2<f32>, size: vec2<f32>) -> f32 {
    let lo = p.bounds.xy * size;
    let hi = p.bounds.zw * size;
    let reach = p.colour.z * 0.5 * min(hi.x - lo.x, hi.y - lo.y);
    var coverage = saturate(min(xy + 0.5, hi) - max(xy - 0.5, lo));
    if reach > 0.0 {
        let radius = vec2<f32>(reach);
        let left = select(radius, xy - lo, lo > vec2<f32>(0.0));
        let right = select(radius, hi - xy, hi < size);
        coverage = min(coverage, smoothstep(vec2<f32>(0.0), radius, min(left, right)));
    }
    let factors = round(coverage * 255.0);
    return round(factors.x * factors.y / 255.0) / 255.0;
}

fn grade(rgb: vec3<f32>) -> vec3<f32> {
    var result = (rgb * p.gain_contrast.rgb - 0.5) * p.gain_contrast.a + 0.5;
    let tone = saturate(result);
    let dark = (1.0 - tone) * (1.0 - tone);
    let light = tone * tone;
    result = saturate(result + 0.35 * (p.tones.x * dark + p.tones.y * light
        + p.tones.z * dark * dark * dark + p.tones.w * light * light * light));
    let luma = dot(result, vec3<f32>(0.2126, 0.7152, 0.0722));
    let span = max(max(result.r, result.g), result.b) - min(min(result.r, result.g), result.b);
    let scale = (1.0 + p.colour.x) * (1.0 + p.colour.y * (1.0 - span));
    return saturate(luma + (result - luma) * scale);
}
