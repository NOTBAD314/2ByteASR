// The compositor already writes nonlinear SDR in a non-sRGB target.
// Premultiplication resolves transparent edges against black.
@group(0) @binding(0) var src: texture_2d<f32>;

@vertex fn vs(@builtin(vertex_index) i:u32) -> @builtin(position) vec4f {
    let xy = array(vec2f(-1.,-1.), vec2f(3.,-1.), vec2f(-1.,3.));
    return vec4f(xy[i], 0., 1.);
}

fn luma(rgb: vec3f) -> f32 {
    return dot(rgb, vec3f(0.2126, 0.7152, 0.0722));
}

@fragment fn y_plane(@builtin(position) pos: vec4f) -> @location(0) f32 {
    return (16. + 219. * luma(textureLoad(src, vec2i(pos.xy), 0).rgb)) / 255.;
}

@fragment fn uv_plane(@builtin(position) pos: vec4f) -> @location(0) vec2f {
    let p = vec2i(pos.xy) * 2;
    let rgb = (textureLoad(src, p, 0).rgb +
               textureLoad(src, p + vec2i(1,0), 0).rgb +
               textureLoad(src, p + vec2i(0,1), 0).rgb +
               textureLoad(src, p + vec2i(1,1), 0).rgb) * 0.25;
    let chroma = (rgb.br - vec2f(luma(rgb))) / vec2f(1.8556, 1.5748);
    return (vec2f(128.) + 224. * chroma) / 255.;
}
