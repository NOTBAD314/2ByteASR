fn sample_card(uv: vec2<f32>, xy: vec2<f32>) -> vec4<f32> {
    let taps = u32(p.blur.w);
    if taps == 0u { return resample(uv); }
    let centre = vec2<f32>(p.u.w,p.v.w);
    var sum = vec4<f32>(0.0);
    for (var tap = 0u; tap < taps; tap++) {
        let phase = f32(tap) / f32(taps - 1u);
        let pos = centre + (xy - centre) / (1.0 + p.blur.z * phase);
        let h = vec3<f32>(pos + (phase - 0.5) * p.blur.xy, 1.0);
        let loc = vec2<f32>(dot(p.u.xyz, h), dot(p.v.xyz,h));
        if all(loc >= vec2<f32>(0.0)) && all(loc < vec2<f32>(1.0)) { sum += resample(loc); }
    }
    return round(sum * (255.0/f32(taps))) / 255.0;
}
