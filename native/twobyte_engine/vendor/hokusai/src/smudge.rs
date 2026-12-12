//! Smudging: the part of a dab that comes from the canvas.
//!
//! Upstream reads the canvas inside `stroke_to` and keeps the smudge bucket in the brush state. Here
//! the two are apart (2ByteASR): the stroke engine says per dab what smudging needs ([`Smudge`]),
//! which never depends on the canvas, and a [`Bucket`] turns that, the dab and the canvas into the
//! dab to paint. So a stroke's dabs are planned once, however the layer below it changes.
//!
//! The arithmetic is libmypaint's `update_smudge_color`, `apply_smudge` and `get_color` as upstream
//! ported them. The random choice of pixels when sampling pigment comes from (seed, dab, draw) like
//! every other number of a stroke; libmypaint's own (`rand()` of the C library) is kept in the bucket
//! instead of a global, for the comparison with the reference pictures.

#![allow(clippy::too_many_arguments)]

use crate::brush::Brush;
use crate::brushmodes::for_each_mask_pixel;
use crate::color::{hsv_to_rgb, Hsv, RgbaF32};
use crate::evaluator::SettingValues;
use crate::fix15::FIX15_ONE;
use crate::math::Math;
use crate::rng::mix;
use crate::setting::BrushSetting;
use crate::spectral::{fastpow, mix_colors, rgb_to_spectral, spectral_to_rgb};
use crate::state::BrushState;
use crate::stroke::color_dynamics;
use crate::surface::Dab;
use crate::tile::{TilePixels, TILE_SIZE};

/// What one dab of a smudging brush needs besides its geometry.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Smudge {
    /// Where the canvas is sampled: the dab's place before it snaps to pixels.
    pub x: f32,
    pub y: f32,
    pub radius: f32,
    /// How much of the dab's colour is the smudged one, 0..1.
    pub amount: f32,
    /// How slowly the bucket takes the canvas' colour on, 0..1; 1 never does.
    pub length: f32,
    pub length_log: f32,
    /// `smudge_transparency`: skip the dab where the canvas is thinner (positive) or denser
    /// (negative) than this.
    pub transparency: f32,
    /// How much colours mix like pigment, 0..1.
    pub paint: f32,
    /// The brush's own colour, and how the dab changes the mixed one: [h, hsv_s, v, l, hsl_s].
    pub color: [f32; 3],
    pub dynamics: [f32; 5],
    /// The stroke begins here: the bucket is empty.
    pub fresh: bool,
    /// Where the sampling's random numbers come from; `None` for the C library's sequence.
    pub numbers: Option<(u64, u64)>,
}

/// Whether the brush smudges at all; libmypaint's "SMUDGE != 0 || mapping not constant".
pub fn smudges(brush: &Brush) -> bool {
    let setting = brush.get(BrushSetting::Smudge);
    setting.base_value != 0.0 || !setting.inputs.is_empty()
}

impl Smudge {
    pub(crate) fn new(brush: &Brush, sv: &SettingValues, state: &BrushState, (x, y): (f32, f32), radius: f32) -> Self {
        let base = hsv_to_rgb(Hsv {
            h: brush.get(BrushSetting::ColorH).base_value,
            s: brush.get(BrushSetting::ColorS).base_value,
            v: brush.get(BrushSetting::ColorV).base_value,
        });
        Self {
            x,
            y,
            // libmypaint feeds the post-radius_by_random radius into update_smudge_color.
            radius: (radius * sv.get(BrushSetting::SmudgeRadiusLog).m_exp()).clamp(0.2, 1000.0),
            amount: sv.get(BrushSetting::Smudge).clamp(0.0, 1.0),
            length: sv.get(BrushSetting::SmudgeLength).clamp(0.0, 1.0),
            length_log: sv.get(BrushSetting::SmudgeLengthLog),
            transparency: sv.get(BrushSetting::SmudgeTransparency),
            paint: sv.get(BrushSetting::Paint).clamp(0.0, 1.0),
            color: [base.r, base.g, base.b],
            dynamics: [
                sv.get(BrushSetting::ChangeColorH),
                sv.get(BrushSetting::ChangeColorHsvS),
                sv.get(BrushSetting::ChangeColorV),
                sv.get(BrushSetting::ChangeColorL),
                sv.get(BrushSetting::ChangeColorHslS),
            ],
            fresh: state.fresh,
            numbers: state.rng.dab(),
        }
    }

    /// The pixels the dab may sample: `(x0, y0, x1, y1)`, all inclusive; `None` when it never does.
    pub fn bounds(&self) -> Option<(i32, i32, i32, i32)> {
        if self.length >= 1.0 || !(self.x.abs() < 1e7 && self.y.abs() < 1e7) {
            return None;
        }
        let reach = self.radius.max(1.0) + 1.0;
        Some((
            (self.x - reach).floor() as i32,
            (self.y - reach).floor() as i32,
            (self.x + reach).floor() as i32,
            (self.y + reach).floor() as i32,
        ))
    }
}

/// The layer a stroke smudges, as it is when a dab comes.
pub trait Canvas {
    /// A tile; `None` is an empty one.
    fn tile(&self, tx: i32, ty: i32) -> Option<&TilePixels>;

    /// The pixels there are, `(x0, y0, x1, y1)`, all inclusive. What lies outside is left out of the
    /// average; without bounds it counts as empty canvas, as in libmypaint.
    fn clip(&self) -> Option<(i32, i32, i32, i32)> {
        None
    }
}

/// What a smudging stroke carries along from dab to dab.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Bucket {
    /// Legacy smudging keeps this premultiplied, pigment straight.
    color: [f32; 4],
    /// The colour sampled last, and how long that holds.
    sampled: [f32; 4],
    recentness: f32,
    /// State of the C library's `rand()`.
    libc: u64,
}

impl Default for Bucket {
    fn default() -> Self {
        Self { color: [0.0; 4], sampled: [0.0; 4], recentness: 0.0, libc: 1 }
    }
}

impl Bucket {
    /// Takes colour up where the dab is; returns the dab to paint, `None` for one that is skipped.
    pub fn load(&mut self, dab: &Dab, smudge: &Smudge, canvas: &impl Canvas) -> Option<Dab> {
        if smudge.fresh {
            *self = Self { libc: self.libc, ..Self::default() };
        }
        if smudge.length < 1.0 && !self.update(smudge, canvas) {
            return None;
        }
        let (color, alpha) = self.apply(smudge);
        let [r, g, b] = color_dynamics(color, smudge.dynamics);
        Some(Dab {
            color: RgbaF32 { r, g, b, a: 1.0 },
            // The smudge bucket can be partly transparent; the brush drags that along.
            alpha_eraser: (alpha * dab.alpha_eraser).clamp(0.0, 1.0),
            paint: smudge.paint,
            ..*dab
        })
    }

    /// Port of `update_smudge_color`; false when the dab is not to be painted.
    fn update(&mut self, smudge: &Smudge, canvas: &impl Canvas) -> bool {
        let mut factor = smudge.length.max(0.01);
        // The sampled colour is used again until it is this old.
        self.recentness *= factor;
        let threshold = (0.5 * factor).m_powf(smudge.length_log).min(1.0) + 1e-16;
        let [r, g, b, a] = if self.recentness < threshold {
            // The first time, the bucket is filled with the sample.
            if self.recentness == 0.0 {
                factor = 0.0;
            }
            self.recentness = 1.0;
            let sample = if smudge.paint > 0.0 {
                self.pigment(smudge, canvas)
            } else {
                average(canvas, smudge.x, smudge.y, smudge.radius)
            };
            let limit = smudge.transparency;
            if (limit > 0.0 && sample.a < limit) || (limit < 0.0 && sample.a > -limit) {
                // Neither kept as the sampled colour nor mixed in, like upstream.
                return false;
            }
            self.sampled = [sample.r, sample.g, sample.b, sample.a];
            self.sampled
        } else {
            self.sampled
        };
        if smudge.paint > 0.0 {
            if a > 0.01 {
                self.color = mix_colors(self.color, [r, g, b, a], factor, smudge.paint);
            } else {
                self.color[3] = (self.color[3] + a) * 0.5;
            }
        } else {
            let new = (1.0 - factor) * a;
            for (kept, sampled) in self.color.iter_mut().zip([r, g, b]) {
                *kept = *kept * factor + sampled * new;
            }
            self.color[3] = (self.color[3] * factor + (1.0 - factor) * a).clamp(0.0, 1.0);
        }
        true
    }

    /// Port of `apply_smudge`: the dab's colour and how opaque it is.
    fn apply(&self, smudge: &Smudge) -> ([f32; 3], f32) {
        let amount = smudge.amount;
        let alpha = ((1.0 - amount) + amount * self.color[3]).clamp(0.0, 1.0);
        let own = smudge.color;
        if amount <= 0.0 || alpha <= 0.0 {
            return (own, alpha);
        }
        if smudge.paint > 0.0 {
            let mixed = mix_colors(self.color, [own[0], own[1], own[2], 1.0], amount, smudge.paint);
            return ([0, 1, 2].map(|channel| mixed[channel].clamp(0.0, 1.0)), alpha);
        }
        let rest = 1.0 - amount;
        ([0, 1, 2].map(|channel| ((amount * self.color[channel] + rest * own[channel]) / alpha).clamp(0.0, 1.0)), alpha)
    }

    /// The C library's `rand()` (BSD and macOS), from a fresh process on.
    fn c_rand(&mut self) -> u32 {
        let before = if self.libc == 0 { 123_459_876 } else { self.libc } as i64;
        let next = 16807 * (before % 127_773) - 2836 * (before / 127_773);
        self.libc = if next < 0 { next + 0x7fff_ffff } else { next } as u64;
        self.libc as u32
    }

    /// Port of `get_color_pixels_accumulate` (`paint` above 0): a running average, the geometric mean
    /// of ten spectral channels mixed with the plain one by `paint`. Above a radius of 2 it looks at
    /// every `radius * 7`-th pixel and a random few.
    fn pigment(&mut self, smudge: &Smudge, canvas: &impl Canvas) -> RgbaF32 {
        let radius = smudge.radius.max(1.0);
        let paint = smudge.paint;
        let interval = if radius <= 2.0 { 1 } else { (radius * 7.0) as u32 };
        let threshold = (1.0 / (7.0 * radius) * 2_147_483_647_f32) as u32;
        let mut draw = 0;
        let mut weight = 0.0_f32;
        let mut alpha = 0.0_f32;
        // The spectral average starts from black; the first pixel replaces it.
        let mut spectral = rgb_to_spectral(0.0, 0.0, 0.0);
        let mut plain = [0.0_f32; 3];
        sweep(canvas, smudge.x, smudge.y, radius, |tile, pixels| {
            let mut count = 0;
            pixels(&mut |column, row, mask| {
                let taken = count == 0
                    || interval > 1
                        && threshold
                            > match smudge.numbers {
                                None => self.c_rand(),
                                Some((seed, dab)) => {
                                    draw += 1;
                                    (mix(mix(mix(seed ^ 0x736d_7564_6765) ^ dab) ^ draw) >> 33) as u32
                                }
                            };
                count = (count + 1) % interval;
                if !taken {
                    return;
                }
                let p = tile.map_or([0; 4], |tile| tile[row][column]);
                let a = mask as f32 * f32::from(p[3]) / (1u32 << 30) as f32;
                let total = a + alpha;
                weight += mask as f32 / FIX15_ONE as f32;
                let (mut new, mut old) = (1.0_f32, 1.0_f32);
                if total > 0.0 {
                    new = a / total;
                    old = 1.0 - new;
                }
                if p[3] > 0 {
                    let straight = [0, 1, 2].map(|channel| f32::from(p[channel]) / f32::from(p[3]));
                    let seen = rgb_to_spectral(straight[0], straight[1], straight[2]);
                    for (kept, seen) in spectral.iter_mut().zip(seen) {
                        *kept = fastpow(seen, new) * fastpow(*kept, old);
                    }
                    if paint < 1.0 {
                        for channel in 0..3 {
                            plain[channel] = f32::from(p[channel]) * new / f32::from(p[3]) + plain[channel] * old;
                        }
                    }
                }
                alpha += a;
            });
        });
        if weight <= 0.0 {
            return RgbaF32::TRANSPARENT;
        }
        alpha /= weight;
        let (r, g, b) = spectral_to_rgb(&spectral);
        let mixed = |spectral: f32, plain: f32| spectral * paint + (1.0 - paint) * plain;
        straight([mixed(r, plain[0]), mixed(g, plain[1]), mixed(b, plain[2])], alpha)
    }
}

fn straight([r, g, b]: [f32; 3], alpha: f32) -> RgbaF32 {
    let a = alpha.clamp(0.0, 1.0);
    if alpha > 0.0 {
        RgbaF32 { r: r.clamp(0.0, 1.0), g: g.clamp(0.0, 1.0), b: b.clamp(0.0, 1.0), a }
    } else {
        // All transparent: libmypaint hands back an ugly green, so that a mistake shows.
        RgbaF32 { r: 0.0, g: 1.0, b: 0.0, a }
    }
}

/// Goes over the tiles a sampling dab touches, row by row; `each` gets the tile and a way through its
/// pixels `(column, row, mask)`.
fn sweep(
    canvas: &impl Canvas,
    x: f32,
    y: f32,
    radius: f32,
    mut each: impl FnMut(Option<&TilePixels>, &mut dyn FnMut(&mut dyn FnMut(usize, usize, u32))),
) {
    let side = TILE_SIZE as i32;
    let reach = radius + 1.0;
    let whole = (i32::MIN, i32::MIN, i32::MAX, i32::MAX);
    let clip = canvas.clip().unwrap_or(whole);
    let x0 = ((x - reach).floor() as i32).max(clip.0);
    let y0 = ((y - reach).floor() as i32).max(clip.1);
    let x1 = ((x + reach).floor() as i32).min(clip.2);
    let y1 = ((y + reach).floor() as i32).min(clip.3);
    if x0 > x1 || y0 > y1 {
        return;
    }
    for ty in y0.div_euclid(side)..=y1.div_euclid(side) {
        for tx in x0.div_euclid(side)..=x1.div_euclid(side) {
            let inside = (
                (x0 - tx * side).max(0),
                (y0 - ty * side).max(0),
                (x1 - tx * side).min(side - 1),
                (y1 - ty * side).min(side - 1),
            );
            each(canvas.tile(tx, ty), &mut |pixel| for_each_mask_pixel(x, y, radius, tx, ty, inside, pixel));
        }
    }
}

/// The average colour around a place, weighted like a dab of hardness 0.5: port of
/// `get_color_pixels_legacy`, which adds up per tile in truncated fix15 before widening to float.
pub fn average(canvas: &impl Canvas, x: f32, y: f32, radius: f32) -> RgbaF32 {
    let radius = radius.max(1.0);
    let mut weight = 0.0_f32;
    let mut sums = [0.0_f32; 4];
    sweep(canvas, x, y, radius, |tile, pixels| {
        let mut tile_weight = 0u32;
        let mut tile_sums = [0u32; 4];
        pixels(&mut |column, row, mask| {
            tile_weight += mask;
            if let Some(tile) = tile {
                for (sum, value) in tile_sums.iter_mut().zip(tile[row][column]) {
                    *sum += mask * u32::from(value) / FIX15_ONE;
                }
            }
        });
        weight += tile_weight as f32;
        for (sum, tile_sum) in sums.iter_mut().zip(tile_sums) {
            *sum += tile_sum as f32;
        }
    });
    if weight <= 0.0 {
        return RgbaF32::TRANSPARENT;
    }
    let alpha = sums[3] / weight;
    // Sampling un-premultiplies with the weighted alpha.
    straight([0, 1, 2].map(|channel| sums[channel] / weight / alpha), alpha)
}
