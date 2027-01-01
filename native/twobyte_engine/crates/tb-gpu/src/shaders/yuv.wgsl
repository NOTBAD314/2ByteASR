// Display RGB is non-linear, as in the Qt compositor. Linear RGBA uses the
// same primaries with the sRGB curve removed. Kr and Kb select the Y'CbCr
// matrix independently of the transfer and quantisation range.
struct Params {
    width: u32,
    height: u32,
    nv12: u32,
    linear_rgb: u32,
    kr: f32,
    kb: f32,
    y_min: f32,
    y_scale: f32,
    c_scale: f32,
    phase_x: f32,
    phase_y: f32,
    bytes: u32,
}
@group(0) @binding(0) var<uniform> p: Params;
@group(0) @binding(1) var<storage, read_write> packed: array<u32>;
@group(0) @binding(2) var decoded: texture_storage_2d<rgba8unorm, write>;
@group(0) @binding(3) var composed: texture_2d<f32>;

fn chroma_size() -> vec2<u32> {
    return (vec2<u32>(p.width, p.height) + 1u) / 2u;
}

fn byte_at(i: u32) -> f32 {
    return f32((packed[i / 4u] >> (8u * (i % 4u))) & 255u);
}

fn chroma_at(pos: vec2<i32>) -> vec2<f32> {
    let size = chroma_size();
    let xy = vec2<u32>(clamp(pos, vec2<i32>(0), vec2<i32>(size) - 1));
    let index = xy.y * size.x + xy.x;
    let u = p.width * p.height + select(index, 2u * index, p.nv12 != 0u);
    let v = u + select(size.x * size.y, 1u, p.nv12 != 0u);
    return vec2<f32>(byte_at(u), byte_at(v));
}

fn chroma(pos: vec2<u32>) -> vec2<f32> {
    // Integral coordinates denote luma centres. The first chroma centre
    // is (0,0), (0,0.5) or (0.5,0.5); account for that BEFORE downscaling.
    let coord = (vec2<f32>(pos) - vec2<f32>(p.phase_x, p.phase_y)) * 0.5;
    let lo = vec2<i32>(floor(coord));
    let t = fract(coord);
    let a = mix(chroma_at(lo), chroma_at(lo + vec2<i32>(1, 0)), t.x);
    let b = mix(chroma_at(lo + vec2<i32>(0, 1)), chroma_at(lo + vec2<i32>(1, 1)), t.x);
    return (mix(a, b, t.y) - 128.0) / p.c_scale;
}

@compute @workgroup_size(8, 8)
fn decode(@builtin(global_invocation_id) id: vec3<u32>) {
    if id.x >= p.width || id.y >= p.height {
        return;
    }
    let y = (byte_at(id.y * p.width + id.x) - p.y_min) / p.y_scale;
    let uv = chroma(id.xy);
    let r = y + 2.0 * (1.0 - p.kr) * uv.y;
    let b = y + 2.0 * (1.0 - p.kb) * uv.x;
    let g = (y - p.kr * r - p.kb * b) / (1.0 - p.kr - p.kb);
    var rgb = saturate(vec3<f32>(r, g, b));
    if p.linear_rgb != 0u {
        rgb = select(pow((rgb + 0.055) / 1.055, vec3<f32>(2.4)), rgb / 12.92, rgb <= vec3<f32>(0.04045));
    }
    textureStore(decoded, id.xy, vec4<f32>(rgb, 1.0));
}

fn rgb_at(pos: vec2<i32>) -> vec3<f32> {
    let xy = clamp(pos, vec2<i32>(0), vec2<i32>(i32(p.width), i32(p.height)) - 1);
    // The frame is premultiplied, i.e. already composited onto black.
    let rgb = textureLoad(composed, xy, 0).rgb;
    if p.linear_rgb != 0u {
        return select(1.055 * pow(rgb, vec3<f32>(1.0 / 2.4)) - 0.055, rgb * 12.92, rgb <= vec3<f32>(0.0031308));
    }
    return rgb;
}

// The centre of the antialiasing filter must coincide with the chroma
// sample. Use a box for a half step and a symmetric tent for a whole step.
fn horizontal(pos: vec2<i32>) -> vec3<f32> {
    let centre = rgb_at(pos);
    let pair = 0.5 * (centre + rgb_at(pos + vec2<i32>(1, 0)));
    if p.phase_x == 0.0 {
        return 0.5 * pair + 0.25 * (centre + rgb_at(pos - vec2<i32>(1, 0)));
    }
    return pair;
}

fn downsample(pos: vec2<i32>) -> vec3<f32> {
    let centre = horizontal(pos);
    let pair = 0.5 * (centre + horizontal(pos + vec2<i32>(0, 1)));
    if p.phase_y == 0.0 {
        return 0.5 * pair + 0.25 * (centre + horizontal(pos - vec2<i32>(0, 1)));
    }
    return pair;
}

fn luma(rgb: vec3<f32>) -> f32 {
    return dot(rgb, vec3<f32>(p.kr, 1.0 - p.kr - p.kb, p.kb));
}

fn code(i: u32) -> u32 {
    if i >= p.bytes {
        return 0u; // last u32 is padded
    }
    let n = p.width * p.height;
    if i < n {
        let rgb = rgb_at(vec2<i32>(i32(i % p.width), i32(i / p.width)));
        return u32(round(p.y_min + p.y_scale * luma(rgb)));
    }
    let size = chroma_size();
    let count = size.x * size.y;
    let offset = i - n;
    let index = select(offset % count, offset / 2u, p.nv12 != 0u);
    let is_v = select(offset >= count, offset % 2u != 0u, p.nv12 != 0u);
    let rgb = downsample(2 * vec2<i32>(i32(index % size.x), i32(index / size.x)));
    let delta = select(rgb.b, rgb.r, is_v) - luma(rgb);
    let c = delta / (2.0 * (1.0 - select(p.kb, p.kr, is_v)));
    return u32(clamp(round(128.0 + p.c_scale * c), 0.0, 255.0));
}

@compute @workgroup_size(64)
fn encode(@builtin(global_invocation_id) id: vec3<u32>, @builtin(num_workgroups) groups: vec3<u32>) {
    // One writer per word even when the row or a plane ends mid-word.
    let i = (id.y * groups.x * 64u + id.x) * 4u;
    if i < p.bytes {
        packed[i / 4u] = code(i) | (code(i + 1u) << 8u) | (code(i + 2u) << 16u) | (code(i + 3u) << 24u);
    }
}

// Even video on an 8-pixel word boundary: one invocation owns two rows of
// eight luma samples and four chroma pairs. Keep the taps in registers and
// share the downsampled RGB between Cb and Cr. No word has two writers.
fn pair_y(a: vec3<f32>, b: vec3<f32>) -> u32 {
    return u32(round(p.y_min + p.y_scale * luma(a)))
         | (u32(round(p.y_min + p.y_scale * luma(b))) << 8u);
}

fn pair_rgb(prev: vec3<f32>, a: vec3<f32>, b: vec3<f32>) -> vec3<f32> {
    let pair = 0.5 * (a + b);
    return select(pair, 0.5 * pair + 0.25 * (a + prev), p.phase_x == 0.0);
}

@compute @workgroup_size(8, 8)
fn encode_rows(@builtin(global_invocation_id) id: vec3<u32>) {
    let x = id.x * 8u;
    let y = id.y * 2u;
    if x >= p.width || y >= p.height {
        return;
    }
    var prev0 = rgb_at(vec2<i32>(i32(x) - 1, i32(y)));
    var prev1 = rgb_at(vec2<i32>(i32(x) - 1, i32(y) + 1));
    var u = 0u;
    var v = 0u;
    var uv = vec2<u32>(0u);
    var y0 = vec2<u32>(0u);
    var y1 = vec2<u32>(0u);
    for (var n = 0u; n < 4u; n++) {
        let pos = vec2<i32>(i32(x + 2u * n), i32(y));
        let a = rgb_at(pos);
        let b = rgb_at(pos + vec2<i32>(1, 0));
        let c = rgb_at(pos + vec2<i32>(0, 1));
        let d = rgb_at(pos + vec2<i32>(1, 1));
        let shift = (n % 2u) * 16u;
        let j = n / 2u;
        y0[j] |= pair_y(a, b) << shift;
        y1[j] |= pair_y(c, d) << shift;
        let rgb = 0.5 * (pair_rgb(prev0, a, b) + pair_rgb(prev1, c, d));
        prev0 = b;
        prev1 = d;
        let diff = (rgb.br - luma(rgb)) / (2.0 * (1.0 - vec2<f32>(p.kb, p.kr)));
        let sample = vec2<u32>(clamp(round(128.0 + p.c_scale * diff), vec2<f32>(0.0), vec2<f32>(255.0)));
        u |= sample.x << (n * 8u);
        v |= sample.y << (n * 8u);
        uv[j] |= (sample.x | (sample.y << 8u)) << shift;
    }
    let top = (y * p.width + x) / 4u;
    let next = top + p.width / 4u;
    packed[top] = y0.x;
    packed[top + 1u] = y0.y;
    packed[next] = y1.x;
    packed[next + 1u] = y1.y;
    let offset = p.width * p.height / 4u;
    let block = id.y * (p.width / 8u) + id.x;
    if p.nv12 != 0u {
        packed[offset + 2u * block] = uv.x;
        packed[offset + 2u * block + 1u] = uv.y;
    } else {
        packed[offset + block] = u;
        packed[offset + offset / 4u + block] = v;
    }
}
