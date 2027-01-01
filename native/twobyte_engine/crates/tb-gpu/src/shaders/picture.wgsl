@group(0) @binding(0) var layer_texture: texture_2d<f32>;
@group(0) @binding(1) var layer_sampler: sampler;

fn sample_card(uv: vec2<f32>, xy: vec2<f32>) -> vec4<f32> {
    return textureSample(layer_texture, layer_sampler, uv);
}
