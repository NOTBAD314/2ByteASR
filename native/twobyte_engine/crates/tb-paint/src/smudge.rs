//! Brushes that take colour up from the layer and carry it along.
//!
//! Such a stroke is not independent of what lies below it, so it cannot be painted tile by tile:
//! its dabs go onto working copies of the layer's tiles, all tiles at once, in the order the pen
//! made them. A [`Run`] is a stroke on the way there; a longer piece of the same stroke over the
//! same layer goes on from it. `layer` names the result after everything the stroke could look at.
//!
//! It looks at its own layer only, and never past the layer's edge: what is outside does not count,
//! so a picture is not bleached from its border inwards.

use std::collections::HashMap;

use hokusai::brushmodes::PreparedDab;
use hokusai::{Bucket, Canvas, TilePixels};

use crate::blend::{ONE, fixed};
use crate::layer::onto_layer;
use crate::plan::{Dabs, Rect, TileAt, tiles_under};
use crate::store::{Tile, to_paint};
use crate::stroke::Style;

struct Seen<'a> {
    tiles: &'a HashMap<TileAt, Tile>,
    canvas: Rect,
}

impl Canvas for Seen<'_> {
    fn tile(&self, tx: i32, ty: i32) -> Option<&TilePixels> {
        self.tiles.get(&(tx, ty)).and_then(|tile| tile.as_deref())
    }

    fn clip(&self) -> Option<(i32, i32, i32, i32)> {
        Some((self.canvas.x0, self.canvas.y0, self.canvas.x1 - 1, self.canvas.y1 - 1))
    }
}

/// The first dabs of a smudging stroke, painted.
#[derive(Clone)]
pub(crate) struct Run {
    bucket: Bucket,
    /// The layer's tiles the stroke has looked at, as it has left them.
    pub tiles: HashMap<TileAt, Tile>,
    /// How many of the stroke's dabs are in.
    pub done: u32,
}

impl Run {
    pub fn new(from: u32) -> Self {
        Self { bucket: Bucket::default(), tiles: HashMap::new(), done: from }
    }

    /// Paints the dabs up to `to`. `below` gives a tile of the layer without the stroke.
    pub fn go_on(&mut self, dabs: &Dabs, to: u32, style: &Style, canvas: Rect, below: impl Fn(TileAt) -> Tile) {
        let inside = canvas.tiles();
        for index in self.done..to {
            let (dab, smudge) = (&dabs.list[index as usize].dab, &dabs.smudges[index as usize]);
            if let Some((x0, y0, x1, y1)) = smudge.bounds() {
                for at in (Rect { x0, y0, x1: x1 + 1, y1: y1 + 1 }).intersection(canvas).tiles().cells() {
                    self.tiles.entry(at).or_insert_with(|| below(at));
                }
            }
            let Some(loaded) = self.bucket.load(dab, smudge, &Seen { tiles: &self.tiles, canvas }) else { continue };
            // A wash is mixed in as a whole afterwards (`mixed`), so its dabs are at full strength.
            let strength = if style.buildup { style.opacity } else { 1.0 };
            let dab = onto_layer(&loaded, strength, style.blend);
            let Some(prepared) = PreparedDab::new(&dab) else { continue };
            let takes_only = dab.alpha_eraser <= 0.0 || dab.lock_alpha >= 1.0;
            for at in tiles_under(&prepared, &dab).filter(|(x, y)| *x < inside.x1 && *y < inside.y1) {
                let tile = self.tiles.entry(at).or_insert_with(|| below(at));
                if tile.is_none() && takes_only {
                    continue; // nothing there to erase or recolour
                }
                prepared.draw(to_paint(tile), at.0, at.1);
            }
        }
        self.done = self.done.max(to);
    }

    /// The layer's tile with the stroke on, at the stroke's opacity.
    pub fn mixed(&self, at: TileAt, below: &Tile, style: &Style) -> Tile {
        let painted = self.tiles.get(&at)?.as_ref()?;
        let opacity = fixed(style.opacity);
        if style.buildup || opacity == ONE {
            return Some(painted.clone());
        }
        let mut tile = below.clone();
        for (below, painted) in to_paint(&mut tile).iter_mut().flatten().zip(painted.iter().flatten()) {
            mix(below, *painted, opacity);
        }
        tile
    }
}

/// `opacity` of the way from the pixel below to the painted one.
#[inline]
pub(crate) fn mix(below: &mut [u16; 4], painted: [u16; 4], opacity: u32) {
    for (below, painted) in below.iter_mut().zip(painted) {
        *below = ((u32::from(painted) * opacity + u32::from(*below) * (ONE - opacity) + ONE / 2) / ONE) as u16;
    }
}
