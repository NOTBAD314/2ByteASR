//! The blend formulas on the CPU, in plain arithmetic.
//!
//! The shader in `shaders/layer.wgsl` must give the same answers; the tests
//! draw with the GPU and compare against this. The formulas are Qt's
//! (`QPainter::CompositionMode`), on premultiplied colour, so the engine and
//! the application's QPainter compositor agree.

use tb_scene::BlendMode;

/// Blends one premultiplied pixel over another. Components are 0..1, in the
/// frame's order: blue, green, red, alpha (only the modes that weigh the
/// colour as a whole care: Darker / Lighter Color, Hue, Saturation, Color,
/// Luminosity).
///
/// `amount` is the layer's opacity times how much of the pixel it covers.
pub fn blend(mode: BlendMode, source: [f32; 4], under: [f32; 4], amount: f32) -> [f32; 4] {
    let sa = source[3];
    let da = under[3];
    let alpha = sa + da - sa * da;
    let channel = |index: usize| -> f32 {
        let s = source[index];
        let d = under[index];
        let rest = s * (1.0 - da) + d * (1.0 - sa);
        match mode {
            BlendMode::Normal => s + d * (1.0 - sa),
            BlendMode::Screen => s + d - s * d,
            BlendMode::Multiply => s * d + rest,
            BlendMode::Overlay => {
                let mixed = if 2.0 * d < da { 2.0 * s * d } else { sa * da - 2.0 * (da - d) * (sa - s) };
                mixed + rest
            }
            BlendMode::SoftLight => soft_light(s, sa, d, da),
            BlendMode::Addition => (s + d).min(1.0),
            BlendMode::Darken
            | BlendMode::Lighten
            | BlendMode::ColorDodge
            | BlendMode::ColorBurn
            | BlendMode::HardLight
            | BlendMode::Difference
            | BlendMode::Exclusion => qt_channel(mode, s, sa, d, da),
            _ => unreachable!("computed modes are blended in `computed`"),
        }
    };
    let blended = if is_computed(mode) {
        computed(mode, source, under)
    } else {
        [
            channel(0),
            channel(1),
            channel(2),
            match mode {
                BlendMode::Addition => (sa + da).min(1.0),
                _ => alpha,
            },
        ]
    };
    let mut out = [0.0; 4];
    for index in 0..4 {
        let value = blended[index].clamp(0.0, 1.0);
        out[index] = under[index] + (value - under[index]) * amount;
    }
    out
}

/// Soft Light in whole numbers, exactly as QPainter computes it, including the
/// places where its divisions cut the remainder off. The textbook formula in
/// real arithmetic lands up to two steps away from Qt's on some colours.
/// Measured against Qt 6.9 on 2622 colour pairs with no difference.
fn soft_light(source: f32, source_alpha: f32, under: f32, under_alpha: f32) -> f32 {
    let byte = |value: f32| (value.clamp(0.0, 1.0) * 255.0).round() as i32;
    let (s, sa, d, da) = (byte(source), byte(source_alpha), byte(under), byte(under_alpha));
    let lift = 2 * s - sa;
    let plain = if da != 0 { ((255 * d) / da).min(255) } else { 0 };
    let through = (s * (255 - da) + d * (255 - sa)) * 255;
    let total = if lift < 0 {
        d * (sa * 255 + lift * (255 - plain)) + through
    } else if 4 * d <= da {
        d * sa * 255 + da * lift * ((((16 * plain - 3060) * plain + 195_075) * plain) / 65_025) + through
    } else {
        let root = ((plain * 255) as f64).sqrt() as i32;
        d * sa * 255 + da * lift * (root - plain) + through
    };
    (total / 65_025).clamp(0, 255) as f32 / 255.0
}

fn div_255(x: i32) -> i32 {
    (x + (x >> 8) + 128) >> 8
}

/// Darken, Lighten, Color Dodge, Color Burn, Hard Light, Difference and
/// Exclusion in whole numbers, as QPainter computes them. Measured against
/// Qt 6.9 on 777 924 pixel pairs with every alpha, no difference. Exclusion
/// divides by 256 there, up to three steps from the textbook formula.
fn qt_channel(mode: BlendMode, source: f32, source_alpha: f32, under: f32, under_alpha: f32) -> f32 {
    let byte = |value: f32| (value.clamp(0.0, 1.0) * 255.0).round() as i32;
    let (s, sa, d, da) = (byte(source), byte(source_alpha), byte(under), byte(under_alpha));
    let through = s * (255 - da) + d * (255 - sa);
    let total = match mode {
        BlendMode::Darken => div_255((s * da).min(d * sa) + through),
        BlendMode::Lighten => div_255((s * da).max(d * sa) + through),
        BlendMode::ColorDodge => {
            if s * da + d * sa > sa * da {
                div_255(sa * da + through)
            } else if s == sa || sa == 0 {
                div_255(through)
            } else {
                div_255(255 * d * sa / (255 - 255 * s / sa) + through)
            }
        }
        BlendMode::ColorBurn => {
            if s * da + d * sa < sa * da {
                div_255(through)
            } else if s == 0 {
                div_255(d * sa + through)
            } else {
                div_255(sa * (s * da + d * sa - sa * da) / s + through)
            }
        }
        BlendMode::HardLight => {
            if 2 * s < sa {
                div_255(2 * s * d + through)
            } else {
                div_255(sa * da - 2 * (da - d) * (sa - s) + through)
            }
        }
        BlendMode::Difference => s + d - div_255(2 * (s * da).min(d * sa)),
        _ => s + d - ((2 * s * d) >> 8),
    };
    total.clamp(0, 255) as f32 / 255.0
}

/// The modes QPainter has not got: the application draws them with the W3C
/// compositing formulas (`twobyteasr/playback/blend_modes.py`), as the shader does.
fn is_computed(mode: BlendMode) -> bool {
    matches!(
        mode,
        BlendMode::LinearBurn
            | BlendMode::DarkerColor
            | BlendMode::LighterColor
            | BlendMode::VividLight
            | BlendMode::LinearLight
            | BlendMode::PinLight
            | BlendMode::HardMix
            | BlendMode::Subtract
            | BlendMode::Divide
            | BlendMode::Hue
            | BlendMode::Saturation
            | BlendMode::Color
            | BlendMode::Luminosity
    )
}

/// Half a step below a sum of 255: where Hard Mix turns white.
const HARD_MIX_EDGE: f32 = 1.0 - 0.5 / 255.0;
/// Luminances closer than this count as equal.
const TIE: f32 = 1e-5;

fn ratio(x: f32, y: f32, otherwise: f32) -> f32 {
    if y > 0.0 {
        x / y
    } else {
        otherwise
    }
}

fn burn(b: f32, s: f32) -> f32 {
    if b >= 1.0 {
        1.0
    } else if s <= 0.0 {
        0.0
    } else {
        1.0 - ((1.0 - b) / s).min(1.0)
    }
}

fn dodge(b: f32, s: f32) -> f32 {
    if b <= 0.0 {
        0.0
    } else if s >= 1.0 {
        1.0
    } else {
        (b / (1.0 - s)).min(1.0)
    }
}

fn separable(mode: BlendMode, b: f32, s: f32) -> f32 {
    match mode {
        BlendMode::LinearBurn => (b + s - 1.0).max(0.0),
        BlendMode::VividLight => {
            if s <= 0.5 {
                burn(b, 2.0 * s)
            } else {
                dodge(b, 2.0 * s - 1.0)
            }
        }
        BlendMode::LinearLight => (b + 2.0 * s - 1.0).clamp(0.0, 1.0),
        BlendMode::PinLight => {
            if s <= 0.5 {
                b.min(2.0 * s)
            } else {
                b.max(2.0 * s - 1.0)
            }
        }
        BlendMode::HardMix => {
            if b + s >= HARD_MIX_EDGE {
                1.0
            } else {
                0.0
            }
        }
        BlendMode::Subtract => (b - s).max(0.0),
        _ => {
            if s <= 0.0 {
                if b > 0.0 {
                    1.0
                } else {
                    0.0
                }
            } else {
                (b / s).min(1.0)
            }
        }
    }
}

/// Colours here are blue, green, red.
fn lum(c: [f32; 3]) -> f32 {
    c[0] * 0.11 + c[1] * 0.59 + c[2] * 0.3
}

fn lowest(c: [f32; 3]) -> f32 {
    c[0].min(c[1]).min(c[2])
}

fn highest(c: [f32; 3]) -> f32 {
    c[0].max(c[1]).max(c[2])
}

/// W3C's SetLum(SetSat(...)) with ClipColor as `goal + (X - Lum(X)) * g`.
fn whole_colour(mode: BlendMode, b: [f32; 3], s: [f32; 3]) -> [f32; 3] {
    let (lum_b, lum_s) = (lum(b), lum(s));
    match mode {
        BlendMode::DarkerColor => return if lum_s < lum_b - TIE { s } else { b },
        BlendMode::LighterColor => return if lum_s > lum_b + TIE { s } else { b },
        _ => {}
    }
    let (x, lum_x, goal, scale) = match mode {
        BlendMode::Luminosity => (b, lum_b, lum_s, 1.0),
        BlendMode::Hue => (s, lum_s, lum_b, ratio(highest(b) - lowest(b), highest(s) - lowest(s), 0.0)),
        BlendMode::Saturation => (b, lum_b, lum_b, ratio(highest(s) - lowest(s), highest(b) - lowest(b), 0.0)),
        _ => (s, lum_s, lum_b, 1.0),
    };
    let low = goal + (lowest(x) - lum_x) * scale;
    let high = goal + (highest(x) - lum_x) * scale;
    let first = if low < 0.0 { ratio(goal, goal - low, 1.0) } else { 1.0 };
    let high = goal + (high - goal) * first;
    let second = if high > 1.0 { ratio(1.0 - goal, high - goal, 1.0) } else { 1.0 };
    let g = scale * first * second;
    x.map(|value| goal + (value - lum_x) * g)
}

fn computed(mode: BlendMode, source: [f32; 4], under: [f32; 4]) -> [f32; 4] {
    let (sa, da) = (source[3], under[3]);
    let plain = |pixel: [f32; 4], alpha: f32| -> [f32; 3] {
        [0, 1, 2].map(|index| if alpha > 0.0 { (pixel[index] / alpha).clamp(0.0, 1.0) } else { 0.0 })
    };
    let (b, c) = (plain(under, da), plain(source, sa));
    let mixed = match mode {
        BlendMode::DarkerColor
        | BlendMode::LighterColor
        | BlendMode::Hue
        | BlendMode::Saturation
        | BlendMode::Color
        | BlendMode::Luminosity => whole_colour(mode, b, c),
        _ => [0, 1, 2].map(|index| separable(mode, b[index], c[index])),
    };
    let colour = [0, 1, 2]
        .map(|index| source[index] * (1.0 - da) + under[index] * (1.0 - sa) + sa * da * mixed[index].clamp(0.0, 1.0));
    [colour[0], colour[1], colour[2], sa + da - sa * da]
}

/// [`blend`] on 8-bit pixels, rounding to the nearest value as the GPU does.
pub fn blend_u8(mode: BlendMode, source: [u8; 4], under: [u8; 4], amount: f32) -> [u8; 4] {
    let to_unit = |pixel: [u8; 4]| pixel.map(|value| value as f32 / 255.0);
    blend(mode, to_unit(source), to_unit(under), amount).map(|value| (value * 255.0).round().clamp(0.0, 255.0) as u8)
}

/// A layer's opacity as the 2D compositor applies it. QPainter does not use
/// the fraction it is given: it cuts it down to a whole number of 1/256 steps,
/// then scales that to 0..=255, again cutting. 0.37 is drawn at 93/255, about
/// 0.3647. The engine takes the same step so a layer fading out looks the same
/// in both. (Measured against Qt 6.9 at twelve opacities; `tests/test_gpu_engine.py`
/// keeps the two in step.)
pub fn quantised_opacity(opacity: f64) -> f32 {
    if !opacity.is_finite() {
        return 0.0;
    }
    let steps = (opacity.clamp(0.0, 1.0) * 256.0) as u32;
    ((steps * 255) >> 8) as f32 / 255.0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_mode_leaves_the_frame_alone_under_a_clear_pixel() {
        // Values a byte can hold exactly: Soft Light works in whole steps of 1/255.
        let under = [51.0, 102.0, 26.0, 204.0].map(|value: f32| value / 255.0);
        for mode in BlendMode::ALL {
            let out = blend(mode, [0.0; 4], under, 1.0);
            for index in 0..4 {
                assert!((out[index] - under[index]).abs() < 1e-6, "{mode:?}");
            }
        }
    }

    #[test]
    fn every_mode_shows_the_layer_over_an_empty_frame() {
        // Values a byte can hold exactly: Soft Light works in whole steps of 1/255.
        let source = [77.0, 26.0, 64.0, 128.0].map(|value: f32| value / 255.0);
        for mode in BlendMode::ALL {
            let out = blend(mode, source, [0.0; 4], 1.0);
            for index in 0..4 {
                assert!((out[index] - source[index]).abs() < 1e-6, "{mode:?}");
            }
        }
    }

    #[test]
    fn the_opaque_cases_are_the_textbook_formulas() {
        let s = [0.25, 0.5, 0.75, 1.0];
        let d = [0.6, 0.2, 0.9, 1.0];
        let multiply = blend(BlendMode::Multiply, s, d, 1.0);
        let screen = blend(BlendMode::Screen, s, d, 1.0);
        let addition = blend(BlendMode::Addition, s, d, 1.0);
        let overlay = blend(BlendMode::Overlay, s, d, 1.0);
        for i in 0..3 {
            assert!((multiply[i] - s[i] * d[i]).abs() < 1e-6);
            assert!((screen[i] - (1.0 - (1.0 - s[i]) * (1.0 - d[i]))).abs() < 1e-6);
            assert!((addition[i] - (s[i] + d[i]).min(1.0)).abs() < 1e-6);
            let expected = if d[i] < 0.5 { 2.0 * s[i] * d[i] } else { 1.0 - 2.0 * (1.0 - s[i]) * (1.0 - d[i]) };
            assert!((overlay[i] - expected).abs() < 1e-6);
        }
        // Soft light with a mid-grey layer changes nothing, to within the one
        // step that 8-bit mid-grey (128) is away from a true half.
        let grey = blend(BlendMode::SoftLight, [0.5, 0.5, 0.5, 1.0], d, 1.0);
        for i in 0..3 {
            assert!((grey[i] - d[i]).abs() <= 1.5 / 255.0);
        }
        // A pixel where QPainter's whole-number arithmetic and the textbook
        // formula part ways: Qt draws 228, real arithmetic gives 230.
        assert_eq!(blend_u8(BlendMode::SoftLight, [0, 0, 0, 200], [240, 240, 240, 254], 1.0)[0], 228);
    }

    #[test]
    fn opacity_fades_between_the_frame_and_the_blend() {
        let s = [0.9, 0.1, 0.4, 1.0];
        let d = [0.2, 0.7, 0.5, 1.0];
        for mode in BlendMode::ALL {
            let full = blend(mode, s, d, 1.0);
            let none = blend(mode, s, d, 0.0);
            let half = blend(mode, s, d, 0.5);
            for i in 0..4 {
                assert!((none[i] - d[i]).abs() < 1e-6, "{mode:?}");
                assert!((half[i] - (d[i] + full[i]) / 2.0).abs() < 1e-6, "{mode:?}");
            }
        }
    }

    #[test]
    fn opacity_takes_the_steps_qpainter_takes() {
        assert_eq!(quantised_opacity(1.0), 1.0);
        assert_eq!(quantised_opacity(0.0), 0.0);
        assert_eq!(quantised_opacity(7.0), 1.0);
        assert_eq!(quantised_opacity(-1.0), 0.0);
        assert_eq!(quantised_opacity(f64::NAN), 0.0);
        assert_eq!(quantised_opacity(0.37), 93.0 / 255.0);
        assert_eq!(quantised_opacity(0.1), 24.0 / 255.0);
        assert_eq!(quantised_opacity(0.998), 254.0 / 255.0);
        assert_eq!(quantised_opacity(0.5), 127.0 / 255.0);
        // Too faint to survive the cut: not drawn at all, as in QPainter.
        assert_eq!(quantised_opacity(0.001), 0.0);
    }
}
