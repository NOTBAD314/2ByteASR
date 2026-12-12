//! The clone stamp: a stroke that copies pixels of another picture instead of painting a colour.
//!
//! The stroke is a mask, painted by itself like a brush stroke. Under it goes the source picture,
//! moved by the stroke's `offset`: the layer's pixel (x, y) shows the source at (x, y) + offset.
//! Offsets are whole numbers of 1/64 px and mix the four pixels around with integer weights.
//! Outside the source picture there is nothing, and nothing is copied from there.
//!
//! Which picture that is belongs to the moment, not to the stroke: a frame names it next to the
//! stroke's key. So the mask is painted once, and a source that runs along (a video) only swaps the
//! picture under it.

use hokusai::TilePixels;

use crate::blend::{Blend, ONE, SIDE, blend_pixel};
use crate::plan::TileAt;
use crate::{Error, check_size};

/// 1/64 px, like the pen's samples.
const PARTS: i32 = 64;

/// A source picture the application handed over: B, G, R, A with straight alpha, row by row.
pub(crate) struct Picture {
    width: i32,
    height: i32,
    data: Vec<u8>,
    /// Names the picture in the tile cache; a number no other picture of this process gets.
    pub serial: u64,
}

impl std::fmt::Debug for Picture {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Picture {}x{} #{}", self.width, self.height, self.serial)
    }
}

impl Picture {
    pub fn new(width: u32, height: u32, data: Vec<u8>, serial: u64) -> Result<Self, Error> {
        check_size(width, height)?;
        let expected = width as usize * height as usize * 4;
        if data.len() != expected {
            return Err(Error::Invalid(format!("picture: {width}x{height} needs {expected} bytes, found {}", data.len())));
        }
        Ok(Self { width: width as i32, height: height as i32, data, serial })
    }

    pub fn bytes(&self) -> usize {
        self.data.len()
    }

    /// `line.len()` pixels from (x, y) on in premultiplied fix15 r, g, b, a.
    fn read(&self, x: i32, y: i32, line: &mut [[u32; 4]]) {
        line.fill([0; 4]);
        let (from, to) = (x.max(0), (x + line.len() as i32).min(self.width));
        if y < 0 || y >= self.height || from >= to {
            return;
        }
        let row = y as usize * self.width as usize;
        let data = &self.data[(row + from as usize) * 4..(row + to as usize) * 4];
        for (pixel, bytes) in line[(from - x) as usize..].iter_mut().zip(data.chunks_exact(4)) {
            let [b, g, r, a] = [0, 1, 2, 3].map(|channel| u32::from(bytes[channel]));
            let alpha = (a * ONE + 127) / 255;
            let color = |value: u32| (value * alpha + 127) / 255;
            *pixel = [color(r), color(g), color(b), alpha];
        }
    }
}

/// One pixel more than a tile is wide: the neighbour of the last one.
type Line = [[u32; 4]; SIDE as usize + 1];

/// Reads a picture moved by an offset, row by row.
struct Moved<'a> {
    picture: &'a Picture,
    /// Whole pixels, then 1/64 of one.
    shift: [i32; 2],
    part: [u32; 2],
    /// Two rows of the picture, and where the first begins: going down a tile each is read once.
    rows: [Line; 2],
    at: Option<(i32, i32, usize)>,
}

impl<'a> Moved<'a> {
    fn new(picture: &'a Picture, offset: [i32; 2]) -> Self {
        Self {
            picture,
            shift: offset.map(|value| value.div_euclid(PARTS)),
            part: offset.map(|value| value.rem_euclid(PARTS) as u32),
            rows: [[[0; 4]; SIDE as usize + 1]; 2],
            at: None,
        }
    }

    /// `count` pixels of the moved picture from the layer's (x, y) on, in the first row.
    fn row(&mut self, x: i32, y: i32, count: usize) {
        let (x, y) = (x + self.shift[0], y + self.shift[1]);
        if self.at == Some((x, y - 1, count)) {
            self.rows.swap(0, 1);
        } else {
            self.picture.read(x, y, &mut self.rows[0][..=count]);
        }
        self.at = (self.part[1] != 0).then(|| {
            self.picture.read(x, y + 1, &mut self.rows[1][..=count]);
            (x, y, count)
        });
    }

    #[inline]
    fn pixel(&self, column: usize) -> [u32; 4] {
        let parts = PARTS as u32;
        let [right, down] = self.part;
        let [upper, lower] = &self.rows;
        if right == 0 && down == 0 {
            return upper[column];
        }
        std::array::from_fn(|channel| {
            let across = |row: &Line| row[column][channel] * (parts - right) + row[column + 1][channel] * right;
            let below = if down == 0 { 0 } else { across(lower) * down };
            (across(upper) * (parts - down) + below + parts * parts / 2) / (parts * parts)
        })
    }

    /// Puts the picture onto `below`, from the layer's (x, y) on, where the stroke's mask (its alpha) is.
    fn blend(&mut self, below: &mut [[u16; 4]], mask: &[[u16; 4]], (x, y): (i32, i32), opacity: u32, blend: Blend) {
        let Some(first) = mask.iter().position(|mask| mask[3] != 0) else { return };
        let last = mask.iter().rposition(|mask| mask[3] != 0).unwrap_or(first);
        self.row(x + first as i32, y, last - first + 1);
        for (column, (below, mask)) in below[first..=last].iter_mut().zip(&mask[first..=last]).enumerate() {
            let cover = u32::from(mask[3]);
            if cover == 0 {
                continue;
            }
            let source = self.pixel(column);
            if cover == ONE && opacity == ONE && source[3] == ONE && blend == Blend::Normal {
                *below = source.map(|value| value as u16);
            } else {
                blend_pixel(below, source.map(|value| (value * cover / ONE) as u16), opacity, blend);
            }
        }
    }
}

/// Puts the source picture onto a part of a tile's row, at most a tile wide, where the mask is.
pub(crate) fn blend_row(
    below: &mut [[u16; 4]],
    mask: &[[u16; 4]],
    picture: &Picture,
    offset: [i32; 2],
    at: (i32, i32),
    opacity: u32,
    blend: Blend,
) {
    Moved::new(picture, offset).blend(below, mask, at, opacity, blend);
}

pub(crate) fn blend_tile(
    below: &mut TilePixels,
    mask: &TilePixels,
    picture: &Picture,
    offset: [i32; 2],
    (tx, ty): TileAt,
    opacity: u32,
    blend: Blend,
) {
    let mut moved = Moved::new(picture, offset);
    for (row, (below, mask)) in below.iter_mut().zip(mask).enumerate() {
        moved.blend(below, mask, (tx * SIDE, ty * SIDE + row as i32), opacity, blend);
    }
}
