//! Layer tiles to the bytes the application takes, at the layer's size or another one.
//!
//! Brushes are always painted at the layer's own size and the picture is scaled afterwards. Painting
//! them smaller for a preview would place the dabs and their random offsets differently and round
//! thin lines away; scaling shows what the export shows.

use std::collections::VecDeque;

use crate::Layout;
use crate::blend::{ONE, SIDE};
use crate::layer::Tiles;
use crate::plan::Rect;

/// One fix15 premultiplied pixel as output bytes.
#[inline]
pub(crate) fn encode([r, g, b, a]: [u16; 4], layout: Layout) -> [u8; 4] {
    let a = u32::from(a);
    if a == 0 {
        return [0; 4];
    }
    let eight = |value: u32| ((value.min(a) * 255 + ONE / 2) / ONE) as u8;
    let (r, g, b) = (u32::from(r), u32::from(g), u32::from(b));
    let alpha = eight(a);
    if alpha == 0 {
        return [0; 4];
    }
    match layout {
        Layout::RgbaPremul => [eight(r), eight(g), eight(b), alpha],
        Layout::BgraPremul => [eight(b), eight(g), eight(r), alpha],
        Layout::BgraStraight if a == ONE => [eight(b), eight(g), eight(r), 255],
        Layout::BgraStraight => {
            let straight = |value: u32| ((value.min(a) * 255 + a / 2) / a) as u8;
            [straight(b), straight(g), straight(r), alpha]
        }
    }
}

pub(crate) fn encode_row(pixels: &[[u16; 4]], out: &mut [u8], layout: Layout) {
    for (pixel, out) in pixels.iter().zip(out.chunks_exact_mut(4)) {
        out.copy_from_slice(&encode(*pixel, layout));
    }
}

/// The layer at its own size.
pub(crate) fn same_size(tiles: &Tiles, width: u32, height: u32, layout: Layout) -> Vec<u8> {
    let mut out = vec![0; width as usize * height as usize * 4];
    let stride = width as usize * 4;
    for (tx, ty) in (Rect { x0: 0, y0: 0, x1: width as i32, y1: height as i32 }).tiles().cells() {
        let Some(tile) = tiles.get(tx, ty) else { continue };
        let (x, y) = ((tx * SIDE) as usize, (ty * SIDE) as usize);
        let across = (width as usize - x).min(SIDE as usize);
        for (row, line) in tile.iter().enumerate().take((height as usize - y).min(SIDE as usize)) {
            let at = (y + row) * stride + x * 4;
            encode_row(&line[..across], &mut out[at..at + across * 4], layout);
        }
    }
    out
}

/// For each output pixel along one side: the first source pixel and the weight of it and the next.
struct Weights {
    spans: Vec<(usize, usize, usize)>,
    weights: Vec<f32>,
}

impl Weights {
    /// Smaller: the average of the area under the pixel. Larger: between the two nearest.
    fn new(from: usize, to: usize) -> Self {
        let scale = from as f64 / to as f64;
        let (mut spans, mut weights) = (Vec::with_capacity(to), Vec::new());
        for index in 0..to {
            let at = weights.len();
            let first;
            if scale >= 1.0 {
                let (low, high) = (index as f64 * scale, ((index + 1) as f64 * scale).min(from as f64));
                first = (low as usize).min(from - 1);
                let last = (high.ceil() as usize).clamp(first + 1, from);
                for source in first..last {
                    let covered = high.min((source + 1) as f64) - low.max(source as f64);
                    weights.push((covered.max(0.0) / (high - low)) as f32);
                }
            } else {
                let center = ((index as f64 + 0.5) * scale - 0.5).clamp(0.0, (from - 1) as f64);
                first = (center as usize).min(from.saturating_sub(2));
                let part = (center - first as f64) as f32;
                weights.push(1.0 - part);
                if from > 1 {
                    weights.push(part);
                }
            }
            spans.push((first, at, weights.len() - at));
        }
        Self { spans, weights }
    }
}

/// The layer stretched to another size.
pub(crate) fn scaled(tiles: &Tiles, (width, height): (u32, u32), (to_width, to_height): (u32, u32), layout: Layout) -> Vec<u8> {
    let (width, height) = (width as usize, height as usize);
    let (across, down) = (Weights::new(width, to_width as usize), Weights::new(height, to_height as usize));
    let side = SIDE as usize;
    let columns = tiles.columns as usize;
    let filled: Vec<bool> = tiles.tiles.chunks(columns).map(|row| row.iter().any(Option::is_some)).collect();
    let mut out = vec![0; to_width as usize * to_height as usize * 4];
    let mut line = vec![[0.0f32; 4]; width];
    // Source rows already scaled across: (row, pixels), `None` for an empty one.
    let mut rows: VecDeque<(usize, Option<Vec<[f32; 4]>>)> = VecDeque::new();
    let mut spare: Vec<Vec<[f32; 4]>> = Vec::new();
    let mut sum = vec![[0.0f32; 4]; to_width as usize];
    for (target, &(first, at, count)) in out.chunks_exact_mut(to_width as usize * 4).zip(&down.spans) {
        while rows.front().is_some_and(|(row, _)| *row < first) {
            spare.extend(rows.pop_front().and_then(|(_, pixels)| pixels));
        }
        let next = rows.back().map_or(first, |(row, _)| row + 1);
        for row in next..first + count {
            if !filled[row / side] {
                rows.push_back((row, None));
                continue;
            }
            for (column, part) in line.chunks_mut(side).enumerate() {
                match tiles.get(column as i32, (row / side) as i32) {
                    Some(tile) => part.iter_mut().zip(&tile[row % side]).for_each(|(to, from)| *to = from.map(f32::from)),
                    None => part.fill([0.0; 4]),
                }
            }
            let mut pixels = spare.pop().unwrap_or_else(|| vec![[0.0; 4]; to_width as usize]);
            for (pixel, &(first, at, count)) in pixels.iter_mut().zip(&across.spans) {
                let mut total = [0.0f32; 4];
                for (source, weight) in line[first..first + count].iter().zip(&across.weights[at..at + count]) {
                    for channel in 0..4 {
                        total[channel] += source[channel] * weight;
                    }
                }
                *pixel = total;
            }
            rows.push_back((row, Some(pixels)));
        }
        if rows.iter().take(count).all(|(_, pixels)| pixels.is_none()) {
            continue;
        }
        sum.fill([0.0; 4]);
        for ((_, pixels), weight) in rows.iter().take(count).zip(&down.weights[at..at + count]) {
            let Some(pixels) = pixels else { continue };
            for (total, pixel) in sum.iter_mut().zip(pixels) {
                for channel in 0..4 {
                    total[channel] += pixel[channel] * weight;
                }
            }
        }
        for (pixel, out) in sum.iter().zip(target.chunks_exact_mut(4)) {
            out.copy_from_slice(&encode(pixel.map(|value| ((value + 0.5) as u32).min(ONE) as u16), layout));
        }
    }
    out
}
