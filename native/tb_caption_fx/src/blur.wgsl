struct Job {
    bounds: vec4u,
    spread: vec4f,
    taps: vec4u,
}
@group(0) @binding(0) var coverage: texture_2d<f32>;
@group(0) @binding(1) var intermediate: texture_storage_2d<rgba16float, write>;
@group(0) @binding(2) var source: texture_2d<f32>;
@group(0) @binding(3) var filtered: texture_storage_2d<rgba8unorm, write>;
@group(0) @binding(4) var<storage, read> jobs: array<Job>;
@group(0) @binding(5) var<storage, read> weights: array<vec4f>;

@group(0) @binding(6) var stroke_distance: texture_2d<f32>;

fn mask(ij: vec2i, spread: vec4f) -> vec4f {
    let texel = textureLoad(coverage, ij, 0);
    let d = textureLoad(stroke_distance, ij, 0).rg;
    let distance = d.r * 255.0 + d.g;
    return select(vec4f(texel.r), clamp(spread + 1.0 - distance, vec4f(0.0), vec4f(1.0)), spread > vec4f(0.0));
}

@compute @workgroup_size(8, 8)
fn horizontal(@builtin(global_invocation_id) gid: vec3u) {
    let job = jobs[gid.z];
    if any(gid.xy >= job.bounds.zw) { return; }
    let pos = vec2i(job.bounds.xy + gid.xy);
    var value = mask(pos, job.spread) * weights[job.taps.x];
    for (var i = 1u; i < job.taps.y; i++) {
        var pair = vec4f(0.0);
        if gid.x >= i { pair += mask(pos - vec2i(i32(i), 0), job.spread); }
        if gid.x+i < job.bounds.z { pair += mask(pos + vec2i(i32(i), 0), job.spread); }
        value += pair * weights[job.taps.x+i];
    }
    textureStore(intermediate, pos, value);
}

@compute @workgroup_size(8, 8)
fn vertical(@builtin(global_invocation_id) gid: vec3u) {
    let job = jobs[gid.z];
    if any(gid.xy >= job.bounds.zw) { return; }
    let pos = vec2i(job.bounds.xy + gid.xy);
    var value = textureLoad(source, pos, 0) * weights[job.taps.x];
    for (var i = 1u; i < job.taps.y; i++) {
        var pair = vec4f(0.0);
        if gid.y >= i { pair += textureLoad(source, pos - vec2i(0, i32(i)), 0); }
        if gid.y+i < job.bounds.w { pair += textureLoad(source, pos + vec2i(0, i32(i)), 0); }
        value += pair * weights[job.taps.x+i];
    }
    textureStore(filtered, pos, value);
}
