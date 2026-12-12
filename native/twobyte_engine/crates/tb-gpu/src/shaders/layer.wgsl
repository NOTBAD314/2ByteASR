// One layer drawn onto the frame.
//
// Colours are 8-bit display-referred values with premultiplied alpha, and they
// are blended as they are, without converting to linear light. That is what
// the application's QPainter compositor does, and the formulas below are the
// ones Qt uses, so a frame looks the same whichever compositor drew it.
//
// Vertices arrive already projected: the CPU multiplies each corner by the
// layer, view and projection matrices in double precision.

struct VertexIn {
    @location(0) clip: vec4<f32>,
    @location(1) uv: vec2<f32>,
    @location(2) edge: vec2<f32>,
    @location(3) opacity: f32,
    @location(4) mode: u32,
}

struct VertexOut {
    @builtin(position) position: vec4<f32>,
    @location(0) uv: vec2<f32>,
    // 0..1 across the whole picture, for softening its outer edge.
    @location(1) edge: vec2<f32>,
    @location(2) @interpolate(flat) opacity: f32,
    @location(3) @interpolate(flat) mode: u32,
}

@group(0) @binding(0) var layer_texture: texture_2d<f32>;
@group(0) @binding(1) var layer_sampler: sampler;
@group(1) @binding(0) var backdrop: texture_2d<f32>;

const MODE_MULTIPLY: u32 = 2u;
const MODE_OVERLAY: u32 = 3u;
const MODE_SOFT_LIGHT: u32 = 4u;
const MODE_ADDITION: u32 = 5u;
// 2026-12-10: the rest of the Photoshop / After Effects list (renderer.rs `mode_code`).
// QPainter has these five and Exclusion; the engine copies its whole-number arithmetic.
const MODE_DARKEN: u32 = 6u;
const MODE_COLOR_BURN: u32 = 7u;
const MODE_LIGHTEN: u32 = 10u;
const MODE_COLOR_DODGE: u32 = 11u;
const MODE_HARD_LIGHT: u32 = 13u;
const MODE_DIFFERENCE: u32 = 18u;
const MODE_EXCLUSION: u32 = 19u;
// QPainter has not got these; the application draws them with the W3C compositing formulas
// (twobyteasr/playback/blend_modes.py), and so does this shader.
const MODE_LINEAR_BURN: u32 = 8u;
const MODE_DARKER_COLOR: u32 = 9u;
const MODE_LIGHTER_COLOR: u32 = 12u;
const MODE_VIVID_LIGHT: u32 = 14u;
const MODE_LINEAR_LIGHT: u32 = 15u;
const MODE_PIN_LIGHT: u32 = 16u;
const MODE_HARD_MIX: u32 = 17u;
const MODE_SUBTRACT: u32 = 20u;
const MODE_DIVIDE: u32 = 21u;
const MODE_HUE: u32 = 22u;
const MODE_SATURATION: u32 = 23u;
const MODE_COLOR: u32 = 24u;
const MODE_LUMINOSITY: u32 = 25u;
// Hard Mix turns white where the two colours add up to 1; on 8-bit colours that is a sum of 255,
// so half a step below keeps rounding from deciding it. Two colours whose luminance differs by
// less than TIE count as equal (8-bit colours never come that close without being equal).
const HARD_MIX_EDGE: f32 = 0.998039215686;
const TIE: f32 = 0.00001;

@vertex
fn vs_main(in: VertexIn) -> VertexOut {
    var out: VertexOut;
    out.position = in.clip;
    out.uv = in.uv;
    out.edge = in.edge;
    out.opacity = in.opacity;
    out.mode = in.mode;
    return out;
}

// How much of the pixel the picture covers. 1 everywhere inside; falls to 0
// across one pixel at the picture's outer edge, so a turned or tilted layer
// has a smooth outline. A picture that sits exactly on the pixel grid is
// untouched: its first pixel centre is half a pixel in, which gives 1.
fn coverage(edge: vec2<f32>) -> f32 {
    let per_pixel = max(fwidth(edge), vec2<f32>(1e-7));
    let inside = clamp(min(edge, vec2<f32>(1.0) - edge) / per_pixel + vec2<f32>(0.5), vec2<f32>(0.0), vec2<f32>(1.0));
    return inside.x * inside.y;
}

// Normal and Screen: the GPU's own blending finishes the job.
@fragment
fn fs_source(in: VertexOut) -> @location(0) vec4<f32> {
    let source = textureSample(layer_texture, layer_sampler, in.uv);
    return source * (in.opacity * coverage(in.edge));
}

fn overlay_channel(s: f32, sa: f32, d: f32, da: f32) -> f32 {
    if (2.0 * d < da) {
        return 2.0 * s * d;
    }
    return sa * da - 2.0 * (da - d) * (sa - s);
}

// Soft Light in whole numbers, exactly as QPainter computes it, including the
// places where its divisions cut the remainder off. The textbook formula in
// real arithmetic lands up to two steps away from Qt's on some colours, and
// the two compositors have to agree. Returns the finished channel, with the
// parts of both pixels that show through already added.
fn soft_light_channel(source: f32, source_alpha: f32, under: f32, under_alpha: f32) -> f32 {
    let s = i32(round(clamp(source, 0.0, 1.0) * 255.0));
    let sa = i32(round(clamp(source_alpha, 0.0, 1.0) * 255.0));
    let d = i32(round(clamp(under, 0.0, 1.0) * 255.0));
    let da = i32(round(clamp(under_alpha, 0.0, 1.0) * 255.0));
    let lift = 2 * s - sa;
    var plain = 0;
    if (da != 0) {
        plain = min((255 * d) / da, 255);
    }
    let through = (s * (255 - da) + d * (255 - sa)) * 255;
    var total = 0;
    if (lift < 0) {
        total = d * (sa * 255 + lift * (255 - plain)) + through;
    } else if (4 * d <= da) {
        total = d * sa * 255 + da * lift * ((((16 * plain - 3060) * plain + 195075) * plain) / 65025) + through;
    } else {
        // The small addition keeps a whole root whole on a GPU whose square
        // root is a hair low; no other value comes within 0.0019 of the next.
        let root = i32(floor(sqrt(f32(plain * 255)) + 0.0005));
        total = d * sa * 255 + da * lift * (root - plain) + through;
    }
    return f32(clamp(total / 65025, 0, 255)) / 255.0;
}

fn byte(value: f32) -> i32 {
    return i32(round(clamp(value, 0.0, 1.0) * 255.0));
}

// Qt's qt_div_255: x / 255, rounded, in shifts.
fn div_255(x: i32) -> i32 {
    return (x + (x >> 8u) + 128) >> 8u;
}

// Darken, Lighten, Color Dodge, Color Burn, Hard Light, Difference and
// Exclusion in whole numbers, as QPainter computes them
// (qcompositionfunctions.cpp; measured against Qt 6.9 on 777 924 pairs of
// pixels with every alpha: no difference). Exclusion is not the textbook
// formula there: Qt divides by 256 and lands up to three steps away from it.
// Returns the finished channel, with the parts that show through added.
fn qt_channel(mode: u32, source: f32, source_alpha: f32, under: f32, under_alpha: f32) -> f32 {
    let s = byte(source);
    let sa = byte(source_alpha);
    let d = byte(under);
    let da = byte(under_alpha);
    let through = s * (255 - da) + d * (255 - sa);
    var total = 0;
    switch mode {
        case MODE_DARKEN: {
            total = div_255(min(s * da, d * sa) + through);
        }
        case MODE_LIGHTEN: {
            total = div_255(max(s * da, d * sa) + through);
        }
        case MODE_COLOR_DODGE: {
            if (s * da + d * sa > sa * da) {
                total = div_255(sa * da + through);
            } else if (s == sa || sa == 0) {
                total = div_255(through);
            } else {
                total = div_255(255 * d * sa / (255 - 255 * s / sa) + through);
            }
        }
        case MODE_COLOR_BURN: {
            if (s * da + d * sa < sa * da) {
                total = div_255(through);
            } else if (s == 0) {
                total = div_255(d * sa + through);
            } else {
                total = div_255(sa * (s * da + d * sa - sa * da) / s + through);
            }
        }
        case MODE_HARD_LIGHT: {
            if (2 * s < sa) {
                total = div_255(2 * s * d + through);
            } else {
                total = div_255(sa * da - 2 * (da - d) * (sa - s) + through);
            }
        }
        case MODE_DIFFERENCE: {
            total = s + d - div_255(2 * min(s * da, d * sa));
        }
        default: {
            total = s + d - ((2 * s * d) >> 8u);
        }
    }
    return f32(clamp(total, 0, 255)) / 255.0;
}

// x / y where y > 0, else `otherwise`.
fn ratio(x: f32, y: f32, otherwise: f32) -> f32 {
    if (y > 0.0) {
        return x / y;
    }
    return otherwise;
}

fn burn(b: f32, s: f32) -> f32 {
    if (b >= 1.0) {
        return 1.0;
    }
    if (s <= 0.0) {
        return 0.0;
    }
    return 1.0 - min(1.0, (1.0 - b) / s);
}

fn dodge(b: f32, s: f32) -> f32 {
    if (b <= 0.0) {
        return 0.0;
    }
    if (s >= 1.0) {
        return 1.0;
    }
    return min(1.0, b / (1.0 - s));
}

// B(Cb, Cs) of the computed modes that work channel by channel; b and s
// without alpha (W3C Compositing and Blending; Photoshop's names).
fn separable(mode: u32, b: f32, s: f32) -> f32 {
    var mixed = 0.0;
    switch mode {
        case MODE_LINEAR_BURN: {
            mixed = max(0.0, b + s - 1.0);
        }
        case MODE_VIVID_LIGHT: {
            if (s <= 0.5) {
                mixed = burn(b, 2.0 * s);
            } else {
                mixed = dodge(b, 2.0 * s - 1.0);
            }
        }
        case MODE_LINEAR_LIGHT: {
            mixed = clamp(b + 2.0 * s - 1.0, 0.0, 1.0);
        }
        case MODE_PIN_LIGHT: {
            if (s <= 0.5) {
                mixed = min(b, 2.0 * s);
            } else {
                mixed = max(b, 2.0 * s - 1.0);
            }
        }
        case MODE_HARD_MIX: {
            mixed = select(0.0, 1.0, b + s >= HARD_MIX_EDGE);
        }
        case MODE_SUBTRACT: {
            mixed = max(0.0, b - s);
        }
        default: {
            if (s <= 0.0) {
                mixed = select(0.0, 1.0, b > 0.0);
            } else {
                mixed = min(1.0, b / s);
            }
        }
    }
    return mixed;
}

fn lum(c: vec3<f32>) -> f32 {
    return c.b * 0.11 + c.g * 0.59 + c.r * 0.3;
}

fn lowest(c: vec3<f32>) -> f32 {
    return min(min(c.b, c.g), c.r);
}

fn highest(c: vec3<f32>) -> f32 {
    return max(max(c.b, c.g), c.r);
}

// Darker / Lighter Color, Hue, Saturation, Color and Luminosity: the colour as
// a whole. W3C's SetLum(SetSat(...)) with ClipColor, written as
// target + (X - Lum(X)) * g with one number g, as blend_modes.py does.
fn whole_colour(mode: u32, b: vec3<f32>, s: vec3<f32>) -> vec3<f32> {
    let lum_b = lum(b);
    let lum_s = lum(s);
    if (mode == MODE_DARKER_COLOR) {
        return select(b, s, lum_s < lum_b - TIE);
    }
    if (mode == MODE_LIGHTER_COLOR) {
        return select(b, s, lum_s > lum_b + TIE);
    }
    var x = s;
    var lum_x = lum_s;
    var goal = lum_b;
    var scale = 1.0;
    if (mode == MODE_LUMINOSITY) {
        x = b;
        lum_x = lum_b;
        goal = lum_s;
    } else if (mode == MODE_HUE) {
        scale = ratio(highest(b) - lowest(b), highest(s) - lowest(s), 0.0);
    } else if (mode == MODE_SATURATION) {
        x = b;
        lum_x = lum_b;
        scale = ratio(highest(s) - lowest(s), highest(b) - lowest(b), 0.0);
    }
    let low = goal + (lowest(x) - lum_x) * scale;
    var high = goal + (highest(x) - lum_x) * scale;
    var first = 1.0;
    if (low < 0.0) {
        first = ratio(goal, goal - low, 1.0);
    }
    high = goal + (high - goal) * first;
    var second = 1.0;
    if (high > 1.0) {
        second = ratio(1.0 - goal, high - goal, 1.0);
    }
    return vec3<f32>(goal) + (x - vec3<f32>(lum_x)) * (scale * first * second);
}

fn is_whole_colour(mode: u32) -> bool {
    return mode == MODE_DARKER_COLOR || mode == MODE_LIGHTER_COLOR || mode == MODE_HUE || mode == MODE_SATURATION
        || mode == MODE_COLOR || mode == MODE_LUMINOSITY;
}

// The computed modes, composited as W3C describes, on premultiplied colour.
fn computed(mode: u32, source: vec4<f32>, under: vec4<f32>) -> vec4<f32> {
    let sa = source.a;
    let da = under.a;
    let b = clamp(select(vec3<f32>(0.0), under.rgb / max(da, 1e-6), da > 0.0), vec3<f32>(0.0), vec3<f32>(1.0));
    let c = clamp(select(vec3<f32>(0.0), source.rgb / max(sa, 1e-6), sa > 0.0), vec3<f32>(0.0), vec3<f32>(1.0));
    var mixed: vec3<f32>;
    if (is_whole_colour(mode)) {
        mixed = whole_colour(mode, b, c);
    } else {
        mixed = vec3<f32>(separable(mode, b.r, c.r), separable(mode, b.g, c.g), separable(mode, b.b, c.b));
    }
    mixed = clamp(mixed, vec3<f32>(0.0), vec3<f32>(1.0));
    let colour = source.rgb * (1.0 - da) + under.rgb * (1.0 - sa) + sa * da * mixed;
    return vec4<f32>(colour, sa + da - sa * da);
}

// Every mode but Normal and Screen needs the pixel underneath, which the GPU's
// blending cannot give it, so it reads a copy of the frame.
@fragment
fn fs_blend(in: VertexOut) -> @location(0) vec4<f32> {
    let source = textureSample(layer_texture, layer_sampler, in.uv);
    let amount = in.opacity * coverage(in.edge);
    let under = textureLoad(backdrop, vec2<i32>(in.position.xy), 0);

    let s = source.rgb;
    let sa = source.a;
    let d = under.rgb;
    let da = under.a;
    let rest = s * (1.0 - da) + d * (1.0 - sa);
    let alpha = sa + da - sa * da;

    var blended: vec4<f32>;
    switch in.mode {
        case MODE_MULTIPLY: {
            blended = vec4<f32>(s * d + rest, alpha);
        }
        case MODE_OVERLAY: {
            let mixed = vec3<f32>(
                overlay_channel(s.r, sa, d.r, da),
                overlay_channel(s.g, sa, d.g, da),
                overlay_channel(s.b, sa, d.b, da),
            );
            blended = vec4<f32>(mixed + rest, alpha);
        }
        case MODE_SOFT_LIGHT: {
            let mixed = vec3<f32>(
                soft_light_channel(s.r, sa, d.r, da),
                soft_light_channel(s.g, sa, d.g, da),
                soft_light_channel(s.b, sa, d.b, da),
            );
            blended = vec4<f32>(mixed, alpha);
        }
        case MODE_ADDITION: {
            blended = min(source + under, vec4<f32>(1.0));
        }
        case MODE_DARKEN, MODE_COLOR_BURN, MODE_LIGHTEN, MODE_COLOR_DODGE, MODE_HARD_LIGHT, MODE_DIFFERENCE,
             MODE_EXCLUSION: {
            let mixed = vec3<f32>(
                qt_channel(in.mode, s.r, sa, d.r, da),
                qt_channel(in.mode, s.g, sa, d.g, da),
                qt_channel(in.mode, s.b, sa, d.b, da),
            );
            blended = vec4<f32>(mixed, alpha);
        }
        case MODE_LINEAR_BURN, MODE_DARKER_COLOR, MODE_LIGHTER_COLOR, MODE_VIVID_LIGHT, MODE_LINEAR_LIGHT,
             MODE_PIN_LIGHT, MODE_HARD_MIX, MODE_SUBTRACT, MODE_DIVIDE, MODE_HUE, MODE_SATURATION, MODE_COLOR,
             MODE_LUMINOSITY: {
            blended = computed(in.mode, source, under);
        }
        default: {
            blended = source + under * (1.0 - sa);
        }
    }
    // Opacity and edge softening fade between the untouched pixel and the
    // blended one, as Qt does for these modes.
    return mix(under, clamp(blended, vec4<f32>(0.0), vec4<f32>(1.0)), amount);
}
