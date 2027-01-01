// Positions and clip boundaries are physical pixels. The instance carries
// display-referred colours in Qt ARGB order. The target is non-sRGB.
struct In {
    @builtin(vertex_index) vertex: u32,
    @location(0) rect: vec4f,
    @location(1) tile: vec4f,
    @location(2) params: vec4f, // radius, stroke, rotation (radians), texture mode
    @location(3) colors: vec2u,
    @location(4) clip_y: vec2f,
}
struct Out {
    @builtin(position) position: vec4f,
    @location(0) local: vec2f,
    @location(1) @interpolate(flat) half_size: vec2f,
    @location(2) @interpolate(flat) params: vec4f,
    @location(3) @interpolate(flat) tile: vec4f,
    @location(4) @interpolate(flat) fill: vec4f,
    @location(5) @interpolate(flat) border: vec4f,
    @location(6) @interpolate(flat) clip_y: vec2f,
}
@group(0) @binding(0) var<uniform> size: vec2f;
@group(0) @binding(1) var atlas: texture_2d<f32>;
@group(0) @binding(2) var atlas_sampler: sampler;

@vertex fn vs(i: In) -> Out {
    let vertices = array<vec2f,6>(vec2f(-1,-1),vec2f(1,-1),vec2f(-1,1),
                                  vec2f(1,-1),vec2f(1,1),vec2f(-1,1));
    let half_size = i.rect.zw * 0.5;
    let offset = vertices[i.vertex] * (half_size + 0.5);
    let rot = vec2f(cos(i.params.z), sin(i.params.z));
    let px = i.rect.xy + half_size + vec2f(dot(offset, rot * vec2f(1,-1)), dot(offset,rot.yx));
    var o: Out;
    o.position = vec4f(px / size * vec2f(2,-2) + vec2f(-1,1), 0, 1);
    o.local = offset;
    o.half_size = half_size;
    o.params = i.params;
    o.fill = unpack4x8unorm(i.colors.x).bgra;
    o.border = unpack4x8unorm(i.colors.y).bgra;
    o.tile = i.tile;
    o.clip_y = i.clip_y;
    return o;
}

@fragment fn fs(i: Out) -> @location(0) vec4f {
    if i.position.y < i.clip_y.x || i.position.y >= i.clip_y.y { discard; }
    let r = min(i.params.x,min(i.half_size.x,i.half_size.y));
    let q = abs(i.local) - i.half_size + r;
    let d = length(max(q,vec2f(0))) + min(max(q.x,q.y),0.) - r;
    let coverage = clamp(0.5-d,0.,1.);
    var color = i.fill;
    if i.params.w > 0. {
        let uv = (i.local / i.half_size + 1.) * 0.5;
        // Clamp to texel centres so adjacent titles never share antialiasing.
        let point = i.tile.xy + clamp(uv*i.tile.zw,vec2f(0.5),i.tile.zw-0.5);
        let sample_color = textureSampleLevel(atlas,atlas_sampler,point/vec2f(textureDimensions(atlas)),0.);
        if i.params.w == 1. { color.a *= sample_color.a; } else { color = sample_color; }
    }
    if i.params.y > 0. { color = mix(color,i.border,clamp(d+i.params.y+0.5,0.,1.)); }
    return vec4f(color.rgb,color.a*coverage);
}
