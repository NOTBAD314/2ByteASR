//! Pixels and how strokes go onto the layer.
//!
//! The layer is 64 x 64 tiles of fix15 integers (1.0 is 1 << 15), premultiplied, in display values
//! (no transfer function), as in MyPaint. Integers truncate the same way everywhere.

use hokusai::{TILE_SIZE, TilePixels};

pub(crate) const ONE: u32 = 1 << 15;
pub(crate) const SIDE: i32 = TILE_SIZE as i32;

pub(crate) fn blank() -> Box<TilePixels> {
    Box::new([[[0; 4]; TILE_SIZE]; TILE_SIZE])
}

/// What a stroke does to the layer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Blend {
    /// Over the picture.
    Normal,
    /// Takes paint away.
    Erase,
    /// Changes the colour only where there is paint already.
    LockAlpha,
}

/// `opacity` (0..1) in fix15.
pub(crate) fn fixed(opacity: f64) -> u32 {
    (opacity * f64::from(ONE) + 0.5) as u32
}

/// Puts one premultiplied stroke pixel onto a layer pixel.
#[inline]
pub(crate) fn blend_pixel(below: &mut [u16; 4], stroke: [u16; 4], opacity: u32, blend: Blend) {
    let alpha = u32::from(stroke[3]) * opacity / ONE;
    if alpha == 0 {
        return;
    }
    let keep = ONE - alpha;
    match blend {
        Blend::Normal => {
            for channel in 0..3 {
                below[channel] = ((u32::from(stroke[channel]) * opacity + u32::from(below[channel]) * keep) / ONE) as u16;
            }
            below[3] = (alpha + u32::from(below[3]) * keep / ONE) as u16;
        }
        Blend::Erase => {
            for value in below.iter_mut() {
                *value = (u32::from(*value) * keep / ONE) as u16;
            }
        }
        Blend::LockAlpha => {
            let there = u32::from(below[3]);
            for channel in 0..3 {
                let over = u32::from(stroke[channel]) * opacity / ONE;
                below[channel] = ((over * there + u32::from(below[channel]) * keep) / ONE) as u16;
            }
        }
    }
}

/// Puts a whole stroke tile onto a layer tile.
pub(crate) fn blend_tile(below: &mut TilePixels, stroke: &TilePixels, opacity: u32, blend: Blend) {
    for (below, stroke) in below.iter_mut().zip(stroke) {
        for (below, stroke) in below.iter_mut().zip(stroke) {
            blend_pixel(below, *stroke, opacity, blend);
        }
    }
}

/// A colour covering `coverage` of 255 of a pixel.
#[inline]
pub(crate) fn covered(color: [u32; 3], coverage: u8) -> [u16; 4] {
    let alpha = (u32::from(coverage) * ONE + 127) / 255;
    [
        (color[0] * alpha / ONE) as u16,
        (color[1] * alpha / ONE) as u16,
        (color[2] * alpha / ONE) as u16,
        alpha as u16,
    ]
}

/// A 128-bit fingerprint of `words` added to `seed`. Names cached tiles; not a defence against
/// someone who builds collisions on purpose, every document here is the user's own.
pub(crate) fn fingerprint(seed: u128, words: impl IntoIterator<Item = u64>) -> u128 {
    fn mix(mut z: u64) -> u64 {
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }
    let (mut a, mut b) = (seed as u64, (seed >> 64) as u64);
    for word in words {
        a = mix(a.wrapping_add(0x9e37_79b9_7f4a_7c15) ^ word);
        b = mix(b.wrapping_add(0xd1b5_4a32_d192_ed03).rotate_left(17) ^ word.wrapping_mul(0xff51_afd7_ed55_8ccd) ^ a);
    }
    (u128::from(b) << 64) | u128::from(a)
}
