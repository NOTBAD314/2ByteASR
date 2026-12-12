//! Pixel blending — port of libmypaint's `brushmodes.c`.
//!
//! Coordinate / color conventions:
//! - Tile pixels are RGBA **fix15** (`u16` in `[0, 32768]`), **premultiplied**
//!   alpha, **linear sRGB**.
//! - Dab position `(x, y)` is in world-pixel space (sub-pixel f32).
//! - Dab `color` is straight-alpha linear sRGB; we premultiply at blend time.
//!
//! 2ByteASR keeps `BlendMode_Normal`, `Normal_and_Eraser` and `LockAlpha` and their spectral `_Paint`
//! versions, drawn one tile at a time (`PreparedDab`); Colorize and Posterize are left out, colour
//! sampling is in `crate::smudge`.

#![allow(clippy::needless_range_loop, clippy::too_many_arguments)]

use crate::color::RgbaF32;
use crate::fix15::FIX15_ONE;
use crate::math::Math;
use crate::spectral::{fastpow, rgb_to_spectral, spectral_blend_factor, spectral_to_rgb};
use crate::surface::Dab;
use crate::tile::{TilePixels, TILE_SIZE};

/// Two-segment hardness falloff matching libmypaint's `calculate_opa`.
///
/// `rr` is squared normalized distance (`r² / radius²`). Returns 0 outside
/// the dab. At `rr = hardness` the two segments meet at value `hardness`,
/// giving a smooth ramp from 1 at center to 0 at the edge.
#[inline]
fn opa_at(rr: f32, hardness: f32) -> f32 {
    if rr > 1.0 {
        return 0.0;
    }
    if hardness >= 1.0 {
        // Solid disk; no falloff.
        return if rr <= 1.0 { 1.0 } else { 0.0 };
    }
    if hardness <= 0.0 {
        // Degenerate — libmypaint treats as infinitely soft (linear from 1→0).
        return 1.0 - rr;
    }
    if rr <= hardness {
        // segment1: 1 + rr*(1 - 1/hardness)
        1.0 + rr * (1.0 - 1.0 / hardness)
    } else {
        // segment2: hardness/(1-hardness) * (1 - rr)
        (hardness / (1.0 - hardness)) * (1.0 - rr)
    }
}

/// Compute squared normalized distance from dab center, accounting for
/// `aspect_ratio` (≥1) and `angle` (degrees).
#[inline]
fn rr_at(px: f32, py: f32, x: f32, y: f32, aspect: f32, cs: f32, sn: f32, inv_r2: f32) -> f32 {
    // libmypaint uses pixel center coordinates (px + 0.5, py + 0.5).
    let yy = py + 0.5 - y;
    let xx = px + 0.5 - x;
    let yyr = (yy * cs - xx * sn) * aspect;
    let xxr = yy * sn + xx * cs;
    (yyr * yyr + xxr * xxr) * inv_r2
}

/// libmypaint's `calculate_r_sample` — squared elliptical distance from
/// the dab centre (in pixel-relative coordinates, not normalised).
#[inline]
fn r_sample(x: f32, y: f32, aspect: f32, sn: f32, cs: f32) -> f32 {
    let yyr = (y * cs - x * sn) * aspect;
    let xxr = y * sn + x * cs;
    yyr * yyr + xxr * xxr
}

/// libmypaint's `sign_point_in_line`.
#[inline]
fn sign_point_in_line(px: f32, py: f32, vx: f32, vy: f32) -> f32 {
    (px - vx) * (-vy) - vx * (py - vy)
}

/// libmypaint's `closest_point_to_line` — orthogonal projection onto
/// the line through the origin spanned by `(lx, ly)`.
#[inline]
fn closest_point_to_line(lx: f32, ly: f32, px: f32, py: f32) -> (f32, f32) {
    let l2 = lx * lx + ly * ly;
    let dot = px * lx + py * ly;
    let t = dot / l2;
    (lx * t, ly * t)
}

/// libmypaint's `calculate_rr_antialiased`. Returns an AA-corrected
/// squared normalised distance for sub-pixel edge fading. Used for
/// dabs with `radius < 3` where the plain `rr_at` value would alias
/// hard at the dab boundary.
#[inline]
fn rr_at_aa(
    px: f32,
    py: f32,
    x: f32,
    y: f32,
    aspect: f32,
    cs: f32,
    sn: f32,
    inv_r2: f32,
    r_aa_start: f32,
) -> f32 {
    let pixel_right = x - px;
    let pixel_bottom = y - py;
    let pixel_center_x = pixel_right - 0.5;
    let pixel_center_y = pixel_bottom - 0.5;
    let pixel_left = pixel_right - 1.0;
    let pixel_top = pixel_bottom - 1.0;

    let (nearest_x, nearest_y, rr_near);
    if pixel_left < 0.0 && pixel_right > 0.0 && pixel_top < 0.0 && pixel_bottom > 0.0 {
        nearest_x = 0.0;
        nearest_y = 0.0;
        rr_near = 0.0;
    } else {
        let (nx, ny) = closest_point_to_line(cs, sn, pixel_center_x, pixel_center_y);
        nearest_x = nx.clamp(pixel_left, pixel_right);
        nearest_y = ny.clamp(pixel_top, pixel_bottom);
        let r_near = r_sample(nearest_x, nearest_y, aspect, sn, cs);
        rr_near = r_near * inv_r2;
    }

    if rr_near > 1.0 {
        return rr_near;
    }

    let center_sign = sign_point_in_line(pixel_center_x, pixel_center_y, cs, -sn);
    let rad_area_1 = (1.0_f32 / core::f32::consts::PI).sqrt();
    let (farthest_x, farthest_y) = if center_sign < 0.0 {
        (nearest_x - sn * rad_area_1, nearest_y + cs * rad_area_1)
    } else {
        (nearest_x + sn * rad_area_1, nearest_y - cs * rad_area_1)
    };

    let r_far = r_sample(farthest_x, farthest_y, aspect, sn, cs);
    let rr_far = r_far * inv_r2;

    if r_far < r_aa_start {
        return (rr_far + rr_near) * 0.5;
    }

    let visibility_near = 1.0 - rr_near;
    let delta = rr_far - rr_near;
    let delta2 = 1.0 + delta;
    let visibility_near_norm = visibility_near / delta2;
    1.0 - visibility_near_norm
}

/// The colour, masks and opacities of one dab, worked out once for all the tiles it touches.
///
/// Port of `draw_dab_internal` / `process_op` (mypaint-tiled-surface.c): same rejections, same
/// geometry, same truncation points. Only the order of the loops differs: the mask is not collected
/// in a list first, each pixel is blended as soon as its mask value is known.
pub struct PreparedDab {
    x: f32,
    y: f32,
    radius: f32,
    inv_r2: f32,
    hardness: f32,
    aspect: f32,
    cs: f32,
    sn: f32,
    r_aa_start: f32,
    src: [u32; 3],
    /// Opacity of the normal (or erasing) pass; `None` when fully locked.
    normal: Option<u32>,
    color_a: u32,
    /// Opacity of the lock-alpha pass.
    locked: Option<u32>,
    /// The same two passes once more for the part that mixes like pigment.
    pigment: Option<Pigment>,
}

struct Pigment {
    normal: Option<u32>,
    locked: Option<u32>,
    /// The colour in ten spectral channels.
    spectral: [f32; 10],
    /// The dab is fully opaque paint: `Normal_Paint` instead of `Normal_and_Eraser_Paint`.
    solid: bool,
}

impl PreparedDab {
    /// `None` for a dab that paints nothing.
    pub fn new(dab: &Dab) -> Option<Self> {
        // libmypaint's draw_dab_internal rejects degenerate dabs outright. Written so that a value
        // that is not a number is rejected as well.
        if !(dab.radius >= 0.1 && dab.hardness > 0.0 && dab.opaque > 0.0) || !(dab.x.abs() < 1e7 && dab.y.abs() < 1e7) {
            return None;
        }
        let radius = dab.radius;
        let aspect = dab.aspect_ratio.max(1.0);
        // C render_dab_mask: `float angle_rad = angle/360*2*M_PI` — f32 up to
        // the `*2`, then promoted to double for the M_PI multiply and narrowed
        // back. Keep the same rounding points.
        let angle = ((dab.angle / 360.0 * 2.0) as f64 * std::f64::consts::PI) as f32;
        // Sub-pixel sampling (calculate_rr_antialiased) only for `radius < 3`.
        let r_aa_start = if radius < 3.0 {
            let start = if radius > 1.0 { radius - 1.0 } else { 0.0 };
            start * start / aspect
        } else {
            -1.0
        };
        // C truncates the straight-alpha colour to fix15 once, up front, and passes each blend's
        // opacity as `float-product * (1<<15)` into a uint16_t.
        let fix = |v: f32| -> u32 { (v.clamp(0.0, 1.0) * FIX15_ONE as f32) as u32 };
        let RgbaF32 { r, g, b, .. } = dab.color;
        let opaque = dab.opaque.clamp(0.0, 1.0);
        let lock_alpha = dab.lock_alpha.clamp(0.0, 1.0);
        let color_a = dab.alpha_eraser.clamp(0.0, 1.0);
        let src = [fix(r), fix(g), fix(b)];
        let paint = dab.paint.clamp(0.0, 1.0);
        let rest = 1.0 - paint;
        let pigment = (paint > 0.0).then(|| {
            let [r, g, b] = src.map(|value| value as f32 / FIX15_ONE as f32);
            Pigment {
                normal: (lock_alpha < 1.0).then(|| fix((1.0 - lock_alpha) * opaque * paint)),
                locked: (lock_alpha > 0.0 && color_a > 0.0).then(|| fix(lock_alpha * opaque * paint)),
                spectral: rgb_to_spectral(r, g, b),
                solid: color_a == 1.0,
            }
        });
        Some(Self {
            x: dab.x,
            y: dab.y,
            radius,
            inv_r2: 1.0 / (radius * radius),
            hardness: dab.hardness.clamp(0.0, 1.0),
            aspect,
            cs: angle.m_cos(),
            sn: angle.m_sin(),
            r_aa_start,
            src,
            normal: (lock_alpha < 1.0 && paint < 1.0).then(|| fix((1.0 - lock_alpha) * opaque * rest)),
            color_a: fix(color_a),
            locked: (lock_alpha > 0.0 && color_a > 0.0 && paint < 1.0).then(|| fix(lock_alpha * opaque * rest)),
            pigment,
        })
    }

    /// The pixels the dab may touch: `(x0, y0, x1, y1)`, all inclusive. libmypaint's box is
    /// `radius + 1` on both axes whatever the angle.
    pub fn bounds(&self) -> (i32, i32, i32, i32) {
        let reach = self.radius + 1.0;
        (
            (self.x - reach).floor() as i32,
            (self.y - reach).floor() as i32,
            (self.x + reach).floor() as i32,
            (self.y + reach).floor() as i32,
        )
    }

    /// Paints the part of the dab inside tile `(tx, ty)`.
    pub fn draw(&self, tile: &mut TilePixels, tx: i32, ty: i32) {
        const ONE: u32 = FIX15_ONE;
        // render_dab_mask works in tile-local coordinates and computes the box from the local centre.
        let x = self.x - (tx * TILE_SIZE as i32) as f32;
        let y = self.y - (ty * TILE_SIZE as i32) as f32;
        let reach = self.radius + 1.0;
        let last = TILE_SIZE as i32 - 1;
        let (x0, x1) = (((x - reach).floor() as i32).max(0), ((x + reach).floor() as i32).min(last));
        let (y0, y1) = (((y - reach).floor() as i32).max(0), ((y + reach).floor() as i32).min(last));
        for py in y0..=y1 {
            let row = &mut tile[py as usize];
            let (mut from, mut to) = (x0, x1);
            if self.aspect == 1.0 && self.r_aa_start < 0.0 {
                // A round dab leaves the corners of its box alone: skip to where the row meets the
                // circle, a pixel wider than that on both sides.
                let dy = py as f32 + 0.5 - y;
                let half = (self.radius * self.radius - dy * dy).max(0.0).sqrt() + 1.5;
                from = from.max((x - half).floor() as i32);
                to = to.min((x + half).floor() as i32);
            }
            for px in from..=to {
                let rr = if self.r_aa_start >= 0.0 {
                    rr_at_aa(px as f32, py as f32, x, y, self.aspect, self.cs, self.sn, self.inv_r2, self.r_aa_start)
                } else {
                    rr_at(px as f32, py as f32, x, y, self.aspect, self.cs, self.sn, self.inv_r2)
                };
                let mask = (opa_at(rr, self.hardness) * ONE as f32) as u32;
                if mask == 0 {
                    continue;
                }
                let pixel = &mut row[px as usize];
                if let Some(opacity) = self.normal {
                    blend_normal_and_eraser(pixel, mask, self.src, self.color_a, opacity);
                }
                if let Some(opacity) = self.locked {
                    blend_lock_alpha(pixel, mask, self.src, opacity);
                }
                if let Some(pigment) = &self.pigment {
                    if let Some(opacity) = pigment.normal {
                        if pigment.solid {
                            blend_normal_paint(pixel, mask, self.src, &pigment.spectral, opacity);
                        } else {
                            blend_normal_and_eraser_paint(pixel, mask, self.src, &pigment.spectral, self.color_a, opacity);
                        }
                    }
                    if let Some(opacity) = pigment.locked {
                        blend_lock_alpha_paint(pixel, mask, self.src, &pigment.spectral, opacity);
                    }
                }
            }
        }
    }
}

/// `draw_dab_pixels_BlendMode_Normal_and_Eraser`: premultiplied source-over in fix15 integers with
/// libmypaint's truncation points; the source scales with `color_a`, so `color_a < 1` erases. At
/// `color_a` 1 this is `BlendMode_Normal` digit for digit.
#[inline]
fn blend_normal_and_eraser(p: &mut [u16; 4], mask: u32, src: [u32; 3], color_a: u32, opacity: u32) {
    const ONE: u32 = FIX15_ONE;
    let cover = mask * opacity / ONE;
    let opa_b = ONE - cover;
    let opa_a = cover * color_a / ONE;
    p[3] = (opa_a + opa_b * p[3] as u32 / ONE) as u16;
    p[0] = ((opa_a * src[0] + opa_b * p[0] as u32) / ONE) as u16;
    p[1] = ((opa_a * src[1] + opa_b * p[1] as u32) / ONE) as u16;
    p[2] = ((opa_a * src[2] + opa_b * p[2] as u32) / ONE) as u16;
}

/// `draw_dab_pixels_BlendMode_LockAlpha`: changes the colour where there already is paint; the
/// destination alpha is left untouched.
#[inline]
fn blend_lock_alpha(p: &mut [u16; 4], mask: u32, src: [u32; 3], opacity: u32) {
    const ONE: u32 = FIX15_ONE;
    let cover = mask * opacity / ONE;
    let opa_b = ONE - cover;
    let opa_a = cover * p[3] as u32 / ONE;
    p[0] = ((opa_a * src[0] + opa_b * p[0] as u32) / ONE) as u16;
    p[1] = ((opa_a * src[1] + opa_b * p[1] as u32) / ONE) as u16;
    p[2] = ((opa_a * src[2] + opa_b * p[2] as u32) / ONE) as u16;
}

/// The weighted geometric mean of the dab's colour and the pixel's, as straight RGB.
#[inline]
fn mixed_paint(p: &[u16; 4], spec_a: &[f32; 10], fac_a: f32) -> [f32; 3] {
    let a0 = p[3] as f32;
    let spec_b = rgb_to_spectral(p[0] as f32 / a0, p[1] as f32 / a0, p[2] as f32 / a0);
    let fac_b = 1.0 - fac_a;
    let mut mix = [0.0_f32; 10];
    for i in 0..10 {
        mix[i] = fastpow(spec_a[i], fac_a) * fastpow(spec_b[i], fac_b);
    }
    let (r, g, b) = spectral_to_rgb(&mix);
    [r, g, b]
}

/// `draw_dab_pixels_BlendMode_Normal_Paint`: full spectral source-over, opacity at least 150.
#[inline]
fn blend_normal_paint(p: &mut [u16; 4], mask: u32, src: [u32; 3], spec_a: &[f32; 10], opacity: u32) {
    const ONE: u32 = FIX15_ONE;
    // "pigment-mode does not like very low opacity" (brushmodes.c:87).
    let opa_a = mask * opacity.max(150) / ONE;
    let opa_b = ONE - opa_a;
    let a_out = opa_a + opa_b * p[3] as u32 / ONE;
    if p[3] == 0 {
        // Nothing to mix with: plain additive.
        for i in 0..3 {
            p[i] = ((opa_a * src[i] + opa_b * p[i] as u32) / ONE) as u16;
        }
    } else {
        let mixed = mixed_paint(p, spec_a, opa_a as f32 / a_out as f32);
        for i in 0..3 {
            p[i] = (mixed[i] * a_out as f32 + 0.5) as u16;
        }
    }
    p[3] = a_out as u16;
}

/// `draw_dab_pixels_BlendMode_Normal_and_Eraser_Paint`: goes from additive to spectral as the canvas
/// gets more opaque; no least opacity.
#[inline]
fn blend_normal_and_eraser_paint(p: &mut [u16; 4], mask: u32, src: [u32; 3], spec_a: &[f32; 10], color_a: u32, opacity: u32) {
    const ONE: u32 = FIX15_ONE;
    let opa_a = mask * opacity / ONE;
    let opa_b = ONE - opa_a;
    let opa_a2 = opa_a * color_a / ONE;
    let a0 = p[3] as u32;
    let opa_out = opa_a2 + opa_b * a0 / ONE;
    let spectral_factor = spectral_blend_factor(a0 as f32 / ONE as f32).clamp(0.0, 1.0);
    let additive_factor = 1.0 - spectral_factor;
    let mut rgb = [0u32; 3];
    if additive_factor != 0.0 {
        for i in 0..3 {
            rgb[i] = (opa_a2 * src[i] + opa_b * p[i] as u32) / ONE;
        }
    }
    if spectral_factor != 0.0 && a0 != 0 {
        let fac_a = opa_a as f32 / (opa_a + opa_b * a0 / ONE) as f32 * (color_a as f32 / ONE as f32);
        let mixed = mixed_paint(p, spec_a, fac_a);
        for i in 0..3 {
            rgb[i] = (additive_factor * rgb[i] as f32 + spectral_factor * mixed[i] * opa_out as f32) as u32;
        }
    }
    *p = [rgb[0] as u16, rgb[1] as u16, rgb[2] as u16, opa_out as u16];
}

/// `draw_dab_pixels_BlendMode_LockAlpha_Paint`: the spectral version of lock-alpha.
#[inline]
fn blend_lock_alpha_paint(p: &mut [u16; 4], mask: u32, src: [u32; 3], spec_a: &[f32; 10], opacity: u32) {
    const ONE: u32 = FIX15_ONE;
    let cover = mask * opacity.max(150) / ONE;
    let opa_b = ONE - cover;
    let opa_a = cover * p[3] as u32 / ONE;
    if p[3] == 0 {
        for i in 0..3 {
            p[i] = ((opa_a * src[i] + opa_b * p[i] as u32) / ONE) as u16;
        }
        return;
    }
    let a_out = opa_a + opa_b * p[3] as u32 / ONE;
    let mixed = mixed_paint(p, spec_a, opa_a as f32 / a_out as f32);
    *p = [0, 1, 2, 3].map(|i| if i == 3 { a_out as u16 } else { (mixed[i] * a_out as f32 + 0.5) as u16 });
}

/// The pixels of one tile under a sampling dab, with `render_dab_mask`'s geometry: hardness 0.5,
/// sub-pixel edges below a radius of 3, the mask in truncated fix15, zero entries left out. `inside`
/// is the part of the tile looked at, `(x0, y0, x1, y1)`, all inclusive.
pub(crate) fn for_each_mask_pixel(
    x: f32,
    y: f32,
    radius: f32,
    tx: i32,
    ty: i32,
    inside: (i32, i32, i32, i32),
    f: &mut dyn FnMut(usize, usize, u32),
) {
    const HARDNESS: f32 = 0.5;
    let xl = x - (tx * TILE_SIZE as i32) as f32;
    let yl = y - (ty * TILE_SIZE as i32) as f32;
    let r_fringe = radius + 1.0;
    let x0 = ((xl - r_fringe).floor() as i32).max(inside.0);
    let y0 = ((yl - r_fringe).floor() as i32).max(inside.1);
    let x1 = ((xl + r_fringe).floor() as i32).min(inside.2);
    let y1 = ((yl + r_fringe).floor() as i32).min(inside.3);
    let inv_r2 = 1.0 / (radius * radius);
    let r_aa_start = if radius < 3.0 { (radius - 1.0).max(0.0) * (radius - 1.0).max(0.0) } else { -1.0 };
    for yp in y0..=y1 {
        for xp in x0..=x1 {
            let rr = if r_aa_start >= 0.0 {
                rr_at_aa(xp as f32, yp as f32, xl, yl, 1.0, 1.0, 0.0, inv_r2, r_aa_start)
            } else {
                rr_at(xp as f32, yp as f32, xl, yl, 1.0, 1.0, 0.0, inv_r2)
            };
            let mask = (opa_at(rr, HARDNESS) * FIX15_ONE as f32) as u32;
            if mask != 0 {
                f(xp as usize, yp as usize, mask);
            }
        }
    }
}
